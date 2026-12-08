"""Typed tools shared by the MCP server and the editor's assistant."""

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, StringConstraints

type ToolOrigin = Literal["builtin"] | UUID

type Nonblank = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class ToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ToolError(Exception):
    """A tool could not complete an otherwise valid request."""


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    access: Literal["read", "write"]
    input_model: type[BaseModel]
    output_model: type[BaseModel]
    call: Callable[[Mapping[str, object]], Awaitable[BaseModel]]
    origin: ToolOrigin = "builtin"


def define_tool[Input: BaseModel, Output: BaseModel](
    name: str,
    description: str,
    access: Literal["read", "write"],
    input_model: type[Input],
    output_model: type[Output],
    handler: Callable[[Input], Awaitable[Output]],
) -> Tool:
    async def call(arguments: Mapping[str, object]) -> BaseModel:
        return output_model.model_validate(await handler(input_model.model_validate(arguments)))

    return Tool(name, description, access, input_model, output_model, call)


class ToolRegistry:
    def __init__(self, *tools: Tool) -> None:
        self._tools = {tool.name: tool for tool in tools}
        if len(self._tools) != len(tools):
            raise ValueError("Tool names must be unique.")

    def list_tools(self, *, allow_write: bool = False) -> tuple[Tool, ...]:
        return tuple(
            tool
            for tool in self._tools.values()
            if tool.origin == "builtin" and (allow_write or tool.access == "read")
        )

    async def call(
        self, name: str, arguments: Mapping[str, object], *, allow_write: bool = False
    ) -> BaseModel:
        tool = self._tools.get(name)
        if tool is None or tool.origin != "builtin" or (tool.access == "write" and not allow_write):
            raise ToolError(f"Tool is unavailable: {name}")
        return await tool.call(arguments)
