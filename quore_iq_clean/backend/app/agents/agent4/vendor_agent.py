"""
app/agents/agent4/vendor_agent.py
Agent 4 — Vendor Verification
"""
from app.agents.base.agent import BaseAgent


class VendorAgent(BaseAgent):
    AGENT_TYPE = "agent4"

    async def _run(self, inputs: dict) -> dict:
        """
        Verification pipeline (parallel async calls):
        - Secretary of State API (entity status, officers, registered agent)
        - IRS EIN verification
        - State contractor licensing board
        - PACER federal court records (litigation history)
        - Google / LinkedIn (references, project history)
        - Insurance certificate parsing (if document uploaded)
        - BBB standing

        Synthesizes trust_score (0-100) and VendorProfile record.
        Emits 'vendor_flagged' or 'vendor_cleared' signal to Agent 3.
        """
        raise NotImplementedError("Agent 4 full implementation — see roadmap")
