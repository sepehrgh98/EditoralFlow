"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { API } from "@/app/(app)/reviews/reviews-api";
import { Button } from "@/components/ui/button";

const actions = {
  admin_login: "Admin login",
  limit_hit: "Usage limit reached",
  review_created: "Review created",
  approve: "Approved",
  reject: "Rejected",
  send_back: "Sent back",
  override_saved: "Override saved",
  assistant_question: "Assistant question",
  quick_check: "Quick check",
  mcp_tool: "MCP tool",
  injection_detected: "Possible hidden instructions",
};

type AuditEvent = {
  id: number;
  at: string;
  actor: string;
  action: keyof typeof actions;
  review_id: string | null;
  version: number | null;
  details: Record<string, string | number>;
};

const pageSize = 25;

export default function AuditPage() {
  const [action, setAction] = useState("");
  const [review, setReview] = useState("");
  const [before, setBefore] = useState<number | null>(null);
  const [result, setResult] = useState<{ key: string; events?: AuditEvent[]; error?: string }>();
  const key = JSON.stringify([action, review, before]);

  useEffect(() => {
    const controller = new AbortController();
    const query = new URLSearchParams({ limit: String(pageSize) });
    if (action) query.set("action", action);
    if (review) query.set("review_id", review);
    if (before !== null) query.set("before", String(before));
    fetch(`${API}/audit?${query}`, { signal: controller.signal, credentials: "include" })
      .then(async (response) => {
        if (response.status === 403) throw new Error("Audit access requires an admin session or local audit access.");
        if (response.status === 422) throw new Error("Enter a valid review ID.");
        if (!response.ok) throw new Error("Could not load audit events.");
        return (await response.json()) as AuditEvent[];
      })
      .then((events) => setResult({ key, events }))
      .catch((error: Error) => {
        if (!controller.signal.aborted) setResult({ key, error: error.message });
      });
    return () => controller.abort();
  }, [action, before, key, review]);

  const current = result?.key === key ? result : undefined;
  const events = current?.events;
  return (
    <main className="mx-auto w-full max-w-7xl px-5 py-8 sm:px-10">
      <nav className="mb-4 flex gap-4 text-sm" aria-label="Dashboard">
        <Link href="/dashboard" className="text-muted-foreground hover:underline">Metrics</Link>
        <span aria-current="page">Audit</span>
      </nav>
      <h1 className="mb-5 text-2xl font-semibold">Audit</h1>
      <form className="mb-4 flex flex-wrap items-end gap-3" onSubmit={(event) => {
        event.preventDefault();
        setReview(String(new FormData(event.currentTarget).get("review") ?? "").trim());
        setBefore(null);
      }}>
        <label className="grid gap-1 text-sm">
          Action
          <select value={action} onChange={(event) => {
            setAction(event.target.value);
            setBefore(null);
          }} className="rounded border border-input bg-surface px-2 py-1.5">
            <option value="">All actions</option>
            {Object.entries(actions).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select>
        </label>
        <label className="grid gap-1 text-sm">
          Review ID
          <input name="review" className="rounded border border-input bg-surface px-2 py-1.5" />
        </label>
        <Button type="submit" variant="outline">Filter</Button>
      </form>
      {!current && <p role="status">Loading audit events…</p>}
      {current?.error && <p role="alert">{current.error}</p>}
      {events?.length === 0 && <p className="text-muted-foreground">No audit events found.</p>}
      {!!events?.length && (
        <div className="overflow-x-auto rounded-lg border border-border">
          <table className="w-full text-left text-sm">
            <thead className="bg-surface">
              <tr>{["Time", "Actor", "Action", "Review", "Details"].map((label) => (
                <th key={label} scope="col" className="px-3 py-2">{label}</th>
              ))}</tr>
            </thead>
            <tbody>
              {events.map((event) => (
                <tr key={event.id} className="border-t border-border">
                  <td className="px-3 py-2">{new Date(event.at).toLocaleString()}</td>
                  <td className="px-3 py-2">{event.actor}</td>
                  <td className="px-3 py-2">{actions[event.action]}</td>
                  <td className="px-3 py-2">{event.review_id ? (
                    <Link href={`/reviews/${event.review_id}`} className="underline">
                      {event.review_id.slice(0, 8)}{event.version === null ? "" : ` · v${event.version}`}
                    </Link>
                  ) : "—"}</td>
                  <td className="px-3 py-2">{Object.values(event.details).join(" · ") || "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <div className="mt-4 flex gap-2">
        {before !== null && <Button variant="outline" onClick={() => setBefore(null)}>Newest</Button>}
        {events?.length === pageSize && (
          <Button variant="outline" onClick={() => setBefore(events[events.length - 1].id)}>Older</Button>
        )}
      </div>
    </main>
  );
}
