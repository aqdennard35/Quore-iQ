// src/App.tsx
// Quore iQ Platform — Main application router
// All pages wired together with Shell navigation

import { useState, useEffect } from "react";
import Shell from "./components/Shell";
import DealPipeline from "./pages/DealPipeline";
import ProformaDashboard from "./pages/ProformaDashboard";
import { CapitalMatchPage, ApprovalQueuePage } from "./pages/CapitalMatch";
import PartnerDatabase from "./pages/PartnerDatabase";
import {
  proforma, capital, jobs, deals as dealsApi,
  type Deal, type AgentJob,
  type ProformaTriggerInput, type UnitMixRow,
} from "./lib/api";

type Page = "deals" | "proforma" | "capital" | "queue" | "partners";

export default function App() {
  const [page, setPage] = useState<Page>("deals");
  const [selectedDeal, setSelectedDeal] = useState<Deal | null>(null);
  const [showCreateDeal, setShowCreateDeal] = useState(false);
  const [showProformaForm, setShowProformaForm] = useState(false);
  const [runningJobs, setRunningJobs] = useState<Record<string, AgentJob>>({});

  const handleNavigate = (p: string) => {
    setPage(p as Page);
    if (p === "deals") setSelectedDeal(null);
  };

  const handleSelectDeal = (deal: Deal) => {
    setSelectedDeal(deal);
    setPage("proforma");
  };

  const handleTriggerProforma = () => {
    if (!selectedDeal) return;
    setShowProformaForm(true);
  };

  const handleTriggerCapitalMatch = async () => {
    if (!selectedDeal) return;
    try {
      const result = await capital.triggerMatch({ deal_id: selectedDeal.id });
      const job = await jobs.get(result.job_id);
      setRunningJobs((prev) => ({ ...prev, [result.job_id]: job }));
    } catch (e) {
      console.error("Match trigger failed:", e);
    }
  };

  const activeJob = selectedDeal
    ? Object.values(runningJobs).find((j) => j.deal_id === selectedDeal.id)
    : null;

  return (
    <Shell
      activePage={page}
      onNavigate={handleNavigate}
      dealName={selectedDeal?.address}
    >
      {page === "deals" && (
        <DealPipeline
          onSelectDeal={handleSelectDeal}
          onCreateDeal={() => setShowCreateDeal(true)}
        />
      )}
      {page === "proforma" && selectedDeal && (
        <ProformaDashboard
          deal={selectedDeal}
          onTriggerAgent={handleTriggerProforma}
        />
      )}
      {page === "capital" && selectedDeal && (
        <CapitalMatchPage
          deal={selectedDeal}
          onTriggerAgent={handleTriggerCapitalMatch}
        />
      )}
      {page === "queue" && <ApprovalQueuePage />}
      {page === "partners" && <PartnerDatabase />}
      {page === "proforma" && !selectedDeal && (
        <NoDealSelected onGoToPipeline={() => setPage("deals")} />
      )}
      {page === "capital" && !selectedDeal && (
        <NoDealSelected onGoToPipeline={() => setPage("deals")} />
      )}

      {/* ── Modals ─────────────────────────────────────────────── */}
      {showCreateDeal && (
        <CreateDealModal
          onClose={() => setShowCreateDeal(false)}
          onCreate={(deal) => {
            setSelectedDeal(deal);
            setPage("proforma");
            setShowCreateDeal(false);
          }}
        />
      )}
      {showProformaForm && selectedDeal && (
        <ProformaFormModal
          deal={selectedDeal}
          onClose={() => setShowProformaForm(false)}
          onSubmit={async (inputs) => {
            const result = await proforma.trigger(inputs);
            const job = await jobs.get(result.job_id);
            setRunningJobs((prev) => ({ ...prev, [result.job_id]: job }));
            setShowProformaForm(false);
          }}
        />
      )}
    </Shell>
  );
}

// ─────────────────────────────────────────────────────────────────────────────
// Create Deal Modal
// ─────────────────────────────────────────────────────────────────────────────

