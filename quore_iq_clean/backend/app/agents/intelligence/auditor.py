"""
app/agents/intelligence/auditor.py

Self-Audit Engine
=================
Runs on every agent job in three phases:

  Phase 1 — Pre-flight validation
    Checks inputs before the agent does any work.
    Catches impossible values, contradictions, and missing required fields.
    On failure: raises PreFlightError immediately — no LLM tokens consumed.

  Phase 2 — Post-run sanity check
    Validates the agent's raw output dict against its Pydantic schema.
    Runs business rule validators defined in schemas.py.
    On schema failure: attempts one auto-correction via LLM.
    On persistent failure: raises PostRunError with structured details.

  Phase 3 — Confidence scoring
    Produces a 0.0–1.0 score based on:
      - How many inputs were inferred vs. user-provided
      - Whether any business rule thresholds were breached
      - Whether any retries were required
      - Whether all required data sources were available
    Attaches confidence score and audit notes to the output.

Usage (inside BaseAgent.execute):
    auditor = Auditor(agent_type="agent1", job_id=self.job_id)
    auditor.preflight(inputs)
    raw_output = await self._run(inputs)
    validated_output = await auditor.postrun(raw_output, inputs, llm_fn=self._llm_structured)
    # validated_output now has .confidence_score, .audit_notes, .confidence_level
"""
from __future__ import annotations

import json
from typing import Any, Callable, Coroutine

import structlog
from pydantic import ValidationError

from app.agents.intelligence.schemas import (
    ConfidenceLevel,
    ProformaOutput,
    CapitalMatchOutput,
    BidLevelingOutput,
    ScheduleOutput,
    VendorReportOutput,
    TermSheetAnalysisOutput,
)

logger = structlog.get_logger(__name__)

# Map agent type → its output schema class
OUTPUT_SCHEMAS = {
    "agent1": ProformaOutput,
    "agent2": CapitalMatchOutput,
    "agent3_bid": BidLevelingOutput,
    "agent3_schedule": ScheduleOutput,
    "agent4": VendorReportOutput,
    "agent5": TermSheetAnalysisOutput,
}


class PreFlightError(Exception):
    """Raised when inputs fail pre-flight validation. Job should be rejected."""
    def __init__(self, failures: list[str]):
        self.failures = failures
        super().__init__(f"Pre-flight failed: {'; '.join(failures)}")


class PostRunError(Exception):
    """Raised when output fails post-run validation after max retries."""
    def __init__(self, failures: list[str], raw_output: dict):
        self.failures = failures
        self.raw_output = raw_output
        super().__init__(f"Post-run validation failed: {'; '.join(failures)}")


# ─────────────────────────────────────────────────────────────────────────────
# Pre-flight rules per agent
# ─────────────────────────────────────────────────────────────────────────────

def _preflight_agent1(inputs: dict) -> list[str]:
    """Business rule checks for Agent 1 (Proforma) inputs."""
    failures = []
    unit_mix = inputs.get("unit_mix", [])

    if not unit_mix:
        failures.append("unit_mix is empty — at least one unit type required.")

    for row in unit_mix:
        if row.get("unit_count", 0) <= 0:
            failures.append(f"unit_count must be > 0 for '{row.get('unit_type', '?')}'")
        price = row.get("sale_price", 0)
        cost = row.get("cost_per_unit", 0)
        if price > 0 and cost > 0 and cost > price * 1.5:
            failures.append(
                f"Construction cost per unit (${cost:,.0f}) > 150% of sale price (${price:,.0f}) "
                f"for '{row.get('unit_type')}'. Verify inputs."
            )

    construction_start = inputs.get("construction_start_month", 1)
    construction_end = inputs.get("construction_end_month", 1)
    sale_start = inputs.get("sale_start_month", 1)
    if sale_start <= construction_end:
        failures.append(
            f"sale_start_month ({sale_start}) <= construction_end_month ({construction_end}). "
            "Units cannot close before construction ends."
        )

    loan_ltc = inputs.get("loan_ltc_pct", 0)
    if not (0.0 < loan_ltc <= 0.90):
        failures.append(f"loan_ltc_pct ({loan_ltc:.0%}) outside 0–90% range.")

    rate = inputs.get("loan_interest_rate", 0)
    if not (0.04 <= rate <= 0.25):
        failures.append(f"loan_interest_rate ({rate:.1%}) outside 4%–25% plausible range.")

    hold = inputs.get("hold_period_years")
    if hold is not None and not (1 <= hold <= 30):
        failures.append(f"hold_period_years ({hold}) outside 1–30 range.")

    return failures


