"""Fact-check text with the existing claim workflow."""

from pydantic import Field

from app.models.fact_check import FactCheckResponse
from app.tools.registry import Nonblank, ToolError, ToolInput
from app.workflows.fact_check_graph import FactCheckGraph, run_fact_check

MAX_TOOL_CLAIMS = 5


class CheckClaimsInput(ToolInput):
    article: Nonblank = Field(max_length=2000)


async def check_claims(
    request: CheckClaimsInput, graph: FactCheckGraph | None, *, max_concurrency: int
) -> FactCheckResponse:
    if graph is None:
        raise ToolError("Fact-checking is unavailable.")
    response, _usage = await run_fact_check(graph, request.article, max_concurrency=max_concurrency)
    return response