function CreateDealModal({ onClose, onCreate }: {
  onClose: () => void;
  onCreate: (deal: Deal) => void;
}) {
  const [form, setForm] = useState({
    address: "", city: "", state: "NC",
    asset_class: "affordable_housing",
    deal_type: "ground_up",
    notes: "",
  });
  const [submitting, setSubmitting] = useState(false);

  const handleSubmit = async () => {
    if (!form.address || !form.city) return;
    setSubmitting(true);
    try {
      const deal = await dealsApi.create({
        address: form.address, city: form.city, state: form.state,
        asset_class: form.asset_class, deal_type: form.deal_type,
        status: "active", notes: form.notes,
      });
      onCreate(deal);
    } catch {
      // Use mock deal in dev
      onCreate({
        id: `d${Date.now()}`, org_id: "org1",
        address: form.address, city: form.city, state: form.state,
        asset_class: form.asset_class, deal_type: form.deal_type,
        status: "active",
        created_at: new Date().toISOString(), updated_at: new Date().toISOString(),
      });
    }
    setSubmitting(false);
  };

  return (
    <Modal title="New Deal" onClose={onClose}>
      <div className="space-y-4">
        <Field label="Address / Deal Name *">
          <input value={form.address} onChange={(e) => setForm(f => ({ ...f, address: e.target.value }))}
                 placeholder="245 Skyland Drive" className={INPUT_CLASS} />
        </Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label="City *">
            <input value={form.city} onChange={(e) => setForm(f => ({ ...f, city: e.target.value }))}
                   placeholder="Charlotte" className={INPUT_CLASS} />
          </Field>
          <Field label="State">
            <input value={form.state} onChange={(e) => setForm(f => ({ ...f, state: e.target.value }))}
                   placeholder="NC" maxLength={2} className={INPUT_CLASS} />
          </Field>
        </div>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Asset Class">
            <select value={form.asset_class} onChange={(e) => setForm(f => ({ ...f, asset_class: e.target.value }))}
                    className={INPUT_CLASS}>
              <option value="affordable_housing">Affordable Housing</option>
              <option value="multifamily">Multifamily</option>
              <option value="single_family">Single Family</option>
              <option value="mixed_use">Mixed Use</option>
              <option value="industrial">Industrial</option>
              <option value="office">Office</option>
              <option value="retail">Retail</option>
            </select>
          </Field>
          <Field label="Deal Type">
            <select value={form.deal_type} onChange={(e) => setForm(f => ({ ...f, deal_type: e.target.value }))}
                    className={INPUT_CLASS}>
              <option value="ground_up">Ground Up</option>
              <option value="redevelopment">Redevelopment</option>
              <option value="value_add">Value Add</option>
              <option value="acquisition">Acquisition</option>
            </select>
          </Field>
        </div>
        <Field label="Notes">
          <textarea value={form.notes} onChange={(e) => setForm(f => ({ ...f, notes: e.target.value }))}
                    rows={2} className={`${INPUT_CLASS} resize-none`} placeholder="Optional notes..." />
        </Field>
      </div>
      <div className="flex gap-2 mt-6">
        <button onClick={onClose} className={CANCEL_BTN}>Cancel</button>
        <button onClick={handleSubmit} disabled={!form.address || !form.city || submitting}
                className={`${SUBMIT_BTN} flex-1`}>
          {submitting ? "Creating..." : "Create Deal"}
        </button>
      </div>
    </Modal>
  );
}

// ─────────────────────────────────────────────────────────────────────────────
// Proforma Form Modal (Agent 1 trigger)
// ─────────────────────────────────────────────────────────────────────────────

