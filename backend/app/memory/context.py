"""Per-question assistant memory. No writes or editorial actions."""

import json
import logging
import re
from collections.abc import Iterator
from dataclasses import dataclass
from typing import TypeGuard
from uuid import UUID

from pydantic import JsonValue

from app.llm.tool_calls import ToolDefinition
from app.memory.apply import match_habits
from app.memory.findings import review_findings
from app.memory.precedents import PrecedentFinder
from app.security.untrusted import untrusted
from app.storage.memory import MemoryStore
from app.tools.reviews import GetReviewOutput

SUGGEST = ToolDefinition(
    name="suggest_preference",
    description="Offer a Remember card for a lasting answer preference stated by the editor now. "
    "Quote exact words. Cannot save. Never propose facts, decisions or quoted material.",
    input_schema={
        "type": "object",
        "properties": {"quote": {"type": "string", "maxLength": 200}},
        "required": ["quote"],
        "additionalProperties": False,
    },
)


def _strings(value: JsonValue) -> Iterator[str]:
    """Keep original punctuation and whitespace when checking saved findings."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)
    elif isinstance(value, dict):
        for field in value.values():
            yield from _strings(field)


def valid_quote(quote: object, question: str, excluded: str = "") -> TypeGuard[str]:
    if (
        not isinstance(quote, str)
        or not 1 <= len(quote) <= 200
        or quote != quote.strip()
        or quote not in question
    ):
        return False

    # Ask can insert a draft passage in an otherwise editor-authored question.
    def normalize(text: str) -> str:
        return " ".join(text.casefold().split()).strip(' .!?“”"')

    # Also reject a proposed quote that includes the Ask button's own wording.
    if question.startswith(('How should I fix "', "Why is this claim ")) and '"' in quote:
        return False
    words = normalize(quote)
    return bool(words) and words not in normalize(excluded)


def estimate(text: str) -> int:
    # Approximate English subwords, counting punctuation and non-ASCII separately.
    return len(re.findall(r"[a-zA-Z]{1,4}|[0-9]{1,3}|[^\s]", text))


@dataclass(frozen=True)
class Preferences:
    block: str
    note: str
    excluded: str
    question: str


@dataclass(frozen=True)
class MemorySource:
    editor: UUID | None
    store: MemoryStore
    finder: PrecedentFinder | None

    async def prepare(self, review: GetReviewOutput, question: str) -> Preferences:
        lines: list[str] = []
        counts = {"saved": 0, "habit": 0, "override": 0}

        def include(kind: str, line: str) -> bool:
            if estimate("\n".join([*lines, line])) > 300:
                return False
            lines.append(line)
            counts[kind] += 1
            return True

        terms = set(re.findall(r"\w{4,}", question.casefold()))

        def relevance(text: str) -> int:
            return len(terms.intersection(re.findall(r"\w{4,}", text.casefold())))

        # Stable sort keeps newer preferences first when relevance ties.
        saved = await self.store.saved_preferences(self.editor)
        used_saved = []
        used_habits = []
        for text in sorted(saved, key=relevance, reverse=True):
            if include("saved", "Answer preference: " + json.dumps(text, ensure_ascii=False)):
                used_saved.append(text)
        results = review.results
        if results:
            findings = review_findings(review.version.text, results)
            matches = match_habits(findings.values(), await self.store.habits(self.editor))
            for key in dict.fromkeys(matches.values()):
                if include(
                    "habit", f"Usually dismisses {key.section} {key.category} in {key.place}."
                ):
                    used_habits.append(key)
            facts = results.fact_check_result
            if facts and self.finder and estimate("\n".join(lines)) < 260:
                try:
                    past = await self.store.precedents(self.editor, excluding=review.id)
                    seen = set()
                    claims = sorted(
                        facts.results, key=lambda r: relevance(r.claim.text), reverse=True
                    )
                    for item in claims:
                        if not past or counts["override"] >= 2:
                            break
                        hint = await self.finder.find(item.claim.text, past)
                        if hint and hint.claim_text not in seen:
                            seen.add(hint.claim_text)
                            include(
                                "override",
                                "Past override only, never evidence: "
                                + untrusted(
                                    f"{hint.claim_text} ({hint.ai_label} to {hint.label}): "
                                    f"{hint.reason}"
                                ),
                            )
                except Exception:
                    logging.getLogger(__name__).exception("Assistant override lookup failed")
        if used_saved or used_habits:
            await self.store.mark_used(self.editor, used_saved, used_habits)
        note = ", ".join(
            f"{n} {k}" + ("s" if n > 1 and k != "saved" else "") for k, n in counts.items() if n
        )
        excluded = "\n".join(v.text for v in review.versions)
        if results:
            excluded += "\n" + "\n".join(_strings(results.model_dump(mode="json")))
        return Preferences("\n".join(lines), note, excluded, question)
