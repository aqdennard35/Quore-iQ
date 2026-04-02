"""
app/agents/agent1/proforma_agent.py

Agent 1 — CRE Proforma Engine

Responsibilities:
  1. Accept structured inputs from the iQ proforma form
  2. Infer missing market assumptions from knowledge base + market_benchmarks table
  3. Run the full financial model (sources & uses, NOI build-up, DCF, IRR, debt service)
  4. Persist a new ProformaVersion with all KPIs
  5. Generate 2-3 default debt scenarios
  6. Return dashboard-ready output
  7. Emit 'proforma_completed' signal to Agent 2

The actual financial calculation engine lives in:
    app/agents/agent1/financial_model.py  (built in Option B)

This file is the agent orchestration layer — it wires inputs → model → persistence.
"""
import uuid
from decimal import Decimal

import structlog

from app.agents.base.agent import BaseAgent
from app.core.config import settings

logger = structlog.get_logger(__name__)


class ProformaAgent(BaseAgent):
    AGENT_TYPE = "agent1"

    async def _run(self, inputs: dict) -> dict:
        """
        inputs shape (from ProformaInputSchema):
        {
            deal_id: uuid,
            deal_type: str,           # ground_up | redevelopment | value_add
            product_type: str,        # multifamily | industrial | retail | ...
            city: str,
            state: str,
            lot_size_sf: float,
            building_size_sf: float,  # proposed gross building area
            units: int,               # residential units (if applicable)
            unit_mix: list[dict],     # [{ type, count, size_sf, market_rent }]
            construction_cost_psf: float | None,   # null = infer from benchmarks
            hard_cost_contingency_pct: float,
            soft_cost_pct: float,
            land_cost: float,
            hold_period_years: int,
            exit_cap_rate: float | None,           # null = infer
            vacancy_pct: float | None,             # null = infer
            opex_pct_egi: float | None,            # null = infer
            debt_scenarios: list[dict] | None,    # user-provided, else auto-generate
            version_label: str | None,
        }
        """
        deal_id = uuid.UUID(str(inputs["deal_id"]))
        await self._progress(5, "Loading market benchmarks and prior deal knowledge...")

        # ── Step 1: Retrieve market context ───────────────────────────────────
        market_context = await self._load_market_context(inputs)
        await self._progress(15, "Market assumptions loaded.")

        # ── Step 2: Infer missing inputs ──────────────────────────────────────
        resolved = await self._resolve_inputs(inputs, market_context)
        await self._progress(25, "Inputs resolved and validated.")

        # ── Step 3: Run financial model ───────────────────────────────────────
        await self._progress(35, "Building sources & uses...")
        from app.agents.agent1.financial_model import ProformaModel  # built in Option B
        model = ProformaModel(resolved)
        model_output = model.run()
        await self._progress(75, "Financial model complete.")

        # ── Step 4: Generate debt scenarios ───────────────────────────────────
        await self._progress(80, "Modeling debt scenarios...")
        debt_scenarios = await self._build_debt_scenarios(resolved, model_output)

        # ── Step 5: Persist ProformaVersion ──────────────────────────────────
        await self._progress(88, "Saving proforma version...")
        version = await self._persist_version(
            deal_id=deal_id,
            inputs=resolved,
            outputs=model_output,
            debt_scenarios=debt_scenarios,
            version_label=inputs.get("version_label", "Base Case"),
        )
        await self._progress(95, "Proforma saved.")

        # ── Step 6: Build dashboard payload ──────────────────────────────────
        dashboard = self._build_dashboard_payload(model_output, debt_scenarios, version.id)
        await self._progress(100, "Complete.")

        return {
            "proforma_version_id": str(version.id),
            "version_number": version.version_number,
            "dashboard": dashboard,
            "model_output": model_output,
            "debt_scenarios": debt_scenarios,
        }

    # ── Step implementations ──────────────────────────────────────────────────

    async def _load_market_context(self, inputs: dict) -> dict:
        """
        Pull market benchmarks from the DB and relevant knowledge entries.
        Returns a merged dict of market assumptions to use as defaults.
        """
        from sqlalchemy import select
        from app.models.market_benchmark import MarketBenchmark

        # Query market_benchmarks for this asset class + state
        result = await self.db.execute(
            select(MarketBenchmark).where(
                MarketBenchmark.asset_class == inputs["product_type"],
                MarketBenchmark.state == inputs["state"],
                MarketBenchmark.is_current == True,
            ).order_by(MarketBenchmark.effective_date.desc()).limit(1)
        )
        benchmark = result.scalar_one_or_none()

        # Also pull from knowledge base (Agent 1's own prior outputs)
        knowledge = await self._read_knowledge(
            query=f"{inputs['product_type']} proforma assumptions {inputs['city']} {inputs['state']}",
            entry_type="market_assumption",
            asset_class=inputs["product_type"],
            geography=inputs["state"],
            top_k=3,
        )

        return {
            "benchmark": benchmark.to_dict() if benchmark else {},
            "knowledge_entries": knowledge,
        }

    async def _resolve_inputs(self, inputs: dict, market_context: dict) -> dict:
        """
        Fill in any null/missing inputs using market benchmarks and LLM inference.
        All inputs after this step are fully specified — the financial model
        never receives None values.
        """
        resolved = dict(inputs)
        benchmark = market_context.get("benchmark", {})

        # Construction cost: use benchmark if not provided
        if not resolved.get("construction_cost_psf"):
            resolved["construction_cost_psf"] = (
                benchmark.get("construction_cost_psf") or
                await self._infer_construction_cost(inputs)
            )

        # Exit cap rate
        if not resolved.get("exit_cap_rate"):
            resolved["exit_cap_rate"] = benchmark.get("exit_cap_rate") or 0.0600

        # Vacancy
        if not resolved.get("vacancy_pct"):
            resolved["vacancy_pct"] = benchmark.get("market_vacancy_pct") or 0.0500

        # OpEx
        if not resolved.get("opex_pct_egi"):
            resolved["opex_pct_egi"] = benchmark.get("opex_pct_egi") or 0.3500

        # Rent growth defaults if not provided
        if not resolved.get("rent_growth_pct_yr"):
            g1 = benchmark.get("rent_growth_yr1") or 0.0300
            g2 = benchmark.get("rent_growth_yr2_5") or 0.0300
            years = resolved.get("hold_period_years", 5)
            resolved["rent_growth_pct_yr"] = [g1] + [g2] * (years - 1)

        return resolved

    async def _infer_construction_cost(self, inputs: dict) -> float:
        """
        Use LLM to infer construction cost PSF when no benchmark data is available.
        This should be a last resort — benchmarks are preferred.
        """
        prompt = f"""
        Estimate a reasonable hard construction cost per square foot for:
        - Product type: {inputs['product_type']}
        - Location: {inputs['city']}, {inputs['state']}
        - Deal type: {inputs.get('deal_type', 'ground_up')}
        - Building size: {inputs.get('building_size_sf', 'unknown')} SF

        Return JSON: {{"construction_cost_psf": <number>, "rationale": "<brief explanation>"}}
        """
        result = await self._llm_structured(prompt)
        logger.info("inferred_construction_cost", value=result["construction_cost_psf"])
        return float(result["construction_cost_psf"])

    async def _build_debt_scenarios(self, inputs: dict, model_output: dict) -> list[dict]:
        """
        Generate 2-3 default debt scenarios if user didn't provide custom ones.
        Scenarios are: (1) bank construction loan, (2) bridge, (3) agency perm if MF.
        Full calculation logic is in financial_model.py DebtModel class.
        """
        if inputs.get("debt_scenarios"):
            return inputs["debt_scenarios"]

        from app.agents.agent1.financial_model import DebtModel
        tpc = model_output["sources_uses"]["total_project_cost"]
        noi_stabilized = model_output["noi_stabilized"]
        exit_value = model_output["reversion_value"]
        product = inputs["product_type"]

        scenarios = []

        # Scenario 1: Bank construction loan
        scenarios.append(DebtModel.bank_construction(tpc=tpc))

        # Scenario 2: Bridge loan
        scenarios.append(DebtModel.bridge(tpc=tpc, noi=noi_stabilized))

        # Scenario 3: Agency (HUD/Fannie) if multifamily
        if product == "multifamily":
            scenarios.append(DebtModel.agency_perm(noi=noi_stabilized, exit_value=exit_value))

        return scenarios

    async def _persist_version(
        self,
        deal_id: uuid.UUID,
        inputs: dict,
        outputs: dict,
        debt_scenarios: list[dict],
        version_label: str,
    ):
        """
        Save a new ProformaVersion and DebtScenario records.
        Deactivates any previous active version first.
        """
        from sqlalchemy import select, update
        from app.models.proforma import ProformaVersion, DebtScenario

        # Deactivate previous active version
        await self.db.execute(
            update(ProformaVersion)
            .where(ProformaVersion.deal_id == deal_id, ProformaVersion.is_active == True)
            .values(is_active=False)
        )

        # Get next version number
        result = await self.db.execute(
            select(ProformaVersion).where(ProformaVersion.deal_id == deal_id)
            .order_by(ProformaVersion.version_number.desc()).limit(1)
        )
        last = result.scalar_one_or_none()
        version_num = (last.version_number + 1) if last else 1

        # Extract KPIs for denormalized columns
        kpis = outputs.get("kpis", {})

        version = ProformaVersion(
            deal_id=deal_id,
            job_id=self.job_id,
            created_by=self.user_id,
            version_number=version_num,
            version_label=version_label,
            is_active=True,
            inputs=inputs,
            outputs=outputs,
            total_project_cost=kpis.get("total_project_cost"),
            total_equity_required=kpis.get("total_equity_required"),
            noi_year1=kpis.get("noi_year1"),
            noi_stabilized=kpis.get("noi_stabilized"),
            cap_rate_going_in=kpis.get("cap_rate_going_in"),
            cap_rate_exit=kpis.get("cap_rate_exit"),
            yield_on_cost=kpis.get("yield_on_cost"),
            unlevered_irr=kpis.get("unlevered_irr"),
            levered_irr=kpis.get("levered_irr"),
            equity_multiple=kpis.get("equity_multiple"),
            cash_on_cash_yr1=kpis.get("cash_on_cash_yr1"),
            dscr_yr1=kpis.get("dscr_yr1"),
            hold_period_years=inputs.get("hold_period_years"),
        )
        self.db.add(version)
        await self.db.flush()  # get version.id before adding children

        for scenario_data in debt_scenarios:
            scenario = DebtScenario(proforma_id=version.id, **scenario_data)
            self.db.add(scenario)

        await self.db.flush()
        return version

    def _build_dashboard_payload(
        self, model_output: dict, debt_scenarios: list[dict], version_id: uuid.UUID
    ) -> dict:
        """
        Build the dashboard-ready KPI snapshot — what the frontend renders
        in the deal summary cards.
        """
        kpis = model_output.get("kpis", {})
        return {
            "proforma_version_id": str(version_id),
            # ── Returns ───────────────────────────────────────────────────
            "cap_rate_going_in": kpis.get("cap_rate_going_in"),
            "cap_rate_exit": kpis.get("cap_rate_exit"),
            "yield_on_cost": kpis.get("yield_on_cost"),
            "unlevered_irr": kpis.get("unlevered_irr"),
            "levered_irr": kpis.get("levered_irr"),
            "equity_multiple": kpis.get("equity_multiple"),
            "cash_on_cash_yr1": kpis.get("cash_on_cash_yr1"),
            # ── Sizing ────────────────────────────────────────────────────
            "total_project_cost": kpis.get("total_project_cost"),
            "total_equity_required": kpis.get("total_equity_required"),
            "noi_year1": kpis.get("noi_year1"),
            "noi_stabilized": kpis.get("noi_stabilized"),
            # ── Debt ──────────────────────────────────────────────────────
            "dscr_yr1": kpis.get("dscr_yr1"),
            "debt_scenarios_count": len(debt_scenarios),
            # ── Viability signals ─────────────────────────────────────────
            "viability": self._assess_viability(kpis),
        }

    def _assess_viability(self, kpis: dict) -> dict:
        """
        Quick viability assessment. Green/yellow/red flags on key metrics.
        These thresholds are starting points — adjust based on Quore's standards.
        """
        flags = {}

        irr = kpis.get("unlevered_irr", 0)
        flags["irr"] = "green" if irr >= 0.12 else ("yellow" if irr >= 0.08 else "red")

        yoc = kpis.get("yield_on_cost", 0)
        flags["yield_on_cost"] = "green" if yoc >= 0.065 else ("yellow" if yoc >= 0.055 else "red")

        dscr = kpis.get("dscr_yr1", 0)
        flags["dscr"] = "green" if dscr >= 1.25 else ("yellow" if dscr >= 1.10 else "red")

        em = kpis.get("equity_multiple", 0)
        flags["equity_multiple"] = "green" if em >= 2.0 else ("yellow" if em >= 1.5 else "red")

        overall_reds = sum(1 for v in flags.values() if v == "red")
        flags["overall"] = "red" if overall_reds >= 2 else ("yellow" if overall_reds == 1 else "green")

        return flags

    # ── Knowledge write-back ──────────────────────────────────────────────────
    async def _write_knowledge(self, inputs: dict, outputs: dict) -> None:
        """
        Write market assumptions used in this proforma to the knowledge base
        so future Agent 1 runs in this market benefit from accumulated data.
        """
        from app.services.knowledge_service import KnowledgeService
        kpis = outputs.get("kpis", {})

        summary = (
            f"{inputs.get('product_type', 'CRE')} {inputs.get('deal_type', 'development')} "
            f"in {inputs.get('city')}, {inputs.get('state')}. "
            f"Yield on cost: {kpis.get('yield_on_cost', 0):.1%}, "
            f"Unlevered IRR: {kpis.get('unlevered_irr', 0):.1%}, "
            f"Construction cost PSF: ${inputs.get('construction_cost_psf', 0):,.0f}"
        )
        embedding = await self._embed(summary)

        await KnowledgeService(self.db).write(
            org_id=self.org_id,
            source_agent=self.AGENT_TYPE,
            entry_type="market_assumption",
            asset_class=inputs.get("product_type"),
            geography=inputs.get("state"),
            deal_id=uuid.UUID(str(inputs["deal_id"])),
            job_id=self.job_id,
            data={
                "construction_cost_psf": inputs.get("construction_cost_psf"),
                "exit_cap_rate": inputs.get("exit_cap_rate"),
                "vacancy_pct": inputs.get("vacancy_pct"),
                "opex_pct_egi": inputs.get("opex_pct_egi"),
                "yield_on_cost": kpis.get("yield_on_cost"),
                "unlevered_irr": kpis.get("unlevered_irr"),
                "levered_irr": kpis.get("levered_irr"),
            },
            summary=summary,
            embedding=embedding,
        )

    async def _emit_completion_signal(self, inputs: dict, outputs: dict) -> None:
        """Notify Agent 2 that a new proforma is ready for capital matching."""
        await self._emit_signal(
            signal_type="proforma_completed",
            to_agent="agent2",
            deal_id=uuid.UUID(str(inputs["deal_id"])),
            payload={
                "proforma_version_id": outputs.get("proforma_version_id"),
                "product_type": inputs.get("product_type"),
                "state": inputs.get("state"),
                "city": inputs.get("city"),
                "total_project_cost": outputs.get("dashboard", {}).get("total_project_cost"),
                "hold_period_years": inputs.get("hold_period_years"),
            },
        )
