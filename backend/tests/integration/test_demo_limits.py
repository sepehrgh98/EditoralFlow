import asyncio
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from psycopg import AsyncConnection
from pydantic import SecretStr

from app.main import create_app
from app.security.limits import DemoLimits, LimitHit
from app.security.workspaces import hash_password
from app.storage.reviews import ReviewRepository
from tests.fakes import FakeLLM
from tests.test_api import make_settings

pytestmark = pytest.mark.integration


def demo_settings(database_url: str, **fields: object):
    return make_settings().model_copy(
        update={"database_url": SecretStr(database_url), "demo_mode": True, **fields}
    )


async def test_concurrent_reviews_cannot_exceed_workspace_quota(database_url: str) -> None:
    settings = demo_settings(database_url, demo_reviews_per_hour=5, demo_reviews_per_day=20)
    app = create_app(settings, FakeLLM())
    async with app.router.lifespan_context(app):
        limits = DemoLimits(settings)
        workspace = uuid4()
        outcomes = await asyncio.gather(
            *(limits.review(workspace, "A short draft.") for _ in range(12)),
            return_exceptions=True,
        )
        assert outcomes.count(None) == 5
        assert sum(isinstance(outcome, LimitHit) for outcome in outcomes) == 7
        await limits.review(uuid4(), "A different visitor.")
        review_id = uuid4()
        for _ in range(10):
            await limits.assistant(workspace, review_id)
        with pytest.raises(LimitHit, match="request limit"):
            await limits.assistant(workspace, review_id)
        await limits.assistant(workspace, uuid4())


async def test_budget_stop_preserves_sample_decisions(database_url: str) -> None:
    settings = demo_settings(
        database_url,
        demo_max_draft_words=3,
        admin_password_hash=SecretStr(hash_password("test administrator")),
    )
    llm = FakeLLM()
    with TestClient(create_app(settings, llm), base_url="https://testserver") as client:
        samples = client.get("/reviews").json()
        assert client.post("/workspace/admin", json={"password": "test administrator"}).is_success
        long = client.post("/reviews", json={"article": "One two three four."})
        assert long.status_code == 422
        async with await AsyncConnection.connect(database_url) as conn:
            await conn.execute(
                """
                INSERT INTO llm_calls
                    (source, agent, provider, model, tier, latency_ms, cost_usd, ok, created_at)
                VALUES ('review', 'grammar', 'anthropic', 'synthetic', 'fast', 1, 1.0, true, now())
                """
            )
        blocked = client.post("/reviews", json={"article": "Short new draft."})
        assert blocked.status_code == 429
        assert "budget" in blocked.json()["detail"]
        assert int(blocked.headers["retry-after"]) > 0
        assert client.get("/reviews").status_code == 200
        request = {"action": "approve", "editor_name": "Synthetic editor"}
        assert client.post(f"/reviews/{samples[0]['id']}/decision", json=request).status_code == 202
        revise = {"action": "send_back", "editor_name": "Synthetic editor", "notes": "Fix it."}
        assert client.post(f"/reviews/{samples[1]['id']}/decision", json=revise).status_code == 429
        assert not llm.calls
        monthly = DemoLimits(
            demo_settings(database_url, daily_budget_usd=100, monthly_budget_usd=1)
        )
        with pytest.raises(LimitHit, match="budget") as hit:
            await monthly.budget()
        assert hit.value.retry_after is not None and hit.value.retry_after > 0

    events = await ReviewRepository(database_url).audit.list_events(
        action="limit_hit", review_id=None, limit=10, before=None
    )
    assert [event.details["reason"] for event in events] == ["budget", "budget", "draft_size"]


def test_admin_login_attempts_share_an_ip_limit(database_url: str) -> None:
    settings = demo_settings(database_url, admin_logins_per_minute=1)
    with TestClient(create_app(settings, FakeLLM()), base_url="https://testserver") as client:
        assert client.post("/workspace/admin", json={"password": "irrelevant"}).status_code == 404
        blocked = client.post("/workspace/admin", json={"password": "irrelevant"})
        assert blocked.status_code == 429
        assert int(blocked.headers["retry-after"]) > 0


async def test_mcp_token_gets_its_own_limited_workspace(database_url: str) -> None:
    token = "synthetic-test-token"
    settings = demo_settings(
        database_url, mcp_token=SecretStr(token), mcp_allow_write=True, demo_reviews_per_hour=1
    )
    app = create_app(settings, FakeLLM())
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="https://localhost"
        ) as http,
    ):
        samples = (await http.get("/reviews")).json()
        assert len(samples) == 2
        assert (await http.post("/mcp")).status_code == 401
        assert (
            await http.post("/mcp", headers={"Authorization": "Bearer wrong"})
        ).status_code == 401
        http.headers["Authorization"] = f"Bearer {token}"
        async with (
            streamable_http_client("https://localhost/mcp", http_client=http) as (read, write, _),
            ClientSession(read, write) as session,
        ):
            await session.initialize()
            listing = await session.call_tool("list_reviews", {})
            assert listing.structuredContent == {"reviews": []}
            assert (await session.call_tool("get_review", {"review_id": samples[0]["id"]})).isError
            created = await session.call_tool("create_review", {"article": "One draft."})
            assert not created.isError and created.structuredContent is not None
            assert (await session.call_tool("create_review", {"article": "Another draft."})).isError
            assert (
                await http.get(f"/reviews/{created.structuredContent['id']}")
            ).status_code == 404
