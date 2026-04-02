-- =============================================================================
-- Migration 004 — Agent 2: Capital Partners + Capital Outreach
-- =============================================================================
-- Run after 002_pass2_agent_job_layer.sql

BEGIN;

-- ── Ensure pgvector and pg_trgm extensions ──────────────────────────────────
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_trgm;  -- for fuzzy name deduplication

-- ── capital_partners (full schema) ──────────────────────────────────────────
-- Drops and recreates with full column set if starting fresh.
-- In production, use ALTER TABLE to add missing columns.

CREATE TABLE IF NOT EXISTS capital_partners (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    -- Identity
    company_name        TEXT NOT NULL,
    website             TEXT,
    partner_type        TEXT NOT NULL DEFAULT 'unknown',
    -- 'bank' | 'debt_fund' | 'equity_fund' | 'cdfi' | 'family_office'
    -- 'insurance' | 'pension' | 'reit' | 'investment_bank' | 'other'

    -- Capital type
    is_debt             BOOLEAN NOT NULL DEFAULT FALSE,
    is_equity           BOOLEAN NOT NULL DEFAULT FALSE,

    -- Criteria
    product_types       TEXT[]   DEFAULT '{}',
    geographies         TEXT[]   DEFAULT '{}',
    min_deal_size       NUMERIC(15,2),
    max_deal_size       NUMERIC(15,2),
    min_ltc             NUMERIC(5,4),
    max_ltc             NUMERIC(5,4),
    min_interest_rate   NUMERIC(7,5),
    max_interest_rate   NUMERIC(7,5),

    -- Contact
    contact_name        TEXT,
    contact_email       TEXT,
    contact_phone       TEXT,

    -- Profile for semantic search
    notes               TEXT,
    profile_summary     TEXT,
    profile_embedding   vector(1536),

    -- Data lineage
    scrape_source       TEXT,
    last_scraped_at     TIMESTAMPTZ,
    is_verified         BOOLEAN NOT NULL DEFAULT FALSE,
    is_active           BOOLEAN NOT NULL DEFAULT TRUE,

    -- Audit
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Vector index for similarity search
CREATE INDEX IF NOT EXISTS capital_partners_embedding_idx
    ON capital_partners
    USING ivfflat (profile_embedding vector_cosine_ops)
    WITH (lists = 50);

-- Trigram index for fuzzy name deduplication
CREATE INDEX IF NOT EXISTS capital_partners_name_trgm_idx
    ON capital_partners USING GIN (company_name gin_trgm_ops);

-- Standard indexes
CREATE INDEX IF NOT EXISTS capital_partners_type_idx ON capital_partners (partner_type);
CREATE INDEX IF NOT EXISTS capital_partners_debt_idx ON capital_partners (is_debt) WHERE is_debt = TRUE;
CREATE INDEX IF NOT EXISTS capital_partners_equity_idx ON capital_partners (is_equity) WHERE is_equity = TRUE;
CREATE INDEX IF NOT EXISTS capital_partners_active_idx ON capital_partners (is_active) WHERE is_active = TRUE;

-- Updated_at trigger
CREATE TRIGGER capital_partners_updated_at
    BEFORE UPDATE ON capital_partners
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();


-- ── capital_outreach ─────────────────────────────────────────────────────────
-- Tracks every outreach draft and send for a deal-partner pair.
-- Human approval required before send (approval_status = 'approved').

CREATE TABLE IF NOT EXISTS capital_outreach (
    id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    deal_id                 UUID REFERENCES deals(id) ON DELETE CASCADE,
    partner_id              UUID NOT NULL REFERENCES capital_partners(id) ON DELETE CASCADE,
    proforma_version_id     UUID REFERENCES proforma_versions(id) ON DELETE SET NULL,

    -- Match metadata
    match_score             NUMERIC(5,1) NOT NULL DEFAULT 0,
    match_rationale         TEXT,

    -- Draft email content
    draft_subject           TEXT,
    draft_body              TEXT,
    contact_name            TEXT,
    contact_email           TEXT,

    -- Workflow state
    -- status: 'draft' | 'approved' | 'sent' | 'replied' | 'passed' | 'rejected'
    status                  TEXT NOT NULL DEFAULT 'draft'
        CHECK (status IN ('draft','approved','sent','replied','passed','rejected')),

    -- approval_status: 'pending' | 'approved' | 'rejected'
    approval_status         TEXT NOT NULL DEFAULT 'pending'
        CHECK (approval_status IN ('pending','approved','rejected')),

    approved_by             UUID REFERENCES users(id) ON DELETE SET NULL,
    approved_at             TIMESTAMPTZ,
    rejected_by             UUID REFERENCES users(id) ON DELETE SET NULL,
    rejected_at             TIMESTAMPTZ,
    rejection_reason        TEXT,

    -- Send tracking (Nylas)
    nylas_message_id        TEXT,
    nylas_thread_id         TEXT,
    sent_at                 TIMESTAMPTZ,

    -- Reply tracking
    replied_at              TIMESTAMPTZ,
    response_summary        TEXT,    -- Claude-summarized reply
    reply_sentiment         TEXT,    -- 'interested' | 'not_interested' | 'more_info' | 'passed'

    -- Audit
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    -- One draft per deal-partner pair (upserted on re-match)
    UNIQUE (deal_id, partner_id)
);

-- Approval gate: DB-level constraint — only approved records can be sent
CREATE OR REPLACE FUNCTION enforce_outreach_approval()
RETURNS TRIGGER AS $$
BEGIN
    IF NEW.status = 'sent' AND NEW.approval_status != 'approved' THEN
        RAISE EXCEPTION 'Cannot mark outreach as sent without approval. approval_status must be approved.';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER outreach_approval_gate
    BEFORE UPDATE ON capital_outreach
    FOR EACH ROW EXECUTE FUNCTION enforce_outreach_approval();

CREATE TRIGGER capital_outreach_updated_at
    BEFORE UPDATE ON capital_outreach
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();

-- Indexes
CREATE INDEX IF NOT EXISTS outreach_deal_idx      ON capital_outreach (deal_id);
CREATE INDEX IF NOT EXISTS outreach_partner_idx   ON capital_outreach (partner_id);
CREATE INDEX IF NOT EXISTS outreach_status_idx    ON capital_outreach (status);
CREATE INDEX IF NOT EXISTS outreach_approval_idx  ON capital_outreach (approval_status);
CREATE INDEX IF NOT EXISTS outreach_thread_idx    ON capital_outreach (nylas_thread_id)
    WHERE nylas_thread_id IS NOT NULL;

COMMIT;
