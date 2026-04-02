"""
app/agents/agent2/reply_intelligence.py

Reply Intelligence Engine
==========================
Processes inbound replies from capital partners.

Pipeline for each new reply:
  1. Extract reply text (stripped of quoted prior messages)
  2. Claude classifies sentiment + extracts structured signals
  3. Update capital_outreach record (replied_at, reply_sentiment, response_summary)
  4. Write lender_behavior knowledge entry with outcome
  5. Fire notification to the deal's team

Classification outputs:
  - sentiment: 'interested' | 'not_interested' | 'more_info_requested' | 'passed'
  - summary: 1–2 sentence plain-English summary of what the partner said
  - signals: structured dict of any specific terms/conditions mentioned
    (e.g. rate indication, LTV preference, timeline question)
  - follow_up_required: bool — whether a follow-up action is needed
  - follow_up_suggestion: str — what to do next (if follow_up_required)

The classification is written to knowledge_entries as a 'lender_behavior'
entry so future Agent 2 runs know how this lender responded to this deal type.
"""
from __future__ import annotations

import re
import uuid
from datetime import datetime, timezone
from typing import Any

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

logger = structlog.get_logger(__name__)

# Sentiment labels and their human-readable descriptions
SENTIMENT_LABELS = {
    "interested":          "Partner expressed interest — follow up with more details",
    "more_info_requested": "Partner asked specific questions — respond with requested info",
    "passed":              "Partner passed on this deal — update records",
    "not_interested":      "Partner not interested — no action required",
    "no_reply":            "No reply received yet",
}


class ReplyClassification:
    """Result of classifying a single reply."""
    def __init__(self):
        self.sentiment: str = "not_interested"
        self.summary: str = ""
        self.signals: dict[str, Any] = {}
        self.follow_up_required: bool = False
        self.follow_up_suggestion: str = ""
        self.raw_reply: str = ""
        self.classified_at: str = datetime.now(timezone.utc).isoformat()


