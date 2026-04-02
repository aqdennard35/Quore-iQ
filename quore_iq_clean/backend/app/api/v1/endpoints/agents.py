"""Agent job management — trigger runs, poll status, cancel"""
import uuid
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from pydantic import BaseModel
from typing import Optional
from app.db.session import get_db
from app.models.models import AgentJob

router = APIRouter()

AGENT_TASK_MAP = {
    "agent1": "app.tasks.agent_tasks.run_agent1_proforma",
    "agent2": "app.tasks.agent_tasks.run_agent2_capital",
    "agent3": "app.tasks.agent_tasks.run_agent3_construction",
    "agent4": "app.tasks.agent_tasks.run_agent4_vendor",
    "agent5": "app.tasks.agent_tasks.run_agent5_termsheet",
}

class TriggerJobRequest(BaseModel):
    deal_id: Optional[uuid.UUID] = None
    agent_type: str
    input_payload: dict = {}

class JobStatusOut(BaseModel):
    id: str
    agent_type: str
    status: str
    progress_pct: int
    progress_msg: Optional[str]
    output_payload: Optional[dict]
    error_message: Optional[str]
    class Config: from_attributes = True

@router.post("/trigger", response_model=JobStatusOut, status_code=202)
async def trigger_agent(payload: TriggerJobRequest, db: AsyncSession = Depends(get_db)):
    if payload.agent_type not in AGENT_TASK_MAP:
        raise HTTPException(400, f"Unknown agent_type: {payload.agent_type}")

    job = AgentJob(
        deal_id=payload.deal_id,
        triggered_by=uuid.uuid4(),  # replace with current user
        agent_type=payload.agent_type,
        input_payload=payload.input_payload,
        status="queued",
    )
    db.add(job)
    await db.flush()
    await db.refresh(job)

    # Dispatch to Celery
    from app.tasks.celery_app import celery_app
    task_name = AGENT_TASK_MAP[payload.agent_type]
    celery_app.send_task(task_name, args=[str(job.id)])

    return job

@router.get("/jobs/{job_id}", response_model=JobStatusOut)
async def get_job_status(job_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    job = await db.get(AgentJob, job_id)
    if not job:
        raise HTTPException(404, "Job not found")
    return job

@router.post("/jobs/{job_id}/cancel")
async def cancel_job(job_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    job = await db.get(AgentJob, job_id)
    if not job:
        raise HTTPException(404, "Job not found")
    if job.status not in ("queued", "running"):
        raise HTTPException(400, f"Cannot cancel job in status: {job.status}")
    if job.celery_task_id:
        from app.tasks.celery_app import celery_app
        celery_app.control.revoke(job.celery_task_id, terminate=True)
    job.status = "cancelled"
    await db.flush()
    return {"message": "Job cancelled"}
