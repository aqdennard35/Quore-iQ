// src/pages/DealPipeline.tsx
// Deal pipeline — main home screen
// Architectural grid layout, dark data-dense aesthetic

import { useState, useEffect } from "react";
import { deals, fmt$, fmtPct, fmtMult, fmtK, type Deal } from "../lib/api";

const STATUS_CONFIG: Record<string, { label: string; color: string; bg: string }> = {
  active:         { label: "Active",         color: "#22C55E", bg: "#052E16" },
  under_contract: { label: "Under Contract", color: "#3B82F6", bg: "#0F172A" },
  closed:         { label: "Closed",         color: "#6B7280", bg: "#111827" },
  on_hold:        { label: "On Hold",        color: "#EAB308", bg: "#1C1A00" },
  cancelled:      { label: "Cancelled",      color: "#EF4444", bg: "#1C0A0A" },
};

const ASSET_CLASS_COLORS: Record<string, string> = {
  affordable_housing:  "#818CF8",
  multifamily:         "#34D399",
  single_family:       "#60A5FA",
  ground_up:           "#F472B6",
  office:              "#FB923C",
  industrial:          "#A78BFA",
  retail:              "#4ADE80",
  mixed_use:           "#38BDF8",
};

interface DealPipelineProps {
  onSelectDeal: (deal: Deal) => void;
  onCreateDeal: () => void;
}

