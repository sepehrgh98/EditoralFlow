"""Check whether the verifier's cited sentences justify its verdict."""

import json

from pydantic import BaseModel, Field

from app.agents.base import BaseAgent
from app.llm.base import LLMResponse
from app.models.fact_check import Claim, Verdict


class CriticAnswer(BaseModel):
    holds: bool = Field(description="Whether the cited sentences justify the verdict.")
    reason: str = Field(min_length=1, description="One short sentence explaining the decision.")


class ProofCritic(BaseAgent[CriticAnswer]):
    name = "critic"
    prompt_version = "1"
    output_schema = CriticAnswer
    slots = ("claim", "label", "citations")
    tier = "fast"

    async def check(self, claim: Claim, verdict: Verdict) -> LLMResponse[CriticAnswer]:
        return await self.run(
            claim=claim.text,
            label=verdict.label,
            citations=json.dumps(
                [citation.text for citation in verdict.citations], ensure_ascii=False
            ),
        )
