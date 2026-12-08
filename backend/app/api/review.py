"""POST /review: review an article with the grammar and style agents."""

from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.deps import get_graph
from app.api.errors import llm_errors_as_http
from app.api.schemas import ArticleRequest
from app.api.workspace import DemoLimitDependency, require_editor
from app.llm.context import call_context
from app.models.review import ReviewResponse
from app.workflows.review_graph import ReviewGraph, run_review

router = APIRouter()


@router.post("/review")
async def review(
    body: ArticleRequest,
    graph: Annotated[ReviewGraph, Depends(get_graph)],
    limits: DemoLimitDependency,
) -> ReviewResponse:
    require_editor()
    if limits is not None:
        limits.draft_size(body.article)
        await limits.budget()
    with llm_errors_as_http("review"), call_context(source="quick_check"):
        response, _usage = await run_review(graph, body.article)
    return response
