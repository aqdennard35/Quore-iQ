"""
app/agents/agent2/matcher.py

Capital Markets Matching Engine
=================================
Scores capital partners against a deal profile in two stages:

Stage 1 — Hard filters (SQL, fast, no embeddings)
  - product_types array overlaps deal's asset_class
  - geographies array contains deal's state (or partner is nationwide)
  - deal size within partner's min/max range (or range not set)
  - is_debt/is_equity matches what the deal needs

Stage 2 — Soft scoring (pgvector + rate proximity + recency)
  Match score (0–100) = cosine_sim * 60 + rate_score * 20 + geo_score * 10 + recency_score * 10

Stage 3 — Rationale generation (Claude)
  One sentence per match citing specific criteria alignment.

Returns a ranked list of MatchResult objects ready for CapitalMatchOutput.
"""
from __future__ import annotations

import math
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

logger = structlog.get_logger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# Deal profile
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class DealProfile:
    """
    Extracted from a ProformaVersion to drive the match query.
    All fields are optional — missing fields reduce the precision of filtering.
    """
    deal_id: str
    proforma_version_id: str

    # Asset identity
    product_type: str = ""          # e.g. "affordable_housing"
    deal_type: str = ""             # e.g. "ground_up"
    state: str = ""                 # 2-letter abbreviation
    city: str = ""

    # Deal economics (from proforma KPIs)
    total_project_cost: float = 0.0
    equity_required: float = 0.0
    loan_amount: float = 0.0
    loan_ltc_pct: float = 0.0       # e.g. 0.65
    interest_rate: float = 0.0      # e.g. 0.12
    hold_period_years: int | None = None
    levered_irr: float | None = None
    equity_multiple: float | None = None

    # Capital need
    need_debt: bool = True
    need_equity: bool = False

    # Natural language summary (used for embedding)
    narrative: str = ""

    def build_narrative(self) -> str:
        """Build a text summary for embedding — same model used for partner profiles."""
        parts = []
        if self.product_type:
            parts.append(f"{self.product_type.replace('_', ' ')} development")
        if self.deal_type:
            parts.append(self.deal_type.replace('_', ' '))
        if self.city and self.state:
            parts.append(f"in {self.city}, {self.state}")
        elif self.state:
            parts.append(f"in {self.state}")
        if self.total_project_cost:
            parts.append(f"total project cost ${self.total_project_cost:,.0f}")
        if self.loan_amount:
            parts.append(f"loan request ${self.loan_amount:,.0f}")
        if self.loan_ltc_pct:
            parts.append(f"LTC {self.loan_ltc_pct:.0%}")
        if self.interest_rate:
            parts.append(f"target rate {self.interest_rate:.1%}")
        if self.need_debt and self.need_equity:
            parts.append("seeking both debt and equity")
        elif self.need_debt:
            parts.append("seeking construction debt")
        elif self.need_equity:
            parts.append("seeking equity partner")

        self.narrative = ", ".join(parts)
        return self.narrative

    @classmethod
    def from_proforma_output(cls, proforma_output: dict, inputs: dict) -> "DealProfile":
        """Build a DealProfile from Agent 1 output + original inputs."""
        kpis = proforma_output.get("kpis", {})
        su = proforma_output.get("sources_uses", {})

        profile = cls(
            deal_id=str(inputs.get("deal_id", "")),
            proforma_version_id=str(proforma_output.get("proforma_version_id", "")),
            product_type=inputs.get("product_type", ""),
            deal_type=inputs.get("deal_type", ""),
            state=inputs.get("state", ""),
            city=inputs.get("city", ""),
            total_project_cost=kpis.get("total_project_cost") or su.get("total_project_cost", 0),
            equity_required=kpis.get("total_equity_required") or su.get("equity_total", 0),
            loan_amount=kpis.get("loan_amount") or su.get("debt_total", 0),
            loan_ltc_pct=float(inputs.get("loan_ltc_pct", 0)),
            interest_rate=float(inputs.get("loan_interest_rate", 0)),
            hold_period_years=kpis.get("hold_period_years"),
            levered_irr=kpis.get("levered_irr"),
            equity_multiple=kpis.get("equity_multiple"),
            need_debt=True,
            need_equity=bool(inputs.get("need_equity", False)),
        )
        profile.build_narrative()
        return profile


