"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";

import { API, apiRequest } from "@/app/(app)/reviews/reviews-api";
import { Button } from "@/components/ui/button";

const actions = {
  memory_paused: "Memory paused",
  memory_resumed: "Memory resumed",
  memory_forgotten: "Memory item forgotten",
  memory_deleted: "All memory deleted",
  admin_login: "Admin login",
  editor_invited: "Editor invited",
  editor_disabled: "Editor disabled",
  editor_login: "Editor signed in",
  editor_login_failed: "Editor sign-in failed",
  editor_logout: "Editor signed out",
  password_set: "Password set",
  password_reset_requested: "Password reset requested",
  limit_hit: "Usage limit reached",
  review_created: "Review created",
  approve: "Approved",
  reject: "Rejected",
  send_back: "Sent back",
  override_saved: "Override saved",
  assistant_question: "Assistant question",
  connector_action_proposed: "Connector action proposed",
  connector_action_run: "Connector action started",
  connector_action_result: "Connector action outcome",
  quick_check: "Quick check",
  mcp_tool: "MCP tool",
  injection_detected: "Possible hidden instructions",
};

type AuditEvent = {
  id: number;
  at: string;
  actor_label: string;
  action: keyof typeof actions;
  review_id: string | null;
  version: number | null;
  details: Record<string, string | number>;
};

const pageSize = 25;

export default function AuditPage() {
  return <Suspense fallback={<p role="status">Loading audit events…</p>}><AuditLog /></Suspense>;
}

function AuditLog() {
  const router = useRouter();
  const params = useSearchParams();
  const actor = params.get("actor") ?? "";
  const [editors, setEditors] = useState<{ id: string; email: string }[]>([]);
  useEffect(() => {
    const controller = new AbortController();
    apiRequest<{ id: string; email: string }[]>("/editor/accounts", { signal: controller.signal })
      .then((items) => {
        if (!controller.signal.aborted) setEditors(items);
      })
      .catch(() => {});
    return () => controller.abort();
  }, []);

  const [action, setAction] = useState("");
  const [review, setReview] = useState("");
  const [before, setBefore] = useState<number | null>(null);
  const [result, setResult] = useState<{ key: string; events?: AuditEvent[]; error?: string }>();
  const key = JSON.stringify([action, actor, review, before]);

  useEffect(() => {
    const controller = new AbortController();
    const query = new URLSearchParams({ limit: String(pageSize) });
    if (actor) query.set("actor", actor);
    if (action) query.set("action", action);
    if (review) query.set("review_id", review);
    if (before !== null) query.set("before", String(before));
    fetch(`${API}/audit?${query}`, { signal: controller.signal, credentials: "include" })
      .then(async (response) => {
        if (response.status === 403) throw new Error("Audit access requires an admin session or local audit access.");
        if (response.status === 422) throw new Error("Check the selected editor and review ID.");
        if (!response.ok) throw new Error("Could not load audit events.");
        return (await response.json()) as AuditEvent[];
      })
      .then((events) => setResult({ key, events }))
      .catch((error: Error) => {
        if (!controller.signal.aborted) setResult({ key, error: error.message });
      });
    return () => controller.abort();
  }, [action, actor, before, key, review]);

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
        {(editors.length > 0 || actor) && (
          <label className="grid gap-1 text-sm">
            Editor
            <select value={actor} onChange={(event) => {
              const query = new URLSearchParams(params);
              if (event.target.value) query.set("actor", event.target.value);
              else query.delete("actor");
              setBefore(null);
              router.replace(`/dashboard/audit${query.size ? `?${query}` : ""}`, { scroll: false });
            }} className="rounded border border-input bg-surface px-2 py-1.5">
              <option value="">All users</option>
              {actor && !editors.some((editor) => actor === `editor:${editor.id}`) && (
                <option value={actor}>Selected editor</option>
              )}
              {editors.map((editor) => (
                <option key={editor.id} value={`editor:${editor.id}`}>{editor.email}</option>
              ))}
            </select>
          </label>
        )}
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
                  <td className="px-3 py-2">{event.actor_label}</td>
                  <td className="px-3 py-2">{actions[event.action]}</td>
                  <td className="px-3 py-2">{event.review_id ? (
                    <Link href={`/reviews/${event.review_id}`} className="underline">
                      {event.review_id.slice(0, 8)}{event.version === null ? "" : ` · v${event.version}`}
                    </Link>
                  ) : "—"}</td>
                  <td className="px-3 py-2">{Object.entries(event.details).map(([field, value]) => (
                    field === "editor_id" ? editors.find((editor) => editor.id === value)?.email ?? "Editor" : value
                  )).join(" · ") || "—"}</td>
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
