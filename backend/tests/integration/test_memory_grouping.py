import asyncio
from collections.abc import Awaitable, Callable
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from psycopg import AsyncConnection

from app.agents.editor_in_chief import EditorSummary
from app.agents.revise import RevisionAnswer
from app.memory.findings import ReviewFinding
from app.storage.reviews import ReviewRepository
from tests.fakes import FakeAnswer, FakeCall, FakeLLM
from tests.integration.worker_support import client_with_worker
from tests.test_api import by_agent

pytestmark = pytest.mark.integration

DRAFT = "The tests was late. The report had mistaks."
HABIT = ReviewFinding("style:0", "style", "STYLE-012", "headline", "higher")


async def respond(call: FakeCall) -> FakeAnswer:
    if call.schema is RevisionAnswer:
        assert "tests was" not in call.prompt
        return {"replacements": [{"sentence_id": 1, "text": "The report had mistakes."}]}
    if "grammar, spelling and punctuation" in call.prompt:
        found = [
            {"type": kind, "text": old, "issue": "Wrong.", "suggestion": new}
            for kind, old, new in (
                ("grammar", "tests was", "tests were"),
                ("spelling", "mistaks", "mistakes"),
            )
            if old in call.prompt
        ]
        return {"score": 80, "summary": "Errors.", "issues": found}
    if call.schema is not None and "rule_id" in str(call.schema.model_json_schema()):
        return {"score": 100, "summary": "No issues.", "issues": []}
    return await by_agent(call)


async def new_review(client: TestClient) -> str:
    review_id = client.post("/reviews", json={"article": DRAFT}).json()["id"]
    await wait_for_version(client, review_id, 1)
    return review_id


async def wait_for_version(client: TestClient, review_id: str, version: int) -> None:
    async with asyncio.timeout(10):
        while True:
            detail = client.get(f"/reviews/{review_id}").json()
            assert detail["status"] != "failed"
            if detail["status"] == "waiting_for_editor" and detail["current_version"] == version:
                return
            await asyncio.sleep(0.02)


def memory(client: TestClient, review_id: str) -> dict[str, list[dict[str, object]]]:
    return client.get(f"/reviews/{review_id}/findings/memory").json()


async def test_habit_groups_later_findings_until_it_is_undone(
    database_url: str, tmp_path: Path
) -> None:
    llm = FakeLLM(responder=respond)
    with client_with_worker(
        llm, database_url=database_url, corpus_path=tmp_path / "missing"
    ) as client:
        opened = [await new_review(client) for _ in range(3)]
        for review_id in opened:
            path = f"/reviews/{review_id}/findings/grammar:0/dismiss"
            assert client.post(path, json={"version": 1}).status_code == 204
        assert memory(client, opened[0])["grouped"] == []  # Reviews already open do not change

        first = await new_review(client)
        [grouped] = memory(client, first)["grouped"]
        preference = grouped["preference_id"]
        assert grouped == {
            "ref": "grammar:0",
            "preference_id": preference,
            "category": "agreement",
            "place": "body",
            "dismissed": 3,
            "total": 3,
            "new": True,
        }
        # The saved findings are complete. Only the counts and the summary input change.
        detail = client.get(f"/reviews/{first}").json()
        assert len(detail["results"]["grammar_result"]["issues"]) == 2
        assert detail["results"]["brief"]["counts"]["grouped_findings"] == 1
        summary_calls = [call for call in llm.calls if call.schema is EditorSummary]
        assert '"grouped_findings": 1' in summary_calls[-1].prompt
        row = next(item for item in client.get("/reviews").json() if item["id"] == first)
        assert (row["findings"]["grammar"], row["findings"]["grouped"]) == (1, 1)

        # Sending back leaves the grouped words alone and does not count as keeping them.
        send_back = {"action": "send_back", "editor_name": "Dana", "notes": "Fix it."}
        assert client.post(f"/reviews/{first}/decision", json=send_back).status_code == 202
        await wait_for_version(client, first, 2)
        assert (
            (client.get(f"/reviews/{first}").json()["version"]["text"])
            == "The tests was late. The report had mistakes."
        )
        [grouped] = memory(client, first)["grouped"]
        assert (grouped["dismissed"], grouped["total"], grouped["new"]) == (3, 3, False)

        # One restore out of four signals switches the habit off everywhere.
        second = await new_review(client)
        assert len(memory(client, second)["grouped"]) == 1
        restore = f"/reviews/{second}/findings/grammar:0/restore"
        assert client.post(restore, json={"version": 1}).status_code == 204
        assert memory(client, first)["grouped"] == memory(client, second)["grouped"] == []

        # One dismissal turns it on again (4 of 5), and the editor is told again.
        third = await new_review(client)
        dismiss = f"/reviews/{third}/findings/grammar:0/dismiss"
        assert client.post(dismiss, json={"version": 1}).status_code == 204
        fourth = await new_review(client)
        assert memory(client, fourth)["grouped"][0]["new"] is True

        # Undo starts from zero: the next dismissal does not bring the habit back.
        assert client.delete(f"/memory/preferences/{preference}").status_code == 204
        assert client.delete("/memory/preferences/999999").status_code == 404
        assert memory(client, fourth)["grouped"] == []
        dismiss = f"/reviews/{fourth}/findings/grammar:0/dismiss"
        assert client.post(dismiss, json={"version": 1}).status_code == 204
        assert memory(client, await new_review(client))["grouped"] == []


