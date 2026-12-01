"use client";

import { useEffect, useState } from "react";
import { Navigation } from "../navigation";

const API = "http://localhost:8000/evaluations";
const stages = [
  { id: "retrieval", title: "Retrieval", unit: "claims" },
  { id: "verifier", title: "Verification", unit: "claims" },
  { id: "claim_loop", title: "Verification loop", unit: "claims" },
  { id: "extraction", title: "Claim extraction", unit: "paragraphs" },
  { id: "e2e", title: "End-to-end fact-check", unit: "paragraphs" },
  { id: "grammar", title: "Grammar", unit: "cases" },
  { id: "style_guide", title: "Style", unit: "cases" },
  { id: "assistant", title: "Editor assistant", unit: "questions" },
] as const;

type Status = "running" | "completed" | "stopped" | "failed" | "interrupted";
type Summary = {
  id: string;
  mode: "smoke" | "full";
  status: Status;
  started_at: number;
  finished_at: number | null;
  provider?: string | null;
  cost_usd?: number | null;
};
type Spend = { calls: number; input_tokens: number; output_tokens: number; cost_usd: number; unpriced_calls: number };
type Progress = { completed: number; total: number; started_at: number };
type Details = Summary & {
  current_stage: string | null;
  progress: Record<string, Progress>;
  spend?: Record<string, Spend>;
  stages: Record<string, Record<string, unknown>>;
  metrics: Record<string, number>;
  error: string | null;
};
const statusText: Record<Status, string> = {
  running: "Running",
  completed: "Completed",
  stopped: "Stopped",
  failed: "Failed",
  interrupted: "Interrupted",
};
const frame = "rounded-xl border border-white/10 bg-[#171a1f]";
const focus = "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-sky-300";
const button = `rounded-md border border-white/15 px-4 py-2.5 text-sm font-semibold transition disabled:cursor-not-allowed disabled:opacity-45 ${focus}`;

function money(run: Summary, value: number | null | undefined) {
  if (run.provider === "ollama") return "$0 (local)";
  if (value === null || value === undefined) return "—";
  return `$${value < 1 ? value.toFixed(3) : value.toFixed(2)}`;
}

function duration(seconds: number) {
  const total = Math.max(0, Math.floor(seconds));
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor(total / 60) % 60;
  return hours ? `${hours}h ${minutes}m` : minutes ? `${minutes}m ${total % 60}s` : `${total}s`;
}

async function get<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await fetch(`${API}${path}`, { cache: "no-store", ...options });
  if (!response.ok) {
    if (response.status === 404 && path === "") {
      throw new Error("Evaluation is available with the local backend. Start it with make dev.");
    }
    const error = await response.json().catch(() => null);
    throw new Error(typeof error?.detail === "string" ? error.detail : "Evaluation request failed.");
  }
  return response.json() as Promise<T>;
}

