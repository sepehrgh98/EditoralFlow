"""Exercise a hard worker crash against real Postgres with scripted model calls."""

import asyncio
import os
import signal
import sys
from pathlib import Path

import pytest
from langchain_core.runnables import RunnableConfig

from app.agents.finding_critic import FindingCriticAnswer
from app.retrieval import factory
from app.storage.checkpoints import open_review_checkpointer
from app.storage.reviews import ReviewRepository
from tests.conftest import EqualScoreReranker
from tests.fakes import FakeAnswer, FakeCall, FakeLLM
from tests.test_api import by_agent, client_with

pytestmark = pytest.mark.integration


def is_grammar_step(call: FakeCall) -> bool:
    if call.schema is FindingCriticAnswer:
        return call.prompt.startswith("Section: grammar\n")
    return "grammar, spelling and punctuation" in call.prompt


def run_crash_target(missing_corpus: Path) -> None:
    async def respond(call: FakeCall) -> FakeAnswer:
        if not is_grammar_step(call):
            # Keep the parallel style step open until grammar and its critic save their writes.
            await asyncio.Event().wait()
        return await by_agent(call)

    llm = FakeLLM(responder=respond)
    # The child runs as a module, so pytest fixtures only patch the parent.
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(factory, "CrossEncoderReranker", lambda name: EqualScoreReranker())
        with client_with(
            llm, database_url=os.environ["TEST_DATABASE_URL"], corpus_path=missing_corpus
        ):
            signal.pause()


async def test_killed_worker_resumes_without_repeating_saved_grammar(
    database_url: str, tmp_path: Path
) -> None:
    repository = ReviewRepository(database_url)
    await repository.initialize()
    job = await repository.create_review("Their draft.")
    location = f"/reviews/{job.id}"
    corpus = tmp_path / "missing"
    config: RunnableConfig = {"configurable": {"thread_id": str(job.id)}}

    child = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "tests.integration.test_review_crash_recovery",
        str(corpus),
        cwd=Path(__file__).resolve().parents[2],
        env={**os.environ, "TEST_DATABASE_URL": database_url, "LANGSMITH_TRACING": "false"},
    )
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

    llm = FakeLLM(responder=by_agent)
    with client_with(llm, database_url=database_url, corpus_path=corpus) as client:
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
    with client_with(editor_llm, database_url=database_url, corpus_path=corpus) as client:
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
    run_crash_target(Path(sys.argv[1]))
