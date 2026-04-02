# Quore iQ — Database Schema Reference

## Overview

The schema is organized in three passes that can be migrated independently
and build on each other:

| Pass | File | Purpose |
|------|------|---------|
| 1 | `001_pass1_core_entities.sql` | Organizations, users, deals, properties, documents, chunks |
| 2 | `002_pass2_agent_job_layer.sql` | Agent jobs, all 5 agent output tables, capital partners |
| 3 | `003_pass3_shared_intelligence.sql` | Knowledge entries, embeddings, benchmarks, signals, audit |

## Requirements

- PostgreSQL 15+
- `pgvector` extension (for `vector` columns — embeddings + semantic search)
- `uuid-ossp` extension (auto-enabled in migration 001)

```bash
# Install pgvector (Ubuntu/Debian)
apt install postgresql-15-pgvector

# Or via Docker (recommended for local dev)
docker run -e POSTGRES_PASSWORD=password -p 5432:5432 ankane/pgvector
```

## Run migrations

```bash
chmod +x run_migrations.sh
./run_migrations.sh postgres://quore:password@localhost:5432/quore_iq
```

---

## Table Reference

### Pass 1 — Core Entities

#### `organizations`
Top-level tenant. All data is org-scoped. Supports white-labeling.
- `plan_tier`: `starter` | `pro` | `enterprise`
- `settings`: JSONB for org-level feature flags

#### `users`
Platform users. Belongs to one org.
- `role`: `admin` | `principal` | `analyst` | `readonly`
- Only `admin` and `principal` can approve Agent 2 outreach sends

#### `deals`
Central entity — everything hangs off `deal_id`.
- `deal_type`: `ground_up` | `redevelopment` | `value_add` | `acquisition` | `refinance`
- `asset_class`: `multifamily` | `industrial` | `retail` | `office` | `mixed_use` | etc.
- `status`: `pipeline` → `active` → `under_contract` → `closed` | `dead`

#### `properties`
Physical asset details. Separate from `deals` to keep spatial/physical data clean.
- Supports portfolio deals (multiple properties per deal)
- `zoning_data`: JSONB for entitlement details, FAR, setbacks, permitted uses

#### `documents`
Every file on the platform. Raw file lives in S3; this table is the metadata record.
- `agent_type`: which agent context this document belongs to (null = general)
- `doc_type`: `proforma` | `bid` | `term_sheet` | `loi` | `insurance` | etc.
- `parse_status`: `pending` → `parsing` → `chunking` → `embedding` → `ready` | `failed`

#### `document_chunks`
Chunked text from parsed documents, ready for embedding.
- `metadata`: page number, section header, table context — used to re-rank retrieved chunks

---

### Pass 2 — Agent Job Layer

#### `agent_jobs`
Every agent invocation. The state machine for all async operations.
- `status`: `queued` → `running` → `completed` | `awaiting_approval` | `failed` | `cancelled`
- `celery_task_id`: Celery task ID for polling
- `output_payload`: always includes a reference to the specific output table record

#### `proforma_versions` (Agent 1)
Versioned proforma outputs. Never overwrites — always a new version.
- `inputs`: full form submission as JSONB
- `outputs`: every computed line item (annual cashflows, NOI by year, reversion, etc.)
- Denormalized KPI columns (`cap_rate_going_in`, `levered_irr`, etc.) for fast dashboard queries
- Unique partial index ensures only one `is_active = TRUE` per deal

#### `debt_scenarios`
Child of `proforma_versions`. Models multiple financing structures side by side.
- Agent 1 generates 2-3 default scenarios; users can add custom ones

#### `capital_partners` (Agent 2 database)
The scraped + curated database of debt and equity sources.
- `profile_embedding`: vector(1536) for semantic matching against deal profiles
- GIN indexes on `product_types[]` and `geographies[]` for fast filter queries
- IVFFlat index on `profile_embedding` for ANN similarity search

