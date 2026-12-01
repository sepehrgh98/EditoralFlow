"""Generate alternative corpus searches for a claim."""

from typing import Annotated, Self

from pydantic import BaseModel, Field, StringConstraints, model_validator

from app.agents.base import BaseAgent
from app.llm.base import LLMOutputError, LLMResponse
from app.models.fact_check import Claim


def _normalize_query(query: str) -> str:
    return " ".join(query.casefold().split())


class RewriteAnswer(BaseModel):
    queries: list[Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]] = Field(
        min_length=2, max_length=2
    )

    @model_validator(mode="after")
    def require_distinct_queries(self) -> Self:
        first, second = self.queries
        if _normalize_query(first) == _normalize_query(second):
            raise ValueError("The alternative queries must be distinct.")
        return self


class QueryRewriter(BaseAgent[RewriteAnswer]):
    name = "query_rewriter"
    prompt_version = "1"
    output_schema = RewriteAnswer
    slots = ("claim",)
    tier = "fast"

    async def rewrite(self, claim: Claim) -> LLMResponse[RewriteAnswer]:
        response = await self.run(claim=claim.text)
        original = _normalize_query(claim.text)
        if any(_normalize_query(query) == original for query in response.content.queries):
            raise LLMOutputError("An alternative query repeated the original claim.")
        return response
