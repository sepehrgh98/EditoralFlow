"""Export approved editor overrides as claim-loop evaluation cases."""

from pathlib import Path

from pydantic import BaseModel

from app.models.fact_check import Label
from app.models.review import EditorialReviewResponse, ReviewResponse
from app.storage.checkpoints import open_review_checkpointer
from app.storage.reviews import ReviewRepository


class EditorOverrideCase(BaseModel):
    id: str
    text: str
    ai_label: Label
    label: Label
    reason: str


def load_editor_overrides(path: Path) -> list[EditorOverrideCase]:
    with path.open(encoding="utf-8") as source:
        return [EditorOverrideCase.model_validate_json(line) for line in source]


async def export_editor_overrides(database_url: str, output: Path) -> int:
    repository = ReviewRepository(database_url)
    cases: list[EditorOverrideCase] = []
    async with open_review_checkpointer(database_url) as saver:
        for job in await repository.list_reviews():
            if job.status != "approved":
                continue
            for decision in await repository.list_decisions(job.id):
                if decision.action != "approve" or not decision.overrides:
                    continue
                saved = await saver.aget({"configurable": {"thread_id": str(job.id)}})
                values = saved["channel_values"] if saved is not None else {}
                response = values.get("response")
                if (
                    decision.version != values.get("review_version", 1)
                    or not isinstance(response, (ReviewResponse, EditorialReviewResponse))
                    or response.fact_check_result is None
                ):
                    raise ValueError(f"Missing fact-check results for decision {decision.id}.")
                claims = {item.claim.id: item for item in response.fact_check_result.results}
                for override in decision.overrides:
                    original = claims.get(override.claim_id)
                    if original is None:
                        raise ValueError(
                            f"Decision {decision.id} has no saved claim {override.claim_id}."
                        )
                    cases.append(
                        EditorOverrideCase(
                            id=f"{job.id}:{decision.version}:{override.claim_id}",
                            text=original.claim.text,
                            ai_label=original.verdict.label,
                            label=override.label,
                            reason=override.reason,
                        )
                    )
    output.write_text("".join(f"{case.model_dump_json()}\n" for case in cases), encoding="utf-8")
    return len(cases)
