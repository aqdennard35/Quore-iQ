"""
app/agents/agent1/financial_model.py

Quore iQ — Agent 1: CRE Financial Model Engine
Reverse-engineered from 245 Skyland V4 Duet (4-sheet Excel proforma).
"""
from __future__ import annotations
import calendar
from dataclasses import dataclass, field
from datetime import date
from typing import Any
import numpy as np
from scipy.optimize import brentq


@dataclass
class UnitMixRow:
    unit_type: str
    unit_count: int
    sale_price: float
    size_sf: float
    cost_per_unit: float


@dataclass
class ProformaInputs:
    deal_name: str = "Unnamed Deal"
    product_type: str = "for_sale_land"
    deal_type: str = "ground_up"
    city: str = ""
    state: str = ""
    start_date: date = field(default_factory=lambda: date.today().replace(day=1))
    unit_mix: list[UnitMixRow] = field(default_factory=list)
    # Land
    land_cost: float = 0.0
    earnest_money: float = 0.0
    due_diligence_deposit: float = 0.0
    closing_costs: float = 0.0
    due_diligence_end_month: int = 6
    land_close_month: int = 9
    # Soft costs
    ae_cost: float = 65_000
    consultant_cost: float = 40_000
    development_fee_pct: float = 0.10
    other_soft_costs: float = 30_000
    soft_cost_start_month: int = 1
    soft_cost_end_month: int = 6
    dev_fee_start_month: int = 7
    dev_fee_end_month: int = 15
    # Construction
    construction_start_month: int = 7
    construction_end_month: int = 15
    # Sales
    selling_cost_pct: float = 0.05
    num_sale_phases: int = 3
    sale_start_month: int = 20
    sale_end_month: int = 22
    # A&D Loan
    loan_ltc_pct: float = 0.65
    loan_interest_rate: float = 0.12
    loan_start_month: int = 10
    loan_maturity_month: int = 30
    # Subsidy & waterfall
    municipal_subsidy: float = 0.0
    sponsor_equity_pct: float = 0.30
    lp_equity_pct: float = 0.70
    preferred_return_annual: float = 0.24
    hurdle2_lp_pct: float = 0.5833
    hurdle2_sponsor_pct: float = 0.4167
    n_months: int = 120