export default function DealPipeline({ onSelectDeal, onCreateDeal }: DealPipelineProps) {
  const [dealList, setDealList] = useState<Deal[]>([]);
  const [loading, setLoading] = useState(true);
  const [filter, setFilter] = useState<string>("all");
  const [search, setSearch] = useState("");

  useEffect(() => {
    deals.list()
      .then(setDealList)
      .catch(() => setDealList(MOCK_DEALS))
      .finally(() => setLoading(false));
  }, []);

  const filtered = dealList.filter((d) => {
    if (filter !== "all" && d.status !== filter) return false;
    if (search && !d.address.toLowerCase().includes(search.toLowerCase()) &&
        !d.city.toLowerCase().includes(search.toLowerCase())) return false;
    return true;
  });

  const totals = {
    tpc: dealList.reduce((s, d) => s + (d.total_project_cost || 0), 0),
    equity: dealList.reduce((s, d) => s + (d.target_equity || 0), 0),
    active: dealList.filter((d) => d.status === "active").length,
  };

  return (
    <div className="h-full flex flex-col">

      {/* ── Header ──────────────────────────────────────────────── */}
      <div className="px-8 pt-7 pb-5">
        <div className="flex items-end justify-between mb-6">
          <div>
            <h1 className="text-[22px] font-bold tracking-tight text-[#E2E8F0]"
                style={{ fontFamily: "'Sora', 'DM Sans', sans-serif" }}>
              Deal Pipeline
            </h1>
            <p className="text-[12px] text-[#4B5563] mt-1">
              {dealList.length} deals · {totals.active} active
            </p>
          </div>
          <button
            onClick={onCreateDeal}
            className="flex items-center gap-2 px-4 py-2.5 rounded-lg text-[13px] font-semibold transition-all duration-150 hover:brightness-110 active:scale-[0.98]"
            style={{ background: "linear-gradient(135deg, #1D3178 0%, #2A3F7E 100%)", color: "#93B4FF" }}
          >
            <svg viewBox="0 0 16 16" fill="currentColor" className="w-3.5 h-3.5">
              <path d="M8 2a.75.75 0 01.75.75v4.5h4.5a.75.75 0 010 1.5h-4.5v4.5a.75.75 0 01-1.5 0v-4.5h-4.5a.75.75 0 010-1.5h4.5v-4.5A.75.75 0 018 2z"/>
            </svg>
            New Deal
          </button>
        </div>

        {/* Summary cards */}
        <div className="grid grid-cols-3 gap-3 mb-6">
          {[
            { label: "Total Portfolio Value", value: fmtK(totals.tpc), sub: "across all deals" },
            { label: "Total Equity Tracked",  value: fmtK(totals.equity), sub: "LP + Sponsor" },
            { label: "Active Deals",          value: String(totals.active), sub: `of ${dealList.length} total` },
          ].map((c) => (
            <div key={c.label}
                 className="px-4 py-3.5 rounded-xl border border-[#1E2433]"
                 style={{ background: "#0D1117" }}>
              <div className="text-[10px] uppercase tracking-widest text-[#374151] mb-1.5">{c.label}</div>
              <div className="text-[20px] font-bold text-[#E2E8F0]"
                   style={{ fontFamily: "'Sora', sans-serif" }}>{c.value}</div>
              <div className="text-[11px] text-[#4B5563] mt-0.5">{c.sub}</div>
            </div>
          ))}
        </div>

        {/* Filters + search */}
        <div className="flex items-center gap-3">
          <div className="relative">
            <svg viewBox="0 0 16 16" fill="currentColor"
                 className="absolute left-3 top-1/2 -translate-y-1/2 w-3 h-3 text-[#374151]">
              <path d="M6.5 12a5.5 5.5 0 100-11 5.5 5.5 0 000 11zM13 13l-3-3"/>
              <path d="M13 13l-3-3" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round"/>
            </svg>
            <input
              type="text"
              placeholder="Search deals..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              className="pl-8 pr-3 py-2 text-[12px] bg-[#0D1117] border border-[#1E2433] rounded-lg text-[#CBD5E1] placeholder-[#374151] focus:outline-none focus:border-[#2A3F7E] w-52"
            />
          </div>
          <div className="flex items-center gap-1 bg-[#0D1117] border border-[#1E2433] rounded-lg p-1">
            {["all", "active", "under_contract", "closed"].map((s) => (
              <button
                key={s}
                onClick={() => setFilter(s)}
                className={`px-3 py-1 rounded text-[11px] font-medium transition-colors ${
                  filter === s
                    ? "bg-[#1A2340] text-[#93B4FF]"
                    : "text-[#4B5563] hover:text-[#6B7280]"
                }`}
              >
                {s === "all" ? "All" : STATUS_CONFIG[s]?.label || s}
              </button>
            ))}
          </div>
        </div>
      </div>

      {/* ── Table ───────────────────────────────────────────────── */}
      <div className="flex-1 overflow-auto px-8 pb-8">
        {loading ? (
          <LoadingSkeleton />
        ) : filtered.length === 0 ? (
          <EmptyState onCreateDeal={onCreateDeal} />
        ) : (
          <table className="w-full border-collapse">
            <thead>
              <tr className="text-[10px] uppercase tracking-[0.12em] text-[#374151]">
                {["Deal", "Type", "Status", "TPC", "Equity Req.", "Levered IRR", "EMx", ""].map((h) => (
                  <th key={h} className="text-left py-2 px-3 font-medium border-b border-[#1A1F2E]">
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {filtered.map((deal, i) => {
                const status = STATUS_CONFIG[deal.status] || STATUS_CONFIG.active;
                const acColor = ASSET_CLASS_COLORS[deal.asset_class] || "#6B7280";
                return (
                  <tr
                    key={deal.id}
                    onClick={() => onSelectDeal(deal)}
                    className="border-b border-[#141926] cursor-pointer transition-colors hover:bg-[#0D1117] group"
                    style={{ animationDelay: `${i * 30}ms` }}
                  >
                    {/* Deal name */}
                    <td className="py-3.5 px-3">
                      <div className="font-medium text-[13px] text-[#CBD5E1] group-hover:text-white transition-colors">
                        {deal.address}
                      </div>
                      <div className="text-[11px] text-[#374151] mt-0.5">
                        {deal.city}, {deal.state}
                      </div>
                    </td>

                    {/* Asset class */}
                    <td className="py-3.5 px-3">
                      <span className="text-[11px] px-2 py-0.5 rounded"
                            style={{ color: acColor, background: `${acColor}18` }}>
                        {deal.asset_class?.replace(/_/g, " ") || "—"}
                      </span>
                    </td>

                    {/* Status */}
                    <td className="py-3.5 px-3">
                      <span className="text-[11px] px-2 py-0.5 rounded font-medium"
                            style={{ color: status.color, background: status.bg }}>
                        {status.label}
                      </span>
                    </td>

                    {/* TPC */}
                    <td className="py-3.5 px-3 text-[12px] font-mono text-[#CBD5E1]">
                      {fmtK(deal.total_project_cost)}
                    </td>

                    {/* Equity */}
                    <td className="py-3.5 px-3 text-[12px] font-mono text-[#CBD5E1]">
                      {fmtK(deal.target_equity)}
                    </td>

                    {/* Levered IRR */}
                    <td className="py-3.5 px-3 text-[12px] font-mono">
                      <IRRCell value={deal.target_irr} />
                    </td>

                    {/* EMx */}
                    <td className="py-3.5 px-3 text-[12px] font-mono text-[#CBD5E1]">
                      {fmtMult(deal.target_em)}
                    </td>

                    {/* Arrow */}
                    <td className="py-3.5 px-3 text-[#1E2433] group-hover:text-[#2A3F7E] transition-colors">
                      <svg viewBox="0 0 16 16" fill="currentColor" className="w-3.5 h-3.5">
                        <path d="M6.22 3.22a.75.75 0 011.06 0l4.25 4.25a.75.75 0 010 1.06l-4.25 4.25a.75.75 0 01-1.06-1.06L9.94 8 6.22 4.28a.75.75 0 010-1.06z"/>
                      </svg>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}

function IRRCell({ value }: { value?: number }) {
  if (value == null) return <span className="text-[#374151]">—</span>;
  const pct = value * 100;
  const color = pct >= 15 ? "#22C55E" : pct >= 8 ? "#EAB308" : "#EF4444";
  return <span style={{ color }}>{fmtPct(value)}</span>;
}

function LoadingSkeleton() {
  return (
    <div className="space-y-2 pt-2">
      {[...Array(6)].map((_, i) => (
        <div key={i} className="h-14 rounded-lg bg-[#0D1117] animate-pulse border border-[#141926]" />
      ))}
    </div>
  );
}

function EmptyState({ onCreateDeal }: { onCreateDeal: () => void }) {
  return (
    <div className="flex flex-col items-center justify-center h-64 text-center">
      <div className="w-16 h-16 rounded-2xl bg-[#0D1117] border border-[#1E2433] flex items-center justify-center mb-4">
        <svg viewBox="0 0 24 24" fill="none" stroke="#2A3F7E" strokeWidth="1.5" className="w-7 h-7">
          <rect x="3" y="3" width="18" height="18" rx="2"/>
          <path d="M9 9h6M9 12h6M9 15h4"/>
        </svg>
      </div>
      <div className="text-[14px] font-medium text-[#CBD5E1] mb-1">No deals yet</div>
      <div className="text-[12px] text-[#374151] mb-4">Create your first deal to get started</div>
      <button onClick={onCreateDeal}
              className="px-4 py-2 rounded-lg text-[12px] font-semibold text-[#93B4FF]"
              style={{ background: "#1A2340" }}>
        Create Deal
      </button>
    </div>
  );
}

// Mock data for dev/demo when API isn't running
const MOCK_DEALS: Deal[] = [
  {
    id: "d1", org_id: "org1",
    address: "245 Skyland Drive", city: "Charlotte", state: "NC",
    asset_class: "affordable_housing", deal_type: "ground_up",
    status: "active",
    total_project_cost: 719_207, target_equity: 213_375,
    target_irr: null, target_em: 0.54,
    created_at: "2026-01-06T00:00:00Z", updated_at: "2026-03-15T00:00:00Z",
  },
  {
    id: "d2", org_id: "org1",
    address: "Brookhill Village", city: "Charlotte", state: "NC",
    asset_class: "affordable_housing", deal_type: "redevelopment",
    status: "active",
    total_project_cost: 12_500_000, target_equity: 3_200_000,
    target_irr: 0.14, target_em: 1.65,
    created_at: "2025-11-01T00:00:00Z", updated_at: "2026-02-20T00:00:00Z",
  },
  {
    id: "d3", org_id: "org1",
    address: "Mosaic Village II", city: "Charlotte", state: "NC",
    asset_class: "multifamily", deal_type: "ground_up",
    status: "under_contract",
    total_project_cost: 8_750_000, target_equity: 2_400_000,
    target_irr: 0.18, target_em: 1.82,
    created_at: "2025-09-15T00:00:00Z", updated_at: "2026-01-10T00:00:00Z",
  },
  {
    id: "d4", org_id: "org1",
    address: "Westwood Reserve", city: "Charlotte", state: "NC",
    asset_class: "single_family", deal_type: "ground_up",
    status: "active",
    total_project_cost: 3_200_000, target_equity: 890_000,
    target_irr: 0.22, target_em: 2.10,
    created_at: "2026-02-01T00:00:00Z", updated_at: "2026-03-28T00:00:00Z",
  },
];