@pytest.fixture
async def repository(database_url: str) -> ReviewRepository:
    repository = ReviewRepository(database_url, demo_mode=True)
    await repository.initialize()
    return repository


@pytest.fixture
def add_editor(database_url: str) -> Callable[[bool], Awaitable[tuple[UUID | None, UUID]]]:
    async def add(account: bool) -> tuple[UUID | None, UUID]:
        """An editor's account and review, or a guest's review."""
        editor = uuid4() if account else None
        workspace, review = uuid4(), uuid4()
        async with await AsyncConnection.connect(database_url) as conn:
            if editor is not None:
                await conn.execute(
                    "INSERT INTO editor_accounts (id, email) VALUES (%s, %s)",
                    (editor, f"{editor}@example.test"),
                )
            await conn.execute(
                """
                INSERT INTO workspaces (id, token_hash, expires_at, editor_account_id)
                VALUES (%s, %s, 'infinity', %s)
                """,
                (workspace, str(workspace), editor),
            )
            await conn.execute(
                """
                INSERT INTO reviews (id, status, current_version, workspace_id)
                VALUES (%s, 'running', 1, %s)
                """,
                (review, workspace),
            )
            await conn.execute(
                """
                INSERT INTO review_versions (review_id, version, text, created_by)
                VALUES (%s, 1, 'Draft.', 'writer')
                """,
                (review,),
            )
            # A habit for this owner. For the guest this is the local user's habit.
            await conn.execute(
                """
                INSERT INTO editor_preferences (editor_account_id, section, category, place,
                    dismissed, total, reviews, active, fades_at)
                VALUES (%s, 'style', 'STYLE-012', 'headline', 3, 3, 3, true,
                    now() + interval '1 day')
                """,
                (editor,),
            )
        return editor, review

    return add


async def test_groups_belong_to_the_reviews_owner(
    repository: ReviewRepository,
    add_editor: Callable[[bool], Awaitable[tuple[UUID | None, UUID]]],
) -> None:
    editor, review = await add_editor(True)
    other, _ = await add_editor(True)
    _, guest_review = await add_editor(False)
    assert await repository.group_findings(guest_review, 1, [HABIT]) == frozenset()
    for _ in range(2):  # A repeated worker step gives the same result
        assert await repository.group_findings(review, 1, [HABIT]) == {"style:0"}
    [grouped] = await repository.memory.grouped_by(review, 1, editor)
    assert grouped.new
    assert await repository.memory.grouped_by(review, 1, other) == []
    assert await repository.memory.grouped_refs(editor) == {review: {"style:0"}}
    assert await repository.memory.grouped_refs(other) == {}
    assert await repository.grouped_refs() == {}  # No signed-in editor
    assert not await repository.memory.forget(grouped.preference_id, other)
    assert await repository.set_aside_findings(review, 1) == {"style:0"}
