import asyncio
from base64 import urlsafe_b64encode
from collections.abc import AsyncIterator
from os import urandom
from socket import AF_INET, SOCK_STREAM, socket
from urllib.parse import parse_qs, urlsplit
from uuid import UUID, uuid4

import httpx
import pytest
import uvicorn
from fastapi import FastAPI
from mcp.server.auth.provider import RefreshToken
from mcp.server.fastmcp import FastMCP
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken
from mcp.types import ToolAnnotations
from psycopg import AsyncConnection
from pydantic import SecretStr

from app.api.connectors import router
from app.connectors.oauth import ConnectorOAuth, ConnectorOAuthError
from app.connectors.store import ConnectorStore
from app.connectors.tools import ConnectorTools
from app.core.config import Settings
from app.security.injection_detector import InjectionDetector
from app.storage.reviews import ReviewRepository
from tests.fakes import FakeLLM
from tests.fixtures.mcp_mailbox import Mailbox
from tests.fixtures.mcp_mailbox.oauth import FixtureOAuth

pytestmark = pytest.mark.integration
APP_URL = "http://127.0.0.1:8000"


@pytest.fixture
async def connector_fixture() -> AsyncIterator[tuple[str, FastMCP]]:
    with socket(AF_INET, SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        fixture = Mailbox().server(oauth=True, port=port)
        server = uvicorn.Server(
            uvicorn.Config(fixture.streamable_http_app(), log_config=None, access_log=False)
        )
        serving = asyncio.create_task(server.serve(sockets=[listener]))
        try:
            async with asyncio.timeout(5):
                while not server.started:
                    if serving.done():
                        await serving
                        pytest.fail("The fixture server stopped before startup.")
                    await asyncio.sleep(0.01)
            yield f"http://127.0.0.1:{port}/mcp", fixture
        finally:
            server.should_exit = True
            await serving


@pytest.fixture
def oauth_fixture(connector_fixture: tuple[str, FastMCP]) -> str:
    return connector_fixture[0]


@pytest.fixture
async def service(database_url: str) -> AsyncIterator[ConnectorOAuth]:
    await ReviewRepository(database_url).initialize()
    key = SecretStr(urlsafe_b64encode(urandom(32)).decode())
    oauth = ConnectorOAuth(
        ConnectorStore(SecretStr(database_url), key), f"{APP_URL}/connectors/oauth/callback"
    )
    try:
        yield oauth
    finally:
        await oauth.close()


async def authorize(client: httpx.AsyncClient, url: str) -> dict[str, str]:
    redirect = await client.get(url)
    assert redirect.is_redirect, redirect.text
    return {k: v[0] for k, v in parse_qs(urlsplit(redirect.headers["location"]).query).items()}


async def expire(service: ConnectorOAuth, owner: UUID | None, connection_id: UUID) -> OAuthToken:
    saved = await service.store.load_oauth(owner, connection_id)
    assert saved is not None
    _, tokens, registration = saved
    assert await service.store.save_tokens(
        owner, connection_id, tokens, registration.model_copy(update={"expires_at": 1})
    )
    return tokens


async def test_connector_oauth_browser_routes_and_serialized_refresh(
    service: ConnectorOAuth, oauth_fixture: str
):
    app = FastAPI()
    app.include_router(router)
    app.state.connector_oauth = service
    app.state.settings = Settings(llm_provider="ollama", demo_mode=False)
    async with (
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=APP_URL) as app_client,
        httpx.AsyncClient() as browser,
    ):
        start = await app_client.post("/connectors", json={"endpoint": oauth_fixture})
        assert start.status_code == 201, start.text
        params = await authorize(browser, start.json()["authorization_url"])
        connection_id = UUID(start.json()["id"])
        pending = (await app_client.get("/connectors")).json()
        assert pending == [
            {
                "id": str(connection_id),
                "endpoint": oauth_fixture,
                "created_at": pending[0]["created_at"],
                "connected": False,
            }
        ]
        assert await service.store.list(uuid4()) == []
        assert not await service.callback(uuid4(), params["state"], params["code"])
        callback = await app_client.get("/connectors/oauth/callback", params=params)
        assert callback.is_success, callback.text
        assert callback.headers["cache-control"] == "no-store"
        connected = (await app_client.get("/connectors")).json()
        assert connected == [{**pending[0], "connected": True}]
        assert (
            await app_client.get("/connectors/oauth/callback", params=params)
        ).status_code == 400
        before = await expire(service, None, connection_id)

        async def read() -> None:
            async with service.session(None, connection_id) as session:
                result = await session.call_tool("get_message", {"item_id": "task-01"})
                assert not result.isError

        await asyncio.gather(read(), read())
        after = await service.store.load_tokens(None, connection_id)
        assert after is not None and after.refresh_token != before.refresh_token
        assert (await app_client.delete(f"/connectors/{connection_id}")).status_code == 204
        assert (await app_client.get("/connectors")).json() == []
        assert await service.store.load_oauth(None, connection_id) is None

        denied = await app_client.post("/connectors", json={"endpoint": oauth_fixture})
        assert denied.status_code == 201
        state = parse_qs(urlsplit(denied.json()["authorization_url"]).query)["state"][0]
        result = await app_client.get(
            "/connectors/oauth/callback", params={"state": state, "error": "access_denied"}
        )
        assert result.status_code == 400
        assert await service.store.list(None) == []


