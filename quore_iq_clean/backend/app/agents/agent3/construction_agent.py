"""
app/agents/agent3/construction_agent.py
Agent 3 — Construction PM + Bid Leveling
"""
from app.agents.base.agent import BaseAgent


class ConstructionAgent(BaseAgent):
    AGENT_TYPE = "agent3"

    async def _run(self, inputs: dict) -> dict:
        """
        mode == 'schedule':
          - Parse project_type, asset_class, duration inputs
          - Generate phase/milestone structure via LLM
          - Compute critical path
          - Persist ProjectSchedule record

        mode == 'bid_leveling':
          - Download and parse up to 5 GC bid documents
          - Normalize all line items to CSI division structure
          - Build side-by-side comparison matrix
          - Flag variance > 10% on any line item
          - Generate scope clarification memo
          - Persist BidPackage record

        mode == 'both': runs schedule then bid_leveling
        """
        raise NotImplementedError("Agent 3 full implementation — see roadmap")