class ReplyIntelligenceEngine:
    """
    Classifies partner replies and writes intelligence back to the platform.
    """

    def __init__(self, db: AsyncSession, llm_fn, embed_fn, org_id: uuid.UUID):
        self.db = db
        self._llm = llm_fn
        self._embed = embed_fn
        self.org_id = org_id

    async def process_reply(
        self,
        outreach_id: str,
        reply_message: dict,
        deal_context: dict,
    ) -> ReplyClassification:
        """
        Full pipeline: classify → update record → write knowledge → notify.

        Args:
            outreach_id    — capital_outreach.id
            reply_message  — Nylas message dict {id, from, date, snippet, body}
            deal_context   — {deal_id, partner_name, partner_type, asset_class,
                              geography, draft_subject, match_score}
        """
        # Step 1: Extract clean reply text (strip quoted prior email)
        clean_reply = _extract_reply_body(reply_message.get("body", ""))
        if len(clean_reply) < 10:
            clean_reply = reply_message.get("snippet", "")

        logger.info(
            "processing_reply",
            outreach_id=outreach_id,
            partner=deal_context.get("partner_name"),
            reply_length=len(clean_reply),
        )

        # Step 2: Classify with Claude
        classification = await self._classify(
            reply_text=clean_reply,
            deal_context=deal_context,
        )
        classification.raw_reply = clean_reply

        # Step 3: Update outreach record
        await self._update_outreach(outreach_id, classification)

        # Step 4: Write knowledge entry
        await self._write_knowledge(classification, deal_context)

        # Step 5: Notify deal team
        await self._notify(outreach_id, classification, deal_context)

        logger.info(
            "reply_processed",
            outreach_id=outreach_id,
            partner=deal_context.get("partner_name"),
            sentiment=classification.sentiment,
            follow_up=classification.follow_up_required,
        )
        return classification

    # ── Step 2: Classification ────────────────────────────────────────────────

    async def _classify(
        self, reply_text: str, deal_context: dict
    ) -> ReplyClassification:
        """Use Claude to classify the reply and extract structured signals."""

        prompt = f"""
You are analyzing a reply from a capital markets partner about a CRE deal outreach.

DEAL CONTEXT:
- Partner: {deal_context.get('partner_name')} ({deal_context.get('partner_type')})
- Asset class: {deal_context.get('asset_class', 'N/A')}
- Location: {deal_context.get('geography', 'N/A')}
- Original subject: {deal_context.get('draft_subject', 'N/A')}
- Match score: {deal_context.get('match_score', 'N/A')}/100

PARTNER'S REPLY:
{reply_text[:2000]}

Classify this reply and extract any specific signals.

Return ONLY valid JSON:
{{
  "sentiment": "<interested|more_info_requested|passed|not_interested>",
  "summary": "<1-2 sentence plain-English summary of what the partner said>",
  "signals": {{
    "rate_indication": "<any rate they mentioned, e.g. '8.5%' or null>",
    "ltv_preference": "<any LTV/LTC preference mentioned or null>",
    "timeline_question": "<any timeline question or null>",
    "deal_size_comment": "<any comment about deal size or null>",
    "geography_comment": "<any geography-specific comment or null>",
    "product_type_comment": "<any product type comment or null>",
    "next_step": "<any specific next step they proposed or null>"
  }},
  "follow_up_required": <true|false>,
  "follow_up_suggestion": "<what to do next, e.g. 'Send rent roll and proforma PDF' or ''>"
}}

Classification guide:
- 'interested': clear positive interest, asks for more details, mentions wanting to proceed
- 'more_info_requested': asks specific questions about the deal (neutral tone)
- 'passed': explicitly declines or says not a fit
- 'not_interested': politely declines without specific reason, or out of office with no interest signal
"""
        classification = ReplyClassification()
        try:
            result = await self._llm(prompt, purpose="reply_classify")

            classification.sentiment = result.get("sentiment", "not_interested")
            classification.summary = result.get("summary", "")
            classification.signals = result.get("signals", {})
            classification.follow_up_required = bool(result.get("follow_up_required", False))
            classification.follow_up_suggestion = result.get("follow_up_suggestion", "")

            # Validate sentiment
            if classification.sentiment not in SENTIMENT_LABELS:
                classification.sentiment = "not_interested"

        except Exception as e:
            logger.warning("reply_classification_failed", error=str(e))
            # Fallback: heuristic classification
            lower = reply_text.lower()
            # Order matters: check negative signals first to avoid "not interested" matching "interested"
            if any(w in lower for w in ["not interested", "not a fit", "a fit", "no thank", "pass", "decline", "won't work"]):
                if any(w in lower for w in ["pass", "not a fit", "a fit", "decline"]):
                    classification.sentiment = "passed"
                    classification.summary = "Partner passed on this deal."
                else:
                    classification.sentiment = "not_interested"
                    classification.summary = "Partner not interested."
            elif any(w in lower for w in ["interested", "tell me more", "send", "forward", "call", "discuss", "learn more"]):
                classification.sentiment = "interested"
                classification.summary = "Partner appears interested — manual review recommended."
                classification.follow_up_required = True
                classification.follow_up_suggestion = "Review reply and follow up with deal package."
            else:
                classification.sentiment = "not_interested"
                classification.summary = "Reply classified as not interested (fallback heuristic)."

        return classification

    # ── Step 3: Update outreach record ────────────────────────────────────────

    async def _update_outreach(
        self, outreach_id: str, classification: ReplyClassification
    ) -> None:
        """Update capital_outreach with reply data."""
        try:
            await self.db.execute(
                text("""
                    UPDATE capital_outreach
                    SET
                        status            = 'replied',
                        replied_at        = NOW(),
                        reply_sentiment   = :sentiment,
                        response_summary  = :summary,
                        updated_at        = NOW()
                    WHERE id = :id
                """),
                {
                    "id": outreach_id,
                    "sentiment": classification.sentiment,
                    "summary": classification.summary,
                },
            )
            await self.db.flush()
        except Exception as e:
            logger.error("outreach_update_failed", outreach_id=outreach_id, error=str(e))

    # ── Step 4: Write knowledge entry ─────────────────────────────────────────

    async def _write_knowledge(
        self,
        classification: ReplyClassification,
        deal_context: dict,
    ) -> None:
        """
        Write a lender_behavior knowledge entry capturing this response.
        Used by future Agent 2 runs to understand partner behavior patterns.
        """
        import json

        partner_name = deal_context.get("partner_name", "unknown")
        partner_type = deal_context.get("partner_type", "unknown")
        asset_class = deal_context.get("asset_class", "")
        geography = deal_context.get("geography", "")
        deal_id = deal_context.get("deal_id")

        summary = (
            f"{partner_name} ({partner_type}) {classification.sentiment} on "
            f"{asset_class} deal in {geography}. "
            f"{classification.summary}"
        )

        # Add any extracted signals to the summary
        signals = {k: v for k, v in (classification.signals or {}).items() if v}
        if signals:
            signal_str = ", ".join(f"{k}: {v}" for k, v in signals.items())
            summary += f" Signals: {signal_str}."

        try:
            embedding = await self._embed(summary)
            await self.db.execute(
                text("""
                    INSERT INTO knowledge_entries (
                        org_id, source_agent, entry_type,
                        deal_id, asset_class, geography,
                        data, summary, embedding,
                        confidence_score, is_verified, is_superseded,
                        created_at, updated_at
                    ) VALUES (
                        :org_id, 'agent2', 'lender_behavior',
                        :deal_id, :asset_class, :geography,
                        :data::jsonb, :summary, :embedding::vector,
                        0.9, FALSE, FALSE,
                        NOW(), NOW()
                    )
                """),
                {
                    "org_id": str(self.org_id),
                    "deal_id": str(deal_id) if deal_id else None,
                    "asset_class": asset_class,
                    "geography": geography,
                    "data": json.dumps({
                        "partner_name": partner_name,
                        "partner_type": partner_type,
                        "outcome": classification.sentiment,
                        "signals": classification.signals,
                        "follow_up_required": classification.follow_up_required,
                        "match_score": deal_context.get("match_score"),
                    }),
                    "summary": summary,
                    "embedding": str(embedding),
                },
            )
            await self.db.flush()
            logger.info(
                "lender_behavior_written",
                partner=partner_name,
                sentiment=classification.sentiment,
            )
        except Exception as e:
            logger.warning("knowledge_write_failed", partner=partner_name, error=str(e))

    # ── Step 5: Notification ──────────────────────────────────────────────────

    async def _notify(
        self,
        outreach_id: str,
        classification: ReplyClassification,
        deal_context: dict,
    ) -> None:
        """Create a notification_queue entry for the deal team."""
        partner = deal_context.get("partner_name", "Capital partner")
        deal_id = deal_context.get("deal_id")
        user_id = deal_context.get("triggered_by")

        sentiment_label = SENTIMENT_LABELS.get(
            classification.sentiment, classification.sentiment
        )

        title = {
            "interested": f"🟢 {partner} is interested — reply received",
            "more_info_requested": f"📋 {partner} has questions — reply received",
            "passed": f"🔴 {partner} passed on this deal",
            "not_interested": f"⚪ {partner} not interested",
        }.get(classification.sentiment, f"Reply from {partner}")

        try:
            await self.db.execute(
                text("""
                    INSERT INTO notification_queue (
                        org_id, user_id, deal_id,
                        type, priority, title, body,
                        action_url, is_read, created_at, updated_at
                    ) VALUES (
                        :org_id, :user_id, :deal_id,
                        'outreach_reply',
                        :priority,
                        :title, :body,
                        :action_url,
                        FALSE, NOW(), NOW()
                    )
                """),
                {
                    "org_id": str(self.org_id),
                    "user_id": str(user_id) if user_id else None,
                    "deal_id": str(deal_id) if deal_id else None,
                    "priority": (
                        "high" if classification.sentiment == "interested" else
                        "normal" if classification.sentiment == "more_info_requested" else
                        "low"
                    ),
                    "title": title,
                    "body": classification.summary
                    + (f" Suggested next step: {classification.follow_up_suggestion}"
                       if classification.follow_up_suggestion else ""),
                    "action_url": f"/deals/{deal_id}/outreach/{outreach_id}",
                },
            )
            await self.db.flush()
        except Exception as e:
            logger.warning("notification_failed", outreach_id=outreach_id, error=str(e))


