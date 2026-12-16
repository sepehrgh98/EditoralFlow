"""Read saved reviews for the API and shared tools."""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Annotated, Protocol
from uuid import UUID

from pydantic import Field

from app.models.editor_decision import RecordedDecision
from app.models.review import EditorialReviewResponse, ReviewResponse
from app.services.review_titles import derive_title
from app.storage.reviews import ReviewJob, ReviewListHead, ReviewListItem, ReviewVersion
from app.workflows.review_graph import ReviewGraph


class ReviewReader(Protocol):
    async def get_review(self, review_id: UUID) -> ReviewJob | None: ...
    async def list_versions(self, review_id: UUID) -> list[ReviewVersion]: ...
    async def list_decisions(self, review_id: UUID) -> list[RecordedDecision]: ...
    async def list_reviews(self) -> list[ReviewListItem]: ...


class ReviewSummaryReader(Protocol):
    async def list_review_heads(self) -> list[ReviewListHead]: ...
    async def grouped_refs(self) -> Mapping[UUID, Collection[str]]: ...


class ReviewReadError(Exception):
    """Saved review data is incomplete."""


class ReviewNotFound(ReviewReadError):
    """The requested review does not exist."""


# Statuses whose checkpoint holds finished results (the same rule `read_review` uses).
_RESULTS_READY = ("waiting_for_editor", "approved", "rejected")


@dataclass(frozen=True)
class ReviewFindings:
    """Finding counts for list views. Each claim counts once: contradicted first, then
    needs review (flagged by the final gate, or not enough info), otherwise supported."""

    supported: int
    contradicted: int
    needs_review: int
    style: int
    grammar: int
    # Style and grammar findings set aside by the viewer's habits, not counted above
    grouped: Annotated[int, Field(exclude_if=lambda count: count == 0)] = 0


@dataclass(frozen=True)
class ReviewSummary(ReviewListItem):
    title: str
    findings: ReviewFindings | None
    owner_label: Annotated[str | None, Field(exclude_if=lambda value: value is None)] = None


def count_findings(
    results: EditorialReviewResponse | ReviewResponse | None,
    grouped: Collection[str] = (),
) -> ReviewFindings | None:
    if results is None:
        return None
    supported = contradicted = needs_review = 0
    facts = results.fact_check_result
    for item in facts.results if facts is not None else []:
        if item.verdict.label == "contradicted":
            contradicted += 1
        elif item.needs_review or item.verdict.label == "not_enough_info":
            needs_review += 1
        else:
            supported += 1
    style = results.style_result
    grammar = results.grammar_result

    def open_issues(section: str, issues: Sequence[object]) -> int:
        return sum(f"{section}:{index}" not in grouped for index in range(len(issues)))

    return ReviewFindings(
        supported=supported,
        contradicted=contradicted,
        needs_review=needs_review,
        style=open_issues("style", style.issues if style is not None else []),
        grammar=open_issues("grammar", grammar.issues if grammar is not None else []),
        grouped=len(grouped),
    )


async def list_review_summaries(
    repository: ReviewSummaryReader, graph: ReviewGraph
) -> list[ReviewSummary]:
    """List rows with a derived title and, once results exist, their finding counts."""
    summaries: list[ReviewSummary] = []
    grouped = await repository.grouped_refs()
    for row in await repository.list_review_heads():
        results = None
        if row.status in _RESULTS_READY:
            snapshot = await graph.aget_state({"configurable": {"thread_id": str(row.id)}})
            results = snapshot.values.get("response")
        summaries.append(
            ReviewSummary(
                id=row.id,
                status=row.status,
                current_version=row.current_version,
                created_at=row.created_at,
                updated_at=row.updated_at,
                preview=row.preview,
                progress=row.progress,
                title=derive_title(row.head),
                findings=count_findings(results, grouped.get(row.id, ())),
                owner_label=row.owner_label,
            )
        )
    return summaries


@dataclass(frozen=True)
class ReviewDetails(ReviewJob):
    version: ReviewVersion
    versions: list[ReviewVersion]
    results: EditorialReviewResponse | ReviewResponse | None
    decisions: list[RecordedDecision]


async def read_review(
    review_id: UUID, repository: ReviewReader, graph: ReviewGraph
) -> ReviewDetails:
    job = await repository.get_review(review_id)
    if job is None:
        raise ReviewNotFound("Review not found.")

    versions = await repository.list_versions(review_id)
    version = next((item for item in versions if item.version == job.current_version), None)
    if version is None:
        raise ReviewReadError("Review is missing its current draft.")

    results = None
    if job.status in _RESULTS_READY:
        snapshot = await graph.aget_state({"configurable": {"thread_id": str(job.id)}})
        results = snapshot.values.get("response")

    return ReviewDetails(
        id=job.id,
        status=job.status,
        current_version=job.current_version,
        created_at=job.created_at,
        updated_at=job.updated_at,
        last_error=job.last_error if job.status == "failed" else None,
        progress=job.progress,
        is_sample=job.is_sample,
        version=version,
        versions=versions,
        results=results,
        decisions=await repository.list_decisions(review_id),
    )
