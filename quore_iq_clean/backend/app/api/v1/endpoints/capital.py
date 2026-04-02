"""
app/api/v1/endpoints/capital.py — Agent 2 API endpoints (Session 2 — full implementation)
Approve now triggers immediate Nylas send via OutreachSender.
"""
from __future__ import annotations
import uuid, json
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.database import get_db
from app.core.security import get_current_user, require_role

router = APIRouter(prefix="/capital", tags=["capital"])

class MatchTriggerRequest(BaseModel):
    deal_id: str
    proforma_version_id: str | None = None
    partner_types: list[str] = Field(default_factory=lambda: ["bank","debt_fund","equity_fund","cdfi"])
    max_results: int = Field(default=10, ge=1, le=50)
    min_score: float = Field(default=30.0, ge=0.0, le=100.0)
    need_debt: bool = True
    need_equity: bool = False

class ApproveRequest(BaseModel):
    notes: str | None = None

class RejectRequest(BaseModel):
    reason: str = Field(min_length=5)

class ManualPartnerRequest(BaseModel):
    company_name: str = Field(min_length=2)
    website: str | None = None
    partner_type: str = "other"
    is_debt: bool = False
    is_equity: bool = False
    product_types: list[str] = Field(default_factory=list)
    geographies: list[str] = Field(default_factory=list)
    min_deal_size: float | None = None
    max_deal_size: float | None = None
    min_ltc: float | None = None
    max_ltc: float | None = None
    min_interest_rate: float | None = None
    max_interest_rate: float | None = None
    contact_name: str | None = None
    contact_email: str | None = None
    contact_phone: str | None = None
    notes: str | None = None
    profile_summary: str = Field(min_length=10)

class ScrapeRequest(BaseModel):
    source_types: list[str] | None = None
    force_refresh: bool = False

# ── Match trigger ─────────────────────────────────────────────────────────────
@router.post("/match", status_code=status.HTTP_202_ACCEPTED)
async def trigger_capital_match(body: MatchTriggerRequest,
                                current_user: dict = Depends(get_current_user),
                                db: AsyncSession = Depends(get_db)):
    from app.workers.tasks import run_agent_task
    job_id = uuid.uuid4()
    payload = {"mode":"match","deal_id":body.deal_id,"proforma_version_id":body.proforma_version_id,
               "partner_types":body.partner_types,"max_results":body.max_results,
               "min_score":body.min_score,"need_debt":body.need_debt,"need_equity":body.need_equity}
    await db.execute(text("""
        INSERT INTO agent_jobs (id,deal_id,triggered_by,agent_type,status,input_payload,created_at,updated_at)
        VALUES (:id,:deal_id,:user_id,'agent2','queued',:payload::jsonb,NOW(),NOW())
    """), {"id":str(job_id),"deal_id":body.deal_id,"user_id":current_user["user_id"],
           "payload":json.dumps(payload)})
    await db.commit()
    run_agent_task.apply_async(kwargs={"job_id":str(job_id),"agent_type":"agent2"},queue="agents")
    return {"job_id":str(job_id),"status":"queued"}

# ── Get match results ─────────────────────────────────────────────────────────
@router.get("/matches/{deal_id}")
async def get_capital_matches(deal_id: str, current_user: dict = Depends(get_current_user),
                               db: AsyncSession = Depends(get_db)):
    result = await db.execute(text("""
        SELECT co.id,co.match_score,co.match_rationale,co.draft_subject,co.draft_body,
               co.contact_name,co.contact_email,co.status,co.approval_status,
               co.sent_at,co.replied_at,co.reply_sentiment,co.response_summary,
               co.approved_at,co.rejected_at,co.rejection_reason,
               cp.company_name AS partner_name,cp.partner_type,cp.is_debt,cp.is_equity,
               cp.product_types,cp.geographies,cp.website,cp.min_interest_rate,
               cp.max_interest_rate,cp.max_ltc
        FROM capital_outreach co JOIN capital_partners cp ON cp.id=co.partner_id
        WHERE co.deal_id=:deal_id ORDER BY co.match_score DESC
    """), {"deal_id":deal_id})
    rows = result.fetchall()
    return {"deal_id":deal_id,"total":len(rows),"matches":[dict(r._mapping) for r in rows]}

