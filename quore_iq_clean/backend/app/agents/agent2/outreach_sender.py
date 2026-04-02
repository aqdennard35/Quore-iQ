"""
app/agents/agent2/outreach_sender.py

OutreachSender
==============
Called by the approve endpoint immediately after a user approves a draft.
Handles the full send → store → status-update flow.

Also used by the Celery task for retry sends on failures.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.agent2.outreach_service import get_nylas_service, NylasError

logger = structlog.get_logger(__name__)


class OutreachSender:
    """
    Sends a single approved outreach record via Nylas and
    updates the database on success or failure.
    """

    def __init__(self, db: AsyncSession):
        self.db = db
        self._nylas = get_nylas_service()

    async def send(self, outreach_id: str) -> dict:
        """
        Send an approved outreach draft.

        Returns:
            {
                "outreach_id": str,
                "status": "sent" | "failed",
                "message_id": str | None,
                "thread_id": str | None,
                "sent_at": str | None,
                "error": str | None,
            }
        """
        # Load the outreach record
        result = await self.db.execute(
            text("""
                SELECT
                    co.id, co.approval_status, co.status,
                    co.draft_subject, co.draft_body,
                    co.contact_email, co.contact_name,
                    co.deal_id,
                    cp.company_name AS partner_name
                FROM capital_outreach co
                JOIN capital_partners cp ON cp.id = co.partner_id
                WHERE co.id = :id
            """),
            {"id": outreach_id},
        )
        row = result.fetchone()

        if not row:
            return {"outreach_id": outreach_id, "status": "failed",
                    "error": "Outreach record not found."}

        if row.approval_status != "approved":
            return {"outreach_id": outreach_id, "status": "failed",
                    "error": f"Cannot send — approval_status is '{row.approval_status}'."}

        if row.status == "sent":
            return {"outreach_id": outreach_id, "status": "already_sent",
                    "error": None}

        if not row.contact_email:
            return {"outreach_id": outreach_id, "status": "failed",
                    "error": f"No contact email for {row.partner_name}."}

        # Attempt send via Nylas
        try:
            send_result = await self._nylas.send_email(
                to_email=row.contact_email,
                to_name=row.contact_name,
                subject=row.draft_subject or "Deal Opportunity",
                body=row.draft_body or "",
            )

            # Update DB — mark as sent with Nylas IDs
            await self.db.execute(
                text("""
                    UPDATE capital_outreach
                    SET
                        status           = 'sent',
                        nylas_message_id = :message_id,
                        nylas_thread_id  = :thread_id,
                        sent_at          = NOW(),
                        updated_at       = NOW()
                    WHERE id = :id
                """),
                {
                    "id": outreach_id,
                    "message_id": send_result["message_id"],
                    "thread_id": send_result["thread_id"],
                },
            )
            await self.db.flush()

            logger.info(
                "outreach_sent",
                outreach_id=outreach_id,
                partner=row.partner_name,
                to=row.contact_email,
                message_id=send_result["message_id"],
            )

            return {
                "outreach_id": outreach_id,
                "status": "sent",
                "message_id": send_result["message_id"],
                "thread_id": send_result["thread_id"],
                "sent_at": send_result["sent_at"],
                "error": None,
            }

        except NylasError as e:
            error_msg = str(e)
            logger.error("outreach_send_failed", outreach_id=outreach_id,
                         partner=row.partner_name, error=error_msg)

            # Mark as failed in DB (keep approval_status=approved for retry)
            await self.db.execute(
                text("""
                    UPDATE capital_outreach
                    SET status = 'draft', updated_at = NOW()
                    WHERE id = :id
                """),
                {"id": outreach_id},
            )
            await self.db.flush()

            return {
                "outreach_id": outreach_id,
                "status": "failed",
                "message_id": None,
                "thread_id": None,
                "sent_at": None,
                "error": error_msg,
            }

        finally:
            await self._nylas.close()
