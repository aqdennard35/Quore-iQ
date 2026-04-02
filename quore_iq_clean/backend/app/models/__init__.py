"""
app/models/__init__.py
All ORM models. Grouped by schema pass for clarity.
Import individual models from here — never from sub-files directly —
so Alembic can discover them all in one import.
"""

# Pass 1 — Core entities
from app.models.organization import Organization
from app.models.user import User
from app.models.deal import Deal
from app.models.property import Property
from app.models.document import Document, DocumentChunk

# Pass 2 — Agent job layer
from app.models.agent_job import AgentJob
from app.models.proforma import ProformaVersion, DebtScenario
from app.models.capital_partner import CapitalPartner
from app.models.capital_outreach import CapitalOutreach
from app.models.project_schedule import ProjectSchedule
from app.models.bid_package import BidPackage
from app.models.vendor import VendorProfile, DealVendor
from app.models.term_sheet import TermSheetAnalysis

# Pass 3 — Shared intelligence
from app.models.knowledge import KnowledgeEntry
from app.models.signals import AgentSignal
from app.models.audit import AuditLog
from app.models.notification import NotificationQueue

__all__ = [
    "Organization", "User", "Deal", "Property", "Document", "DocumentChunk",
    "AgentJob", "ProformaVersion", "DebtScenario", "CapitalPartner",
    "CapitalOutreach", "ProjectSchedule", "BidPackage", "VendorProfile",
    "DealVendor", "TermSheetAnalysis", "KnowledgeEntry", "AgentSignal",
    "AuditLog", "NotificationQueue",
]
