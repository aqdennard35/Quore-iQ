// src/pages/CapitalMatch.tsx
// Agent 2 output — ranked partner cards + inline approve/reject
// Also: ApprovalQueue page for the global outreach queue

import { useState, useEffect } from "react";
import {
  capital, jobs,
  fmt$, fmtPct, fmtK, scoreColor, sentimentColor, sentimentLabel,
  type Deal, type OutreachRecord, type OutreachStats, type AgentJob,
} from "../lib/api";

// ─────────────────────────────────────────────────────────────────────────────
// Capital Match page (per-deal match results)
// ─────────────────────────────────────────────────────────────────────────────

interface CapitalMatchProps {
  deal: Deal;
  onTriggerAgent: () => void;
}

export function CapitalMatchPage({ deal, onTriggerAgent }: CapitalMatchProps) {
  const [matches, setMatches] = useState<OutreachRecord[]>([]);
  const [stats, setStats] = useState<OutreachStats | null>(null);
  const [loading, setLoading] = useState(true);
  const [runningJob, setRunningJob] = useState<AgentJob | null>(null);
  const [filter, setFilter] = useState<"all" | "debt" | "equity">("all");
  const [selected, setSelected] = useState<OutreachRecord | null>(null);
  const [actionState, setActionState] = useState<Record<string, "approving" | "rejecting" | "done">>({});

  const load = () => {
    capital.getMatches(deal.id)
      .then((r) => setMatches(r.matches))
      .catch(() => setMatches(MOCK_MATCHES));
    capital.getStats(deal.id)
      .then(setStats)
      .catch(() => setStats(MOCK_STATS));
  };

  useEffect(() => {
    load();
    setLoading(false);
  }, [deal.id]);

  // Poll running job
  useEffect(() => {
    if (!runningJob || ["completed","failed"].includes(runningJob.status)) return;
    const id = setInterval(() => {
      jobs.get(runningJob.id).then((j) => {
        setRunningJob(j);
        if (j.status === "completed") load();
      });
    }, 2000);
    return () => clearInterval(id);
  }, [runningJob]);

  const filtered = matches.filter((m) => {
    if (filter === "debt" && !m.is_debt) return false;
    if (filter === "equity" && !m.is_equity) return false;
    return true;
  });

  const handleApprove = async (m: OutreachRecord) => {
    setActionState((s) => ({ ...s, [m.id]: "approving" }));
    try {
      await capital.approve(m.id);
      setActionState((s) => ({ ...s, [m.id]: "done" }));
      setMatches((prev) => prev.map((x) =>
        x.id === m.id ? { ...x, approval_status: "approved", status: "approved" } : x
      ));
      if (selected?.id === m.id) setSelected({ ...m, approval_status: "approved", status: "approved" });
    } catch (e) {
      setActionState((s) => { const n = { ...s }; delete n[m.id]; return n; });
    }
  };

  const handleReject = async (m: OutreachRecord) => {
    setActionState((s) => ({ ...s, [m.id]: "rejecting" }));
    try {
      await capital.reject(m.id, "Not the right fit for this deal.");
      setActionState((s) => ({ ...s, [m.id]: "done" }));
      setMatches((prev) => prev.map((x) =>
        x.id === m.id ? { ...x, approval_status: "rejected", status: "rejected" } : x
      ));
    } catch (e) {
      setActionState((s) => { const n = { ...s }; delete n[m.id]; return n; });
    }
  };

  return (
    <div className="h-full flex overflow-hidden">
      {/* Left: match list */}
      <div className="flex-1 overflow-auto">
        <div className="px-8 py-7">
          {/* Header */}
          <div className="flex items-end justify-between mb-5">
            <div>
              <h2 className="text-[20px] font-bold text-[#E2E8F0]"
                  style={{ fontFamily: "'Sora', sans-serif" }}>
                Capital Match
              </h2>
              <p className="text-[12px] text-[#4B5563] mt-1">
                {deal.address} · {deal.city}, {deal.state}
              </p>
            </div>
            <button
              onClick={onTriggerAgent}
              disabled={runningJob?.status === "running"}
              className="flex items-center gap-2 px-4 py-2 rounded-lg text-[12px] font-semibold disabled:opacity-40 transition-all"
              style={{ background: "#1A2340", color: "#93B4FF" }}
            >
              <svg viewBox="0 0 16 16" fill="currentColor" className="w-3.5 h-3.5">
                <path d="M8 14A6 6 0 108 2a6 6 0 000 12zM6.5 5.5l4 2.5-4 2.5V5.5z"/>
              </svg>
              Run Match
            </button>
          </div>

          {/* Stats bar */}
          {stats && <StatsBar stats={stats} />}

          {/* Running job */}
          {runningJob && !["completed","failed"].includes(runningJob.status) && (
            <div className="mb-4 rounded-xl border border-[#2A3F7E]/50 p-3.5" style={{ background: "#0D1520" }}>
              <div className="flex items-center justify-between mb-1.5">
                <span className="text-[12px] font-medium text-[#93B4FF]">Agent 2 matching...</span>
                <span className="text-[11px] text-[#374151]">{runningJob.progress_pct}%</span>
              </div>
              <div className="h-1 rounded-full bg-[#1A2340] overflow-hidden">
                <div className="h-full bg-[#3B5BDB] transition-all"
                     style={{ width: `${runningJob.progress_pct}%` }} />
              </div>
            </div>
          )}

          {/* Filter tabs */}
          <div className="flex items-center gap-1 bg-[#0D1117] border border-[#1E2433] rounded-lg p-1 mb-4 w-fit">
            {(["all", "debt", "equity"] as const).map((f) => (
              <button key={f} onClick={() => setFilter(f)}
                      className={`px-3 py-1 rounded text-[11px] font-medium transition-colors ${
                        filter === f ? "bg-[#1A2340] text-[#93B4FF]" : "text-[#4B5563] hover:text-[#6B7280]"
                      }`}>
                {f === "all" ? "All" : f === "debt" ? "Debt" : "Equity"}
              </button>
            ))}
          </div>

          {/* Match cards */}
          {loading ? <LoadingCards /> : filtered.length === 0 ? (
            <EmptyMatches onRun={onTriggerAgent} />
          ) : (
            <div className="space-y-3">
              {filtered.map((m) => (
                <MatchCard
                  key={m.id}
                  match={m}
                  selected={selected?.id === m.id}
                  actionState={actionState[m.id]}
                  onClick={() => setSelected(selected?.id === m.id ? null : m)}
                  onApprove={() => handleApprove(m)}
                  onReject={() => handleReject(m)}
                />
              ))}
            </div>
          )}
        </div>
      </div>

      {/* Right: email draft panel */}
      {selected && (
        <DraftPanel
          outreach={selected}
          onClose={() => setSelected(null)}
          onApprove={() => handleApprove(selected)}
          onReject={() => handleReject(selected)}
          actionState={actionState[selected.id]}
        />
      )}
    </div>
  );
}