class ProformaModel:
    def __init__(self, inputs: dict | ProformaInputs):
        self.inp = self._parse_inputs(inputs) if isinstance(inputs, dict) else inputs

    def run(self) -> dict:
        su = self._sources_uses()
        monthly = self._build_monthly_grid(su)
        kpis = self._compute_kpis(su, monthly)
        waterfall = self._equity_waterfall(monthly, su)
        return {"sources_uses": su, "monthly": monthly, "kpis": kpis, "waterfall": waterfall,
                "noi_stabilized": None, "reversion_value": None}

    def _sources_uses(self) -> dict:
        inp = self.inp
        gross_revenue = sum(r.unit_count * r.sale_price for r in inp.unit_mix)
        total_units = sum(r.unit_count for r in inp.unit_mix)
        total_construction = sum(r.unit_count * r.cost_per_unit for r in inp.unit_mix)
        selling_costs = gross_revenue * inp.selling_cost_pct
        net_revenue = gross_revenue - selling_costs
        dev_fee = total_construction * inp.development_fee_pct
        total_soft = inp.ae_cost + inp.consultant_cost + dev_fee + inp.other_soft_costs
        total_land = inp.land_cost + inp.earnest_money + inp.due_diligence_deposit + inp.closing_costs
        total_uses_pre = total_land + total_soft + total_construction
        loan_base = total_construction * inp.loan_ltc_pct
        return {
            "gross_revenue": gross_revenue, "selling_costs": -selling_costs,
            "net_revenue": net_revenue, "total_units": total_units,
            "land_cost": total_land, "soft_costs": total_soft,
            "construction_cost": total_construction, "development_fee": dev_fee,
            "ae_cost": inp.ae_cost, "consultant_cost": inp.consultant_cost,
            "other_soft_costs": inp.other_soft_costs, "loan_amount_base": loan_base,
            "interest_reserve_estimate": None, "total_project_cost": None,
            "municipal_subsidy": inp.municipal_subsidy,
            "equity_total": None, "debt_total": None,
        }

    def _build_monthly_grid(self, su: dict) -> dict:
        inp = self.inp
        n = inp.n_months
        lot_sales = self._phase_lot_sales(su["net_revenue"])
        land_out = self._phase_land_costs()
        soft_out = self._phase_soft_costs(su)
        constr_out = self._phase_construction(su["construction_cost"])
        total_out_unlev = [land_out[i] + soft_out[i] + constr_out[i] for i in range(n)]
        net_unlev = [lot_sales[i] - total_out_unlev[i] for i in range(n)]
        loan = self._model_loan(net_unlev, su["loan_amount_base"])
        su["interest_reserve_estimate"] = loan["total_interest"]
        su["debt_total"] = loan["total_drawn"]
        su["total_project_cost"] = su["land_cost"] + su["soft_costs"] + su["construction_cost"] + loan["total_interest"]
        su["equity_total"] = su["total_project_cost"] - su["debt_total"] - su["municipal_subsidy"]
        draws = loan["draws"]; payoffs = loan["payoffs"]; interest = loan["interest_expense"]
        total_out_lev = [total_out_unlev[i] + payoffs[i] + interest[i] for i in range(n)]
        total_in_lev = [lot_sales[i] + draws[i] for i in range(n)]
        net_lev = [total_in_lev[i] - total_out_lev[i] for i in range(n)]
        return {
            "months": list(range(1, n+1)), "dates": self._month_dates(),
            "lot_sales": lot_sales, "land_outflows": land_out,
            "soft_outflows": soft_out, "construction_outflows": constr_out,
            "total_outflows_unlevered": total_out_unlev, "total_inflows_unlevered": lot_sales,
            "net_unlevered": net_unlev, "financing_draws": draws,
            "loan_payoffs": payoffs, "interest_expense": interest,
            "total_outflows_levered": total_out_lev, "total_inflows_levered": total_in_lev,
            "net_levered": net_lev, "loan_balance": loan["balance"],
        }

    def _phase_land_costs(self) -> list[float]:
        inp = self.inp; n = inp.n_months; arr = [0.0]*n
        if inp.earnest_money and 1 <= inp.due_diligence_end_month <= n:
            arr[inp.due_diligence_end_month-1] += inp.earnest_money
        if inp.due_diligence_deposit > 0:
            for m in range(1, inp.due_diligence_end_month+1):
                if 1 <= m <= n: arr[m-1] += inp.due_diligence_deposit / inp.due_diligence_end_month
        if 1 <= inp.land_close_month <= n:
            arr[inp.land_close_month-1] += inp.closing_costs + inp.land_cost
        return arr

    def _phase_soft_costs(self, su: dict) -> list[float]:
        inp = self.inp; n = inp.n_months; arr = [0.0]*n
        early = inp.ae_cost + inp.consultant_cost + inp.other_soft_costs
        span = inp.soft_cost_end_month - inp.soft_cost_start_month + 1
        if span > 0:
            m_amt = early / span
            for m in range(inp.soft_cost_start_month, inp.soft_cost_end_month+1):
                if 1 <= m <= n: arr[m-1] += m_amt
        dev_span = inp.dev_fee_end_month - inp.dev_fee_start_month + 1
        if dev_span > 0:
            m_dev = su["development_fee"] / dev_span
            for m in range(inp.dev_fee_start_month, inp.dev_fee_end_month+1):
                if 1 <= m <= n: arr[m-1] += m_dev
        return arr

    def _phase_construction(self, total: float) -> list[float]:
        inp = self.inp; n = inp.n_months; arr = [0.0]*n
        span = inp.construction_end_month - inp.construction_start_month + 1
        if span > 0 and total > 0:
            m_amt = total / span
            for m in range(inp.construction_start_month, inp.construction_end_month+1):
                if 1 <= m <= n: arr[m-1] += m_amt
        return arr

    def _phase_lot_sales(self, net_revenue: float) -> list[float]:
        inp = self.inp; n = inp.n_months; arr = [0.0]*n
        span = inp.sale_end_month - inp.sale_start_month + 1
        if span > 0 and net_revenue > 0:
            m_amt = net_revenue / span
            for m in range(inp.sale_start_month, inp.sale_end_month+1):
                if 1 <= m <= n: arr[m-1] += m_amt
        return arr

    def _model_loan(self, net_unlev: list[float], max_loan: float) -> dict:
        inp = self.inp; n = inp.n_months; r = inp.loan_interest_rate / 12
        draws=[0.0]*n; payoffs=[0.0]*n; interest=[0.0]*n; balance=[0.0]*n
        bal=0.0; total_drawn=0.0
        for i in range(n):
            m = i+1
            mo_int = bal * r; interest[i] = mo_int
            net_after = net_unlev[i] - mo_int
            if net_after < 0 and m >= inp.loan_start_month:
                draw = min(-net_after, max_loan - bal); draw = max(draw, 0.0)
                draws[i]=draw; bal+=draw; total_drawn+=draw
            elif net_after > 0 and bal > 0:
                pay = min(net_after, bal); payoffs[i]=pay; bal-=pay
            if m == inp.loan_maturity_month and bal > 0:
                payoffs[i]+=bal; bal=0.0
            balance[i]=bal
        return {"draws":draws,"payoffs":payoffs,"interest_expense":interest,
                "balance":balance,"total_drawn":total_drawn,"total_interest":sum(interest)}

    def _compute_kpis(self, su: dict, monthly: dict) -> dict:
        net_lev = monthly["net_levered"]; net_unlev = monthly["net_unlevered"]
        dates = monthly["dates"]
        unlev_irr = self._xirr(net_unlev, dates)
        lev_irr = self._xirr(net_lev, dates)
        u_in = sum(x for x in net_unlev if x>0); u_out = sum(x for x in net_unlev if x<0)
        l_in = sum(x for x in net_lev if x>0);   l_out = sum(x for x in net_lev if x<0)
        u_em = u_in/abs(u_out) if u_out else 0
        l_em = l_in/abs(l_out) if l_out else 0
        net_profit_lev = su["net_revenue"] - su["land_cost"] - su["soft_costs"] - su["construction_cost"] - su["interest_reserve_estimate"]
        net_profit_unlev = su["net_revenue"] - su["land_cost"] - su["soft_costs"] - su["construction_cost"]
        return {
            "unlevered_irr": unlev_irr, "levered_irr": lev_irr,
            "equity_multiple": l_em, "unlevered_equity_multiple": u_em,
            "profit_margin": net_profit_lev/su["gross_revenue"] if su["gross_revenue"] else 0,
            "cap_rate_going_in": None, "cap_rate_exit": None,
            "yield_on_cost": None, "noi_year1": None, "noi_stabilized": None,
            "cash_on_cash_yr1": None, "dscr_yr1": None,
            "total_project_cost": su["total_project_cost"],
            "total_equity_required": su["equity_total"],
            "gross_revenue": su["gross_revenue"], "net_revenue": su["net_revenue"],
            "net_profit_unlevered": net_profit_unlev, "net_profit_levered": net_profit_lev,
            "total_units": su["total_units"], "hold_period_years": None,
            "loan_amount": su["debt_total"], "total_interest": su["interest_reserve_estimate"],
            "municipal_subsidy": su["municipal_subsidy"],
        }

    def _equity_waterfall(self, monthly: dict, su: dict) -> dict:
        inp = self.inp; dates = monthly["dates"]
        net_lev = monthly["net_levered"]; n = len(net_lev)
        r_mo = inp.preferred_return_annual / 12
        eq = su["equity_total"]
        lp_eq = eq * inp.lp_equity_pct
        sp_eq = eq * inp.sponsor_equity_pct
        tot_out = sum(x for x in net_lev if x < 0)
        lp_c=[0.0]*n; sp_c=[0.0]*n
        for i,cf in enumerate(net_lev):
            if cf < 0 and tot_out:
                share = cf / tot_out
                lp_c[i] = share * lp_eq; sp_c[i] = share * sp_eq
        lp_bal=0.0; lp_d=[0.0]*n; sp_d=[0.0]*n; cash_rem=[max(cf,0.0) for cf in net_lev]
        for i in range(n):
            lp_bal += lp_c[i]; pref = lp_bal * r_mo
            avail = cash_rem[i]
            if avail <= 0: lp_bal += pref; continue
            lp_need = min(avail, lp_bal + pref)
            lp_d[i] = lp_need; avail -= lp_need
            lp_bal = max(lp_bal - lp_need + pref, 0.0)
            sp_share = avail * inp.sponsor_equity_pct
            sp_d[i] = sp_share; avail -= sp_share
            cash_rem[i] = avail
        tlpd=sum(lp_d); tspd=sum(sp_d); tlpc=sum(lp_c); tspc=sum(sp_c)
        lp_irr = self._xirr([-c+d for c,d in zip(lp_c,lp_d)], dates)
        sp_irr = self._xirr([-c+d for c,d in zip(sp_c,sp_d)], dates)
        return {
            "lp_equity_contribution":tlpc, "sponsor_equity_contribution":tspc,
            "lp_distributions":tlpd, "sponsor_distributions":tspd,
            "lp_net_profit":tlpd-tlpc, "sponsor_net_profit":tspd-tspc,
            "lp_irr":lp_irr, "sponsor_irr":sp_irr,
            "lp_equity_multiple": tlpd/tlpc if tlpc else 0,
            "sponsor_equity_multiple": tspd/tspc if tspc else 0,
            "lp_equity_pct":inp.lp_equity_pct, "sponsor_equity_pct":inp.sponsor_equity_pct,
            "preferred_return":inp.preferred_return_annual,
            "lp_monthly_distributions":lp_d, "sponsor_monthly_distributions":sp_d,
            "lp_monthly_contributions":lp_c, "sponsor_monthly_contributions":sp_c,
        }

    @staticmethod
    def _xirr(cash_flows: list[float], dates: list[date]) -> float:
        if not any(cf > 0 for cf in cash_flows): return 0.0
        if not any(cf < 0 for cf in cash_flows): return 0.0
        t0 = dates[0]
        years = [(d - t0).days / 365.0 for d in dates]
        def npv(r):
            try: return sum(cf/(1+r)**t for cf,t in zip(cash_flows,years) if cf!=0)
            except: return float("inf")
        try: return float(brentq(npv, -0.9999, 100.0, xtol=1e-8, maxiter=500))
        except: return 0.0

    def _month_dates(self) -> list[date]:
        dates=[]; s=self.inp.start_date; y,m=s.year,s.month
        for _ in range(self.inp.n_months):
            dates.append(date(y,m,calendar.monthrange(y,m)[1]))
            m+=1
            if m>12: m=1; y+=1
        return dates

    @staticmethod
    def _parse_inputs(d: dict) -> ProformaInputs:
        unit_mix=[UnitMixRow(r.get("unit_type",""),int(r.get("unit_count",0)),
                  float(r.get("sale_price",0)),float(r.get("size_sf",0)),
                  float(r.get("cost_per_unit",0))) for r in d.get("unit_mix",[])]
        sd=d.get("start_date"); sd=date.fromisoformat(sd) if isinstance(sd,str) else (sd or date.today().replace(day=1))
        return ProformaInputs(
            deal_name=d.get("deal_name",""), product_type=d.get("product_type","for_sale_land"),
            deal_type=d.get("deal_type","ground_up"), city=d.get("city",""), state=d.get("state",""),
            start_date=sd, unit_mix=unit_mix, land_cost=float(d.get("land_cost",0)),
            earnest_money=float(d.get("earnest_money",0)), due_diligence_deposit=float(d.get("due_diligence_deposit",0)),
            closing_costs=float(d.get("closing_costs",0)), due_diligence_end_month=int(d.get("due_diligence_end_month",6)),
            land_close_month=int(d.get("land_close_month",9)), ae_cost=float(d.get("ae_cost",65000)),
            consultant_cost=float(d.get("consultant_cost",40000)), development_fee_pct=float(d.get("development_fee_pct",0.10)),
            other_soft_costs=float(d.get("other_soft_costs",30000)), soft_cost_start_month=int(d.get("soft_cost_start_month",1)),
            soft_cost_end_month=int(d.get("soft_cost_end_month",6)), dev_fee_start_month=int(d.get("dev_fee_start_month",7)),
            dev_fee_end_month=int(d.get("dev_fee_end_month",15)), construction_start_month=int(d.get("construction_start_month",7)),
            construction_end_month=int(d.get("construction_end_month",15)), selling_cost_pct=float(d.get("selling_cost_pct",0.05)),
            num_sale_phases=int(d.get("num_sale_phases",3)), sale_start_month=int(d.get("sale_start_month",20)),
            sale_end_month=int(d.get("sale_end_month",22)), loan_ltc_pct=float(d.get("loan_ltc_pct",0.65)),
            loan_interest_rate=float(d.get("loan_interest_rate",0.12)), loan_start_month=int(d.get("loan_start_month",10)),
            loan_maturity_month=int(d.get("loan_maturity_month",30)), municipal_subsidy=float(d.get("municipal_subsidy",0)),
            sponsor_equity_pct=float(d.get("sponsor_equity_pct",0.30)), lp_equity_pct=float(d.get("lp_equity_pct",0.70)),
            preferred_return_annual=float(d.get("preferred_return_annual",0.24)),
            hurdle2_lp_pct=float(d.get("hurdle2_lp_pct",0.5833)), hurdle2_sponsor_pct=float(d.get("hurdle2_sponsor_pct",0.4167)),
            n_months=int(d.get("n_months",120)),
        )


