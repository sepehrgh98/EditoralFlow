import asyncio
import logging
from pathlib import Path
from time import monotonic, sleep

import pytest
from fastapi.testclient import TestClient

from app.llm.base import Usage, log_usage, usage_listener
from app.main import create_app
from evals import web
from evals.core.progress import report_progress, spend_callback
from evals.core.report import render_markdown
from evals.core.spend import ModelTokens, Spend, total_cost, track_spend
from tests.support.api import make_settings
from tests.support.fakes import FakeLLM

logger = logging.getLogger(__name__)


def usage(cost: float | None, model: str = "claude-sonnet-5-5") -> Usage:
    return Usage(model=model, input_tokens=100, output_tokens=20, latency_ms=1, cost_usd=cost)


def test_track_spend_adds_calls_and_reports_live() -> None:
    reports: list[tuple[str, Spend]] = []
    token = spend_callback.set(lambda stage, spend: reports.append((stage, spend)))
    try:
        with track_spend("verifier") as spend:
            log_usage(logger, usage(0.01))
            log_usage(logger, usage(None, "qwen3:14b"))
    finally:
        spend_callback.reset(token)

    assert spend == Spend(
        calls=2,
        input_tokens=200,
        output_tokens=40,
        cost_usd=0.01,
        unpriced_calls=1,
        by_model={
            "claude-sonnet-5-5": ModelTokens(calls=1, input_tokens=100, output_tokens=20),
            "qwen3:14b": ModelTokens(calls=1, input_tokens=100, output_tokens=20),
        },
    )
    assert [stage for stage, _ in reports] == ["verifier", "verifier"]
    assert reports[0][1].calls == 1  # each report is a snapshot, not the live object
    assert set(reports[0][1].by_model) == {"claude-sonnet-5-5"}
    assert usage_listener.get() is None


def test_calls_outside_a_stage_are_not_counted() -> None:
    with track_spend("grammar") as spend:
        pass
    log_usage(logger, usage(0.5))
    assert spend.calls == 0


def test_total_cost_and_markdown() -> None:
    stages: dict[str, dict[str, object]] = {
        "retrieval": {"metrics": {"mrr": 0.5}},
        "verifier": {"spend": Spend(calls=3, cost_usd=0.25).model_dump()},
        "grammar": {"spend": Spend(calls=1, cost_usd=0.05).model_dump()},
    }
    assert total_cost(stages) == pytest.approx(0.30)
    markdown = render_markdown({"evaluation": "all", "stages": stages})
    assert "## Estimated cost" in markdown
    assert "| verifier | 3 | 0 | 0 | 0.2500 |" in markdown


def test_panel_run_shows_spend(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(web, "git_revision", lambda: "abc")

    async def evaluate(stages: list[str], limit: int | None, examples: object) -> None:
        with track_spend("verifier"):
            log_usage(logger, usage(0.02))
            log_usage(logger, usage(0.03))
        await report_progress("verifier", 1, 2)
        await asyncio.Event().wait()

    monkeypatch.setattr(web, "create_product_app", lambda: create_app(make_settings(), FakeLLM()))
    monkeypatch.setattr(web, "evaluate_stages", evaluate)
    with TestClient(web.create_app(tmp_path), client=("127.0.0.1", 10000)) as client:
        run_id = client.post("/evaluations", json={"mode": "smoke"}).json()["id"]
        deadline = monotonic() + 2
        run = client.get(f"/evaluations/{run_id}").json()
        while monotonic() < deadline and run["current_stage"] != "verifier":
            sleep(0.01)
            run = client.get(f"/evaluations/{run_id}").json()
        assert run["spend"]["verifier"]["calls"] == 2
        assert run["cost_usd"] == pytest.approx(0.05)
        assert run["provider"] is not None
        assert client.get("/evaluations").json()[0]["cost_usd"] == pytest.approx(0.05)
        client.post(f"/evaluations/{run_id}/stop")
