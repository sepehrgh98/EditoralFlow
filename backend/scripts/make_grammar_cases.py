"""Regenerate the committed grammar cases from the SciFact corpus installed by make data."""

import argparse
import re
from pathlib import Path
from random import Random

from app.retrieval.corpus import Corpus, CorpusError, load_corpus
from evals.core.datasets import GRAMMAR_CASES_PATH, GrammarCase, GrammarEdit, GrammarErrorKind

SEED = 42
CASES_PER_KIND = 4
type Source = tuple[str, int]
type CandidateEdit = tuple[str, int, str, str]

# Review these source sentences before adding candidates. Each replacement should
# introduce one unambiguous error while leaving the rest of the sentence intact.
EDIT_CANDIDATES: dict[GrammarErrorKind, tuple[CandidateEdit, ...]] = {
    "agreement": (
        ("8596837", 5, "were", "was"),
        ("12471115", 6, "were", "was"),
        ("52925737", 9, "was", "were"),
        ("22123421", 9, "was", "were"),
        ("38793927", 4, "was", "were"),
    ),
    "tense": (
        ("7875158", 0, "previously observed", "previously observe"),
        ("36653415", 2, "previously reported", "previously report"),
        ("1630949", 1, "previously described", "previously describe"),
        ("24575065", 13, "was", "is"),
        ("4883040", 1, "were", "are"),
    ),
    "article": (
        ("8426046", 0, "an important", "a important"),
        ("37205685", 4, "a new", "an new"),
        ("35543846", 8, "an important", "a important"),
        ("6280907", 7, "a new", "an new"),
        ("18174210", 13, "an increased", "a increased"),
    ),
    "spelling": (
        ("4687948", 8, "significant", "signficant"),
        ("17097974", 13, "production", "produciton"),
        ("1428840", 6, "patients", "pateints"),
        ("7925817", 7, "structural", "strucutral"),
        ("37592824", 1, "monitoring", "monitroing"),
    ),
}
CLEAN_CANDIDATES: tuple[Source, ...] = (
    ("16180601", 4),
    ("28894097", 3),
    ("34481589", 2),
    ("40087494", 1),
    ("39128592", 1),
)


def source_sentence(corpus: Corpus, doc_id: str, index: int) -> str:
    document = corpus.get(doc_id)
    if document is None or not 0 <= index < len(document.sentences):
        raise ValueError(f"SciFact sentence {doc_id}:{index} is missing")
    return document.sentences[index]


def inject(kind: GrammarErrorKind, original: str, correction: str, incorrect: str) -> GrammarEdit:
    matches = list(re.finditer(rf"\b{re.escape(correction)}\b", original))
    if len(matches) != 1:
        raise ValueError(f"Expected one occurrence of {correction!r} in {original!r}")
    start = matches[0].start()
    return GrammarEdit(
        kind=kind,
        start=start,
        end=start + len(incorrect),
        incorrect=incorrect,
        correction=correction,
    )


def generate_cases(corpus: Corpus, seed: int = SEED) -> list[GrammarCase]:
    rng = Random(seed)
    cases = []
    for kind, candidates in EDIT_CANDIDATES.items():
        for doc_id, index, correction, incorrect in rng.sample(candidates, CASES_PER_KIND):
            original = source_sentence(corpus, doc_id, index)
            edit = inject(kind, original, correction, incorrect)
            text = original[: edit.start] + incorrect + original[edit.start + len(correction) :]
            cases.append(
                GrammarCase(
                    id=f"{doc_id}:{index}",
                    source_doc_id=doc_id,
                    source_sentence_index=index,
                    original=original,
                    text=text,
                    edit=edit,
                )
            )
    for doc_id, index in rng.sample(CLEAN_CANDIDATES, CASES_PER_KIND):
        original = source_sentence(corpus, doc_id, index)
        cases.append(
            GrammarCase(
                id=f"{doc_id}:{index}",
                source_doc_id=doc_id,
                source_sentence_index=index,
                original=original,
                text=original,
            )
        )
    rng.shuffle(cases)
    return cases


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=GRAMMAR_CASES_PATH)
    args = parser.parse_args()
    try:
        cases = generate_cases(load_corpus())
    except (CorpusError, ValueError) as exc:
        parser.error(str(exc))
    args.output.write_text(
        "".join(case.model_dump_json(exclude_none=True) + "\n" for case in cases),
        encoding="utf-8",
    )
    print(f"Wrote {len(cases)} grammar cases to {args.output}")


if __name__ == "__main__":
    main()
