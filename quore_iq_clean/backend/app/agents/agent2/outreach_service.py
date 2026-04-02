"""
app/agents/agent2/outreach_service.py

Nylas Outreach Service
======================
Handles all email send/receive operations for capital partner outreach.

Responsibilities:
  1. Send an approved outreach draft via Nylas
  2. Store nylas_message_id + nylas_thread_id on the outreach record
  3. Mark outreach status as 'sent'
  4. Poll open threads for new replies
  5. Return raw reply content for classification

Nylas API v3 is used throughout. Authentication is via access token
stored in settings.NYLAS_API_KEY (user-level grant token).

If Nylas is not configured (NYLAS_API_KEY missing), all methods
degrade gracefully — they log a warning and return a safe fallback.
This means the platform works in dev/staging without Nylas credentials.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import httpx
import structlog

logger = structlog.get_logger(__name__)

NYLAS_API_BASE = "https://api.us.nylas.com"


class NylasOutreachService:
    """
    Thin wrapper around the Nylas v3 REST API.
    All methods are async and raise NylasError on unrecoverable failures.
    """

    def __init__(self, api_key: str, grant_id: str):
        """
        api_key   — Nylas API key (from settings.NYLAS_API_KEY)
        grant_id  — Nylas grant ID for the connected inbox
                    (from settings.NYLAS_GRANT_ID)
        """
        self.api_key = api_key
        self.grant_id = grant_id
        self._client = httpx.AsyncClient(
            base_url=NYLAS_API_BASE,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
            timeout=30.0,
        )

    # ── Send ─────────────────────────────────────────────────────────────────

    async def send_email(
        self,
        to_email: str,
        to_name: str | None,
        subject: str,
        body: str,
        reply_to: str | None = None,
    ) -> dict:
        """
        Send an email via Nylas from the connected inbox.

        Returns:
            {
                "message_id": str,
                "thread_id": str,
                "sent_at": ISO datetime string,
            }

        Raises:
            NylasError on API failure.
        """
        payload = {
            "subject": subject,
            "body": body,
            "to": [{"email": to_email, "name": to_name or to_email}],
        }
        if reply_to:
            payload["reply_to"] = [{"email": reply_to}]

        resp = await self._client.post(
            f"/v3/grants/{self.grant_id}/messages/send",
            json=payload,
        )

        if resp.status_code not in (200, 201):
            raise NylasError(
                f"Nylas send failed: {resp.status_code} — {resp.text[:200]}"
            )

        data = resp.json().get("data", {})
        message_id = data.get("id", "")
        thread_id = data.get("thread_id", "")

        logger.info(
            "nylas_email_sent",
            to=to_email,
            subject=subject[:60],
            message_id=message_id,
            thread_id=thread_id,
        )
        return {
            "message_id": message_id,
            "thread_id": thread_id,
            "sent_at": datetime.now(timezone.utc).isoformat(),
        }

    # ── Thread polling ────────────────────────────────────────────────────────

    async def get_thread_messages(self, thread_id: str) -> list[dict]:
        """
        Retrieve all messages in a Nylas thread.
        Returns a list of message dicts, oldest first.

        Each message dict contains:
            id, subject, from, to, date, body (text), snippet
        """
        resp = await self._client.get(
            f"/v3/grants/{self.grant_id}/threads/{thread_id}",
        )
        if resp.status_code == 404:
            logger.warning("nylas_thread_not_found", thread_id=thread_id)
            return []
        if resp.status_code != 200:
            raise NylasError(
                f"Thread fetch failed: {resp.status_code} — {resp.text[:200]}"
            )

        data = resp.json().get("data", {})
        message_ids = data.get("message_ids", [])

        messages = []
        for msg_id in message_ids:
            try:
                msg = await self._get_message(msg_id)
                if msg:
                    messages.append(msg)
            except Exception as e:
                logger.warning("nylas_message_fetch_failed", msg_id=msg_id, error=str(e))

        # Sort oldest first
        messages.sort(key=lambda m: m.get("date", 0))
        return messages

    async def _get_message(self, message_id: str) -> dict | None:
        """Fetch a single message by ID."""
        resp = await self._client.get(
            f"/v3/grants/{self.grant_id}/messages/{message_id}",
            params={"fields": "id,subject,from,to,date,snippet,body"},
        )
        if resp.status_code != 200:
            return None
        data = resp.json().get("data", {})
        return {
            "id": data.get("id"),
            "subject": data.get("subject", ""),
            "from": data.get("from", [{}])[0].get("email", "") if data.get("from") else "",
            "date": data.get("date", 0),
            "snippet": data.get("snippet", ""),
            "body": _strip_html(data.get("body", "")),
        }

    async def check_for_reply(self, thread_id: str, sent_message_id: str) -> dict | None:
        """
        Check if there's a new inbound message in a thread after our sent message.
        Returns the most recent inbound message if one exists, else None.
        """
        messages = await self.get_thread_messages(thread_id)
        # Filter to messages we didn't send (replies from the partner)
        replies = [m for m in messages if m.get("id") != sent_message_id]
        if not replies:
            return None
        # Return the most recent reply
        return sorted(replies, key=lambda m: m.get("date", 0), reverse=True)[0]

    async def close(self):
        await self._client.aclose()


# ─────────────────────────────────────────────────────────────────────────────
# Null implementation (used when Nylas is not configured)
# ─────────────────────────────────────────────────────────────────────────────

class NullNylasService:
    """
    No-op implementation used in dev/staging when NYLAS_API_KEY is not set.
    Logs warnings instead of sending. Returns mock IDs so the workflow
    proceeds without error.
    """

    async def send_email(self, to_email, to_name, subject, body, reply_to=None) -> dict:
        logger.warning(
            "nylas_not_configured_mock_send",
            to=to_email, subject=subject[:60],
        )
        import uuid
        mock_id = f"mock_{uuid.uuid4().hex[:12]}"
        return {
            "message_id": mock_id,
            "thread_id": f"thread_{mock_id}",
            "sent_at": datetime.now(timezone.utc).isoformat(),
        }

    async def get_thread_messages(self, thread_id: str) -> list[dict]:
        return []

    async def check_for_reply(self, thread_id: str, sent_message_id: str) -> dict | None:
        return None

    async def close(self):
        pass


# ─────────────────────────────────────────────────────────────────────────────
# Factory
# ─────────────────────────────────────────────────────────────────────────────

def get_nylas_service() -> NylasOutreachService | NullNylasService:
    """
    Return a real NylasOutreachService if credentials are configured,
    otherwise a NullNylasService that logs without sending.
    """
    try:
        from app.core.config import settings
        api_key = getattr(settings, "NYLAS_API_KEY", None)
        grant_id = getattr(settings, "NYLAS_GRANT_ID", None)
        if api_key and grant_id:
            return NylasOutreachService(api_key=api_key, grant_id=grant_id)
    except Exception:
        pass
    logger.warning(
        "nylas_not_configured",
        hint="Set NYLAS_API_KEY and NYLAS_GRANT_ID in .env to enable email sending.",
    )
    return NullNylasService()


# ─────────────────────────────────────────────────────────────────────────────
# Error
# ─────────────────────────────────────────────────────────────────────────────

class NylasError(Exception):
    """Raised on unrecoverable Nylas API failures."""
    pass


# ─────────────────────────────────────────────────────────────────────────────
# Utilities
# ─────────────────────────────────────────────────────────────────────────────

def _strip_html(html: str) -> str:
    """Basic HTML → plain text for reply body processing."""
    import re
    text = re.sub(r"<[^>]+>", " ", html)
    text = re.sub(r"\s+", " ", text)
    return text.strip()
