"""Progress and spend events emitted by the shared evaluation stages."""

import asyncio
from collections.abc import Callable
from contextvars import ContextVar
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from evals.core.spend import Spend

type ProgressCallback = Callable[[str, int, int, dict[str, object] | None], None]
type SpendCallback = Callable[[str, "Spend"], None]
progress_callback: ContextVar[ProgressCallback | None] = ContextVar("eval_progress", default=None)
spend_callback: ContextVar[SpendCallback | None] = ContextVar("eval_spend", default=None)


async def report_progress(
    stage: str, completed: int, total: int, result: dict[str, object] | None = None
) -> None:
    callback = progress_callback.get()
    if callback is not None:
        callback(stage, completed, total, result)
        await asyncio.sleep(0)


def report_spend(stage: str, spend: "Spend") -> None:
    callback = spend_callback.get()
    if callback is not None:
        callback(stage, spend)
