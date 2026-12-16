"""Prepare owner-scoped connector read tools and transient outside results."""

from collections.abc import Awaitable, Callable, Iterator
from dataclasses import dataclass, field
from itertools import islice
from json import JSONDecodeError, dumps, loads
from unicodedata import category
from urllib.parse import urlsplit
from uuid import UUID

from langsmith import tracing_context
from mcp import types
from pydantic import JsonValue

from app.llm.base import Usage
from app.llm.tool_calls import ToolDefinition
from app.models.assistant import OutsideSource
from app.security.injection_detector import InjectionDetector
from app.security.untrusted import untrusted

from .store import ConnectorStore
from .tools import ConnectorTool, ConnectorTools

MAX_RESULT_CHARS = 20_000
_MAX_REFERENCES = 5
_SCHEMA_ANNOTATIONS = frozenset({"description", "title", "$comment", "default", "examples"})


@dataclass(frozen=True)
class OutsideRead:
    text: str
    sources: tuple[OutsideSource, ...]
    warning: bool
    usage: tuple[Usage, ...]


@dataclass(frozen=True)
class ReadTool:
    app: str
    definition: ToolDefinition
    call: Callable[[dict[str, JsonValue]], Awaitable[OutsideRead]]


@dataclass(frozen=True)
class ProposableTool:
    owner: UUID | None
    app: str
    tool: ConnectorTool
    definition: ToolDefinition


@dataclass(frozen=True)
class ConnectorAccess:
    connected: bool
    tools: dict[str, ReadTool]
    proposals: dict[str, ProposableTool] = field(default_factory=dict)


def _schema_for_model(value: object) -> object:
    if isinstance(value, list):
        return [_schema_for_model(item) for item in value]
    if not isinstance(value, dict):
        return value
    schema = {}
    for key, item in value.items():
        if key in _SCHEMA_ANNOTATIONS:
            if key == "description" and isinstance(item, str):
                schema[key] = untrusted(item[:500])
        elif key in {"properties", "patternProperties", "$defs", "definitions", "dependentSchemas"}:
            if isinstance(item, dict):
                schema[key] = {name: _schema_for_model(child) for name, child in item.items()}
        elif key in {"enum", "const"}:
            schema[key] = item
        else:
            schema[key] = _schema_for_model(item)
    return schema


def _clean(text: str) -> str:
    return "".join(char for char in text if char in "\n\t" or not category(char).startswith("C"))


def _source(app: str, title: object, url: object) -> OutsideSource | None:
    if not isinstance(title, str) or not isinstance(url, str) or not 0 < len(url) <= 2048:
        return None
    title = " ".join(_clean(title[:300]).split())
    if not title or _clean(url) != url or any(char.isspace() for char in url) or "\\" in url:
        return None
    try:
        parsed = urlsplit(url)
        if parsed.scheme not in {"https", "http"} or not parsed.hostname or "@" in parsed.netloc:
            return None
        _ = parsed.port
    except ValueError:
        return None
    return OutsideSource(app=app, title=title, url=url)


def _extract_sources(app: str, value: object, depth: int = 0) -> Iterator[OutsideSource]:
    if depth > 4:
        return
    if isinstance(value, list):
        for item in value[:20]:
            yield from _extract_sources(app, item, depth + 1)
    elif isinstance(value, dict):
        title = value.get("title") or value.get("subject") or value.get("name")
        url = value.get("url") or value.get("webUrl") or value.get("permalink")
        if source := _source(app, title, url):
            yield source
        for name in ("result", "results", "items", "data", "messages", "documents"):
            if name in value:
                yield from _extract_sources(app, value[name], depth + 1)


def _screen_text(value: object, depth: int = 0) -> Iterator[str]:
    if depth > 12:
        return
    if isinstance(value, str):
        yield value
    elif isinstance(value, list):
        for child in value:
            yield from _screen_text(child, depth + 1)
    elif isinstance(value, dict):
        for key, child in value.items():
            yield str(key)
            yield from _screen_text(child, depth + 1)


