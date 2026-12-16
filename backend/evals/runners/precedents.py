"""Check the similarity cutoff for claim hints on labelled pairs, with the local reranker."""

from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

from app.memory.precedents import Precedent, PrecedentFinder

PAIRS_PATH = Path(__file__).parents[1] / "data" / "memory" / "claim_pairs.jsonl"


class ClaimPair(BaseModel):
    """`differs` is the same claim with another direction or number. It should still be shown."""

    id: str
    kind: Literal["reworded", "differs", "same_topic", "unrelated"]
    claim: str
    past_claim: str

    @property
    def hint_expected(self) -> bool:
        return self.kind in ("reworded", "differs")


def load_claim_pairs(path: Path = PAIRS_PATH) -> list[ClaimPair]:
    with path.open(encoding="utf-8") as source:
        return [ClaimPair.model_validate_json(line) for line in source]


async def evaluate_precedents(pairs: list[ClaimPair], finder: PrecedentFinder) -> dict[str, object]:
    missed: list[str] = []
    wrong: list[str] = []
    for pair in pairs:
        past = Precedent(
            UUID(int=0), pair.past_claim, "contradicted", "supported", "", datetime.now(UTC)
        )
        shown = await finder.find(pair.claim, [past]) is not None
        if shown != pair.hint_expected:
            (missed if pair.hint_expected else wrong).append(pair.id)
    expected = sum(pair.hint_expected for pair in pairs)
    return {
        "hints_expected": expected,
        "hints_shown": expected - len(missed),
        "pairs_without_hint": len(pairs) - expected,
        "wrong_hints": len(wrong),
        "missed_ids": missed,
        "wrong_ids": wrong,
    }
