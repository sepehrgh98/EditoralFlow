"""Read-only Library endpoints for the product UI (Phase 6.5, ADR 0035).

Each route calls an existing read tool from the shared tools layer (ADR 0030) unchanged,
so the app, the assistant and MCP clients see the same sources and quotes.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, ValidationError

from app.models.review import StyleRuleCitation
from app.retrieval.corpus import Corpus
from app.tools.papers import GetPaperOutput
from app.tools.registry import ToolError, ToolRegistry
from app.tools.search import SearchSourcesOutput
from app.tools.style import LookupStyleRuleOutput

router = APIRouter(prefix="/library", tags=["library"])


def get_tools(request: Request) -> ToolRegistry:
    return request.app.state.tools


def get_style_guide(request: Request) -> Corpus:
    return request.app.state.style_guide


@router.get("/sources")
async def search_library(
    tools: Annotated[ToolRegistry, Depends(get_tools)],
    q: Annotated[str, Query(min_length=1, max_length=500)],
    k: Annotated[int, Query(ge=1, le=10)] = 10,
) -> SearchSourcesOutput:
    result = await _call(tools, "search_sources", {"query": q, "k": k})
    return SearchSourcesOutput.model_validate(result.model_dump())


@router.get("/papers/{doc_id}")
async def read_paper(
    doc_id: str, tools: Annotated[ToolRegistry, Depends(get_tools)]
) -> GetPaperOutput:
    result = await _call(tools, "get_paper", {"doc_id": doc_id})
    return GetPaperOutput.model_validate(result.model_dump())


@router.get("/style-rules")
async def style_rules(
    tools: Annotated[ToolRegistry, Depends(get_tools)],
    guide: Annotated[Corpus, Depends(get_style_guide)],
    q: Annotated[str | None, Query(max_length=500)] = None,
) -> LookupStyleRuleOutput:
    """Every house style rule in order, or the rules matching `q` (an ID or a topic)."""
    if q is None or not q.strip():
        return LookupStyleRuleOutput(
            rules=[
                StyleRuleCitation(rule_id=rule.doc_id, title=rule.title, text=rule.text)
                for rule in guide
            ]
        )
    result = await _call(tools, "lookup_style_rule", {"query": q})
    return LookupStyleRuleOutput.model_validate(result.model_dump())


async def _call(tools: ToolRegistry, name: str, arguments: dict[str, object]) -> BaseModel:
    try:
        return await tools.call(name, arguments)
    except ValidationError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=exc.errors()) from exc
    except ToolError as exc:
        # Tools raise "... was not found." for a missing item and other messages when a
        # data source is not loaded.
        missing = "not found" in str(exc)
        code = status.HTTP_404_NOT_FOUND if missing else status.HTTP_503_SERVICE_UNAVAILABLE
        raise HTTPException(code, detail=str(exc)) from exc
