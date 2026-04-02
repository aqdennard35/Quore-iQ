"""
app/workers/tasks.py

Two core Celery tasks:

1. ingest_document_task  — document ingestion pipeline
   Triggered on every document upload. Pipeline:
   pending → parsing → chunking → embedding → ready

2. run_agent_task  — agent execution wrapper
   Triggered when an API endpoint queues an agent job.
   Runs the appropriate agent class and updates job status.
"""
import asyncio
import uuid
from typing import TYPE_CHECKING

import structlog
from celery import Task

from app.workers.celery_app import celery_app

logger = structlog.get_logger(__name__)


# ── Helper: run async code inside Celery (sync) task ─────────────────────────
def run_async(coro):
    """Run an async coroutine from within a synchronous Celery task."""
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


# =============================================================================
# Task 1: Document Ingestion Pipeline
# =============================================================================
@celery_app.task(
    name="app.workers.tasks.ingest_document_task",
    bind=True,
    max_retries=3,
    default_retry_delay=30,
)
def ingest_document_task(self: Task, document_id: str) -> dict:
    """
    Full document ingestion pipeline:
      1. Download raw file from S3
      2. Parse text content (PDF/Excel/Word/CSV)
      3. Split into chunks (512-1024 tokens)
      4. Generate embeddings for each chunk
      5. Store chunks + embeddings
      6. Mark document as 'ready'

    On failure: marks document as 'failed', stores error message.
    """
    return run_async(_ingest_document(document_id, task=self))


async def _ingest_document(document_id: str, task: Task) -> dict:
    """Async implementation of the ingestion pipeline."""
    from sqlalchemy.ext.asyncio import AsyncSession
    from app.core.database import AsyncSessionLocal
    from app.services.ingestion_service import IngestionService

    doc_uuid = uuid.UUID(document_id)

    async with AsyncSessionLocal() as db:
        svc = IngestionService(db)
        try:
            await svc.update_status(doc_uuid, "parsing")
            logger.info("ingestion_started", document_id=document_id)

            # Parse
            text_chunks, page_count = await svc.parse_document(doc_uuid)
            await svc.update_status(doc_uuid, "chunking", page_count=page_count)
            logger.info("parsed", document_id=document_id, chunks=len(text_chunks))

            # Chunk
            chunks = await svc.split_into_chunks(text_chunks)
            await svc.update_status(doc_uuid, "embedding")

            # Embed + store (batched to avoid rate limits)
            await svc.embed_and_store_chunks(doc_uuid, chunks)

            await svc.update_status(doc_uuid, "ready")
            await db.commit()

            logger.info("ingestion_complete", document_id=document_id, chunk_count=len(chunks))
            return {"document_id": document_id, "chunk_count": len(chunks), "status": "ready"}

        except Exception as exc:
            logger.exception("ingestion_failed", document_id=document_id, error=str(exc))
            await svc.update_status(doc_uuid, "failed", error=str(exc))
            await db.commit()
            # Retry up to max_retries
            raise task.retry(exc=exc) from exc


# =============================================================================
# Task 2: Agent Runner
# =============================================================================
@celery_app.task(
    name="app.workers.tasks.run_agent_task",
    bind=True,
    max_retries=1,
    default_retry_delay=60,
)
def run_agent_task(self: Task, job_id: str) -> dict:
    """
    Generic agent runner. Loads the AgentJob from DB, determines the agent type,
    instantiates the correct agent class, and calls execute().

    The job record contains all inputs — this task is purely an execution wrapper.
    """
    return run_async(_run_agent(job_id, celery_task_id=self.request.id))


async def _run_agent(job_id: str, celery_task_id: str) -> dict:
    from sqlalchemy import select, update
    from app.core.database import AsyncSessionLocal
    from app.models.agent_job import AgentJob

    job_uuid = uuid.UUID(job_id)

    async with AsyncSessionLocal() as db:
        # Load job record
        result = await db.execute(select(AgentJob).where(AgentJob.id == job_uuid))
        job = result.scalar_one_or_none()
        if not job:
            raise ValueError(f"AgentJob {job_id} not found")

        # Store Celery task ID for external status polling
        await db.execute(
            update(AgentJob)
            .where(AgentJob.id == job_uuid)
            .values(celery_task_id=celery_task_id)
        )
        await db.commit()

        # Instantiate the correct agent
        agent = _resolve_agent(
            agent_type=job.agent_type,
            db=db,
            job_id=job_uuid,
            org_id=job.triggered_by,   # we'll look up org_id from user in agent
            user_id=job.triggered_by,
        )

        # Execute
        output = await agent.execute(job.input_payload)
        return output


def _resolve_agent(agent_type: str, db, job_id, org_id, user_id):
    """Map agent_type string to agent class."""
    from app.agents.agent1.proforma_agent import ProformaAgent
    from app.agents.agent2.capital_scout import CapitalScoutAgent
    from app.agents.agent3.construction_agent import ConstructionAgent
    from app.agents.agent4.vendor_agent import VendorAgent
    from app.agents.agent5.termsheet_agent import TermSheetAgent

    agents = {
        "agent1": ProformaAgent,
        "agent2": CapitalScoutAgent,
        "agent3": ConstructionAgent,
        "agent4": VendorAgent,
        "agent5": TermSheetAgent,
    }
    cls = agents.get(agent_type)
    if not cls:
        raise ValueError(f"Unknown agent type: {agent_type}")

    return cls(db=db, job_id=job_id, org_id=org_id, user_id=user_id)
