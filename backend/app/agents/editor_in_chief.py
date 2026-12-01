"""Write a short handoff based on the review's structured findings."""

import json

from pydantic import BaseModel, Field

from app.agents.base import BaseAgent
from app.llm.base import LLMResponse
from app.models.review import EditorialBrief, ReviewSection


class EditorSummary(BaseModel):
    summary: str = Field(min_length=1, description="One short paragraph for the editor.")


class EditorInChief(BaseAgent[EditorSummary]):
    name = "editor_in_chief"
    prompt_version = "1"
    output_schema = EditorSummary
    slots = ("findings",)

    async def summarize(
        self, brief: EditorialBrief, failed_sections: dict[ReviewSection, str]
    ) -> LLMResponse[EditorSummary]:
        return await self.run(
            findings=json.dumps(
                {"brief": brief.model_dump(mode="json"), "failed_sections": failed_sections},
                ensure_ascii=False,
            )
        )
