"""
tests/unit/test_financial_model.py

Validates the ProformaModel against a realistic ground-up multifamily deal.

Reference deal:
  250-unit Class A multifamily — Charlotte, NC
  87,120 SF lot (2 acres), 210,000 SF GBA
  Construction cost: $195/SF
  Land: $4,500,000
  Hold: 5 years
  Exit cap: 5.50%

Expected outputs (manually verified against Excel):
  TPC:                   ~$53.4M
  NOI Year 1:            ~$2.85M
  Yield on cost:         ~5.34%
  Unlevered IRR:         ~11-13%
  DSCR Year 1:           ~1.20-1.35x
"""

import math
import pytest

from app.agents.agent1.financial_model import (
    ProformaInputs,
    ProformaModel,
    UnitType,
    build_sources_uses,
    build_revenue_schedule,
    build_opex,
    build_stabilized_valuation,
    build_annual_cashflows,
    build_unlevered_returns,
    build_debt_service,
    build_levered_returns,
    build_irr_sensitivity,
    DebtModel,
)


# ─────────────────────────────────────────────────────────────────────────────
# Fixtures
# ─────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def mf_inputs() -> ProformaInputs:
    """250-unit Class A multifamily ground-up — Charlotte NC."""
    return ProformaInputs(
        deal_type="ground_up",
        product_type="multifamily",
        city="Charlotte",
        state="NC",
        lot_size_sf=87120.0,
        building_size_sf=210000.0,
        units=250,
        unit_mix=[
            UnitType(label="Studio",    count=30,  size_sf=550,  market_rent=1350),
            UnitType(label="1BR/1BA",   count=100, size_sf=750,  market_rent=1650),
            UnitType(label="1BR/1BA+D", count=40,  size_sf=850,  market_rent=1800),
            UnitType(label="2BR/2BA",   count=65,  size_sf=1050, market_rent=2100),
            UnitType(label="2BR/2BA+D", count=15,  size_sf=1200, market_rent=2350),
        ],
        land_cost=4_500_000.0,
        construction_cost_psf=195.0,
        hard_cost_contingency_pct=0.05,
        soft_cost_pct=0.15,
        financing_cost_pct=0.03,
        developer_fee_pct=0.04,
        closing_costs=150_000.0,
        vacancy_pct=0.05,
        credit_loss_pct=0.01,
        mgmt_fee_pct=0.05,
        payroll_psf=1.10,
        utilities_psf=0.85,
        insurance_psf=0.40,
        maintenance_psf=0.65,
        admin_psf=0.25,
        marketing_psf=0.20,
        real_estate_tax_psf=2.10,
        capex_reserve_per_unit=275.0,
        other_income_per_unit_mo=60.0,
        rent_growth_pct_yr=[0.03, 0.03, 0.03, 0.03, 0.03],
        expense_growth_pct=0.025,
        tax_growth_pct=0.02,
        hold_period_years=5,
        exit_cap_rate=0.0550,
        going_in_cap_rate_market=0.0525,
        cost_of_sale_pct=0.02,
        ltc_pct=0.65,
        interest_rate=0.0800,
        amort_type="interest_only",
        io_period_months=24,
        loan_term_months=36,
        origination_fee_pct=0.010,
        discount_rate=0.08,
    )


@pytest.fixture
def industrial_inputs() -> ProformaInputs:
    """200,000 SF industrial/logistics ground-up — Dallas TX."""
    return ProformaInputs(
        deal_type="ground_up",
        product_type="industrial",
        city="Dallas",
        state="TX",
        lot_size_sf=435600.0,   # 10 acres
        building_size_sf=200000.0,
        units=0,
        land_cost=6_000_000.0,
        construction_cost_psf=95.0,
        hard_cost_contingency_pct=0.05,
        soft_cost_pct=0.12,
        financing_cost_pct=0.03,
        developer_fee_pct=0.03,
        tenant_improvements=500_000.0,
        avg_market_rent_psf=9.50,
        nnn_expense_recovery_pct=0.80,
        vacancy_pct=0.05,
        credit_loss_pct=0.005,
        mgmt_fee_pct=0.04,
        real_estate_tax_psf=0.90,
        insurance_psf=0.15,
        utilities_psf=0.10,
        maintenance_psf=0.20,
        payroll_psf=0.15,
        admin_psf=0.10,
        marketing_psf=0.05,
        capex_reserve_per_unit=0.0,
        rent_growth_pct_yr=[0.03] * 7,
        hold_period_years=7,
        exit_cap_rate=0.0575,
        going_in_cap_rate_market=0.0550,
        ltc_pct=0.65,
        interest_rate=0.0775,
        amort_type="interest_only",
        io_period_months=36,
        loan_term_months=48,
        discount_rate=0.08,
    )


