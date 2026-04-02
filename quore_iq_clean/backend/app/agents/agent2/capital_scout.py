"""
app/agents/agent2/capital_scout.py
Agent 2 — Capital Markets Scout (full implementation)
"""
from __future__ import annotations
import uuid
import structlog
from sqlalchemy import text
from app.agents.base.agent import BaseAgent
from app.agents.intelligence.context_builder import ContextPackage
from app.agents.agent2.scraper import ScrapingOrchestrator
from app.agents.agent2.matcher import DealProfile, MatchingEngine, MatchResult

logger = structlog.get_logger(__name__)


class CapitalScoutAgent(BaseAgent):
    AGENT_TYPE = "agent2"

    async def _run(self, inputs: dict, context: ContextPackage) -> dict:
        mode = inputs.get("mode", "match")
        self._audit_note(f"Agent 2 mode='{mode}'.")
        if mode == "scrape":
            return await self._run_scrape(inputs)
        elif mode == "match":
            return await self._run_match(inputs, context)
        elif mode == "both":
            s = await self._run_scrape(inputs)
            m = await self._run_match(inputs, context)
            return {**m, "scrape_summary": s}
        else:
            raise ValueError(f"Unknown mode '{mode}'.")

    async def _run_scrape(self, inputs: dict) -> dict:
        from app.core.config import settings
        await self._progress(10, "Starting capital partner scrape...")
        orch = ScrapingOrchestrator(
            db=self.db, llm_fn=self._llm_structured, embed_fn=self._embed,
            firecrawl_api_key=getattr(settings, "FIRECRAWL_API_KEY", None),
        )
        await self._progress(20, "Scraping sources...")
        summary = await orch.run(
            source_types=inputs.get("source_types") or None,
            force_refresh=bool(inputs.get("force_refresh", False)),
        )
        await self._progress(100, "Scrape complete.")
        self._audit_note(f"Scrape: {summary['inserted']} inserted, {summary['updated']} updated, "
                         f"{summary['skipped']} skipped, {summary['failed']} failed.")
        return {"mode": "scrape", **summary}

    async def _run_match(self, inputs: dict, context: ContextPackage) -> dict:
        await self._progress(10, "Loading deal profile...")
        proforma_data = await self._load_proforma(inputs)
        if not proforma_data:
            raise ValueError(
                f"No completed proforma for deal_id={inputs.get('deal_id')}. Run Agent 1 first.")
        profile = DealProfile.from_proforma_output(
            proforma_output=proforma_data["output_payload"],
            inputs={**inputs, **proforma_data.get("input_payload", {})},
        )
        self._audit_note(f"Deal: {profile.product_type} in {profile.state}, "
                         f"TPC ${profile.total_project_cost:,.0f}, "
                         f"loan ${profile.loan_amount:,.0f} at {profile.loan_ltc_pct:.0%} LTC.")

        await self._progress(25, "Matching against capital partners...")
        engine = MatchingEngine(db=self.db, embed_fn=self._embed, llm_fn=self._llm_structured)
        matches = await engine.match(
            profile=profile,
            max_results=int(inputs.get("max_results", 10)),
            min_score=float(inputs.get("min_score", 30.0)),
            context_str=context.format_for_prompt() if not context.is_empty() else "",
        )
        if not matches:
            self._audit_note("No partners matched above threshold. Consider lowering min_score or running scrape.")

        await self._progress(65, "Creating outreach drafts...")
        outreach_count = await self._create_outreach_records(
            matches=matches, deal_id=inputs.get("deal_id"),
            proforma_version_id=profile.proforma_version_id, inputs=inputs)

        await self._progress(100, f"Matched {len(matches)} capital partners.")
        return {
            "deal_id": str(inputs.get("deal_id", "")),
            "proforma_version_id": profile.proforma_version_id,
            "matches": [self._match_to_dict(m) for m in matches],
            "total_matches": len(matches),
            "debt_matches": len([m for m in matches if m.is_debt]),
            "equity_matches": len([m for m in matches if m.is_equity]),
            "outreach_records_created": outreach_count,
        }

    async def _load_proforma(self, inputs: dict) -> dict | None:
        deal_id = inputs.get("deal_id")
        result = await self.db.execute(
            text("""
                SELECT output_payload, input_payload FROM agent_jobs
                WHERE deal_id = :deal_id AND agent_type = 'agent1' AND status = 'completed'
                ORDER BY completed_at DESC LIMIT 1
            """),
            {"deal_id": str(deal_id)},
        )
        row = result.fetchone()
        if not row: return None
        return {"output_payload": row.output_payload or {}, "input_payload": row.input_payload or {}}

    async def _create_outreach_records(self, matches: list[MatchResult], deal_id,
                                        proforma_version_id: str, inputs: dict) -> int:
        count = 0
        for m in matches:
            if not m.contact_email:
                self._audit_note(f"Skipping draft for {m.partner_name} — no contact email.")
                continue
            if not m.outreach_draft_body:
                m.outreach_draft_subject, m.outreach_draft_body = await self._draft_email(m, inputs)
            try:
                await self.db.execute(text("""
                    INSERT INTO capital_outreach (
                        id, deal_id, partner_id, proforma_version_id,
                        match_score, match_rationale, draft_subject, draft_body,
                        contact_name, contact_email, status, approval_status, created_at, updated_at
                    ) VALUES (
                        :id, :deal_id, :partner_id, :pv_id, :score, :rationale,
                        :subject, :body, :cname, :cemail, 'draft', 'pending', NOW(), NOW()
                    )
                    ON CONFLICT (deal_id, partner_id) DO UPDATE SET
                        match_score=EXCLUDED.match_score, match_rationale=EXCLUDED.match_rationale,
                        draft_subject=EXCLUDED.draft_subject, draft_body=EXCLUDED.draft_body, updated_at=NOW()
                """), {
                    "id": str(uuid.uuid4()), "deal_id": str(deal_id) if deal_id else None,
                    "partner_id": m.partner_id, "pv_id": proforma_version_id,
                    "score": m.match_score, "rationale": m.match_rationale,
                    "subject": m.outreach_draft_subject, "body": m.outreach_draft_body,
                    "cname": m.contact_name, "cemail": m.contact_email,
                })
                await self.db.flush(); count += 1
            except Exception as e:
                logger.warning("outreach_record_failed", partner=m.partner_name, error=str(e))
        return count

    async def _draft_email(self, m: MatchResult, inputs: dict) -> tuple[str, str]:
        prompt = f"""Write a professional intro email (under 200 words) about a CRE deal.
No generic boilerplate. Reference specific numbers.

RECIPIENT: {m.contact_name or m.partner_name} at {m.partner_name}
PARTNER CRITERIA: products={m.product_types}, geos={m.geographies}
DEAL: {inputs.get('product_type','?')} in {inputs.get('city','')},{inputs.get('state','')},
TPC ${inputs.get('total_project_cost',0):,.0f}, loan ${inputs.get('loan_amount',0):,.0f} ({inputs.get('loan_ltc_pct',0):.0%} LTC)

Return ONLY JSON: {{"subject": "...", "body": "..."}}"""
        try:
            r = await self._llm_structured(prompt, purpose="outreach_draft")
            return r.get("subject", "Deal Opportunity"), r.get("body", "")
        except Exception:
            return (f"CRE Deal Opportunity — {inputs.get('product_type','')}",
                    f"Hello {m.contact_name or 'Team'},\n\nWe have a deal that aligns with "
                    f"{m.partner_name}'s criteria. Please let me know if you'd like details.\n\nQuore Advisors")

    @staticmethod
    def _match_to_dict(m: MatchResult) -> dict:
        return {
            "partner_id": m.partner_id, "partner_name": m.partner_name,
            "partner_type": m.partner_type, "is_debt": m.is_debt, "is_equity": m.is_equity,
            "match_score": m.match_score, "match_rationale": m.match_rationale,
            "hard_criteria_met": m.hard_criteria_met,
            "contact_name": m.contact_name, "contact_email": m.contact_email,
            "typical_rate_floor": m.typical_rate_floor, "typical_rate_ceiling": m.typical_rate_ceiling,
            "max_ltc": m.max_ltc,
            "outreach_draft_subject": m.outreach_draft_subject,
            "outreach_draft_body": m.outreach_draft_body,
        }

    async def _emit_completion_signal(self, inputs: dict, outputs: dict) -> None:
        deal_id_str = inputs.get("deal_id")
        if not deal_id_str: return
        try:
            deal_id = uuid.UUID(str(deal_id_str))
            await self._emit_signal(
                signal_type="capital_match_ready", to_agent=None, deal_id=deal_id,
                payload={"deal_id": str(deal_id),
                         "total_matches": outputs.get("total_matches", 0),
                         "outreach_records_created": outputs.get("outreach_records_created", 0),
                         "top_score": outputs["matches"][0]["match_score"] if outputs.get("matches") else 0})
        except Exception as e:
            logger.warning("completion_signal_failed", error=str(e))
