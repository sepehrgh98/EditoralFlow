"""LLM client for Claude via the Anthropic API (paid per token)."""

import logging
import time
from collections.abc import Sequence
from itertools import groupby
from typing import Any

import anthropic
from anthropic import AsyncAnthropic, transform_schema
from anthropic.types import Message
from pydantic import BaseModel, ValidationError

from app.core.config import Settings
from app.llm.base import (
    LLMClient,
    LLMError,
    LLMOutputError,
    LLMResponse,
    LLMTransientError,
    ModelTier,
    Usage,
    log_usage,
)
from app.llm.pricing import estimate_cost
from app.llm.tool_calls import (
    AssistantMessage,
    ToolCall,
    ToolDefinition,
    ToolMessage,
    ToolResultMessage,
    UserMessage,
)

logger = logging.getLogger(__name__)


class AnthropicClient(LLMClient):
    """Calls Claude.

    Retries and timeouts: the Anthropic SDK retries rate limits (429), server errors (5xx)
    and network errors with exponential backoff, `llm_max_retries` times, and stops each
    attempt after `llm_timeout_seconds`.

    Structured output: JSON outputs (`output_config.format`). The API makes Claude answer
    in the schema's shape; we still validate with Pydantic and retry once if it fails.
    """

    def __init__(self, settings: Settings, sdk: AsyncAnthropic | None = None) -> None:
        if sdk is None:
            if settings.anthropic_api_key is None:
                raise LLMError("ANTHROPIC_API_KEY is not set")
            sdk = AsyncAnthropic(
                api_key=settings.anthropic_api_key.get_secret_value(),
                timeout=settings.llm_timeout_seconds,
                max_retries=settings.llm_max_retries,
            )
        self._sdk = sdk
        self._max_tokens = settings.llm_max_tokens
        self._models: dict[ModelTier, str] = {
            "fast": settings.anthropic_fast_model,
            "strong": settings.anthropic_strong_model,
        }

    async def generate(
        self,
        prompt: str,
        *,
        system: str | None = None,
        tier: ModelTier = "fast",
    ) -> LLMResponse[str]:
        model = self._models[tier]
        message, latency_ms = await self._call(model, prompt, system, output_format=None)
        usage = self._usage(model, [message], latency_ms)
        log_usage(logger, usage)
        return LLMResponse(content=_text_of(message), usage=usage)

    async def generate_structured[S: BaseModel](
        self,
        prompt: str,
        schema: type[S],
        *,
        system: str | None = None,
        tier: ModelTier = "fast",
    ) -> LLMResponse[S]:
        model = self._models[tier]
        output_format = {"type": "json_schema", "schema": transform_schema(schema)}
        messages: list[Message] = []
        total_latency_ms = 0.0

        for attempt in (1, 2):  # one retry if the answer does not fit the schema
            message, latency_ms = await self._call(model, prompt, system, output_format)
            messages.append(message)
            total_latency_ms += latency_ms
            try:
                content = schema.model_validate_json(_text_of(message))
            except ValidationError as exc:
                logger.warning(
                    "answer does not match %s (attempt %d): %s", schema.__name__, attempt, exc
                )
                continue
            usage = self._usage(model, messages, total_latency_ms)
            log_usage(logger, usage)
            return LLMResponse(content=content, usage=usage)

        log_usage(logger, self._usage(model, messages, total_latency_ms))
        raise LLMOutputError(f"Claude's answer did not match {schema.__name__} after 2 attempts")

    async def generate_with_tools(
        self,
        messages: Sequence[ToolMessage],
        tools: Sequence[ToolDefinition],
        *,
        system: str | None = None,
        tier: ModelTier = "fast",
    ) -> LLMResponse[AssistantMessage]:
        model = self._models[tier]
        message, latency_ms = await self._request(
            model,
            _tool_messages(messages),
            system,
            tools=[
                {
                    "name": tool.name,
                    "description": tool.description,
                    "input_schema": tool.input_schema,
                }
                for tool in tools
            ],
        )
        usage = self._usage(model, [message], latency_ms)
        log_usage(logger, usage)
        self._check_stop(message)
        try:
            calls = [
                ToolCall.model_validate(
                    {"id": block.id, "name": block.name, "arguments": block.input}
                )
                for block in message.content
                if block.type == "tool_use"
            ]
            if message.stop_reason == "tool_use" and not calls:
                raise ValueError("Missing tool calls.")
            answer = AssistantMessage(text=_text_of(message), tool_calls=calls)
        except ValueError as exc:
            raise LLMOutputError("Claude returned an invalid tool-calling reply.") from exc
        return LLMResponse(content=answer, usage=usage)

    async def _call(
        self,
        model: str,
        prompt: str,
        system: str | None,
        output_format: dict[str, object] | None,
    ) -> tuple[Message, float]:
        message, latency_ms = await self._request(
            model, [{"role": "user", "content": prompt}], system, output_format=output_format
        )
        self._check_stop(message)
        return message, latency_ms

    async def _request(
        self,
        model: str,
        messages: list[dict[str, Any]],
        system: str | None,
        *,
        output_format: dict[str, object] | None = None,
        tools: list[dict[str, Any]] | None = None,
    ) -> tuple[Message, float]:
        kwargs: dict[str, object] = {
            "model": model,
            "max_tokens": self._max_tokens,
            "messages": messages,
        }
        if system:
            kwargs["system"] = system
        if tools:
            kwargs["tools"] = tools
        if output_format:
            kwargs["output_config"] = {"format": output_format}

        start = time.perf_counter()
        try:
            message = await self._sdk.messages.create(**kwargs)  # type: ignore[call-overload]
        except anthropic.AuthenticationError as exc:
            raise LLMError("Anthropic rejected the API key (check ANTHROPIC_API_KEY)") from exc
        except anthropic.RateLimitError as exc:
            raise LLMTransientError("Anthropic rate limit hit; retries exhausted") from exc
        except anthropic.APITimeoutError as exc:
            raise LLMTransientError("Anthropic request timed out; retries exhausted") from exc
        except anthropic.APIConnectionError as exc:
            raise LLMTransientError("Could not connect to the Anthropic API") from exc
        except anthropic.APIStatusError as exc:
            error = (
                LLMTransientError
                if exc.status_code in (408, 409) or exc.status_code >= 500
                else LLMError
            )
            raise error(f"Anthropic API error {exc.status_code}: {exc.message}") from exc
        return message, (time.perf_counter() - start) * 1000

    def _check_stop(self, message: Message) -> None:
        if message.stop_reason == "refusal":
            raise LLMError("Claude declined to answer this request (stop_reason=refusal)")
        if message.stop_reason == "max_tokens":
            raise LLMOutputError(
                f"Claude's answer was cut off at {self._max_tokens} tokens (raise LLM_MAX_TOKENS)"
            )

    @staticmethod
    def _usage(model: str, messages: list[Message], latency_ms: float) -> Usage:
        """Add up tokens over all attempts, so a retried call shows its full cost."""
        input_tokens = sum(m.usage.input_tokens for m in messages)
        output_tokens = sum(m.usage.output_tokens for m in messages)
        return Usage(
            model=model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            latency_ms=latency_ms,
            cost_usd=estimate_cost(model, input_tokens, output_tokens),
        )


def _text_of(message: Message) -> str:
    """Join the text blocks of a reply (thinking blocks are skipped)."""
    return "".join(block.text for block in message.content if block.type == "text")


def _tool_messages(messages: Sequence[ToolMessage]) -> list[dict[str, Any]]:
    turns: list[dict[str, Any]] = []
    # Claude expects every result in a parallel batch in the same user turn.
    for _, group in groupby(messages, key=lambda turn: isinstance(turn, ToolResultMessage)):
        results = []
        for turn in group:
            if isinstance(turn, ToolResultMessage):
                results.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": turn.call_id,
                        "content": turn.text,
                        "is_error": turn.is_error,
                    }
                )
            elif isinstance(turn, UserMessage):
                turns.append({"role": "user", "content": turn.text})
            else:
                content: list[dict[str, Any]] = []
                if turn.text.strip():
                    content.append({"type": "text", "text": turn.text})
                content.extend(
                    {"type": "tool_use", "id": call.id, "name": call.name, "input": call.arguments}
                    for call in turn.tool_calls
                )
                turns.append({"role": "assistant", "content": content})
        if results:
            turns.append({"role": "user", "content": results})
    return turns
