"""Locate writable spans in the saved draft and define the revision storage boundary."""

import re
from collections import defaultdict
from typing import Protocol
from uuid import UUID

from app.agents.revise import RevisionTarget
from app.models.review import EditorialReviewResponse, ReviewResponse

# Keep line endings and surrounding draft whitespace outside the writable ranges.
_SENTENCE = re.compile(r"""\S.*?(?:[.!?]["'’”)]*(?=\s|$)|(?=\r?\n|\r|$))""")


class RevisionStore(Protocol):
    async def save_revision(self, review_id: UUID, previous_version: int, text: str) -> None: ...


def revision_targets(
    draft: str, results: EditorialReviewResponse | ReviewResponse
) -> list[RevisionTarget]:
    by_span: dict[tuple[int, int], list[str]] = defaultdict(list)
    sentences = list(_SENTENCE.finditer(draft))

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

    for section in (results.grammar_result, results.style_result):
        if section is not None:
            for issue in section.issues:
                add(issue.text, f"{issue.issue} Suggested wording: {issue.suggestion}")

    if results.fact_check_result is not None:
        for result in results.fact_check_result.results:
            if result.needs_review or result.verdict.label == "contradicted":
                add(result.claim.source_sentence, result.verdict.explanation)

    return [
        RevisionTarget(start, end, tuple(findings))
        for (start, end), findings in sorted(by_span.items())
    ]
