import { apiRequest } from "@/app/(app)/reviews/reviews-api";

export type MetricsWindow = "24h" | "7d" | "30d";
export type MetricsProvider = "ollama" | "anthropic";
export type MetricsFilters = { window: MetricsWindow; provider?: MetricsProvider };

export type CallMetrics = {
  calls: number;
  cached_calls?: number;
  failed_calls: number;
  input_tokens: number;
  output_tokens: number;
  cost_usd: number;
  unpriced_calls: number;
  estimated_claude_cost_usd: number | null;
  latency_p50_ms: number | null;
  latency_p95_ms: number | null;
};

export type AgentMetrics = CallMetrics & { agent: string };

type ArticleCosts = {
  articles: number;
  priced_articles: number;
  median_cost_usd: number | null;
  p90_cost_usd: number | null;
};

type DailyMetrics = ArticleCosts & { day: string; submitted: number };
type StepMetrics = {
  agent: string;
  step: string;
  runs: number;
  latency_p50_ms: number;
  latency_p95_ms: number;
};

export type MetricsSummary = {
  calls: CallMetrics;
  article_costs: ArticleCosts;
  volume: {
    submitted: number;
    failed: number;
    failure_rate: number | null;
    average_revision_rounds: number | null;
  };
  queue: {
    queued: number;
    running: number;
    revising: number;
    oldest_waiting_seconds: number | null;
  };
  cache: {
    hits: number;
    hit_rate: number | null;
    estimated_saved_usd: number | null;
    unpriced_hits: number;
    estimated_claude_saved_usd: number | null;
    retrieval_hits: number;
    retrieval_hit_rate: number | null;
  };
  daily: DailyMetrics[];
};

export type DashboardMetrics = { summary: MetricsSummary; agents: AgentMetrics[]; steps: StepMetrics[] };

export type ReviewMetrics = {
  review_id: string;
  calls: CallMetrics;
  agents: AgentMetrics[];
  review_activity_ms: number | null;
};

export async function fetchDashboard(filters: MetricsFilters, signal: AbortSignal): Promise<DashboardMetrics> {
  const params = new URLSearchParams({ window: filters.window });
  if (filters.provider) params.set("provider", filters.provider);
  const query = params.toString();
  const [summary, details] = await Promise.all([
    apiRequest<MetricsSummary>(`/metrics/summary?${query}`, { signal }, "Couldn’t load the summary."),
    apiRequest<{ agents: AgentMetrics[]; steps: StepMetrics[] }>(
      `/metrics/agents?${query}`, { signal }, "Couldn’t load the agent metrics.",
    ),
  ]);
  return { summary, agents: details.agents, steps: details.steps };
}

export async function fetchReviewMetrics(reviewId: string, signal: AbortSignal): Promise<ReviewMetrics | null> {
  const params = new URLSearchParams({ review_id: reviewId });
  const { reviews } = await apiRequest<{ reviews: ReviewMetrics[] }>(
    `/metrics/reviews?${params}`, { signal }, "Couldn’t load review metrics.",
  );
  return reviews[0] ?? null;
}