# ─────────────────────────────────────────────────────────────────────────────
# Utility: extract reply body (strip quoted prior email)
# ─────────────────────────────────────────────────────────────────────────────

def _extract_reply_body(full_body: str) -> str:
    """
    Strip quoted prior email content from a reply body.
    Most email clients use one of these patterns:
      - "On [date], [name] wrote:" followed by quoted text
      - "-----Original Message-----"
      - "> " prefixed lines (plaintext quote)
      - "<blockquote>" in HTML (should already be stripped)
    """
    if not full_body:
        return ""

    # Try to find where the reply ends and the quote begins
    quote_markers = [
        r"On .{5,80}wrote:",           # Gmail / Apple Mail style
        r"-{3,}\s*Original Message",   # Outlook style
        r"From:.*Sent:.*To:",          # Outlook inline style
        r"_{3,}",                      # Horizontal rule in some clients
    ]
    for pattern in quote_markers:
        match = re.search(pattern, full_body, re.IGNORECASE | re.DOTALL)
        if match:
            full_body = full_body[: match.start()].strip()
            break

    # Strip lines starting with > (plaintext quote)
    lines = full_body.split("\n")
    clean_lines = [l for l in lines if not l.strip().startswith(">")]
    result = "\n".join(clean_lines).strip()

    return result if len(result) >= 10 else full_body.strip()
