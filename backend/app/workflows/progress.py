"""Coalesce progress from parallel review sections into a single job snapshot."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from contextvars import ContextVar

from app.models.progress import ReviewProgress, ReviewStage

logger = logging.getLogger(__name__)

_LABELS: dict[ReviewStage, tuple[str, str]] = {
    "grammar": ("Checking grammar", "Grammar"),
    "style": ("Checking house style", "Style"),
    "fact_check": ("Finding claims", "Fact-check"),
}

type SaveProgress = Callable[[int, ReviewProgress], Awaitable[bool]]


class ReviewProgressReporter:
    def __init__(
        self,
        version: int,
        existing: ReviewProgress | None,
        save: SaveProgress,
        *,
        interval: float = 1.0,
    ) -> None:
        self._version = version
        self._sections = dict(existing or {})
        self._save = save
        self._interval = interval
        self._changed = asyncio.Event()
        self._completed_claims: set[str] = set()

    def update(self, version: int, stage: ReviewStage, label: str, done: int, total: int) -> None:
        if version < self._version:
            return
        if version > self._version:
            self._version = version
            self._sections.clear()
            self._completed_claims.clear()
        self._sections[stage] = {"stage": stage, "label": label, "done": done, "total": total}
        self._changed.set()

    def start_section(self, version: int, stage: ReviewStage) -> None:
        self.update(version, stage, _LABELS[stage][0], 0, 1)

    def finish_section(self, version: int, stage: ReviewStage, *, failed: bool = False) -> None:
        name = _LABELS[stage][1]
        if failed:
            self.update(version, stage, f"{name} unavailable", 1, 1)
        elif stage != "fact_check":
            self.update(version, stage, f"{name} complete", 1, 1)
        else:
            facts = self._sections.get("fact_check")
            if facts is None or facts["done"] < facts["total"]:
                self.update(version, stage, f"{name} complete", 1, 1)

    def start_claims(self, version: int, total: int) -> None:
        if version < self._version:
            return
        self._completed_claims.clear()
        label = f"Checking claim 1 of {total}" if total else "No claims to check"
        self.update(version, "fact_check", label, 0, total)

    def finish_claim(self, version: int, claim_id: str) -> None:
        progress = self._sections.get("fact_check")
        if version != self._version or progress is None or claim_id in self._completed_claims:
            return
        self._completed_claims.add(claim_id)
        total = progress["total"]
        done = min(len(self._completed_claims), total)
        label = f"Checking claim {done + 1} of {total}" if done < total else "Fact-check complete"
        self.update(version, "fact_check", label, done, total)

    async def run(self) -> None:
        loop = asyncio.get_running_loop()
        next_write = 0.0
        while True:
            await self._changed.wait()
            await asyncio.sleep(max(0.0, next_write - loop.time()))
            self._changed.clear()
            next_write = loop.time() + self._interval
            try:
                if not await self._save(self._version, self._sections.copy()):
                    self._changed.set()
            except Exception as exc:
                logger.warning("Could not save review progress: %s", type(exc).__name__)
                self._changed.set()


review_progress: ContextVar[ReviewProgressReporter | None] = ContextVar(
    "review_progress", default=None
)
