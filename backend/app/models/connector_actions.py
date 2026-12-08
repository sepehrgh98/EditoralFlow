"""Private drafts, stored approval state, and the editor-facing action card."""

import json
from datetime import datetime
from typing import Literal
from unicodedata import category
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, JsonValue

MAX_ARGUMENT_CHARS = 65_536

type ProposalStatus = Literal[
    "pending", "running", "succeeded", "unconfirmed", "dismissed", "expired"
]


class ProposalDraft(BaseModel):
    owner: UUID | None
    connection_id: UUID
    app: str
    tool: str
    fingerprint: str
    read_only_hint: bool
    arguments_json: str
    read_private_content: bool = False


class ProposalCard(BaseModel):
    id: UUID
    app: str
    tool: str
    arguments_json: str
    expires_at: datetime
    status: ProposalStatus
    leak_warning: bool
    token: str | None = None


class ProposalApproval(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: str = Field(pattern=r"^[0-9a-f]{64}$")


class ProposalEdit(ProposalApproval):
    arguments_json: str = Field(min_length=2, max_length=MAX_ARGUMENT_CHARS)


def canonical_arguments(arguments: dict[str, JsonValue]) -> str:
    try:
        text = json.dumps(arguments, sort_keys=True, indent=2, ensure_ascii=False, allow_nan=False)
        text = "".join(
            json.dumps(char, ensure_ascii=True)[1:-1] if category(char) in {"Cf", "Cs"} else char
            for char in text
        )
    except (TypeError, ValueError, RecursionError):
        raise ValueError("Tool arguments must be a valid JSON object.") from None
    if len(text) > MAX_ARGUMENT_CHARS:
        raise ValueError("Tool arguments are too large to show in full.")
    return text


def edited_arguments(text: str) -> str:
    def unique_keys(items: list[tuple[str, JsonValue]]) -> dict[str, JsonValue]:
        values = dict(items)
        if len(values) != len(items):
            raise ValueError("Tool arguments contain a duplicate key.")
        return values

    try:
        arguments = json.loads(text, object_pairs_hook=unique_keys)
    except (ValueError, RecursionError):
        raise ValueError("Enter a JSON object with unique argument names.") from None
    if not isinstance(arguments, dict):
        raise ValueError("Enter a JSON object with unique argument names.")
    return canonical_arguments(arguments)
