import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { AgentTable } from "@/components/metrics/agent-table";
import type { DashboardMetrics, MetricsSummary } from "@/lib/metrics-api";
import { agentName, average, count, duration, modelCost, money, ratio } from "@/lib/metrics-format";

const dateLabel = new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric", timeZone: "UTC" });
const segmentColors = ["bg-brand", "bg-supported", "bg-style", "bg-review", "bg-running", "bg-grammar"];

function dateOf(day: string) {
  return dateLabel.format(new Date(`${day}T00:00:00Z`));
}

function Panel({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="min-w-0 rounded-xl border bg-surface p-5">
      <h2 className="mb-4 text-base font-semibold">{title}</h2>
      {children}
    </section>
  );
}

function Stat({ label, value, detail }: { label: string; value: string; detail: string }) {
  return (
    <div className="min-w-0 rounded-xl border bg-surface p-5">
      <dt className="text-sm font-medium text-muted-foreground">{label}</dt>
      <dd className="mt-2 break-words text-2xl font-semibold tracking-tight tabular-nums">{value}</dd>
      <dd className="mt-1 text-xs leading-relaxed text-muted-foreground">{detail}</dd>
    </div>
  );
}

function Breakdown({ rows }: { rows: readonly (readonly [string, string])[] }) {
  return (
    <dl className="divide-y divide-border">
      {rows.map(([label, value]) => (
        <div key={label} className="flex justify-between gap-4 py-2.5 first:pt-0 last:pb-0">
          <dt className="text-sm text-muted-foreground">{label}</dt>
          <dd className="text-right text-sm font-medium tabular-nums">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

function fillTrendDays(daily: MetricsSummary["daily"]): MetricsSummary["daily"] {
  if (daily.length < 2) return daily;
  const byDay = new Map(daily.map((item) => [item.day, item]));
  const first = Date.parse(daily[0].day);
  const last = Date.parse(daily[daily.length - 1].day);
  const days = [];
  for (let time = first; time <= last; time += 86400000) {
    const day = new Date(time).toISOString().slice(0, 10);
    days.push(byDay.get(day) ?? {
      day, submitted: 0, articles: 0, priced_articles: 0,
      median_cost_usd: null, p90_cost_usd: null,
    });
  }
  return days;
}

function CostTrend({ daily: observed }: { daily: MetricsSummary["daily"] }) {
  const daily = fillTrendDays(observed);
  const pricedDays = daily.filter((day) => day.p90_cost_usd !== null);
  const max = Math.max(0, ...pricedDays.map((day) => day.p90_cost_usd ?? 0));
  const tickInterval = Math.max(1, Math.ceil(daily.length / 6));

  if (!daily.length) {
    return <p className="py-4 text-sm text-muted-foreground">No review activity in this period.</p>;
  }

  return (
    <>
      {pricedDays.length === 0 ? (
        <p className="mb-4 text-sm text-muted-foreground">No completed articles with recorded prices in this period.</p>
      ) : max === 0 ? (
        <p className="mb-4 text-sm text-muted-foreground">Measured articles had no model charge in this period.</p>
      ) : (
        <figure aria-label="Median and p90 model cost per article by day">
          <figcaption className="mb-3 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted-foreground">
            <span className="inline-flex items-center gap-2"><i className="size-2 rounded-sm bg-brand" />Median</span>
            <span className="inline-flex items-center gap-2"><i className="size-2 rounded-sm bg-running/45" />p90</span>
            <span className="ml-auto tabular-nums">Scale {money(0)} to {money(max)}</span>
          </figcaption>
          <div className="flex h-28 items-end gap-1 border-b sm:gap-2" aria-hidden="true">
            {daily.map((day) => (
              <div key={day.day} className="flex h-full min-w-0 flex-1 items-end justify-center gap-px">
                <span className="w-full max-w-4 rounded-t-sm bg-brand" style={{ height: `${(day.median_cost_usd ?? 0) / max * 100}%` }} />
                <span className="w-full max-w-4 rounded-t-sm bg-running/45" style={{ height: `${(day.p90_cost_usd ?? 0) / max * 100}%` }} />
              </div>
            ))}
          </div>
          <div className="flex gap-1 text-[10px] text-muted-foreground sm:gap-2" aria-hidden="true">
            {daily.map((day, index) => (
              <span key={day.day} className="min-w-0 flex-1 whitespace-nowrap py-2 text-center">
                {index % tickInterval === 0 && dateOf(day.day)}
              </span>
            ))}
          </div>
        </figure>
      )}
      <details className="text-sm">
        <summary className="w-fit cursor-pointer rounded-sm font-medium text-brand">Daily costs and review volume</summary>
        <div className="mt-2 max-h-64 overflow-auto">
          <table className="w-full whitespace-nowrap text-right tabular-nums">
            <caption className="sr-only">Daily article costs and submitted reviews, UTC</caption>
            <thead className="text-xs text-muted-foreground">
              <tr>
                <th scope="col" className="py-2 pr-3 text-left font-medium">Day (UTC)</th>
                <th scope="col" className="px-2 font-medium">Submitted</th>
                <th scope="col" className="px-2 font-medium">Priced</th>
                <th scope="col" className="px-2 font-medium">Median</th>
                <th scope="col" className="pl-2 font-medium">p90</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {daily.map((day) => (
                <tr key={day.day}>
                  <th scope="row" className="py-2 pr-3 text-left font-medium">{dateOf(day.day)}</th>
                  <td className="px-2">{count.format(day.submitted)}</td>
                  <td className="px-2">{count.format(day.priced_articles)}</td>
                  <td className="px-2">{money(day.median_cost_usd)}</td>
                  <td className="pl-2">{money(day.p90_cost_usd)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </>
  );
}

function CostShare({ agents }: { agents: DashboardMetrics["agents"] }) {
  const priced = agents.filter((agent) => agent.cost_usd > 0);
  if (!priced.length) return null;
  const total = priced.reduce((sum, agent) => sum + agent.cost_usd, 0);
  const segments = priced.slice(0, 5).map((agent) => ({
    label: agentName(agent.agent), value: agent.cost_usd,
  }));
  if (priced.length > 5) {
    segments.push({
      label: "Other agents",
      value: priced.slice(5).reduce((sum, agent) => sum + agent.cost_usd, 0),
    });
  }
  return (
    <figure className="mb-4">
      <figcaption className="sr-only">Share of recorded model cost</figcaption>
      <div className="mb-2 flex h-2 overflow-hidden rounded-full bg-muted" aria-hidden="true">
        {segments.map(({ label, value }, index) => (
          <span key={label} className={segmentColors[index]} style={{ width: `${value / total * 100}%` }} />
        ))}
      </div>
      <ul className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
        {segments.map(({ label, value }, index) => (
          <li key={label} className="inline-flex items-center gap-1.5">
            <span aria-hidden className={`size-2 rounded-sm ${segmentColors[index]}`} />
            {label} {ratio(value / total)}
          </li>
        ))}
      </ul>
    </figure>
  );
}

function StepTable({ steps }: { steps: DashboardMetrics["steps"] }) {
  if (!steps.length) return <p className="text-sm text-muted-foreground">No retrieval or reranking timings in this period.</p>;
  return (
    <div className="overflow-x-auto">
      <table className="w-full whitespace-nowrap text-right text-sm tabular-nums">
        <caption className="sr-only">Retrieval and reranking latency by agent</caption>
        <thead className="border-b text-xs text-muted-foreground">
          <tr>
            <th scope="col" className="py-2 pr-3 text-left font-medium">Stage</th>
            <th scope="col" className="px-2 font-medium">Runs</th>
            <th scope="col" className="px-2 font-medium">p50</th>
            <th scope="col" className="pl-2 font-medium">p95</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-border">
          {steps.map((step) => (
            <tr key={`${step.agent}-${step.step}`}>
              <th scope="row" className="py-2 pr-3 text-left font-medium">
                {agentName(step.agent)} · {step.step}
              </th>
              <td className="px-2">{count.format(step.runs)}</td>
              <td className="px-2">{duration(step.latency_p50_ms)}</td>
              <td className="pl-2">{duration(step.latency_p95_ms)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function DashboardContent({ data }: { data: DashboardMetrics }) {
  const { summary, agents, steps } = data;
  const { calls, article_costs: articles, queue, volume, cache, daily } = summary;
  return (
    <div className="space-y-5">
      <dl className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <Stat
          label="Median cost per article"
          value={money(articles.median_cost_usd)}
          detail={`p90 ${money(articles.p90_cost_usd)} · ${count.format(articles.priced_articles)} of ${count.format(articles.articles)} priced`}
        />
        <Stat
          label="Recorded model cost"
          value={modelCost(calls)}
          detail={calls.estimated_claude_cost_usd !== null
            ? `Ollama usage on Claude (estimate) ${money(calls.estimated_claude_cost_usd)}`
            : `${count.format(calls.calls)} calls · ${count.format(calls.unpriced_calls)} unpriced`}
        />
        <Stat
          label="Reviews submitted"
          value={count.format(volume.submitted)}
          detail={`Failure rate ${ratio(volume.failure_rate)} · ${average(volume.average_revision_rounds)} avg. revisions`}
        />
        <Stat
          label="Reviews waiting"
          value={count.format(queue.queued)}
          detail={`Oldest waiting ${duration(queue.oldest_waiting_seconds === null ? null : queue.oldest_waiting_seconds * 1000)}`}
        />
      </dl>
      <Panel title="Cost per article over time">
        <CostTrend daily={daily} />
      </Panel>
      <Panel title="Cost and latency by agent">
        <CostShare agents={agents} />
        <AgentTable agents={agents} />
        {calls.unpriced_calls > 0 && (
          <p className="mt-2 text-xs text-muted-foreground">Known charges are shown when some model calls have no price.</p>
        )}
      </Panel>
      <div className="grid gap-5 xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <Panel title="Retrieval and reranking">
          <StepTable steps={steps} />
          <p className="mt-3 text-xs text-muted-foreground">Timings include all providers.</p>
        </Panel>
        <Panel title="Queue and cache">
          <Breakdown rows={[
            ["Running", count.format(queue.running)],
            ["Revising", count.format(queue.revising)],
            ["Model cache hit rate", ratio(cache.hit_rate)],
            ["Model calls avoided", count.format(cache.hits)],
            ["Search cache hit rate", ratio(cache.retrieval_hit_rate)],
            ["Search cache hits", count.format(cache.retrieval_hits)],
            ["Estimated cache savings", money(cache.estimated_saved_usd)],
            ...(cache.estimated_claude_saved_usd !== null ? [
              ["Ollama cache savings on Claude (estimate)", money(cache.estimated_claude_saved_usd)] as const,
            ] : []),
          ]} />
          {cache.unpriced_hits > 0 && (
            <p className="mt-3 text-xs text-muted-foreground">{count.format(cache.unpriced_hits)} cache hits had no price.</p>
          )}
          <p className="mt-3 text-xs text-muted-foreground">Queue counts include all providers.</p>
        </Panel>
      </div>
    </div>
  );
}

export type DashboardResult = { data: DashboardMetrics } | { error: string };

export function DashboardState({ result, onRetry }: { result: DashboardResult | null; onRetry: () => void }) {
  if (result && "error" in result) {
    return (
      <div role="alert" className="flex flex-wrap items-center justify-between gap-3 rounded-xl border bg-surface p-5">
        <div>
          <p className="font-semibold">Couldn’t load metrics</p>
          <p className="mt-1 text-sm text-muted-foreground">{result.error}</p>
        </div>
        <Button onClick={onRetry} size="sm">Try again</Button>
      </div>
    );
  }
  if (result) return <DashboardContent data={result.data} />;
  return (
    <div role="status" aria-label="Loading metrics" className="space-y-5">
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {[0, 1, 2, 3].map((index) => <Skeleton key={index} className="h-28 w-full" />)}
      </div>
      <Skeleton className="h-52 w-full" />
    </div>
  );
}
