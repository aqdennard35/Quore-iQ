"""notifications endpoints — full implementation in Phase 2+"""
from fastapi import APIRouter
router = APIRouter()

@router.get("/")
async def list():
    return {"message": "notifications endpoint"}