// ─────────────────────────────────────────────────────────────────────────────
// Sub-components
// ─────────────────────────────────────────────────────────────────────────────

function StatsBar({ stats }: { stats: OutreachStats }) {
  const items = [
    { label: "Pending", value: stats.pending, color: "#EAB308" },
    { label: "Sent", value: stats.sent, color: "#3B82F6" },
    { label: "Replied", value: stats.replied, color: "#8B5CF6" },
    { label: "Interested", value: stats.interested, color: "#22C55E" },
    { label: "Declined", value: stats.declined, color: "#EF4444" },
  ];
  return (
    <div className="flex gap-3 mb-5">
      {items.map((i) => (
        <div key={i.label}
             className="flex items-center gap-2 px-3 py-2 rounded-lg border border-[#1E2433]"
             style={{ background: "#0D1117" }}>
          <div className="w-1.5 h-1.5 rounded-full" style={{ background: i.color }} />
          <span className="text-[11px] text-[#4B5563]">{i.label}</span>
          <span className="text-[13px] font-bold" style={{ color: i.color }}>{i.value}</span>
        </div>
      ))}
    </div>
  );
}

function MatchCard({ match: m, selected, actionState, onClick, onApprove, onReject }: {
  match: OutreachRecord;
  selected: boolean;
  actionState?: string;
  onClick: () => void;
  onApprove: () => void;
  onReject: () => void;
}) {
  const sc = scoreColor(m.match_score);
  const isPending = m.approval_status === "pending";
  const isApproved = m.approval_status === "approved";
  const isRejected = m.approval_status === "rejected";
  const isSent = m.status === "sent";
  const hasReply = m.status === "replied";

  return (
    <div
      className={`rounded-xl border p-4 cursor-pointer transition-all ${
        selected ? "border-[#2A3F7E]" : "border-[#1E2433] hover:border-[#252D3D]"
      }`}
      style={{ background: selected ? "#0D1520" : "#0D1117" }}
      onClick={onClick}
    >
      <div className="flex items-start justify-between">
        <div className="flex items-start gap-3">
          {/* Score ring */}
          <div className="flex-shrink-0 w-10 h-10 rounded-full border-2 flex items-center justify-center text-[12px] font-bold"
               style={{ borderColor: sc, color: sc }}>
            {Math.round(m.match_score)}
          </div>
          <div>
            <div className="text-[13px] font-semibold text-[#CBD5E1]">{m.partner_name}</div>
            <div className="text-[11px] text-[#4B5563] mt-0.5">
              {m.partner_type?.replace(/_/g, " ")} ·{" "}
              {m.is_debt && "Debt"}{m.is_debt && m.is_equity && " / "}{m.is_equity && "Equity"}
              {m.max_ltc && ` · ${fmtPct(m.max_ltc, 0)} max LTC`}
              {m.min_interest_rate && m.max_interest_rate &&
                ` · ${fmtPct(m.min_interest_rate)}–${fmtPct(m.max_interest_rate)}`}
            </div>
            <div className="text-[11px] text-[#374151] mt-1.5 leading-relaxed max-w-lg">
              {m.match_rationale}
            </div>
          </div>
        </div>

        {/* Status / actions */}
        <div className="flex items-center gap-2 flex-shrink-0 ml-4">
          {hasReply && m.reply_sentiment && (
            <span className="text-[10px] px-2 py-0.5 rounded font-medium"
                  style={{ color: sentimentColor(m.reply_sentiment), background: `${sentimentColor(m.reply_sentiment)}18` }}>
              {sentimentLabel(m.reply_sentiment)}
            </span>
          )}
          {isSent && !hasReply && (
            <span className="text-[10px] px-2 py-0.5 rounded bg-[#0F172A] text-[#3B82F6] font-medium">
              Sent
            </span>
          )}
          {isApproved && !isSent && (
            <span className="text-[10px] px-2 py-0.5 rounded bg-[#052E16] text-[#22C55E] font-medium">
              Approved
            </span>
          )}
          {isRejected && (
            <span className="text-[10px] px-2 py-0.5 rounded bg-[#1C0A0A] text-[#EF4444] font-medium">
              Rejected
            </span>
          )}
          {isPending && !isRejected && (
            <div className="flex gap-1.5" onClick={(e) => e.stopPropagation()}>
              <button
                onClick={onApprove}
                disabled={!!actionState}
                className="px-3 py-1.5 rounded-lg text-[11px] font-semibold transition-all disabled:opacity-50 hover:brightness-110"
                style={{ background: "#0B2A1E", color: "#22C55E", border: "1px solid #22C55E40" }}
              >
                {actionState === "approving" ? "Sending..." : "Approve & Send"}
              </button>
              <button
                onClick={onReject}
                disabled={!!actionState}
                className="px-3 py-1.5 rounded-lg text-[11px] font-semibold transition-all disabled:opacity-50 hover:brightness-110"
                style={{ background: "#1C0A0A", color: "#EF4444", border: "1px solid #EF444440" }}
              >
                Reject
              </button>
            </div>
          )}
        </div>
      </div>

      {/* Reply summary */}
      {hasReply && m.response_summary && (
        <div className="mt-3 pt-3 border-t border-[#1A1F2E] text-[11px] text-[#6B7280] leading-relaxed">
          <span className="text-[#374151] font-medium">Reply: </span>{m.response_summary}
        </div>
      )}
    </div>
  );
}

