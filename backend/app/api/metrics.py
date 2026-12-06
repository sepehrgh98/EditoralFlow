"""Read-only metrics from the local service's Postgres ledger."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.deps import get_settings_from_app
from app.core.config import Settings
from app.models.metrics import (
    AgentMetricsResponse,
    MetricsProvider,
    MetricsScope,
    MetricsSummary,
    MetricsWindow,
    ReviewMetricsResponse,
)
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
    window: MetricsWindow = "7d",
    provider: MetricsProvider | None = None,
) -> MetricsSummary:
    return await repository.summary(window, provider)


@router.get("/agents")
async def agents(
    repository: Metrics,
    window: MetricsWindow = "7d",
    provider: MetricsProvider | None = None,
) -> AgentMetricsResponse:
    return await repository.agents(window, provider)


@router.get("/reviews")
async def reviews(
    repository: Metrics,
    review_id: UUID | None = None,
    window: MetricsWindow | None = None,
    provider: MetricsProvider | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ReviewMetricsResponse:
    if review_id is None and window is None:
        window = "7d"
    return await repository.reviews(
        MetricsScope(window=window, provider=provider),
        review_id=review_id,
        limit=limit,
        offset=offset,
    )