function ProformaFormModal({ deal, onClose, onSubmit }: {
  deal: Deal;
  onClose: () => void;
  onSubmit: (inputs: ProformaTriggerInput) => Promise<void>;
}) {
  const [submitting, setSubmitting] = useState(false);
  const [unitMix, setUnitMix] = useState<UnitMixRow[]>([
    { unit_type: "BMR Duet", unit_count: 2, sale_price: 285_000, size_sf: 1750, cost_per_unit: 253_750 },
  ]);
  const [params, setParams] = useState({
    ae_cost: 65_000, consultant_cost: 40_000, other_soft_costs: 30_000,
    development_fee_pct: 0.10, construction_start_month: 7, construction_end_month: 15,
    sale_start_month: 20, sale_end_month: 22,
    loan_ltc_pct: 0.65, loan_interest_rate: 0.12, selling_cost_pct: 0.05,
    municipal_subsidy: 150_000, sponsor_equity_pct: 0.30, lp_equity_pct: 0.70,
  });

  const addUnit = () => setUnitMix(m => [...m, { unit_type: "", unit_count: 1, sale_price: 0, size_sf: 0, cost_per_unit: 0 }]);
  const removeUnit = (i: number) => setUnitMix(m => m.filter((_, j) => j !== i));
  const updateUnit = (i: number, k: keyof UnitMixRow, v: string) =>
    setUnitMix(m => m.map((row, j) => j === i ? { ...row, [k]: typeof row[k] === "number" ? Number(v) : v } : row));

  const handleSubmit = async () => {
    setSubmitting(true);
    try {
      await onSubmit({
        deal_id: deal.id,
        product_type: deal.asset_class,
        deal_type: deal.deal_type,
        city: deal.city, state: deal.state,
        unit_mix: unitMix,
        ...params,
      });
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Modal title={`Run Proforma — ${deal.address}`} onClose={onClose} wide>
      <div className="space-y-5 max-h-[60vh] overflow-y-auto pr-1">

        {/* Unit mix */}
        <div>
          <div className="flex items-center justify-between mb-2">
            <label className={LABEL_CLASS}>Unit Mix</label>
            <button onClick={addUnit} className="text-[11px] text-[#3B5BDB] hover:text-[#93B4FF]">+ Add row</button>
          </div>
          <div className="space-y-2">
            {unitMix.map((row, i) => (
              <div key={i} className="grid grid-cols-5 gap-2 items-center">
                <input value={row.unit_type} onChange={(e) => updateUnit(i, "unit_type", e.target.value)}
                       placeholder="Unit type" className={`${INPUT_CLASS} col-span-1`} />
                <input type="number" value={row.unit_count} onChange={(e) => updateUnit(i, "unit_count", e.target.value)}
                       placeholder="Count" className={INPUT_CLASS} />
                <input type="number" value={row.sale_price} onChange={(e) => updateUnit(i, "sale_price", e.target.value)}
                       placeholder="Sale price" className={INPUT_CLASS} />
                <input type="number" value={row.cost_per_unit} onChange={(e) => updateUnit(i, "cost_per_unit", e.target.value)}
                       placeholder="Cost/unit" className={INPUT_CLASS} />
                <button onClick={() => removeUnit(i)} className="text-[#374151] hover:text-[#EF4444] text-center">✕</button>
              </div>
            ))}
          </div>
        </div>

        {/* Soft costs */}
        <div>
          <label className={LABEL_CLASS}>Soft Costs</label>
          <div className="grid grid-cols-3 gap-3 mt-2">
            {[
              { k: "ae_cost", label: "A&E" },
              { k: "consultant_cost", label: "Consultants" },
              { k: "other_soft_costs", label: "Other" },
            ].map(({ k, label }) => (
              <Field key={k} label={label}>
                <input type="number" value={(params as Record<string, number>)[k]}
                       onChange={(e) => setParams(p => ({ ...p, [k]: Number(e.target.value) }))}
                       className={INPUT_CLASS} />
              </Field>
            ))}
          </div>
        </div>

        {/* Timeline */}
        <div>
          <label className={LABEL_CLASS}>Timeline (months)</label>
          <div className="grid grid-cols-4 gap-3 mt-2">
            {[
              { k: "construction_start_month", label: "Const. Start" },
              { k: "construction_end_month", label: "Const. End" },
              { k: "sale_start_month", label: "Sale Start" },
              { k: "sale_end_month", label: "Sale End" },
            ].map(({ k, label }) => (
              <Field key={k} label={label}>
                <input type="number" value={(params as Record<string, number>)[k]}
                       onChange={(e) => setParams(p => ({ ...p, [k]: Number(e.target.value) }))}
                       className={INPUT_CLASS} />
              </Field>
            ))}
          </div>
        </div>

        {/* Financing */}
        <div>
          <label className={LABEL_CLASS}>Financing</label>
          <div className="grid grid-cols-3 gap-3 mt-2">
            {[
              { k: "loan_ltc_pct", label: "LTC %" },
              { k: "loan_interest_rate", label: "Interest Rate" },
              { k: "municipal_subsidy", label: "Subsidy" },
            ].map(({ k, label }) => (
              <Field key={k} label={label}>
                <input type="number" step="0.01" value={(params as Record<string, number>)[k]}
                       onChange={(e) => setParams(p => ({ ...p, [k]: Number(e.target.value) }))}
                       className={INPUT_CLASS} />
              </Field>
            ))}
          </div>
        </div>

        {/* Partnership */}
        <div>
          <label className={LABEL_CLASS}>Partnership</label>
          <div className="grid grid-cols-2 gap-3 mt-2">
            {[
              { k: "lp_equity_pct", label: "LP Equity %" },
              { k: "sponsor_equity_pct", label: "Sponsor Equity %" },
            ].map(({ k, label }) => (
              <Field key={k} label={label}>
                <input type="number" step="0.01" value={(params as Record<string, number>)[k]}
                       onChange={(e) => setParams(p => ({ ...p, [k]: Number(e.target.value) }))}
                       className={INPUT_CLASS} />
              </Field>
            ))}
          </div>
        </div>
      </div>

      <div className="flex gap-2 mt-6">
        <button onClick={onClose} className={CANCEL_BTN}>Cancel</button>
        <button onClick={handleSubmit} disabled={unitMix.length === 0 || submitting}
                className={`${SUBMIT_BTN} flex-1`}>
          {submitting ? "Queuing..." : "Run Proforma"}
        </button>
      </div>
    </Modal>
  );
}

// ─────────────────────────────────────────────────────────────────────────────
// Shared UI primitives
// ─────────────────────────────────────────────────────────────────────────────

function Modal({ title, onClose, children, wide = false }: {
  title: string; onClose: () => void; children: React.ReactNode; wide?: boolean;
}) {
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center"
         style={{ background: "rgba(0,0,0,0.7)", backdropFilter: "blur(4px)" }}>
      <div className={`${wide ? "w-[680px]" : "w-[460px]"} rounded-2xl border border-[#1E2433] overflow-hidden`}
           style={{ background: "#0D1117" }}>
        <div className="flex items-center justify-between px-6 py-4 border-b border-[#1E2433]">
          <h3 className="text-[14px] font-semibold text-[#E2E8F0]"
              style={{ fontFamily: "'Sora', sans-serif" }}>{title}</h3>
          <button onClick={onClose} className="text-[#374151] hover:text-[#6B7280]">
            <svg viewBox="0 0 16 16" fill="currentColor" className="w-4 h-4">
              <path d="M3.72 3.72a.75.75 0 011.06 0L8 6.94l3.22-3.22a.75.75 0 111.06 1.06L9.06 8l3.22 3.22a.75.75 0 11-1.06 1.06L8 9.06l-3.22 3.22a.75.75 0 01-1.06-1.06L6.94 8 3.72 4.78a.75.75 0 010-1.06z"/>
            </svg>
          </button>
        </div>
        <div className="px-6 py-5">{children}</div>
      </div>
    </div>
  );
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div>
      <label className={LABEL_CLASS}>{label}</label>
      <div className="mt-1">{children}</div>
    </div>
  );
}

