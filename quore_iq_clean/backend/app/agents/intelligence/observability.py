"""
app/agents/intelligence/observability.py

Observability + Tracing
=======================
Wraps every LLM call with:
  1. LangSmith trace tagging (agent_type, job_id, deal_id, call_purpose)
  2. Token cost tracking (input + output tokens, estimated USD cost)
  3. Latency measurement per call and per job phase
  4. Retry count and failure logging

All trace data flows to LangSmith for:
  - Per-agent cost dashboards
  - Slow call identification
  - Prompt quality monitoring
  - Retry pattern detection

Usage: ObservabilityMixin is mixed into BaseAgent.
All _llm() calls go through trace_llm_call() automatically.
"""
from __future__ import annotations

import time
import uuid
from contextlib import asynccontextmanager
from typing import Any

import structlog

logger = structlog.get_logger(__name__)

# Claude pricing (per 1M tokens, as of early 2026)
# Update these when pricing changes
COST_PER_1M_INPUT = {
    "claude-sonnet-4-5": 3.00,
    "claude-opus-4-6": 15.00,
    "gpt-4o": 5.00,
}
COST_PER_1M_OUTPUT = {
    "claude-sonnet-4-5": 15.00,
    "claude-opus-4-6": 75.00,
    "gpt-4o": 15.00,
}


class CallTrace:
    """Captures metadata for a single LLM call."""
    def __init__(self, purpose: str, model: str):
        self.purpose = purpose
        self.model = model
        self.started_at = time.monotonic()
        self.ended_at: float | None = None
        self.input_tokens: int = 0
        self.output_tokens: int = 0
        self.success: bool = False
        self.error: str | None = None

    @property
    def duration_ms(self) -> int:
        if self.ended_at is None:
            return 0
        return int((self.ended_at - self.started_at) * 1000)

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens

    @property
    def cost_usd(self) -> float:
        input_cost = (self.input_tokens / 1_000_000) * COST_PER_1M_INPUT.get(self.model, 5.0)
        output_cost = (self.output_tokens / 1_000_000) * COST_PER_1M_OUTPUT.get(self.model, 15.0)
        return input_cost + output_cost


class JobTelemetry:
    """
    Aggregates telemetry for one agent job.
    Instantiated once per job, collects all LLM call traces.
    Produces a summary written to agent_jobs.output_payload['telemetry'].
    """

    def __init__(self, agent_type: str, job_id: str, deal_id: str | None = None):
        self.agent_type = agent_type
        self.job_id = job_id
        self.deal_id = deal_id
        self.job_started_at = time.monotonic()
        self.calls: list[CallTrace] = []
        self.phase_timings: dict[str, int] = {}   # phase_name → ms
        self._phase_start: dict[str, float] = {}

    # ── Call tracking ─────────────────────────────────────────────────────────

    def start_call(self, purpose: str, model: str) -> CallTrace:
        trace = CallTrace(purpose=purpose, model=model)
        self.calls.append(trace)
        return trace

    def finish_call(
        self,
        trace: CallTrace,
        input_tokens: int,
        output_tokens: int,
        success: bool,
        error: str | None = None,
    ) -> None:
        trace.ended_at = time.monotonic()
        trace.input_tokens = input_tokens
        trace.output_tokens = output_tokens
        trace.success = success
        trace.error = error

        log = logger.bind(
            agent=self.agent_type,
            job_id=self.job_id,
            purpose=trace.purpose,
            model=trace.model,
        )
        if success:
            log.info(
                "llm_call_complete",
                duration_ms=trace.duration_ms,
                tokens=trace.total_tokens,
                cost_usd=round(trace.cost_usd, 5),
            )
        else:
            log.warning("llm_call_failed", error=error, duration_ms=trace.duration_ms)

    # ── Phase timing ──────────────────────────────────────────────────────────

    def start_phase(self, phase_name: str) -> None:
        self._phase_start[phase_name] = time.monotonic()

    def end_phase(self, phase_name: str) -> None:
        start = self._phase_start.pop(phase_name, None)
        if start:
            self.phase_timings[phase_name] = int((time.monotonic() - start) * 1000)

    @asynccontextmanager
    async def phase(self, phase_name: str):
        """Context manager for timing a phase."""
        self.start_phase(phase_name)
        try:
            yield
        finally:
            self.end_phase(phase_name)

    # ── Summary ───────────────────────────────────────────────────────────────

    def summary(self) -> dict:
        total_tokens = sum(c.total_tokens for c in self.calls)
        total_cost = sum(c.cost_usd for c in self.calls)
        failed_calls = [c for c in self.calls if not c.success]
        slowest = max(self.calls, key=lambda c: c.duration_ms, default=None)

        return {
            "agent_type": self.agent_type,
            "job_id": self.job_id,
            "deal_id": self.deal_id,
            "job_duration_ms": int((time.monotonic() - self.job_started_at) * 1000),
            "total_llm_calls": len(self.calls),
            "failed_llm_calls": len(failed_calls),
            "total_tokens": total_tokens,
            "total_cost_usd": round(total_cost, 4),
            "phase_timings_ms": self.phase_timings,
            "slowest_call": {
                "purpose": slowest.purpose,
                "duration_ms": slowest.duration_ms,
                "tokens": slowest.total_tokens,
            } if slowest else None,
            "call_breakdown": [
                {
                    "purpose": c.purpose,
                    "model": c.model,
                    "duration_ms": c.duration_ms,
                    "tokens": c.total_tokens,
                    "cost_usd": round(c.cost_usd, 5),
                    "success": c.success,
                }
                for c in self.calls
            ],
        }

    def log_summary(self) -> None:
        s = self.summary()
        logger.info(
            "job_telemetry",
            agent=self.agent_type,
            job_id=self.job_id,
            duration_ms=s["job_duration_ms"],
            total_tokens=s["total_tokens"],
            total_cost_usd=s["total_cost_usd"],
            llm_calls=s["total_llm_calls"],
            failed_calls=s["failed_llm_calls"],
        )


# ─────────────────────────────────────────────────────────────────────────────
# LangSmith integration
# ─────────────────────────────────────────────────────────────────────────────

class LangSmithTracer:
    """
    Wraps LangSmith run creation/updates.
    Gracefully no-ops if LangSmith is not configured.
    """

    def __init__(self, project: str, api_key: str | None = None):
        self.project = project
        self._client = None
        if api_key:
            try:
                from langsmith import Client
                self._client = Client(api_key=api_key)
            except ImportError:
                logger.warning("langsmith_not_installed")

    def is_enabled(self) -> bool:
        return self._client is not None

    async def trace_call(
        self,
        name: str,
        inputs: dict,
        outputs: dict | None = None,
        error: str | None = None,
        run_type: str = "llm",
        tags: list[str] | None = None,
        metadata: dict | None = None,
    ) -> str | None:
        """Create a LangSmith run trace. Returns run_id or None."""
        if not self._client:
            return None
        try:
            run_id = str(uuid.uuid4())
            self._client.create_run(
                id=run_id,
                name=name,
                run_type=run_type,
                inputs=inputs,
                outputs=outputs,
                error=error,
                project_name=self.project,
                tags=tags or [],
                extra={"metadata": metadata or {}},
            )
            return run_id
        except Exception as e:
            logger.warning("langsmith_trace_failed", error=str(e))
            return None
