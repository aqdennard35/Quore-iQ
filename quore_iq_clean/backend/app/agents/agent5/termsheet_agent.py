"""
app/agents/agent5/termsheet_agent.py
Agent 5 — Term Sheet Analyzer
"""
from app.agents.base.agent import BaseAgent


class TermSheetAgent(BaseAgent):
    AGENT_TYPE = "agent5"

    async def _run(self, inputs: dict) -> dict:
        """
        Analysis pipeline:
        - Retrieve document chunks for the term sheet
        - Extract all material terms into structured abstract
        - Benchmark each term against knowledge base market standards
        - Flag non-market terms with severity (critical/high/medium/low)
        - Identify liability exposure patterns
        - If loi_document_id provided: run gap analysis vs LOI
        - Compute overall_risk_level and recommendation
        - Persist TermSheetAnalysis record
        """
        raise NotImplementedError("Agent 5 full implementation — see roadmap")
