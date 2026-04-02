-- =============================================================================
-- QUORE iQ — Migration 001: Pass 1 — Core Deal Entities
-- =============================================================================
-- These tables exist independently of any agent. They model the fundamental
-- business objects: who owns the platform, who uses it, what deals they work on,
-- what properties those deals concern, and what documents have been uploaded.
-- Every agent in the system reads from and writes to deal_id as its anchor.
-- =============================================================================

-- Enable required extensions
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";
CREATE EXTENSION IF NOT EXISTS "pgcrypto";

-- =============================================================================
-- ORGANIZATIONS
-- Top-level tenant. All data is org-scoped. Supports multi-tenancy from day one
-- so Quore can eventually white-label iQ or license it to other advisory firms.
-- =============================================================================
CREATE TABLE organizations (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    name            TEXT NOT NULL,
    slug            TEXT NOT NULL UNIQUE,           -- URL-safe identifier (e.g. "quore-advisors")
    plan_tier       TEXT NOT NULL DEFAULT 'pro'     -- 'starter' | 'pro' | 'enterprise'
                    CHECK (plan_tier IN ('starter', 'pro', 'enterprise')),
    settings        JSONB NOT NULL DEFAULT '{}',    -- org-level feature flags, preferences
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_organizations_slug ON organizations(slug);

-- =============================================================================
-- USERS
-- Platform users belong to exactly one org. Role controls what they can see
-- and approve (e.g. only 'admin' and 'principal' can approve outreach sends).
-- =============================================================================
CREATE TABLE users (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    org_id          UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    email           TEXT NOT NULL UNIQUE,
    full_name       TEXT NOT NULL,
    role            TEXT NOT NULL DEFAULT 'analyst'
                    CHECK (role IN ('admin', 'principal', 'analyst', 'readonly')),
    avatar_url      TEXT,
    is_active       BOOLEAN NOT NULL DEFAULT TRUE,
    last_login_at   TIMESTAMPTZ,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_users_org_id ON users(org_id);
CREATE INDEX idx_users_email ON users(email);

-- =============================================================================
-- DEALS
-- The central entity. Every agent job, every document, every proforma version,
-- every capital outreach, every bid package hangs off a deal_id.
-- deal_type distinguishes ground-up development from value-add/redevelopment.
-- asset_class is the product type (multifamily, industrial, retail, office, etc.)
-- =============================================================================
CREATE TABLE deals (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    org_id          UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    created_by      UUID NOT NULL REFERENCES users(id),
    name            TEXT NOT NULL,                  -- e.g. "Eastside MF Development — Charlotte"
    status          TEXT NOT NULL DEFAULT 'active'
                    CHECK (status IN ('pipeline', 'active', 'under_contract', 'closed', 'dead')),
    deal_type       TEXT NOT NULL
                    CHECK (deal_type IN ('ground_up', 'redevelopment', 'value_add', 'acquisition', 'refinance')),
    asset_class     TEXT NOT NULL
                    CHECK (asset_class IN ('multifamily', 'industrial', 'retail', 'office',
                                           'mixed_use', 'hospitality', 'self_storage',
                                           'medical_office', 'land', 'other')),
    city            TEXT,
    state           CHAR(2),
    total_project_cost  NUMERIC(18, 2),             -- rough deal size for filtering/matching
    target_close_date   DATE,
    notes           TEXT,
    tags            TEXT[] DEFAULT '{}',            -- flexible tagging for search/filter
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_deals_org_id ON deals(org_id);
CREATE INDEX idx_deals_created_by ON deals(created_by);
CREATE INDEX idx_deals_status ON deals(status);
CREATE INDEX idx_deals_asset_class ON deals(asset_class);
CREATE INDEX idx_deals_state ON deals(state);

-- =============================================================================
-- PROPERTIES
-- Physical asset details attached to a deal. One deal typically has one property
-- but can have multiple (portfolio deals, assemblages). Kept separate from deals
-- so spatial/physical attributes don't bloat the deal record.
-- =============================================================================
CREATE TABLE properties (
    id                  UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    deal_id             UUID NOT NULL REFERENCES deals(id) ON DELETE CASCADE,
    address             TEXT,
    city                TEXT,
    state               CHAR(2),
    zip                 TEXT,
    county              TEXT,
    parcel_id           TEXT,                       -- APN / parcel number from county records
    lot_size_sf         NUMERIC(12, 2),
    lot_size_acres      NUMERIC(10, 4),
    building_size_sf    NUMERIC(12, 2),             -- existing building (if redevelopment)
    proposed_size_sf    NUMERIC(12, 2),             -- proposed build size
    product_type        TEXT,                       -- more granular than asset_class (e.g. "garden-style MF")
    year_built          INTEGER,
    units               INTEGER,                    -- residential units or keys
    stories             INTEGER,
    parking_spaces      INTEGER,
    zoning              TEXT,
    zoning_data         JSONB DEFAULT '{}',         -- entitlement details, permitted uses, FAR, setbacks
    lat                 NUMERIC(10, 7),
    lng                 NUMERIC(10, 7),
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_properties_deal_id ON properties(deal_id);
CREATE INDEX idx_properties_state ON properties(state);

-- =============================================================================
-- DOCUMENTS
-- Every file uploaded by any user or produced by any agent. The s3_key is the
-- canonical reference to the raw file. parse_status tracks the ingestion pipeline
-- state so the UI can show progress and agents can wait for readiness.
-- agent_type tags which agent context this doc belongs to (null = general deal doc).
-- doc_type is the semantic classification (proforma, bid, term_sheet, LOI, etc.)
-- =============================================================================
CREATE TABLE documents (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    deal_id         UUID NOT NULL REFERENCES deals(id) ON DELETE CASCADE,
    uploaded_by     UUID NOT NULL REFERENCES users(id),
    agent_type      TEXT                            -- 'agent1' | 'agent2' | 'agent3' | null
                    CHECK (agent_type IN ('agent1', 'agent2', 'agent3', 'agent4', 'agent5', NULL)),
    doc_type        TEXT NOT NULL
                    CHECK (doc_type IN ('proforma', 'bid', 'term_sheet', 'loi', 'lease',
                                        'permit', 'survey', 'appraisal', 'insurance',
                                        'incorporation', 'tax_return', 'market_report',
                                        'construction_contract', 'other')),
    filename        TEXT NOT NULL,
    s3_key          TEXT NOT NULL UNIQUE,           -- full S3 object key
    s3_bucket       TEXT NOT NULL DEFAULT 'quore-iq-documents',
    mime_type       TEXT NOT NULL,
    file_size_bytes BIGINT,
    parse_status    TEXT NOT NULL DEFAULT 'pending'
                    CHECK (parse_status IN ('pending', 'parsing', 'chunking',
                                            'embedding', 'ready', 'failed')),
    parse_error     TEXT,
    page_count      INTEGER,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_documents_deal_id ON documents(deal_id);
CREATE INDEX idx_documents_agent_type ON documents(agent_type);
CREATE INDEX idx_documents_doc_type ON documents(doc_type);
CREATE INDEX idx_documents_parse_status ON documents(parse_status);

-- =============================================================================
-- DOCUMENT_CHUNKS
-- Every document is split into chunks (typically 512–1024 tokens each) and
-- embedded for vector search. This is the foundation of the shared knowledge bus:
-- agents retrieve semantically relevant chunks from any document across any deal.
-- The vector column requires pgvector extension (see migration 002 for that setup).
-- =============================================================================
CREATE TABLE document_chunks (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    document_id     UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    chunk_index     INTEGER NOT NULL,               -- position in document
    content         TEXT NOT NULL,                  -- raw text of this chunk
    token_count     INTEGER,
    metadata        JSONB DEFAULT '{}',             -- page number, section header, table context, etc.
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (document_id, chunk_index)
);

CREATE INDEX idx_document_chunks_document_id ON document_chunks(document_id);

-- =============================================================================
-- UPDATED_AT triggers — auto-update updated_at on every write
-- =============================================================================
CREATE OR REPLACE FUNCTION set_updated_at()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_organizations_updated_at
    BEFORE UPDATE ON organizations
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();

CREATE TRIGGER trg_users_updated_at
    BEFORE UPDATE ON users
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();

CREATE TRIGGER trg_deals_updated_at
    BEFORE UPDATE ON deals
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();

CREATE TRIGGER trg_properties_updated_at
    BEFORE UPDATE ON properties
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();

CREATE TRIGGER trg_documents_updated_at
    BEFORE UPDATE ON documents
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();

-- =============================================================================
-- Seed: default organization for Quore Advisors internal use
-- =============================================================================
INSERT INTO organizations (id, name, slug, plan_tier)
VALUES (
    'a0000000-0000-0000-0000-000000000001',
    'Quore Advisors',
    'quore-advisors',
    'enterprise'
);