#### `capital_outreach` (Agent 2 action log)
Every outreach attempt. Human-in-the-loop approval gate enforced at DB level.
- `approval_status`: `pending` → `approved` | `rejected` | `skipped`
- Email only sends after `approval_status = 'approved'`
- `nylas_message_id`: set after send for reply tracking

#### `project_schedules` (Agent 3 — PM function)
Interactive project timeline.
- `phases`: JSONB array of phase objects with milestones
- `critical_path`: ordered list of milestone IDs on the critical path
- `checklist_items`: flat list of all to-do items across phases

#### `bid_packages` (Agent 3 — bid leveling function)
Normalized side-by-side bid comparison for up to 5 GCs.
- `leveled_data`: one row per CSI division/line item, one column per GC
- `variance_flags`: line items where any GC differs from mean by >10%
- `clarification_memo`: structured scope questions for flagged items

#### `vendor_profiles` (Agent 4)
One record per vendor, reusable across deals.
- `trust_score`: 0-100 composite from all verification sources
- `verification_sources`: log of every API checked with timestamps and results
- `litigation_flags`, `tax_lien_flags`: structured risk signals

#### `deal_vendors`
Many-to-many join: which vendors are associated with which deals.

#### `term_sheet_analyses` (Agent 5)
Structured analysis of a term sheet document.
- `abstract`: full material terms extraction
- `flagged_terms`: non-market / high-liability terms with severity and benchmark
- `loi_gap_analysis`: populated when an LOI is provided for comparison

---

### Pass 3 — Shared Intelligence Layer

#### `knowledge_entries`
The platform's institutional memory. Written by agents, read by agents.
- `embedding`: vector(1536) for semantic retrieval ("find entries similar to this deal")
- `is_superseded`: older entries are flagged, not deleted
- Key entry types by agent — see migration file for full list

#### `document_chunk_embeddings`
Separated from `document_chunks` for index/storage independence.
- IVFFlat index with 200 lists — primary RAG retrieval index

#### `market_benchmarks`
Curated reference data for proforma assumption inference.
- Updated by Quore team from CBRE, CoStar, and internal deal history

#### `agent_signals`
Lightweight cross-agent event bus.
- Agent 1 → Agent 2: `proforma_completed` (trigger capital matching)
- Agent 4 → Agent 3: `vendor_flagged` (surface in bid comparison)
- Agent 5 → all: `term_risk_high` (alert deal team)

#### `audit_log`
Immutable append-only log. No UPDATE or DELETE permitted (DB rule enforced).
Required for fiduciary-grade accountability.

#### `notification_queue`
User-facing notifications for job completion, approvals required, risk flags.

---

## Key Views

| View | Purpose |
|------|---------|
| `v_deal_dashboard` | Active deals with latest proforma KPIs — primary deal list query |
| `v_pending_approvals` | All capital outreach items awaiting user approval |
| `v_knowledge_summary` | Platform knowledge base stats by agent and category |

---

## Design decisions

**Why JSONB for `inputs` and `outputs` on proforma_versions?**
Proforma inputs vary significantly by deal type (ground-up vs. value-add vs. acquisition
have different required fields). JSONB avoids a 60-column table with mostly NULL columns.
The denormalized KPI scalar columns exist alongside JSONB outputs for fast SQL filtering.

**Why separate `document_chunk_embeddings` from `document_chunks`?**
Embeddings can be regenerated (different models, re-indexing) without losing chunk content.
The vector index needs independent tuning parameters. Large volume warrants separate storage.

**Why `agent_signals` instead of Redis pub/sub?**
For the initial build, a DB-backed signal table is simpler to operate, inspect, and debug.
If signal volume grows past ~10k/day, migrate to Redis Streams — the interface stays the same.

**Why `audit_log` with a DB rule instead of application-level enforcement?**
Application code can be bypassed. The DB rule cannot. Institutional clients need provable
immutability for fiduciary accountability, not just a convention in the codebase.