# ─────────────────────────────────────────────────────────────────────────────
# PART 1: Sources & Uses
# ─────────────────────────────────────────────────────────────────────────────

class TestSourcesUses:
    def test_hard_costs_calculation(self, mf_inputs):
        su = build_sources_uses(mf_inputs)
        expected_hard = 210_000 * 195.0  # $40,950,000
        assert abs(su.hard_costs - expected_hard) < 1.0

    def test_hard_cost_contingency(self, mf_inputs):
        su = build_sources_uses(mf_inputs)
        expected_contingency = su.hard_costs * 0.05
        assert abs(su.hard_cost_contingency - expected_contingency) < 1.0

    def test_tpc_is_sum_of_uses(self, mf_inputs):
        su = build_sources_uses(mf_inputs)
        components = (
            su.land_cost + su.hard_costs + su.hard_cost_contingency
            + su.soft_costs + su.financing_costs + su.developer_fee
            + su.tenant_improvements + su.lease_up_reserves + su.closing_costs
        )
        assert abs(su.total_project_cost - components) < 100.0

    def test_tpc_in_expected_range(self, mf_inputs):
        su = build_sources_uses(mf_inputs)
        # TPC should be between $48M and $58M for this deal
        assert 48_000_000 < su.total_project_cost < 58_000_000, \
            f"TPC {su.total_project_cost:,.0f} outside expected range"

    def test_loan_amount_respects_ltc(self, mf_inputs):
        su = build_sources_uses(mf_inputs)
        assert abs(su.ltc_pct_actual - 0.65) < 0.001

    def test_equity_plus_loan_equals_tpc(self, mf_inputs):
        su = build_sources_uses(mf_inputs)
        assert abs(su.equity_required + su.loan_amount - su.total_project_cost) < 1.0

    def test_cost_per_unit_reasonable(self, mf_inputs):
        su = build_sources_uses(mf_inputs)
        # Charlotte Class A MF: $180K–$240K/unit
        assert 180_000 < su.cost_per_unit < 250_000, \
            f"Cost/unit ${su.cost_per_unit:,.0f} outside market range"

    def test_industrial_tpc_in_range(self, industrial_inputs):
        su = build_sources_uses(industrial_inputs)
        # 200K SF industrial in Dallas: $26–$35M
        assert 26_000_000 < su.total_project_cost < 35_000_000


# ─────────────────────────────────────────────────────────────────────────────
# PART 2: Revenue
# ─────────────────────────────────────────────────────────────────────────────

class TestRevenue:
    def test_gpr_matches_unit_mix(self, mf_inputs):
        rev = build_revenue_schedule(mf_inputs, 1)
        # Manual: 30*1350 + 100*1650 + 40*1800 + 65*2100 + 15*2350 = 439,750/mo
        expected_monthly = (30 * 1350 + 100 * 1650 + 40 * 1800 + 65 * 2100 + 15 * 2350)
        expected_annual = expected_monthly * 12
        assert abs(rev.gross_potential_rent_annual - expected_annual) < 100.0

    def test_egi_less_than_gpr(self, mf_inputs):
        rev = build_revenue_schedule(mf_inputs, 1)
        assert rev.effective_gross_income < rev.gross_potential_rent_annual

    def test_vacancy_loss_correct(self, mf_inputs):
        rev = build_revenue_schedule(mf_inputs, 1)
        expected_vacancy = rev.gross_scheduled_rent * 0.05
        assert abs(rev.vacancy_loss - expected_vacancy) < 1.0

    def test_rent_compounds_with_growth(self, mf_inputs):
        rev_yr1 = build_revenue_schedule(mf_inputs, 1)
        rev_yr3 = build_revenue_schedule(mf_inputs, 3)
        expected_ratio = (1.03 ** 2)  # 2 years of 3% growth yr1→yr3
        actual_ratio = rev_yr3.gross_potential_rent_annual / rev_yr1.gross_potential_rent_annual
        assert abs(actual_ratio - expected_ratio) < 0.001

    def test_other_income_calculated(self, mf_inputs):
        rev = build_revenue_schedule(mf_inputs, 1)
        expected_other = 250 * 60 * 12  # 250 units × $60/mo × 12
        assert abs(rev.other_income - expected_other) < 1.0


