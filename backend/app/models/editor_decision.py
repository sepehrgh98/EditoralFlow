"""Editor decisions for saved reviews."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.models.fact_check import Label

type Nonblank = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
type DecisionStatus = Literal["approved", "rejected", "revising"]
MAX_REVISION_ROUNDS = 3


class ClaimOverride(BaseModel):
    claim_id: Nonblank
    label: Label
    reason: Nonblank


class ApproveDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["approve"]
    editor_name: Nonblank
    overrides: list[ClaimOverride] = Field(default_factory=list)

    @model_validator(mode="after")
    def require_distinct_claims(self) -> "ApproveDecision":
        ids = [item.claim_id for item in self.overrides]
        if len(ids) != len(set(ids)):
            raise ValueError("Each claim may be overridden only once.")
        return self


class RejectDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["reject"]
    editor_name: Nonblank
    reason: Nonblank


class SendBackDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["send_back"]
    editor_name: Nonblank
    notes: Nonblank


type EditorDecision = Annotated[
    ApproveDecision | RejectDecision | SendBackDecision, Field(discriminator="action")
]


class RecordedDecision(BaseModel):
    id: int
    review_id: UUID
    version: int
    action: Literal["approve", "reject", "send_back"]
    editor_name: str
    notes: str | None
    overrides: list[ClaimOverride]
    created_at: datetime

    def to_decision(self) -> EditorDecision:
        if self.action == "approve":
            return ApproveDecision(
                action="approve", editor_name=self.editor_name, overrides=self.overrides
            )
        assert self.notes is not None
        if self.action == "send_back":
            return SendBackDecision(
                action="send_back", editor_name=self.editor_name, notes=self.notes
            )
        return RejectDecision(action="reject", editor_name=self.editor_name, reason=self.notes)
