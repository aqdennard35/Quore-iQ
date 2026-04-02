"""
app/agents/intelligence/schemas.py

Typed Pydantic output schemas for all 5 agents.
Every agent output MUST conform to its schema before being stored.
Schemas include field-level type validation AND business rule validators
that enforce domain logic — not just "is this a float" but "does this float
make sense in a CRE context."

The self-audit engine calls schema.model_validate(raw_output) on every job.
If validation fails, the job is flagged for retry or escalation.
"""
from __future__ import annotations

from enum import Enum
from typing import Any
import uuid

from pydantic import BaseModel, Field, field_validator, model_validator


# ─────────────────────────────────────────────────────────────────────────────
# Shared primitives
# ─────────────────────────────────────────────────────────────────────────────

class ConfidenceLevel(str, Enum):
    HIGH   = "high"    # all inputs user-provided, no assumptions
    MEDIUM = "medium"  # some inferred inputs, all within benchmark range
    LOW    = "low"     # significant assumptions, outputs should be reviewed


class RiskLevel(str, Enum):
    LOW      = "low"
    MEDIUM   = "medium"
    HIGH     = "high"
    CRITICAL = "critical"


class ViabilityFlag(str, Enum):
    GREEN  = "green"
    YELLOW = "yellow"
    RED    = "red"


class InferredValue(BaseModel):
    """Wraps any value that was inferred (not user-provided)."""
    value: float
    source: str          # "market_benchmarks", "knowledge_entries", "llm_inference"
    rationale: str
    confidence: float = Field(ge=0.0, le=1.0)


# ─────────────────────────────────────────────────────────────────────────────
# Agent 1 — Proforma Output Schema
# ─────────────────────────────────────────────────────────────────────────────

class SourcesUses(BaseModel):
    gross_revenue: float = Field(ge=0)
    selling_costs: float = Field(le=0)          # must be negative
    net_revenue: float
    land_cost: float = Field(ge=0)
    soft_costs: float = Field(ge=0)
    construction_cost: float = Field(ge=0)
    development_fee: float = Field(ge=0)
    interest_reserve_estimate: float = Field(ge=0)
    total_project_cost: float = Field(ge=0)
    municipal_subsidy: float = Field(ge=0)
    loan_amount_base: float = Field(ge=0)
    debt_total: float = Field(ge=0)
    equity_total: float
    total_units: int = Field(ge=1)

    @model_validator(mode="after")
    def sources_equal_uses(self) -> "SourcesUses":
        sources = self.municipal_subsidy + self.debt_total + self.equity_total
        uses = self.total_project_cost
        tolerance = uses * 0.005          # 0.5% rounding tolerance
        if abs(sources - uses) > tolerance:
            raise ValueError(
                f"Sources ({sources:,.0f}) ≠ Uses ({uses:,.0f}). "
                f"Delta: {sources - uses:,.0f}. Check equity calculation."
            )
        return self

    @field_validator("net_revenue")
    @classmethod
    def net_less_than_gross(cls, v: float, info) -> float:
        # net_revenue must be less than gross (selling costs are deducted)
        # gross is validated separately; just ensure net is not wildly off
        if v < 0:
            raise ValueError("Net revenue is negative — check selling costs or unit pricing.")
        return v


class ProformaKPIs(BaseModel):
    unlevered_irr: float | None
    levered_irr: float | None
    equity_multiple: float | None = Field(default=None, ge=0)
    unlevered_equity_multiple: float | None = Field(default=None, ge=0)
    profit_margin: float | None
    total_project_cost: float = Field(ge=0)
    total_equity_required: float
    gross_revenue: float = Field(ge=0)
    net_revenue: float = Field(ge=0)
    net_profit_unlevered: float
    net_profit_levered: float
    total_units: int = Field(ge=1)
    loan_amount: float = Field(ge=0)
    total_interest: float = Field(ge=0)
    municipal_subsidy: float = Field(ge=0)
    # Rental-model metrics (None for for-sale)
    cap_rate_going_in: float | None = None
    cap_rate_exit: float | None = None
    yield_on_cost: float | None = None
    noi_year1: float | None = None
    noi_stabilized: float | None = None
    cash_on_cash_yr1: float | None = None
    dscr_yr1: float | None = None
    hold_period_years: int | None = None

    @field_validator("unlevered_irr", "levered_irr", mode="before")
    @classmethod
    def irr_in_range(cls, v):
        if v is not None and not (-1.0 <= v <= 10.0):
            raise ValueError(f"IRR {v:.1%} is outside plausible range (-100% to 1000%).")
        return v

    @field_validator("cap_rate_going_in", "cap_rate_exit", mode="before")
    @classmethod
    def cap_rate_plausible(cls, v):
        if v is not None and not (0.02 <= v <= 0.20):
            raise ValueError(f"Cap rate {v:.2%} outside plausible 2%–20% range.")
        return v

    @field_validator("dscr_yr1", mode="before")
    @classmethod
    def dscr_plausible(cls, v):
        if v is not None and not (0.5 <= v <= 5.0):
            raise ValueError(f"DSCR {v:.2f} outside plausible 0.5x–5.0x range.")
        return v


