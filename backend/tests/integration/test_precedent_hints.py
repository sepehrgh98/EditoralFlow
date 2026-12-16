import asyncio
from collections.abc import Sequence
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from psycopg import AsyncConnection
from pydantic import SecretStr

from app.main import create_app
from app.models.editor_decision import ApproveDecision, ClaimOverride
from app.models.fact_check import Claim, ClaimResult, Label, Verdict
from app.security.workspaces import WorkspaceScope, hash_password, workspace_scope
from app.storage.reviews import ReviewRepository
from tests.fakes import FakeLLM
from tests.integration.worker_support import client_with_worker
from tests.test_api import make_settings
from tests.test_api_fact_check import fact_check_steps

pytestmark = pytest.mark.integration

DRAFT = "Statins cut heart deaths."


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


def result(claim_id: str, label: Label) -> ClaimResult:
    return ClaimResult(
        claim=Claim(id=claim_id, text=f"Claim {claim_id}.", source_sentence="Draft."),
        verdict=Verdict(label=label, explanation=""),
        retrieved_doc_ids=[],
        confidence=1.0,
    )


async def approve_as(repository: ReviewRepository, scope: WorkspaceScope | None) -> UUID:
    """Approve a new review, overriding one verdict and repeating another."""
    token = workspace_scope.set(scope)
    try:
        job = await repository.create_review(DRAFT)
        assert await repository.transition(job.id, expected="queued", status="waiting_for_editor")
        decision = ApproveDecision(
            action="approve",
            editor_name="Dana",
            overrides=[
                ClaimOverride(claim_id="c1", label="supported", reason="Newer source."),
                ClaimOverride(claim_id="c2", label="supported", reason="Agreed."),
            ],
        )
        claims = [result("c1", "contradicted"), result("c2", "supported")]
        assert await repository.record_decision(job.id, 1, decision, claims) is not None
    finally:
        workspace_scope.reset(token)
    return job.id


async def add_workspace(database_url: str, *, account: bool) -> WorkspaceScope:
    editor = uuid4() if account else None
    workspace = uuid4()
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
    return WorkspaceScope(workspace_id=workspace, editor_id=editor)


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
