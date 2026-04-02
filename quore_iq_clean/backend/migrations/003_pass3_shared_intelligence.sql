-- =============================================================================
-- QUORE iQ — Migration 003: Pass 3 — Shared Intelligence Layer
-- =============================================================================
-- These tables are what make the agents collectively smarter over time.
-- Every completed agent job contributes structured learnings back to the
-- knowledge repository. Future agent runs query this layer via vector similarity
-- search to retrieve relevant prior context before generating outputs.
--
-- This is the institutional memory of the platform. Over dozens of deals, it
-- becomes a proprietary CRE intelligence layer that no off-the-shelf tool has.
-- =============================================================================

-- =============================================================================
-- KNOWLEDGE_ENTRIES
-- Every agent writes structured entries here at job completion. Entries are
-- typed by source_agent and entry_type so they can be retrieved selectively.
-- The embedding column enables semantic search ("find me deals similar to this
-- multifamily ground-up in the Southeast with a 5-year hold").
--
-- Entry types by agent:
--   agent1: 'proforma_outcome' — KPIs, cap rates, yield assumptions used
--   agent1: 'market_assumption' — rent growth, vacancy, exit cap used for a market
--   agent2: 'lender_behavior' — what a lender quoted, closed, or passed on
--   agent2: 'equity_preference' — what an equity partner targets
--   agent3: 'cost_benchmark' — construction cost PSF for a product type in a market
--   agent3: 'schedule_benchmark' — duration benchmarks for a project type
--   agent3: 'gc_performance' — delivery, budget, and quality signals from bid/project data
--   agent4: 'vendor_intelligence' — composite intel from verifications
--   agent5: 'market_term' — what a market-standard term looks like for a deal type
--   agent5: 'liability_pattern' — recurring red-flag patterns seen in term sheets
-- =============================================================================
CREATE TABLE knowledge_entries (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    org_id          UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    source_agent    TEXT NOT NULL
                    CHECK (source_agent IN ('agent1', 'agent2', 'agent3', 'agent4', 'agent5', 'manual')),
    entry_type      TEXT NOT NULL,                  -- see types above
    deal_id         UUID REFERENCES deals(id) ON DELETE SET NULL,
    job_id          UUID REFERENCES agent_jobs(id) ON DELETE SET NULL,

    -- ── Searchable dimensions ──────────────────────────────────────────
    asset_class     TEXT,                           -- filters retrieval by product type
    geography       TEXT,                           -- state or metro (e.g. "NC", "Charlotte MSA")
    deal_type       TEXT,                           -- ground_up, value_add, etc.
    tags            TEXT[] DEFAULT '{}',            -- flexible additional filters

    -- ── Content ───────────────────────────────────────────────────────
    data            JSONB NOT NULL DEFAULT '{}',    -- structured entry-type-specific payload
    summary         TEXT NOT NULL,                  -- plain-English summary (used for embedding)
    embedding       vector(1536),                   -- semantic embedding of summary

    -- ── Quality controls ──────────────────────────────────────────────
    confidence_score    NUMERIC(5, 4) DEFAULT 1.0   -- 0-1, how reliable is this entry
                        CHECK (confidence_score BETWEEN 0 AND 1),
    is_verified         BOOLEAN DEFAULT FALSE,      -- manually reviewed by a Quore principal
    is_superseded       BOOLEAN DEFAULT FALSE,      -- older entry replaced by newer one

    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_knowledge_entries_org_id ON knowledge_entries(org_id);
CREATE INDEX idx_knowledge_entries_source_agent ON knowledge_entries(source_agent);
CREATE INDEX idx_knowledge_entries_entry_type ON knowledge_entries(entry_type);
CREATE INDEX idx_knowledge_entries_asset_class ON knowledge_entries(asset_class);
CREATE INDEX idx_knowledge_entries_geography ON knowledge_entries(geography);
CREATE INDEX idx_knowledge_entries_tags ON knowledge_entries USING GIN(tags);
CREATE INDEX idx_knowledge_entries_active
    ON knowledge_entries(org_id, source_agent, entry_type)
    WHERE is_superseded = FALSE;

-- Vector similarity index for cross-agent knowledge retrieval
CREATE INDEX idx_knowledge_entries_embedding ON knowledge_entries
    USING ivfflat (embedding vector_cosine_ops) WITH (lists = 100);

CREATE TRIGGER trg_knowledge_entries_updated_at
    BEFORE UPDATE ON knowledge_entries
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();

-- =============================================================================
-- DOCUMENT_CHUNK_EMBEDDINGS
-- Separated from document_chunks (Pass 1) because: (a) embeddings can be
-- regenerated without losing the chunk content, (b) different embedding models
-- produce different vector dimensions, and (c) this table will be very large
-- and benefits from its own storage/index tuning.
-- This join table links chunk content → vector representation.
-- =============================================================================
CREATE TABLE document_chunk_embeddings (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    chunk_id        UUID NOT NULL REFERENCES document_chunks(id) ON DELETE CASCADE UNIQUE,
    embedding       vector(1536) NOT NULL,
    model           TEXT NOT NULL DEFAULT 'text-embedding-3-small',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Vector similarity index — this is the primary RAG retrieval index
CREATE INDEX idx_chunk_embeddings_vector ON document_chunk_embeddings
    USING ivfflat (embedding vector_cosine_ops) WITH (lists = 200);

-- =============================================================================
-- MARKET_BENCHMARKS
-- A curated, manually-maintained table of market-level CRE benchmarks that
-- Agent 1 references when inferring assumptions the user hasn't specified.
-- Populated initially by Quore's team; updated periodically from market data.
-- Decoupled from knowledge_entries because this is reference data, not learned.
-- =============================================================================
CREATE TABLE market_benchmarks (
    id                  UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    asset_class         TEXT NOT NULL,
    submarket           TEXT,                       -- e.g. "Charlotte - South End"
    state               CHAR(2),
    metro               TEXT,                       -- e.g. "Charlotte MSA"

    -- ── Proforma assumptions ───────────────────────────────────────────
    going_in_cap_rate       NUMERIC(7, 4),
    exit_cap_rate           NUMERIC(7, 4),
    yield_on_cost_target    NUMERIC(7, 4),
    market_vacancy_pct      NUMERIC(7, 4),
    rent_growth_yr1         NUMERIC(7, 4),
    rent_growth_yr2_5       NUMERIC(7, 4),
    opex_pct_egi            NUMERIC(7, 4),
    construction_cost_psf   NUMERIC(10, 2),
    land_cost_psf           NUMERIC(10, 2),

    -- ── Debt market ────────────────────────────────────────────────────
    typical_ltc_pct         NUMERIC(7, 4),
    typical_construction_rate NUMERIC(7, 4),
    typical_bridge_rate     NUMERIC(7, 4),
    typical_perm_rate       NUMERIC(7, 4),

    -- ── Source + validity ──────────────────────────────────────────────
    source                  TEXT,                   -- e.g. "CBRE Q4 2025", "CoStar", "Quore internal"
    effective_date          DATE NOT NULL,
    is_current              BOOLEAN NOT NULL DEFAULT TRUE,
    notes                   TEXT,

    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_market_benchmarks_asset_class ON market_benchmarks(asset_class);
CREATE INDEX idx_market_benchmarks_state ON market_benchmarks(state);
CREATE INDEX idx_market_benchmarks_metro ON market_benchmarks(metro);
CREATE INDEX idx_market_benchmarks_current ON market_benchmarks(is_current)
    WHERE is_current = TRUE;

CREATE TRIGGER trg_market_benchmarks_updated_at
    BEFORE UPDATE ON market_benchmarks
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();

-- =============================================================================
-- AGENT_SIGNALS
-- A lightweight event bus table for cross-agent communication. When Agent 1
-- completes a proforma, it writes a signal here. Agent 2 picks it up and
-- can pre-populate a capital matching queue. When Agent 4 flags a vendor,
-- Agent 3 is notified to surface the flag in the bid comparison.
-- This is simpler than a full message broker for the initial build — if
-- volume grows, migrate to Redis Streams or a proper event bus.
-- =============================================================================
CREATE TABLE agent_signals (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    org_id          UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    deal_id         UUID REFERENCES deals(id) ON DELETE CASCADE,
    from_agent      TEXT NOT NULL
                    CHECK (from_agent IN ('agent1', 'agent2', 'agent3', 'agent4', 'agent5', 'system')),
    to_agent        TEXT                            -- null = broadcast to all agents
                    CHECK (to_agent IN ('agent1', 'agent2', 'agent3', 'agent4', 'agent5', NULL)),
    signal_type     TEXT NOT NULL,
    -- signal_types:
    --   'proforma_completed'   — agent1 → agent2
    --   'deal_profile_updated' — agent1 → agent2
    --   'vendor_flagged'       — agent4 → agent3
    --   'vendor_cleared'       — agent4 → agent3
    --   'term_risk_high'       — agent5 → broadcast
    --   'capital_match_ready'  — agent2 → user notification
    --   'bid_variance_flagged' — agent3 → broadcast

    payload         JSONB NOT NULL DEFAULT '{}',    -- signal-specific data
    is_processed    BOOLEAN NOT NULL DEFAULT FALSE,
    processed_at    TIMESTAMPTZ,
    processed_by    TEXT,                           -- agent type that consumed this signal
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_agent_signals_org_id ON agent_signals(org_id);
CREATE INDEX idx_agent_signals_deal_id ON agent_signals(deal_id);
CREATE INDEX idx_agent_signals_to_agent ON agent_signals(to_agent);
CREATE INDEX idx_agent_signals_unprocessed ON agent_signals(to_agent, is_processed)
    WHERE is_processed = FALSE;

-- =============================================================================
-- AUDIT_LOG
-- Immutable append-only log of all user and agent actions. Required for
-- fiduciary-grade accountability (Quore's institutional clients need this).
-- Never update or delete rows from this table.
-- =============================================================================
CREATE TABLE audit_log (
    id              BIGSERIAL PRIMARY KEY,          -- bigserial for sequential ordering
    org_id          UUID NOT NULL,
    user_id         UUID,                           -- null if action was agent-initiated
    agent_type      TEXT,                           -- null if action was user-initiated
    deal_id         UUID,
    action          TEXT NOT NULL,                  -- 'proforma.created', 'outreach.approved', etc.
    entity_type     TEXT NOT NULL,                  -- table name (e.g. 'proforma_versions')
    entity_id       UUID,
    before_state    JSONB,                          -- previous state (for updates)
    after_state     JSONB,                          -- new state
    ip_address      INET,
    user_agent      TEXT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_audit_log_org_id ON audit_log(org_id);
CREATE INDEX idx_audit_log_deal_id ON audit_log(deal_id);
CREATE INDEX idx_audit_log_user_id ON audit_log(user_id);
CREATE INDEX idx_audit_log_created_at ON audit_log(created_at DESC);

-- Prevent updates and deletes on audit_log
CREATE OR REPLACE RULE no_update_audit AS ON UPDATE TO audit_log DO INSTEAD NOTHING;
CREATE OR REPLACE RULE no_delete_audit AS ON DELETE TO audit_log DO INSTEAD NOTHING;

-- =============================================================================
-- NOTIFICATION_QUEUE
-- User-facing notifications surfaced in the iQ UI. Generated by agents
-- at key moments: job completion, approval required, risk flags detected.
-- =============================================================================
CREATE TABLE notification_queue (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    org_id          UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    user_id         UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    deal_id         UUID REFERENCES deals(id) ON DELETE CASCADE,
    job_id          UUID REFERENCES agent_jobs(id) ON DELETE SET NULL,
    type            TEXT NOT NULL,
    -- types: 'job_complete', 'approval_required', 'risk_flag',
    --        'vendor_flagged', 'outreach_reply', 'term_sheet_risk'
    priority        TEXT NOT NULL DEFAULT 'normal'
                    CHECK (priority IN ('low', 'normal', 'high', 'urgent')),
    title           TEXT NOT NULL,
    body            TEXT,
    action_url      TEXT,                           -- deep link in the app
    is_read         BOOLEAN NOT NULL DEFAULT FALSE,
    read_at         TIMESTAMPTZ,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_notification_queue_user_id ON notification_queue(user_id);
CREATE INDEX idx_notification_queue_unread
    ON notification_queue(user_id, is_read)
    WHERE is_read = FALSE;

-- =============================================================================
-- VIEWS — convenience queries used heavily by the API layer
-- =============================================================================

-- Active deals with latest proforma KPIs — the deal dashboard view
CREATE OR REPLACE VIEW v_deal_dashboard AS
SELECT
    d.id                    AS deal_id,
    d.name                  AS deal_name,
    d.status,
    d.deal_type,
    d.asset_class,
    d.city,
    d.state,
    d.created_at,
    pv.id                   AS proforma_id,
    pv.version_number,
    pv.version_label,
    pv.total_project_cost,
    pv.noi_year1,
    pv.cap_rate_going_in,
    pv.yield_on_cost,
    pv.unlevered_irr,
    pv.levered_irr,
    pv.equity_multiple,
    pv.dscr_yr1,
    pv.hold_period_years,
    COUNT(DISTINCT doc.id)  AS document_count,
    COUNT(DISTINCT co.id)   AS outreach_count,
    COUNT(DISTINCT co.id) FILTER (WHERE co.status = 'interested') AS interested_partners
FROM deals d
LEFT JOIN proforma_versions pv
    ON pv.deal_id = d.id AND pv.is_active = TRUE
LEFT JOIN documents doc
    ON doc.deal_id = d.id
LEFT JOIN capital_outreach co
    ON co.deal_id = d.id
GROUP BY d.id, pv.id;

-- Pending approvals — surfaces in the approval queue UI
CREATE OR REPLACE VIEW v_pending_approvals AS
SELECT
    co.id               AS outreach_id,
    co.deal_id,
    d.name              AS deal_name,
    cp.name             AS partner_name,
    cp.partner_type,
    co.email_subject,
    co.created_at,
    co.job_id,
    aj.agent_type,
    u.full_name         AS triggered_by
FROM capital_outreach co
JOIN deals d ON d.id = co.deal_id
JOIN capital_partners cp ON cp.id = co.partner_id
JOIN agent_jobs aj ON aj.id = co.job_id
JOIN users u ON u.id = aj.triggered_by
WHERE co.approval_status = 'pending'
ORDER BY co.created_at ASC;

-- Knowledge base summary — how much the platform has learned
CREATE OR REPLACE VIEW v_knowledge_summary AS
SELECT
    org_id,
    source_agent,
    entry_type,
    asset_class,
    COUNT(*)            AS entry_count,
    AVG(confidence_score) AS avg_confidence,
    MAX(created_at)     AS last_updated
FROM knowledge_entries
WHERE is_superseded = FALSE
GROUP BY org_id, source_agent, entry_type, asset_class;
