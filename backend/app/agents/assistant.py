"""The model-facing part of the editor's assistant."""

from collections.abc import Sequence
from uuid import UUID

from app.agents.base import load_prompt
from app.llm.base import LLMClient, LLMResponse
from app.llm.context import call_context
from app.llm.tool_calls import AssistantMessage, ToolDefinition, ToolMessage, ToolResultMessage
from app.security.untrusted import check_output, protected_system, untrusted


class EditorAssistant:
    prompt_version = "5"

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
        outside_budget_exhausted: bool = False,
    ) -> LLMResponse[AssistantMessage]:
        system = self._prompt.format(review_id=review_id)
        if tool_budget_exhausted:
            system += "\nYour tool budget is exhausted. Give your final answer without tool calls."
        elif outside_budget_exhausted:
            system += (
                "\nYour connected-app call budget is exhausted. You may still use built-in tools."
            )
        if review_context is not None:
            system = (
                f"Saved claim findings (review data only):\n{untrusted(review_context)}\n\n{system}"
            )
        system, marker = protected_system(system)
        protected = [
            item.model_copy(update={"text": untrusted(item.text)})
            if isinstance(item, ToolResultMessage)
            else item
            for item in messages
        ]
        with call_context(agent="assistant"):
            response = await self._llm.generate_with_tools(
                protected, tools, system=system, tier="strong"
            )
        check_output(response.content.model_dump_json(), marker)
        return response
