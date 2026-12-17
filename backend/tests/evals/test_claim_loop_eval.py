import json
from pathlib import Path

import pytest

from app.core.config import Settings
from app.retrieval.corpus import Corpus
from evals import __main__ as cli
from evals.core.datasets import SciFactClaim
from evals.core.metrics import accuracy_coverage_curve, confidence_calibration
from evals.fixtures.editor_overrides import EditorOverrideCase
from tests.support.fakes import FakeLLM


async def test_claim_loop_writes_scorecard_from_scripted_workflow(
    corpus: Corpus, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    claims = [
        SciFactClaim(1, "Statins reduce cardiovascular mortality.", "supported", {"101": ((1,),)}),
        SciFactClaim(
            2, "Vitamin D supplementation prevents hip fractures.", "contradicted", {"102": ((2,),)}
        ),
        SciFactClaim(3, "Gluons bind quarks.", "not_enough_info", {}),
        SciFactClaim(4, "Caffeine cures insomnia.", "not_enough_info", {}),
    ]
    llm = FakeLLM(
        [
            {
                "label": "supported",
                "sentence_numbers": [2],
                "explanation": "Trial supports it.",
                "confidence": 0.8,
            },
            {
                "holds": True,
                "evidence_sentences": [1],
                "reason": "The cited trial supports the claim.",
            },
            {
                "label": "supported",
                "sentence_numbers": [1],
                "explanation": "The claim seems plausible.",
                "confidence": 0.9,
            },
            {"holds": False, "evidence_sentences": [], "reason": "Plausibility is not evidence."},
            {"queries": ["vitamin bone fractures", "supplements hip fracture outcomes"]},
            {
                "label": "contradicted",
                "sentence_numbers": [3],
                "explanation": "The trial found no reduction.",
                "confidence": 0.6,
            },
            {
                "holds": True,
                "evidence_sentences": [1],
                "reason": "The cited result contradicts the claim.",
            },
            {"queries": ["quantum chromodynamics", "gluon quark coupling"]},
            {
                "label": "supported",
                "sentence_numbers": [999],
                "explanation": "A benefit was reported.",
                "confidence": 0.95,
            },
        ]
    )
    settings = Settings(llm_provider="ollama", retriever="bm25", confidence_threshold=0.7)
    monkeypatch.setattr(cli, "Settings", lambda **kwargs: settings)
    monkeypatch.setattr(cli, "load_corpus", lambda path: corpus)
    monkeypatch.setattr(cli, "load_scifact_dev", lambda: claims)
    monkeypatch.setattr(cli, "select_dev100", lambda dev: dev)
    monkeypatch.setattr(cli, "build_llm_client", lambda settings: llm)
    path = tmp_path / "scorecard.json"

    await cli.run_evaluation("claim_loop", None, False, output=path)

    scorecard = json.loads(path.read_text())
    metrics = scorecard["metrics"]
    assert len(llm.calls) == 9
    assert metrics["accuracy"] == 0.75
    assert metrics["citation_precision"] == metrics["citation_recall"] == 0.5
    assert scorecard["citation_case_count"] == 2
    assert metrics["retry_rate"] == 0.5
    assert metrics["needs_review_rate"] == 0.75
    assert metrics["critic_rejection_rate"] == pytest.approx(1 / 3)
    assert metrics["expected_calibration_error"] == pytest.approx((0.2 + 0.4 + 0.95) / 3)
    assert metrics["cost_usd_per_claim"] == 0.0
    assert metrics["latency_ms_per_claim"] >= 0
    assert scorecard["accuracy_coverage"] == [
        {"threshold": 0.0, "answered": 2, "coverage": 0.5, "accuracy": 1.0},
        {"threshold": 0.6, "answered": 2, "coverage": 0.5, "accuracy": 1.0},
        {"threshold": 0.8, "answered": 1, "coverage": 0.25, "accuracy": 1.0},
        {"threshold": 1.0, "answered": 0, "coverage": 0.0, "accuracy": None},
    ]
    bins = scorecard["calibration_bins"]
    assert sum(row["claims"] for row in bins) == 3
    assert bins[9]["accuracy"] == 0.0
    assert scorecard["cases"][2]["stated_confidence"] is None
    assert scorecard["cases"][3]["confidence"] == 0.0
    assert scorecard["cases"][3]["stated_confidence"] == 0.95
    markdown = path.with_suffix(".md").read_text()
    assert "## Accuracy vs. coverage" in markdown
    assert "## Confidence calibration" in markdown
    assert "| claim_loop.critic_rejection_rate | 0.3333 |" in markdown


def test_coverage_handles_ties_and_empty_inputs() -> None:
    curve = accuracy_coverage_curve([(1.0, True), (1.0, False), None])

    assert curve[-1] == {
        "threshold": 1.0,
        "answered": 2,
        "coverage": pytest.approx(2 / 3),
        "accuracy": 0.5,
    }
    assert accuracy_coverage_curve([])[0]["accuracy"] is None


def test_calibration_handles_no_predictions_and_closed_upper_endpoint() -> None:
    ece, bins = confidence_calibration([(1.0, False)])

    assert ece == 1.0
    assert bins[9]["claims"] == 1
    assert confidence_calibration([])[0] is None


async def test_claim_loop_scores_against_the_editor_label(
    corpus: Corpus, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    case = EditorOverrideCase(
        id="review:1:c1",
        text="Statins reduce cardiovascular mortality.",
        ai_label="supported",
        label="contradicted",
        reason="Editor's correction.",
    )
    overrides = tmp_path / "overrides.jsonl"
    overrides.write_text(case.model_dump_json() + "\n", encoding="utf-8")
    path = tmp_path / "scorecard.json"
    settings = Settings(llm_provider="ollama", retriever="bm25")
    llm = FakeLLM(
        [
            {
                "label": "supported",
                "sentence_numbers": [2],
                "explanation": "Trial supports it.",
                "confidence": 0.8,
            },
            {
                "holds": True,
                "evidence_sentences": [1],
                "reason": "The cited trial supports the claim.",
            },
        ]
    )

    def unexpected_scifact_load() -> None:
        pytest.fail("The override evaluation should use the exported labels.")

    monkeypatch.setattr(cli, "Settings", lambda **kwargs: settings)
    monkeypatch.setattr(cli, "load_corpus", lambda path: corpus)
    monkeypatch.setattr(cli, "load_scifact_dev", unexpected_scifact_load)
    monkeypatch.setattr(cli, "build_llm_client", lambda settings: llm)

    await cli.run_evaluation("claim_loop", None, False, output=path, overrides=overrides)

    scorecard = json.loads(path.read_text(encoding="utf-8"))
    [scored] = scorecard["cases"]
    assert scorecard["dataset"] == "editor-overrides"
    assert scored["claim_id"] == case.id
    assert scored["gold_label"] == "contradicted"
    assert scored["predicted_label"] == "supported"
    assert scorecard["metrics"]["accuracy"] == 0.0
