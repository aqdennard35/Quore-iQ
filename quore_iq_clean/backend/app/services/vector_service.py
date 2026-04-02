"""
app/services/vector_service.py
Vector similarity search against document_chunk_embeddings.
"""
import uuid
from sqlalchemy.ext.asyncio import AsyncSession


class VectorService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def similarity_search(
        self,
        embedding: list[float],
        deal_id: uuid.UUID | None = None,
        doc_type: str | None = None,
        top_k: int = 8,
    ) -> list[dict]:
        """
        pgvector cosine similarity search against document_chunk_embeddings.
        Joins to document_chunks for content and documents for metadata.
        Filters by deal_id and doc_type when provided.
        """
        from sqlalchemy import text
        filters = []
        params: dict = {"embedding": str(embedding), "top_k": top_k}

        if deal_id:
            filters.append("d.deal_id = :deal_id")
            params["deal_id"] = str(deal_id)
        if doc_type:
            filters.append("d.doc_type = :doc_type")
            params["doc_type"] = doc_type

        where = ("WHERE " + " AND ".join(filters)) if filters else ""

        sql = f"""
            SELECT
                dc.content,
                dc.metadata,
                d.filename,
                d.doc_type,
                1 - (dce.embedding <=> :embedding::vector) AS similarity
            FROM document_chunk_embeddings dce
            JOIN document_chunks dc ON dc.id = dce.chunk_id
            JOIN documents d ON d.id = dc.document_id
            {where}
            ORDER BY dce.embedding <=> :embedding::vector
            LIMIT :top_k
        """
        result = await self.db.execute(text(sql), params)
        rows = result.fetchall()
        return [
            {
                "content": r.content,
                "metadata": {**(r.metadata or {}), "filename": r.filename, "doc_type": r.doc_type},
                "similarity": float(r.similarity),
            }
            for r in rows
        ]