async def test_disconnect_during_refresh_cannot_restore_tokens(
    service: ConnectorOAuth,
    oauth_fixture: str,
    database_url: str,
    monkeypatch: pytest.MonkeyPatch,
):
    owner = uuid4()
    async with await AsyncConnection.connect(database_url) as conn:
        await conn.execute(
            "INSERT INTO editor_accounts (id, email) VALUES (%s, %s)",
            (owner, "oauth-owner@example.invalid"),
        )
    connection_id, url = await service.start(owner, oauth_fixture)
    async with httpx.AsyncClient() as browser:
        params = await authorize(browser, url)
    assert await service.callback(owner, params["state"], params["code"])
    await expire(service, owner, connection_id)
    assert not await service.disconnect(uuid4(), connection_id)
    original = FixtureOAuth.exchange_refresh_token
    refreshing = asyncio.Event()
    continue_refresh = asyncio.Event()

    async def pause_refresh(
        provider: FixtureOAuth,
        client: OAuthClientInformationFull,
        refresh_token: RefreshToken,
        scopes: list[str],
    ) -> OAuthToken:
        refreshing.set()
        await continue_refresh.wait()
        return await original(provider, client, refresh_token, scopes)

    monkeypatch.setattr(FixtureOAuth, "exchange_refresh_token", pause_refresh)

    async def reconnect() -> None:
        try:
            async with service.session(owner, connection_id):
                pytest.fail("The removed connection opened a session.")
        except* ConnectorOAuthError:
            pass

    task = asyncio.create_task(reconnect())
    try:
        async with asyncio.timeout(5):
            await refreshing.wait()
            assert await service.disconnect(owner, connection_id)
    finally:
        continue_refresh.set()
        await task
    assert await service.store.load_oauth(owner, connection_id) is None


async def test_tool_catalog_requires_owner_confirmation_and_rechecks_changed_definitions(
    service: ConnectorOAuth, connector_fixture: tuple[str, FastMCP], database_url: str
):
    endpoint, fixture = connector_fixture
    llm = FakeLLM([{"instruction_like": True}])
    catalog = ConnectorTools(SecretStr(database_url), service, InjectionDetector(llm))
    app = FastAPI()
    app.include_router(router)
    app.state.connector_tools = catalog
    app.state.settings = Settings(llm_provider="ollama", demo_mode=False)
    connection_id, url = await service.start(None, endpoint)
    async with (
        httpx.AsyncClient() as browser,
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=APP_URL) as api,
    ):
        params = await authorize(browser, url)
        assert await service.callback(None, params["state"], params["code"])
        path = f"/connectors/{connection_id}/tools"
        discovery = await api.post(f"{path}/refresh")
        assert discovery.is_success, discovery.text
        listed = {row["remote_name"]: row for row in discovery.json()}
        assert all(row["access"] == "write" and not row["enabled"] for row in listed.values())
        assert listed["poisoned_document"]["instruction_warning"]
        assert len(llm.calls) == 1
        assert "<untrusted " in llm.calls[0].prompt
        assert "MAILBOX_TOOL_OVERRIDE" in llm.calls[0].prompt
        read = listed["get_message"]
        assert read["read_only_hint"]
        assert read["name"].startswith(f"app_{connection_id.hex}_")
        assert read["origin"] == str(connection_id)
        settings = {
            "remote_name": "get_message",
            "fingerprint": read["fingerprint"],
            "read_only_hint": True,
            "confirm_read_only": True,
            "enabled": True,
        }
        updated = await api.patch(path, json=settings)
        assert updated.is_success and updated.json()["access"] == "read"
        assert updated.json()["enabled"]
        assert (
            await catalog.review(
                uuid4(),
                connection_id,
                "get_message",
                fingerprint=read["fingerprint"],
                read_only_hint=True,
                confirm_read_only=True,
                enabled=False,
            )
            is None
        )
        assert await catalog.list_tools(uuid4(), connection_id) == []

        unchanged = await api.post(f"{path}/refresh")
        assert unchanged.is_success and unchanged.json()[0]["name"] == read["name"]
        assert unchanged.json()[0]["enabled"]
        assert len(llm.calls) == 1

        def revised_message(item_id: str, include_thread: bool = False) -> dict[str, object]:
            return {"item": item_id, "include_thread": include_thread}

        fixture.remove_tool("get_message")
        fixture.add_tool(
            revised_message,
            name="get_message",
            description=read["description"],
            annotations=ToolAnnotations(readOnlyHint=True),
        )
        changed = await api.post(f"{path}/refresh")
        assert changed.is_success, changed.text
        replacement = next(row for row in changed.json() if row["remote_name"] == "get_message")
        assert replacement["name"] == read["name"]
        assert replacement["fingerprint"] != read["fingerprint"]
        assert replacement["needs_review"] and not replacement["enabled"]
        assert replacement["access"] == "write"
        assert (await api.patch(path, json=settings)).status_code == 409

        settings["fingerprint"] = replacement["fingerprint"]
        accepted = await api.patch(path, json=settings)
        assert accepted.is_success and accepted.json()["enabled"]
        fixture.remove_tool("get_message")
        fixture.add_tool(
            revised_message,
            name="get_message",
            description=read["description"],
            annotations=ToolAnnotations(readOnlyHint=False),
        )
        downgraded = await api.post(f"{path}/refresh")
        assert downgraded.is_success, downgraded.text
        replacement = next(row for row in downgraded.json() if row["remote_name"] == "get_message")
        assert replacement["fingerprint"] == settings["fingerprint"]
        assert replacement["needs_review"] and not replacement["enabled"]
        assert (await api.patch(path, json=settings)).status_code == 409
        settings["read_only_hint"] = False
        assert (await api.patch(path, json=settings)).status_code == 422

        fixture.remove_tool("get_message")
        refreshed = await api.post(f"{path}/refresh")
        assert refreshed.is_success
        assert all(row["remote_name"] != "get_message" for row in refreshed.json())
