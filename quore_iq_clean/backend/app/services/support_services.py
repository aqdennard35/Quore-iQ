"""
app/services/knowledge_service.py
Read/write to the shared knowledge_entries table.
"""
import uuid
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession


class KnowledgeService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def retrieve(
        self,
        org_id: uuid.UUID,
        embedding: list[float],
        entry_type: str | None = None,
        asset_class: str | None = None,
        geography: str | None = None,
        top_k: int = 5,
    ) -> list[dict]:
        filters = ["org_id = :org_id", "is_superseded = FALSE"]
        params: dict = {"org_id": str(org_id), "embedding": str(embedding), "top_k": top_k}
        if entry_type:
            filters.append("entry_type = :entry_type")
            params["entry_type"] = entry_type
        if asset_class:
            filters.append("asset_class = :asset_class")
            params["asset_class"] = asset_class
        if geography:
            filters.append("geography = :geography")
            params["geography"] = geography

        where = "WHERE " + " AND ".join(filters)
        sql = f"""
            SELECT data, summary, entry_type, asset_class, geography,
                   1 - (embedding <=> :embedding::vector) AS similarity
            FROM knowledge_entries
            {where}
            ORDER BY embedding <=> :embedding::vector
            LIMIT :top_k
        """
        result = await self.db.execute(text(sql), params)
        return [
            {"data": r.data, "summary": r.summary, "entry_type": r.entry_type,
             "asset_class": r.asset_class, "geography": r.geography, "similarity": float(r.similarity)}
            for r in result.fetchall()
        ]

    async def write(
        self,
        org_id: uuid.UUID,
        source_agent: str,
        entry_type: str,
        data: dict,
        summary: str,
        embedding: list[float],
        asset_class: str | None = None,
        geography: str | None = None,
        deal_id: uuid.UUID | None = None,
        job_id: uuid.UUID | None = None,
        confidence_score: float = 1.0,
    ) -> None:
        from app.models.knowledge import KnowledgeEntry
        entry = KnowledgeEntry(
            org_id=org_id,
            source_agent=source_agent,
            entry_type=entry_type,
            asset_class=asset_class,
            geography=geography,
            deal_id=deal_id,
            job_id=job_id,
            data=data,
            summary=summary,
            embedding=embedding,
            confidence_score=confidence_score,
        )
        self.db.add(entry)
        await self.db.flush()


"""
app/services/signal_service.py
Cross-agent event bus — writes to agent_signals table.
"""


class SignalService:
    def __init__(self, db):
        self.db = db

    async def emit(
        self,
        org_id: uuid.UUID,
        from_agent: str,
        signal_type: str,
        payload: dict,
        to_agent: str | None = None,
        deal_id: uuid.UUID | None = None,
    ) -> None:
        from app.models.signals import AgentSignal
        signal = AgentSignal(
            org_id=org_id,
            deal_id=deal_id,
            from_agent=from_agent,
            to_agent=to_agent,
            signal_type=signal_type,
            payload=payload,
        )
        self.db.add(signal)
        await self.db.flush()


"""
app/services/audit_service.py
Writes to the immutable audit_log table.
"""


class AuditService:
    def __init__(self, db):
        self.db = db

    async def log(
        self,
        org_id: uuid.UUID,
        action: str,
        entity_type: str,
        agent_type: str | None = None,
        user_id: uuid.UUID | None = None,
        deal_id: uuid.UUID | None = None,
        entity_id: uuid.UUID | None = None,
        before_state: dict | None = None,
        after_state: dict | None = None,
    ) -> None:
        from app.models.audit import AuditLog
        entry = AuditLog(
            org_id=org_id,
            user_id=user_id,
            agent_type=agent_type,
            deal_id=deal_id,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            before_state=before_state,
            after_state=after_state,
        )
        self.db.add(entry)
        await self.db.flush()