def _preflight_agent2(inputs: dict) -> list[str]:
    """Business rule checks for Agent 2 (Capital Scout) inputs."""
    failures = []
    if not inputs.get("deal_id"):
        failures.append("deal_id is required.")
    if not inputs.get("partner_types"):
        failures.append("partner_types cannot be empty — specify at least one type.")
    max_r = inputs.get("max_results", 10)
    if not (1 <= max_r <= 50):
        failures.append(f"max_results ({max_r}) must be between 1 and 50.")
    return failures


def _preflight_agent3(inputs: dict) -> list[str]:
    """Business rule checks for Agent 3 (Construction) inputs."""
    failures = []
    mode = inputs.get("mode")
    if mode not in ("schedule", "bid_leveling", "both"):
        failures.append(f"mode must be 'schedule', 'bid_leveling', or 'both'. Got '{mode}'.")
    if mode in ("bid_leveling", "both"):
        docs = inputs.get("bid_document_ids", [])
        if not docs:
            failures.append("bid_document_ids required for bid_leveling mode.")
        if len(docs) > 5:
            failures.append(f"Maximum 5 GC bids allowed. Got {len(docs)}.")
    return failures


def _preflight_agent4(inputs: dict) -> list[str]:
    """Business rule checks for Agent 4 (Vendor Verification) inputs."""
    failures = []
    if not inputs.get("company_name", "").strip():
        failures.append("company_name is required.")
    vendor_type = inputs.get("vendor_type")
    allowed = {"gc", "subcontractor", "architect", "engineer", "owner_rep",
               "attorney", "broker", "appraiser", "other"}
    if vendor_type not in allowed:
        failures.append(f"vendor_type '{vendor_type}' not recognized. Allowed: {sorted(allowed)}")
    return failures


def _preflight_agent5(inputs: dict) -> list[str]:
    """Business rule checks for Agent 5 (Term Sheet) inputs."""
    failures = []
    if not inputs.get("document_id"):
        failures.append("document_id (term sheet) is required.")
    if not inputs.get("deal_id"):
        failures.append("deal_id is required.")
    return failures


PREFLIGHT_RULES = {
    "agent1": _preflight_agent1,
    "agent2": _preflight_agent2,
    "agent3": _preflight_agent3,
    "agent4": _preflight_agent4,
    "agent5": _preflight_agent5,
}


# ─────────────────────────────────────────────────────────────────────────────
# Auditor
# ─────────────────────────────────────────────────────────────────────────────

