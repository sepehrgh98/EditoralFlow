"use client";

import { useEffect, useState } from "react";

import { AgentTable } from "@/components/metrics/agent-table";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { fetchReviewMetrics, type ReviewMetrics } from "@/lib/metrics-api";
import { duration, modelCost, money } from "@/lib/metrics-format";

type ReviewMetricsResult = { data: ReviewMetrics | null } | { error: string };

export function ReviewCostLabel({ reviewId, updatedAt, active }: {
  reviewId: string;
  updatedAt: string;
  active: boolean;
}) {
  const [open, setOpen] = useState(false);
  const [result, setResult] = useState<ReviewMetricsResult | null>(null);
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    if (active && !open) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    async function load() {
      try {
        const data = await fetchReviewMetrics(reviewId, controller.signal);
        if (!controller.signal.aborted) setResult({ data });
      } catch (error) {
        if (!controller.signal.aborted) setResult({ error: (error as Error).message });
      }
      if (open && active && !controller.signal.aborted) timer = setTimeout(load, 3000);
    }

    // Let the background ledger writer commit the final batch after a review finishes.
    timer = setTimeout(load, !active && !open ? 500 : 0);
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [active, open, retry, reviewId, updatedAt]);

  const record = result && "data" in result ? result.data : null;
  const error = result && "error" in result ? result.error : null;
  const hasMeasurements = record !== null && (record.calls.calls > 0 || (record.calls.cached_calls ?? 0) > 0 || record.review_activity_ms !== null);
  const label = hasMeasurements
    ? `${modelCost(record.calls)} · ${duration(record.review_activity_ms)}`
    : active ? "Cost and time" : "Metrics unavailable";

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button variant="ghost" size="sm" className="shrink-0 tabular-nums" aria-label={`Review cost and time, ${label}`}>
          {result === null && !active ? "Cost and time" : label}
        </Button>
      </DialogTrigger>
      <DialogContent className="max-h-[85vh] max-w-2xl overflow-y-auto">
        <DialogTitle>Review cost and time</DialogTitle>
        <DialogDescription>Model usage across all versions of this saved review.</DialogDescription>
        {error ? (
          <div className="mt-4 flex flex-wrap items-center justify-between gap-2" role="alert">
            <p className="text-sm text-muted-foreground">{error}</p>
            <Button size="sm" onClick={() => setRetry((value) => value + 1)}>Try again</Button>
          </div>
        ) : hasMeasurements ? (
          <>
            <dl className="my-4 grid grid-cols-2 gap-x-4 gap-y-3 rounded-lg border bg-background px-4 py-3 tabular-nums">
              <div>
                <dt className="text-xs text-muted-foreground">Recorded model cost</dt>
                <dd className="mt-1 font-semibold">{modelCost(record.calls)}</dd>
              </div>
              <div>
                <dt className="text-xs text-muted-foreground">Estimated active review time</dt>
                <dd className="mt-1 font-semibold">{duration(record.review_activity_ms)}</dd>
              </div>
              {record.calls.estimated_claude_cost_usd !== null && (
                <div className="col-span-2">
                  <dt className="text-xs text-muted-foreground">Ollama usage on Claude (estimate)</dt>
                  <dd className="mt-1 font-semibold">{money(record.calls.estimated_claude_cost_usd)}</dd>
                </div>
              )}
            </dl>
            <AgentTable agents={record.agents} />
            <p className="mt-3 text-xs text-muted-foreground">
              Active time is estimated from recorded review work. It excludes assistant time and the gaps between draft versions.
            </p>
            {record.calls.unpriced_calls > 0 && (
              <p className="mt-1 text-xs text-muted-foreground">Some model calls have no recorded price.</p>
            )}
          </>
        ) : (
          <p role="status" className="mt-4 text-sm text-muted-foreground">
            {result === null ? "Loading measurements…" : "No measurements recorded for this review yet."}
          </p>
        )}
      </DialogContent>
    </Dialog>
  );
}
