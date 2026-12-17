import json
from collections import Counter
from pathlib import Path

import pytest

from app.agents.grammar import GrammarAgent
from app.models.review import Issue
from app.retrieval.corpus import Corpus, Document
from evals.core.datasets import GrammarCase, GrammarEdit, load_grammar_cases
from evals.runners.grammar import evaluate_grammar, matches_edit
from scripts.make_grammar_cases import CLEAN_CANDIDATES, EDIT_CANDIDATES, generate_cases
from tests.support.fakes import FakeLLM

ARTICLE_CASE = GrammarCase(
    id="edited",
    source_doc_id="a",
    source_sentence_index=0,
    original="This is an important result.",
    text="This is a important result.",
    edit=GrammarEdit(
        kind="article", start=8, end=19, incorrect="a important", correction="an important"
    ),
)
CLEAN_CASE = GrammarCase(
    id="clean",
    source_doc_id="a",
    source_sentence_index=1,
    original="This is an important result.",
    text="This is an important result.",
)


def issue(text: str, suggestion: str) -> Issue:
    return Issue(type="grammar", text=text, issue="An incorrect article.", suggestion=suggestion)


def test_match_accepts_short_and_contextual_edits() -> None:
    assert matches_edit(ARTICLE_CASE, issue("a important", "an important"))
    assert matches_edit(ARTICLE_CASE, issue("a", "an"))
    assert matches_edit(ARTICLE_CASE, issue("is a important result", "is an important result"))
    assert not matches_edit(ARTICLE_CASE, issue("a important", "the important"))
    assert not matches_edit(ARTICLE_CASE, issue("a", "an "))
    assert not matches_edit(CLEAN_CASE, issue("an", "a"))


def test_loader_rejects_a_bad_offset(tmp_path: Path) -> None:
    path = tmp_path / "grammar.jsonl"
    path.write_text(ARTICLE_CASE.model_dump_json(), encoding="utf-8")
    assert load_grammar_cases(path) == [ARTICLE_CASE]

    row = json.loads(path.read_text(encoding="utf-8"))
    row["edit"]["start"] += 1
    path.write_text(json.dumps(row), encoding="utf-8")
    with pytest.raises(ValueError, match="recorded edit must restore the original"):
        load_grammar_cases(path)


def test_seeded_generation_is_repeatable_and_balanced() -> None:
    sentences: dict[str, list[str]] = {}
    sources = [
        (doc_id, index, f"Example containing {correction}.")
        for candidates in EDIT_CANDIDATES.values()
        for doc_id, index, correction, _ in candidates
    ]
    sources += [(doc_id, index, "Clean example.") for doc_id, index in CLEAN_CANDIDATES]
    for doc_id, index, sentence in sources:
        if doc_id not in sentences:
            sentences[doc_id] = ["Unused."] * (1 + index)
        elif len(sentences[doc_id]) <= index:
            sentences[doc_id].extend(["Unused."] * (1 + index - len(sentences[doc_id])))
        sentences[doc_id][index] = sentence
    corpus = Corpus(
        [
            Document(doc_id=doc_id, title="Example", sentences=text)
            for doc_id, text in sentences.items()
        ]
    )

    cases = generate_cases(corpus)
    assert generate_cases(corpus) == cases
    assert generate_cases(corpus, seed=109) != cases
    assert Counter(case.edit.kind if case.edit else "clean" for case in cases) == {
        "agreement": 4,
        "tense": 4,
        "article": 4,
        "spelling": 4,
        "clean": 4,
    }


async def test_grammar_counts_duplicate_and_clean_reports_as_unmatched() -> None:
    fix = issue("a", "an")
    false_positive = issue("an", "a")
    llm = FakeLLM(
        [
            {"score": 95, "issues": [fix.model_dump(), fix.model_dump()], "summary": "One fix."},
            {"score": 95, "issues": [false_positive.model_dump()], "summary": "One fix."},
        ]
    )
    result = await evaluate_grammar(GrammarAgent(llm), [ARTICLE_CASE, CLEAN_CASE])
    assert result["metrics"] == {"precision": 1 / 3, "recall": 1.0}
    assert result["clean_cases_with_reports"] == 1
    assert result["errors"] == [
        {
            "case_id": "edited",
            "text": ARTICLE_CASE.text,
            "missed_edit": None,
            "unmatched_issues": [fix.model_dump()],
        },
        {
            "case_id": "clean",
            "text": CLEAN_CASE.text,
            "missed_edit": None,
            "unmatched_issues": [false_positive.model_dump()],
        },
    ]


async def test_grammar_lists_missed_edits() -> None:
    llm = FakeLLM([{"score": 100, "issues": [], "summary": "No issues."}])
    result = await evaluate_grammar(GrammarAgent(llm), [ARTICLE_CASE])
    assert result["metrics"] == {"precision": 0.0, "recall": 0.0}
    assert ARTICLE_CASE.edit is not None
    assert result["errors"] == [
        {
            "case_id": "edited",
            "text": ARTICLE_CASE.text,
            "missed_edit": ARTICLE_CASE.edit.model_dump(),
            "unmatched_issues": [],
        }
    ]
