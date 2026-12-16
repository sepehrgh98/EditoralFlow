"""Saved-review assistant request, answer, and history."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.llm.base import Usage
from app.models.connector_actions import ProposalCard, ProposalDraft
from app.models.fact_check import Citation


class AssistantQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=1, max_length=4_000)

    @field_validator("question")
    @classmethod
    def strip_question(cls, value: str) -> str:
        if not (question := value.strip()):
            raise ValueError("Question must not be blank.")
        return question


class OutsideSource(BaseModel):
    app: str
    title: str
    url: str


class OutsideReference(OutsideSource):
    label: str


class PreferenceCard(BaseModel):
    quote: str
    remembered: bool = False


class AssistantAnswer(BaseModel):
    suggestion: str | None = Field(default=None, exclude=True)
    memory_note: str = ""
    answer: str
    citations: list[Citation]
    tools_used: list[str]
    tool_calls: int
    usage: list[Usage]
    removed_citations: int
    outside_references: list[OutsideReference] = Field(default_factory=list)
    outside_apps: list[str] = Field(default_factory=list)
    outside_context: bool = False
    outside_instruction_warnings: list[str] = Field(default_factory=list)
    proposal_drafts: list[ProposalDraft] = Field(default_factory=list, exclude=True)


class AssistantExchange(BaseModel):
    preference: PreferenceCard | None = None
    id: int
    question: str
    response: AssistantAnswer
    created_at: datetime
    proposals: list[ProposalCard] = Field(default_factory=list)
