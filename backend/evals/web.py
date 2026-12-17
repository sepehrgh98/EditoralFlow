"""Local development app with a persistent evaluation run API."""

import asyncio
import json
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from datetime import UTC, datetime
from pathlib import Path
from time import time
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.responses import Response
from langsmith import tracing_context
from pydantic import BaseModel, Field

from app.core.config import Settings
from app.main import create_app as create_product_app
from evals.__main__ import STAGES, evaluate_stages, git_revision
from evals.core.progress import progress_callback, spend_callback
from evals.core.report import RESULTS_DIR, metric_values, render_markdown
from evals.core.spend import Spend

logger = logging.getLogger(__name__)
type Mode = Literal["smoke", "full"]
type Status = Literal["running", "completed", "stopped", "failed", "interrupted"]


class StageProgress(BaseModel):
    completed: int
    total: int
    started_at: float


class RunSummary(BaseModel):
    id: UUID
    mode: Mode
    status: Status = "running"
    started_at: float = Field(default_factory=time)
    finished_at: float | None = None
    provider: str | None = None
    cost_usd: float | None = None  # None for runs saved before spend was tracked


class Run(RunSummary):
    git_commit: str | None = None
    current_stage: str | None = None
    progress: dict[str, StageProgress] = Field(default_factory=dict)
    spend: dict[str, Spend] = Field(default_factory=dict)
    stages: dict[str, dict[str, object]] = Field(default_factory=dict)
    metrics: dict[str, float] = Field(default_factory=dict)
    error: str | None = None

    def scorecard(self) -> dict[str, object]:
        return {
            "evaluation": "all",
            "status": self.status,
            "mode": self.mode,
            "git_commit": self.git_commit,
            "stages": self.stages,
        }


class RunRequest(BaseModel):
    mode: Mode


class RunStore:
    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self.active: Run | None = None
        self.task: asyncio.Task[None] | None = None

    def path(self, run_id: UUID) -> Path:
        return self.directory / f"{run_id}.json"

    def save(self, run: Run) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        destination = self.path(run.id)
        temporary = destination.with_suffix(".tmp")
        temporary.write_text(run.model_dump_json(), encoding="utf-8")
        temporary.replace(destination)

    def read(self, run_id: UUID) -> Run:
        try:
            return Run.model_validate_json(self.path(run_id).read_text(encoding="utf-8"))
        except FileNotFoundError as exc:
            raise HTTPException(404, "Evaluation run not found") from exc

    def history(self) -> list[Run]:
        runs = []
        for path in self.directory.glob("*.json"):
            try:
                runs.append(Run.model_validate_json(path.read_text(encoding="utf-8")))
            except ValueError:
                logger.warning("Skipping invalid evaluation history file %s", path.name)
        return sorted(runs, key=lambda run: run.started_at, reverse=True)

    def recover(self) -> None:
        for run in self.history():
            if run.status == "running":
                run.status = "interrupted"
                run.finished_at = time()
                self.save(run)

    def start(self, mode: Mode) -> Run:
        if self.task is not None and not self.task.done():
            raise HTTPException(409, "An evaluation is already running")
        run = Run(id=uuid4(), mode=mode, provider=Settings().llm_provider, cost_usd=0.0)
        self.save(run)
        self.active = run
        self.task = asyncio.create_task(self.execute(run))
        return run

    async def execute(self, run: Run) -> None:
        def progress(
            stage: str, completed: int, total: int, result: dict[str, object] | None
        ) -> None:
            previous = run.progress.get(stage)
            run.current_stage = stage
            run.progress[stage] = StageProgress(
                completed=completed,
                total=total,
                started_at=previous.started_at if previous else time(),
            )
            if result is not None:
                run.stages[stage] = result
                run.metrics = metric_values(run.scorecard())
            self.save(run)

        def spend(stage: str, totals: Spend) -> None:
            run.spend[stage] = totals
            run.cost_usd = sum(item.cost_usd for item in run.spend.values())
            self.save(run)

        token = progress_callback.set(progress)
        spend_token = spend_callback.set(spend)
        try:
            run.git_commit = git_revision()
            with tracing_context(enabled=False):
                await evaluate_stages(list(STAGES), 2 if run.mode == "smoke" else None, None)
            run.status = "completed"
        except asyncio.CancelledError:
            run.status = "stopped"
            raise
        except Exception as exc:
            logger.exception("Evaluation run failed")
            run.status = "failed"
            run.error = str(exc)
        finally:
            progress_callback.reset(token)
            spend_callback.reset(spend_token)
            run.finished_at = time()
            self.save(run)

    async def stop(self, status: Literal["stopped", "interrupted"]) -> None:
        task, run = self.task, self.active
        if task is None or run is None or task.done():
            return
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
        run.status = status
        run.finished_at = time()
        self.save(run)


def local_request(request: Request) -> None:
    if request.client is None or request.client.host not in {"127.0.0.1", "::1"}:
        raise HTTPException(403, "Evaluation is available on the local machine")
    origin = request.headers.get("origin")
    if origin is not None and origin not in {"http://localhost:3000", "http://127.0.0.1:3000"}:
        raise HTTPException(403, "Evaluation requires the local frontend origin")


def create_app(directory: Path = RESULTS_DIR / "panel") -> FastAPI:
    app = create_product_app()
    store = RunStore(directory)
    product_lifespan = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        async with product_lifespan(application):
            store.recover()
            try:
                yield
            finally:
                await store.stop("interrupted")

    app.router.lifespan_context = lifespan
    router = APIRouter(prefix="/evaluations", dependencies=[Depends(local_request)])

    @router.get("", response_model=list[RunSummary])
    async def history() -> list[Run]:
        return store.history()

    @router.post("", status_code=202)
    async def start(body: RunRequest) -> Run:
        return store.start(body.mode)

    @router.get("/{run_id}")
    async def read(run_id: UUID) -> Run:
        return store.read(run_id)

    @router.post("/{run_id}/stop")
    async def stop(run_id: UUID) -> Run:
        if store.active is not None and store.active.id == run_id:
            await store.stop("stopped")
        return store.read(run_id)

    @router.get("/{run_id}/scorecard/{format}")
    async def download(run_id: UUID, format: Literal["json", "md"]) -> Response:
        run = store.read(run_id)
        scorecard = run.scorecard()
        if format == "json":
            content, media_type = json.dumps(scorecard, indent=2) + "\n", "application/json"
        else:
            content, media_type = render_markdown(scorecard), "text/markdown"
        filename = (
            f"evaluation-{datetime.fromtimestamp(run.started_at, UTC).date()}-{run.id}.{format}"
        )
        return Response(
            content,
            media_type=media_type,
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    app.include_router(router)
    return app