# ── Outreach queue ────────────────────────────────────────────────────────────
@router.get("/outreach")
async def list_outreach_queue(approval_status: str | None = Query(default="pending"),
                               deal_id: str | None = Query(default=None),
                               current_user: dict = Depends(get_current_user),
                               db: AsyncSession = Depends(get_db)):
    params: dict = {}; where = ["1=1"]
    if approval_status: where.append("co.approval_status=:approval_status"); params["approval_status"]=approval_status
    if deal_id: where.append("co.deal_id=:deal_id"); params["deal_id"]=deal_id
    result = await db.execute(text(f"""
        SELECT co.id,co.deal_id,co.match_score,co.draft_subject,co.draft_body,
               co.contact_name,co.contact_email,co.status,co.approval_status,co.created_at,
               cp.company_name AS partner_name,cp.partner_type
        FROM capital_outreach co JOIN capital_partners cp ON cp.id=co.partner_id
        WHERE {' AND '.join(where)} ORDER BY co.match_score DESC
    """), params)
    rows = result.fetchall()
    return {"total":len(rows),"outreach":[dict(r._mapping) for r in rows]}

# ── Approve + send ────────────────────────────────────────────────────────────
@router.post("/outreach/{outreach_id}/approve")
async def approve_outreach(outreach_id: str, body: ApproveRequest,
                            current_user: dict = Depends(require_role(["admin","principal"])),
                            db: AsyncSession = Depends(get_db)):
    # 1. Check current state
    r = await db.execute(
        text("SELECT approval_status, status FROM capital_outreach WHERE id=:id"),
        {"id":outreach_id})
    row = r.fetchone()
    if not row: raise HTTPException(404, "Outreach record not found.")
    if row.approval_status == "approved":
        raise HTTPException(409, "Already approved.")

    # 2. Mark approved in DB
    await db.execute(text("""
        UPDATE capital_outreach
        SET approval_status='approved', status='approved',
            approved_by=:user_id, approved_at=NOW(), updated_at=NOW()
        WHERE id=:id
    """), {"id":outreach_id,"user_id":current_user["user_id"]})
    await db.commit()

    # 3. Send immediately via OutreachSender
    from app.agents.agent2.outreach_sender import OutreachSender
    sender = OutreachSender(db=db)
    send_result = await sender.send(outreach_id)
    await db.commit()

    return {
        "outreach_id": outreach_id,
        "approval_status": "approved",
        "send_status": send_result["status"],
        "message_id": send_result.get("message_id"),
        "thread_id": send_result.get("thread_id"),
        "sent_at": send_result.get("sent_at"),
        "error": send_result.get("error"),
    }

# ── Reject ────────────────────────────────────────────────────────────────────
@router.post("/outreach/{outreach_id}/reject")
async def reject_outreach(outreach_id: str, body: RejectRequest,
                           current_user: dict = Depends(require_role(["admin","principal"])),
                           db: AsyncSession = Depends(get_db)):
    await db.execute(text("""
        UPDATE capital_outreach
        SET approval_status='rejected', status='rejected',
            rejected_by=:user_id, rejected_at=NOW(),
            rejection_reason=:reason, updated_at=NOW()
        WHERE id=:id
    """), {"id":outreach_id,"user_id":current_user["user_id"],"reason":body.reason})
    await db.commit()
    return {"outreach_id":outreach_id,"status":"rejected"}

# ── Browse partners ───────────────────────────────────────────────────────────
@router.get("/partners")
async def list_capital_partners(
    partner_type: str | None = Query(default=None),
    is_debt: bool | None = Query(default=None),
    is_equity: bool | None = Query(default=None),
    state: str | None = Query(default=None),
    product_type: str | None = Query(default=None),
    search: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)):
    params: dict = {"limit":limit,"offset":offset}; where = ["is_active=TRUE"]
    if partner_type: where.append("partner_type=:partner_type"); params["partner_type"]=partner_type
    if is_debt is not None: where.append("is_debt=:is_debt"); params["is_debt"]=is_debt
    if is_equity is not None: where.append("is_equity=:is_equity"); params["is_equity"]=is_equity
    if state: where.append("(:state=ANY(geographies) OR 'nationwide'=ANY(geographies))"); params["state"]=state.upper()
    if product_type: where.append(":product_type=ANY(product_types)"); params["product_type"]=product_type
    if search: where.append("(company_name ILIKE :search OR notes ILIKE :search)"); params["search"]=f"%{search}%"
    result = await db.execute(text(f"""
        SELECT id,company_name,website,partner_type,is_debt,is_equity,product_types,geographies,
               min_deal_size,max_deal_size,min_interest_rate,max_interest_rate,max_ltc,
               contact_name,contact_email,notes,profile_summary,last_scraped_at,is_verified
        FROM capital_partners WHERE {' AND '.join(where)} ORDER BY company_name LIMIT :limit OFFSET :offset
    """), params)
    rows = result.fetchall()
    count = (await db.execute(
        text(f"SELECT COUNT(*) FROM capital_partners WHERE {' AND '.join(where)}"),
        {k:v for k,v in params.items() if k not in ("limit","offset")})).scalar()
    return {"total":count,"limit":limit,"offset":offset,"partners":[dict(r._mapping) for r in rows]}

