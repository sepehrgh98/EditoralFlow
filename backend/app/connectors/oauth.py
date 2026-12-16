"""Run SDK OAuth with an editor-bound browser callback and encrypted persistence."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass
from time import time
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

import httpx
from langsmith import tracing_context
from mcp import ClientSession
from mcp.client.auth import OAuthClientProvider
from mcp.shared.auth import OAuthClientInformationFull, OAuthClientMetadata, OAuthToken
from pydantic import AnyUrl, SecretStr

from app.security.limits import DemoLimits
from app.security.workspaces import hash_token

from .client import (
    ConnectorPermissionError,
    open_http_session,
    refuse_scope_challenge,
    validate_oauth_url,
)
from .network import DemoDestinations
from .store import Connection, ConnectorStore, OAuthRegistration

SIGN_IN_TIMEOUT = 300
GITHUB_MCP_URL = httpx.URL("https://api.githubcopilot.com/mcp/readonly")
GITHUB_ISSUER = "https://github.com/login/oauth"
GITHUB_AUTHORIZE_URL = httpx.URL(f"{GITHUB_ISSUER}/authorize")
GITHUB_TOKEN_URL = httpx.URL(f"{GITHUB_ISSUER}/access_token")


class ConnectorOAuthError(Exception):
    """A public error with no upstream details."""


async def _github_oauth_request(request: httpx.Request) -> None:
    if request.headers.get("content-type") == "application/x-www-form-urlencoded":
        if request.url != GITHUB_TOKEN_URL or request.method != "POST":
            raise ConnectorOAuthError("GitHub OAuth requested an unexpected token destination.")
        request.headers["Accept"] = "application/json"
    elif request.url != GITHUB_MCP_URL and not (
        request.method == "GET"
        and request.url.scheme == "https"
        and request.url.port is None
        and request.url.host in {GITHUB_MCP_URL.host, GITHUB_TOKEN_URL.host}
        and request.url.path.startswith("/.well-known/")
        and "authorization" not in request.headers
    ):
        raise ConnectorOAuthError("GitHub OAuth requested an unexpected destination.")


class _Storage:
    def __init__(
        self,
        store: ConnectorStore,
        owner: UUID | None,
        connection: Connection,
        callback_url: str,
        saved: tuple[OAuthToken, OAuthRegistration] | None = None,
        client: OAuthClientInformationFull | None = None,
    ) -> None:
        self.store = store
        self.owner = owner
        self.connection = connection
        self.tokens, registration = saved if saved is not None else (None, None)
        self.client = registration.client if registration is not None else client
        self.provider = OAuthClientProvider(
            server_url=connection.endpoint,
            client_metadata=OAuthClientMetadata(
                client_name="EditoralFlow",
                redirect_uris=[AnyUrl(callback_url)],
                grant_types=["authorization_code", "refresh_token"],
                response_types=["code"],
                token_endpoint_auth_method=(
                    self.client.token_endpoint_auth_method if self.client is not None else "none"
                ),
            ),
            storage=self,
        )
        if registration is not None:
            self.provider.context.oauth_metadata = registration.metadata
            self.provider.context.token_expiry_time = registration.expires_at

    async def get_tokens(self) -> OAuthToken | None:
        return self.tokens

    async def get_client_info(self) -> OAuthClientInformationFull | None:
        return self.client

    async def set_client_info(self, client_info: OAuthClientInformationFull) -> None:
        self.client = client_info

    async def set_tokens(self, tokens: OAuthToken) -> None:
        if self.client is None:
            raise ConnectorOAuthError("OAuth registration is missing.")
        if tokens.refresh_token is None and self.tokens is not None:
            tokens = tokens.model_copy(update={"refresh_token": self.tokens.refresh_token})
        expiry = None if tokens.expires_in is None else time() + max(0, tokens.expires_in - 10)
        registration = OAuthRegistration(
            client=self.client,
            metadata=self.provider.context.oauth_metadata,
            expires_at=expiry,
        )
        if not await self.store.save_tokens(self.owner, self.connection.id, tokens, registration):
            raise ConnectorOAuthError("The connection was removed.")
        self.tokens = tokens
        self.provider.context.current_tokens = tokens
        self.provider.context.token_expiry_time = expiry


@dataclass
class _Pending:
    owner: UUID | None
    connection: Connection
    code: asyncio.Future[tuple[str, str]]
    url: asyncio.Future[str | None]
    expires_at: float
    task: asyncio.Task[bool] | None = None


class ConnectorOAuth:
    def __init__(
        self,
        store: ConnectorStore,
        callback_url: str,
        *,
        limits: DemoLimits | None = None,
        github_client_id: str | None = None,
        github_client_secret: SecretStr | None = None,
    ) -> None:
        validate_oauth_url(callback_url)
        self.store = store
        self.callback_url = callback_url
        self.limits = limits
        self.github_client = (
            OAuthClientInformationFull(
                client_id=github_client_id,
                client_secret=github_client_secret.get_secret_value(),
                redirect_uris=[AnyUrl(callback_url)],
                grant_types=["authorization_code", "refresh_token"],
                response_types=["code"],
                token_endpoint_auth_method="client_secret_post",
                issuer=GITHUB_ISSUER,
            )
            if github_client_id and github_client_secret
            else None
        )
        self.destinations = (
            DemoDestinations(limits.settings.connector_allowed_hosts) if limits else None
        )
        self._pending: dict[str, _Pending] = {}
        self._tasks: set[asyncio.Task[bool]] = set()

    async def reserve(self, owner: UUID | None) -> None:
        if self.limits is not None:
            if owner is None:
                raise ConnectorOAuthError("Sign in as an editor to use connectors.")
            await self.limits.connector(owner)

    async def start(self, owner: UUID | None, endpoint: str) -> tuple[UUID, str]:
        validate_oauth_url(endpoint)
        if httpx.URL(endpoint) == GITHUB_MCP_URL and self.github_client is None:
            raise ValueError("GitHub sign-in needs an OAuth app configured on the backend.")
        if self.destinations is not None:
            self.destinations.require_url(httpx.URL(endpoint))
        await self.reserve(owner)
        loop = asyncio.get_running_loop()
        connection = await self.store.create(owner, endpoint)
        pending = _Pending(
            owner,
            connection,
            loop.create_future(),
            loop.create_future(),
            loop.time() + SIGN_IN_TIMEOUT,
        )
        task = asyncio.create_task(self._authorize(pending))
        pending.task = task
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        try:
            url = await asyncio.shield(pending.url)
        except asyncio.CancelledError:
            task.cancel()
            raise
        if url is None:
            raise ConnectorOAuthError("The MCP server could not start OAuth sign-in.")
        return connection.id, url

    async def _authorize(self, pending: _Pending) -> bool:
        state_key = None
        completed = False
        github = httpx.URL(pending.connection.endpoint) == GITHUB_MCP_URL

        async def redirect(url: str) -> None:
            nonlocal state_key
            if pending.url.done():
                raise ConnectorOAuthError("The server unexpectedly requested sign-in again.")
            validate_oauth_url(url)
            if github:
                target = httpx.URL(url)
                if target.copy_with(query=None) != GITHUB_AUTHORIZE_URL:
                    raise ConnectorOAuthError("GitHub OAuth requested an unexpected sign-in page.")
                # Public repository reads use an unscoped GitHub OAuth token.
                url = str(target.copy_remove_param("scope"))
            if self.destinations is not None:
                target = httpx.URL(url)
                self.destinations.require_url(target)
                async with asyncio.timeout(15):
                    await self.destinations.resolve(
                        target.raw_host.decode("ascii"), target.port or 443
                    )
            state = parse_qs(urlsplit(url).query)["state"][0]
            state_key = hash_token(state)
            self._pending[state_key] = pending
            pending.url.set_result(url)

        async def get_code() -> tuple[str, str | None]:
            return await pending.code

        try:
            storage = _Storage(
                self.store,
                pending.owner,
                pending.connection,
                self.callback_url,
                client=self.github_client if github else None,
            )
            storage.provider.context.redirect_handler = redirect
            storage.provider.context.callback_handler = get_code
            with tracing_context(enabled=False):
                async with (
                    asyncio.timeout_at(pending.expires_at),
                    open_http_session(
                        pending.connection.endpoint,
                        auth=storage.provider,
                        initialize_timeout=SIGN_IN_TIMEOUT,
                        destinations=self.destinations,
                        oauth_request_hook=_github_oauth_request if github else None,
                    ),
                ):
                    completed = storage.tokens is not None
        except Exception:
            # Upstream SDK errors can include whole response bodies and must stay private.
            completed = False
        finally:
            if state_key is not None:
                self._pending.pop(state_key, None)
            if not completed:
                with suppress(Exception):
                    await self.store.disconnect(pending.owner, pending.connection.id)
            if not pending.url.done():
                pending.url.set_result(None)
        return completed

    async def callback(self, owner: UUID | None, state: str, code: str) -> bool:
        key = hash_token(state)
        pending = self._pending.get(key)
        if (
            pending is None
            or pending.owner != owner
            or pending.task is None
            or asyncio.get_running_loop().time() >= pending.expires_at
        ):
            return False
        del self._pending[key]
        pending.code.set_result((code, state))
        try:
            return await asyncio.shield(pending.task)
        except asyncio.CancelledError:
            if pending.task.cancelled():
                return False
            raise

    async def disconnect(self, owner: UUID | None, connection_id: UUID) -> bool:
        removed = await self.store.disconnect(owner, connection_id)
        if removed:
            for pending in self._pending.values():
                if pending.connection.id == connection_id and pending.task is not None:
                    pending.task.cancel()
                    break
        return removed

    async def close(self) -> None:
        tasks = tuple(self._tasks)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    @asynccontextmanager
    async def session(
        self, owner: UUID | None, connection_id: UUID, *, admitted: bool = False
    ) -> AsyncIterator[ClientSession]:
        if not admitted:
            await self.reserve(owner)
        # Reload the latest tokens under a database lock, including across worker processes.
        async with self.store.oauth_lock(connection_id):
            saved = await self.store.load_oauth(owner, connection_id)
            if saved is None:
                raise ConnectorOAuthError("Sign in to this connection first.")
            connection, tokens, registration = saved
            storage = _Storage(
                self.store, owner, connection, self.callback_url, (tokens, registration)
            )
            try:
                with tracing_context(enabled=False):
                    async with open_http_session(
                        connection.endpoint,
                        auth=storage.provider,
                        destinations=self.destinations,
                        oauth_request_hook=(
                            _github_oauth_request
                            if httpx.URL(connection.endpoint) == GITHUB_MCP_URL
                            else None
                        ),
                        response_hook=refuse_scope_challenge,
                    ) as session:
                        yield session
            except BaseExceptionGroup as group:
                # The SDK transport reports request failures through its task group.
                if group.subgroup(ConnectorPermissionError) is not None:
                    raise ConnectorPermissionError from None
                raise
