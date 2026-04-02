// src/pages/ProformaDashboard.tsx
// Agent 1 output screen — the heart of the platform
// Shows KPI cards, S&U stack, monthly CF chart, confidence + audit trail

import { useState, useEffect } from "react";
import {
  proforma, jobs, fmt$, fmtPct, fmtMult, fmtK,
  type Deal, type ProformaVersion, type AgentJob,
  type ProformaKPIs, type SourcesUses, type WaterfallOutput,
} from "../lib/api";

interface ProformaDashboardProps {
  deal: Deal;
  onTriggerAgent: () => void;
}

export default function ProformaDashboard({ deal, onTriggerAgent }: ProformaDashboardProps) {
  const [version, setVersion] = useState<ProformaVersion | null>(null);
  const [runningJob, setRunningJob] = useState<AgentJob | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    proforma.getVersions(deal.id)
      .then((vs) => { if (vs.length > 0) setVersion(vs[0]); })
      .catch(() => setVersion(MOCK_VERSION))
      .finally(() => setLoading(false));
  }, [deal.id]);

  // Poll running job
  useEffect(() => {
    if (!runningJob || runningJob.status === "completed" || runningJob.status === "failed") return;
    const id = setInterval(() => {
      jobs.get(runningJob.id).then((j) => {
        setRunningJob(j);
        if (j.status === "completed") {
          proforma.getVersions(deal.id).then((vs) => { if (vs.length) setVersion(vs[0]); });
        }
      });
    }, 2000);
    return () => clearInterval(id);
  }, [runningJob, deal.id]);

  const outputs = version?.outputs;
  const kpis = outputs?.kpis;
  const su = outputs?.sources_uses;
  const wf = outputs?.waterfall;
  const monthly = outputs?.monthly;

  return (
    <div className="h-full overflow-auto">
      <div className="px-8 py-7 max-w-[1400px]">

        {/* ── Header ──────────────────────────────────────────── */}
        <div className="flex items-start justify-between mb-7">
          <div>
            <h2 className="text-[20px] font-bold text-[#E2E8F0]"
                style={{ fontFamily: "'Sora', sans-serif" }}>
              {deal.address}
            </h2>
            <div className="flex items-center gap-3 mt-1.5">
              <span className="text-[12px] text-[#4B5563]">
                {deal.city}, {deal.state}
              </span>
              <span className="text-[#1E2433]">·</span>
              <span className="text-[11px] text-[#4B5563]">
                {deal.asset_class?.replace(/_/g, " ")} · {deal.deal_type?.replace(/_/g, " ")}
              </span>
              {version && (
                <>
                  <span className="text-[#1E2433]">·</span>
                  <span className="text-[11px] text-[#374151]">
                    v{version.version_number} ·{" "}
                    {new Date(version.created_at).toLocaleDateString("en-US", {
                      month: "short", day: "numeric", year: "numeric"
                    })}
                  </span>
                </>
              )}
            </div>
          </div>
          <div className="flex items-center gap-3">
            {outputs?.confidence_score != null && (
              <ConfidencePill
                score={outputs.confidence_score}
                level={outputs.confidence_level || "medium"}
                inferredCount={outputs.inferred_inputs?.length || 0}
              />
            )}
            <button
              onClick={onTriggerAgent}
              disabled={runningJob?.status === "running" || runningJob?.status === "queued"}
              className="flex items-center gap-2 px-4 py-2 rounded-lg text-[12px] font-semibold transition-all disabled:opacity-40"
              style={{ background: "#1A2340", color: "#93B4FF" }}
            >
              {(runningJob?.status === "running" || runningJob?.status === "queued") ? (
                <>
                  <span className="w-3 h-3 border border-[#3B5BDB] border-t-transparent rounded-full animate-spin" />
                  Running...
                </>
              ) : (
                <>
                  <svg viewBox="0 0 16 16" fill="currentColor" className="w-3.5 h-3.5">
                    <path d="M8 14A6 6 0 108 2a6 6 0 000 12zM6.5 5.5l4 2.5-4 2.5V5.5z"/>
                  </svg>
                  Run Proforma
                </>
              )}
            </button>
          </div>
        </div>

        {/* Running job progress */}
        {runningJob && runningJob.status !== "completed" && runningJob.status !== "failed" && (
          <JobProgress job={runningJob} />
        )}

        {loading ? <LoadingSkeleton /> : !outputs ? (
          <EmptyProforma onRun={onTriggerAgent} />
        ) : (
          <>
            {/* ── KPI cards ─────────────────────────────────────── */}
            <div className="grid grid-cols-5 gap-3 mb-6">
              <KPICard label="Total Project Cost"  value={fmtK(kpis?.total_project_cost)} accent="#3B5BDB" />
              <KPICard label="Equity Required"     value={fmtK(kpis?.total_equity_required)} accent="#8B5CF6" />
              <KPICard label="A&D Loan"             value={fmtK(kpis?.loan_amount)} accent="#06B6D4" />
              <KPICard label="Levered IRR"          value={fmtPct(kpis?.levered_irr)} accent={irrAccent(kpis?.levered_irr)} />
              <KPICard label="Equity Multiple"      value={fmtMult(kpis?.equity_multiple)} accent={emAccent(kpis?.equity_multiple)} />
            </div>

            <div className="grid grid-cols-3 gap-3 mb-6">
              <KPICard label="Gross Revenue"        value={fmtK(kpis?.gross_revenue)} accent="#10B981" small />
              <KPICard label="Net Revenue"           value={fmtK(kpis?.net_revenue)} accent="#10B981" small />
              <KPICard label="Net Profit (Levered)"  value={fmtK(kpis?.net_profit_levered)}
                       accent={kpis?.net_profit_levered != null && kpis.net_profit_levered < 0 ? "#EF4444" : "#10B981"} small />
            </div>

            {/* ── Sources & Uses + Waterfall ─────────────────────── */}
            <div className="grid grid-cols-2 gap-4 mb-6">
              <SourcesUsesPanel su={su!} />
              <WaterfallPanel wf={wf!} />
            </div>

            {/* ── Monthly cash flow ──────────────────────────────── */}
            {monthly && <CashFlowChart monthly={monthly} />}

            {/* ── Audit notes ────────────────────────────────────── */}
            {outputs.audit_notes && outputs.audit_notes.length > 0 && (
              <AuditNotes notes={outputs.audit_notes} inferred={outputs.inferred_inputs || []} />
            )}
          </>
        )}
      </div>
    </div>
  );
}

