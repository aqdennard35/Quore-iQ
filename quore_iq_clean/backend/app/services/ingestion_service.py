"""
app/services/ingestion_service.py

Document ingestion pipeline service.
Called by the ingest_document_task Celery task.

Pipeline:
  S3 download → parse (PDF/Excel/Word) → chunk → embed → store

Chunking strategy:
  - Chunk size: 800 tokens
  - Overlap: 100 tokens
  - Preserve table structure in metadata
  - Preserve page numbers for citation
"""
import io
import uuid
from typing import Any

import boto3
import structlog
import tiktoken
from openai import AsyncOpenAI
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings

logger = structlog.get_logger(__name__)

CHUNK_SIZE_TOKENS = 800
CHUNK_OVERLAP_TOKENS = 100
EMBED_BATCH_SIZE = 20          # embed N chunks per API call


class IngestionService:
    def __init__(self, db: AsyncSession):
        self.db = db
        self._openai = AsyncOpenAI(api_key=settings.OPENAI_API_KEY)
        self._encoder = tiktoken.encoding_for_model("text-embedding-3-small")
        self._s3 = boto3.client(
            "s3",
            aws_access_key_id=settings.AWS_ACCESS_KEY_ID,
            aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
            region_name=settings.AWS_REGION,
        )

    # ── Status updates ────────────────────────────────────────────────────────
    async def update_status(
        self,
        document_id: uuid.UUID,
        status: str,
        page_count: int | None = None,
        error: str | None = None,
    ) -> None:
        from app.models.document import Document
        values: dict[str, Any] = {"parse_status": status}
        if page_count is not None:
            values["page_count"] = page_count
        if error:
            values["parse_error"] = error

        await self.db.execute(
            update(Document).where(Document.id == document_id).values(**values)
        )
        await self.db.flush()

    # ── Step 1: Parse ─────────────────────────────────────────────────────────
    async def parse_document(
        self, document_id: uuid.UUID
    ) -> tuple[list[dict], int]:
        """
        Download file from S3 and extract text.
        Returns (text_chunks_with_metadata, page_count).

        text_chunks shape:
            [{ text: str, page_number: int, section: str | None,
               is_table: bool, table_data: list | None }]
        """
        from sqlalchemy import select
        from app.models.document import Document

        result = await self.db.execute(select(Document).where(Document.id == document_id))
        doc = result.scalar_one()

        # Download from S3
        s3_obj = self._s3.get_object(Bucket=doc.s3_bucket, Key=doc.s3_key)
        file_bytes = s3_obj["Body"].read()

        if doc.mime_type == "application/pdf":
            return self._parse_pdf(file_bytes)
        elif doc.mime_type in (
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "application/vnd.ms-excel",
        ):
            return self._parse_excel(file_bytes)
        elif doc.mime_type == "text/csv":
            return self._parse_csv(file_bytes)
        else:
            return self._parse_text(file_bytes)

    def _parse_pdf(self, file_bytes: bytes) -> tuple[list[dict], int]:
        import pdfplumber
        chunks = []
        with pdfplumber.open(io.BytesIO(file_bytes)) as pdf:
            page_count = len(pdf.pages)
            for page_num, page in enumerate(pdf.pages, 1):
                # Extract tables first (preserve structure)
                tables = page.extract_tables()
                for table in tables:
                    if table:
                        table_text = self._table_to_text(table)
                        chunks.append({
                            "text": table_text,
                            "page_number": page_num,
                            "is_table": True,
                            "table_data": table,
                            "section": None,
                        })

                # Extract remaining text (excluding table bounding boxes)
                text = page.extract_text(layout=True) or ""
                if text.strip():
                    chunks.append({
                        "text": text,
                        "page_number": page_num,
                        "is_table": False,
                        "table_data": None,
                        "section": None,
                    })
        return chunks, page_count

    def _parse_excel(self, file_bytes: bytes) -> tuple[list[dict], int]:
        import openpyxl
        wb = openpyxl.load_workbook(io.BytesIO(file_bytes), data_only=True)
        chunks = []
        for sheet_num, sheet_name in enumerate(wb.sheetnames, 1):
            ws = wb[sheet_name]
            rows = []
            for row in ws.iter_rows(values_only=True):
                if any(cell is not None for cell in row):
                    rows.append([str(c) if c is not None else "" for c in row])
            if rows:
                table_text = self._table_to_text(rows)
                chunks.append({
                    "text": f"Sheet: {sheet_name}\n\n{table_text}",
                    "page_number": sheet_num,
                    "is_table": True,
                    "table_data": rows,
                    "section": sheet_name,
                })
        return chunks, len(wb.sheetnames)

    def _parse_csv(self, file_bytes: bytes) -> tuple[list[dict], int]:
        import csv
        text = file_bytes.decode("utf-8", errors="replace")
        reader = csv.reader(io.StringIO(text))
        rows = [row for row in reader if any(c.strip() for c in row)]
        table_text = self._table_to_text(rows)
        return [{"text": table_text, "page_number": 1, "is_table": True, "table_data": rows, "section": None}], 1

    def _parse_text(self, file_bytes: bytes) -> tuple[list[dict], int]:
        text = file_bytes.decode("utf-8", errors="replace")
        return [{"text": text, "page_number": 1, "is_table": False, "table_data": None, "section": None}], 1

    @staticmethod
    def _table_to_text(rows: list) -> str:
        """Convert a 2D list to a readable text representation."""
        if not rows:
            return ""
        lines = []
        for row in rows:
            lines.append(" | ".join(str(cell) for cell in row))
        return "\n".join(lines)

    # ── Step 2: Chunk ─────────────────────────────────────────────────────────
    async def split_into_chunks(
        self, text_items: list[dict]
    ) -> list[dict]:
        """
        Split text items into token-bounded chunks with overlap.
        Tables are kept as single chunks (not split) to preserve structure.
        Returns list of chunk dicts ready for embedding.
        """
        chunks = []
        chunk_index = 0

        for item in text_items:
            if item["is_table"]:
                # Tables are atomic — don't split them
                chunks.append({
                    "chunk_index": chunk_index,
                    "content": item["text"],
                    "token_count": len(self._encoder.encode(item["text"])),
                    "metadata": {
                        "page_number": item["page_number"],
                        "section": item.get("section"),
                        "is_table": True,
                    },
                })
                chunk_index += 1
            else:
                # Split prose into overlapping windows
                tokens = self._encoder.encode(item["text"])
                start = 0
                while start < len(tokens):
                    end = start + CHUNK_SIZE_TOKENS
                    chunk_tokens = tokens[start:end]
                    chunk_text = self._encoder.decode(chunk_tokens)

                    chunks.append({
                        "chunk_index": chunk_index,
                        "content": chunk_text,
                        "token_count": len(chunk_tokens),
                        "metadata": {
                            "page_number": item["page_number"],
                            "section": item.get("section"),
                            "is_table": False,
                        },
                    })
                    chunk_index += 1
                    start += CHUNK_SIZE_TOKENS - CHUNK_OVERLAP_TOKENS

        return chunks

    # ── Step 3: Embed + Store ─────────────────────────────────────────────────
    async def embed_and_store_chunks(
        self, document_id: uuid.UUID, chunks: list[dict]
    ) -> None:
        """
        Generate embeddings in batches and persist DocumentChunk + embedding records.
        """
        from app.models.document import DocumentChunk
        from app.models.embeddings import DocumentChunkEmbedding

        # Store all chunk records first
        chunk_objs = []
        for chunk_data in chunks:
            chunk = DocumentChunk(
                document_id=document_id,
                chunk_index=chunk_data["chunk_index"],
                content=chunk_data["content"],
                token_count=chunk_data["token_count"],
                metadata=chunk_data["metadata"],
            )
            self.db.add(chunk)
            chunk_objs.append((chunk, chunk_data["content"]))

        await self.db.flush()  # get all chunk IDs

        # Embed in batches
        for i in range(0, len(chunk_objs), EMBED_BATCH_SIZE):
            batch = chunk_objs[i : i + EMBED_BATCH_SIZE]
            texts = [text for _, text in batch]

            response = await self._openai.embeddings.create(
                model=settings.EMBEDDING_MODEL,
                input=texts,
            )

            for (chunk_obj, _), embedding_data in zip(batch, response.data):
                emb = DocumentChunkEmbedding(
                    chunk_id=chunk_obj.id,
                    embedding=embedding_data.embedding,
                    model=settings.EMBEDDING_MODEL,
                )
                self.db.add(emb)

            await self.db.flush()
            logger.debug("embedded_batch", batch_start=i, batch_size=len(batch))
