"""Describe style and grammar findings in the terms editor memory can learn from.

Code derives the category and place, with no model involved. `None` means the code
could not tell, so nothing may be learned from that finding.
"""

import re
from collections.abc import Collection
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Literal

from app.models.review import EditorialReviewResponse, Issue, ReviewResponse, StyleGuideIssue
from app.services.review_titles import headline

type Section = Literal["grammar", "style"]
type Place = Literal["headline", "quote", "body"]

_TOKEN = re.compile(r"\w+(?:['’-]\w+)*|[^\w\s]")
_QUOTE = re.compile(r'“[^”\n]*”|"[^"\n]*"')
_SPLICE_FIXES = {";", ".", ":", "—", "–"}
_AGREEMENT = [{"is", "are"}, {"was", "were"}, {"has", "have"}, {"does", "do"}]
_TENSE = [
    {"is", "was"},
    {"are", "were"},
    {"has", "had"},
    {"have", "had"},
    {"do", "did"},
    {"does", "did"},
]


@dataclass(frozen=True)
class ReviewFinding:
    ref: str  # Section and index in the saved results, for example "style:0"
    section: Section
    category: str | None  # House rule ID, or a narrow grammar category
    place: Place | None
    quote: str


def grammar_category(issue: Issue) -> str | None:
    """Compare the quote with the suggestion and name the one change between them.

    The Grammar agent only says grammar, spelling or punctuation, which is too broad to
    learn from. Anything other than a single recognised change is left unclassified.
    """
    old = [token.casefold() for token in _TOKEN.findall(issue.text)]
    new = [token.casefold() for token in _TOKEN.findall(issue.suggestion)]
    changes = [
        change
        for change in SequenceMatcher(None, old, new, autojunk=False).get_opcodes()
        if change[0] != "equal"
    ]
    if len(changes) != 1:
        return None
    _, start, end, new_start, new_end = changes[0]
    if end - start != 1 or new_end - new_start != 1:
        return None
    before, after = old[start], new[new_start]
    if before == "," and after in _SPLICE_FIXES:
        # Two or more words on each side, so a list separator is not mistaken for a splice.
        return "comma_splice" if start >= 2 and len(old) - end >= 2 else None
    pair = {before, after}
    if pair == {"a", "an"}:
        return "article"
    if pair in _AGREEMENT:
        return "agreement"
    if pair in _TENSE or after in (f"{before}d", f"{before}ed"):
        return "tense"
    if issue.type.strip().casefold() == "spelling" and before.isalpha() and after.isalpha():
        return "spelling"
    return None


def finding_place(draft: str, quote: str) -> Place | None:
    """Where the quoted words sit, or None when they are missing or in several kinds of place."""
    if not quote.strip():
        return None
    title = headline(draft)
    title_end = draft.index(title) + len(title) if title else 0
    quoted = [match.span() for match in _QUOTE.finditer(draft)]
    places: set[Place] = set()
    start = draft.find(quote)
    while start != -1:
        end = start + len(quote)
        if end <= title_end:
            places.add("headline")
        elif any(left <= start and end <= right for left, right in quoted):
            places.add("quote")
        else:
            places.add("body")
        start = draft.find(quote, start + 1)
    return places.pop() if len(places) == 1 else None


def review_findings(
    draft: str, results: EditorialReviewResponse | ReviewResponse
) -> dict[str, ReviewFinding]:
    """Every style and grammar finding by ref. Claims are never included."""
    sections: tuple[tuple[Section, Collection[Issue]], ...] = (
        ("style", results.style_result.issues if results.style_result else []),
        ("grammar", results.grammar_result.issues if results.grammar_result else []),
    )
    found = {}
    for section, issues in sections:
        for index, issue in enumerate(issues):
            if section == "grammar":
                category = grammar_category(issue)
            else:
                category = issue.rule.rule_id if isinstance(issue, StyleGuideIssue) else None
            ref = f"{section}:{index}"
            found[ref] = ReviewFinding(
                ref, section, category, finding_place(draft, issue.text), issue.text
            )
    return found


def kept_by_revision(
    draft: str,
    revised: str,
    results: EditorialReviewResponse | ReviewResponse,
    set_aside: Collection[str],
) -> list[ReviewFinding]:
    """Findings the editor sent back and whose flagged words then changed.

    Dismissed and grouped findings are set aside: they were not sent back.
    """
    return [
        finding
        for ref, finding in review_findings(draft, results).items()
        if ref not in set_aside
        and finding.quote.strip()
        and revised.count(finding.quote) < draft.count(finding.quote)
    ]
