"""
app/workers/celery_app.py
Celery application configuration.
"""
from celery import Celery
from app.core.config import settings

celery_app = Celery(
    "quore_iq",
    broker=settings.CELERY_BROKER_URL,
    backend=settings.CELERY_RESULT_BACKEND,
    include=["app.workers.tasks"],
)

celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    task_track_started=True,
    task_acks_late=True,           # only ack after task completes (prevents loss on worker crash)
    worker_prefetch_multiplier=1,  # one task at a time per worker (agents are heavy)
    task_routes={
        "app.workers.tasks.ingest_document_task": {"queue": "ingestion"},
        "app.workers.tasks.run_agent_task": {"queue": "agents"},
    },
    task_time_limit=1800,          # 30 min hard limit
    task_soft_time_limit=1500,     # 25 min soft limit (raises SoftTimeLimitExceeded)
)
