"""
app/services/job_service.py
Manages AgentJob lifecycle state transitions.
"""
import uuid
from datetime import datetime, timezone
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.agent_job import AgentJob


class JobService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def mark_running(self, job_id: uuid.UUID) -> None:
        await self.db.execute(
            update(AgentJob).where(AgentJob.id == job_id).values(
                status="running",
                started_at=datetime.now(timezone.utc),
            )
        )
        await self.db.flush()

    async def mark_completed(
        self,
        job_id: uuid.UUID,
        output_payload: dict,
        duration_ms: int,
        tokens_used: int,
    ) -> None:
        await self.db.execute(
            update(AgentJob).where(AgentJob.id == job_id).values(
                status="completed",
                output_payload=output_payload,
                duration_ms=duration_ms,
                llm_tokens_used=tokens_used,
                completed_at=datetime.now(timezone.utc),
                progress_pct=100,
            )
        )
        await self.db.flush()

    async def mark_failed(
        self, job_id: uuid.UUID, error: str, duration_ms: int = 0
    ) -> None:
        await self.db.execute(
            update(AgentJob).where(AgentJob.id == job_id).values(
                status="failed",
                error_message=error,
                duration_ms=duration_ms,
                completed_at=datetime.now(timezone.utc),
            )
        )
        await self.db.flush()

    async def update_progress(
        self, job_id: uuid.UUID, pct: int, msg: str
    ) -> None:
        await self.db.execute(
            update(AgentJob).where(AgentJob.id == job_id).values(
                progress_pct=pct, progress_msg=msg
            )
        )
        await self.db.flush()
