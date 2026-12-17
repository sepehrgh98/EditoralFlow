"""The state of the review graph: the shared notebook every node reads and writes."""

import operator
from typing import Annotated, NotRequired, TypedDict

from langgraph.types import Overwrite

from app.llm.base import Usage
from app.models.editor_decision import DecisionStatus
from app.models.fact_check import FactCheckResponse
from app.models.review import (
    AgentResult,
    EditorialBrief,
    EditorialReviewResponse,
    ReviewResponse,
    ReviewSection,
    StyleGuideResult,
)


class ReviewInput(TypedDict):
    """What a review starts with."""

    article: str
    original_draft: NotRequired[str]
    review_version: NotRequired[int]


class ReviewState(ReviewInput):
    """The full state. Each key is filled in by the node that produces it."""

    grammar_result: NotRequired[AgentResult | None]
    style_result: NotRequired[AgentResult | None]
    style_guide_result: NotRequired[StyleGuideResult | None]
    failed_sections: Annotated[dict[ReviewSection, str], operator.or_]
    # Reducer: when nodes write `usage` (even at the same time), the lists are added
    # together instead of one replacing the other.
    usage: Annotated[list[Usage], operator.add]
    fact_check_result: NotRequired[FactCheckResponse | None]  # only if fact-checking is included
    editorial_brief: NotRequired[EditorialBrief | None]
    editorial_summary: NotRequired[str | None]
    grouped_findings: NotRequired[list[str]]  # Refs that match the editor's habits
    decision_status: NotRequired[DecisionStatus | None]
    revision_notes: NotRequired[str | None]
    revised_draft: NotRequired[str | None]
    instruction_warnings: NotRequired[list[str]]
    response: ReviewResponse | EditorialReviewResponse


class ReviewUpdate(TypedDict, total=False):
    """What a node returns: only the keys it changes. LangGraph merges it into the state."""

    article: str
    original_draft: str
    review_version: int
    revision_notes: str | None
    revised_draft: str | None
    instruction_warnings: list[str]
    grammar_result: AgentResult | None
    style_result: AgentResult | None
    style_guide_result: StyleGuideResult | None
    usage: list[Usage]
    failed_sections: dict[ReviewSection, str] | Overwrite
    fact_check_result: FactCheckResponse | None
    editorial_brief: EditorialBrief | None
    editorial_summary: str | None
    grouped_findings: list[str]
    decision_status: DecisionStatus | None
    response: ReviewResponse | EditorialReviewResponse