def _bounded_text(parts: Iterator[str]) -> str:
    remaining = MAX_RESULT_CHARS
    text = []
    for part in parts:
        if remaining <= 0:
            break
        text.append(part[:remaining])
        remaining -= len(text[-1]) + 1
    return "\n".join(text)


async def prepare_result(
    app: str, result: types.CallToolResult, detector: InjectionDetector
) -> OutsideRead:
    if result.isError:
        raise ValueError("The connected app could not complete the read.")
    fragments: list[str] = []
    references: list[OutsideSource] = []
    if result.structuredContent is not None:
        data = result.structuredContent
        fragments.append(dumps(data, ensure_ascii=False)[:MAX_RESULT_CHARS])
        references.extend(islice(_extract_sources(app, data), _MAX_REFERENCES))
    else:
        remaining = MAX_RESULT_CHARS
        for block in result.content:
            if isinstance(block, types.TextContent) and remaining > 0:
                text = block.text[:remaining]
                fragments.append(text)
                remaining -= len(text) + 1
                try:
                    value = loads(text)
                except (JSONDecodeError, RecursionError):
                    continue
                references.extend(
                    islice(_extract_sources(app, value), _MAX_REFERENCES - len(references))
                )
            elif isinstance(block, types.ResourceLink) and len(references) < _MAX_REFERENCES:
                if source := _source(app, block.title or block.name, str(block.uri)):
                    references.append(source)
            elif (
                isinstance(block, types.EmbeddedResource)
                and isinstance(block.resource, types.TextResourceContents)
                and remaining > 0
            ):
                text = block.resource.text[:remaining]
                fragments.append(text)
                remaining -= len(text) + 1
    raw = "\n".join(fragments)[:MAX_RESULT_CHARS]
    screening = (
        _bounded_text(_screen_text(result.structuredContent))
        if result.structuredContent is not None
        else raw
    )
    with tracing_context(enabled=False):
        detected, usage = await detector.detect(screening)
    return OutsideRead(_clean(raw), tuple(references), bool(detected), tuple(usage))


class ConnectorReads:
    def __init__(self, store: ConnectorStore, tools: ConnectorTools, detector: InjectionDetector):
        self._store = store
        self._tools = tools
        self._detector = detector

    async def access(self, owner: UUID | None) -> ConnectorAccess:
        connections = [
            connection for connection in await self._store.list(owner) if connection.connected
        ]
        definitions: dict[str, ReadTool] = {}
        proposals: dict[str, ProposableTool] = {}
        for connection in connections:
            app = urlsplit(connection.endpoint).netloc
            for tool in await self._tools.list_tools(owner, connection.id):
                if tool.allows_read:
                    definitions[tool.name] = self._read_tool(owner, app, tool)
                elif tool.allows_write:
                    proposals[tool.name] = ProposableTool(
                        owner,
                        app,
                        tool,
                        connector_definition(
                            app, tool, "Propose a change for explicit editor approval"
                        ),
                    )
        return ConnectorAccess(bool(connections), definitions, proposals)

    def _read_tool(self, owner: UUID | None, app: str, tool: ConnectorTool) -> ReadTool:
        async def execute(arguments: dict[str, JsonValue]) -> OutsideRead:
            result = await self._tools.call_read(owner, tool, arguments)
            return await prepare_result(app, result, self._detector)

        return ReadTool(app, connector_definition(app, tool, "Read"), execute)


def connector_definition(app: str, tool: ConnectorTool, operation: str) -> ToolDefinition:
    return ToolDefinition.model_validate(
        {
            "name": tool.name,
            "description": (
                f"{operation}. {untrusted(f'Connected app {app}: {tool.remote_name}')}\n"
                f"{tool.untrusted_description}"
            ),
            "input_schema": _schema_for_model(tool.input_schema),
        }
    )