class DebtModel:
    @staticmethod
    def bank_construction(tpc: float) -> dict:
        return {"label":"Bank A&D Loan (65% LTC)","is_default":True,"loan_amount":tpc*0.65,
                "ltc_pct":0.65,"interest_rate":0.12,"rate_type":"floating","amort_type":"interest_only",
                "io_period_months":24,"loan_term_months":24,"origination_fee_pct":0.01}
    @staticmethod
    def bridge(tpc: float, noi: float) -> dict:
        return {"label":"Bridge Loan (70% LTC)","is_default":False,"loan_amount":tpc*0.70,
                "ltc_pct":0.70,"interest_rate":0.135,"rate_type":"floating","amort_type":"interest_only",
                "io_period_months":18,"loan_term_months":24,"origination_fee_pct":0.015,"exit_fee_pct":0.005}
    @staticmethod
    def agency_perm(noi: float, exit_value: float) -> dict:
        return {"label":"Agency Permanent (HUD/Fannie — MF only)","is_default":False,
                "loan_amount":(exit_value or 0)*0.65,"ltv_pct":0.65,"interest_rate":0.0625,
                "rate_type":"fixed","amort_type":"amortizing","amort_years":35,
                "io_period_months":24,"loan_term_months":420,"origination_fee_pct":0.0075}


