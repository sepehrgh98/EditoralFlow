"""Demo connector egress policy, enforced before opening a socket."""

from __future__ import annotations

import asyncio
import re
import socket
from collections.abc import AsyncIterator, Iterable
from ipaddress import IPv6Address, ip_address, ip_network
from typing import cast

import httpcore
import httpx

_HOST = re.compile(
    r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+"
)
_TRANSLATION_NETWORKS = tuple(
    map(ip_network, ("64:ff9b::/96", "64:ff9b:1::/48", "2001::/32", "2002::/16"))
)


class ConnectorDestinationError(ValueError):
    """An unapproved or non-public connector destination."""


def _public(address: str) -> bool:
    ip = ip_address(address)
    if isinstance(ip, IPv6Address) and (
        ip.scope_id or ip.ipv4_mapped or any(ip in network for network in _TRANSLATION_NETWORKS)
    ):
        return False
    return ip.is_global and not ip.is_multicast and not ip.is_reserved


class DemoDestinations:
    def __init__(self, hosts: Iterable[str]) -> None:
        self._hosts = frozenset(host.strip().lower() for host in hosts)
        if any(
            not _HOST.fullmatch(host) or host.rsplit(".", 1)[-1].isdigit() for host in self._hosts
        ):
            raise ValueError("CONNECTOR_ALLOWED_HOSTS must contain exact DNS hostnames.")

    def require_url(self, url: httpx.URL) -> None:
        if (
            url.scheme != "https"
            or url.raw_host.decode("ascii") not in self._hosts
            or url.userinfo
            or url.fragment
            or url.port == 0
        ):
            raise ConnectorDestinationError(
                "Demo connectors require HTTPS and an explicitly allowed hostname."
            )

    async def resolve(self, host: str, port: int) -> tuple[str, ...]:
        if host not in self._hosts:
            raise ConnectorDestinationError("This connector hostname is not allowed.")
        try:
            addresses = await asyncio.get_running_loop().getaddrinfo(
                host, port, type=socket.SOCK_STREAM
            )
            ips = tuple(dict.fromkeys(str(record[4][0]) for record in addresses))
            if ips and all(_public(ip) for ip in ips):
                return ips
        except (OSError, ValueError):
            pass
        raise ConnectorDestinationError("This connector hostname must resolve to public addresses.")


class _PinnedNetwork(httpcore.AsyncNetworkBackend):
    def __init__(self, destinations: DemoDestinations) -> None:
        self._destinations = destinations
        self._backend = cast(httpcore.AsyncNetworkBackend, httpcore.AnyIOBackend())

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Iterable[httpcore.SOCKET_OPTION] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        try:
            async with asyncio.timeout(timeout):
                addresses = await self._destinations.resolve(host, port)
                for address in addresses:
                    try:
                        # httpcore still uses the original origin for Host, SNI and verification.
                        return await self._backend.connect_tcp(
                            address,
                            port,
                            local_address=local_address,
                            socket_options=socket_options,
                        )
                    except httpcore.ConnectError:
                        continue
        except TimeoutError:
            raise httpcore.ConnectTimeout("Connector connection timed out.") from None
        raise httpcore.ConnectError("The connector could not be reached.")


class _ResponseStream(httpx.AsyncByteStream):
    def __init__(self, response: httpcore.Response) -> None:
        self._response = response

    async def __aiter__(self) -> AsyncIterator[bytes]:
        try:
            async for chunk in self._response.aiter_stream():
                yield chunk
        except (httpcore.NetworkError, httpcore.ProtocolError, httpcore.TimeoutException):
            raise httpx.ReadError("The connector response was interrupted.") from None

    async def aclose(self) -> None:
        await self._response.aclose()


class DemoConnectorTransport(httpx.AsyncBaseTransport):
    def __init__(self, destinations: DemoDestinations) -> None:
        self._destinations = destinations
        self._pool = httpcore.AsyncConnectionPool(network_backend=_PinnedNetwork(destinations))

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self._destinations.require_url(request.url)
        # Request extensions come from the SDK. Keep only timeouts so TLS uses the URL hostname.
        outbound = httpcore.Request(
            request.method,
            httpcore.URL(
                scheme=request.url.raw_scheme,
                host=request.url.raw_host,
                port=request.url.port,
                target=request.url.raw_path,
            ),
            headers=request.headers.raw,
            content=request.stream,
            extensions={"timeout": request.extensions.get("timeout", {})},
        )
        try:
            response = await self._pool.handle_async_request(outbound)
        except (httpcore.NetworkError, httpcore.ProtocolError, httpcore.TimeoutException):
            raise httpx.RequestError("The connector request failed.", request=request) from None
        return httpx.Response(
            response.status, headers=response.headers, stream=_ResponseStream(response)
        )

    async def aclose(self) -> None:
        await self._pool.aclose()