function DraftPanel({ outreach: m, onClose, onApprove, onReject, actionState }: {
  outreach: OutreachRecord;
  onClose: () => void;
  onApprove: () => void;
  onReject: () => void;
  actionState?: string;
}) {
  const isPending = m.approval_status === "pending";
  return (
    <div className="w-96 flex-shrink-0 border-l border-[#1E2433] flex flex-col overflow-hidden"
         style={{ background: "#0A0E16" }}>
      {/* Header */}
      <div className="px-5 py-4 border-b border-[#1E2433] flex items-center justify-between">
        <div>
          <div className="text-[13px] font-semibold text-[#CBD5E1]">{m.partner_name}</div>
          <div className="text-[11px] text-[#374151] mt-0.5">Outreach Draft</div>
        </div>
        <button onClick={onClose} className="text-[#374151] hover:text-[#6B7280] transition-colors">
          <svg viewBox="0 0 16 16" fill="currentColor" className="w-4 h-4">
            <path d="M3.72 3.72a.75.75 0 011.06 0L8 6.94l3.22-3.22a.75.75 0 111.06 1.06L9.06 8l3.22 3.22a.75.75 0 11-1.06 1.06L8 9.06l-3.22 3.22a.75.75 0 01-1.06-1.06L6.94 8 3.72 4.78a.75.75 0 010-1.06z"/>
          </svg>
        </button>
      </div>

      {/* Email preview */}
      <div className="flex-1 overflow-auto px-5 py-4">
        {m.draft_subject && (
          <div className="mb-3">
            <div className="text-[10px] uppercase tracking-wider text-[#374151] mb-1.5">Subject</div>
            <div className="text-[12px] font-medium text-[#CBD5E1]">{m.draft_subject}</div>
          </div>
        )}
        {m.contact_email && (
          <div className="mb-3">
            <div className="text-[10px] uppercase tracking-wider text-[#374151] mb-1.5">To</div>
            <div className="text-[12px] text-[#CBD5E1]">
              {m.contact_name || ""} <span className="text-[#374151]">&lt;{m.contact_email}&gt;</span>
            </div>
          </div>
        )}
        <div>
          <div className="text-[10px] uppercase tracking-wider text-[#374151] mb-1.5">Body</div>
          <div className="text-[12px] text-[#9CA3AF] leading-relaxed whitespace-pre-wrap rounded-lg bg-[#0D1117] border border-[#1E2433] p-3">
            {m.draft_body || "No draft body available."}
          </div>
        </div>

        {/* Reply section */}
        {m.reply_sentiment && m.response_summary && (
          <div className="mt-4 pt-4 border-t border-[#1A1F2E]">
            <div className="flex items-center gap-2 mb-2">
              <div className="text-[10px] uppercase tracking-wider text-[#374151]">Reply Received</div>
              <span className="text-[10px] px-2 py-0.5 rounded font-medium"
                    style={{ color: sentimentColor(m.reply_sentiment), background: `${sentimentColor(m.reply_sentiment)}18` }}>
                {sentimentLabel(m.reply_sentiment)}
              </span>
            </div>
            <div className="text-[12px] text-[#6B7280] leading-relaxed bg-[#0D1117] border border-[#1E2433] rounded-lg p-3">
              {m.response_summary}
            </div>
          </div>
        )}
      </div>

      {/* Actions */}
      {isPending && (
        <div className="px-5 py-4 border-t border-[#1E2433] flex gap-2">
          <button
            onClick={onApprove}
            disabled={!!actionState}
            className="flex-1 py-2.5 rounded-lg text-[12px] font-semibold transition-all disabled:opacity-50"
            style={{ background: "#0B2A1E", color: "#22C55E", border: "1px solid #22C55E40" }}
          >
            {actionState === "approving" ? "Sending..." : "✓ Approve & Send"}
          </button>
          <button
            onClick={onReject}
            disabled={!!actionState}
            className="flex-1 py-2.5 rounded-lg text-[12px] font-semibold transition-all disabled:opacity-50"
            style={{ background: "#1C0A0A", color: "#EF4444", border: "1px solid #EF444440" }}
          >
            ✗ Reject
          </button>
        </div>
      )}
    </div>
  );
}

