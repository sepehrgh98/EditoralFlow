"""Background processing of saved reviews."""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from typing import Protocol
from uuid import UUID

from langchain_core.runnables import RunnableConfig
from psycopg import OperationalError

from app.core.tracing import graph_tracing
from app.storage.reviews import ReviewJob, ReviewStatus, ReviewVersion
from app.workflows.review_graph import ReviewGraph

logger = logging.getLogger(__name__)


class WorkerRepository(Protocol):
    async def pending_reviews(self) -> list[UUID]: ...

    def lock_review(self, review_id: UUID) -> AbstractAsyncContextManager[bool]: ...

    async def get_review(self, review_id: UUID) -> ReviewJob | None: ...

    async def list_versions(self, review_id: UUID) -> list[ReviewVersion]: ...

    async def transition(
        self, review_id: UUID, *, expected: ReviewStatus, status: ReviewStatus
    ) -> bool: ...


class ReviewWorker:
    def __init__(
        self,
        repository: WorkerRepository,
        graph: ReviewGraph,
        *,
        concurrency: int,
        poll_interval: float = 1.0,
    ) -> None:
        self._repository = repository
        self._graph = graph
        self._concurrency = concurrency
        self._poll_interval = poll_interval

    @asynccontextmanager
    async def run(self) -> AsyncIterator[None]:
        tasks = [asyncio.create_task(self._serve()) for _ in range(self._concurrency)]
        try:
            yield
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _serve(self) -> None:
        while True:
            try:
                if await self._run_next():
                    continue
            except Exception:
                logger.exception("Review worker could not process a pending job")
            await asyncio.sleep(self._poll_interval)

    async def _run_next(self) -> bool:
        repository = self._repository
        for review_id in await repository.pending_reviews():
            async with repository.lock_review(review_id) as locked:
                if not locked:
                    continue
                job = await repository.get_review(review_id)
                if job is None or job.status not in ("queued", "running"):
                    continue
                if job.status == "queued" and not await repository.transition(
                    review_id, expected="queued", status="running"
                ):
                    continue
                await self._prepare(job)
                return True
        return False

    async def _prepare(self, job: ReviewJob) -> None:
        config: RunnableConfig = {
            "configurable": {"thread_id": str(job.id)},
            "run_name": "EditoralFlow Editorial Job",
        }
        try:
            snapshot = await self._graph.aget_state(config)
            if snapshot.next:
                with graph_tracing():
                    await self._graph.ainvoke(None, config, durability="sync")
            elif "response" not in snapshot.values:
                versions = await self._repository.list_versions(job.id)
                version = next((v for v in versions if v.version == job.current_version), None)
                if version is None:
                    raise ValueError("Review is missing its current draft version.")
                with graph_tracing():
                    await self._graph.ainvoke({"article": version.text}, config, durability="sync")
        except OperationalError:
            # A database connection failure leaves the job running for a retry.
            raise
        except Exception:
            logger.exception("Review preparation failed for job %s", job.id)
            await self._repository.transition(job.id, expected="running", status="failed")
        else:
            await self._repository.transition(
                job.id, expected="running", status="waiting_for_editor"
            )
