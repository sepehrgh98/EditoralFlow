"""Request replacements only for the draft sentences selected by code."""

import json
import re
from dataclasses import dataclass

from pydantic import BaseModel, Field

from app.agents.base import BaseAgent
from app.llm.base import LLMOutputError, LLMResponse
from app.models.editor_decision import Nonblank


@dataclass(frozen=True)
class RevisionTarget:
    start: int
    end: int
    findings: tuple[str, ...]


class Replacement(BaseModel):
    sentence_id: int = Field(ge=1)
    text: Nonblank


class RevisionAnswer(BaseModel):
    replacements: list[Replacement] = Field(min_length=1)


_CONTACT = re.compile(r"(?:https?://|www\.)[^\s<>]+|[\w.+-]+@[\w.-]+\.[a-z]{2,}", re.I)


class ReviseAgent(BaseAgent[RevisionAnswer]):
    name = "revise"
    prompt_version = "1"
    output_schema = RevisionAnswer
    slots = ("notes", "targets")
    tier = "strong"

    async def revise(
        self, draft: str, notes: str, targets: list[RevisionTarget]
    ) -> LLMResponse[str]:
        response = await self.run(
            notes=notes,
            targets=json.dumps(
                [
                    {
                        "sentence_id": index,
                        "text": draft[target.start : target.end],
                        "findings": target.findings,
                    }
                    for index, target in enumerate(targets, start=1)
                ],
                ensure_ascii=False,
            ),
        )
        edits = response.content.replacements
        ids = {edit.sentence_id for edit in edits}
        if len(ids) != len(edits) or any(index > len(targets) for index in ids):
            raise LLMOutputError("Revision returned a duplicate or unknown sentence ID.")

        revised = draft
        for edit in sorted(edits, key=lambda item: item.sentence_id, reverse=True):
            target = targets[edit.sentence_id - 1]
            original = revised[target.start : target.end]
            if set(_CONTACT.findall(edit.text)) - set(_CONTACT.findall(original)):
                raise LLMOutputError("Revision introduced a new link or email address.")
            revised = revised[: target.start] + edit.text + revised[target.end :]
        if revised == draft:
            raise LLMOutputError("Revision did not change any flagged sentences.")
        return LLMResponse(content=revised, usage=response.usage)
