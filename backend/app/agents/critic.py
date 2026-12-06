"""Check whether the verifier's cited sentences justify its verdict."""

import json

from pydantic import BaseModel, Field, StrictInt

from app.agents.base import BaseAgent
from app.llm.base import LLMResponse
from app.models.fact_check import Claim, Verdict


class CriticAnswer(BaseModel):
    holds: bool = Field(description="Whether the cited sentences justify the verdict.")
    evidence_sentences: list[StrictInt] = Field(
        description="Numbers of the cited sentences needed to prove the verdict, or [] if it fails."
    )
    reason: str = Field(min_length=1, description="One short sentence explaining the decision.")


class ProofCritic(BaseAgent[CriticAnswer]):
    name = "critic"
    prompt_version = "2"
    output_schema = CriticAnswer
    slots = ("claim", "label", "citations")
    tier = "fast"

    async def check(self, claim: Claim, verdict: Verdict) -> LLMResponse[CriticAnswer]:
        return await self.run(
            claim=claim.text,
            label=verdict.label,
            citations=json.dumps(
                [
                    {"number": number, "text": citation.text}
                    for number, citation in enumerate(verdict.citations, start=1)
                ],
                ensure_ascii=False,
            ),
        )
