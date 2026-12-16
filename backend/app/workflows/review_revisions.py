"""Locate writable spans in the saved draft and define the revision storage boundary."""

from collections import defaultdict
from collections.abc import Collection, Sequence
from typing import Protocol
from uuid import UUID

from app.agents.revise import RevisionTarget
from app.memory.findings import ReviewFinding
from app.models.review import EditorialReviewResponse, ReviewResponse
from app.services.draft_sentences import sentence_spans


class RevisionStore(Protocol):
    async def group_findings(
        self, review_id: UUID, version: int, findings: Collection[ReviewFinding]
    ) -> Collection[str]: ...
    async def set_aside_findings(self, review_id: UUID, version: int) -> Collection[str]: ...
    async def save_revision(
        self, review_id: UUID, previous_version: int, text: str, kept: Sequence[ReviewFinding]
    ) -> None: ...


def revision_targets(
    draft: str,
    results: EditorialReviewResponse | ReviewResponse,
    set_aside: Collection[str] = (),
) -> list[RevisionTarget]:
    """Flagged sentences with the findings to fix, leaving out dismissed and grouped ones."""
    by_span: dict[tuple[int, int], list[str]] = defaultdict(list)
    sentences = sentence_spans(draft)

    def add(excerpt: str, finding: str) -> None:
        if not excerpt.strip():
            return
        start = draft.find(excerpt)
        if start < 0 or draft.find(excerpt, start + 1) >= 0:
            return
        end = start + len(excerpt)
        for sentence in sentences:
            if sentence.start() <= start and end <= sentence.end():
                by_span[sentence.span()].append(finding)
                return

    for name, section in (("grammar", results.grammar_result), ("style", results.style_result)):
        for index, issue in enumerate(section.issues if section is not None else []):
            if f"{name}:{index}" not in set_aside:
                add(issue.text, f"{issue.issue} Suggested wording: {issue.suggestion}")

    if results.fact_check_result is not None:
        for result in results.fact_check_result.results:
            if result.needs_review or result.verdict.label == "contradicted":
                add(result.claim.source_sentence, result.verdict.explanation)

    return [
        RevisionTarget(start, end, tuple(findings))
        for (start, end), findings in sorted(by_span.items())
    ]
