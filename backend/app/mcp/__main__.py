"""Run the EditoralFlow MCP server over standard input and output."""

import asyncio
import sys
from contextlib import redirect_stdout

from app.core.config import Settings, get_settings
from app.core.logging import setup_logging
from app.llm.base import LLMClient
from app.llm.factory import build_llm_client
from app.main import open_services
from app.mcp.server import create_server
from app.observability.client import observe_client
from mcp.server.stdio import stdio_server


async def serve_stdio(settings: Settings, client: LLMClient) -> None:
    setup_logging(settings.log_level)
    async with stdio_server() as (read, write):
        # The SDK has captured the protocol stream. Send library output to stderr.
        with redirect_stdout(sys.stderr):
            async with (
                observe_client(client, settings) as (observed, _),
                open_services(settings, observed) as services,
            ):
                server = create_server(
                    services.tools,
                    allow_write=settings.mcp_allow_write,
                    audit=services.repository.audit if services.repository else None,
                )
                await server.run(read, write, server.create_initialization_options())


def main() -> None:
    settings = get_settings()
    asyncio.run(serve_stdio(settings, build_llm_client(settings)))


if __name__ == "__main__":
    main()
