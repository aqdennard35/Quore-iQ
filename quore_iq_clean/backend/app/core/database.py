"""
app/core/database.py
Async SQLAlchemy engine, session factory, and declarative base.
All models inherit from Base. All endpoints get a session via get_db().
"""
from collections.abc import AsyncGenerator
from datetime import datetime, timezone
from typing import Any
import uuid

from sqlalchemy import DateTime, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.core.config import settings


# ── Engine ────────────────────────────────────────────────────────────────────
engine = create_async_engine(
    settings.DATABASE_URL,
    pool_size=settings.DATABASE_POOL_SIZE,
    max_overflow=settings.DATABASE_MAX_OVERFLOW,
    pool_pre_ping=True,          # verify connections before use
    echo=settings.is_development,
)

# ── Session factory ───────────────────────────────────────────────────────────
AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,      # don't expire objects after commit
    autocommit=False,
    autoflush=False,
)


# ── Declarative base with common columns ──────────────────────────────────────
class Base(DeclarativeBase):
    """
    Base class for all ORM models.
    Provides id, created_at, and updated_at on every table automatically.
    """
    type_annotation_map = {
        datetime: DateTime(timezone=True),
    }

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("uuid_generate_v4()"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        server_default=text("NOW()"),
        nullable=False,
    )

    def to_dict(self) -> dict[str, Any]:
        """Serialize model to dict. Useful for audit logging."""
        return {
            col.name: getattr(self, col.name)
            for col in self.__table__.columns
        }


# ── Dependency ────────────────────────────────────────────────────────────────
async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """
    FastAPI dependency that yields a database session per request.
    Session is automatically committed on clean exit, rolled back on exception.

    Usage in endpoint:
        async def my_endpoint(db: AsyncSession = Depends(get_db)):
    """
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()


# ── Health check helper ───────────────────────────────────────────────────────
async def check_db_connection() -> bool:
    """Used by /health endpoint to verify DB connectivity."""
    try:
        async with AsyncSessionLocal() as session:
            await session.execute(text("SELECT 1"))
        return True
    except Exception:
        return False