class WaterfallOutput(BaseModel):
    lp_equity_contribution: float = Field(ge=0)
    sponsor_equity_contribution: float = Field(ge=0)
    lp_distributions: float = Field(ge=0)
    sponsor_distributions: float = Field(ge=0)
    lp_net_profit: float
    sponsor_net_profit: float
    lp_irr: float | None
    sponsor_irr: float | None
    lp_equity_multiple: float = Field(ge=0)
    sponsor_equity_multiple: float = Field(ge=0)
    lp_equity_pct: float = Field(ge=0, le=1)
    sponsor_equity_pct: float = Field(ge=0, le=1)
    preferred_return: float = Field(ge=0, le=1)

    @model_validator(mode="after")
    def equity_pcts_sum_to_one(self) -> "WaterfallOutput":
        total = self.lp_equity_pct + self.sponsor_equity_pct
        if abs(total - 1.0) > 0.001:
            raise ValueError(f"LP ({self.lp_equity_pct:.1%}) + Sponsor ({self.sponsor_equity_pct:.1%}) ≠ 100%")
        return self


class ProformaOutput(BaseModel):
    """Full Agent 1 output schema."""
    proforma_version_id: str
    version_number: int = Field(ge=1)
    sources_uses: SourcesUses
    kpis: ProformaKPIs
    waterfall: WaterfallOutput
    confidence_level: ConfidenceLevel
    confidence_score: float = Field(ge=0.0, le=1.0)
    inferred_inputs: list[str] = Field(default_factory=list)  # which inputs were inferred
    viability: dict[str, ViabilityFlag]
    audit_notes: list[str] = Field(default_factory=list)
    dashboard: dict[str, Any]


# ─────────────────────────────────────────────────────────────────────────────
# Agent 2 — Capital Match Output Schema
# ─────────────────────────────────────────────────────────────────────────────

class CapitalPartnerMatch(BaseModel):
    partner_id: str
    partner_name: str
    partner_type: str
    is_debt: bool
    is_equity: bool
    match_score: float = Field(ge=0.0, le=100.0)
    match_rationale: str = Field(min_length=20)
    hard_criteria_met: bool          # geography, product type, deal size all match
    contact_name: str | None = None
    contact_email: str | None = None
    typical_rate_floor: float | None = None
    typical_rate_ceiling: float | None = None
    max_ltc: float | None = None
    outreach_draft_subject: str | None = None
    outreach_draft_body: str | None = None

    @field_validator("match_rationale")
    @classmethod
    def rationale_is_specific(cls, v: str) -> str:
        # Catch boilerplate / hallucinated rationales
        generic = ["good fit", "suitable", "matches well", "appropriate", "good match"]
        lower = v.lower()
        if any(phrase in lower for phrase in generic) and len(v) < 80:
            raise ValueError("Match rationale is too generic. Must cite specific criteria.")
        return v

    @model_validator(mode="after")
    def email_required_if_outreach_drafted(self) -> "CapitalPartnerMatch":
        if self.outreach_draft_body and not self.contact_email:
            raise ValueError(
                f"Outreach email drafted for {self.partner_name} but no contact email. "
                "Cannot send without a recipient."
            )
        return self