function NoDealSelected({ onGoToPipeline }: { onGoToPipeline: () => void }) {
  return (
    <div className="flex flex-col items-center justify-center h-full text-center">
      <div className="text-[13px] text-[#374151] mb-3">No deal selected</div>
      <button onClick={onGoToPipeline}
              className="px-4 py-2 rounded-lg text-[12px] font-semibold text-[#93B4FF]"
              style={{ background: "#1A2340" }}>
        Go to Pipeline
      </button>
    </div>
  );
}

const INPUT_CLASS = "w-full px-3 py-2 text-[12px] bg-[#0A0C10] border border-[#1E2433] rounded-lg text-[#CBD5E1] placeholder-[#374151] focus:outline-none focus:border-[#2A3F7E]";
const LABEL_CLASS = "text-[10px] uppercase tracking-wider text-[#374151] font-medium";
const CANCEL_BTN = "px-4 py-2.5 rounded-lg text-[12px] font-semibold text-[#4B5563] bg-[#141926] hover:bg-[#1A2340] transition-colors";
const SUBMIT_BTN = "py-2.5 rounded-lg text-[12px] font-semibold transition-all disabled:opacity-40 hover:brightness-110 text-center";
// Applying styles inline to submit button
const _unused = SUBMIT_BTN; // ensure var used
