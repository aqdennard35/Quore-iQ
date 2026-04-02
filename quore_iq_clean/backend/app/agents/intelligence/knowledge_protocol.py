"""
app/agents/intelligence/knowledge_protocol.py

Knowledge Write Protocol
========================
Standardizes what each agent writes to the knowledge_entries table
after a successful job. Every entry has a typed structure, a plain-English
summary (used for embedding + retrieval), and is tagged with the agent,
asset class, geography, and deal that produced it.

Over time, this becomes Quore iQ's proprietary CRE intelligence repository:
- Agent 1 builds market assumption and proforma outcome data
- Agent 2 builds lender behavior and equity preference data
- Agent 3 builds cost benchmarks and GC performance data
- Agent 4 builds vendor intelligence data
- Agent 5 builds market term and liability pattern data

Each agent calls write_<type>() at the end of its _run() method via
the write_knowledge_for_job() dispatcher. The base agent's execute() method
calls this automatically via _write_knowledge().
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

logger = structlog.get_logger(__name__)


class KnowledgeWriteProtocol:
    """
    Typed write methods for each agent type's knowledge entries.
    All methods return the created entry ID (or None on failure).
    """

    def __init__(self, db: AsyncSession, org_id: uuid.UUID, embed_fn):
        self.db = db
        self.org_id = org_id
        self._embed = embed_fn

    # ── Agent 1: Market assumptions + proforma outcomes ────────────────────────

    async def write_market_assumption(
        self,
        asset_class: str,
        geography: str,
        deal_id: uuid.UUID,
        job_id: uuid.UUID,
        data: dict,
        confidence: float = 1.0,
    ) -> None:
        """
        What the proforma assumed about a market.
        Retrieved by future Agent 1 runs in the same market.
        """
        summary = (
            f"{asset_class} assumptions in {geography}: "
            f"exit cap {data.get('exit_cap_rate', 0):.2%}, "
            f"vacancy {data.get('vacancy_pct', 0):.1%}, "
            f"construction cost ${data.get('construction_cost_psf', 0):,.0f}/SF, "
            f"yield on cost {data.get('yield_on_cost', 0):.2%}"
        ) if data.get("exit_cap_rate") else (
            f"{asset_class} for-sale land in {geography}: "
            f"construction cost ${data.get('construction_cost_psf', 0):,.0f}/SF, "
            f"LTC {data.get('loan_ltc_pct', 0):.0%}, "
            f"interest rate {data.get('loan_interest_rate', 0):.1%}"
        )
        await self._write(
            entry_type="market_assumption",
            source_agent="agent1",
            asset_class=asset_class,
            geography=geography,
            deal_id=deal_id,
            job_id=job_id,
            data=data,
            summary=summary,
            confidence_score=confidence,
        )

    async def write_proforma_outcome(
        self,
        asset_class: str,
        geography: str,
        deal_id: uuid.UUID,
        job_id: uuid.UUID,
        kpis: dict,
        sources_uses: dict,
        confidence: float = 1.0,
    ) -> None:
        """
        The resulting returns from a proforma.
        Retrieved by Agent 2 to understand what deals look like.
        """
        summary = (
            f"{asset_class} deal in {geography}: "
            f"TPC ${sources_uses.get('total_project_cost', 0):,.0f}, "
            f"units {sources_uses.get('total_units', 0)}, "
            f"levered IRR {kpis.get('levered_irr', 0):.1%}, "
            f"EMx {kpis.get('equity_multiple', 0):.2f}x, "
            f"loan ${sources_uses.get('debt_total', 0):,.0f}"
        )
        await self._write(
            entry_type="proforma_outcome",
            source_agent="agent1",
            asset_class=asset_class,
            geography=geography,
            deal_id=deal_id,
            job_id=job_id,
            data={"kpis": kpis, "sources_uses": sources_uses},
            summary=summary,
            confidence_score=confidence,
        )

    # ── Agent 2: Lender behavior + equity preferences ─────────────────────────

    async def write_lender_behavior(
        self,
        partner_name: str,
        partner_type: str,
        asset_class: str,
        geography: str,
        deal_id: uuid.UUID,
        job_id: uuid.UUID,
        data: dict,
        confidence: float = 0.8,
    ) -> None:
        """
        What a lender/equity partner responded to a deal outreach.
        Retrieved by future Agent 2 runs when matching similar deals.
        """
        outcome = data.get("outcome", "matched")  # matched / interested / passed / no_response
        rate = data.get("quoted_rate")
        summary = (
            f"{partner_name} ({partner_type}) {outcome} on "
            f"{asset_class} deal in {geography}."
            + (f" Quoted rate: {rate:.2%}." if rate else "")
            + f" Match score: {data.get('match_score', 0):.0f}/100."
        )
        await self._write(
            entry_type="lender_behavior",
            source_agent="agent2",
            asset_class=asset_class,
            geography=geography,
            deal_id=deal_id,
            job_id=job_id,
            data={**data, "partner_name": partner_name, "partner_type": partner_type},
            summary=summary,
            confidence_score=confidence,
        )

    async def write_equity_preference(
        self,
        partner_name: str,
        asset_class: str,
        geography: str,
        deal_id: uuid.UUID,
        job_id: uuid.UUID,
        data: dict,
        confidence: float = 0.8,
    ) -> None:
        """Equity partner preference signals from a match or outreach."""
        summary = (
            f"{partner_name} equity preference: {asset_class} in {geography}, "
            f"min deal ${data.get('min_deal_size', 0):,.0f}, "
            f"target return {data.get('target_irr', 0):.1%} IRR."
        )
        await self._write(
            entry_type="equity_preference",
            source_agent="agent2",
            asset_class=asset_class,
            geography=geography,
            deal_id=deal_id,
            job_id=job_id,
            data={**data, "partner_name": partner_name},
            summary=summary,
            confidence_score=confidence,
        )

    # ── Agent 3: Cost benchmarks + GC performance ─────────────────────────────

    async def write_cost_benchmark(
        self,
        asset_class: str,
        geography: str,
        deal_id: uuid.UUID,
        job_id: uuid.UUID,
        data: dict,
        confidence: float = 0.9,
    ) -> None:
        """
        Construction cost PSF benchmarks from a bid leveling run.
        Retrieved by Agent 1 and Agent 3 for future deals in the same market.
        """
        low = data.get("low_bid_psf", 0)
        high = data.get("high_bid_psf", 0)
        mean = data.get("mean_bid_psf", 0)
        summary = (
            f"{asset_class} construction in {geography}: "
            f"low ${low:,.0f}/SF, mean ${mean:,.0f}/SF, high ${high:,.0f}/SF "
            f"({data.get('gc_count', 0)} bids, {data.get('flagged_item_count', 0)} variance flags)."
        )
        await self._write(
            entry_type="cost_benchmark",
            source_agent="agent3",
            asset_class=asset_class,
            geography=geography,
            deal_id=deal_id,
            job_id=job_id,
            data=data,
            summary=summary,
            confidence_score=confidence,
        )

    async def write_gc_performance(
        self,
        gc_name: str,
        asset_class: str,
        geography: str,
        deal_id: uuid.UUID,
        job_id: uuid.UUID,
        data: dict,
        confidence: float = 0.85,
    ) -> None:
        """
        GC bid patterns and variance signals.
        Retrieved by Agent 3 and Agent 4 for future vendor assessments.
        """
        summary = (
            f"{gc_name} bid on {asset_class} in {geography}: "
            f"total ${data.get('total_bid', 0):,.0f}, "
            f"rank {data.get('rank_among_gc_count', '?')}/{data.get('gc_count', '?')}, "
            f"flagged items: {data.get('flagged_items_count', 0)}."
        )
        await self._write(
            entry_type="gc_performance",
            source_agent="agent3",
            asset_class=asset_class,
            geography=geography,
            deal_id=deal_id,
            job_id=job_id,
            data={**data, "gc_name": gc_name},
            summary=summary,
            confidence_score=confidence,
        )

    # ── Agent 4: Vendor intelligence ──────────────────────────────────────────

    async def write_vendor_intelligence(
        self,
        company_name: str,
        vendor_type: str,
        geography: str,
        deal_id: uuid.UUID | None,
        job_id: uuid.UUID,
        data: dict,
        confidence: float = 0.9,
    ) -> None:
        """
        Verified vendor profile summary.
        Retrieved by Agent 3 and Agent 4 for future jobs involving this vendor.
        """
        trust = data.get("trust_score", 0)
        risk = data.get("overall_risk", "unknown")
        lit_count = len(data.get("litigation_flags", []))
        summary = (
            f"{company_name} ({vendor_type}) in {geography}: "
            f"trust score {trust}/100, risk {risk}, "
            f"SOS {data.get('sos_status', 'unknown')}, "
            f"license {'verified' if data.get('license_verified') else 'unverified'}, "
            + (f"{lit_count} litigation flag(s)." if lit_count else "no litigation flags.")
        )
        await self._write(
            entry_type="vendor_intelligence",
            source_agent="agent4",
            asset_class=None,
            geography=geography,
            deal_id=deal_id,
            job_id=job_id,
            data={**data, "company_name": company_name, "vendor_type": vendor_type},
            summary=summary,
            confidence_score=confidence,
        )

    # ── Agent 5: Market terms + liability patterns ────────────────────────────

    async def write_market_term(
        self,
        deal_type: str,
        geography: str,
        deal_id: uuid.UUID,
        job_id: uuid.UUID,
        data: dict,
        confidence: float = 0.85,
    ) -> None:
        """
        What market-standard terms look like for a deal type.
        Retrieved by future Agent 5 runs to benchmark new term sheets.
        """
        term_name = data.get("term_name", "term")
        market_val = data.get("market_value", "")
        summary = (
            f"Market standard for '{term_name}' in {deal_type} ({geography}): "
            f"{market_val}. "
            f"Source: {data.get('source_doc_type', 'term sheet')}."
        )
        await self._write(
            entry_type="market_term",
            source_agent="agent5",
            asset_class=None,
            geography=geography,
            deal_id=deal_id,
            job_id=job_id,
            data={**data, "deal_type": deal_type},
            summary=summary,
            confidence_score=confidence,
        )

    async def write_liability_pattern(
        self,
        deal_type: str,
        geography: str,
        deal_id: uuid.UUID,
        job_id: uuid.UUID,
        data: dict,
        confidence: float = 0.85,
    ) -> None:
        """
        Recurring red-flag patterns seen in term sheets.
        Retrieved by future Agent 5 runs to proactively flag known patterns.
        """
        pattern = data.get("pattern_name", "pattern")
        severity = data.get("severity", "medium")
        summary = (
            f"Liability pattern '{pattern}' ({severity}) in {deal_type} ({geography}): "
            f"{data.get('description', '')} — "
            f"seen {data.get('frequency', 1)} time(s) in corpus."
        )
        await self._write(
            entry_type="liability_pattern",
            source_agent="agent5",
            asset_class=None,
            geography=geography,
            deal_id=deal_id,
            job_id=job_id,
            data={**data, "deal_type": deal_type},
            summary=summary,
            confidence_score=confidence,
        )

    # ── Core write method ─────────────────────────────────────────────────────

    async def _write(
        self,
        entry_type: str,
        source_agent: str,
        data: dict,
        summary: str,
        asset_class: str | None = None,
        geography: str | None = None,
        deal_id: uuid.UUID | None = None,
        job_id: uuid.UUID | None = None,
        confidence_score: float = 1.0,
        tags: list[str] | None = None,
    ) -> None:
        try:
            embedding = await self._embed(summary)
            from sqlalchemy import text
            await self.db.execute(
                text("""
                    INSERT INTO knowledge_entries
                        (org_id, source_agent, entry_type, deal_id, job_id,
                         asset_class, geography, tags, data, summary, embedding,
                         confidence_score, is_verified, is_superseded, created_at, updated_at)
                    VALUES
                        (:org_id, :source_agent, :entry_type, :deal_id, :job_id,
                         :asset_class, :geography, :tags, :data::jsonb, :summary, :embedding::vector,
                         :confidence_score, FALSE, FALSE, NOW(), NOW())
                """),
                {
                    "org_id": str(self.org_id),
                    "source_agent": source_agent,
                    "entry_type": entry_type,
                    "deal_id": str(deal_id) if deal_id else None,
                    "job_id": str(job_id) if job_id else None,
                    "asset_class": asset_class,
                    "geography": geography,
                    "tags": f"{{{','.join(tags or [])}}}",
                    "data": __import__("json").dumps(data, default=str),
                    "summary": summary,
                    "embedding": str(embedding),
                    "confidence_score": confidence_score,
                }
            )
            await self.db.flush()
            logger.info("knowledge_written",
                        entry_type=entry_type,
                        source_agent=source_agent,
                        geography=geography)
        except Exception as e:
            # Knowledge write failure is non-fatal — log and continue
            logger.error("knowledge_write_failed", entry_type=entry_type, error=str(e))


# ─────────────────────────────────────────────────────────────────────────────
# Dispatcher — called by BaseAgent._write_knowledge()
# ─────────────────────────────────────────────────────────────────────────────

async def write_knowledge_for_job(
    protocol: KnowledgeWriteProtocol,
    agent_type: str,
    inputs: dict,
    outputs: dict,
    deal_id: uuid.UUID | None,
    job_id: uuid.UUID,
    confidence: float = 1.0,
) -> None:
    """
    Routes to the correct write method(s) based on agent type.
    Called automatically by the base agent after a successful job.
    """
    asset_class = (inputs.get("product_type") or inputs.get("asset_class") or "")
    geography = inputs.get("state") or inputs.get("city") or ""

    if agent_type == "agent1":
        su = outputs.get("sources_uses", {})
        kpis = outputs.get("kpis", {})
        if su and kpis and deal_id:
            await protocol.write_market_assumption(
                asset_class=asset_class, geography=geography,
                deal_id=deal_id, job_id=job_id,
                data={
                    "exit_cap_rate": inputs.get("exit_cap_rate"),
                    "vacancy_pct": inputs.get("vacancy_pct"),
                    "construction_cost_psf": inputs.get("construction_cost_psf"),
                    "yield_on_cost": kpis.get("yield_on_cost"),
                    "loan_ltc_pct": inputs.get("loan_ltc_pct"),
                    "loan_interest_rate": inputs.get("loan_interest_rate"),
                },
                confidence=confidence,
            )
            await protocol.write_proforma_outcome(
                asset_class=asset_class, geography=geography,
                deal_id=deal_id, job_id=job_id,
                kpis=kpis, sources_uses=su,
                confidence=confidence,
            )

    elif agent_type == "agent2":
        matches = outputs.get("matches", [])
        for match in matches:
            if match.get("is_debt"):
                await protocol.write_lender_behavior(
                    partner_name=match.get("partner_name", ""),
                    partner_type=match.get("partner_type", ""),
                    asset_class=asset_class, geography=geography,
                    deal_id=deal_id, job_id=job_id,
                    data={"match_score": match.get("match_score"), "outcome": "matched"},
                    confidence=confidence * 0.8,
                )

    elif agent_type == "agent3":
        if outputs.get("bid_package"):
            bp = outputs["bid_package"]
            total_sf = inputs.get("building_size_sf", 1)
            await protocol.write_cost_benchmark(
                asset_class=asset_class, geography=geography,
                deal_id=deal_id, job_id=job_id,
                data={
                    "low_bid_psf": bp.get("low_bid", 0) / total_sf if total_sf else 0,
                    "high_bid_psf": bp.get("high_bid", 0) / total_sf if total_sf else 0,
                    "mean_bid_psf": bp.get("mean_bid", 0) / total_sf if total_sf else 0,
                    "gc_count": bp.get("gc_count"),
                    "flagged_item_count": bp.get("flagged_item_count"),
                },
                confidence=confidence,
            )

    elif agent_type == "agent4":
        await protocol.write_vendor_intelligence(
            company_name=inputs.get("company_name", ""),
            vendor_type=inputs.get("vendor_type", ""),
            geography=geography,
            deal_id=deal_id, job_id=job_id,
            data={
                "trust_score": outputs.get("trust_score"),
                "overall_risk": outputs.get("overall_risk"),
                "sos_status": outputs.get("sos_status"),
                "license_verified": outputs.get("license_verified"),
                "litigation_flags": outputs.get("litigation_flags", []),
            },
            confidence=confidence,
        )

    elif agent_type == "agent5":
        for term in outputs.get("flagged_terms", []):
            if term.get("market_benchmark"):
                await protocol.write_market_term(
                    deal_type=inputs.get("deal_type", ""),
                    geography=geography,
                    deal_id=deal_id, job_id=job_id,
                    data={
                        "term_name": term.get("term_name"),
                        "market_value": term.get("market_benchmark"),
                        "flag_type": term.get("flag_type"),
                        "severity": term.get("severity"),
                    },
                    confidence=confidence * 0.9,
                )