// ─────────────────────────────────────────────────────────────────────────────
// Global Approval Queue page
// ─────────────────────────────────────────────────────────────────────────────

export function ApprovalQueuePage() {
  const [records, setRecords] = useState<OutreachRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [tab, setTab] = useState<"pending" | "sent" | "replied">("pending");
  const [selected, setSelected] = useState<OutreachRecord | null>(null);
  const [actionState, setActionState] = useState<Record<string, string>>({});

  const load = () => {
    capital.getOutreachQueue({ approval_status: tab === "pending" ? "pending" : undefined })
      .then((r) => {
        const filtered = tab === "sent" ? r.outreach.filter(x => x.status === "sent")
          : tab === "replied" ? r.outreach.filter(x => x.status === "replied")
          : r.outreach;
        setRecords(filtered);
      })
      .catch(() => setRecords(MOCK_MATCHES.filter(m =>
        tab === "pending" ? m.approval_status === "pending"
        : tab === "sent" ? m.status === "sent"
        : m.status === "replied"
      )))
      .finally(() => setLoading(false));
  };

  useEffect(() => { setLoading(true); load(); }, [tab]);

  const handleApprove = async (m: OutreachRecord) => {
    setActionState((s) => ({ ...s, [m.id]: "approving" }));
    try {
      await capital.approve(m.id);
      setActionState((s) => ({ ...s, [m.id]: "done" }));
      setRecords((prev) => prev.filter(x => x.id !== m.id));
      if (selected?.id === m.id) setSelected(null);
    } catch {
      setActionState((s) => { const n = { ...s }; delete n[m.id]; return n; });
    }
  };

  const handleReject = async (m: OutreachRecord) => {
    setActionState((s) => ({ ...s, [m.id]: "rejecting" }));
    try {
      await capital.reject(m.id, "Not the right fit.");
      setActionState((s) => ({ ...s, [m.id]: "done" }));
      setRecords((prev) => prev.filter(x => x.id !== m.id));
      if (selected?.id === m.id) setSelected(null);
    } catch {
      setActionState((s) => { const n = { ...s }; delete n[m.id]; return n; });
    }
  };

  return (
    <div className="h-full flex overflow-hidden">
      <div className="flex-1 overflow-auto">
        <div className="px-8 py-7">
          <div className="flex items-end justify-between mb-6">
            <div>
              <h2 className="text-[20px] font-bold text-[#E2E8F0]"
                  style={{ fontFamily: "'Sora', sans-serif" }}>
                Approval Queue
              </h2>
              <p className="text-[12px] text-[#4B5563] mt-1">
                Review and approve outreach drafts before sending
              </p>
            </div>
          </div>

          {/* Tabs */}
          <div className="flex items-center gap-1 bg-[#0D1117] border border-[#1E2433] rounded-lg p-1 mb-5 w-fit">
            {(["pending","sent","replied"] as const).map((t) => (
              <button key={t} onClick={() => setTab(t)}
                      className={`px-4 py-1.5 rounded text-[12px] font-medium transition-colors ${
                        tab === t ? "bg-[#1A2340] text-[#93B4FF]" : "text-[#4B5563] hover:text-[#6B7280]"
                      }`}>
                {t.charAt(0).toUpperCase() + t.slice(1)}
              </button>
            ))}
          </div>

          {loading ? <LoadingCards /> : records.length === 0 ? (
            <div className="flex flex-col items-center justify-center h-48">
              <div className="text-[13px] text-[#374151]">
                {tab === "pending" ? "No pending approvals" :
                 tab === "sent" ? "No sent outreach" : "No replies yet"}
              </div>
            </div>
          ) : (
            <div className="space-y-3">
              {records.map((m) => (
                <MatchCard key={m.id} match={m}
                           selected={selected?.id === m.id}
                           actionState={actionState[m.id]}
                           onClick={() => setSelected(selected?.id === m.id ? null : m)}
                           onApprove={() => handleApprove(m)}
                           onReject={() => handleReject(m)} />
              ))}
            </div>
          )}
        </div>
      </div>
      {selected && (
        <DraftPanel outreach={selected}
                    onClose={() => setSelected(null)}
                    onApprove={() => handleApprove(selected)}
                    onReject={() => handleReject(selected)}
                    actionState={actionState[selected.id]} />
      )}
    </div>
  );
}

