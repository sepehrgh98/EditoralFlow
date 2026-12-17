"""Load the SciFact development answer key and the fixed quick-run sample."""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Self

from pydantic import BaseModel, Field, model_validator

from app.core.config import DEFAULT_CORPUS_PATH
from app.models.fact_check import Label

DEV_PATH = DEFAULT_CORPUS_PATH.with_name("claims_dev.jsonl")
DEV100_IDS_PATH = Path(__file__).parents[1] / "data" / "dev100_ids.json"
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


class ParagraphSentence(BaseModel):
    text: str = Field(min_length=1)
    scifact_id: int | None = None
    label: Label | None = None


class ParagraphRecord(BaseModel):
    id: str = Field(min_length=1)
    sentences: list[ParagraphSentence] = Field(min_length=1)


@dataclass(frozen=True)
class Paragraph:
    id: str
    text: str
    claims: tuple[SciFactClaim, ...]


PARAGRAPHS_PATH = DEV100_IDS_PATH.with_name("paragraphs.jsonl")


def load_paragraphs(dev: list[SciFactClaim], path: Path = PARAGRAPHS_PATH) -> list[Paragraph]:
    by_id = {claim.id: claim for claim in dev}
    paragraphs: list[Paragraph] = []
    seen: set[str] = set()
    with path.open(encoding="utf-8") as source:
        for line_number, line in enumerate(source, start=1):
            try:
                record = ParagraphRecord.model_validate_json(line)
                if record.id in seen:
                    raise ValueError(f"duplicate paragraph ID {record.id}")
                gold: list[SciFactClaim] = []
                for sentence in record.sentences:
                    if sentence.scifact_id is None:
                        if sentence.label is not None:
                            raise ValueError("label requires a SciFact ID")
                        continue
                    claim = by_id[sentence.scifact_id]
                    if sentence.label != claim.label:
                        raise ValueError(f"wrong label for SciFact claim {claim.id}")
                    gold.append(claim)
                if not gold or len(gold) == len(record.sentences):
                    raise ValueError("paragraph must mix claims and filler")
                seen.add(record.id)
                text = " ".join(sentence.text for sentence in record.sentences)
                paragraphs.append(Paragraph(record.id, text, tuple(gold)))
            except (KeyError, ValueError) as exc:
                raise ValueError(f"{path}:{line_number}: invalid paragraph: {exc}") from exc
    return paragraphs


GrammarErrorKind = Literal["agreement", "tense", "article", "spelling"]
GRAMMAR_CASES_PATH = DEV100_IDS_PATH.with_name("grammar_cases.jsonl")


class GrammarEdit(BaseModel):
    kind: GrammarErrorKind
    start: int = Field(ge=0)
    end: int = Field(gt=0)
    incorrect: str = Field(min_length=1)
    correction: str = Field(min_length=1)


class GrammarCase(BaseModel):
    id: str = Field(min_length=1)
    source_doc_id: str
    source_sentence_index: int = Field(ge=0)
    original: str = Field(min_length=1)
    text: str = Field(min_length=1)
    edit: GrammarEdit | None = None

    @model_validator(mode="after")
    def validate_edit(self) -> Self:
        edit = self.edit
        if edit is None:
            if self.text != self.original:
                raise ValueError("clean case must match its original sentence")
            return self
        if (
            edit.end != edit.start + len(edit.incorrect)
            or self.text[edit.start : edit.end] != edit.incorrect
            or edit.incorrect == edit.correction
            or self.text[: edit.start] + edit.correction + self.text[edit.end :] != self.original
        ):
            raise ValueError("recorded edit must restore the original sentence")
        return self


def load_grammar_cases(path: Path = GRAMMAR_CASES_PATH) -> list[GrammarCase]:
    cases: list[GrammarCase] = []
    seen: set[str] = set()
    with path.open(encoding="utf-8") as source:
        for line_number, line in enumerate(source, start=1):
            try:
                case = GrammarCase.model_validate_json(line)
                if case.id in seen:
                    raise ValueError(f"duplicate grammar case ID {case.id}")
                seen.add(case.id)
                cases.append(case)
            except ValueError as exc:
                raise ValueError(f"{path}:{line_number}: invalid grammar case: {exc}") from exc
    return cases


STYLE_GUIDE_CASES_PATH = DEV100_IDS_PATH.with_name("style_guide_cases.jsonl")


class StyleGuideCase(BaseModel):
    id: str
    original: str
    text: str
    rule_id: str | None = None

    @model_validator(mode="after")
    def validate_planted_edit(self) -> Self:
        if (self.text != self.original) != (self.rule_id is not None):
            raise ValueError("Only a changed sentence can have a planted rule violation.")
        return self


def load_style_guide_cases(path: Path = STYLE_GUIDE_CASES_PATH) -> list[StyleGuideCase]:
    return [
        StyleGuideCase.model_validate_json(line)
        for line in path.read_text(encoding="utf-8").splitlines()
    ]
