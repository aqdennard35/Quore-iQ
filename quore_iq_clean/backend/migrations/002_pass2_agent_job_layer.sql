-- =============================================================================
-- QUORE iQ — Migration 002: Pass 2 — Agent Job Layer
-- =============================================================================
-- These tables are what the agents read from and write to. Each agent has its
-- own output table (proforma_versions, bid_packages, etc.) but all agent runs
-- are tracked through the central agent_jobs table, which is the audit log and
-- task state machine for every async operation in the platform.
--
-- IMPORTANT: Run `CREATE EXTENSION vector;` before this migration if pgvector
-- is not already enabled. Required for capital_partners.profile_embedding.
-- =============================================================================

CREATE EXTENSION IF NOT EXISTS vector;

-- =============================================================================
-- AGENT_JOBS
-- Every agent invocation creates a job record. This is the single source of
-- truth for task status across Celery + the API. The frontend polls job status
-- via GET /api/jobs/{job_id}. When a job completes, its output_payload contains
-- the structured result AND a reference to the specific output table record
-- (e.g. { "proforma_version_id": "..." } or { "bid_package_id": "..." }).
--
-- agent_type maps directly to the five agents:
--   agent1 = CRE Proforma Engine
--   agent2 = Capital Markets Scout
--   agent3 = Construction PM + Bid Leveling
--   agent4 = Vendor Verification
--   agent5 = Term Sheet Analyzer
-- =============================================================================
CREATE TABLE agent_jobs (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    deal_id         UUID REFERENCES deals(id) ON DELETE SET NULL,
    triggered_by    UUID NOT NULL REFERENCES users(id),
    agent_type      TEXT NOT NULL
                    CHECK (agent_type IN ('agent1', 'agent2', 'agent3', 'agent4', 'agent5')),
    status          TEXT NOT NULL DEFAULT 'queued'
                    CHECK (status IN ('queued', 'running', 'awaiting_approval',
                                      'completed', 'failed', 'cancelled')),
    celery_task_id  TEXT UNIQUE,                    -- Celery async task ID for status polling
    input_payload   JSONB NOT NULL DEFAULT '{}',    -- the exact inputs the agent received
    output_payload  JSONB,                          -- structured output + reference IDs on completion
    progress_pct    SMALLINT DEFAULT 0              -- 0-100, for progress bars in the UI
                    CHECK (progress_pct BETWEEN 0 AND 100),
    progress_msg    TEXT,                           -- human-readable status message
    error_message   TEXT,
    duration_ms     INTEGER,                        -- wall-clock time for performance tracking
    llm_tokens_used INTEGER,                        -- total tokens consumed (cost tracking)
    started_at      TIMESTAMPTZ,
    completed_at    TIMESTAMPTZ,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_agent_jobs_deal_id ON agent_jobs(deal_id);
CREATE INDEX idx_agent_jobs_triggered_by ON agent_jobs(triggered_by);
CREATE INDEX idx_agent_jobs_agent_type ON agent_jobs(agent_type);
CREATE INDEX idx_agent_jobs_status ON agent_jobs(status);
CREATE INDEX idx_agent_jobs_celery_task_id ON agent_jobs(celery_task_id);

-- =============================================================================
-- PROFORMA_VERSIONS  (Agent 1 output)
-- Every run of Agent 1 creates a new version — we never overwrite. The is_active
-- flag marks which version is the "current" one for a deal. inputs stores the
-- raw form submission; outputs stores every computed line item so the dashboard
-- can render without re-running the model. The scalar KPI columns (cap_rate,
-- irr, etc.) are denormalized for fast filtering and sorting across deals.
-- =============================================================================
CREATE TABLE proforma_versions (
    id                  UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    deal_id             UUID NOT NULL REFERENCES deals(id) ON DELETE CASCADE,
    job_id              UUID REFERENCES agent_jobs(id) ON DELETE SET NULL,
    created_by          UUID NOT NULL REFERENCES users(id),
    version_number      INTEGER NOT NULL,
    version_label       TEXT,                       -- e.g. "Conservative", "Base Case", "Upside"
    is_active           BOOLEAN NOT NULL DEFAULT TRUE,

    -- ── Raw inputs stored in full ──────────────────────────────────────
    inputs              JSONB NOT NULL DEFAULT '{}',
    -- inputs shape (Agent 1 form fields):
    -- { product_type, deal_type, city, state, market_submarket,
    --   lot_size_sf, building_size_sf, stories, units, unit_mix[],
    --   construction_cost_psf, hard_cost_contingency_pct,
    --   soft_cost_pct, land_cost, closing_costs,
    --   avg_market_rent_per_unit, rent_growth_pct_yr[],
    --   vacancy_pct, credit_loss_pct, opex_pct_egi,
    --   mgmt_fee_pct, capex_reserves_per_unit,
    --   hold_period_years, exit_cap_rate,
    --   cost_of_sale_pct, inflation_rate }

    -- ── Full computed output (every line item) ─────────────────────────
    outputs             JSONB NOT NULL DEFAULT '{}',
    -- outputs shape:
    -- { sources_uses, annual_cashflows[], noi_by_year[],
    --   debt_service_by_year[], levered_cf_by_year[],
    --   reversion_value, net_sale_proceeds,
    --   sensitivity_table{} }

    -- ── Denormalized KPIs for dashboard / filtering ────────────────────
    total_project_cost      NUMERIC(18, 2),
    total_equity_required   NUMERIC(18, 2),
    noi_year1               NUMERIC(14, 2),
    noi_stabilized          NUMERIC(14, 2),
    cap_rate_going_in       NUMERIC(7, 4),          -- e.g. 0.0525 = 5.25%
    cap_rate_exit           NUMERIC(7, 4),
    yield_on_cost           NUMERIC(7, 4),
    unlevered_irr           NUMERIC(7, 4),
    levered_irr             NUMERIC(7, 4),
    equity_multiple         NUMERIC(7, 3),          -- e.g. 2.15x
    cash_on_cash_yr1        NUMERIC(7, 4),
    dscr_yr1                NUMERIC(7, 3),
    hold_period_years       SMALLINT,

    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    UNIQUE (deal_id, version_number)
);

CREATE INDEX idx_proforma_versions_deal_id ON proforma_versions(deal_id);
CREATE INDEX idx_proforma_versions_is_active ON proforma_versions(deal_id, is_active);

-- Ensure only one active version per deal
CREATE UNIQUE INDEX idx_proforma_versions_one_active
    ON proforma_versions(deal_id)
    WHERE is_active = TRUE;

-- =============================================================================
-- DEBT_SCENARIOS  (child of proforma_versions)
-- A proforma can model multiple debt structures side by side (e.g. bank
-- construction loan vs. bridge vs. agency perm). Each scenario affects levered
-- IRR, DSCR, and equity required. Agent 1 generates 2-3 default scenarios;
-- users can add custom ones.
-- =============================================================================
CREATE TABLE debt_scenarios (
    id                  UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    proforma_id         UUID NOT NULL REFERENCES proforma_versions(id) ON DELETE CASCADE,
    label               TEXT NOT NULL,              -- e.g. "Bank construction + HUD 221(d)(4)"
    is_default          BOOLEAN NOT NULL DEFAULT FALSE,

    -- ── Loan terms ────────────────────────────────────────────────────
    loan_amount         NUMERIC(18, 2),
    ltc_pct             NUMERIC(7, 4),              -- loan-to-cost
    ltv_pct             NUMERIC(7, 4),              -- loan-to-value (stabilized)
    interest_rate       NUMERIC(7, 4),
    rate_type           TEXT DEFAULT 'fixed'
                        CHECK (rate_type IN ('fixed', 'floating', 'prime_plus', 'sofr_plus')),
    spread_over_index   NUMERIC(7, 4),              -- for floating rate
    amort_type          TEXT DEFAULT 'amortizing'
                        CHECK (amort_type IN ('interest_only', 'amortizing', 'hybrid')),
    amort_years         SMALLINT,
    io_period_months    SMALLINT DEFAULT 0,
    loan_term_months    SMALLINT,
    origination_fee_pct NUMERIC(7, 4),
    exit_fee_pct        NUMERIC(7, 4),

    -- ── Computed outputs for this scenario ────────────────────────────
    dscr_yr1            NUMERIC(7, 3),
    dscr_stabilized     NUMERIC(7, 3),
    levered_irr         NUMERIC(7, 4),
    equity_required     NUMERIC(18, 2),
    annual_debt_service NUMERIC(14, 2),

    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_debt_scenarios_proforma_id ON debt_scenarios(proforma_id);

-- =============================================================================
-- CAPITAL_PARTNERS  (Agent 2 database)
-- The Agent 2 knowledge base of debt and equity sources. Populated by the
-- scraping agent and editable by users. profile_embedding is a vector
-- representation of the partner's full profile (product types, geographies,
-- deal criteria) — used for semantic matching against deal profiles.
-- =============================================================================
CREATE TABLE capital_partners (
    id                  UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    org_id              UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    name                TEXT NOT NULL,
    partner_type        TEXT NOT NULL
                        CHECK (partner_type IN ('bank', 'credit_union', 'cmbs_conduit',
                                                'bridge_lender', 'debt_fund', 'life_co',
                                                'agency_lender', 'hud_lender',
                                                'equity_fund', 'family_office',
                                                'sovereign_wealth', 'syndicator',
                                                'mezzanine', 'preferred_equity', 'other')),
    is_debt             BOOLEAN NOT NULL DEFAULT TRUE,
    is_equity           BOOLEAN NOT NULL DEFAULT FALSE,

    -- ── Deal criteria ─────────────────────────────────────────────────
    product_types       TEXT[] DEFAULT '{}',        -- asset classes they fund
    geographies         TEXT[] DEFAULT '{}',        -- states or metro areas
    min_deal_size       NUMERIC(18, 2),
    max_deal_size       NUMERIC(18, 2),
    min_ltc             NUMERIC(7, 4),
    max_ltc             NUMERIC(7, 4),
    typical_rate_floor  NUMERIC(7, 4),
    typical_rate_ceiling NUMERIC(7, 4),
    preferred_hold_min  SMALLINT,                   -- months
    preferred_hold_max  SMALLINT,

    -- ── Contact ───────────────────────────────────────────────────────
    contact_name        TEXT,
    contact_title       TEXT,
    contact_email       TEXT,
    contact_phone       TEXT,
    website             TEXT,
    linkedin_url        TEXT,

    -- ── Source metadata ───────────────────────────────────────────────
    source_url          TEXT,                       -- where Agent 2 scraped this from
    source_type         TEXT DEFAULT 'scraped'
                        CHECK (source_type IN ('scraped', 'manual', 'import')),
    is_verified         BOOLEAN NOT NULL DEFAULT FALSE,
    notes               TEXT,

    -- ── Semantic matching vector ───────────────────────────────────────
    profile_embedding   vector(1536),               -- OpenAI/Claude embedding of profile summary

    last_scraped_at     TIMESTAMPTZ,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_capital_partners_org_id ON capital_partners(org_id);
CREATE INDEX idx_capital_partners_partner_type ON capital_partners(partner_type);
CREATE INDEX idx_capital_partners_product_types ON capital_partners USING GIN(product_types);
CREATE INDEX idx_capital_partners_geographies ON capital_partners USING GIN(geographies);

-- Vector similarity index for semantic matching
CREATE INDEX idx_capital_partners_embedding ON capital_partners
    USING ivfflat (profile_embedding vector_cosine_ops) WITH (lists = 100);

CREATE TRIGGER trg_capital_partners_updated_at
    BEFORE UPDATE ON capital_partners
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();

-- =============================================================================
-- CAPITAL_OUTREACH  (Agent 2 action log)
-- Every outreach attempt Agent 2 queues. The approval_status gate enforces the
-- human-in-the-loop requirement — no email sends without explicit user approval.
-- nylas_message_id is populated after send so we can track replies in Agent 2's
-- inbox monitoring loop.
-- =============================================================================
CREATE TABLE capital_outreach (
    id                  UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    deal_id             UUID NOT NULL REFERENCES deals(id) ON DELETE CASCADE,
    partner_id          UUID NOT NULL REFERENCES capital_partners(id),
    job_id              UUID REFERENCES agent_jobs(id) ON DELETE SET NULL,

    -- ── Approval gate ─────────────────────────────────────────────────
    approval_status     TEXT NOT NULL DEFAULT 'pending'
                        CHECK (approval_status IN ('pending', 'approved', 'rejected', 'skipped')),
    approved_by         UUID REFERENCES users(id),
    approved_at         TIMESTAMPTZ,

    -- ── Email content ─────────────────────────────────────────────────
    email_subject       TEXT,
    email_body          TEXT,
    attachments         TEXT[] DEFAULT '{}',        -- s3_keys of attached deal docs

    -- ── Send + response tracking ──────────────────────────────────────
    status              TEXT NOT NULL DEFAULT 'draft'
                        CHECK (status IN ('draft', 'approved', 'sent', 'opened',
                                          'replied', 'passed', 'interested')),
    nylas_message_id    TEXT,
    nylas_thread_id     TEXT,
    sent_at             TIMESTAMPTZ,
    opened_at           TIMESTAMPTZ,
    replied_at          TIMESTAMPTZ,
    response_summary    TEXT,                       -- Agent 2 summary of partner's reply

    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_capital_outreach_deal_id ON capital_outreach(deal_id);
CREATE INDEX idx_capital_outreach_partner_id ON capital_outreach(partner_id);
CREATE INDEX idx_capital_outreach_approval_status ON capital_outreach(approval_status);
CREATE INDEX idx_capital_outreach_status ON capital_outreach(status);

CREATE TRIGGER trg_capital_outreach_updated_at
    BEFORE UPDATE ON capital_outreach
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();

-- =============================================================================
-- PROJECT_SCHEDULES  (Agent 3 output — PM function)
-- The interactive project timeline generated by Agent 3. phases and milestones
-- are JSONB arrays that the frontend renders as a Gantt-style infographic.
-- critical_path is a computed list of milestone IDs on the critical path.
-- =============================================================================
CREATE TABLE project_schedules (
    id                  UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    deal_id             UUID NOT NULL REFERENCES deals(id) ON DELETE CASCADE,
    job_id              UUID REFERENCES agent_jobs(id) ON DELETE SET NULL,
    created_by          UUID NOT NULL REFERENCES users(id),
    project_type        TEXT NOT NULL
                        CHECK (project_type IN ('ground_up', 'redevelopment',
                                                'value_add', 'interior', 'mixed')),
    asset_class         TEXT NOT NULL,
    total_duration_days INTEGER,

    -- ── Phase structure ───────────────────────────────────────────────
    phases              JSONB NOT NULL DEFAULT '[]',
    -- phases shape:
    -- [{ id, name, start_day, end_day, duration_days,
    --    milestones: [{ id, name, day, status, owner, dependencies[] }],
    --    color, description }]

    milestones          JSONB NOT NULL DEFAULT '[]',
    -- flat list of all milestones for quick lookup
    -- [{ id, phase_id, name, day, status, is_critical, checklist_items[] }]

    critical_path       JSONB DEFAULT '[]',         -- ordered list of milestone IDs
    checklist_items     JSONB DEFAULT '[]',
    -- [{ id, milestone_id, text, status, responsible_party, due_day }]

    status              TEXT NOT NULL DEFAULT 'draft'
                        CHECK (status IN ('draft', 'active', 'on_hold', 'complete')),

    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_project_schedules_deal_id ON project_schedules(deal_id);

CREATE TRIGGER trg_project_schedules_updated_at
    BEFORE UPDATE ON project_schedules
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();

-- =============================================================================
-- BID_PACKAGES  (Agent 3 output — bid leveling function)
-- Stores the result of a bid leveling analysis for up to 5 GC bids. leveled_data
-- is the normalized side-by-side table (one row per CSI division/line item,
-- one column per GC). variance_flags is the list of line items where any GC
-- differs from the mean by >10%. clarification_memo is the structured list of
-- scope questions Agent 3 generates for the flagged items.
-- =============================================================================
CREATE TABLE bid_packages (
    id                  UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    deal_id             UUID NOT NULL REFERENCES deals(id) ON DELETE CASCADE,
    job_id              UUID REFERENCES agent_jobs(id) ON DELETE SET NULL,
    created_by          UUID NOT NULL REFERENCES users(id),
    project_name        TEXT,
    gc_count            SMALLINT NOT NULL
                        CHECK (gc_count BETWEEN 1 AND 5),

    -- ── GC metadata ───────────────────────────────────────────────────
    gc_names            JSONB NOT NULL DEFAULT '[]',
    -- [{ gc_index, company_name, document_id, contact_name, contact_email, total_bid }]

    -- ── Leveled bid table ──────────────────────────────────────────────
    leveled_data        JSONB NOT NULL DEFAULT '[]',
    -- [{ csi_division, csi_code, line_item, unit, quantity,
    --    gc_0_amount, gc_0_unit_price,
    --    gc_1_amount, gc_1_unit_price, ...
    --    mean_amount, low_amount, high_amount,
    --    max_variance_pct, is_flagged }]

    -- ── Variance analysis ──────────────────────────────────────────────
    variance_flags      JSONB NOT NULL DEFAULT '[]',
    -- [{ line_item, csi_code, max_variance_pct, gc_values[], notes }]

    -- ── Scope clarification memo ───────────────────────────────────────
    clarification_memo  JSONB NOT NULL DEFAULT '[]',
    -- [{ item_number, line_item, csi_code, question, addressed_to_gc_indices[] }]

    -- ── Summary KPIs ──────────────────────────────────────────────────
    low_bid             NUMERIC(18, 2),
    high_bid            NUMERIC(18, 2),
    mean_bid            NUMERIC(18, 2),
    recommended_budget  NUMERIC(18, 2),
    flagged_item_count  INTEGER DEFAULT 0,

    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_bid_packages_deal_id ON bid_packages(deal_id);

CREATE TRIGGER trg_bid_packages_updated_at
    BEFORE UPDATE ON bid_packages
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();

-- =============================================================================
-- VENDOR_PROFILES  (Agent 4 output)
-- One record per vendor, scoped to the org. A vendor can be linked to multiple
-- deals (via a join table below). verification_sources is a log of every API
-- and data source Agent 4 checked, with timestamps and results. trust_score is
-- a 0-100 composite calculated by Agent 4 from all source checks.
-- =============================================================================
CREATE TABLE vendor_profiles (
    id                      UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    org_id                  UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    company_name            TEXT NOT NULL,
    vendor_type             TEXT NOT NULL
                            CHECK (vendor_type IN ('gc', 'subcontractor', 'architect',
                                                   'engineer', 'owner_rep', 'attorney',
                                                   'broker', 'appraiser', 'other')),
    -- ── Identity ──────────────────────────────────────────────────────
    ein                     TEXT,                   -- Employer Identification Number
    state_of_incorporation  CHAR(2),
    sos_entity_id           TEXT,                   -- Secretary of State entity number
    sos_status              TEXT,                   -- Active / Inactive / Dissolved
    sos_status_verified_at  TIMESTAMPTZ,

    -- ── Licensing ─────────────────────────────────────────────────────
    license_number          TEXT,
    license_state           CHAR(2),
    license_type            TEXT,
    license_status          TEXT,
    license_verified        BOOLEAN DEFAULT FALSE,
    license_expires_at      DATE,

    -- ── Insurance ─────────────────────────────────────────────────────
    insurance_verified      BOOLEAN DEFAULT FALSE,
    gl_coverage_amount      NUMERIC(18, 2),
    workers_comp_verified   BOOLEAN DEFAULT FALSE,
    insurance_expires_at    DATE,

    -- ── Risk flags ────────────────────────────────────────────────────
    trust_score             SMALLINT                -- 0-100 composite
                            CHECK (trust_score BETWEEN 0 AND 100),
    litigation_flags        JSONB DEFAULT '[]',     -- [{ case_id, court, date, description, severity }]
    tax_lien_flags          JSONB DEFAULT '[]',
    bankruptcy_flag         BOOLEAN DEFAULT FALSE,

    -- ── References + history ──────────────────────────────────────────
    reference_data          JSONB DEFAULT '[]',     -- [{ name, company, phone, email, project, note }]
    project_history         JSONB DEFAULT '[]',     -- [{ project_name, location, value, year, role }]

    -- ── Source audit log ──────────────────────────────────────────────
    verification_sources    JSONB DEFAULT '[]',
    -- [{ source, checked_at, result, raw_response_summary }]

    last_verified_at        TIMESTAMPTZ,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_vendor_profiles_org_id ON vendor_profiles(org_id);
CREATE INDEX idx_vendor_profiles_vendor_type ON vendor_profiles(vendor_type);
CREATE INDEX idx_vendor_profiles_trust_score ON vendor_profiles(trust_score);

CREATE TRIGGER trg_vendor_profiles_updated_at
    BEFORE UPDATE ON vendor_profiles
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();

-- Link vendors to specific deals (many-to-many)
CREATE TABLE deal_vendors (
    id          UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    deal_id     UUID NOT NULL REFERENCES deals(id) ON DELETE CASCADE,
    vendor_id   UUID NOT NULL REFERENCES vendor_profiles(id) ON DELETE CASCADE,
    role        TEXT,                               -- "GC", "Architect of Record", etc.
    added_by    UUID REFERENCES users(id),
    added_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (deal_id, vendor_id)
);

CREATE INDEX idx_deal_vendors_deal_id ON deal_vendors(deal_id);
CREATE INDEX idx_deal_vendors_vendor_id ON deal_vendors(vendor_id);

-- =============================================================================
-- TERM_SHEET_ANALYSES  (Agent 5 output)
-- abstract is the structured extraction of all material terms from the document.
-- flagged_terms is Agent 5's list of non-market or high-liability terms with
-- explanation and market benchmark. loi_gap_analysis is populated only when
-- an LOI document_id is provided — it compares the term sheet to the LOI
-- and flags any items that were agreed in the LOI but missing or changed here.
-- =============================================================================
CREATE TABLE term_sheet_analyses (
    id                  UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    deal_id             UUID NOT NULL REFERENCES deals(id) ON DELETE CASCADE,
    job_id              UUID REFERENCES agent_jobs(id) ON DELETE SET NULL,
    document_id         UUID NOT NULL REFERENCES documents(id),
    loi_document_id     UUID REFERENCES documents(id),  -- optional LOI for comparison

    -- ── Structured abstract ────────────────────────────────────────────
    abstract            JSONB NOT NULL DEFAULT '{}',
    -- { agreement_type, parties[], effective_date,
    --   purchase_price, earnest_money, due_diligence_period,
    --   closing_date, contingencies[], representations[],
    --   financing_terms{}, lease_terms{}, key_dates{},
    --   governing_law, dispute_resolution }

    -- ── Agent 5 analysis outputs ───────────────────────────────────────
    flagged_terms       JSONB NOT NULL DEFAULT '[]',
    -- [{ term_name, extracted_text, flag_type,
    --    severity: 'critical'|'high'|'medium'|'low',
    --    market_benchmark, recommendation, section_reference }]

    liability_notes     JSONB NOT NULL DEFAULT '[]',
    -- [{ issue, description, potential_exposure, recommendation }]

    loi_gap_analysis    JSONB DEFAULT '[]',
    -- [{ loi_term, loi_value, ts_value, gap_type, note }]
    --   gap_type: 'missing' | 'changed' | 'conflict' | 'ok'

    overall_risk_level  TEXT
                        CHECK (overall_risk_level IN ('low', 'medium', 'high', 'critical')),
    recommendation      TEXT,                       -- Agent 5 executive summary recommendation
    confidence_score    NUMERIC(5, 4),              -- 0-1, model confidence in extraction quality

    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_term_sheet_analyses_deal_id ON term_sheet_analyses(deal_id);
CREATE INDEX idx_term_sheet_analyses_document_id ON term_sheet_analyses(document_id);

CREATE TRIGGER trg_term_sheet_analyses_updated_at
    BEFORE UPDATE ON term_sheet_analyses
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();
