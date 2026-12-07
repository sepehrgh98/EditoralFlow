"""Read-only metrics from the local service's Postgres ledger."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from app.api.deps import get_settings_from_app
from app.api.workspace import require_admin
from app.core.config import Settings
from app.models.metrics import (
    AgentMetricsResponse,
    MetricsProvider,
    MetricsScope,
    MetricsSummary,
    MetricsWindow,
    ReviewMetricsResponse,
)
from app.security.workspaces import restricted
from app.storage.metrics import MetricsRepository

router = APIRouter(prefix="/metrics", tags=["metrics"])


def get_metrics_repository(
    settings: Annotated[Settings, Depends(get_settings_from_app)],
) -> MetricsRepository:
    if not settings.database_url:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Metrics require a configured DATABASE_URL.",
        )
    return MetricsRepository(
        settings.database_url.get_secret_value(),
        fast_model=settings.anthropic_fast_model,
        strong_model=settings.anthropic_strong_model,
    )


Metrics = Annotated[MetricsRepository, Depends(get_metrics_repository)]


@router.get("/summary")
async def summary(
    repository: Metrics,
    settings: Annotated[Settings, Depends(get_settings_from_app)],
    window: MetricsWindow = "7d",
    provider: MetricsProvider | None = None,
) -> MetricsSummary:
    require_admin(settings)
    return await repository.summary(window, provider)


@router.get("/agents")
async def agents(
    repository: Metrics,
    settings: Annotated[Settings, Depends(get_settings_from_app)],
    window: MetricsWindow = "7d",
    provider: MetricsProvider | None = None,
) -> AgentMetricsResponse:
    require_admin(settings)
    return await repository.agents(window, provider)


@router.get("/reviews")
async def reviews(
    request: Request,
    repository: Metrics,
    settings: Annotated[Settings, Depends(get_settings_from_app)],
    review_id: UUID | None = None,
    window: MetricsWindow | None = None,
    provider: MetricsProvider | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ReviewMetricsResponse:
    if review_id is None:
        require_admin(settings)
    elif restricted() and await request.app.state.review_repository.get_review(review_id) is None:
        raise HTTPException(404, "Review not found.")
    if review_id is None and window is None:
        window = "7d"
    return await repository.reviews(
        MetricsScope(window=window, provider=provider),
        review_id=review_id,
        limit=limit,
        offset=offset,
    )