# ─────────────────────────────────────────────────────────────────────────────
# Match result
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class MatchResult:
    partner_id: str
    partner_name: str
    partner_type: str
    is_debt: bool
    is_equity: bool
    match_score: float                  # 0–100
    cosine_similarity: float            # raw pgvector score
    hard_criteria_met: bool
    rate_score: float
    geo_score: float
    recency_score: float
    match_rationale: str = ""
    contact_name: str | None = None
    contact_email: str | None = None
    contact_phone: str | None = None
    typical_rate_floor: float | None = None
    typical_rate_ceiling: float | None = None
    max_ltc: float | None = None
    outreach_draft_subject: str | None = None
    outreach_draft_body: str | None = None
    product_types: list[str] = field(default_factory=list)
    geographies: list[str] = field(default_factory=list)
    website: str = ""
    notes: str = ""


# ─────────────────────────────────────────────────────────────────────────────
# Matching engine
# ─────────────────────────────────────────────────────────────────────────────

class MatchingEngine:

    def __init__(self, db: AsyncSession, embed_fn, llm_fn):
        self.db = db
        self._embed = embed_fn
        self._llm = llm_fn

    async def match(
        self,
        profile: DealProfile,
        max_results: int = 10,
        min_score: float = 30.0,
        context_str: str = "",
    ) -> list[MatchResult]:
        """
        Run the full two-stage match against the capital_partners table.
        Returns up to max_results ranked MatchResult objects.
        """
        # Build deal profile embedding
        embed_text = profile.narrative or profile.build_narrative()
        embedding = await self._embed(embed_text)
        logger.info("match_start", deal_id=profile.deal_id,
                    product_type=profile.product_type, state=profile.state,
                    tpc=profile.total_project_cost)

        # Stage 1: Hard filters (SQL)
        candidates = await self._hard_filter(profile)
        if not candidates:
            logger.warning("no_candidates_after_hard_filter", deal_id=profile.deal_id)
            return []

        logger.info("candidates_after_hard_filter", count=len(candidates))

        # Stage 2: Vector similarity + composite scoring
        scored = await self._score_candidates(candidates, embedding, profile)

        # Filter by minimum score
        scored = [r for r in scored if r.match_score >= min_score]

        # Take top-N
        top = sorted(scored, key=lambda r: r.match_score, reverse=True)[:max_results]

        # Stage 3: Generate rationales
        top = await self._generate_rationales(top, profile, context_str)

        logger.info("match_complete", results=len(top),
                    top_score=top[0].match_score if top else 0)
        return top

    # ── Stage 1: Hard filters ─────────────────────────────────────────────────

    async def _hard_filter(self, profile: DealProfile) -> list[dict]:
        """
        SQL hard filter. Returns all partners that could plausibly match.
        Intentionally permissive — false positives are eliminated by scoring.
        """
        params: dict = {}
        where_clauses = ["1=1"]

        # Debt vs equity filter
        if profile.need_debt and not profile.need_equity:
            where_clauses.append("is_debt = TRUE")
        elif profile.need_equity and not profile.need_debt:
            where_clauses.append("is_equity = TRUE")

        # Product type overlap
        if profile.product_type:
            where_clauses.append(
                "(:product_type = ANY(product_types) OR "
                "'ground_up_construction' = ANY(product_types) OR "
                "array_length(product_types, 1) IS NULL)"
            )
            params["product_type"] = profile.product_type

        # Geography
        if profile.state:
            where_clauses.append(
                "(:state = ANY(geographies) OR "
                "'nationwide' = ANY(geographies) OR "
                "array_length(geographies, 1) = 0 OR "
                "geographies IS NULL)"
            )
            params["state"] = profile.state

        # Deal size range
        if profile.total_project_cost and profile.total_project_cost > 0:
            where_clauses.append(
                "(min_deal_size IS NULL OR min_deal_size <= :tpc) AND "
                "(max_deal_size IS NULL OR max_deal_size >= :tpc)"
            )
            params["tpc"] = profile.total_project_cost

        sql = f"""
            SELECT
                id, company_name, website, partner_type,
                is_debt, is_equity, product_types, geographies,
                min_deal_size, max_deal_size,
                min_ltc, max_ltc,
                min_interest_rate, max_interest_rate,
                contact_name, contact_email, contact_phone,
                notes, profile_summary,
                profile_embedding,
                last_scraped_at
            FROM capital_partners
            WHERE {' AND '.join(where_clauses)}
            LIMIT 200
        """
        try:
            result = await self.db.execute(text(sql), params)
            rows = result.fetchall()
            return [dict(r._mapping) for r in rows]
        except Exception as e:
            logger.error("hard_filter_failed", error=str(e))
            return []

    # ── Stage 2: Composite scoring ────────────────────────────────────────────

    async def _score_candidates(
        self,
        candidates: list[dict],
        deal_embedding: list[float],
        profile: DealProfile,
    ) -> list[MatchResult]:
        """
        Score each candidate using pgvector + rate proximity + geo specificity + recency.
        """
        if not candidates:
            return []

        # Batch vector similarity using pgvector
        sim_map = await self._batch_cosine_similarity(
            [str(c["id"]) for c in candidates],
            deal_embedding,
        )

        results = []
        for c in candidates:
            pid = str(c["id"])
            cosine_sim = sim_map.get(pid, 0.0)

            # Rate proximity score (how close is their typical rate to deal's target)
            rate_score = self._rate_proximity_score(
                deal_rate=profile.interest_rate,
                partner_min=c.get("min_interest_rate"),
                partner_max=c.get("max_interest_rate"),
            )

            # Geography specificity bonus (state-specific > nationwide)
            geo_score = self._geo_specificity_score(
                deal_state=profile.state,
                partner_geos=c.get("geographies") or [],
            )

            # Recency score (freshly scraped = higher confidence)
            recency_score = self._recency_score(c.get("last_scraped_at"))

            # Composite: cosine 60% + rate 20% + geo 10% + recency 10%
            match_score = (
                cosine_sim * 60.0 +
                rate_score * 20.0 +
                geo_score * 10.0 +
                recency_score * 10.0
            )

            results.append(MatchResult(
                partner_id=pid,
                partner_name=c["company_name"],
                partner_type=c["partner_type"],
                is_debt=bool(c.get("is_debt")),
                is_equity=bool(c.get("is_equity")),
                match_score=round(match_score, 1),
                cosine_similarity=round(cosine_sim, 4),
                hard_criteria_met=True,  # passed hard filter
                rate_score=round(rate_score, 3),
                geo_score=round(geo_score, 3),
                recency_score=round(recency_score, 3),
                contact_name=c.get("contact_name"),
                contact_email=c.get("contact_email"),
                contact_phone=c.get("contact_phone"),
                typical_rate_floor=c.get("min_interest_rate"),
                typical_rate_ceiling=c.get("max_interest_rate"),
                max_ltc=c.get("max_ltc"),
                product_types=list(c.get("product_types") or []),
                geographies=list(c.get("geographies") or []),
                website=c.get("website", ""),
                notes=c.get("notes", ""),
            ))

        return results

    async def _batch_cosine_similarity(
        self, partner_ids: list[str], deal_embedding: list[float]
    ) -> dict[str, float]:
        """
        Compute cosine similarity for all candidates in one pgvector query.
        Returns {partner_id: similarity_score}.
        """
        if not partner_ids:
            return {}
        try:
            id_list = ", ".join(f"'{pid}'" for pid in partner_ids)
            result = await self.db.execute(
                text(f"""
                    SELECT id::text,
                           1 - (profile_embedding <=> :embedding::vector) AS similarity
                    FROM capital_partners
                    WHERE id::text IN ({id_list})
                      AND profile_embedding IS NOT NULL
                """),
                {"embedding": str(deal_embedding)},
            )
            return {str(r.id): float(r.similarity) for r in result.fetchall()}
        except Exception as e:
            logger.warning("vector_sim_failed", error=str(e))
            return {}

    # ── Scoring sub-components ────────────────────────────────────────────────

    @staticmethod
    def _rate_proximity_score(
        deal_rate: float,
        partner_min: float | None,
        partner_max: float | None,
    ) -> float:
        """
        Score 0–1 based on how close deal's target rate is to partner's range.
        1.0 = deal rate is within range
        0.5 = deal rate is within 200 bps of range
        0.0 = deal rate is far outside range or no rate data
        """
        if not deal_rate:
            return 0.5  # neutral when no rate data
        if partner_min is None and partner_max is None:
            return 0.5
        lo = partner_min or 0.0
        hi = partner_max or 1.0
        if lo <= deal_rate <= hi:
            return 1.0
        gap = min(abs(deal_rate - lo), abs(deal_rate - hi))
        if gap <= 0.02:
            return 0.75
        if gap <= 0.05:
            return 0.40
        return 0.10

    @staticmethod
    def _geo_specificity_score(deal_state: str, partner_geos: list) -> float:
        """
        1.0 = partner explicitly lists deal's state
        0.7 = partner is nationwide
        0.5 = partner lists no geography (assume open)
        0.0 = partner lists states that don't include deal's state
        """
        if not partner_geos:
            return 0.5
        geos = [str(g).upper() for g in partner_geos]
        if deal_state and deal_state.upper() in geos:
            return 1.0
        if "NATIONWIDE" in geos or "NATIONAL" in geos:
            return 0.7
        if not deal_state:
            return 0.5
        return 0.0  # partner has explicit geographies that don't include deal's state

    @staticmethod
    def _recency_score(last_scraped_at) -> float:
        """Score based on how recently partner data was refreshed."""
        if last_scraped_at is None:
            return 0.3
        if isinstance(last_scraped_at, str):
            try:
                from dateutil import parser as dp
                last_scraped_at = dp.parse(last_scraped_at)
            except Exception:
                return 0.3
        now = datetime.now(timezone.utc)
        if last_scraped_at.tzinfo is None:
            last_scraped_at = last_scraped_at.replace(tzinfo=timezone.utc)
        days_old = (now - last_scraped_at).days
        if days_old <= 7:
            return 1.0
        if days_old <= 30:
            return 0.8
        if days_old <= 90:
            return 0.5
        return 0.2

    # ── Stage 3: Rationale generation ─────────────────────────────────────────

    async def _generate_rationales(
        self,
        results: list[MatchResult],
        profile: DealProfile,
        context_str: str = "",
    ) -> list[MatchResult]:
        """
        For each top match, use Claude to write a specific one-sentence rationale
        explaining exactly why this partner fits this deal.
        """
        if not results:
            return results

        partners_block = "\n".join(
            f"{i+1}. {r.partner_name} ({r.partner_type}): "
            f"products={r.product_types}, geos={r.geographies}, "
            f"rate={r.typical_rate_floor}-{r.typical_rate_ceiling}, "
            f"ltc_max={r.max_ltc}, score={r.match_score}"
            for i, r in enumerate(results)
        )

        prompt = f"""
Write a specific one-sentence match rationale for each capital partner against this deal.

DEAL PROFILE:
{profile.narrative}
- Product type: {profile.product_type}
- State: {profile.state}
- Total project cost: ${profile.total_project_cost:,.0f}
- Loan amount needed: ${profile.loan_amount:,.0f}
- LTC: {profile.loan_ltc_pct:.0%}
- Target interest rate: {profile.interest_rate:.1%}

{f"PRIOR INTELLIGENCE:{chr(10)}{context_str}" if context_str else ""}

PARTNERS TO EVALUATE:
{partners_block}

For each partner, write ONE sentence that:
1. Names a specific criterion that aligns (e.g. "covers NC multifamily", "LTC up to 70% matches request")
2. Notes the match score tier (strong/good/potential)
3. Does NOT use generic language like "good fit" or "suitable"

Return ONLY valid JSON array (no other text):
[
  {{"partner_index": 1, "rationale": "..."}},
  ...
]
"""
        try:
            rationale_list = await self._llm(prompt, purpose="match_rationale")
            if isinstance(rationale_list, list):
                for item in rationale_list:
                    idx = item.get("partner_index", 0) - 1
                    if 0 <= idx < len(results):
                        results[idx].match_rationale = item.get("rationale", "")
        except Exception as e:
            logger.warning("rationale_generation_failed", error=str(e))
            # Fall back to template rationale
            for r in results:
                r.match_rationale = (
                    f"{r.partner_name} covers "
                    f"{', '.join(r.geographies[:2]) or 'multiple markets'} "
                    f"for {', '.join(r.product_types[:2]) or 'various asset classes'} "
                    f"with match score {r.match_score:.0f}/100."
                )

        return results
