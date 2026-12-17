import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import pytest

from app.agents.critic import CriticAnswer
from app.agents.query_rewriter import RewriteAnswer
from app.agents.verifier import VerdictAnswer, VerifierAnswer
from app.core.config import Settings
from app.retrieval.base import Passage, Retriever
from app.retrieval.corpus import Corpus, Document
from evals import __main__ as cli
from evals.core.datasets import SciFactClaim
from evals.experiments import verification_ablation as ablation
from tests.support.corpus import FIXTURE_CORPUS_PATH
from tests.support.fakes import FakeLLM

CLAIM = "The treatment works."
QUOTE = "The treatment improved outcomes."
ALTERNATIVES = ["treatment efficacy outcomes", "therapy trial response"]
ANSWER = {
    "explanation": "The trial found a benefit.",
    "sentence_numbers": [1],
    "label": "supported",
}


class RecordingRetriever(Retriever):
    def __init__(self) -> None:
        self.searches: list[tuple[str, int]] = []
        self.passage = Passage(
            document=Document(doc_id="1", title="Trial", sentences=[QUOTE, "Background" * 20]),
            score=1.0,
        )

    async def search(self, query: str, k: int = 3) -> list[Passage]:
        self.searches.append((query, k))
        return [self.passage]


def test_ablation_cli_separates_variants_and_resumes_completed_rows(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    answer_v3 = {**ANSWER, "confidence": 0.8}
    accept = {
        "holds": True,
        "evidence_sentences": [1],
        "reason": "The quoted result supports the claim.",
    }
    reject = {"holds": False, "evidence_sentences": [], "reason": "The quote is insufficient."}
    llm = FakeLLM(
        [
            ANSWER,
            answer_v3,
            answer_v3,
            reject,
            answer_v3,
            reject,
            {"queries": ALTERNATIVES},
            answer_v3,
            accept,
        ]
    )
    retriever = RecordingRetriever()
    scorecard_dir = tmp_path / "ablation"
    settings = Settings(
        llm_provider="ollama",
        retriever="bm25_rerank",
        context_token_budget=90,
        corpus_path=FIXTURE_CORPUS_PATH,
    )
    claims = [SciFactClaim(id=10, text=CLAIM, label="supported", evidence={})]

    @asynccontextmanager
    async def build_retriever(settings: Settings, corpus: Corpus) -> AsyncIterator[Retriever]:
        assert settings.retriever == "bm25_rerank"
        yield retriever

    monkeypatch.setattr(cli, "Settings", lambda **kwargs: settings)
    monkeypatch.setattr(ablation, "load_scifact_dev", lambda: claims)
    monkeypatch.setattr(ablation, "select_dev100", lambda rows: rows)
    monkeypatch.setattr(ablation, "build_retriever", build_retriever)
    monkeypatch.setattr(ablation, "build_llm_client", lambda settings: llm)
    command = ["run", "claim_loop", "--ablation", "--ablation-dir", str(scorecard_dir)]

    cli.main([*command, "--ablation-row", "base"])

    assert len(llm.calls) == 1
    assert "pending" in (scorecard_dir / "comparison.md").read_text()
    base_contents = (scorecard_dir / "base.json").read_bytes()

    cli.main(command)
    cli.main(command)

    assert (scorecard_dir / "base.json").read_bytes() == base_contents
    assert [call.schema for call in llm.calls] == [
        VerdictAnswer,
        VerifierAnswer,
        VerifierAnswer,
        CriticAnswer,
        VerifierAnswer,
        CriticAnswer,
        RewriteAnswer,
        VerifierAnswer,
        CriticAnswer,
    ]
    assert "Background" in llm.calls[0].prompt
    assert "Background" not in llm.calls[1].prompt
    assert llm.calls[0].system and '"confidence":' not in llm.calls[0].system
    assert llm.calls[1].system and '"confidence":' in llm.calls[1].system
    assert retriever.searches[:4] == [(CLAIM, 3), (CLAIM, 5), (CLAIM, 5), (CLAIM, 5)]
    assert sorted(retriever.searches[4:]) == sorted((query, 5) for query in ALTERNATIVES)

    expected = {
        "base": (1.0, 0, False),
        "context": (1.0, 0, False),
        "self-check": (0.0, 0, True),
        "retry": (1.0, 1, False),
    }
    for variant, (accuracy, retries, needs_review) in expected.items():
        scorecard = json.loads((scorecard_dir / f"{variant}.json").read_text())
        assert scorecard["metrics"]["accuracy"] == accuracy
        assert scorecard["cases"][0]["retries"] == retries
        assert scorecard["cases"][0]["needs_review"] is needs_review
        assert (scorecard_dir / f"{variant}.md").is_file()
    assert "pending" not in (scorecard_dir / "comparison.md").read_text()

    claims.append(SciFactClaim(id=11, text="Another claim.", label="contradicted", evidence={}))
    with pytest.raises(SystemExit, match="2"):
        cli.main(command)
    assert len(llm.calls) == 9
