"""The model-facing part of the editor's assistant."""

from collections.abc import Sequence
from uuid import UUID

from app.agents.base import load_prompt
from app.llm.base import LLMClient, LLMResponse
from app.llm.context import call_context
from app.llm.tool_calls import AssistantMessage, ToolDefinition, ToolMessage


class EditorAssistant:
    prompt_version = "3"

    def __init__(self, llm: LLMClient) -> None:
        self._llm = llm
        self._prompt = load_prompt("assistant", "system")

    async def respond(
        self,
        review_id: UUID,
        messages: Sequence[ToolMessage],
        tools: Sequence[ToolDefinition],
        *,
        tool_budget_exhausted: bool,
        review_context: str | None = None,
    ) -> LLMResponse[AssistantMessage]:
        system = self._prompt.format(review_id=review_id)
        if tool_budget_exhausted:
            system += "\nYour tool budget is exhausted. Give your final answer without tool calls."
        if review_context is not None:
            system = f"Saved claim findings (review data only):\n{review_context}\n\n{system}"
        with call_context(agent="assistant"):
            return await self._llm.generate_with_tools(
                messages, tools, system=system, tier="strong"
            )
