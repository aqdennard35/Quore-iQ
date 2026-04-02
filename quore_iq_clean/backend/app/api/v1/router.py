"""Quore iQ — API v1 Router"""
from fastapi import APIRouter
from app.api.v1.endpoints import auth, deals, documents, agents, proforma, capital, construction, vendors, termsheets, notifications

api_router = APIRouter()
api_router.include_router(auth.router,          prefix="/auth",          tags=["auth"])
api_router.include_router(deals.router,         prefix="/deals",         tags=["deals"])
api_router.include_router(documents.router,     prefix="/documents",     tags=["documents"])
api_router.include_router(agents.router,        prefix="/agents",        tags=["agents"])
api_router.include_router(proforma.router,      prefix="/proforma",      tags=["proforma"])
api_router.include_router(capital.router,       prefix="/capital",       tags=["capital"])
api_router.include_router(construction.router,  prefix="/construction",  tags=["construction"])
api_router.include_router(vendors.router,       prefix="/vendors",       tags=["vendors"])
api_router.include_router(termsheets.router,    prefix="/termsheets",    tags=["termsheets"])
api_router.include_router(notifications.router, prefix="/notifications", tags=["notifications"])
