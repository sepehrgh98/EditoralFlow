"""Score the production grammar agent against known sentence edits."""

from collections.abc import Sequence

from app.agents.finding_critic import FindingCritic
from app.agents.grammar import GrammarAgent
from app.models.review import Issue
from evals.core.datasets import GrammarCase
from evals.core.langsmith_upload import EvalExample
from evals.core.progress import report_progress


def matches_edit(case: GrammarCase, issue: Issue) -> bool:
    edit = case.edit
    if edit is None or not issue.text:
        return False
    start = case.text.find(issue.text)
    while start != -1:
        end = start + len(issue.text)
        if (
            start < edit.end
            and end > edit.start
            and case.text[:start] + issue.suggestion + case.text[end:] == case.original
        ):
            return True
        start = case.text.find(issue.text, start + 1)
    return False


async def evaluate_grammar(
    agent: GrammarAgent,
    cases: Sequence[GrammarCase],
    *,
    critic: FindingCritic | None = None,
    examples: list[EvalExample] | None = None,
) -> dict[str, object]:
    found = 0
    planted = 0
    reported = 0
    clean_with_reports = 0
    by_kind = {
        kind: {"planted": 0, "found": 0} for kind in ("agreement", "tense", "article", "spelling")
    }
    errors = []
    for completed, case in enumerate(cases, start=1):
        response = await agent.review(case.text)
        result = response.content
        if critic is not None:
            result, _usage = await critic.filter(case.text, response, "grammar")
        issues = result.issues
        reported += len(issues)
        if case.edit is None and issues:
            clean_with_reports += 1
        matched = next(
            (index for index, issue in enumerate(issues) if matches_edit(case, issue)), None
        )
        missed = case.edit is not None and matched is None
        if case.edit is not None:
            planted += 1
            by_kind[case.edit.kind]["planted"] += 1
            if not missed:
                found += 1
                by_kind[case.edit.kind]["found"] += 1
        unmatched = [
            issue.model_dump(mode="json") for index, issue in enumerate(issues) if index != matched
        ]
        if examples is not None:
            scores = {"grammar.precision": int(matched is not None) / len(issues)} if issues else {}
            if case.edit is not None:
                scores["grammar.recall"] = float(not missed)
            examples.append(
                {
                    "inputs": {"example_id": f"grammar:{case.id}", "sentence": case.text},
                    "reference": {
                        "original": case.original,
                        "edit": (case.edit.model_dump(mode="json") if case.edit else None),
                    },
                    "outputs": result.model_dump(mode="json"),
                    "scores": scores,
                }
            )
        if missed or unmatched:
            errors.append(
                {
                    "case_id": case.id,
                    "text": case.text,
                    "missed_edit": case.edit.model_dump(mode="json")
                    if missed and case.edit
                    else None,
                    "unmatched_issues": unmatched,
                }
            )
        await report_progress("grammar", completed, len(cases))

    return {
        "planted_errors": planted,
        "found_errors": found,
        "reported_issues": reported,
        "clean_cases": len(cases) - planted,
        "clean_cases_with_reports": clean_with_reports,
        "metrics": {
            "precision": found / reported if reported else 0.0,
            "recall": found / planted if planted else 0.0,
        },
        "by_error_type": by_kind,
        "errors": errors,
    }
