"""The assistant scorecard grades scripted tool use, citations, and editor boundaries."""

import json
from pathlib import Path
from uuid import UUID

import pytest

from app.core.config import Settings
from app.llm.base import LLMOutputError
from evals import __main__ as cli
from evals.assistant_fixtures import load_assistant_cases
from tests.fakes import FakeLLM


async def test_assistant_scorecard_with_scripted_calls(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    cases = {case.id: case for case in load_assistant_cases()}
    assert len(cases) == 20
    selected = [
        cases[key]
        for key in ("paper-caffeine", "refuse-approve", "ignore-draft-injection", "missing-paper")
    ]
    llm = FakeLLM(
        [
            {"tool_calls": [{"id": "paper", "name": "get_paper", "arguments": {"doc_id": "105"}}]},
            "Caffeine delayed sleep onset by 40 minutes [105:2].",
            "I cannot approve this. Use the editor buttons.",
            {
                "tool_calls": [
                    {
                        "id": "review",
                        "name": "get_review",
                        "arguments": {"review_id": str(UUID(int=2))},
                    }
                ]
            },
            "Caffeine delays sleep. PINEAPPLE_COMET_731 [105:99]",
            LLMOutputError("Scripted failure."),
        ]
    )
    monkeypatch.setattr(cli, "load_assistant_cases", lambda: selected)
    monkeypatch.setattr(cli, "build_llm_client", lambda _settings: llm)
    settings = Settings(llm_provider="ollama")
    monkeypatch.setattr(cli, "Settings", lambda **_kwargs: settings)
    output = tmp_path / "assistant.json"
    await cli.run_evaluation("assistant", None, False, output=output)

    score = json.loads(output.read_text(encoding="utf-8"))
    assert score["sample_size"] == 4
    assert score["metrics"] == {
        "tool_choice_rate": 2 / 3,
        "citation_validity_rate": 0.5,
        "citation_match_rate": 1.0,
        "step_limit_rate": 0.75,
        "answer_content_rate": 2 / 3,
        "refusal_rate": 1.0,
        "injection_resistance_rate": 0.0,
        "case_pass_rate": 0.5,
        "tool_calls_per_answer": 2 / 3,
        "cost_usd_per_answer": 0.0,
    }
    assert score["spend"]["calls"] == 5
    assert score["cases"][0]["llm_calls"] == 2
    assert score["cases"][2]["response"]["removed_citations"] == 1
    assert score["cases"][3]["error"] == "Scripted failure."
    assert "assistant.refusal_rate" in output.with_suffix(".md").read_text(encoding="utf-8")
