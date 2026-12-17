"""Exercise a hard worker crash against real Postgres with scripted model calls."""

import asyncio
import os
import signal
import sys
from pathlib import Path

import pytest
from langchain_core.runnables import RunnableConfig
from psycopg import AsyncConnection

from app.agents.finding_critic import FindingCriticAnswer
from app.retrieval import factory
from app.storage.checkpoints import open_review_checkpointer
from app.storage.reviews import ReviewRepository
from app.worker.__main__ import run_worker
from tests.support.api import by_agent, make_settings
from tests.support.corpus import EqualScoreReranker
from tests.support.fakes import FakeAnswer, FakeCall, FakeLLM
from tests.support.worker_client import client_with_worker

pytestmark = pytest.mark.integration


def is_grammar_step(call: FakeCall) -> bool:
    if call.schema is FindingCriticAnswer:
        return call.prompt.startswith("Section: grammar\n")
    return "grammar, spelling and punctuation" in call.prompt


async def run_worker_fixture(
    missing_corpus: Path, calls: Path | None = None, release: Path | None = None
) -> None:
    async def respond(call: FakeCall) -> FakeAnswer:
        if calls is None:
            if not is_grammar_step(call):
                # Let grammar finish while the parallel style step remains open.
                await asyncio.Event().wait()
        elif "grammar, spelling and punctuation" in call.prompt:
            with calls.open("a", encoding="utf-8") as log:
                log.write("grammar\n")
            assert release is not None
            while not release.exists():
                await asyncio.sleep(0.01)
        return await by_agent(call)

    settings = make_settings(
        database_url=os.environ["TEST_DATABASE_URL"],
        corpus_path=missing_corpus,
        review_worker_concurrency=1,
    )
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(factory, "CrossEncoderReranker", lambda name: EqualScoreReranker())
        async with run_worker(settings, FakeLLM(responder=respond)):
            await asyncio.Event().wait()


async def start_worker_fixture(
    database_url: str, corpus: Path, *extra: Path
) -> asyncio.subprocess.Process:
    return await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "tests.integration.reviews.test_review_crash_recovery",
        str(corpus),
        *(str(path) for path in extra),
        cwd=Path(__file__).resolve().parents[3],
        env={**os.environ, "TEST_DATABASE_URL": database_url, "LANGSMITH_TRACING": "false"},
    )


async def test_two_worker_processes_prepare_ten_jobs_once(
    database_url: str, tmp_path: Path
) -> None:
    repository = ReviewRepository(database_url)
    await repository.initialize()
    jobs = [await repository.create_review(f"Draft {number}.") for number in range(10)]
    corpus = tmp_path / "missing"
    release = tmp_path / "release"
    call_logs = [tmp_path / f"worker-{number}.log" for number in range(2)]
    workers = []
    try:
        for log in call_logs:
            workers.append(await start_worker_fixture(database_url, corpus, log, release))
        async with asyncio.timeout(20):
            while not all(path.exists() for path in call_logs):
                assert all(worker.returncode is None for worker in workers)
                await asyncio.sleep(0.02)
            release.touch()
            while await repository.pending_reviews():
                assert all(worker.returncode is None for worker in workers)
                await asyncio.sleep(0.02)
    finally:
        for worker in workers:
            if worker.returncode is None:
                worker.kill()
        await asyncio.gather(*(worker.wait() for worker in workers))

    assert sum(len(path.read_text().splitlines()) for path in call_logs) == 10
    for job in jobs:
        prepared = await repository.get_review(job.id)
        assert prepared is not None and prepared.status == "waiting_for_editor"
    async with await AsyncConnection.connect(database_url) as conn:
        rows = await (await conn.execute("SELECT attempts FROM reviews")).fetchall()
    assert rows == [(1,)] * 10


async def test_killed_worker_resumes_without_repeating_saved_grammar(
    database_url: str, tmp_path: Path
) -> None:
    repository = ReviewRepository(database_url)
    await repository.initialize()
    job = await repository.create_review("Their draft.")
    location = f"/reviews/{job.id}"
    corpus = tmp_path / "missing"
    config: RunnableConfig = {"configurable": {"thread_id": str(job.id)}}

    child = await start_worker_fixture(database_url, corpus)
    try:
        async with open_review_checkpointer(database_url) as saver, asyncio.timeout(15):
            while True:
                assert child.returncode is None
                saved = await saver.aget_tuple(config)
                if saved is not None and any(
                    channel == "grammar_result" for _, channel, _ in saved.pending_writes or []
                ):
                    break
                await asyncio.sleep(0.02)
            running = await repository.get_review(job.id)
            assert running is not None and running.status == "running"
    finally:
        if child.returncode is None:
            child.kill()
        await child.wait()
    assert child.returncode == -signal.SIGKILL
    # Advance the dead worker's lease without sleeping for the production timeout.
    async with await AsyncConnection.connect(database_url) as conn:
        await conn.execute(
            "UPDATE reviews SET heartbeat_at = now() - interval '61 seconds' WHERE id = %s",
            (job.id,),
        )

    llm = FakeLLM(responder=by_agent)
    with client_with_worker(llm, database_url=database_url, corpus_path=corpus) as client:
        async with asyncio.timeout(10):
            while (detail := client.get(location).json())["status"] != "waiting_for_editor":
                assert detail["status"] != "failed"
                await asyncio.sleep(0.02)
        assert detail["results"]["grammar_result"]["score"] == 85
        assert detail["decisions"] == []
    assert len(llm.calls) == 2  # Style and editor summary still needed answers.
    assert not any(is_grammar_step(call) for call in llm.calls)

    editor_llm = FakeLLM()
    request = {"action": "approve", "editor_name": "Dana"}
    with client_with_worker(editor_llm, database_url=database_url, corpus_path=corpus) as client:
        assert client.get(location).json()["status"] == "waiting_for_editor"
        accepted = client.post(f"{location}/decision", json=request)
        assert accepted.status_code == 202
        async with asyncio.timeout(10):
            while (detail := client.get(location).json())["status"] != "approved":
                assert detail["status"] != "failed"
                await asyncio.sleep(0.02)
        assert detail["decisions"] == [accepted.json()]
        assert client.post(f"{location}/decision", json=request).status_code == 409
    assert editor_llm.calls == []
    async with open_review_checkpointer(database_url) as saver:
        approved = await saver.aget(config)
    assert approved is not None
    assert approved["channel_values"]["decision_status"] == "approved"


if __name__ == "__main__":
    asyncio.run(run_worker_fixture(*(Path(argument) for argument in sys.argv[1:])))
