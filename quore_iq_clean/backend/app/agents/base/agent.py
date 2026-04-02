"""
app/agents/base/agent.py  (v2 — Intelligence Layer integrated)
Full intelligence layer wired into every agent automatically.
"""
from __future__ import annotations
import abc
import json
import uuid
from typing import Any

import structlog
from anthropic import AsyncAnthropic
from openai import AsyncOpenAI
from sqlalchemy.ext.asyncio import AsyncSession
from tenacity import retry, stop_after_attempt, wait_exponential

from app.core.config import settings
from app.agents.intelligence.auditor import Auditor, PreFlightError, PostRunError
from app.agents.intelligence.context_builder import ContextBuilder, ContextPackage
from app.agents.intelligence.knowledge_protocol import KnowledgeWriteProtocol, write_knowledge_for_job
from app.agents.intelligence.benchmark_inference import BenchmarkInference
from app.agents.intelligence.observability import JobTelemetry, LangSmithTracer

logger = structlog.get_logger(__name__)


class BaseAgent(abc.ABC):
    AGENT_TYPE: str

    def __init__(self, db: AsyncSession, job_id: uuid.UUID, org_id: uuid.UUID, user_id: uuid.UUID):
        self.db = db; self.job_id = job_id; self.org_id = org_id; self.user_id = user_id
        self._claude = AsyncAnthropic(api_key=settings.ANTHROPIC_API_KEY)
        self._openai_client = AsyncOpenAI(api_key=settings.OPENAI_API_KEY)
        self.auditor = Auditor(agent_type=self.AGENT_TYPE, job_id=str(job_id))
        self.telemetry = JobTelemetry(agent_type=self.AGENT_TYPE, job_id=str(job_id))
        self._tracer = LangSmithTracer(project=settings.LANGCHAIN_PROJECT, api_key=settings.LANGCHAIN_API_KEY or None)
        self._ctx_builder = ContextBuilder(db=db, org_id=org_id)
        self._knowledge = KnowledgeWriteProtocol(db=db, org_id=org_id, embed_fn=self._embed)
        self._benchmark = BenchmarkInference(db=db, org_id=org_id, llm_fn=self._llm_structured)
        self.log = logger.bind(agent=self.AGENT_TYPE, job_id=str(job_id), org_id=str(org_id))

    async def execute(self, inputs: dict) -> dict:
        from app.services.job_service import JobService
        job_svc = JobService(self.db)
        await job_svc.mark_running(self.job_id)
        self.log.info("agent_started", inputs_keys=list(inputs.keys()))

        async with self.telemetry.phase("preflight"):
            try:
                self.auditor.preflight(inputs)
            except PreFlightError as e:
                await job_svc.mark_failed(self.job_id, f"Pre-flight: {'; '.join(e.failures)}")
                raise

        async with self.telemetry.phase("context_build"):
            context = await self._build_context(inputs)

        async with self.telemetry.phase("agent_run"):
            try:
                raw_output = await self._run(inputs, context)
            except Exception as exc:
                await job_svc.mark_failed(self.job_id, str(exc))
                self.log.exception("agent_run_failed", error=str(exc))
                raise

        async with self.telemetry.phase("postrun_audit"):
            try:
                validated = await self.auditor.postrun(raw_output=raw_output, inputs=inputs, llm_fn=self._llm_structured)
            except PostRunError as e:
                await job_svc.mark_failed(self.job_id, f"Output validation: {'; '.join(e.failures)}")
                raise

        async with self.telemetry.phase("knowledge_write"):
            await self._write_knowledge_safe(inputs, validated)

        await self._emit_completion_signal(inputs, validated)
        self.telemetry.log_summary()
        tel = self.telemetry.summary()
        final = {**validated, "telemetry": tel}
        await job_svc.mark_completed(job_id=self.job_id, output_payload=final,
                                     duration_ms=tel["job_duration_ms"], tokens_used=tel["total_tokens"])
        self.log.info("agent_completed", duration_ms=tel["job_duration_ms"], tokens=tel["total_tokens"],
                      cost_usd=tel["total_cost_usd"], confidence=validated.get("confidence_score"))
        return final

    @abc.abstractmethod
    async def _run(self, inputs: dict, context: ContextPackage) -> dict: ...

    async def _build_context(self, inputs: dict) -> ContextPackage:
        query = " ".join(p for p in [inputs.get("product_type",""), inputs.get("deal_type",""),
                                      inputs.get("city",""), inputs.get("state",""), self.AGENT_TYPE] if p)
        deal_id = uuid.UUID(str(inputs["deal_id"])) if inputs.get("deal_id") else None
        return await self._ctx_builder.build(agent_type=self.AGENT_TYPE, query=query,
                                              deal_id=deal_id, inputs=inputs, embed_fn=self._embed)

    async def _progress(self, pct: int, msg: str) -> None:
        from app.services.job_service import JobService
        await JobService(self.db).update_progress(self.job_id, pct, msg)

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=2, max=30))
    async def _llm(self, prompt: str, system: str | None = None, max_tokens: int = 4096,
                   json_mode: bool = False, purpose: str = "general") -> str:
        sys_p = system or "You are a senior CRE analyst at Quore Advisors. Be precise and conservative."
        if json_mode: sys_p += "\n\nRespond ONLY with valid JSON. No markdown, no explanation."
        trace = self.telemetry.start_call(purpose=purpose, model=settings.LLM_MODEL_PRIMARY)
        try:
            r = await self._claude.messages.create(model=settings.LLM_MODEL_PRIMARY, max_tokens=max_tokens,
                                                    system=sys_p, messages=[{"role":"user","content":prompt}])
            text = r.content[0].text
            self.telemetry.finish_call(trace, r.usage.input_tokens, r.usage.output_tokens, True)
            return text
        except Exception as exc:
            self.telemetry.finish_call(trace, 0, 0, False, str(exc)); raise

    async def _llm_structured(self, prompt: str, system: str | None = None, purpose: str = "structured") -> dict:
        raw = await self._llm(prompt, system=system, json_mode=True, purpose=purpose)
        try: return json.loads(raw)
        except json.JSONDecodeError:
            return json.loads(raw.strip().removeprefix("```json").removesuffix("```").strip())

    async def _embed(self, text: str) -> list[float]:
        r = await self._openai_client.embeddings.create(model=settings.EMBEDDING_MODEL, input=text[:8000])
        return r.data[0].embedding

    async def _retrieve_chunks(self, query: str, deal_id: uuid.UUID | None = None,
                                doc_type: str | None = None, top_k: int = 8) -> list[dict]:
        embedding = await self._embed(query)
        from app.services.vector_service import VectorService
        return await VectorService(self.db).similarity_search(embedding=embedding, deal_id=deal_id,
                                                               doc_type=doc_type, top_k=top_k)

    async def _resolve_inputs(self, inputs: dict) -> dict:
        return await self._benchmark.resolve(inputs=inputs, auditor=self.auditor)

    async def _write_knowledge_safe(self, inputs: dict, outputs: dict) -> None:
        try:
            deal_id = uuid.UUID(str(inputs["deal_id"])) if inputs.get("deal_id") else None
            await write_knowledge_for_job(protocol=self._knowledge, agent_type=self.AGENT_TYPE,
                                          inputs=inputs, outputs=outputs, deal_id=deal_id,
                                          job_id=self.job_id, confidence=outputs.get("confidence_score", 1.0))
        except Exception as e:
            self.log.warning("knowledge_write_failed", error=str(e))

    async def _emit_signal(self, signal_type: str, payload: dict,
                           to_agent: str | None = None, deal_id: uuid.UUID | None = None) -> None:
        from app.services.support_services import SignalService
        await SignalService(self.db).emit(org_id=self.org_id, from_agent=self.AGENT_TYPE,
                                          to_agent=to_agent, signal_type=signal_type,
                                          payload=payload, deal_id=deal_id)

    async def _emit_completion_signal(self, inputs: dict, outputs: dict) -> None: pass
    def _audit_note(self, msg: str) -> None: self.auditor.note(msg)