// ── Sub-components ────────────────────────────────────────────────────────────

function KPICard({ label, value, accent, small = false }: {
  label: string; value: string; accent: string; small?: boolean;
}) {
  return (
    <div className={`rounded-xl border border-[#1E2433] px-4 ${small ? "py-3" : "py-4"}`}
         style={{ background: "#0D1117" }}>
      <div className="text-[10px] uppercase tracking-widest text-[#374151] mb-2">{label}</div>
      <div className={`font-bold tabular-nums ${small ? "text-[18px]" : "text-[22px]"}`}
           style={{ color: accent, fontFamily: "'Sora', sans-serif" }}>
        {value}
      </div>
    </div>
  );
}

function ConfidencePill({ score, level, inferredCount }: {
  score: number; level: string; inferredCount: number;
}) {
  const color = level === "high" ? "#22C55E" : level === "medium" ? "#EAB308" : "#EF4444";
  const label = { high: "High Confidence", medium: "Medium Confidence", low: "Low Confidence" }[level] || level;
  return (
    <div className="flex items-center gap-2 px-3 py-1.5 rounded-lg border"
         style={{ borderColor: `${color}40`, background: `${color}0C` }}>
      <div className="w-1.5 h-1.5 rounded-full" style={{ background: color }} />
      <span className="text-[11px] font-medium" style={{ color }}>{label}</span>
      <span className="text-[11px] text-[#4B5563]">
        {Math.round(score * 100)}%
        {inferredCount > 0 && ` · ${inferredCount} inferred`}
      </span>
    </div>
  );
}

