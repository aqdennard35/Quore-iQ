"""app/models/deal.py"""
import uuid
from typing import TYPE_CHECKING
from sqlalchemy import Date, ForeignKey, Numeric, String, Text, ARRAY
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.core.database import Base

if TYPE_CHECKING:
    from app.models.organization import Organization


class Deal(Base):
    __tablename__ = "deals"

    org_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False)
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    name: Mapped[str] = mapped_column(String, nullable=False)
    status: Mapped[str] = mapped_column(String, default="active", nullable=False)
    deal_type: Mapped[str] = mapped_column(String, nullable=False)
    asset_class: Mapped[str] = mapped_column(String, nullable=False)
    city: Mapped[str | None] = mapped_column(String)
    state: Mapped[str | None] = mapped_column(String(2))
    total_project_cost: Mapped[float | None] = mapped_column(Numeric(18, 2))
    target_close_date: Mapped[str | None] = mapped_column(Date)
    notes: Mapped[str | None] = mapped_column(Text)
    tags: Mapped[list] = mapped_column(ARRAY(String), default=list)
    updated_at: Mapped[str] = mapped_column(nullable=True)

    organization: Mapped["Organization"] = relationship("Organization", back_populates="deals")
    documents: Mapped[list["Document"]] = relationship("Document", back_populates="deal")
    agent_jobs: Mapped[list["AgentJob"]] = relationship("AgentJob", back_populates="deal")
    proforma_versions: Mapped[list["ProformaVersion"]] = relationship("ProformaVersion", back_populates="deal")


"""app/models/property.py"""
# (separate file in real project — combined here for brevity)

"""app/models/document.py"""
import uuid
from sqlalchemy import BigInteger, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.core.database import Base


class Document(Base):
    __tablename__ = "documents"

    deal_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("deals.id", ondelete="CASCADE"), nullable=False)
    uploaded_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    agent_type: Mapped[str | None] = mapped_column(String)
    doc_type: Mapped[str] = mapped_column(String, nullable=False)
    filename: Mapped[str] = mapped_column(String, nullable=False)
    s3_key: Mapped[str] = mapped_column(String, unique=True, nullable=False)
    s3_bucket: Mapped[str] = mapped_column(String, default="quore-iq-documents", nullable=False)
    mime_type: Mapped[str] = mapped_column(String, nullable=False)
    file_size_bytes: Mapped[int | None] = mapped_column(BigInteger)
    parse_status: Mapped[str] = mapped_column(String, default="pending", nullable=False)
    parse_error: Mapped[str | None] = mapped_column(Text)
    page_count: Mapped[int | None] = mapped_column(Integer)
    updated_at: Mapped[str] = mapped_column(nullable=True)

    deal: Mapped["Deal"] = relationship("Deal", back_populates="documents")
    chunks: Mapped[list["DocumentChunk"]] = relationship("DocumentChunk", back_populates="document", cascade="all, delete-orphan")


class DocumentChunk(Base):
    __tablename__ = "document_chunks"

    document_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False)
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    token_count: Mapped[int | None] = mapped_column(Integer)
    metadata: Mapped[dict] = mapped_column(JSONB, default=dict)

    document: Mapped["Document"] = relationship("Document", back_populates="chunks")


"""app/models/agent_job.py"""
import uuid
from datetime import datetime
from sqlalchemy import DateTime, ForeignKey, Integer, SmallInteger, String, Text
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.core.database import Base


class AgentJob(Base):
    __tablename__ = "agent_jobs"

    deal_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("deals.id", ondelete="SET NULL"))
    triggered_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    agent_type: Mapped[str] = mapped_column(String, nullable=False)
    status: Mapped[str] = mapped_column(String, default="queued", nullable=False)
    celery_task_id: Mapped[str | None] = mapped_column(String, unique=True)
    input_payload: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    output_payload: Mapped[dict | None] = mapped_column(JSONB)
    progress_pct: Mapped[int] = mapped_column(SmallInteger, default=0)
    progress_msg: Mapped[str | None] = mapped_column(Text)
    error_message: Mapped[str | None] = mapped_column(Text)
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    llm_tokens_used: Mapped[int | None] = mapped_column(Integer)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    deal: Mapped["Deal"] = relationship("Deal", back_populates="agent_jobs")


