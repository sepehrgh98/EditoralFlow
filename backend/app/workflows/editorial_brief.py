"""Build the editor's counts and actionable items directly from prepared results."""

from app.models.review import ClaimTask, EditorialBrief, EditorialCounts, StyleTask
from app.workflows.state import ReviewState, ReviewUpdate


def build_editorial_brief(state: ReviewState) -> ReviewUpdate:
    facts = state.get("fact_check_result")
    style = state.get("style_guide_result")
    grouped = state.get("grouped_findings", [])
    contradicted = 0
    needs_review = 0
    items: list[ClaimTask | StyleTask] = []
    if facts is not None:
        for result in facts.results:
            is_contradicted = result.verdict.label == "contradicted"
            contradicted += int(is_contradicted)
            needs_review += int(result.needs_review)
            if is_contradicted or result.needs_review:
                items.append(
                    ClaimTask(
                        claim_id=result.claim.id,
                        text=result.claim.text,
                        contradicted=is_contradicted,
                        needs_review=result.needs_review,
                    )
                )
    if style is not None:
        items.extend(
            StyleTask(issue_index=index, rule_id=issue.rule.rule_id, text=issue.text)
            for index, issue in enumerate(style.issues)
            if f"style:{index}" not in grouped
        )

    return {
        "editorial_brief": EditorialBrief(
            counts=EditorialCounts(
                contradicted_claims=contradicted if facts is not None else None,
                claims_needing_review=needs_review if facts is not None else None,
                style_violations=(
                    len(style.issues) - sum(ref.startswith("style:") for ref in grouped)
                    if style is not None
                    else None
                ),
                grouped_findings=len(grouped),
            ),
            items=items,
        )
    }
