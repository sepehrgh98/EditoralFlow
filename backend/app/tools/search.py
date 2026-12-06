"""Search the configured paper retriever."""

from pydantic import BaseModel, Field

from app.llm.context import call_context
from app.observability.ledger import measure_step
from app.retrieval.base import Retriever
from app.tools.registry import Nonblank, ToolError, ToolInput


class SearchSourcesInput(ToolInput):
    query: Nonblank = Field(max_length=500)
    k: int = Field(default=3, ge=1, le=10)


class SourceMatch(BaseModel):
    doc_id: str
    title: str
    score: float


class SearchSourcesOutput(BaseModel):
    matches: list[SourceMatch]


async def search_sources(
    request: SearchSourcesInput, retriever: Retriever | None
) -> SearchSourcesOutput:
    if retriever is None:
        raise ToolError("Paper search is unavailable.")
    with call_context(agent="search_sources"), measure_step("retrieval"):
        passages = await retriever.search(request.query, k=request.k)
    return SearchSourcesOutput(
        matches=[
            SourceMatch(doc_id=item.document.doc_id, title=item.document.title, score=item.score)
            for item in passages
        ]
    )