"""app/models/proforma.py"""
import uuid
from sqlalchemy import Boolean, ForeignKey, Integer, Numeric, SmallInteger, String, Text
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.core.database import Base


class ProformaVersion(Base):
    __tablename__ = "proforma_versions"

    deal_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("deals.id", ondelete="CASCADE"), nullable=False)
    job_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("agent_jobs.id", ondelete="SET NULL"))
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    version_label: Mapped[str | None] = mapped_column(String)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    inputs: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    outputs: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    total_project_cost: Mapped[float | None] = mapped_column(Numeric(18, 2))
    total_equity_required: Mapped[float | None] = mapped_column(Numeric(18, 2))
    noi_year1: Mapped[float | None] = mapped_column(Numeric(14, 2))
    noi_stabilized: Mapped[float | None] = mapped_column(Numeric(14, 2))
    cap_rate_going_in: Mapped[float | None] = mapped_column(Numeric(7, 4))
    cap_rate_exit: Mapped[float | None] = mapped_column(Numeric(7, 4))
    yield_on_cost: Mapped[float | None] = mapped_column(Numeric(7, 4))
    unlevered_irr: Mapped[float | None] = mapped_column(Numeric(7, 4))
    levered_irr: Mapped[float | None] = mapped_column(Numeric(7, 4))
    equity_multiple: Mapped[float | None] = mapped_column(Numeric(7, 3))
    cash_on_cash_yr1: Mapped[float | None] = mapped_column(Numeric(7, 4))
    dscr_yr1: Mapped[float | None] = mapped_column(Numeric(7, 3))
    hold_period_years: Mapped[int | None] = mapped_column(SmallInteger)

    deal: Mapped["Deal"] = relationship("Deal", back_populates="proforma_versions")
    debt_scenarios: Mapped[list["DebtScenario"]] = relationship("DebtScenario", back_populates="proforma", cascade="all, delete-orphan")


class DebtScenario(Base):
    __tablename__ = "debt_scenarios"

    proforma_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("proforma_versions.id", ondelete="CASCADE"), nullable=False)
    label: Mapped[str] = mapped_column(String, nullable=False)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    loan_amount: Mapped[float | None] = mapped_column(Numeric(18, 2))
    ltc_pct: Mapped[float | None] = mapped_column(Numeric(7, 4))
    ltv_pct: Mapped[float | None] = mapped_column(Numeric(7, 4))
    interest_rate: Mapped[float | None] = mapped_column(Numeric(7, 4))
    rate_type: Mapped[str] = mapped_column(String, default="fixed")
    amort_type: Mapped[str] = mapped_column(String, default="amortizing")
    amort_years: Mapped[int | None] = mapped_column(SmallInteger)
    io_period_months: Mapped[int] = mapped_column(SmallInteger, default=0)
    loan_term_months: Mapped[int | None] = mapped_column(SmallInteger)
    origination_fee_pct: Mapped[float | None] = mapped_column(Numeric(7, 4))
    dscr_yr1: Mapped[float | None] = mapped_column(Numeric(7, 3))
    dscr_stabilized: Mapped[float | None] = mapped_column(Numeric(7, 3))
    levered_irr: Mapped[float | None] = mapped_column(Numeric(7, 4))
    equity_required: Mapped[float | None] = mapped_column(Numeric(18, 2))
    annual_debt_service: Mapped[float | None] = mapped_column(Numeric(14, 2))

    proforma: Mapped["ProformaVersion"] = relationship("ProformaVersion", back_populates="debt_scenarios")
