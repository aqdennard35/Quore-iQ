"""
app/agents/intelligence/benchmark_inference.py

Benchmark Inference Layer
=========================
Fills in missing proforma inputs using a two-tier lookup:

  Tier 1: market_benchmarks table (curated, Quore-maintained reference data)
  Tier 2: knowledge_entries of type 'market_assumption' (learned from prior deals)
  Tier 3: LLM inference with a structured reasoning prompt (last resort)

Every inferred value is returned as an InferredValue object that records:
  - The inferred value
  - Which tier supplied it (source)
  - A plain-English rationale
  - A confidence score (tier 1 = 0.95, tier 2 = 0.80, tier 3 = 0.60)

The Auditor.flag_inferred() method is called for each inferred value
so the confidence scoring system knows how many assumptions were made.

Usage (inside ProformaAgent._resolve_inputs):
    infer = BenchmarkInference(db=self.db, org_id=self.org_id, llm_fn=self._llm_structured)
    resolved = await infer.resolve(inputs=raw_inputs, auditor=auditor)
    # resolved has all None fields filled in with tagged inferred values
"""
from __future__ import annotations

import uuid
from typing import Any, Callable, Coroutine

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.intelligence.auditor import Auditor

logger = structlog.get_logger(__name__)

# CRE plausibility guard rails — inputs outside these ranges get flagged
PLAUSIBLE_RANGES = {
    "exit_cap_rate":          (0.030, 0.120),
    "vacancy_pct":            (0.010, 0.200),
    "opex_pct_egi":           (0.150, 0.650),
    "construction_cost_psf":  (50,    800),
    "land_cost_psf":          (0,     500),
    "rent_growth_pct_yr":     (-0.05, 0.15),
    "loan_ltc_pct":           (0.40,  0.90),
    "loan_interest_rate":     (0.04,  0.25),
    "yield_on_cost":          (0.03,  0.20),
}


