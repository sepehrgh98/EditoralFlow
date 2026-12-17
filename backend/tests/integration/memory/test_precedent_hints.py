import asyncio
from collections.abc import Sequence
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from psycopg import AsyncConnection
from pydantic import SecretStr

from app.main import create_app
from app.security.workspaces import WorkspaceScope, hash_password
from app.storage.reviews import ReviewRepository
from tests.support.api import make_settings
from tests.support.fact_check import fact_check_steps
from tests.support.fakes import FakeLLM
from tests.support.overrides import DRAFT, add_workspace, approve_as
from tests.support.worker_client import client_with_worker

pytestmark = pytest.mark.integration


class SimilarReranker:
    def score(self, pairs: Sequence[tuple[str, str]]) -> list[float]:
        return [9.0] * len(pairs)


class BrokenReranker:
    def score(self, pairs: Sequence[tuple[str, str]]) -> list[float]:
        raise RuntimeError("reranker failed")


async def checked_claim(client: TestClient) -> tuple[str, dict[str, dict[str, object]]]:
    """Submit the draft and wait until its claim is checked."""
    review_id = client.post("/reviews", json={"article": DRAFT}).json()["id"]
    async with asyncio.timeout(10):
        while (detail := client.get(f"/reviews/{review_id}").json())["status"] != (
            "waiting_for_editor"
        ):
            assert detail["status"] != "failed"
            await asyncio.sleep(0.02)
    [claim] = detail["results"]["fact_check_result"]["results"]
    return review_id, claim


async def test_override_is_shown_on_a_similar_claim_and_changes_nothing(database_url: str) -> None:
    llm = FakeLLM(responder=fact_check_steps)
    with client_with_worker(llm, database_url=database_url) as client:
        # Only the hint search sees this reranker; the other tests' fake keeps the papers in order.
        client.app.state.precedents._reranker = SimilarReranker()  # type: ignore[attr-defined]
        first, claim = await checked_claim(client)
        path = f"claims/{claim['claim']['id']}/precedent"
        assert client.get(f"/reviews/{first}/{path}").json() is None
        override = {"claim_id": claim["claim"]["id"], "label": "contradicted", "reason": "Old."}
        approve = {"action": "approve", "editor_name": "Dana", "overrides": [override]}
        assert client.post(f"/reviews/{first}/decision", json=approve).status_code == 202

        second, claim = await checked_claim(client)
        hint = client.get(f"/reviews/{second}/{path}").json()
        assert hint.pop("created_at")
        assert hint == {
            "review_id": first,
            "claim_text": claim["claim"]["text"],
            "ai_label": "supported",
            "label": "contradicted",
            "reason": "Old.",
        }
        assert claim["verdict"]["label"] == "supported"
        assert client.get(f"/reviews/{first}/{path}").json() is None  # Not its own override
        assert client.get(f"/reviews/{second}/claims/c99/precedent").status_code == 404
        assert client.get(f"/reviews/{uuid4()}/{path}").status_code == 404

        client.app.state.precedents._reranker = BrokenReranker()  # type: ignore[attr-defined]
        failed = client.get(f"/reviews/{second}/{path}")
        assert (failed.status_code, failed.json()) == (200, None)


async def test_overrides_belong_to_one_editor_and_only_changes_are_saved(database_url: str) -> None:
    repository = ReviewRepository(database_url, demo_mode=True)
    await repository.initialize()
    first, second = [await add_workspace(database_url, account=True) for _ in range(2)]
    memory = repository.memory

    review = await approve_as(repository, first)
    [saved] = await memory.precedents(first.editor_id, excluding=uuid4())
    assert (saved.review_id, saved.claim_text, saved.ai_label, saved.label, saved.reason) == (
        review,
        "Claim c1.",
        "contradicted",
        "supported",
        "Newer source.",
    )
    assert await memory.precedents(first.editor_id, excluding=review) == []
    assert await memory.precedents(second.editor_id, excluding=uuid4()) == []

    await approve_as(repository, await add_workspace(database_url, account=False))
    await approve_as(repository, WorkspaceScope(admin=True))
    async with await AsyncConnection.connect(database_url) as conn:
        rows = await (await conn.execute("SELECT count(*) FROM editor_precedents")).fetchone()
    assert rows == (1,)  # A guest and the demo admin save nothing


async def test_guests_and_the_demo_admin_get_no_hint(database_url: str) -> None:
    settings = make_settings().model_copy(
        update={
            "database_url": SecretStr(database_url),
            "demo_mode": True,
            "admin_logins_per_minute": 30,
            "admin_password_hash": SecretStr(hash_password("test administrator")),
        }
    )
    with TestClient(
        create_app(settings, FakeLLM(responder=fact_check_steps)), base_url="https://testserver"
    ) as client:
        sample = client.get("/reviews").json()[0]["id"]
        path = f"/reviews/{sample}/claims/c1/precedent"
        assert (client.get(path).status_code, client.get(path).json()) == (200, None)
        assert client.post("/workspace/admin", json={"password": "test administrator"}).is_success
        assert (client.get(path).status_code, client.get(path).json()) == (200, None)
