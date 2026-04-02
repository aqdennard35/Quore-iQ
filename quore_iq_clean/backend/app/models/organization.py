"""
app/models/organization.py
"""
from typing import TYPE_CHECKING
from sqlalchemy import String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.core.database import Base

if TYPE_CHECKING:
    from app.models.user import User
    from app.models.deal import Deal


class Organization(Base):
    __tablename__ = "organizations"

    name: Mapped[str] = mapped_column(String, nullable=False)
    slug: Mapped[str] = mapped_column(String, unique=True, nullable=False)
    plan_tier: Mapped[str] = mapped_column(String, default="pro", nullable=False)
    settings: Mapped[dict] = mapped_column(JSONB, default=dict, nullable=False)
    updated_at: Mapped[str] = mapped_column(nullable=True)

    users: Mapped[list["User"]] = relationship("User", back_populates="organization")
    deals: Mapped[list["Deal"]] = relationship("Deal", back_populates="organization")
