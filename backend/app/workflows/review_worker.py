"""Background processing of saved reviews."""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from typing import Protocol
from uuid import UUID

from langchain_core.runnables import RunnableConfig
from langgraph.types import Command
from psycopg import OperationalError

from app.core.tracing import graph_tracing
from app.llm.context import call_context
from app.models.editor_decision import RecordedDecision
from app.storage.reviews import ReviewJob, ReviewStatus, ReviewVersion
from app.workflows.review_graph import ReviewGraph

logger = logging.getLogger(__name__)


class WorkerRepository(Protocol):
    async def pending_reviews(self) -> list[UUID]: ...

    def lock_review(self, review_id: UUID) -> AbstractAsyncContextManager[bool]: ...

    async def get_review(self, review_id: UUID) -> ReviewJob | None: ...

    async def list_decisions(self, review_id: UUID) -> list[RecordedDecision]: ...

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
                if job is None or job.status not in ("queued", "running", "revising"):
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
            with call_context(source="review", review_id=job.id, version=job.current_version):
                status = await self._advance(job, config)
        except OperationalError:
            # A database connection failure leaves the job running for a retry.
            raise
        except Exception:
            logger.exception("Review preparation failed for job %s", job.id)
            status = "failed"
        live_job = await self._repository.get_review(job.id)
        if live_job is not None and live_job.status in ("running", "revising"):
            await self._repository.transition(job.id, expected=live_job.status, status=status)

    async def _advance(self, job: ReviewJob, config: RunnableConfig) -> ReviewStatus:
        graph = self._graph
        decisions = await self._repository.list_decisions(job.id)
        decision = next(
            (item for item in reversed(decisions) if item.version == job.current_version), None
        )
        snapshot = await graph.aget_state(config)
        terminal = snapshot.values.get("decision_status")
        if terminal in ("approved", "rejected"):
            return terminal

        with graph_tracing():
            if (
                decision is not None
                and decision.action == "send_back"
                and "response" in snapshot.values
                and "original_draft" not in snapshot.values
            ):
                # Older checkpoints contain only the normalized working article.
                draft = await self._current_draft(job)
                await graph.aupdate_state(
                    config,
                    {"original_draft": draft.text, "review_version": draft.version},
                    as_node="merge_results",
                )
                snapshot = await graph.aget_state(config)

            if not snapshot.interrupts:
                if snapshot.next:
                    await graph.ainvoke(None, config, durability="sync")
                elif "response" not in snapshot.values:
                    version = await self._current_draft(job)
                    await graph.ainvoke(
                        {
                            "article": version.text,
                            "original_draft": version.text,
                            "review_version": version.version,
                        },
                        config,
                        durability="sync",
                    )
                elif decision is not None:
                    # A review prepared before the pause was introduced can enter it
                    # from its existing results without re-running the model steps.
                    await graph.aupdate_state(config, {}, as_node="merge_results")
                    await graph.ainvoke(None, config, durability="sync")

            if decision is not None:
                snapshot = await graph.aget_state(config)
                terminal = snapshot.values.get("decision_status")
                if terminal in ("approved", "rejected"):
                    return terminal
                if not snapshot.interrupts:
                    raise RuntimeError("Saved review is missing its editor pause.")
                # Recovery may already have prepared the next version.
                if snapshot.values.get("review_version", 1) == decision.version:
                    result = await graph.ainvoke(
                        Command(resume=decision.to_decision().model_dump(mode="json")),
                        config,
                        durability="sync",
                    )
                    terminal = result.get("decision_status")
                    if terminal in ("approved", "rejected"):
                        return terminal

        return "waiting_for_editor"

    async def _current_draft(self, job: ReviewJob) -> ReviewVersion:
        versions = await self._repository.list_versions(job.id)
        version = next((v for v in versions if v.version == job.current_version), None)
        if version is None:
            raise ValueError("Review is missing its current draft version.")
        return version
