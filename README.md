# Quore iQ — Backend Platform

Autonomous AI agent platform for CRE advisory. Five specialized agents sharing
a common infrastructure spine.

## Quick start (Docker)

```bash
# 1. Clone and configure
cp .env.example .env
# Fill in ANTHROPIC_API_KEY, OPENAI_API_KEY, AWS credentials in .env

# 2. Start the full stack
docker-compose up -d

# 3. Run database migrations
docker-compose exec api psql $DATABASE_URL -f migrations/001_pass1_core_entities.sql
docker-compose exec api psql $DATABASE_URL -f migrations/002_pass2_agent_job_layer.sql
docker-compose exec api psql $DATABASE_URL -f migrations/003_pass3_shared_intelligence.sql

# 4. Verify
curl http://localhost:8000/health
# {"status": "ok", "db": true}
```

## Services

| Service | URL | Purpose |
|---------|-----|---------|
| API | http://localhost:8000 | FastAPI backend |
| API Docs | http://localhost:8000/api/docs | Swagger UI (dev only) |
| Flower | http://localhost:5555 | Celery task monitor |
| PostgreSQL | localhost:5432 | Database (quore / password) |
| Redis | localhost:6379 | Broker + cache |

## Project structure

```
app/
├── main.py                    # FastAPI app factory
├── core/
│   ├── config.py              # Typed settings (Pydantic)
│   ├── database.py            # Async SQLAlchemy engine + session
│   └── security.py            # JWT auth + role gates
├── api/v1/endpoints/
│   ├── agents.py              # Trigger all 5 agents
│   ├── documents.py           # Upload + ingestion status
│   ├── deals.py               # Deal CRUD
│   └── ...
├── agents/
│   ├── base/agent.py          # Abstract base — all agents inherit this
│   ├── agent1/proforma_agent.py   # CRE Proforma Engine (implemented)
│   ├── agent2/capital_scout.py    # Capital Markets Scout (stub)
│   ├── agent3/construction_agent.py  # Construction PM + Bid Leveling (stub)
│   ├── agent4/vendor_agent.py     # Vendor Verification (stub)
│   └── agent5/termsheet_agent.py  # Term Sheet Analyzer (stub)
├── models/                    # SQLAlchemy ORM models
├── services/
│   ├── ingestion_service.py   # PDF/Excel parse → chunk → embed
│   ├── job_service.py         # AgentJob state machine
│   ├── vector_service.py      # pgvector similarity search
│   └── support_services.py    # Knowledge, Signal, Audit services
└── workers/
    ├── celery_app.py          # Celery config
    └── tasks.py               # ingest_document_task + run_agent_task
```

## Agent trigger API

```bash
# Trigger Agent 1 (Proforma)
curl -X POST http://localhost:8000/api/v1/agents/proforma \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "deal_id": "...",
    "deal_type": "ground_up",
    "product_type": "multifamily",
    "city": "Charlotte",
    "state": "NC",
    "lot_size_sf": 87120,
    "building_size_sf": 210000,
    "units": 250,
    "land_cost": 4500000,
    "hold_period_years": 5
  }'
# Returns: { "job_id": "...", "status": "queued" }

# Poll job status
curl http://localhost:8000/api/v1/jobs/{job_id} \
  -H "Authorization: Bearer $TOKEN"

# Upload a document (GC bid, proforma, term sheet)
curl -X POST http://localhost:8000/api/v1/documents/upload \
  -H "Authorization: Bearer $TOKEN" \
  -F "file=@bid.pdf" \
  -F "deal_id=..." \
  -F "doc_type=bid" \
  -F "agent_type=agent3"
```

## Environment variables

See `.env.example` for the full list. Required to get started:
- `APP_SECRET_KEY` — random 32+ char string
- `ANTHROPIC_API_KEY` — Claude API key
- `OPENAI_API_KEY` — for text-embedding-3-small
- `AWS_ACCESS_KEY_ID` + `AWS_SECRET_ACCESS_KEY` — S3 document storage
- `DATABASE_URL` — auto-set by docker-compose for local dev

## Next steps

1. Run migrations against a fresh DB
2. Create an organization + admin user via the auth endpoint
3. Trigger Agent 1 with a sample deal — verify job completes and ProformaVersion is created
4. Implement `app/agents/agent1/financial_model.py` (Option B — financial model spec)
5. Build out Agents 2-5 from their stubs