def skyland_duet_example() -> ProformaInputs:
    return ProformaInputs(
        deal_name="245 Skyland — Duet (2 Units)", product_type="for_sale_land",
        deal_type="ground_up", city="Unknown", state="NC",
        start_date=date(2025, 1, 1),
        unit_mix=[UnitMixRow("BMR Duet", unit_count=2, sale_price=285_000, size_sf=1750, cost_per_unit=253_750)],
        land_cost=0.0, earnest_money=0.0, due_diligence_deposit=0.0, closing_costs=0.0,
        ae_cost=65_000, consultant_cost=40_000, development_fee_pct=0.10, other_soft_costs=30_000,
        soft_cost_start_month=1, soft_cost_end_month=6, dev_fee_start_month=7, dev_fee_end_month=15,
        construction_start_month=7, construction_end_month=15,
        selling_cost_pct=0.05, num_sale_phases=3, sale_start_month=20, sale_end_month=22,
        loan_ltc_pct=0.65, loan_interest_rate=0.12, loan_start_month=10, loan_maturity_month=30,
        municipal_subsidy=150_000, sponsor_equity_pct=0.30, lp_equity_pct=0.70,
        preferred_return_annual=0.24, n_months=120,
    )


if __name__ == "__main__":
    example = skyland_duet_example()
    model = ProformaModel(example)
    result = model.run()
    su = result["sources_uses"]; kpis = result["kpis"]; wf = result["waterfall"]
    print("="*60)
    print("QUORE iQ — Model Verification: 245 Skyland Duet")
    print("="*60)
    print(f"Gross revenue:         ${su['gross_revenue']:>12,.0f}   (Excel: $570,000)")
    print(f"Net revenue:           ${su['net_revenue']:>12,.0f}   (Excel: $541,500)")
    print(f"Construction cost:     ${su['construction_cost']:>12,.0f}   (Excel: $507,500)")
    print(f"Soft costs:            ${su['soft_costs']:>12,.2f}   (Excel: $211,707.66)")
    print(f"Interest reserve:      ${su['interest_reserve_estimate']:>12,.2f}   (Excel: $25,957.66)")
    print(f"Total project cost:    ${su['total_project_cost']:>12,.2f}   (Excel: $719,207.66)")
    print(f"A&D loan:              ${su['debt_total']:>12,.2f}   (Excel: $355,832.66)")
    print(f"Equity required:       ${su['equity_total']:>12,.2f}   (Excel: $213,375)")
    print(f"Unlevered EMx:         {kpis['unlevered_equity_multiple']:>12.3f}x  (Excel: 0.781x)")
    print(f"Levered EMx:           {kpis['equity_multiple']:>12.3f}x  (Excel: 0.542x)")
    print(f"Net profit (levered):  ${kpis['net_profit_levered']:>12,.2f}   (Excel: -$177,707.66)")
    print(f"Profit margin:         {kpis['profit_margin']:>12.2%}   (Excel: -31.18%)")
