"""Background processing of saved reviews."""

import asyncio
import logging
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager, suppress
from typing import Protocol
from uuid import UUID, uuid4

from langchain_core.runnables import RunnableConfig
from langgraph.types import Command

from app.core.tracing import graph_tracing
from app.llm.context import call_context
from app.models.editor_decision import RecordedDecision
from app.models.progress import ReviewProgress
from app.storage.reviews import ReviewJob, ReviewStatus, ReviewVersion
from app.workflows.progress import ReviewProgressReporter, review_progress
from app.workflows.review_graph import ReviewGraph

logger = logging.getLogger(__name__)


class WorkerRepository(Protocol):
    def claim_review(
        self, worker_id: UUID, lease_seconds: float
    ) -> AbstractAsyncContextManager[ReviewJob | None]: ...

    async def heartbeat(self, review_id: UUID, worker_id: UUID) -> bool: ...

    async def save_progress(
        self, review_id: UUID, worker_id: UUID, version: int, progress: ReviewProgress
    ) -> bool: ...

    async def listen_for_reviews(self, wake: Callable[[], None]) -> None: ...

    async def finish_claim(
        self,
        review_id: UUID,
        worker_id: UUID,
        *,
        status: ReviewStatus | None = None,
        error: str | None = None,
    ) -> None: ...

    async def list_decisions(self, review_id: UUID) -> list[RecordedDecision]: ...

    async def list_versions(self, review_id: UUID) -> list[ReviewVersion]: ...


class ReviewWorker:
    def __init__(
        self,
        repository: WorkerRepository,
        graph: ReviewGraph,
        *,
        concurrency: int,
        poll_interval: float = 5.0,
        heartbeat_interval: float = 10.0,
        lease_seconds: float = 60.0,
    ) -> None:
        self._repository = repository
        self._graph = graph
        self._concurrency = concurrency
        self._poll_interval = poll_interval
        self._heartbeat_interval = heartbeat_interval
        self._lease_seconds = lease_seconds
        self._worker_id = uuid4()

    @asynccontextmanager
    async def run(self) -> AsyncIterator[None]:
        signals = [asyncio.Event() for _ in range(self._concurrency)]

        def wake() -> None:
            for signal in signals:
                signal.set()

        tasks = [asyncio.create_task(self._serve(signal)) for signal in signals]
        tasks.append(asyncio.create_task(self._listen(wake)))
        try:
            yield
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _listen(self, wake: Callable[[], None]) -> None:
        while True:
            try:
                await self._repository.listen_for_reviews(wake)
            except Exception:
                logger.exception("Review notifications unavailable; workers will poll")
            await asyncio.sleep(self._poll_interval)

    async def _serve(self, wake: asyncio.Event) -> None:
        while True:
            # Clear before looking for jobs so a concurrent notification isn't lost.
            wake.clear()
            try:
                if await self._run_next():
                    continue
            except Exception:
                logger.exception("Review worker could not process a pending job")
            with suppress(TimeoutError):
                await asyncio.wait_for(wake.wait(), timeout=self._poll_interval)

    async def _run_next(self) -> bool:
        async with self._repository.claim_review(self._worker_id, self._lease_seconds) as job:
            if job is None:
                return False
            await self._prepare(job)
            return True

    async def _heartbeat(self, review_id: UUID) -> None:
        while True:
            await asyncio.sleep(self._heartbeat_interval)
            if not await self._repository.heartbeat(review_id, self._worker_id):
                raise RuntimeError("The worker lost its review claim.")

    async def _prepare(self, job: ReviewJob) -> None:
        config: RunnableConfig = {
            "configurable": {"thread_id": str(job.id)},
            "run_name": "EditoralFlow Editorial Job",
        }

        async def save(version: int, progress: ReviewProgress) -> bool:
            return await self._repository.save_progress(job.id, self._worker_id, version, progress)

        reporter = ReviewProgressReporter(job.current_version, job.progress, save)
        token = review_progress.set(reporter)
        try:
            with call_context(source="review", review_id=job.id, version=job.current_version):
                processing = asyncio.create_task(self._advance(job, config))
        finally:
            review_progress.reset(token)
        publishing = asyncio.create_task(reporter.run())
        heartbeat = asyncio.create_task(self._heartbeat(job.id))
        try:
            done, _ = await asyncio.wait(
                (processing, heartbeat), return_when=asyncio.FIRST_COMPLETED
            )
            if heartbeat in done:
                await heartbeat
            status = await processing
        except Exception:
            logger.exception("Review preparation failed for job %s", job.id)
            status = None
            error = "The worker could not complete this review."
        else:
            error = None
        finally:
            for task in (processing, heartbeat, publishing):
                if not task.done():
                    task.cancel()
            await asyncio.gather(processing, heartbeat, publishing, return_exceptions=True)
        await self._repository.finish_claim(job.id, self._worker_id, status=status, error=error)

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
