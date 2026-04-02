"""
app/workers/celery_beat_schedule.py

Celery Beat schedule for all periodic tasks.
Add this to celery_app.py beat_schedule.
"""
from celery.schedules import crontab

BEAT_SCHEDULE = {
    # ── Agent 2: Weekly capital partner scrape ────────────────────────────────
    # Runs every Sunday at 2:00 AM UTC
    "scrape-capital-partners-weekly": {
        "task": "app.workers.tasks_agent2.scrape_capital_partners_task",
        "schedule": crontab(hour=2, minute=0, day_of_week="sunday"),
        "args": [],
        "kwargs": {"source_types": None, "force_refresh": False},
        "options": {"queue": "agents"},
    },

    # ── Agent 2: Outreach reply polling (every 6 hours) ───────────────────────
    "poll-outreach-replies-6h": {
        "task": "app.workers.tasks_agent2.poll_outreach_replies_task",
        "schedule": crontab(minute=0, hour="*/6"),
        "options": {"queue": "agents"},
    },
}
