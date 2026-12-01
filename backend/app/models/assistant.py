"""Saved-review assistant request, answer, and history."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.llm.base import Usage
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


class AssistantAnswer(BaseModel):
    answer: str
    citations: list[Citation]
    tools_used: list[str]
    tool_calls: int
    usage: list[Usage]
    removed_citations: int


class AssistantExchange(BaseModel):
    id: int
    question: str
    response: AssistantAnswer
    created_at: datetime