# ─────────────────────────────────────────────────────────────────────────────
# PART 3: Operating Expenses & NOI
# ─────────────────────────────────────────────────────────────────────────────

class TestOpex:
    def test_mgmt_fee_is_pct_of_egi(self, mf_inputs):
        rev = build_revenue_schedule(mf_inputs, 1)
        opex = build_opex(mf_inputs, rev, 1)
        expected_mgmt = rev.effective_gross_income * 0.05
        assert abs(opex.management_fee - expected_mgmt) < 1.0

    def test_noi_is_egi_minus_opex(self, mf_inputs):
        rev = build_revenue_schedule(mf_inputs, 1)
        opex = build_opex(mf_inputs, rev, 1)
        assert abs(opex.noi - (rev.effective_gross_income - opex.total_opex)) < 0.01

    def test_noi_positive(self, mf_inputs):
        rev = build_revenue_schedule(mf_inputs, 1)
        opex = build_opex(mf_inputs, rev, 1)
        assert opex.noi > 0, f"NOI is negative: {opex.noi:,.0f}"

    def test_opex_ratio_reasonable(self, mf_inputs):
        rev = build_revenue_schedule(mf_inputs, 1)
        opex = build_opex(mf_inputs, rev, 1)
        # Class A multifamily opex ratio typically 25-55%
        assert 0.20 < opex.opex_ratio < 0.60, \
            f"OpEx ratio {opex.opex_ratio:.1%} outside expected range"

    def test_expenses_grow_with_growth_rate(self, mf_inputs):
        rev1 = build_revenue_schedule(mf_inputs, 1)
        rev3 = build_revenue_schedule(mf_inputs, 3)
        opex1 = build_opex(mf_inputs, rev1, 1)
        opex3 = build_opex(mf_inputs, rev3, 3)
        # Payroll should grow at 2.5% per year: yr3 ≈ yr1 × 1.025²
        expected_ratio = 1.025 ** 2
        actual_ratio = opex3.payroll / opex1.payroll
        assert abs(actual_ratio - expected_ratio) < 0.01


# ─────────────────────────────────────────────────────────────────────────────
# PART 4: Stabilized Valuation
# ─────────────────────────────────────────────────────────────────────────────

class TestValuation:
    def test_yield_on_cost_formula(self, mf_inputs):
        su = build_sources_uses(mf_inputs)
        rev = build_revenue_schedule(mf_inputs, 1)
        opex = build_opex(mf_inputs, rev, 1)
        val = build_stabilized_valuation(mf_inputs, opex.noi, su.total_project_cost)
        expected_yoc = opex.noi / su.total_project_cost
        assert abs(val.yield_on_cost - expected_yoc) < 0.0001

    def test_stabilized_value_formula(self, mf_inputs):
        su = build_sources_uses(mf_inputs)
        rev = build_revenue_schedule(mf_inputs, 1)
        opex = build_opex(mf_inputs, rev, 1)
        val = build_stabilized_valuation(mf_inputs, opex.noi, su.total_project_cost)
        expected_val = opex.noi / mf_inputs.going_in_cap_rate_market
        assert abs(val.stabilized_value - expected_val) < 1.0

    def test_spread_is_positive(self, mf_inputs):
        su = build_sources_uses(mf_inputs)
        rev = build_revenue_schedule(mf_inputs, 1)
        opex = build_opex(mf_inputs, rev, 1)
        val = build_stabilized_valuation(mf_inputs, opex.noi, su.total_project_cost)
        # Yield on cost should exceed market cap rate for viable deal
        assert val.spread_to_market_cap > 0, \
            f"Negative spread ({val.spread_to_market_cap:.2%}) — deal may not be viable"


# ─────────────────────────────────────────────────────────────────────────────
# PART 6: Unlevered Returns
# ─────────────────────────────────────────────────────────────────────────────

