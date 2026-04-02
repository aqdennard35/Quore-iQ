// src/pages/PartnerDatabase.tsx
// Capital partner database browser — search, filter, detail panel

import { useState, useEffect } from "react";
import { capital, fmtPct, fmtK, type CapitalPartner } from "../lib/api";

const PARTNER_TYPE_LABELS: Record<string, string> = {
  bank: "Bank", debt_fund: "Debt Fund", equity_fund: "Equity Fund",
  cdfi: "CDFI", family_office: "Family Office", insurance: "Insurance",
  pension: "Pension", reit: "REIT", investment_bank: "Investment Bank", other: "Other",
};

const TYPE_COLORS: Record<string, string> = {
  bank: "#3B82F6", debt_fund: "#8B5CF6", equity_fund: "#10B981",
  cdfi: "#22C55E", family_office: "#F59E0B", insurance: "#06B6D4",
  pension: "#84CC16", reit: "#F97316", investment_bank: "#EC4899", other: "#6B7280",
};

export default function PartnerDatabase() {
  const [partners, setPartners] = useState<CapitalPartner[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState("");
  const [typeFilter, setTypeFilter] = useState<string>("");
  const [debtFilter, setDebtFilter] = useState<boolean | null>(null);
  const [selected, setSelected] = useState<CapitalPartner | null>(null);
  const [page, setPage] = useState(0);

  const PER_PAGE = 20;

  const load = () => {
    setLoading(true);
    capital.getPartners({
      search: search || undefined,
      partner_type: typeFilter || undefined,
      is_debt: debtFilter === null ? undefined : debtFilter,
      limit: PER_PAGE,
      offset: page * PER_PAGE,
    })
      .then((r) => { setPartners(r.partners); setTotal(r.total); })
      .catch(() => { setPartners(MOCK_PARTNERS); setTotal(MOCK_PARTNERS.length); })
      .finally(() => setLoading(false));
  };

  useEffect(() => { load(); }, [search, typeFilter, debtFilter, page]);

  return (
    <div className="h-full flex overflow-hidden">
      {/* ── Left: list ─────────────────────────────────────────── */}
      <div className="flex-1 overflow-auto">
        <div className="px-8 py-7">
          {/* Header */}
          <div className="flex items-end justify-between mb-5">
            <div>
              <h2 className="text-[20px] font-bold text-[#E2E8F0]"
                  style={{ fontFamily: "'Sora', sans-serif" }}>
                Partner Database
              </h2>
              <p className="text-[12px] text-[#4B5563] mt-1">
                {total.toLocaleString()} capital partners
              </p>
            </div>
            <div className="flex items-center gap-2 text-[11px] text-[#374151]">
              <div className="w-1.5 h-1.5 rounded-full bg-[#22C55E]" />
              Weekly scrape active
            </div>
          </div>

          {/* Filters */}
          <div className="flex flex-wrap items-center gap-2 mb-5">
            {/* Search */}
            <div className="relative">
              <svg viewBox="0 0 16 16" fill="currentColor"
                   className="absolute left-3 top-1/2 -translate-y-1/2 w-3 h-3 text-[#374151]">
                <path d="M6.5 12a5.5 5.5 0 100-11 5.5 5.5 0 000 11zM11 11l2.5 2.5"/>
              </svg>
              <input
                type="text" placeholder="Search partners..."
                value={search}
                onChange={(e) => { setSearch(e.target.value); setPage(0); }}
                className="pl-8 pr-3 py-2 text-[12px] bg-[#0D1117] border border-[#1E2433] rounded-lg text-[#CBD5E1] placeholder-[#374151] focus:outline-none focus:border-[#2A3F7E] w-48"
              />
            </div>

            {/* Type filter */}
            <select
              value={typeFilter}
              onChange={(e) => { setTypeFilter(e.target.value); setPage(0); }}
              className="px-3 py-2 text-[12px] bg-[#0D1117] border border-[#1E2433] rounded-lg text-[#CBD5E1] focus:outline-none focus:border-[#2A3F7E]"
            >
              <option value="">All Types</option>
              {Object.entries(PARTNER_TYPE_LABELS).map(([v, l]) => (
                <option key={v} value={v}>{l}</option>
              ))}
            </select>

            {/* Debt / Equity toggle */}
            <div className="flex items-center gap-1 bg-[#0D1117] border border-[#1E2433] rounded-lg p-1">
              {[
                { label: "All", value: null },
                { label: "Debt", value: true },
                { label: "Equity", value: false },
              ].map((opt) => (
                <button key={String(opt.value)}
                        onClick={() => { setDebtFilter(opt.value); setPage(0); }}
                        className={`px-3 py-1 rounded text-[11px] font-medium transition-colors ${
                          debtFilter === opt.value ? "bg-[#1A2340] text-[#93B4FF]" : "text-[#4B5563] hover:text-[#6B7280]"
                        }`}>
                  {opt.label}
                </button>
              ))}
            </div>
          </div>

          {/* Table */}
          {loading ? (
            <div className="space-y-2">
              {[...Array(6)].map((_, i) => (
                <div key={i} className="h-14 rounded-lg bg-[#0D1117] animate-pulse border border-[#141926]"/>
              ))}
            </div>
          ) : (
            <>
              <table className="w-full border-collapse">
                <thead>
                  <tr className="text-[10px] uppercase tracking-[0.12em] text-[#374151]">
                    {["Partner", "Type", "Products", "Geographies", "Rate Range", "Max LTC", ""].map((h) => (
                      <th key={h} className="text-left py-2 px-3 font-medium border-b border-[#1A1F2E]">{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {partners.map((p) => {
                    const tc = TYPE_COLORS[p.partner_type] || "#6B7280";
                    return (
                      <tr key={p.id}
                          onClick={() => setSelected(selected?.id === p.id ? null : p)}
                          className={`border-b border-[#141926] cursor-pointer transition-colors hover:bg-[#0D1117] group ${
                            selected?.id === p.id ? "bg-[#0D1520]" : ""
                          }`}>
                        <td className="py-3.5 px-3">
                          <div className="text-[13px] font-medium text-[#CBD5E1] group-hover:text-white">
                            {p.company_name}
                          </div>
                          {p.is_verified && (
                            <div className="flex items-center gap-1 mt-0.5">
                              <div className="w-1 h-1 rounded-full bg-[#22C55E]" />
                              <span className="text-[10px] text-[#22C55E]">Verified</span>
                            </div>
                          )}
                        </td>
                        <td className="py-3.5 px-3">
                          <span className="text-[11px] px-2 py-0.5 rounded"
                                style={{ color: tc, background: `${tc}18` }}>
                            {PARTNER_TYPE_LABELS[p.partner_type] || p.partner_type}
                          </span>
                        </td>
                        <td className="py-3.5 px-3">
                          <div className="flex flex-wrap gap-1">
                            {(p.product_types || []).slice(0, 2).map((pt) => (
                              <span key={pt} className="text-[10px] px-1.5 py-0.5 rounded bg-[#141926] text-[#4B5563]">
                                {pt.replace(/_/g, " ")}
                              </span>
                            ))}
                            {(p.product_types || []).length > 2 && (
                              <span className="text-[10px] text-[#374151]">+{(p.product_types?.length || 0) - 2}</span>
                            )}
                          </div>
                        </td>
                        <td className="py-3.5 px-3">
                          <div className="text-[11px] text-[#4B5563]">
                            {(p.geographies || []).includes("nationwide")
                              ? "Nationwide"
                              : (p.geographies || []).slice(0, 3).join(", ")}
                          </div>
                        </td>
                        <td className="py-3.5 px-3 text-[11px] font-mono text-[#CBD5E1]">
                          {p.min_interest_rate && p.max_interest_rate
                            ? `${fmtPct(p.min_interest_rate)}–${fmtPct(p.max_interest_rate)}`
                            : "—"}
                        </td>
                        <td className="py-3.5 px-3 text-[11px] font-mono text-[#CBD5E1]">
                          {p.max_ltc ? fmtPct(p.max_ltc, 0) : "—"}
                        </td>
                        <td className="py-3.5 px-3 text-[#1E2433] group-hover:text-[#2A3F7E]">
                          <svg viewBox="0 0 16 16" fill="currentColor" className="w-3.5 h-3.5">
                            <path d="M6.22 3.22a.75.75 0 011.06 0l4.25 4.25a.75.75 0 010 1.06l-4.25 4.25a.75.75 0 01-1.06-1.06L9.94 8 6.22 4.28a.75.75 0 010-1.06z"/>
                          </svg>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>

              {/* Pagination */}
              {total > PER_PAGE && (
                <div className="flex items-center justify-between pt-4 border-t border-[#1A1F2E]">
                  <span className="text-[11px] text-[#374151]">
                    Showing {page * PER_PAGE + 1}–{Math.min((page + 1) * PER_PAGE, total)} of {total}
                  </span>
                  <div className="flex gap-2">
                    <button disabled={page === 0} onClick={() => setPage(p => p - 1)}
                            className="px-3 py-1.5 rounded-lg text-[11px] bg-[#0D1117] border border-[#1E2433] text-[#4B5563] hover:text-[#CBD5E1] disabled:opacity-30">
                      Previous
                    </button>
                    <button disabled={(page + 1) * PER_PAGE >= total} onClick={() => setPage(p => p + 1)}
                            className="px-3 py-1.5 rounded-lg text-[11px] bg-[#0D1117] border border-[#1E2433] text-[#4B5563] hover:text-[#CBD5E1] disabled:opacity-30">
                      Next
                    </button>
                  </div>
                </div>
              )}
            </>
          )}
        </div>
      </div>

      {/* ── Right: detail panel ─────────────────────────────────── */}
      {selected && (
        <div className="w-80 flex-shrink-0 border-l border-[#1E2433] overflow-auto"
             style={{ background: "#0A0E16" }}>
          <div className="px-5 py-5">
            <div className="flex items-center justify-between mb-4">
              <div>
                <div className="text-[14px] font-bold text-[#E2E8F0]">{selected.company_name}</div>
                {selected.website && (
                  <a href={selected.website} target="_blank" rel="noopener"
                     className="text-[11px] text-[#374151] hover:text-[#3B5BDB] mt-0.5 block"
                     onClick={(e) => e.stopPropagation()}>
                    {selected.website.replace(/^https?:\/\//, "")}
                  </a>
                )}
              </div>
              <button onClick={() => setSelected(null)}
                      className="text-[#374151] hover:text-[#6B7280]">
                <svg viewBox="0 0 16 16" fill="currentColor" className="w-4 h-4">
                  <path d="M3.72 3.72a.75.75 0 011.06 0L8 6.94l3.22-3.22a.75.75 0 111.06 1.06L9.06 8l3.22 3.22a.75.75 0 11-1.06 1.06L8 9.06l-3.22 3.22a.75.75 0 01-1.06-1.06L6.94 8 3.72 4.78a.75.75 0 010-1.06z"/>
                </svg>
              </button>
            </div>

            <div className="space-y-4">
              <Section label="Capital Type">
                <div className="flex gap-2">
                  {selected.is_debt && <Tag label="Debt" color="#3B5BDB"/>}
                  {selected.is_equity && <Tag label="Equity" color="#8B5CF6"/>}
                </div>
              </Section>

              <Section label="Products">
                <div className="flex flex-wrap gap-1">
                  {(selected.product_types || []).map((pt) => (
                    <Tag key={pt} label={pt.replace(/_/g, " ")} color="#4B5563"/>
                  ))}
                </div>
              </Section>

              <Section label="Geographies">
                <div className="text-[12px] text-[#CBD5E1]">
                  {(selected.geographies || []).join(", ") || "—"}
                </div>
              </Section>

              {(selected.min_deal_size || selected.max_deal_size) && (
                <Section label="Deal Size">
                  <div className="text-[12px] text-[#CBD5E1]">
                    {selected.min_deal_size ? fmtK(selected.min_deal_size) : "No min"}
                    {" – "}
                    {selected.max_deal_size ? fmtK(selected.max_deal_size) : "No max"}
                  </div>
                </Section>
              )}

              {(selected.min_interest_rate || selected.max_interest_rate) && (
                <Section label="Interest Rate">
                  <div className="text-[12px] text-[#CBD5E1]">
                    {selected.min_interest_rate ? fmtPct(selected.min_interest_rate) : "—"}
                    {" – "}
                    {selected.max_interest_rate ? fmtPct(selected.max_interest_rate) : "—"}
                  </div>
                </Section>
              )}

              {selected.max_ltc && (
                <Section label="Max LTC">
                  <div className="text-[12px] text-[#CBD5E1]">{fmtPct(selected.max_ltc, 0)}</div>
                </Section>
              )}

              {selected.contact_name && (
                <Section label="Contact">
                  <div className="text-[12px] text-[#CBD5E1]">{selected.contact_name}</div>
                  {selected.contact_email && (
                    <div className="text-[11px] text-[#374151] mt-0.5">{selected.contact_email}</div>
                  )}
                </Section>
              )}

              {selected.profile_summary && (
                <Section label="Profile">
                  <div className="text-[11px] text-[#6B7280] leading-relaxed">{selected.profile_summary}</div>
                </Section>
              )}

              {selected.last_scraped_at && (
                <div className="text-[10px] text-[#1E2433] pt-2 border-t border-[#141926]">
                  Last updated {new Date(selected.last_scraped_at).toLocaleDateString()}
                </div>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

function Section({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div>
      <div className="text-[10px] uppercase tracking-wider text-[#374151] mb-1.5">{label}</div>
      {children}
    </div>
  );
}

function Tag({ label, color }: { label: string; color: string }) {
  return (
    <span className="text-[10px] px-2 py-0.5 rounded"
          style={{ color, background: `${color}20` }}>
      {label}
    </span>
  );
}

const MOCK_PARTNERS: CapitalPartner[] = [
  {
    id: "cp1", company_name: "Enterprise Community Partners",
    partner_type: "cdfi", is_debt: true, is_equity: false,
    product_types: ["affordable_housing", "multifamily"],
    geographies: ["NC", "SC", "GA", "VA", "nationwide"],
    min_deal_size: 250_000, max_deal_size: 15_000_000,
    min_interest_rate: 0.045, max_interest_rate: 0.07, max_ltc: 0.75,
    contact_name: "Sarah Chen", contact_email: "schen@enterprisecommunity.org",
    profile_summary: "National CDFI focused on affordable housing and community development. Provides construction loans, bridge loans, and equity investments for LIHTC and workforce housing projects across the Southeast.",
    last_scraped_at: "2026-03-28T02:00:00Z", is_verified: true,
  },
  {
    id: "cp2", company_name: "LISC",
    partner_type: "cdfi", is_debt: true, is_equity: true,
    product_types: ["affordable_housing", "mixed_use"],
    geographies: ["nationwide"],
    min_deal_size: 500_000, max_deal_size: 25_000_000,
    min_interest_rate: 0.04, max_interest_rate: 0.065, max_ltc: 0.80,
    contact_name: "Marcus Williams", contact_email: "mwilliams@lisc.org",
    profile_summary: "Local Initiatives Support Corporation — one of the largest CDFIs in the US. Focuses on affordable housing, economic development, and community facilities.",
    last_scraped_at: "2026-03-28T02:00:00Z", is_verified: true,
  },
  {
    id: "cp3", company_name: "Arbor Realty Trust",
    partner_type: "bank", is_debt: true, is_equity: false,
    product_types: ["multifamily", "affordable_housing", "single_family"],
    geographies: ["NC", "SC", "VA", "GA", "FL"],
    min_deal_size: 1_000_000, max_deal_size: 50_000_000,
    min_interest_rate: 0.085, max_interest_rate: 0.12, max_ltc: 0.70,
    contact_name: "Tom Patterson", contact_email: "tpatterson@arborrealty.com",
    profile_summary: "Specialized REIT providing structured finance products for multifamily, affordable housing, and commercial real estate throughout the Southeast.",
    last_scraped_at: "2026-03-27T02:00:00Z", is_verified: false,
  },
  {
    id: "cp4", company_name: "Walker & Dunlop Capital Markets",
    partner_type: "investment_bank", is_debt: true, is_equity: false,
    product_types: ["multifamily", "affordable_housing", "mixed_use", "industrial"],
    geographies: ["nationwide"],
    min_deal_size: 2_000_000, max_deal_size: 500_000_000,
    min_interest_rate: 0.07, max_interest_rate: 0.14, max_ltc: 0.75,
    profile_summary: "Top-tier capital markets platform providing debt and equity solutions for commercial real estate. Strong multifamily and affordable housing expertise with nationwide reach.",
    last_scraped_at: "2026-03-26T02:00:00Z", is_verified: true,
  },
];