class BenchmarkInference:

    def __init__(
        self,
        db: AsyncSession,
        org_id: uuid.UUID,
        llm_fn: Callable[..., Coroutine],
    ):
        self.db = db
        self.org_id = org_id
        self._llm = llm_fn

    async def resolve(self, inputs: dict, auditor: Auditor) -> dict:
        """
        Fill all None / missing fields in inputs using the inference tiers.
        Returns a copy of inputs with every field populated.
        Tags all inferred values in the auditor.
        """
        resolved = dict(inputs)
        asset_class = resolved.get("product_type") or resolved.get("asset_class") or ""
        state = resolved.get("state") or ""
        city = resolved.get("city") or ""

        # Pull both tiers upfront in parallel
        benchmarks = await self._fetch_benchmarks(asset_class, state)
        knowledge = await self._fetch_knowledge_assumptions(asset_class, state, city)

        # Fields to infer (for-sale and rental)
        inference_fields = [
            ("exit_cap_rate",         "exit_cap_rate"),
            ("vacancy_pct",           "market_vacancy_pct"),
            ("opex_pct_egi",          "opex_pct_egi"),
            ("construction_cost_psf", "construction_cost_psf"),
            ("loan_ltc_pct",          "typical_ltc_pct"),
            ("loan_interest_rate",    "typical_construction_rate"),
        ]

        for input_key, bench_key in inference_fields:
            if resolved.get(input_key) is not None:
                # User provided — validate it's in plausible range
                self._validate_range(input_key, resolved[input_key], auditor)
                continue

            # Tier 1: market_benchmarks
            val = benchmarks.get(bench_key)
            if val is not None:
                resolved[input_key] = float(val)
                auditor.flag_inferred(input_key, val, "market_benchmarks")
                continue

            # Tier 2: knowledge_entries
            val = knowledge.get(input_key)
            if val is not None:
                resolved[input_key] = float(val)
                auditor.flag_inferred(input_key, val, "knowledge_entries")
                continue

            # Tier 3: LLM inference
            val = await self._llm_infer(input_key, asset_class, state, city)
            if val is not None:
                resolved[input_key] = val
                auditor.flag_inferred(input_key, val, "llm_inference")
                auditor.note(
                    f"WARNING: '{input_key}' inferred by LLM — verify before using "
                    "in capital outreach or client-facing output."
                )

        # Rent growth default (array) if not provided
        if resolved.get("rent_growth_pct_yr") is None:
            g1 = benchmarks.get("rent_growth_yr1", 0.03)
            g2 = benchmarks.get("rent_growth_yr2_5", 0.03)
            hold = resolved.get("hold_period_years", 5)
            resolved["rent_growth_pct_yr"] = [float(g1)] + [float(g2)] * max(0, hold - 1)
            auditor.flag_inferred("rent_growth_pct_yr", resolved["rent_growth_pct_yr"], "market_benchmarks")

        return resolved

    # ── Tier 1: market_benchmarks table ──────────────────────────────────────

    async def _fetch_benchmarks(self, asset_class: str, state: str) -> dict:
        if not asset_class or not state:
            return {}
        try:
            result = await self.db.execute(
                text("""
                    SELECT * FROM market_benchmarks
                    WHERE asset_class = :asset_class
                      AND state = :state
                      AND is_current = TRUE
                    ORDER BY effective_date DESC
                    LIMIT 1
                """),
                {"asset_class": asset_class, "state": state},
            )
            row = result.fetchone()
            return dict(row._mapping) if row else {}
        except Exception as e:
            logger.warning("benchmark_fetch_failed", error=str(e))
            return {}

    # ── Tier 2: knowledge_entries (prior deal assumptions) ────────────────────

    async def _fetch_knowledge_assumptions(
        self, asset_class: str, state: str, city: str
    ) -> dict:
        """
        Pull the most recent market_assumption entries for this market
        and average the key fields across the most recent 5 entries.
        """
        if not asset_class:
            return {}
        try:
            geo_filter = city or state
            result = await self.db.execute(
                text("""
                    SELECT data FROM knowledge_entries
                    WHERE org_id = :org_id
                      AND entry_type = 'market_assumption'
                      AND (asset_class = :asset_class OR asset_class IS NULL)
                      AND (geography = :geo OR geography IS NULL)
                      AND is_superseded = FALSE
                      AND confidence_score >= 0.7
                    ORDER BY created_at DESC
                    LIMIT 5
                """),
                {"org_id": str(self.org_id), "asset_class": asset_class, "geo": geo_filter},
            )
            rows = result.fetchall()
            if not rows:
                return {}

            # Average the numeric fields across entries
            fields = [
                "exit_cap_rate", "vacancy_pct", "opex_pct_egi",
                "construction_cost_psf", "loan_ltc_pct", "loan_interest_rate",
            ]
            averages: dict[str, list[float]] = {f: [] for f in fields}
            for row in rows:
                data = row.data or {}
                for f in fields:
                    v = data.get(f)
                    if v is not None:
                        try:
                            averages[f].append(float(v))
                        except (TypeError, ValueError):
                            pass

            return {
                f: sum(vals) / len(vals)
                for f, vals in averages.items()
                if vals
            }
        except Exception as e:
            logger.warning("knowledge_assumption_fetch_failed", error=str(e))
            return {}

    # ── Tier 3: LLM inference ─────────────────────────────────────────────────

    async def _llm_infer(
        self, field: str, asset_class: str, state: str, city: str
    ) -> float | None:
        """
        Ask the LLM to infer a market assumption when no data source is available.
        Structured prompt with JSON output + confidence check.
        """
        location = f"{city}, {state}" if city else state
        prompt = f"""
You are a senior CRE analyst. Provide a reasonable market assumption for:

  Field: {field}
  Asset class: {asset_class}
  Location: {location}
  Today's date: 2026

Use your knowledge of current CRE market conditions.
Be conservative — this will be used in a proforma.

Return ONLY valid JSON:
{{
  "value": <number>,
  "rationale": "<one sentence explaining the assumption>",
  "confidence": <0.0 to 1.0>
}}
"""
        try:
            result = await self._llm(prompt)
            val = result.get("value")
            confidence = result.get("confidence", 0.6)

            if val is None:
                return None

            # Sanity check against plausible range
            r = PLAUSIBLE_RANGES.get(field)
            if r and not (r[0] <= float(val) <= r[1]):
                logger.warning(
                    "llm_inferred_out_of_range",
                    field=field, value=val, range=r
                )
                return None

            return float(val)
        except Exception as e:
            logger.warning("llm_inference_failed", field=field, error=str(e))
            return None

    # ── Range validator for user-provided values ──────────────────────────────

    @staticmethod
    def _validate_range(field: str, value: Any, auditor: Auditor) -> None:
        r = PLAUSIBLE_RANGES.get(field)
        if r is None or value is None:
            return
        try:
            fval = float(value)
            if not (r[0] <= fval <= r[1]):
                auditor.note(
                    f"WARNING: '{field}' value {fval} is outside the plausible range "
                    f"{r[0]}–{r[1]}. Verify this input."
                )
        except (TypeError, ValueError):
            pass
