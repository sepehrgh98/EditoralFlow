"""Score the saved-review Style agent against paired clean and altered sentences."""

from collections.abc import Sequence

from app.agents.finding_critic import FindingCritic
from app.agents.style_guide import StyleGuideAgent
from evals.core.datasets import StyleGuideCase
from evals.core.langsmith_upload import EvalExample
from evals.core.progress import report_progress


async def evaluate_style_guide(
    agent: StyleGuideAgent,
    cases: Sequence[StyleGuideCase],
    *,
    critic: FindingCritic | None = None,
    examples: list[EvalExample] | None = None,
) -> dict[str, object]:
    matched = reported = planted = 0
    errors = []
    for completed, case in enumerate(cases, start=1):
        response = await agent.review(case.text)
        result = response.content
        if critic is not None:
            result, _usage = await critic.filter(case.text, response, "style")
        predicted = {issue.rule.rule_id for issue in result.issues}
        expected = {case.rule_id} if case.rule_id is not None else set()
        hits = len(expected & predicted)
        matched += hits
        reported += len(predicted)
        planted += len(expected)
        if expected != predicted:
            errors.append(
                {
                    "case_id": case.id,
                    "text": case.text,
                    "missing_rule_ids": sorted(expected - predicted),
                    "unexpected_rule_ids": sorted(predicted - expected),
                }
            )
        if examples is not None:
            examples.append(
                {
                    "inputs": {"example_id": f"style_guide:{case.id}", "sentence": case.text},
                    "reference": {"original": case.original, "rule_ids": sorted(expected)},
                    "outputs": result.model_dump(mode="json"),
                    "scores": {"style_guide.rule_id_match": float(expected == predicted)},
                }
            )
        await report_progress("style_guide", completed, len(cases))
    return {
        "planted_rule_violations": planted,
        "matched_rule_ids": matched,
        "reported_rule_ids": reported,
        "metrics": {
            "precision": matched / reported if reported else 0.0,
            "recall": matched / planted if planted else 0.0,
        },
        "errors": errors,
    }
