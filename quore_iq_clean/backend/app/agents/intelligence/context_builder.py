"""
app/agents/intelligence/context_builder.py

Context Builder
===============
Assembles a structured, ranked context package for each agent at the
start of every job. Replaces ad-hoc retrieval calls scattered through
agent code with a single, typed context object.

Each agent type has a defined context strategy:
  - Which document types to retrieve
  - Which knowledge entry types to query
  - Whether to pull market benchmarks
  - Whether to pull prior job outputs for the same deal
  - How many chunks / entries to retrieve

The assembled ContextPackage is passed into the agent's LLM calls,
ensuring every LLM prompt has the right prior knowledge attached.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any

import structlog
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

logger = structlog.get_logger(__name__)


@dataclass
class ContextPackage:
    """
    The assembled context for one agent job.
    Passed into LLM prompts via format_for_prompt().
    """
    # Document chunks from vector search
    document_chunks: list[dict] = field(default_factory=list)

    # Knowledge entries from prior agent runs
    knowledge_entries: list[dict] = field(default_factory=list)

    # Market benchmarks (structured, not embedded)
    market_benchmarks: dict[str, Any] = field(default_factory=dict)

    # Prior job outputs for this deal (summary only)
    prior_outputs: list[dict] = field(default_factory=list)

    # Metadata
    total_tokens_estimate: int = 0
    retrieval_notes: list[str] = field(default_factory=list)

    def format_for_prompt(self) -> str:
        """Render the context package as a prompt-ready string block."""
        parts = []

        if self.market_benchmarks:
            parts.append("=== MARKET BENCHMARKS ===")
            for k, v in self.market_benchmarks.items():
                parts.append(f"  {k}: {v}")

        if self.prior_outputs:
            parts.append("\n=== PRIOR JOB OUTPUTS FOR THIS DEAL ===")
            for p in self.prior_outputs:
                parts.append(f"  [{p.get('agent_type','?')} — {p.get('completed_at','?')}]")
                parts.append(f"  {p.get('summary', '')}")

        if self.knowledge_entries:
            parts.append("\n=== RELEVANT KNOWLEDGE FROM PRIOR DEALS ===")
            for e in self.knowledge_entries:
                parts.append(f"  [{e.get('entry_type','?')} | {e.get('geography','?')} | {e.get('asset_class','?')}]")
                parts.append(f"  {e.get('summary','')}")

        if self.document_chunks:
            parts.append("\n=== RELEVANT DOCUMENT EXCERPTS ===")
            for i, chunk in enumerate(self.document_chunks, 1):
                meta = chunk.get("metadata", {})
                parts.append(f"  [{i}] {meta.get('filename','?')} p.{meta.get('page_number','?')}")
                parts.append(f"  {chunk.get('content','')[:500]}")

        if not parts:
            return "No prior context available for this job."

        return "\n".join(parts)

    def is_empty(self) -> bool:
        return (
            not self.document_chunks and
            not self.knowledge_entries and
            not self.market_benchmarks and
            not self.prior_outputs
        )


# ─────────────────────────────────────────────────────────────────────────────
# Context strategies per agent
# ─────────────────────────────────────────────────────────────────────────────

CONTEXT_STRATEGIES = {
    "agent1": {
        "doc_types": ["proforma", "market_report", "appraisal"],
        "knowledge_types": ["market_assumption", "proforma_outcome"],
        "use_benchmarks": True,
        "pull_prior_outputs": True,
        "prior_output_agents": ["agent1"],
        "chunk_count": 6,
        "knowledge_count": 5,
    },
    "agent2": {
        "doc_types": ["proforma", "market_report"],
        "knowledge_types": ["lender_behavior", "equity_preference", "market_assumption"],
        "use_benchmarks": False,
        "pull_prior_outputs": True,
        "prior_output_agents": ["agent1", "agent2"],
        "chunk_count": 4,
        "knowledge_count": 8,
    },
    "agent3": {
        "doc_types": ["bid", "construction_contract", "permit", "survey"],
        "knowledge_types": ["cost_benchmark", "schedule_benchmark", "gc_performance"],
        "use_benchmarks": True,
        "pull_prior_outputs": True,
        "prior_output_agents": ["agent1", "agent3"],
        "chunk_count": 10,   # bids are document-heavy
        "knowledge_count": 6,
    },
    "agent4": {
        "doc_types": ["insurance", "incorporation", "tax_return"],
        "knowledge_types": ["vendor_intelligence"],
        "use_benchmarks": False,
        "pull_prior_outputs": False,
        "prior_output_agents": [],
        "chunk_count": 8,
        "knowledge_count": 4,
    },
    "agent5": {
        "doc_types": ["term_sheet", "loi", "lease"],
        "knowledge_types": ["market_term", "liability_pattern"],
        "use_benchmarks": False,
        "pull_prior_outputs": True,
        "prior_output_agents": ["agent1", "agent5"],
        "chunk_count": 12,   # term sheets need dense coverage
        "knowledge_count": 8,
    },
}


# ─────────────────────────────────────────────────────────────────────────────
# Context Builder
# ─────────────────────────────────────────────────────────────────────────────

class ContextBuilder:
    """
    Builds a ContextPackage for one agent job.

    Usage (inside BaseAgent._run):
        ctx = await ContextBuilder(self.db, self.org_id).build(
            agent_type="agent1",
            query="multifamily ground-up Charlotte NC",
            deal_id=deal_id,
            embed_fn=self._embed,
        )
        # Then inject into LLM prompts:
        context_str = ctx.format_for_prompt()
    """

    def __init__(self, db: AsyncSession, org_id: uuid.UUID):
        self.db = db
        self.org_id = org_id

    async def build(
        self,
        agent_type: str,
        query: str,
        deal_id: uuid.UUID | None = None,
        inputs: dict | None = None,
        embed_fn=None,
    ) -> ContextPackage:
        strategy = CONTEXT_STRATEGIES.get(agent_type, {})
        pkg = ContextPackage()

        if not strategy:
            pkg.retrieval_notes.append(f"No context strategy for agent type '{agent_type}'.")
            return pkg

        # Build query embedding
        embedding = await embed_fn(query) if embed_fn else None

        # 1. Document chunks (vector search)
        if embedding and deal_id:
            chunks = await self._retrieve_chunks(
                embedding=embedding,
                deal_id=deal_id,
                doc_types=strategy.get("doc_types", []),
                top_k=strategy.get("chunk_count", 6),
            )
            pkg.document_chunks = chunks
            if chunks:
                pkg.retrieval_notes.append(f"Retrieved {len(chunks)} document chunks.")

        # 2. Knowledge entries (cross-agent memory)
        if embedding:
            asset_class = (inputs or {}).get("product_type") or (inputs or {}).get("asset_class")
            geography = (inputs or {}).get("state") or (inputs or {}).get("city")
            entries = await self._retrieve_knowledge(
                embedding=embedding,
                knowledge_types=strategy.get("knowledge_types", []),
                asset_class=asset_class,
                geography=geography,
                top_k=strategy.get("knowledge_count", 5),
            )
            pkg.knowledge_entries = entries
            if entries:
                pkg.retrieval_notes.append(f"Retrieved {len(entries)} knowledge entries.")

        # 3. Market benchmarks (structured lookup)
        if strategy.get("use_benchmarks") and inputs:
            benchmarks = await self._fetch_benchmarks(inputs)
            pkg.market_benchmarks = benchmarks
            if benchmarks:
                pkg.retrieval_notes.append(f"Loaded {len(benchmarks)} market benchmarks.")

        # 4. Prior job outputs for this deal
        if strategy.get("pull_prior_outputs") and deal_id:
            prior = await self._fetch_prior_outputs(
                deal_id=deal_id,
                agent_types=strategy.get("prior_output_agents", []),
            )
            pkg.prior_outputs = prior
            if prior:
                pkg.retrieval_notes.append(f"Found {len(prior)} prior job outputs for this deal.")

        pkg.total_tokens_estimate = self._estimate_tokens(pkg)
        log = logger.bind(agent=agent_type, deal_id=str(deal_id) if deal_id else None)
        log.info("context_built",
                 chunks=len(pkg.document_chunks),
                 knowledge=len(pkg.knowledge_entries),
                 benchmarks=len(pkg.market_benchmarks),
                 prior=len(pkg.prior_outputs),
                 token_estimate=pkg.total_tokens_estimate)
        return pkg

    # ── Retrieval helpers ─────────────────────────────────────────────────────

    async def _retrieve_chunks(
        self,
        embedding: list[float],
        deal_id: uuid.UUID,
        doc_types: list[str],
        top_k: int,
    ) -> list[dict]:
        doc_type_filter = ""
        params: dict = {"org_id": str(self.org_id), "deal_id": str(deal_id),
                        "embedding": str(embedding), "top_k": top_k}

        if doc_types:
            placeholders = ", ".join(f":dt{i}" for i in range(len(doc_types)))
            doc_type_filter = f"AND d.doc_type IN ({placeholders})"
            for i, dt in enumerate(doc_types):
                params[f"dt{i}"] = dt

        sql = f"""
            SELECT dc.content, dc.metadata, d.filename, d.doc_type,
                   1 - (dce.embedding <=> :embedding::vector) AS similarity
            FROM document_chunk_embeddings dce
            JOIN document_chunks dc ON dc.id = dce.chunk_id
            JOIN documents d ON d.id = dc.document_id
            WHERE d.deal_id = :deal_id {doc_type_filter}
            ORDER BY dce.embedding <=> :embedding::vector
            LIMIT :top_k
        """
        try:
            result = await self.db.execute(text(sql), params)
            return [
                {
                    "content": r.content,
                    "metadata": {**(r.metadata or {}), "filename": r.filename, "doc_type": r.doc_type},
                    "similarity": float(r.similarity),
                }
                for r in result.fetchall()
            ]
        except Exception as e:
            logger.warning("chunk_retrieval_failed", error=str(e))
            return []

    async def _retrieve_knowledge(
        self,
        embedding: list[float],
        knowledge_types: list[str],
        asset_class: str | None,
        geography: str | None,
        top_k: int,
    ) -> list[dict]:
        filters = ["org_id = :org_id", "is_superseded = FALSE"]
        params: dict = {"org_id": str(self.org_id), "embedding": str(embedding), "top_k": top_k}

        if knowledge_types:
            placeholders = ", ".join(f":kt{i}" for i in range(len(knowledge_types)))
            filters.append(f"entry_type IN ({placeholders})")
            for i, kt in enumerate(knowledge_types):
                params[f"kt{i}"] = kt
        if asset_class:
            filters.append("(asset_class = :asset_class OR asset_class IS NULL)")
            params["asset_class"] = asset_class
        if geography:
            filters.append("(geography = :geography OR geography IS NULL)")
            params["geography"] = geography

        where = "WHERE " + " AND ".join(filters)
        sql = f"""
            SELECT data, summary, entry_type, asset_class, geography, confidence_score,
                   1 - (embedding <=> :embedding::vector) AS similarity
            FROM knowledge_entries {where}
            ORDER BY embedding <=> :embedding::vector
            LIMIT :top_k
        """
        try:
            result = await self.db.execute(text(sql), params)
            return [
                {
                    "data": r.data, "summary": r.summary, "entry_type": r.entry_type,
                    "asset_class": r.asset_class, "geography": r.geography,
                    "confidence_score": float(r.confidence_score or 1.0),
                    "similarity": float(r.similarity),
                }
                for r in result.fetchall()
            ]
        except Exception as e:
            logger.warning("knowledge_retrieval_failed", error=str(e))
            return []

    async def _fetch_benchmarks(self, inputs: dict) -> dict:
        """Pull current market benchmarks for this asset class + state."""
        asset_class = inputs.get("product_type") or inputs.get("asset_class")
        state = inputs.get("state")
        if not asset_class or not state:
            return {}
        try:
            sql = text("""
                SELECT * FROM market_benchmarks
                WHERE asset_class = :asset_class AND state = :state AND is_current = TRUE
                ORDER BY effective_date DESC LIMIT 1
            """)
            result = await self.db.execute(sql, {"asset_class": asset_class, "state": state})
            row = result.fetchone()
            if not row:
                return {}
            return {k: v for k, v in row._mapping.items() if v is not None}
        except Exception as e:
            logger.warning("benchmark_fetch_failed", error=str(e))
            return {}

    async def _fetch_prior_outputs(
        self, deal_id: uuid.UUID, agent_types: list[str]
    ) -> list[dict]:
        """Pull completed job output summaries for this deal."""
        if not agent_types:
            return []
        try:
            placeholders = ", ".join(f":at{i}" for i in range(len(agent_types)))
            params: dict = {"deal_id": str(deal_id)}
            for i, at in enumerate(agent_types):
                params[f"at{i}"] = at
            sql = text(f"""
                SELECT agent_type, completed_at,
                       output_payload->>'summary' AS summary
                FROM agent_jobs
                WHERE deal_id = :deal_id
                  AND agent_type IN ({placeholders})
                  AND status = 'completed'
                ORDER BY completed_at DESC
                LIMIT 5
            """)
            result = await self.db.execute(sql, params)
            return [
                {"agent_type": r.agent_type,
                 "completed_at": str(r.completed_at),
                 "summary": r.summary or "(no summary)"}
                for r in result.fetchall()
            ]
        except Exception as e:
            logger.warning("prior_output_fetch_failed", error=str(e))
            return []

    @staticmethod
    def _estimate_tokens(pkg: ContextPackage) -> int:
        """Rough token estimate: ~0.75 tokens per character."""
        total_chars = (
            sum(len(c.get("content", "")) for c in pkg.document_chunks) +
            sum(len(e.get("summary", "")) for e in pkg.knowledge_entries) +
            sum(len(str(v)) for v in pkg.market_benchmarks.values()) +
            sum(len(p.get("summary", "")) for p in pkg.prior_outputs)
        )
        return int(total_chars * 0.75)