# ── Get single outreach (for review UI) ──────────────────────────────────────
@router.get("/outreach/{outreach_id}")
async def get_outreach_detail(outreach_id: str,
                               current_user: dict = Depends(get_current_user),
                               db: AsyncSession = Depends(get_db)):
    result = await db.execute(text("""
        SELECT co.*, cp.company_name AS partner_name, cp.partner_type,
               cp.website, cp.product_types, cp.geographies
        FROM capital_outreach co JOIN capital_partners cp ON cp.id=co.partner_id
        WHERE co.id=:id
    """), {"id":outreach_id})
    row = result.fetchone()
    if not row: raise HTTPException(404, "Not found.")
    return dict(row._mapping)

# ── Add manual partner ────────────────────────────────────────────────────────
@router.post("/partners", status_code=status.HTTP_201_CREATED)
async def add_manual_partner(body: ManualPartnerRequest,
                              current_user: dict = Depends(require_role(["admin","principal"])),
                              db: AsyncSession = Depends(get_db)):
    from openai import AsyncOpenAI
    from app.core.config import settings
    oai = AsyncOpenAI(api_key=settings.OPENAI_API_KEY)
    emb = (await oai.embeddings.create(model=settings.EMBEDDING_MODEL,
        input=f"{body.company_name} {body.partner_type} {' '.join(body.product_types)} "
              f"{' '.join(body.geographies)} {body.profile_summary}")).data[0].embedding
    pid = str(uuid.uuid4())
    await db.execute(text("""
        INSERT INTO capital_partners (id,company_name,website,partner_type,is_debt,is_equity,
        product_types,geographies,min_deal_size,max_deal_size,min_ltc,max_ltc,
        min_interest_rate,max_interest_rate,contact_name,contact_email,contact_phone,
        notes,profile_summary,profile_embedding,scrape_source,is_verified,is_active,created_at,updated_at)
        VALUES (:id,:cn,:w,:pt,:id_,:ie,:pts,:gs,:mns,:mxs,:mnl,:mxl,:mnr,:mxr,
                :cname,:cemail,:cphone,:notes,:ps,:emb::vector,'manual',TRUE,TRUE,NOW(),NOW())
    """), {"id":pid,"cn":body.company_name,"w":body.website,"pt":body.partner_type,
           "id_":body.is_debt,"ie":body.is_equity,
           "pts":f"{{{','.join(body.product_types)}}}","gs":f"{{{','.join(body.geographies)}}}",
           "mns":body.min_deal_size,"mxs":body.max_deal_size,"mnl":body.min_ltc,"mxl":body.max_ltc,
           "mnr":body.min_interest_rate,"mxr":body.max_interest_rate,
           "cname":body.contact_name,"cemail":body.contact_email,"cphone":body.contact_phone,
           "notes":body.notes,"ps":body.profile_summary,"emb":str(emb)})
    await db.commit()
    return {"partner_id":pid,"company_name":body.company_name,"status":"created"}

# ── Manual scrape trigger (admin only) ───────────────────────────────────────
@router.post("/scrape", status_code=status.HTTP_202_ACCEPTED)
async def trigger_scrape(body: ScrapeRequest,
                          current_user: dict = Depends(require_role(["admin"])),
                          db: AsyncSession = Depends(get_db)):
    from app.workers.tasks_agent2 import scrape_capital_partners_task
    task = scrape_capital_partners_task.apply_async(
        kwargs={"source_types":body.source_types,"force_refresh":body.force_refresh},
        queue="agents")
    return {"task_id":task.id,"status":"queued"}

# ── Reply stats for a deal ────────────────────────────────────────────────────
@router.get("/outreach-stats/{deal_id}")
async def get_outreach_stats(deal_id: str, current_user: dict = Depends(get_current_user),
                              db: AsyncSession = Depends(get_db)):
    result = await db.execute(text("""
        SELECT
            COUNT(*) FILTER (WHERE status='draft' AND approval_status='pending')   AS pending,
            COUNT(*) FILTER (WHERE status='approved')                              AS approved,
            COUNT(*) FILTER (WHERE status='sent')                                  AS sent,
            COUNT(*) FILTER (WHERE status='replied')                               AS replied,
            COUNT(*) FILTER (WHERE reply_sentiment='interested')                   AS interested,
            COUNT(*) FILTER (WHERE reply_sentiment='more_info_requested')          AS more_info,
            COUNT(*) FILTER (WHERE reply_sentiment IN ('passed','not_interested')) AS declined,
            COUNT(*)                                                                AS total
        FROM capital_outreach WHERE deal_id=:deal_id
    """), {"deal_id":deal_id})
    row = result.fetchone()
    return dict(row._mapping) if row else {}
