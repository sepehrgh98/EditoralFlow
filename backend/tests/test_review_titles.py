"""Titles and finding counts shown in review lists (Phase 6.5, ADR 0035)."""

from app.models.fact_check import Claim, ClaimResult, FactCheckResponse, Verdict
from app.models.review import AgentResult, Issue, ReviewResponse
from app.services.review_reads import ReviewFindings, count_findings
from app.services.review_titles import MAX_TITLE, derive_title


def test_short_first_line_without_full_stop_is_the_headline() -> None:
    text = "Vitamin D and respiratory infections\n\nVitamin D reduces the risk. More text."
    assert derive_title(text) == "Vitamin D and respiratory infections"


def test_markdown_heading_marks_are_dropped() -> None:
    assert derive_title("# Coffee and mortality\nCoffee is linked to longer life.") == (
        "Coffee and mortality"
    )


def test_otherwise_the_first_sentence() -> None:
    text = "Statins reduce cardiovascular events. They are widely prescribed."
    assert derive_title(text) == "Statins reduce cardiovascular events."
    # A single line is never treated as a headline, even without a full stop.
    assert derive_title("Antibiotics do not treat viral infections") == (
        "Antibiotics do not treat viral infections"
    )


def test_long_sentences_are_cut_at_a_word_boundary() -> None:
    text = "A " + "very " * 30 + "long opening sentence. Next."
    title = derive_title(text)
    assert len(title) <= MAX_TITLE
    assert title.endswith("…")
    assert not title[:-1].endswith(" ")
    assert text.startswith(title[:-1])


def test_blank_drafts_get_a_placeholder() -> None:
    assert derive_title("  \n ") == "Untitled draft"


def _claim(claim_id: str, label: str, *, needs_review: bool = False) -> ClaimResult:
    return ClaimResult(
        claim=Claim(id=claim_id, text="x", source_sentence="x"),
        verdict=Verdict(label=label, explanation="", citations=[]),  # type: ignore[arg-type]
        needs_review=needs_review,
    )


def test_each_claim_counts_once() -> None:
    issue = Issue(type="t", text="x", issue="i", suggestion="s")
    results = ReviewResponse(
        grammar_result=AgentResult(score=90, issues=[issue], summary=""),
        style_result=AgentResult(score=80, issues=[issue, issue], summary=""),
        fact_check_result=FactCheckResponse(
            results=[
                _claim("c1", "supported"),
                _claim("c2", "contradicted", needs_review=True),
                _claim("c3", "not_enough_info"),
                _claim("c4", "supported", needs_review=True),
            ]
        ),
    )
    assert count_findings(results) == ReviewFindings(
        supported=1, contradicted=1, needs_review=2, style=2, grammar=1
    )
    assert count_findings(None) is None