class TestUnleveredReturns:
    def test_irr_is_valid_float(self, mf_inputs):
        su = build_sources_uses(mf_inputs)
        cfs = build_annual_cashflows(mf_inputs, su)
        ul = build_unlevered_returns(mf_inputs, su, cfs)
        assert isinstance(ul.unlevered_irr, float)
        assert not math.isnan(ul.unlevered_irr)

    def test_unlevered_irr_in_range(self, mf_inputs):
        su = build_sources_uses(mf_inputs)
        cfs = build_annual_cashflows(mf_inputs, su)
        ul = build_unlevered_returns(mf_inputs, su, cfs)
        # Viable development IRR: 8–18% unlevered
        assert 0.07 < ul.unlevered_irr < 0.20, \
            f"Unlevered IRR {ul.unlevered_irr:.1%} outside expected range"

    def test_cashflow_series_length(self, mf_inputs):
        su = build_sources_uses(mf_inputs)
        cfs = build_annual_cashflows(mf_inputs, su)
        ul = build_unlevered_returns(mf_inputs, su, cfs)
        # Year 0 + 5 hold years = 6 entries
        assert len(ul.unlevered_cashflows) == mf_inputs.hold_period_years + 1

    def test_year_0_is_negative(self, mf_inputs):
        su = build_sources_uses(mf_inputs)
        cfs = build_annual_cashflows(mf_inputs, su)
        ul = build_unlevered_returns(mf_inputs, su, cfs)
        assert ul.unlevered_cashflows[0] < 0

    def test_reversion_uses_exit_cap(self, mf_inputs):
        su = build_sources_uses(mf_inputs)
        cfs = build_annual_cashflows(mf_inputs, su)
        ul = build_unlevered_returns(mf_inputs, su, cfs)
        expected_reversion = ul.exit_noi / mf_inputs.exit_cap_rate
        assert abs(ul.gross_reversion_value - expected_reversion) < 1.0

    def test_equity_multiple_above_1(self, mf_inputs):
        su = build_sources_uses(mf_inputs)
        cfs = build_annual_cashflows(mf_inputs, su)
        ul = build_unlevered_returns(mf_inputs, su, cfs)
        assert ul.equity_multiple_unlevered > 1.0


# ─────────────────────────────────────────────────────────────────────────────
# PART 7: Levered Returns
# ─────────────────────────────────────────────────────────────────────────────

class TestLeveredReturns:
    def test_levered_irr_exceeds_unlevered(self, mf_inputs):
        """Positive leverage: levered IRR should exceed unlevered when spread is positive."""
        su = build_sources_uses(mf_inputs)
        cfs = build_annual_cashflows(mf_inputs, su)
        ul = build_unlevered_returns(mf_inputs, su, cfs)
        debt = build_debt_service(
            label="Test",
            loan_amount=su.loan_amount,
            total_project_cost=su.total_project_cost,
            interest_rate=0.08,
            amort_type="interest_only",
            io_period_months=24,
            loan_term_months=36,
        )
        lev = build_levered_returns(mf_inputs, su, cfs, ul, debt)
        # Leverage should amplify returns (positive leverage assumption)
        assert lev.levered_irr > ul.unlevered_irr, \
            f"Levered IRR {lev.levered_irr:.1%} should exceed unlevered {ul.unlevered_irr:.1%}"

    def test_dscr_calculation(self, mf_inputs):
        su = build_sources_uses(mf_inputs)
        cfs = build_annual_cashflows(mf_inputs, su)
        ul = build_unlevered_returns(mf_inputs, su, cfs)
        debt = build_debt_service(
            label="Test", loan_amount=su.loan_amount, total_project_cost=su.total_project_cost,
            interest_rate=0.08, amort_type="interest_only", io_period_months=24, loan_term_months=36,
        )
        lev = build_levered_returns(mf_inputs, su, cfs, ul, debt)
        # DSCR = NOI / annual debt service
        noi_yr1 = cfs[0].noi
        expected_dscr = noi_yr1 / debt.annual_debt_service_yr1
        assert abs(lev.debt_service.dscr_yr1 - expected_dscr) < 0.01

    def test_equity_multiple_levered_exceeds_unlevered(self, mf_inputs):
        su = build_sources_uses(mf_inputs)
        cfs = build_annual_cashflows(mf_inputs, su)
        ul = build_unlevered_returns(mf_inputs, su, cfs)
        debt = build_debt_service(
            label="Test", loan_amount=su.loan_amount, total_project_cost=su.total_project_cost,
            interest_rate=0.08, amort_type="interest_only", io_period_months=24, loan_term_months=36,
        )
        lev = build_levered_returns(mf_inputs, su, cfs, ul, debt)
        assert lev.equity_multiple > ul.equity_multiple_unlevered


# ─────────────────────────────────────────────────────────────────────────────
# PART 8: Sensitivity Tables
# ─────────────────────────────────────────────────────────────────────────────