class Auditor:
    """
    Instantiated once per agent job.
    Tracks all validation state for confidence scoring.
    """

    MAX_RETRIES = 1  # one auto-correction attempt before escalating

    def __init__(self, agent_type: str, job_id: str):
        self.agent_type = agent_type
        self.job_id = job_id
        self.audit_notes: list[str] = []
        self.inferred_inputs: list[str] = []
        self._retried = False
        self._preflight_passed = False
        self.log = logger.bind(agent=agent_type, job_id=job_id)

    # ── Phase 1: Pre-flight ───────────────────────────────────────────────────

    def preflight(self, inputs: dict) -> None:
        """
        Validate inputs before the agent runs.
        Raises PreFlightError if any business rules are violated.
        Records inferred inputs for confidence scoring.
        """
        rule_fn = PREFLIGHT_RULES.get(self.agent_type)
        failures = rule_fn(inputs) if rule_fn else []

        # Track inferred inputs
        if self.agent_type == "agent1":
            inferred_fields = [
                "construction_cost_psf", "exit_cap_rate", "vacancy_pct",
                "opex_pct_egi", "rent_growth_pct_yr"
            ]
            for field in inferred_fields:
                val = inputs.get(field)
                if val is None:
                    self.inferred_inputs.append(field)
                    self.audit_notes.append(f"'{field}' not provided — will be inferred from benchmarks.")

        if failures:
            self.log.warning("preflight_failed", failures=failures)
            raise PreFlightError(failures)

        self._preflight_passed = True
        self.log.info("preflight_passed", inferred_count=len(self.inferred_inputs))

    # ── Phase 2: Post-run validation ─────────────────────────────────────────

    async def postrun(
        self,
        raw_output: dict,
        inputs: dict,
        llm_fn: Callable[..., Coroutine] | None = None,
        schema_key: str | None = None,
    ) -> dict:
        """
        Validate the agent's raw output.
        If validation fails, attempt one LLM-based auto-correction.
        Returns the validated (and potentially corrected) output dict
        with confidence_score and audit_notes injected.
        """
        key = schema_key or self.agent_type
        schema_cls = OUTPUT_SCHEMAS.get(key)

        if schema_cls is None:
            # No schema defined — pass through with medium confidence
            self.audit_notes.append(f"No schema defined for '{key}' — output not validated.")
            raw_output["confidence_score"] = 0.6
            raw_output["confidence_level"] = ConfidenceLevel.MEDIUM
            raw_output["audit_notes"] = self.audit_notes
            return raw_output

        validated, errors = self._try_validate(raw_output, schema_cls)

        if validated:
            self.log.info("postrun_passed")
            return self._inject_confidence(raw_output)

        # First attempt failed — try auto-correction if LLM is available
        if errors and llm_fn and not self._retried:
            self._retried = True
            self.audit_notes.append(f"Post-run validation failed ({len(errors)} errors). Attempting auto-correction.")
            self.log.warning("postrun_failed_retrying", errors=errors)
            corrected = await self._auto_correct(raw_output, errors, inputs, llm_fn, schema_cls)
            validated2, errors2 = self._try_validate(corrected, schema_cls)
            if validated2:
                self.audit_notes.append("Auto-correction succeeded.")
                self.log.info("postrun_corrected")
                return self._inject_confidence(corrected)
            else:
                self.log.error("postrun_correction_failed", errors=errors2)
                raise PostRunError(errors2, corrected)
        else:
            raise PostRunError(errors, raw_output)

    @staticmethod
    def _try_validate(output: dict, schema_cls) -> tuple[bool, list[str]]:
        try:
            schema_cls.model_validate(output)
            return True, []
        except ValidationError as e:
            errors = []
            for err in e.errors():
                loc = " → ".join(str(x) for x in err["loc"])
                errors.append(f"[{loc}] {err['msg']}")
            return False, errors

    async def _auto_correct(
        self,
        raw_output: dict,
        errors: list[str],
        inputs: dict,
        llm_fn: Callable,
        schema_cls,
    ) -> dict:
        """
        Ask the LLM to fix its own output given the specific validation errors.
        """
        schema_summary = schema_cls.model_json_schema()
        prompt = f"""
You produced a structured output that failed validation. Fix it.

VALIDATION ERRORS:
{json.dumps(errors, indent=2)}

ORIGINAL OUTPUT (broken):
{json.dumps(raw_output, indent=2, default=str)}

ORIGINAL INPUTS:
{json.dumps(inputs, indent=2, default=str)}

SCHEMA (what the output must match):
{json.dumps(schema_summary, indent=2)}

Rules:
- Fix ONLY the fields that caused validation errors.
- Do not change correct fields.
- Ensure all business rules pass (sources = uses, counts match, etc.).
- Return the complete corrected output as valid JSON.
"""
        corrected = await llm_fn(prompt)
        return corrected

    # ── Phase 3: Confidence scoring ───────────────────────────────────────────

    def _inject_confidence(self, output: dict) -> dict:
        """Compute and inject confidence score and level into the output dict."""
        score = self._compute_confidence()
        level = (
            ConfidenceLevel.HIGH   if score >= 0.80 else
            ConfidenceLevel.MEDIUM if score >= 0.55 else
            ConfidenceLevel.LOW
        )
        output["confidence_score"] = score
        output["confidence_level"] = level
        output["inferred_inputs"] = self.inferred_inputs
        output["audit_notes"] = self.audit_notes

        if level == ConfidenceLevel.LOW:
            self.audit_notes.append(
                f"Low confidence ({score:.0%}). Results should be reviewed before using in capital outreach."
            )
        self.log.info("confidence_scored", score=score, level=level)
        return output

    def _compute_confidence(self) -> float:
        score = 1.0

        # Deduct for inferred inputs (each missing input = -5%)
        score -= len(self.inferred_inputs) * 0.05

        # Deduct for auto-retry
        if self._retried:
            score -= 0.15

        # Deduct for audit notes that indicate warnings
        warning_notes = [n for n in self.audit_notes if any(
            w in n.lower() for w in ["warning", "unusual", "verify", "check", "inconsistent"]
        )]
        score -= len(warning_notes) * 0.05

        return max(0.0, min(1.0, score))

    # ── Utility: register an audit note from within the agent ─────────────────

    def note(self, message: str) -> None:
        """Called by agents to attach domain-specific audit notes."""
        self.audit_notes.append(message)

    def flag_inferred(self, field_name: str, value: Any, source: str) -> None:
        """Called by the benchmark inference layer when it fills in a missing input."""
        self.inferred_inputs.append(field_name)
        self.audit_notes.append(
            f"'{field_name}' inferred as {value} from {source}."
        )
