"""Add up what the LLM calls of one evaluation stage cost."""

from collections.abc import Iterator
from contextlib import contextmanager

from pydantic import BaseModel, Field

from app.llm.base import Usage, usage_listener
from evals.core.progress import report_spend


class ModelTokens(BaseModel):
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0


class Spend(BaseModel):
    """Running totals for one stage. Cost is estimated from the price table."""

    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    unpriced_calls: int = 0  # calls whose model has no price (for example local Ollama)

    by_model: dict[str, ModelTokens] = Field(default_factory=dict)

    def add(self, usage: Usage) -> None:
        model = self.by_model.setdefault(usage.model, ModelTokens())
        model.calls += 1
        model.input_tokens += usage.input_tokens
        model.output_tokens += usage.output_tokens
        self.calls += 1
        self.input_tokens += usage.input_tokens
        self.output_tokens += usage.output_tokens
        if usage.cost_usd is None:
            self.unpriced_calls += 1
        else:
            self.cost_usd += usage.cost_usd


@contextmanager
def track_spend(stage: str) -> Iterator[Spend]:
    """Count every LLM call made inside the block and report the totals live."""
    spend = Spend()

    def listen(usage: Usage) -> None:
        spend.add(usage)
        report_spend(stage, spend.model_copy(deep=True))

    token = usage_listener.set(listen)
    try:
        yield spend
    finally:
        usage_listener.reset(token)


def total_cost(stages: dict[str, dict[str, object]]) -> float:
    """Sum the recorded spend of all stages in a result set."""
    return sum(
        Spend.model_validate(data["spend"]).cost_usd for data in stages.values() if "spend" in data
    )
