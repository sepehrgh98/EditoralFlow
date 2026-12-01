"""The state of the review graph: the shared notebook every node reads and writes."""

import operator
from typing import Annotated, NotRequired, TypedDict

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


class ReviewState(ReviewInput):
    """The full state. Each key is filled in by the node that produces it."""

    grammar_result: NotRequired[AgentResult]
    style_result: NotRequired[AgentResult]
    style_guide_result: NotRequired[StyleGuideResult]
    failed_sections: Annotated[dict[ReviewSection, str], operator.or_]
    # Reducer: when nodes write `usage` (even at the same time), the lists are added
    # together instead of one replacing the other.
    usage: Annotated[list[Usage], operator.add]
    fact_check_result: NotRequired[FactCheckResponse]  # only if fact-checking is included
    editorial_brief: NotRequired[EditorialBrief]
    editorial_summary: NotRequired[str]
    decision_status: NotRequired[DecisionStatus]
    response: ReviewResponse | EditorialReviewResponse


class ReviewUpdate(TypedDict, total=False):
    """What a node returns: only the keys it changes. LangGraph merges it into the state."""

    article: str
    grammar_result: AgentResult
    style_result: AgentResult
    style_guide_result: StyleGuideResult
    usage: list[Usage]
    failed_sections: dict[ReviewSection, str]
    fact_check_result: FactCheckResponse
    editorial_brief: EditorialBrief
    editorial_summary: str
    decision_status: DecisionStatus
    response: ReviewResponse | EditorialReviewResponse
