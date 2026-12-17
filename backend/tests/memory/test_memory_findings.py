import pytest

from app.memory.findings import (
    finding_place,
    grammar_category,
    kept_by_revision,
    review_findings,
)
from app.models.review import (
    AgentResult,
    EditorialReviewResponse,
    Issue,
    StyleGuideIssue,
    StyleGuideResult,
    StyleRuleCitation,
    StyleTask,
)
from app.workflows.editorial_brief import build_editorial_brief
from app.workflows.review_revisions import revision_targets
from app.workflows.state import ReviewState
from evals.fixtures.memory import load_memory_cases


def issue(text: str, suggestion: str, kind: str = "grammar") -> Issue:
    return Issue(type=kind, text=text, issue="Reason.", suggestion=suggestion)


def test_scripted_eval_findings_get_their_expected_category_and_place() -> None:
    for case in load_memory_cases():
        found = review_findings(case.review.draft, case.review.results)
        assert {ref: (item.category, item.place) for ref, item in found.items()} == {
            ref: (item.category, item.place) for ref, item in case.findings.items()
        }


@pytest.mark.parametrize(
    ("text", "suggestion", "kind"),
    [
        ("red, blue", "red; blue", "punctuation"),  # A list, not two clauses
        ("The cat sat, the dog ran", "The cats sat; the dog ran", "punctuation"),  # Two changes
        ("their results", "there results", "grammar"),  # Not a recognised change
        ("the methods was used", "The methods were used in the final analysis.", "grammar"),
        ("the end", "the end.", "punctuation"),
        ("the same", "The same", "grammar"),
        ("", "", "grammar"),
    ],
)
def test_unrecognised_changes_stay_unclassified(text: str, suggestion: str, kind: str) -> None:
    assert grammar_category(issue(text, suggestion, kind)) is None


def test_place_is_unknown_when_the_words_are_missing_or_in_two_kinds_of_place() -> None:
    draft = "Rates higher\n\nShe said “rates higher again” today. The cost is higher."
    assert finding_place(draft, "Rates higher") == "headline"
    assert finding_place(draft, "rates higher again") == "quote"
    assert finding_place(draft, "cost is higher") == "body"
    assert finding_place(draft, "higher") is None
    assert finding_place(draft, "absent") is None


def test_revision_skips_dismissed_findings_and_reports_changed_ones_as_kept() -> None:
    draft = "The tests was late. The report were short. A third sentence."
    results = EditorialReviewResponse(
        grammar_result=AgentResult(
            score=80,
            summary="Two errors.",
            issues=[issue("tests was", "tests were"), issue("report were", "report was")],
        )
    )
    [target] = revision_targets(draft, results, {"grammar:0"})
    assert draft[target.start : target.end] == "The report were short."
    assert revision_targets(draft, results, {"grammar:0", "grammar:1"}) == []

    revised = draft.replace("report were", "report was")
    assert [item.ref for item in kept_by_revision(draft, revised, results, ())] == ["grammar:1"]
    assert kept_by_revision(draft, revised, results, {"grammar:1"}) == []


def test_brief_leaves_out_grouped_findings_but_counts_them() -> None:
    rule = StyleRuleCitation(rule_id="STYLE-002", title="Use percent", text="Write percent.")
    issues = [
        StyleGuideIssue(**issue(text, "percent", "style").model_dump(), rule=rule)
        for text in ("25%", "40%")
    ]
    state: ReviewState = {
        "article": "25% and 40%",
        "style_guide_result": StyleGuideResult(score=80, issues=issues, summary="Two."),
        "grouped_findings": ["grammar:0", "style:0"],
    }  # type: ignore[typeddict-item]
    brief = build_editorial_brief(state).get("editorial_brief")
    assert brief is not None
    assert brief.counts.style_violations == 1
    assert brief.counts.grouped_findings == 2
    [task] = brief.items
    assert isinstance(task, StyleTask) and task.issue_index == 1