function SourcesUsesPanel({ su }: { su: SourcesUses }) {
  const items = [
    { label: "Construction", value: su.construction_cost, color: "#3B5BDB" },
    { label: "Soft Costs", value: su.soft_costs, color: "#8B5CF6" },
    { label: "Interest Reserve", value: su.interest_reserve_estimate, color: "#06B6D4" },
    { label: "Land", value: su.land_cost, color: "#64748B" },
  ];
  const total = su.total_project_cost;
  const sources = [
    { label: "Equity", value: su.equity_total, color: "#8B5CF6" },
    { label: "Debt (A&D)", value: su.debt_total, color: "#3B5BDB" },
    { label: "Subsidy", value: su.municipal_subsidy, color: "#10B981" },
  ];

  return (
    <div className="rounded-xl border border-[#1E2433] p-5" style={{ background: "#0D1117" }}>
      <h3 className="text-[12px] font-semibold uppercase tracking-wider text-[#4B5563] mb-4">
        Sources & Uses
      </h3>
      <div className="space-y-4">
        <div>
          <div className="text-[10px] text-[#374151] uppercase tracking-wider mb-2">Uses</div>
          <div className="flex h-5 rounded-full overflow-hidden gap-px">
            {items.filter(i => i.value > 0).map((item) => (
              <div key={item.label}
                   style={{ width: `${(item.value / total) * 100}%`, background: item.color }}
                   title={`${item.label}: ${fmtK(item.value)}`} />
            ))}
          </div>
          <div className="grid grid-cols-2 gap-x-4 gap-y-1.5 mt-3">
            {items.map((item) => (
              <div key={item.label} className="flex items-center justify-between">
                <div className="flex items-center gap-1.5">
                  <div className="w-2 h-2 rounded-sm" style={{ background: item.color }} />
                  <span className="text-[11px] text-[#6B7280]">{item.label}</span>
                </div>
                <span className="text-[11px] font-mono text-[#CBD5E1]">{fmtK(item.value)}</span>
              </div>
            ))}
            <div className="flex items-center justify-between col-span-2 pt-1 border-t border-[#1A1F2E]">
              <span className="text-[11px] font-semibold text-[#CBD5E1]">Total</span>
              <span className="text-[11px] font-mono font-bold text-[#E2E8F0]">{fmtK(total)}</span>
            </div>
          </div>
        </div>
        <div>
          <div className="text-[10px] text-[#374151] uppercase tracking-wider mb-2">Sources</div>
          <div className="grid grid-cols-2 gap-x-4 gap-y-1.5">
            {sources.map((s) => (
              <div key={s.label} className="flex items-center justify-between">
                <div className="flex items-center gap-1.5">
                  <div className="w-2 h-2 rounded-sm" style={{ background: s.color }} />
                  <span className="text-[11px] text-[#6B7280]">{s.label}</span>
                </div>
                <span className="text-[11px] font-mono text-[#CBD5E1]">{fmtK(s.value)}</span>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}

function WaterfallPanel({ wf }: { wf: WaterfallOutput }) {
  return (
    <div className="rounded-xl border border-[#1E2433] p-5" style={{ background: "#0D1117" }}>
      <h3 className="text-[12px] font-semibold uppercase tracking-wider text-[#4B5563] mb-4">
        Partnership Waterfall
      </h3>
      <div className="grid grid-cols-2 gap-6">
        {[
          { label: "LP", pct: wf.lp_equity_pct, contrib: wf.lp_equity_contribution,
            distrib: wf.lp_distributions, irr: wf.lp_irr, em: wf.lp_equity_multiple, color: "#3B5BDB" },
          { label: "Sponsor", pct: wf.sponsor_equity_pct, contrib: wf.sponsor_equity_contribution,
            distrib: wf.sponsor_distributions, irr: wf.sponsor_irr, em: wf.sponsor_equity_multiple, color: "#8B5CF6" },
        ].map((p) => (
          <div key={p.label}
               className="rounded-lg p-3.5 border"
               style={{ borderColor: `${p.color}30`, background: `${p.color}08` }}>
            <div className="flex items-center justify-between mb-3">
              <span className="text-[12px] font-bold" style={{ color: p.color }}>{p.label}</span>
              <span className="text-[11px] px-2 py-0.5 rounded" style={{ background: `${p.color}20`, color: p.color }}>
                {fmtPct(p.pct, 0)} stake
              </span>
            </div>
            <div className="space-y-2">
              {[
                { k: "Contributed", v: fmtK(p.contrib) },
                { k: "Distributions", v: fmtK(p.distrib) },
                { k: "IRR", v: fmtPct(p.irr) },
                { k: "Equity Multiple", v: fmtMult(p.em) },
              ].map(({ k, v }) => (
                <div key={k} className="flex justify-between">
                  <span className="text-[11px] text-[#4B5563]">{k}</span>
                  <span className="text-[11px] font-mono text-[#CBD5E1]">{v}</span>
                </div>
              ))}
            </div>
          </div>
        ))}
      </div>
      <div className="mt-3 pt-3 border-t border-[#1A1F2E] flex justify-between">
        <span className="text-[11px] text-[#4B5563]">Preferred Return</span>
        <span className="text-[11px] font-mono text-[#CBD5E1]">{fmtPct(wf.preferred_return)}</span>
      </div>
    </div>
  );
}

function CashFlowChart({ monthly }: { monthly: { months: number[]; net_levered: number[]; lot_sales: number[]; loan_balance: number[] } }) {
  const active = monthly.months.filter((_, i) =>
    monthly.net_levered[i] !== 0 || monthly.lot_sales[i] !== 0
  );
  if (active.length === 0) return null;

  const lastActive = monthly.months.findIndex((_, i) =>
    i > 0 && monthly.net_levered.slice(i).every(v => v === 0) && monthly.lot_sales.slice(i).every(v => v === 0)
  );
  const displayMonths = lastActive > 0 ? lastActive + 2 : Math.min(30, monthly.months.length);

  const levered = monthly.net_levered.slice(0, displayMonths);
  const sales = monthly.lot_sales.slice(0, displayMonths);
  const maxVal = Math.max(...levered.map(Math.abs), ...sales);

  const W = 600; const H = 100; const BAR_W = Math.max(2, W / displayMonths - 1);

  return (
    <div className="rounded-xl border border-[#1E2433] p-5 mb-6" style={{ background: "#0D1117" }}>
      <div className="flex items-center justify-between mb-4">
        <h3 className="text-[12px] font-semibold uppercase tracking-wider text-[#4B5563]">
          Monthly Cash Flow
        </h3>
        <div className="flex items-center gap-4 text-[10px] text-[#374151]">
          <span className="flex items-center gap-1.5">
            <span className="w-2 h-2 rounded-sm bg-[#3B5BDB]" />Net Levered CF
          </span>
          <span className="flex items-center gap-1.5">
            <span className="w-2 h-2 rounded-sm bg-[#10B981]" />Lot Sales
          </span>
        </div>
      </div>
      <svg viewBox={`0 0 ${W} ${H + 20}`} className="w-full">
        {/* Zero line */}
        <line x1="0" y1={H / 2} x2={W} y2={H / 2} stroke="#1E2433" strokeWidth="1"/>
        {/* Bars */}
        {levered.map((v, i) => {
          const barH = maxVal > 0 ? Math.abs(v) / maxVal * (H / 2 - 4) : 0;
          const isPos = v >= 0;
          const x = i * (W / displayMonths);
          const y = isPos ? H / 2 - barH : H / 2;
          return (
            <rect key={`l${i}`} x={x} y={y} width={BAR_W * 0.6}
              height={Math.max(barH, 1)}
              fill={isPos ? "#3B5BDB" : "#EF4444"} opacity="0.8" rx="1"/>
          );
        })}
        {/* Sale dots */}
        {sales.map((v, i) => {
          if (v === 0) return null;
          const cy = maxVal > 0 ? H / 2 - (v / maxVal * (H / 2 - 4)) : H / 2;
          const cx = i * (W / displayMonths) + BAR_W * 0.3;
          return <circle key={`s${i}`} cx={cx} cy={cy} r="3" fill="#10B981" opacity="0.9"/>;
        })}
        {/* Month labels */}
        {[1, 6, 12, 18, 24].filter(m => m < displayMonths).map((m) => (
          <text key={m} x={m * (W / displayMonths)} y={H + 14}
            fill="#374151" fontSize="8" textAnchor="middle">
            M{m}
          </text>
        ))}
      </svg>
    </div>
  );
}

function AuditNotes({ notes, inferred }: { notes: string[]; inferred: string[] }) {
  return (
    <div className="rounded-xl border border-[#1E2433] p-5" style={{ background: "#0D1117" }}>
      <h3 className="text-[12px] font-semibold uppercase tracking-wider text-[#4B5563] mb-3">
        Audit Trail
      </h3>
      <div className="space-y-2">
        {inferred.length > 0 && (
          <div className="flex items-start gap-2 p-2.5 rounded-lg bg-[#1C1A00] border border-[#EAB308]/20">
            <svg viewBox="0 0 16 16" fill="#EAB308" className="w-3.5 h-3.5 mt-0.5 flex-shrink-0">
              <path d="M8 1a7 7 0 100 14A7 7 0 008 1zm0 11.5a.75.75 0 110-1.5.75.75 0 010 1.5zm.75-3.5a.75.75 0 01-1.5 0V5a.75.75 0 011.5 0v4z"/>
            </svg>
            <span className="text-[11px] text-[#EAB308]">
              {inferred.length} input{inferred.length !== 1 ? "s" : ""} inferred from market benchmarks:{" "}
              {inferred.join(", ")}
            </span>
          </div>
        )}
        {notes.map((note, i) => (
          <div key={i} className="flex items-start gap-2 p-2 rounded-lg">
            <div className="w-1 h-1 rounded-full bg-[#374151] mt-1.5 flex-shrink-0" />
            <span className="text-[11px] text-[#4B5563]">{note}</span>
          </div>
        ))}
      </div>
    </div>
  );
}

function JobProgress({ job }: { job: AgentJob }) {
  return (
    <div className="mb-6 rounded-xl border border-[#2A3F7E]/50 p-4"
         style={{ background: "#0D1520" }}>
      <div className="flex items-center justify-between mb-2">
        <span className="text-[12px] font-medium text-[#93B4FF]">Agent 1 running...</span>
        <span className="text-[11px] text-[#374151]">{job.progress_pct}%</span>
      </div>
      <div className="h-1.5 rounded-full bg-[#1A2340] overflow-hidden">
        <div className="h-full rounded-full bg-[#3B5BDB] transition-all duration-500"
             style={{ width: `${job.progress_pct}%` }} />
      </div>
      {job.progress_msg && (
        <div className="text-[11px] text-[#374151] mt-1.5">{job.progress_msg}</div>
      )}
    </div>
  );
}

function EmptyProforma({ onRun }: { onRun: () => void }) {
  return (
    <div className="flex flex-col items-center justify-center h-64">
      <div className="w-14 h-14 rounded-2xl bg-[#0D1117] border border-[#1E2433] flex items-center justify-center mb-4">
        <svg viewBox="0 0 24 24" fill="none" stroke="#2A3F7E" strokeWidth="1.5" className="w-6 h-6">
          <path d="M3 12l9-9 9 9M5 10v9a1 1 0 001 1h4v-5h4v5h4a1 1 0 001-1v-9"/>
        </svg>
      </div>
      <div className="text-[13px] font-medium text-[#CBD5E1] mb-1">No proforma yet</div>
      <div className="text-[12px] text-[#374151] mb-4 text-center max-w-xs">
        Run Agent 1 to generate a financial analysis for this deal
      </div>
      <button onClick={onRun}
              className="px-4 py-2 rounded-lg text-[12px] font-semibold text-[#93B4FF]"
              style={{ background: "#1A2340" }}>
        Run Proforma
      </button>
    </div>
  );
}

function LoadingSkeleton() {
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-5 gap-3">
        {[...Array(5)].map((_, i) => (
          <div key={i} className="h-24 rounded-xl bg-[#0D1117] animate-pulse border border-[#141926]" />
        ))}
      </div>
      <div className="grid grid-cols-2 gap-4">
        {[...Array(2)].map((_, i) => (
          <div key={i} className="h-48 rounded-xl bg-[#0D1117] animate-pulse border border-[#141926]" />
        ))}
      </div>
    </div>
  );
}

function irrAccent(irr?: number | null): string {
  if (irr == null) return "#6B7280";
  const p = irr * 100;
  if (p >= 15) return "#22C55E";
  if (p >= 8) return "#EAB308";
  return "#EF4444";
}

function emAccent(em?: number | null): string {
  if (em == null) return "#6B7280";
  if (em >= 1.5) return "#22C55E";
  if (em >= 1.0) return "#EAB308";
  return "#EF4444";
}

// Mock version for dev
const MOCK_VERSION: ProformaVersion = {
  id: "pv1", deal_id: "d1", version_number: 1,
  created_at: "2026-03-30T10:00:00Z",
  outputs: {
    sources_uses: {
      gross_revenue: 570_000, selling_costs: -28_500, net_revenue: 541_500,
      land_cost: 0, soft_costs: 185_750, construction_cost: 507_500,
      development_fee: 50_750, interest_reserve_estimate: 27_450,
      total_project_cost: 720_700, municipal_subsidy: 150_000,
      loan_amount_base: 329_875, debt_total: 357_325,
      equity_total: 213_375, total_units: 2,
    },
    kpis: {
      unlevered_irr: null, levered_irr: null,
      equity_multiple: 0.54, unlevered_equity_multiple: 0.78,
      profit_margin: -0.31, total_project_cost: 720_700,
      total_equity_required: 213_375, gross_revenue: 570_000,
      net_revenue: 541_500, net_profit_levered: -179_200,
      total_units: 2, loan_amount: 357_325,
      total_interest: 27_450, municipal_subsidy: 150_000,
    },
    waterfall: {
      lp_equity_contribution: 149_363, sponsor_equity_contribution: 64_012,
      lp_distributions: 80_800, sponsor_distributions: 34_628,
      lp_irr: null, sponsor_irr: null,
      lp_equity_multiple: 0.54, sponsor_equity_multiple: 0.54,
      lp_equity_pct: 0.70, sponsor_equity_pct: 0.30, preferred_return: 0.24,
    },
    monthly: {
      months: Array.from({length: 28}, (_, i) => i + 1),
      net_levered: [-22500,-22500,-22500,-22500,-22500,-22500,-62028,-62028,-62028,-42292,
                    -197,-818,-1440,-2068,-2703,-3344,-3371,-3404,-3438,-3472,
                    29423,180500,0,0,0,0,0,0],
      lot_sales:   [0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,
                    180500,180500,180500,0,0,0,0],
      loan_balance:[0,0,0,0,0,0,0,0,0,19736,81764,143791,205819,267846,
                    329875,329875,329875,329875,329875,329875,180500,0,0,0,0,0,0,0],
    },
    confidence_score: 0.80,
    confidence_level: "high",
    inferred_inputs: ["loan_ltc_pct"],
    audit_notes: [
      "LTC basis applied to construction cost only ($507,500 × 65% = $329,875).",
      "Soft costs equity-funded months 1–6. Development fee spread months 7–15.",
      "'loan_ltc_pct' inferred as 0.65 from market_benchmarks.",
    ],
  },
};
