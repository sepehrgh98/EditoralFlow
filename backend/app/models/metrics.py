"""Read-only statistics for the dashboard and saved-review cost label."""

from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.storage.reviews import ReviewStatus

type MetricsWindow = Literal["24h", "7d", "30d"]
type MetricsProvider = Literal["ollama", "anthropic"]


class CallMetrics(BaseModel):
    calls: int = 0
    cached_calls: int = 0
    failed_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0
    unpriced_calls: int = 0
    estimated_claude_cost_usd: float | None = None
    latency_ms: float = 0
    latency_p50_ms: float | None = None
    latency_p95_ms: float | None = None


class AgentMetrics(CallMetrics):
    agent: str


class StepMetrics(BaseModel):
    agent: str
    step: str
    runs: int
    latency_p50_ms: float
    latency_p95_ms: float


class ArticleCosts(BaseModel):
    articles: int = 0
    priced_articles: int = 0
    median_cost_usd: float | None = None
    p90_cost_usd: float | None = None


class ReviewVolume(BaseModel):
    submitted: int
    failed: int
    failure_rate: float | None
    average_revision_rounds: float | None


class DailyMetrics(ArticleCosts):
    day: date
    submitted: int = 0


class QueueMetrics(BaseModel):
    queued: int
    running: int
    revising: int
    oldest_waiting_seconds: float | None


class CacheMetrics(BaseModel):
    hits: int
    hit_rate: float | None
    estimated_saved_usd: float | None
    unpriced_hits: int
    estimated_claude_saved_usd: float | None
    retrieval_hits: int
    retrieval_hit_rate: float | None


class MetricsScope(BaseModel):
    window: MetricsWindow | None
    provider: MetricsProvider | None


class MetricsSummary(MetricsScope):
    calls: CallMetrics
    article_costs: ArticleCosts
    volume: ReviewVolume
    queue: QueueMetrics
    cache: CacheMetrics
    daily: list[DailyMetrics]


class AgentMetricsResponse(MetricsScope):
    agents: list[AgentMetrics]
    steps: list[StepMetrics]


class ReviewMetrics(BaseModel):
    review_id: UUID
    status: ReviewStatus
    current_version: int
    updated_at: datetime
    calls: CallMetrics = Field(default_factory=CallMetrics)
    agents: list[AgentMetrics] = Field(default_factory=list)
    review_activity_ms: float | None = None


class ReviewMetricsResponse(MetricsScope):
    reviews: list[ReviewMetrics]
    has_more: bool
