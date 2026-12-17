import asyncio
from pathlib import Path
from time import monotonic, sleep

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from evals import web
from evals.core.progress import report_progress
from tests.support.api import make_settings
from tests.support.fakes import FakeLLM


def test_run_history_stop_and_download(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(web, "git_revision", lambda: "abc")

    async def evaluate(stages: list[str], limit: int | None, examples: object) -> None:
        assert stages == list(web.STAGES)
        assert limit == 2
        await report_progress("retrieval", 0, 300)
        await report_progress("retrieval", 300, 300, {"metrics": {"recall@3": 0.75}})
        await report_progress("verifier", 1, 2)
        await asyncio.Event().wait()

    monkeypatch.setattr(web, "create_product_app", lambda: create_app(make_settings(), FakeLLM()))
    monkeypatch.setattr(web, "evaluate_stages", evaluate)
    with TestClient(web.create_app(tmp_path), client=("127.0.0.1", 10000)) as client:
        response = client.post("/evaluations", json={"mode": "smoke"})
        assert response.status_code == 202
        run_id = response.json()["id"]
        assert client.post("/evaluations", json={"mode": "full"}).status_code == 409

        deadline = monotonic() + 2
        run = client.get(f"/evaluations/{run_id}").json()
        while monotonic() < deadline:
            run = client.get(f"/evaluations/{run_id}").json()
            if run["current_stage"] == "verifier":
                break
            sleep(0.01)
        assert run["progress"]["verifier"]["completed"] == 1
        assert run["metrics"] == {"retrieval.recall@3": 0.75}

        stopped = client.post(f"/evaluations/{run_id}/stop").json()
        assert stopped["status"] == "stopped"
        assert stopped["stages"] == {"retrieval": {"metrics": {"recall@3": 0.75}}}
        assert client.get("/evaluations").json()[0]["id"] == run_id
        assert "retrieval.recall@3" in client.get(f"/evaluations/{run_id}/scorecard/md").text
        assert client.get(f"/evaluations/{run_id}/scorecard/json").json()["status"] == "stopped"

    with TestClient(web.create_app(tmp_path), client=("127.0.0.1", 10000)) as client:
        assert client.get(f"/evaluations/{run_id}").json()["metrics"]["retrieval.recall@3"] == 0.75
        assert (
            client.get("/evaluations", headers={"Origin": "http://example.com"}).status_code == 403
        )


def test_recover_interrupted_run(tmp_path: Path) -> None:
    store = web.RunStore(tmp_path)
    from uuid import uuid4

    run = web.Run(id=uuid4(), mode="full", stages={"retrieval": {"metrics": {"mrr": 0.8}}})
    store.save(run)
    store.recover()
    recovered = store.read(run.id)
    assert recovered.status == "interrupted"
    assert recovered.finished_at is not None
    assert recovered.stages == run.stages