export default function EvaluationPage() {
  const [history, setHistory] = useState<Summary[]>([]);
  const [selected, setSelected] = useState<string>();
  const [details, setDetails] = useState<Details>();
  const [now, setNow] = useState(0);
  const [connectionError, setConnectionError] = useState("");
  const [actionError, setActionError] = useState("");
  const [busy, setBusy] = useState(false);
  const [ready, setReady] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      try {
        const rows = await get<Summary[]>("", { signal: controller.signal });
        const id = selected ?? rows.find((row) => row.status === "running")?.id ?? rows[0]?.id;
        const run = id ? await get<Details>(`/${id}`, { signal: controller.signal }) : undefined;
        if (controller.signal.aborted) return;
        setHistory(rows);
        setDetails(run);
        setConnectionError("");
      } catch (error) {
        if (controller.signal.aborted) return;
        setConnectionError(error instanceof TypeError ? "Cannot reach the evaluation backend. Check that make dev is running." : (error as Error).message);
      } finally {
        if (!controller.signal.aborted) {
          setNow(Date.now() / 1000);
          setReady(true);
          timer = setTimeout(poll, 1500);
        }
      }
    }
    void poll();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [selected]);

  const active = history.find((run) => run.status === "running");
  const run = !selected || details?.id === selected ? details : undefined;

  async function mutate(mode: "smoke" | "full" | "stop") {
    setBusy(true);
    setActionError("");
    try {
      const updated = mode === "stop" && active
        ? await get<Details>(`/${active.id}/stop`, { method: "POST" })
        : await get<Details>("", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ mode }),
        });
      setHistory((rows) => mode === "stop" ? rows.map((row) => row.id === updated.id ? updated : row) : [updated, ...rows]);
      if (mode !== "stop" || !selected || selected === updated.id) {
        setSelected(updated.id);
        setDetails(updated);
      }
    } catch (error) {
      setActionError((error as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const stage = stages.find((item) => item.id === run?.current_stage);
  const progress = stage && run?.progress[stage.id];
  const eta = progress && progress.completed >= 2 && progress.completed < progress.total
    ? (now - progress.started_at) / progress.completed * (progress.total - progress.completed)
    : undefined;

  return (
    <main className="min-h-screen bg-[#101215] text-zinc-100">
      <div className="mx-auto max-w-7xl px-5 py-6 sm:px-8 lg:px-10">
        <Navigation current="evaluation" />
        <header className="mt-8 flex flex-wrap items-end justify-between gap-5 border-b border-white/10 pb-6">
          <div>
            <h1 className="text-4xl font-semibold text-white sm:text-5xl">Evaluation</h1>
            <p className="mt-2 text-zinc-300">Run the benchmark and review how each stage performed.</p>
          </div>
          <div className="flex flex-wrap gap-2">
            <button className={`${button} bg-sky-300 text-slate-950 hover:bg-sky-200`} disabled={!!active || busy || !ready || !!connectionError} onClick={() => void mutate("smoke")}>Run smoke test</button>
            <button className={`${button} hover:bg-white/10`} disabled={!!active || busy || !ready || !!connectionError} onClick={() => void mutate("full")}>Run full evaluation</button>
            <button className={`${button} text-rose-200 hover:bg-rose-300/10`} disabled={!active || busy || !!connectionError} onClick={() => void mutate("stop")}>Stop active run</button>
          </div>
        </header>
        {(actionError || connectionError) && <p role="alert" className="mt-5 rounded-lg border border-rose-300/30 bg-rose-400/10 p-4 text-rose-100">{actionError || connectionError}</p>}
        <div className="mt-6 grid items-start gap-5 lg:grid-cols-[280px_minmax(0,1fr)]">
          <aside className={`${frame} p-4`} aria-labelledby="run-history">
            <h2 id="run-history" className="px-2 text-lg font-semibold">Run history</h2>
            {history.length ? (
              <ul className="mt-3 max-h-[32rem] space-y-2 overflow-y-auto">
                {history.map((item) => (
                  <li key={item.id}>
                    <button type="button" aria-pressed={run?.id === item.id} onClick={() => setSelected(item.id)} className={`w-full rounded-md border px-3 py-2.5 text-left ${focus} ${run?.id === item.id ? "border-sky-300/55 bg-sky-300/10" : "border-transparent bg-black/20 hover:border-white/15"}`}>
                      <span className="flex items-center justify-between gap-2 text-sm"><strong>{item.mode === "smoke" ? "Smoke test" : "Full evaluation"}</strong><span className="text-zinc-300">{statusText[item.status]}</span></span>
                      <span className="mt-1 flex flex-wrap items-center justify-between gap-x-2 text-xs text-zinc-400">
                        <time dateTime={new Date(item.started_at * 1000).toISOString()}>{new Date(item.started_at * 1000).toLocaleString()}</time>
                        <span>{duration((item.finished_at ?? now) - item.started_at)} · {money(item, item.cost_usd)}</span>
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            ) : <p className="px-2 pt-3 text-sm text-zinc-400">{ready ? "No runs yet." : "Loading history…"}</p>}
          </aside>
          {!run ? (
            <section className={`${frame} p-6`}><h2 className="text-lg font-semibold">Run details</h2><p className="mt-2 text-zinc-300">{selected ? "Loading selected run…" : "Start an evaluation or select a past run."}</p></section>
          ) : (
            <div className="space-y-5">
              <section className={`${frame} p-5 sm:p-6`} aria-labelledby="progress-title">
                <div className="flex flex-wrap items-baseline justify-between gap-3">
                  <h2 id="progress-title" className="text-xl font-semibold">Run progress</h2>
                  <span className="text-sm text-zinc-300">{duration((run.finished_at ?? now) - run.started_at)} elapsed</span>
                </div>
                <p role="status" aria-atomic="true" className="mt-3 font-medium text-sky-200">
                  {statusText[run.status]}{run.status === "running" && stage ? ` · ${stage.title}` : ""}
                </p>
                <p className="mt-1 text-sm text-zinc-300">
                  {run.status === "running" ? "Spent so far" : "Total spent"}: <strong className="tabular-nums text-white">{money(run, run.cost_usd)}</strong>
                  {run.provider && run.provider !== "ollama" && run.cost_usd != null && <span className="text-zinc-400"> · estimated from list prices</span>}
                </p>
                {run.status !== "running" && run.status !== "completed" && <p className="mt-1 text-sm text-zinc-300">Incomplete run. Completed stages are saved.</p>}
                {run.error && <p className="mt-2 text-rose-200">{run.error}</p>}
                {stage && progress && run.status !== "completed" && (
                  <div className="mt-4">
                    <label htmlFor="stage-progress" className="text-sm text-zinc-300">{stage.title} · {progress.completed} of {progress.total} {stage.unit} finished</label>
                    <progress id="stage-progress" className="mt-2 block h-2 w-full accent-sky-300" value={progress.completed} max={progress.total || 1} />
                    {run.status === "running" && eta !== undefined && <p className="mt-2 text-sm text-zinc-400">About {duration(eta)} left in this stage</p>}
                  </div>
                )}
                <ol className="mt-5 grid gap-2 sm:grid-cols-2">
                  {stages.map((item) => (
                    <li key={item.id} className="flex justify-between gap-2 rounded-md bg-black/20 px-3 py-2 text-sm">
                      <span>{item.title}{run.spend?.[item.id] && <span className="ml-2 tabular-nums text-zinc-400">{money(run, run.spend[item.id].cost_usd)}</span>}</span>
                      <span className={run.stages[item.id] ? "text-emerald-200" : "text-zinc-400"}>
                        {run.stages[item.id] ? "Complete" : stage?.id === item.id ? statusText[run.status] : "Waiting"}
                      </span>
                    </li>
                  ))}
                </ol>
              </section>
              <section aria-labelledby="results-title">
                <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
                  <h2 id="results-title" className="text-xl font-semibold">Results</h2>
                  {!!Object.keys(run.stages).length && <div className="flex flex-wrap gap-3 text-sm text-sky-200">
                    {["json", "md"].map((format) => <a className={`underline underline-offset-4 ${focus}`} key={format} href={`${API}/${run.id}/scorecard/${format}`}>Download {format === "md" ? "Markdown" : "JSON"}</a>)}
                  </div>}
                </div>
                <div className="space-y-3">
                  {stages.filter((item) => run.stages[item.id]).map((item) => <StageResult key={item.id} item={item} run={run} />)}
                  {!Object.keys(run.stages).length && <p className={`${frame} p-5 text-zinc-300`}>Scores appear here as stages finish.</p>}
                </div>
              </section>
            </div>
          )}
        </div>
      </div>
    </main>
  );
}

const labels: Record<string, string> = {
  "recall@1": "Recall@1", "recall@3": "Recall@3", "recall@10": "Recall@10", mrr: "Mean reciprocal rank",
  accuracy: "Verdict accuracy", macro_f1: "Macro-F1", flip_rate: "Flip rate", abstention_rate: "Abstention rate",
  "citations.precision": "Citation precision", "citations.recall": "Citation recall",
  recall: "Recall", precision: "Precision", paragraph_verdict_accuracy: "Verdict accuracy",
  expected_calibration_error: "Expected calibration error", retry_rate: "Retry rate",
  critic_rejection_rate: "Critic rejection rate", needs_review_rate: "Needs review rate",
  latency_ms_per_claim: "Time per claim", cost_usd_per_claim: "Cost per claim",
};

function StageResult({ item, run }: { item: (typeof stages)[number]; run: Details }) {
  const data = run.stages[item.id];
  const values = Object.entries(run.metrics).filter(([key]) => key.startsWith(`${item.id}.`));
  const errors = data.errors ?? data.misses;
  const groups = Array.isArray(errors) ? [["", errors] as const]
    : errors && typeof errors === "object" ? Object.entries(errors).filter(([, rows]) => Array.isArray(rows)) : [];
  const count = groups.reduce((total, [, rows]) => total + rows.length, 0);
  const percent = (value: number | undefined) => value === undefined ? "—" : `${(100 * value).toFixed(1)}%`;
  const formatMetric = (name: string, value: number) => {
    if (name === "mrr") return value.toFixed(4);
    if (name === "latency_ms_per_claim") return `${value.toFixed(0)} ms`;
    if (name === "cost_usd_per_claim") return `$${value.toFixed(4)}`;
    return percent(value);
  };
  return (
    <article className={`${frame} p-5`}>
      <h3 className="font-semibold text-white">{item.title}</h3>
      {item.id === "verifier" ? (
        <div className="mt-3 overflow-x-auto">
          <p className="mb-3 text-sm text-zinc-300">All-claim verdict accuracy with retrieved sources: <strong>{percent(run.metrics["verifier.normal_all.accuracy"])}</strong></p>
          <table className="w-full min-w-64 text-left text-sm">
            <caption className="pb-2 text-left text-zinc-300">Paired comparison on claims with gold evidence</caption>
            <thead className="border-b border-white/10"><tr><th scope="col" className="py-2">Metric</th><th scope="col">Retrieved abstracts</th><th scope="col">Gold abstracts</th></tr></thead>
            <tbody>
              {["accuracy", "macro_f1", "flip_rate", "abstention_rate", "citations.precision", "citations.recall"].map((key) => (
                <tr key={key} className="border-b border-white/5"><th scope="row" className="py-2 pr-2 font-normal text-zinc-300">{labels[key]}</th><td>{percent(run.metrics[`verifier.paired.normal.${key}`])}</td><td>{percent(run.metrics[`verifier.paired.oracle.${key}`])}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : <dl className="mt-3 flex flex-wrap gap-x-8 gap-y-3">
        {values.map(([key, value]) => {
          const name = key.slice(item.id.length + 1);
          return <div key={key}><dt className="text-sm text-zinc-300">{labels[name] ?? name}</dt><dd className="mt-1 text-lg font-semibold tabular-nums text-sky-200">{formatMetric(name, value)}</dd></div>;
        })}
      </dl>}
      <details className="mt-4 rounded-md border border-white/10 p-3">
        <summary className={`cursor-pointer text-sm font-medium ${focus}`}>Case details ({count})</summary>
        {!count && <p className="mt-2 text-sm text-zinc-300">No errors recorded.</p>}
        {groups.map(([group, rows]) => rows.length > 0 && <div key={group} className="mt-3">
          {group && <h4 className="mb-2 text-sm font-medium capitalize">{group}</h4>}
          <ul className="space-y-2">{rows.map((row: Record<string, unknown>, index: number) => <li key={index} className="rounded bg-black/20 p-3">
            <dl className="grid gap-1 text-sm">{Object.entries(row).map(([key, value]) => <div className="break-words" key={key}><dt className="inline capitalize text-zinc-400">{key.replaceAll("_", " ")} </dt><dd className="inline text-zinc-100">{value === null ? "—" : typeof value === "object" ? JSON.stringify(value) : String(value)}</dd></div>)}</dl>
          </li>)}</ul>
        </div>)}
      </details>
    </article>
  );
}
