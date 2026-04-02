// src/lib/api.ts
// Quore iQ API client — connects to FastAPI backend
// Base URL auto-switches between dev and prod

const BASE_URL = import.meta.env.VITE_API_URL || "http://localhost:8000/api/v1";

// ─── Auth ────────────────────────────────────────────────────────────────────
let _token: string | null = null;

export function setToken(token: string) {
  _token = token;
  localStorage.setItem("quore_iq_token", token);
}

export function getToken(): string | null {
  return _token || localStorage.getItem("quore_iq_token");
}

export function clearToken() {
  _token = null;
  localStorage.removeItem("quore_iq_token");
}

// ─── Base fetch ───────────────────────────────────────────────────────────────
async function apiFetch<T>(
  path: string,
  options: RequestInit = {}
): Promise<T> {
  const token = getToken();
  const res = await fetch(`${BASE_URL}${path}`, {
    ...options,
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...options.headers,
    },
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `HTTP ${res.status}`);
  }
  return res.json();
}

// ─── Auth endpoints ───────────────────────────────────────────────────────────
export const auth = {
  login: (email: string, password: string) =>
    apiFetch<{ access_token: string; token_type: string }>("/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    }),
};

// ─── Deals ────────────────────────────────────────────────────────────────────
export const deals = {
  list: () => apiFetch<Deal[]>("/deals"),
  get: (id: string) => apiFetch<Deal>(`/deals/${id}`),
  create: (body: Partial<Deal>) =>
    apiFetch<Deal>("/deals", { method: "POST", body: JSON.stringify(body) }),
};

// ─── Agent jobs ───────────────────────────────────────────────────────────────
export const jobs = {
  get: (id: string) => apiFetch<AgentJob>(`/jobs/${id}`),
  listByDeal: (dealId: string) => apiFetch<AgentJob[]>(`/jobs?deal_id=${dealId}`),
};

// ─── Proforma (Agent 1) ───────────────────────────────────────────────────────
export const proforma = {
  trigger: (body: ProformaTriggerInput) =>
    apiFetch<{ job_id: string; status: string }>("/agents/proforma", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  getVersions: (dealId: string) =>
    apiFetch<ProformaVersion[]>(`/deals/${dealId}/proforma-versions`),
};

// ─── Capital (Agent 2) ───────────────────────────────────────────────────────
export const capital = {
  triggerMatch: (body: {
    deal_id: string;
    max_results?: number;
    min_score?: number;
    need_debt?: boolean;
    need_equity?: boolean;
  }) =>
    apiFetch<{ job_id: string; status: string }>("/capital/match", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  getMatches: (dealId: string) =>
    apiFetch<CapitalMatchResult>(`/capital/matches/${dealId}`),
  getOutreachQueue: (params?: { approval_status?: string; deal_id?: string }) => {
    const qs = params
      ? "?" + new URLSearchParams(params as Record<string, string>).toString()
      : "";
    return apiFetch<OutreachQueueResult>(`/capital/outreach${qs}`);
  },
  getOutreachDetail: (id: string) =>
    apiFetch<OutreachRecord>(`/capital/outreach/${id}`),
  approve: (id: string) =>
    apiFetch<ApproveResult>(`/capital/outreach/${id}/approve`, { method: "POST", body: JSON.stringify({}) }),
  reject: (id: string, reason: string) =>
    apiFetch<{ status: string }>(`/capital/outreach/${id}/reject`, {
      method: "POST",
      body: JSON.stringify({ reason }),
    }),
  getPartners: (params?: PartnerFilterParams) => {
    const qs = params
      ? "?" + new URLSearchParams(
          Object.fromEntries(
            Object.entries(params).filter(([, v]) => v != null).map(([k, v]) => [k, String(v)])
          )
        ).toString()
      : "";
    return apiFetch<PartnerListResult>(`/capital/partners${qs}`);
  },
  getStats: (dealId: string) =>
    apiFetch<OutreachStats>(`/capital/outreach-stats/${dealId}`),
};

// ─── Notifications ────────────────────────────────────────────────────────────
export const notifications = {
  list: () => apiFetch<Notification[]>("/notifications"),
  markRead: (id: string) =>
    apiFetch(`/notifications/${id}/read`, { method: "POST" }),
};

// ─── Types ────────────────────────────────────────────────────────────────────
export type DealStatus =
  | "active" | "under_contract" | "closed" | "on_hold" | "cancelled";

export interface Deal {
  id: string;
  org_id: string;
  address: string;
  city: string;
  state: string;
  asset_class: string;
  deal_type: string;
  status: DealStatus;
  total_project_cost?: number;
  target_equity?: number;
  target_irr?: number;
  target_em?: number;
  notes?: string;
  created_at: string;
  updated_at: string;
}

export interface AgentJob {
  id: string;
  deal_id: string;
  agent_type: string;
  status: "queued" | "running" | "completed" | "failed";
  progress_pct: number;
  progress_msg?: string;
  error_message?: string;
  duration_ms?: number;
  llm_tokens_used?: number;
  output_payload?: Record<string, unknown>;
  input_payload?: Record<string, unknown>;
  started_at?: string;
  completed_at?: string;
  created_at: string;
}

export interface ProformaTriggerInput {
  deal_id: string;
  product_type: string;
  deal_type: string;
  city: string;
  state: string;
  unit_mix: UnitMixRow[];
  land_cost?: number;
  ae_cost?: number;
  consultant_cost?: number;
  other_soft_costs?: number;
  development_fee_pct?: number;
  construction_start_month?: number;
  construction_end_month?: number;
  sale_start_month?: number;
  sale_end_month?: number;
  loan_ltc_pct?: number;
  loan_interest_rate?: number;
  selling_cost_pct?: number;
  municipal_subsidy?: number;
  sponsor_equity_pct?: number;
  lp_equity_pct?: number;
}

export interface UnitMixRow {
  unit_type: string;
  unit_count: number;
  sale_price: number;
  size_sf: number;
  cost_per_unit: number;
}

export interface ProformaVersion {
  id: string;
  deal_id: string;
  version_number: number;
  created_at: string;
  outputs?: ProformaOutputs;
}

export interface ProformaOutputs {
  sources_uses: SourcesUses;
  kpis: ProformaKPIs;
  waterfall: WaterfallOutput;
  monthly?: MonthlyData;
  confidence_score?: number;
  confidence_level?: string;
  audit_notes?: string[];
  inferred_inputs?: string[];
}

export interface SourcesUses {
  gross_revenue: number;
  selling_costs: number;
  net_revenue: number;
  land_cost: number;
  soft_costs: number;
  construction_cost: number;
  development_fee: number;
  interest_reserve_estimate: number;
  total_project_cost: number;
  municipal_subsidy: number;
  loan_amount_base: number;
  debt_total: number;
  equity_total: number;
  total_units: number;
}

export interface ProformaKPIs {
  unlevered_irr?: number;
  levered_irr?: number;
  equity_multiple?: number;
  unlevered_equity_multiple?: number;
  profit_margin?: number;
  total_project_cost: number;
  total_equity_required: number;
  gross_revenue: number;
  net_revenue: number;
  net_profit_levered: number;
  total_units: number;
  loan_amount: number;
  total_interest: number;
  municipal_subsidy: number;
}

export interface WaterfallOutput {
  lp_equity_contribution: number;
  sponsor_equity_contribution: number;
  lp_distributions: number;
  sponsor_distributions: number;
  lp_irr?: number;
  sponsor_irr?: number;
  lp_equity_multiple: number;
  sponsor_equity_multiple: number;
  lp_equity_pct: number;
  sponsor_equity_pct: number;
  preferred_return: number;
}

export interface MonthlyData {
  months: number[];
  lot_sales: number[];
  net_unlevered: number[];
  net_levered: number[];
  loan_balance: number[];
}

export interface CapitalMatchResult {
  deal_id: string;
  total: number;
  matches: OutreachRecord[];
}

export interface OutreachRecord {
  id: string;
  deal_id: string;
  match_score: number;
  match_rationale: string;
  draft_subject?: string;
  draft_body?: string;
  contact_name?: string;
  contact_email?: string;
  status: string;
  approval_status: string;
  sent_at?: string;
  replied_at?: string;
  reply_sentiment?: string;
  response_summary?: string;
  approved_at?: string;
  rejected_at?: string;
  rejection_reason?: string;
  partner_name: string;
  partner_type: string;
  is_debt: boolean;
  is_equity: boolean;
  product_types?: string[];
  geographies?: string[];
  website?: string;
  min_interest_rate?: number;
  max_interest_rate?: number;
  max_ltc?: number;
}

export interface OutreachQueueResult {
  total: number;
  outreach: OutreachRecord[];
}

export interface ApproveResult {
  outreach_id: string;
  approval_status: string;
  send_status: string;
  message_id?: string;
  thread_id?: string;
  sent_at?: string;
  error?: string;
}

export interface OutreachStats {
  pending: number;
  approved: number;
  sent: number;
  replied: number;
  interested: number;
  more_info: number;
  declined: number;
  total: number;
}

export interface CapitalPartner {
  id: string;
  company_name: string;
  website?: string;
  partner_type: string;
  is_debt: boolean;
  is_equity: boolean;
  product_types?: string[];
  geographies?: string[];
  min_deal_size?: number;
  max_deal_size?: number;
  min_interest_rate?: number;
  max_interest_rate?: number;
  max_ltc?: number;
  contact_name?: string;
  contact_email?: string;
  notes?: string;
  profile_summary?: string;
  last_scraped_at?: string;
  is_verified: boolean;
}

export interface PartnerListResult {
  total: number;
  limit: number;
  offset: number;
  partners: CapitalPartner[];
}

export interface PartnerFilterParams {
  partner_type?: string;
  is_debt?: boolean;
  is_equity?: boolean;
  state?: string;
  product_type?: string;
  search?: string;
  limit?: number;
  offset?: number;
}

export interface Notification {
  id: string;
  type: string;
  priority: string;
  title: string;
  body?: string;
  action_url?: string;
  is_read: boolean;
  created_at: string;
}

// ─── Utilities ────────────────────────────────────────────────────────────────
export function fmt$( n: number | null | undefined, decimals = 0): string {
  if (n == null) return "—";
  return new Intl.NumberFormat("en-US", {
    style: "currency", currency: "USD",
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  }).format(n);
}

export function fmtPct(n: number | null | undefined, decimals = 1): string {
  if (n == null) return "—";
  return `${(n * 100).toFixed(decimals)}%`;
}

export function fmtMult(n: number | null | undefined): string {
  if (n == null) return "—";
  return `${n.toFixed(2)}x`;
}

export function fmtK(n: number | null | undefined): string {
  if (n == null) return "—";
  if (Math.abs(n) >= 1_000_000) return `$${(n / 1_000_000).toFixed(1)}M`;
  if (Math.abs(n) >= 1_000) return `$${(n / 1_000).toFixed(0)}K`;
  return fmt$(n);
}

export function scoreColor(score: number): string {
  if (score >= 75) return "#22C55E";
  if (score >= 50) return "#EAB308";
  return "#EF4444";
}

export function sentimentColor(sentiment: string): string {
  const map: Record<string, string> = {
    interested: "#22C55E",
    more_info_requested: "#3B82F6",
    passed: "#EF4444",
    not_interested: "#6B7280",
  };
  return map[sentiment] || "#6B7280";
}

export function sentimentLabel(sentiment: string): string {
  const map: Record<string, string> = {
    interested: "Interested",
    more_info_requested: "More Info",
    passed: "Passed",
    not_interested: "Not Interested",
    no_reply: "No Reply",
  };
  return map[sentiment] || sentiment;
}