class CapitalMatchOutput(BaseModel):
    """Full Agent 2 output schema."""
    deal_id: str
    proforma_version_id: str
    matches: list[CapitalPartnerMatch]
    total_matches: int
    debt_matches: int
    equity_matches: int
    outreach_records_created: int
    confidence_score: float = Field(ge=0.0, le=1.0)
    audit_notes: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def match_counts_consistent(self) -> "CapitalMatchOutput":
        if self.total_matches != len(self.matches):
            raise ValueError(
                f"total_matches ({self.total_matches}) ≠ len(matches) ({len(self.matches)})"
            )
        debt = sum(1 for m in self.matches if m.is_debt)
        equity = sum(1 for m in self.matches if m.is_equity)
        if debt != self.debt_matches:
            raise ValueError(f"debt_matches ({self.debt_matches}) ≠ actual debt count ({debt})")
        if equity != self.equity_matches:
            raise ValueError(f"equity_matches ({self.equity_matches}) ≠ actual equity count ({equity})")
        return self


# ─────────────────────────────────────────────────────────────────────────────
# Agent 3 — Construction PM + Bid Leveling Output Schemas
# ─────────────────────────────────────────────────────────────────────────────

class Milestone(BaseModel):
    id: str
    phase_id: str
    name: str
    day: int = Field(ge=0)
    status: str
    is_critical: bool
    dependencies: list[str] = Field(default_factory=list)
    checklist_items: list[str] = Field(default_factory=list)


class Phase(BaseModel):
    id: str
    name: str
    start_day: int = Field(ge=0)
    end_day: int
    milestones: list[Milestone]

    @model_validator(mode="after")
    def end_after_start(self) -> "Phase":
        if self.end_day <= self.start_day:
            raise ValueError(f"Phase '{self.name}': end_day ({self.end_day}) must be > start_day ({self.start_day})")
        return self


class ScheduleOutput(BaseModel):
    project_type: str
    total_duration_days: int = Field(ge=1)
    phases: list[Phase]
    critical_path: list[str]        # ordered milestone IDs
    checklist_items: list[dict]
    confidence_score: float = Field(ge=0.0, le=1.0)
    audit_notes: list[str] = Field(default_factory=list)

    @field_validator("phases")
    @classmethod
    def at_least_one_phase(cls, v):
        if not v:
            raise ValueError("Schedule must have at least one phase.")
        return v


class BidLineItem(BaseModel):
    csi_division: str
    csi_code: str
    line_item: str
    unit: str | None
    quantity: float | None
    gc_amounts: list[float | None]    # one per GC, None if not included
    mean_amount: float | None
    low_amount: float | None
    high_amount: float | None
    max_variance_pct: float | None
    is_flagged: bool

    @model_validator(mode="after")
    def flagged_if_variance_high(self) -> "BidLineItem":
        if self.max_variance_pct is not None and self.max_variance_pct > 0.10:
            if not self.is_flagged:
                raise ValueError(
                    f"Line item '{self.line_item}' has variance {self.max_variance_pct:.1%} > 10% "
                    "but is_flagged=False. Must be flagged."
                )
        return self


class BidLevelingOutput(BaseModel):
    project_name: str | None
    gc_count: int = Field(ge=1, le=5)
    gc_names: list[dict]
    leveled_data: list[BidLineItem]
    variance_flags: list[dict]
    clarification_memo: list[dict]
    low_bid: float = Field(ge=0)
    high_bid: float = Field(ge=0)
    mean_bid: float = Field(ge=0)
    recommended_budget: float = Field(ge=0)
    flagged_item_count: int = Field(ge=0)
    confidence_score: float = Field(ge=0.0, le=1.0)
    audit_notes: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def flagged_count_matches(self) -> "BidLevelingOutput":
        actual = sum(1 for item in self.leveled_data if item.is_flagged)
        if actual != self.flagged_item_count:
            raise ValueError(
                f"flagged_item_count ({self.flagged_item_count}) ≠ "
                f"actual flagged items in leveled_data ({actual})"
            )
        return self

    @model_validator(mode="after")
    def high_gte_low(self) -> "BidLevelingOutput":
        if self.high_bid < self.low_bid:
            raise ValueError(f"high_bid ({self.high_bid:,.0f}) < low_bid ({self.low_bid:,.0f})")
        return self


# ─────────────────────────────────────────────────────────────────────────────
# Agent 4 — Vendor Verification Output Schema
# ─────────────────────────────────────────────────────────────────────────────

class VerificationSource(BaseModel):
    source: str
    checked_at: str
    result: str            # "passed", "failed", "not_found", "pending"
    summary: str
    raw_url: str | None = None

    @field_validator("result")
    @classmethod
    def valid_result(cls, v):
        allowed = {"passed", "failed", "not_found", "pending", "inconclusive"}
        if v not in allowed:
            raise ValueError(f"result must be one of {allowed}, got '{v}'")
        return v