function LoadingCards() {
  return (
    <div className="space-y-3">
      {[...Array(4)].map((_, i) => (
        <div key={i} className="h-24 rounded-xl bg-[#0D1117] animate-pulse border border-[#141926]" />
      ))}
    </div>
  );
}

function EmptyMatches({ onRun }: { onRun: () => void }) {
  return (
    <div className="flex flex-col items-center justify-center h-48 text-center">
      <div className="text-[13px] font-medium text-[#CBD5E1] mb-1">No matches yet</div>
      <div className="text-[12px] text-[#374151] mb-4">Run Agent 2 to match capital partners</div>
      <button onClick={onRun} className="px-4 py-2 rounded-lg text-[12px] font-semibold text-[#93B4FF]"
              style={{ background: "#1A2340" }}>
        Run Capital Match
      </button>
    </div>
  );
}

// Mock data
const MOCK_MATCHES: OutreachRecord[] = [
  {
    id: "o1", deal_id: "d1", match_score: 87,
    match_rationale: "Covers NC affordable housing, deal size $720K within $500K–$5M range, 65% LTC aligns with stated 60–70% preference.",
    draft_subject: "Affordable Housing Development Opportunity — Charlotte, NC",
    draft_body: "Dear Sarah,\n\nI'm reaching out about a 2-unit affordable housing development in Charlotte, NC that aligns with your stated focus on LIHTC and affordable housing in the Southeast.\n\nKey metrics:\n- Total project cost: $720,207\n- Loan request: $357,325 (65% LTC)\n- Municipal subsidy: $150,000\n- Product: BMR Duet units\n\nWould you have 15 minutes to discuss? I can send the full proforma and deal summary at your convenience.\n\nBest regards,\nAntoine Q. Dennard\nQuore Advisors",
    contact_name: "Sarah Chen", contact_email: "schen@enterprisecommunity.org",
    status: "draft", approval_status: "pending",
    partner_name: "Enterprise Community Partners", partner_type: "cdfi",
    is_debt: true, is_equity: false,
    product_types: ["affordable_housing"], geographies: ["NC", "SC", "GA"],
    min_interest_rate: 0.045, max_interest_rate: 0.07, max_ltc: 0.70,
  },
  {
    id: "o2", deal_id: "d1", match_score: 74,
    match_rationale: "LISC covers Charlotte MSA, provides construction financing for affordable housing at sub-market rates.",
    draft_subject: "Charlotte Affordable Housing Deal — LISC Program Inquiry",
    draft_body: "Hello Marcus,\n\nI'm reaching out about a ground-up affordable housing opportunity in Charlotte that may qualify for LISC's affordable housing programs.\n\nDeal overview: 2-unit BMR development, TPC $720K, seeking $357K in construction financing.\n\nWould this fit your current deployment pipeline?\n\nBest,\nAntoine Dennard | Quore Advisors",
    contact_name: "Marcus Williams", contact_email: "mwilliams@lisc.org",
    status: "sent", approval_status: "approved",
    sent_at: "2026-03-28T14:30:00Z",
    partner_name: "LISC", partner_type: "cdfi",
    is_debt: true, is_equity: false,
    product_types: ["affordable_housing", "multifamily"], geographies: ["NC", "nationwide"],
    min_interest_rate: 0.04, max_interest_rate: 0.065, max_ltc: 0.80,
  },
  {
    id: "o3", deal_id: "d1", match_score: 68,
    match_rationale: "Arbor Realty covers Southeast multifamily construction, deal size within range.",
    draft_subject: "Multifamily Construction Loan — Charlotte, NC",
    draft_body: "Dear Team,\n\nI'd like to introduce a small-scale multifamily development in Charlotte for your review...",
    contact_name: "Tom Patterson", contact_email: "tpatterson@arborrealty.com",
    status: "replied", approval_status: "approved",
    sent_at: "2026-03-25T09:00:00Z",
    replied_at: "2026-03-27T11:20:00Z",
    reply_sentiment: "interested",
    response_summary: "Tom expressed interest in the deal and asked for the full proforma and rent roll. Requested a call next week.",
    partner_name: "Arbor Realty Trust", partner_type: "bank",
    is_debt: true, is_equity: false,
    product_types: ["multifamily", "affordable_housing"], geographies: ["NC", "SC", "VA"],
    min_interest_rate: 0.085, max_interest_rate: 0.12, max_ltc: 0.70,
  },
];

const MOCK_STATS: OutreachStats = {
  pending: 1, approved: 1, sent: 1, replied: 1,
  interested: 1, more_info: 0, declined: 0, total: 3,
};
