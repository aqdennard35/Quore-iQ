"""Document upload and retrieval endpoints"""
import uuid
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession
from pydantic import BaseModel
from app.db.session import get_db
from app.models.models import Document
from app.services.document.ingestion import DocumentService

router = APIRouter()
_svc = DocumentService()

class DocumentOut(BaseModel):
    id: str
    filename: str
    doc_type: str
    mime_type: str
    parse_status: str
    file_size_bytes: int | None
    class Config: from_attributes = True

@router.post("/upload", response_model=DocumentOut, status_code=201)
async def upload_document(
    deal_id: uuid.UUID = Form(...),
    doc_type: str = Form(...),
    agent_type: str | None = Form(default=None),
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
):
    file_bytes = await file.read()
    doc = await _svc.upload(
        db=db,
        file_bytes=file_bytes,
        filename=file.filename,
        mime_type=file.content_type,
        deal_id=deal_id,
        uploaded_by=uuid.uuid4(),  # replace with current user from JWT
        doc_type=doc_type,
        agent_type=agent_type,
    )
    return doc

@router.get("/{doc_id}", response_model=DocumentOut)
async def get_document(doc_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    doc = await db.get(Document, doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    return doc

@router.get("/{doc_id}/download-url")
async def get_download_url(doc_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    doc = await db.get(Document, doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    url = _svc.get_presigned_url(doc.s3_key)
    return {"url": url, "expires_in": 3600}
