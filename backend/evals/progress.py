"""Progress events emitted by the shared evaluation stages."""

import asyncio
from collections.abc import Callable
from contextvars import ContextVar

type ProgressCallback = Callable[[str, int, int, dict[str, object] | None], None]
progress_callback: ContextVar[ProgressCallback | None] = ContextVar("eval_progress", default=None)


async def report_progress(
    stage: str, completed: int, total: int, result: dict[str, object] | None = None
) -> None:
    callback = progress_callback.get()
    if callback is not None:
        callback(stage, completed, total, result)
        await asyncio.sleep(0)
