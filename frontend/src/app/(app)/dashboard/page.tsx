"use client";

import { RefreshCw } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";

import { DashboardState, type DashboardResult } from "@/components/metrics/dashboard-content";
import { Button } from "@/components/ui/button";
import { fetchDashboard, type MetricsProvider, type MetricsWindow } from "@/lib/metrics-api";

const selectClass = "h-9 rounded-lg border border-input bg-surface px-2.5 text-sm text-foreground";

export default function DashboardPage() {
  const [window, setWindow] = useState<MetricsWindow>("7d");
  const [provider, setProvider] = useState<MetricsProvider | "">("");
  const [refresh, setRefresh] = useState(0);
  const [result, setResult] = useState<(DashboardResult & { key: string }) | null>(null);
  const key = `${window}:${provider}:${refresh}`;
  const current = result?.key === key ? result : null;
  const reload = () => setRefresh((value) => value + 1);

  useEffect(() => {
    const controller = new AbortController();
    fetchDashboard({ window, provider: provider || undefined }, controller.signal)
      .then((data) => {
        if (!controller.signal.aborted) setResult({ key, data });
      })
      .catch((error: Error) => {
        if (!controller.signal.aborted) setResult({ key, error: error.message });
      });
    return () => controller.abort();
  }, [key, provider, window]);

  return (
    <main className="mx-auto w-full max-w-7xl px-5 py-8 sm:px-10 sm:py-10">
      <nav className="mb-4 flex gap-4 text-sm" aria-label="Dashboard">
        <span aria-current="page">Metrics</span>
        <Link href="/dashboard/audit" className="text-muted-foreground hover:underline">Audit</Link>
        <Link href="/admin" className="text-muted-foreground hover:underline">Admin</Link>
      </nav>
      <header className="mb-6 flex flex-wrap items-end justify-between gap-4">
        <h1 className="text-2xl font-semibold tracking-tight">Dashboard</h1>
        <div className="flex flex-wrap items-end gap-2.5">
          <label className="grid gap-1 text-xs font-medium text-muted-foreground">
            Time range
            <select className={selectClass} value={window} onChange={(event) => setWindow(event.target.value as MetricsWindow)}>
              <option value="24h">Last 24 hours</option>
              <option value="7d">Last 7 days</option>
              <option value="30d">Last 30 days</option>
            </select>
          </label>
          <label className="grid gap-1 text-xs font-medium text-muted-foreground">
            Provider
            <select className={selectClass} value={provider} onChange={(event) => setProvider(event.target.value as MetricsProvider | "")}>
              <option value="">All providers</option>
              <option value="ollama">Ollama</option>
              <option value="anthropic">Anthropic</option>
            </select>
          </label>
          <Button type="button" onClick={reload} aria-label="Refresh metrics" title="Refresh metrics">
            <RefreshCw aria-hidden />
          </Button>
        </div>
      </header>
      <DashboardState result={current} onRetry={reload} />
    </main>
  );
}
