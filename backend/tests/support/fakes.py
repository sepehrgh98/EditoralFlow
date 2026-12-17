"""Test doubles. `FakeLLM` is a stand-in LLM: returns canned answers and records every call.

Lives in tests/ because only tests use it; production code never imports from here.
"""

import re
from collections import deque
from collections.abc import Awaitable, Callable, Iterable, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, ValidationError

from app.llm.base import LLMClient, LLMError, LLMOutputError, LLMResponse, ModelTier, Usage
from app.llm.tool_calls import AssistantMessage, ToolDefinition, ToolMessage

# A canned answer: text, a model instance, a dict, or an exception to raise.
FakeAnswer = str | BaseModel | dict[str, Any] | Exception


@dataclass(frozen=True)
class FakeCall:
    """One recorded call, so tests can check what an agent sent."""

    method: Literal["generate", "generate_structured", "generate_with_tools"]
    prompt: str
    system: str | None
    tier: ModelTier
    schema: type[BaseModel] | None = None
    messages: tuple[ToolMessage, ...] = ()
    tools: tuple[ToolDefinition, ...] = ()


# Picks the answer from the request; async so a test can make a call wait.
Responder = Callable[["FakeCall"], Awaitable[FakeAnswer]]


class FakeLLM(LLMClient):
    """Returns the given answers in order, one per call.

    Or, with `responder`, asks that function for each answer. Use it when the order of
    calls is not fixed, for example when agents run in parallel.

    Structured answers are validated against the requested schema, exactly like a real
    client would, so a test with wrongly shaped data fails.
    """

    def __init__(
        self, answers: Iterable[FakeAnswer] = (), *, responder: Responder | None = None
    ) -> None:
        self._answers: deque[FakeAnswer] = deque(answers)
        self._responder = responder
        self.calls: list[FakeCall] = []

    def add(self, *answers: FakeAnswer) -> None:
        """Queue more answers."""
        self._answers.extend(answers)

    async def generate(
        self,
        prompt: str,
        *,
        system: str | None = None,
        tier: ModelTier = "fast",
    ) -> LLMResponse[str]:
        call = FakeCall("generate", prompt, system, tier)
        self.calls.append(call)
        answer = await self._answer_for(call)
        if not isinstance(answer, str):
            raise TypeError(f"generate() needs a str answer, got {type(answer).__name__}")
        return LLMResponse(content=answer, usage=self._usage(tier))

    async def generate_structured[S: BaseModel](
        self,
        prompt: str,
        schema: type[S],
        *,
        system: str | None = None,
        tier: ModelTier = "fast",
    ) -> LLMResponse[S]:
        call = FakeCall("generate_structured", prompt, system, tier, schema)
        self.calls.append(call)
        answer = await self._answer_for(call)
        try:
            if isinstance(answer, str):
                content = schema.model_validate_json(answer)
            elif isinstance(answer, BaseModel):
                content = schema.model_validate(answer.model_dump())
            else:
                content = schema.model_validate(answer)
        except ValidationError as exc:
            raise LLMOutputError(f"Answer does not match {schema.__name__}: {exc}") from exc
        return LLMResponse(content=content, usage=self._usage(tier))

    async def generate_with_tools(
        self,
        messages: Sequence[ToolMessage],
        tools: Sequence[ToolDefinition],
        *,
        system: str | None = None,
        tier: ModelTier = "fast",
    ) -> LLMResponse[AssistantMessage]:
        call = FakeCall(
            "generate_with_tools", "", system, tier, messages=tuple(messages), tools=tuple(tools)
        )
        self.calls.append(call)
        answer = await self._answer_for(call)
        value = (
            {"text": answer}
            if isinstance(answer, str)
            else answer.model_dump()
            if isinstance(answer, BaseModel)
            else answer
        )
        try:
            content = AssistantMessage.model_validate(value)
        except ValidationError as exc:
            raise LLMOutputError("FakeLLM returned an invalid tool-calling reply.") from exc
        return LLMResponse(content=content, usage=self._usage(tier))

    async def _answer_for(self, call: FakeCall) -> FakeAnswer:
        if self._responder is None:
            return self._next_answer()
        answer = await self._responder(call)
        if isinstance(answer, Exception):
            raise answer
        return answer

    def _next_answer(self) -> FakeAnswer:
        if not self._answers:
            raise LLMError(f"FakeLLM has no answers left (call #{len(self.calls)})")
        answer = self._answers.popleft()
        if isinstance(answer, Exception):
            raise answer
        return answer

    @staticmethod
    def _usage(tier: ModelTier) -> Usage:
        return Usage(
            model=f"fake-{tier}", input_tokens=0, output_tokens=0, latency_ms=0.0, cost_usd=0.0
        )


class FakeEmbedder:
    """Return deterministic vectors supplied by the test."""

    def __init__(self, vectors: dict[str, list[float]]) -> None:
        self.vectors = vectors

    def embed_documents(self, texts: Iterable[str], *, batch_size: int = 32) -> list[list[float]]:
        return [self.vectors[text].copy() for text in texts]

    def embed_query(self, query: str) -> list[float]:
        return self.vectors[query].copy()


class FakeReranker:
    """Score exact query and paper pairs using test-supplied values."""

    def __init__(self, scores: dict[tuple[str, str], float]) -> None:
        self.scores = scores
        self.calls: list[list[tuple[str, str]]] = []

    def score(self, pairs: Iterable[tuple[str, str]]) -> list[float]:
        self.calls.append(list(pairs))
        return [self.scores[pair] for pair in self.calls[-1]]


def prompt_data(text: str) -> str:
    """Remove only the generated delimiters when asserting original prompt content."""
    return re.sub(
        r'<untrusted id="([0-9a-f]{32})">\n(.*?)\n</untrusted id="\1">',
        r"\2",
        text,
        flags=re.DOTALL,
    )