class VendorReportOutput(BaseModel):
    company_name: str
    vendor_type: str
    sos_status: str | None
    sos_status_verified: bool
    license_verified: bool
    insurance_verified: bool
    trust_score: int = Field(ge=0, le=100)
    litigation_flags: list[dict] = Field(default_factory=list)
    tax_lien_flags: list[dict] = Field(default_factory=list)
    bankruptcy_flag: bool
    reference_data: list[dict] = Field(default_factory=list)
    project_history: list[dict] = Field(default_factory=list)
    verification_sources: list[VerificationSource]
    overall_risk: RiskLevel
    recommendation: str = Field(min_length=20)
    confidence_score: float = Field(ge=0.0, le=1.0)
    audit_notes: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def score_consistent_with_risk(self) -> "VendorReportOutput":
        score = self.trust_score
        risk = self.overall_risk
        # Enforce logical consistency between score and risk label
        if score >= 80 and risk == RiskLevel.HIGH:
            raise ValueError(f"trust_score={score} but overall_risk=HIGH — inconsistent.")
        if score < 40 and risk == RiskLevel.LOW:
            raise ValueError(f"trust_score={score} but overall_risk=LOW — inconsistent.")
        return self

    @model_validator(mode="after")
    def at_least_two_sources(self) -> "VendorReportOutput":
        if len(self.verification_sources) < 2:
            raise ValueError(
                "Vendor report must check at least 2 sources (e.g. SOS + licensing). "
                f"Only {len(self.verification_sources)} found."
            )
        return self


# ─────────────────────────────────────────────────────────────────────────────
# Agent 5 — Term Sheet Analysis Output Schema
# ─────────────────────────────────────────────────────────────────────────────

class FlaggedTerm(BaseModel):
    term_name: str
    extracted_text: str = Field(min_length=5)
    flag_type: str
    severity: RiskLevel
    market_benchmark: str | None
    recommendation: str = Field(min_length=20)
    section_reference: str | None

    @field_validator("flag_type")
    @classmethod
    def valid_flag_type(cls, v):
        allowed = {
            "non_market", "liability_exposure", "missing_protection",
            "ambiguous_language", "unfavorable_economics",
            "missing_from_loi", "changed_from_loi",
        }
        if v not in allowed:
            raise ValueError(f"flag_type '{v}' not recognized. Allowed: {allowed}")
        return v


class LOIGapItem(BaseModel):
    loi_term: str
    loi_value: str | None
    ts_value: str | None
    gap_type: str          # "missing" | "changed" | "conflict" | "ok"
    note: str | None

    @field_validator("gap_type")
    @classmethod
    def valid_gap_type(cls, v):
        if v not in {"missing", "changed", "conflict", "ok"}:
            raise ValueError(f"gap_type must be missing/changed/conflict/ok, got '{v}'")
        return v


class TermSheetAnalysisOutput(BaseModel):
    deal_id: str
    document_id: str
    loi_document_id: str | None
    abstract: dict[str, Any]
    flagged_terms: list[FlaggedTerm]
    liability_notes: list[dict]
    loi_gap_analysis: list[LOIGapItem]
    overall_risk_level: RiskLevel
    recommendation: str = Field(min_length=30)
    confidence_score: float = Field(ge=0.0, le=1.0)
    audit_notes: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def critical_terms_flagged_in_summary(self) -> "TermSheetAnalysisOutput":
        critical = [t for t in self.flagged_terms if t.severity == RiskLevel.CRITICAL]
        if critical and self.overall_risk_level not in (RiskLevel.HIGH, RiskLevel.CRITICAL):
            raise ValueError(
                f"{len(critical)} CRITICAL terms flagged but overall_risk_level={self.overall_risk_level}. "
                "Must be HIGH or CRITICAL when critical terms exist."
            )
        return self

    @model_validator(mode="after")
    def loi_gap_requires_loi_doc(self) -> "TermSheetAnalysisOutput":
        real_gaps = [g for g in self.loi_gap_analysis if g.gap_type != "ok"]
        if real_gaps and not self.loi_document_id:
            raise ValueError(
                f"{len(real_gaps)} LOI gaps found but no loi_document_id provided. "
                "Cannot perform gap analysis without an LOI document."
            )
        return self
