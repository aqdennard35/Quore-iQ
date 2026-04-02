"""Deal CRUD endpoints"""
import uuid
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession
from pydantic import BaseModel
from typing import Optional, List
from app.db.session import get_db
from app.models.models import Deal

router = APIRouter()

class DealCreate(BaseModel):
    name: str
    deal_type: str
    asset_class: str
    city: Optional[str] = None
    state: Optional[str] = None
    total_project_cost: Optional[float] = None
    notes: Optional[str] = None
    tags: List[str] = []

class DealOut(BaseModel):
    id: str
    name: str
    status: str
    deal_type: str
    asset_class: str
    city: Optional[str]
    state: Optional[str]
    total_project_cost: Optional[float]
    class Config: from_attributes = True

@router.get("/", response_model=List[DealOut])
async def list_deals(
    status: Optional[str] = None,
    asset_class: Optional[str] = None,
    limit: int = Query(default=50, le=200),
    offset: int = 0,
    db: AsyncSession = Depends(get_db),
):
    q = select(Deal).order_by(Deal.created_at.desc()).limit(limit).offset(offset)
    if status:
        q = q.where(Deal.status == status)
    if asset_class:
        q = q.where(Deal.asset_class == asset_class)
    result = await db.execute(q)
    return result.scalars().all()

@router.post("/", response_model=DealOut, status_code=201)
async def create_deal(payload: DealCreate, db: AsyncSession = Depends(get_db)):
    # In production: get org_id and created_by from JWT
    deal = Deal(
        org_id=uuid.UUID("a0000000-0000-0000-0000-000000000001"),
        created_by=uuid.uuid4(),  # replace with current user
        **payload.model_dump(),
    )
    db.add(deal)
    await db.flush()
    await db.refresh(deal)
    return deal

@router.get("/{deal_id}", response_model=DealOut)
async def get_deal(deal_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    deal = await db.get(Deal, deal_id)
    if not deal:
        raise HTTPException(status_code=404, detail="Deal not found")
    return deal

@router.patch("/{deal_id}", response_model=DealOut)
async def update_deal(deal_id: uuid.UUID, payload: dict, db: AsyncSession = Depends(get_db)):
    deal = await db.get(Deal, deal_id)
    if not deal:
        raise HTTPException(status_code=404, detail="Deal not found")
    for k, v in payload.items():
        if hasattr(deal, k):
            setattr(deal, k, v)
    await db.flush()
    await db.refresh(deal)
    return deal
