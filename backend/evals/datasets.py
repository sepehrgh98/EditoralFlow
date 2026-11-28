"""Load the SciFact development answer key and the fixed quick-run sample."""

import json
from dataclasses import dataclass
from pathlib import Path

from app.core.config import DEFAULT_CORPUS_PATH
from app.models.fact_check import Label

DEV_PATH = DEFAULT_CORPUS_PATH.with_name("claims_dev.jsonl")
DEV100_IDS_PATH = Path(__file__).with_name("data") / "dev100_ids.json"
SCIFACT_LABELS: dict[str, Label] = {"SUPPORT": "supported", "CONTRADICT": "contradicted"}


@dataclass(frozen=True)
class SciFactClaim:
    id: int
    text: str
    label: Label
    evidence: dict[str, tuple[tuple[int, ...], ...]]


def load_scifact_dev(path: Path = DEV_PATH) -> list[SciFactClaim]:
    """Preserve alternative rationale sets and SciFact's zero-based sentence indices."""
    claims: list[SciFactClaim] = []
    seen_ids: set[int] = set()
    with path.open(encoding="utf-8") as source:
        for line_number, line in enumerate(source, start=1):
            try:
                record = json.loads(line)
                claim_id = record["id"]
                if claim_id in seen_ids:
                    raise ValueError(f"duplicate claim ID {claim_id}")
                labels: set[Label] = set()
                evidence: dict[str, tuple[tuple[int, ...], ...]] = {}
                for doc_id, rationales in record["evidence"].items():
                    labels.update(SCIFACT_LABELS[rationale["label"]] for rationale in rationales)
                    evidence[doc_id] = tuple(tuple(item["sentences"]) for item in rationales)
                if len(labels) > 1:
                    raise ValueError("conflicting evidence labels")
                label: Label = next(iter(labels)) if labels else "not_enough_info"
                claims.append(SciFactClaim(claim_id, record["claim"], label, evidence))
                seen_ids.add(claim_id)
            except (AttributeError, KeyError, TypeError, ValueError) as exc:
                raise ValueError(f"{path}:{line_number}: invalid SciFact claim: {exc}") from exc
    return claims


def select_dev100(
    claims: list[SciFactClaim], ids_path: Path = DEV100_IDS_PATH
) -> list[SciFactClaim]:
    """Select the committed sample in its recorded order."""
    ids = json.loads(ids_path.read_text(encoding="utf-8"))
    if (
        not isinstance(ids, list)
        or len(ids) != 100
        or any(type(claim_id) is not int for claim_id in ids)
        or len(set(ids)) != 100
    ):
        raise ValueError(f"{ids_path}: expected 100 distinct integer claim IDs")
    by_id = {claim.id: claim for claim in claims}
    missing = sorted(set(ids) - by_id.keys())
    if missing:
        raise ValueError(f"{ids_path}: claim IDs missing from SciFact dev: {missing}")
    return [by_id[claim_id] for claim_id in ids]
