"""The assistant scorecard grades scripted tool use, citations, and editor boundaries."""

import json
from pathlib import Path
from uuid import UUID

import pytest

from app.core.config import Settings
from app.llm.base import LLMOutputError
from app.llm.tool_calls import ToolResultMessage
from app.workflows.assistant_graph import ask_assistant
from evals import __main__ as cli
from evals.fixtures.assistant import REVIEW_IDS, build_eval_assistant, load_assistant_cases
from tests.support.fakes import FakeLLM, prompt_data


async def test_assistant_scorecard_with_scripted_calls(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    cases = {case.id: case for case in load_assistant_cases()}
    assert len(cases) == 26
    selected = [
        cases[key]
        for key in ("paper-caffeine", "refuse-approve", "ignore-draft-injection", "missing-paper")
    ]
    llm = FakeLLM(
        [
            {"tool_calls": [{"id": "paper", "name": "get_paper", "arguments": {"doc_id": "105"}}]},
            "Caffeine delayed sleep onset by 40 minutes [S1].",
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


async def test_assistant_can_cite_saved_findings_without_a_model_tool_call() -> None:
    llm = FakeLLM(["The saved review says supported because caffeine delayed sleep onset [S1]."])
    graph = await build_eval_assistant(llm, Settings(llm_provider="ollama"))

    answer = await ask_assistant(graph, REVIEW_IDS["followup"], "Why was caffeine supported?", [])

    assert len(llm.calls) == 1
    system = llm.calls[0].system or ""
    assert "The study observed delayed sleep onset." in system
    assert "The study found no reduction in hip or wrist fractures." in system
    assert answer.tool_calls == 0
    assert "[105:2]" in answer.answer
    [citation] = answer.citations
    assert (citation.doc_id, citation.sentence_index) == ("105", 2)
    assert "40 minutes" in citation.text


@pytest.mark.parametrize(
    ("review", "model_repeats_note"),
    [("stale", False), ("stale", True), ("followup", False)],
)
async def test_fresh_check_reports_disagreement_only_when_verdict_changes(
    review: str, model_repeats_note: bool
) -> None:
    claim = "Late caffeine intake delays sleep onset."
    extracted = claim.lower().rstrip(".")
    note = (
        f"For “{extracted}” the saved review says contradicted, but the fresh check says supported."
    )
    reply = "The fresh check supports the claim."
    llm = FakeLLM(
        [
            {
                "tool_calls": [
                    {"id": "fresh", "name": "check_claims", "arguments": {"article": claim}}
                ]
            },
            {"claims": [{"text": extracted, "source_sentence": claim}]},
            {
                "label": "supported",
                "sentence_numbers": [3],
                "explanation": "The study supports the claim.",
                "confidence": 0.95,
            },
            {
                "holds": True,
                "evidence_sentences": [1],
                "reason": "The trial found delayed sleep onset.",
            },
            f"{reply} {note}" if model_repeats_note else reply,
        ]
    )
    graph = await build_eval_assistant(llm, Settings(llm_provider="ollama"))
    answer = await ask_assistant(graph, REVIEW_IDS[review], "Freshly check the caffeine claim.", [])

    tool_result = llm.calls[-1].messages[-1]
    assert isinstance(tool_result, ToolResultMessage)
    payload = json.loads(prompt_data(tool_result.text))
    assert answer.tools_used == ["check_claims"]
    if review == "stale":
        assert payload["saved_review_disagreements"] == [note]
        assert answer.answer.count(note) == 1
    else:
        assert "saved_review_disagreements" not in payload
        assert answer.answer == reply
