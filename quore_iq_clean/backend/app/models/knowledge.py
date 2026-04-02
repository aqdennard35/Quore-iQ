"""app/models/knowledge.py"""
import uuid
from sqlalchemy import Boolean, ForeignKey, Numeric, String, Text, ARRAY
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import Mapped, mapped_column
try:
    from pgvector.sqlalchemy import Vector
except ImportError:
    Vector = None
from app.core.database import Base


class KnowledgeEntry(Base):
    __tablename__ = "knowledge_entries"
    org_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False)
    source_agent: Mapped[str] = mapped_column(String, nullable=False)
    entry_type: Mapped[str] = mapped_column(String, nullable=False)
    deal_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("deals.id", ondelete="SET NULL"))
    job_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("agent_jobs.id", ondelete="SET NULL"))
    asset_class: Mapped[str | None] = mapped_column(String)
    geography: Mapped[str | None] = mapped_column(String)
    deal_type: Mapped[str | None] = mapped_column(String)
    tags: Mapped[list] = mapped_column(ARRAY(String), default=list)
    data: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    embedding: Mapped[list | None] = mapped_column(Vector(1536) if Vector else JSONB)
    confidence_score: Mapped[float] = mapped_column(Numeric(5, 4), default=1.0)
    is_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    is_superseded: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_at: Mapped[str] = mapped_column(nullable=True)
