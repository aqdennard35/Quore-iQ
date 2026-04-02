"""
app/workers/tasks_agent2.py — Agent 2 Celery tasks (Session 2 — full implementation)
"""
from __future__ import annotations
import asyncio
import structlog

logger = structlog.get_logger(__name__)


# ── Weekly scrape ─────────────────────────────────────────────────────────────

from celery import shared_task

@shared_task(name="app.workers.tasks_agent2.scrape_capital_partners_task",
             bind=True, max_retries=2, default_retry_delay=300)
def scrape_capital_partners_task(self, source_types=None, force_refresh=False):
    async def _run():
        from app.core.database import AsyncSessionLocal
        from app.core.config import settings
        from app.agents.agent2.scraper import ScrapingOrchestrator
        from anthropic import AsyncAnthropic
        from openai import AsyncOpenAI
        import json

        claude = AsyncAnthropic(api_key=settings.ANTHROPIC_API_KEY)
        oai    = AsyncOpenAI(api_key=settings.OPENAI_API_KEY)

        async def llm_fn(prompt, purpose="scrape"):
            r = await claude.messages.create(model=settings.LLM_MODEL_PRIMARY, max_tokens=2000,
                system="Extract structured data. Return only valid JSON.",
                messages=[{"role":"user","content":prompt}])
            t = r.content[0].text.strip()
            try: return json.loads(t)
            except: return json.loads(t.removeprefix("```json").removesuffix("```").strip())

        async def embed_fn(text):
            r = await oai.embeddings.create(model=settings.EMBEDDING_MODEL, input=text[:8000])
            return r.data[0].embedding

        async with AsyncSessionLocal() as db:
            orch = ScrapingOrchestrator(db=db, llm_fn=llm_fn, embed_fn=embed_fn,
                                        firecrawl_api_key=getattr(settings,"FIRECRAWL_API_KEY",None))
            try:
                summary = await orch.run(source_types=source_types, force_refresh=force_refresh)
                await db.commit()
                logger.info("weekly_scrape_complete", **summary)
                return summary
            except Exception as e:
                await db.rollback(); raise self.retry(exc=e)

    return asyncio.get_event_loop().run_until_complete(_run())


# ── Reply polling (every 6 hours) ────────────────────────────────────────────

@shared_task(name="app.workers.tasks_agent2.poll_outreach_replies_task",
             bind=True, max_retries=3, default_retry_delay=60)
def poll_outreach_replies_task(self):
    async def _run():
        from app.core.database import AsyncSessionLocal
        from app.core.config import settings
        from app.agents.agent2.outreach_service import get_nylas_service
        from app.agents.agent2.reply_intelligence import ReplyIntelligenceEngine
        from sqlalchemy import text
        from anthropic import AsyncAnthropic
        from openai import AsyncOpenAI
        import json, uuid

        claude = AsyncAnthropic(api_key=settings.ANTHROPIC_API_KEY)
        oai    = AsyncOpenAI(api_key=settings.OPENAI_API_KEY)

        async def llm_fn(prompt, purpose="reply"):
            r = await claude.messages.create(model=settings.LLM_MODEL_PRIMARY, max_tokens=1000,
                system="You are analyzing CRE partner emails. Return only valid JSON.",
                messages=[{"role":"user","content":prompt}])
            t = r.content[0].text.strip()
            try: return json.loads(t)
            except: return json.loads(t.removeprefix("```json").removesuffix("```").strip())

        async def embed_fn(text):
            r = await oai.embeddings.create(model=settings.EMBEDDING_MODEL, input=text[:8000])
            return r.data[0].embedding

        nylas = get_nylas_service()
        checked = replied = 0

        async with AsyncSessionLocal() as db:
            # Pull all open sent threads
            result = await db.execute(text("""
                SELECT
                    co.id, co.nylas_thread_id, co.nylas_message_id,
                    co.contact_email, co.deal_id,
                    co.draft_subject, co.match_score,
                    cp.company_name AS partner_name,
                    cp.partner_type,
                    d.asset_class, d.city, d.state,
                    aj.triggered_by
                FROM capital_outreach co
                JOIN capital_partners cp ON cp.id = co.partner_id
                LEFT JOIN deals d ON d.id = co.deal_id
                LEFT JOIN agent_jobs aj ON aj.deal_id = co.deal_id
                    AND aj.agent_type = 'agent2' AND aj.status = 'completed'
                WHERE co.status = 'sent'
                  AND co.replied_at IS NULL
                  AND co.nylas_thread_id IS NOT NULL
                  AND co.sent_at > NOW() - INTERVAL '90 days'
                ORDER BY co.sent_at DESC
                LIMIT 50
            """))
            threads = result.fetchall()

            if not threads:
                logger.info("no_open_threads")
                await nylas.close()
                return {"checked": 0, "replied": 0}

            # Get the org_id for this platform instance
            org_result = await db.execute(
                text("SELECT id FROM organizations WHERE name = 'Quore Advisors' LIMIT 1"))
            org_row = org_result.fetchone()
            org_id = uuid.UUID(str(org_row.id)) if org_row else uuid.uuid4()

            engine = ReplyIntelligenceEngine(
                db=db, llm_fn=llm_fn, embed_fn=embed_fn, org_id=org_id)

            for t in threads:
                checked += 1
                try:
                    reply = await nylas.check_for_reply(
                        thread_id=t.nylas_thread_id,
                        sent_message_id=t.nylas_message_id or "",
                    )
                    if not reply:
                        continue

                    # New reply found — process it
                    geography = f"{t.city}, {t.state}" if t.city and t.state else (t.state or "")
                    deal_context = {
                        "deal_id": str(t.deal_id) if t.deal_id else None,
                        "partner_name": t.partner_name,
                        "partner_type": t.partner_type,
                        "asset_class": t.asset_class or "",
                        "geography": geography,
                        "draft_subject": t.draft_subject or "",
                        "match_score": float(t.match_score or 0),
                        "triggered_by": str(t.triggered_by) if t.triggered_by else None,
                    }
                    await engine.process_reply(
                        outreach_id=str(t.id),
                        reply_message=reply,
                        deal_context=deal_context,
                    )
                    replied += 1

                except Exception as e:
                    logger.warning("reply_poll_error",
                                   outreach_id=str(t.id),
                                   partner=t.partner_name,
                                   error=str(e))

            await db.commit()

        await nylas.close()
        logger.info("reply_poll_complete", checked=checked, replied=replied)
        return {"checked": checked, "replied": replied}

    return asyncio.get_event_loop().run_until_complete(_run())


# ── Single send task (queued after approval) ──────────────────────────────────

@shared_task(name="app.workers.tasks_agent2.send_outreach_task",
             bind=True, max_retries=3, default_retry_delay=120)
def send_outreach_task(self, outreach_id: str):
    """Send a single approved outreach. Retries up to 3× on Nylas failure."""
    async def _run():
        from app.core.database import AsyncSessionLocal
        from app.agents.agent2.outreach_sender import OutreachSender
        async with AsyncSessionLocal() as db:
            sender = OutreachSender(db=db)
            result = await sender.send(outreach_id)
            if result["status"] not in ("sent", "already_sent"):
                raise Exception(result.get("error", "Send failed"))
            await db.commit()
            return result
    try:
        return asyncio.get_event_loop().run_until_complete(_run())
    except Exception as e:
        raise self.retry(exc=e)