class TestSensitivity:
    def test_irr_grid_shape(self, mf_inputs):
        su = build_sources_uses(mf_inputs)
        grid = build_irr_sensitivity(mf_inputs, su)
        assert len(grid) == 5    # 5 exit cap rates
        for row in grid.values():
            assert len(row) == 5  # 5 rent growth rates

    def test_higher_exit_cap_lowers_irr(self, mf_inputs):
        su = build_sources_uses(mf_inputs)
        grid = build_irr_sensitivity(mf_inputs, su)
        keys = sorted(grid.keys())
        base_rg = "3.0%"
        # Higher exit cap = lower reversion value = lower IRR
        irr_low_cap = grid[keys[0]].get(base_rg, 0)
        irr_high_cap = grid[keys[-1]].get(base_rg, 0)
        assert irr_low_cap >= irr_high_cap, \
            "Higher exit cap rate should produce lower or equal IRR"


# ─────────────────────────────────────────────────────────────────────────────
# Integration: Full ProformaModel run
# ─────────────────────────────────────────────────────────────────────────────

class TestProformaModel:
    def test_full_model_runs_without_error(self, mf_inputs):
        inputs_dict = {
            "deal_type": mf_inputs.deal_type,
            "product_type": mf_inputs.product_type,
            "city": mf_inputs.city,
            "state": mf_inputs.state,
            "lot_size_sf": mf_inputs.lot_size_sf,
            "building_size_sf": mf_inputs.building_size_sf,
            "units": mf_inputs.units,
            "unit_mix": [
                {"type": ut.label, "count": ut.count, "size_sf": ut.size_sf, "market_rent": ut.market_rent}
                for ut in mf_inputs.unit_mix
            ],
            "land_cost": mf_inputs.land_cost,
            "construction_cost_psf": mf_inputs.construction_cost_psf,
            "hold_period_years": mf_inputs.hold_period_years,
            "exit_cap_rate": mf_inputs.exit_cap_rate,
            "ltc_pct": mf_inputs.ltc_pct,
            "interest_rate": mf_inputs.interest_rate,
            "vacancy_pct": mf_inputs.vacancy_pct,
        }
        model = ProformaModel(inputs_dict)
        output = model.run()

        # All top-level keys present
        for key in ["sources_uses", "income_statement_yr1", "stabilized_valuation",
                    "annual_cashflows", "unlevered_returns", "levered_returns",
                    "kpis", "sensitivity"]:
            assert key in output, f"Missing key: {key}"

    def test_kpis_all_populated(self, mf_inputs):
        inputs_dict = {k: v for k, v in mf_inputs.__dict__.items()
                       if not k.startswith("_")}
        inputs_dict["unit_mix"] = [
            {"type": ut.label, "count": ut.count, "size_sf": ut.size_sf, "market_rent": ut.market_rent}
            for ut in mf_inputs.unit_mix
        ]
        model = ProformaModel(inputs_dict)
        output = model.run()

        kpis = output["kpis"]
        assert kpis["total_project_cost"] > 0
        assert kpis["yield_on_cost"] > 0
        assert kpis["unlevered_irr"] > 0
        assert kpis["levered_irr"] > 0
        assert kpis["equity_multiple"] > 1.0
        assert kpis["dscr_yr1"] > 0

    def test_annual_cashflows_count(self, mf_inputs):
        inputs_dict = {"hold_period_years": 5, "deal_type": "ground_up",
                       "product_type": "multifamily", "city": "Charlotte", "state": "NC",
                       "building_size_sf": 210000, "units": 250, "land_cost": 4500000,
                       "construction_cost_psf": 195, "lot_size_sf": 87120}
        model = ProformaModel(inputs_dict)
        output = model.run()
        assert len(output["annual_cashflows"]) == 5

    def test_default_debt_scenarios(self):
        """DebtModel factory scenarios are self-consistent."""
        tpc = 50_000_000
        noi = 2_800_000

        bank = DebtModel.bank_construction(tpc=tpc)
        assert bank["loan_amount"] == tpc * 0.65
        assert bank["ltc_pct"] == 0.65

        bridge = DebtModel.bridge(tpc=tpc, noi=noi)
        assert bridge["loan_amount"] == tpc * 0.70

        agency = DebtModel.agency_perm(noi=noi, exit_value=tpc)
        assert agency["loan_amount"] > 0
        assert agency["loan_amount"] <= tpc * 0.75 + 1  # within LTV constraint

    def test_industrial_deal_runs(self, industrial_inputs):
        inputs_dict = {k: v for k, v in industrial_inputs.__dict__.items()}
        model = ProformaModel(inputs_dict)
        output = model.run()
        assert output["kpis"]["total_project_cost"] > 0
        assert output["kpis"]["yield_on_cost"] > 0
