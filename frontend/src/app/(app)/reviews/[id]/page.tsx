"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import ReviewsWorkspace from "../workspace";
import { AssistantPanel } from "../assistant-panel";
import { EditorPanel, type EditorPanelHandle } from "../editor-panel";
import { reviewRequest, type DraftVersion, type ReviewDetail } from "../reviews-api";
import { actionLabels, field, formattedDate, link, panel, StatusChip, verdictLabels } from "../review-ui";
import { SavedReviewResults } from "../saved-results";

const activeStatuses = new Set(["queued", "running", "revising"]);

export default function SavedReviewPage() {
  const { id } = useParams<{ id: string }>();
  const [review, setReview] = useState<ReviewDetail | null>(null);
  const [error, setError] = useState("");
  const [refresh, setRefresh] = useState(0);
  const editorPanel = useRef<EditorPanelHandle>(null);
  const [selectedVersion, setSelectedVersion] = useState<number | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    async function read() {
      try {
        const detail = await reviewRequest<ReviewDetail>(`/${id}`, { signal: controller.signal });
        if (controller.signal.aborted) return;
        setReview(detail);
        setError("");
        if (activeStatuses.has(detail.status)) timer = setTimeout(read, 1000);
      } catch (error) {
        if (!controller.signal.aborted) setError((error as Error).message);
      }
    }
    void read();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [id, refresh]);

  const job = review?.id === id ? review : null;
  const viewed = job?.versions.find((version) => version.version === selectedVersion) ?? job?.version;
  const previous = job?.versions.find((version) => version.version === (viewed?.version ?? 1) - 1);

  return (
    <ReviewsWorkspace>
      <header className="space-y-3 border-b border-white/10 pb-5">
        <Link href="/" className={`text-sm ${link}`}>Back to saved reviews</Link>
        <div className="flex flex-wrap items-center gap-3">
          <h1 className="min-w-0 max-w-full truncate text-3xl font-semibold tracking-tight sm:text-4xl">
            {job?.versions[0]?.text.trim().split(/(?<=[.!?])\s+|\n/, 1)[0]?.slice(0, 100) || `Review ${id.slice(0, 8)}`}
          </h1>
          {job && <span role="status"><StatusChip status={job.status} /></span>}
        </div>
        {job && <p className="text-sm text-zinc-400">Current version {job.current_version} · Updated {formattedDate(job.updated_at)}</p>}
      </header>
      {error && (
        <div role="alert" className="rounded-md border border-rose-300/20 bg-rose-400/10 p-4 text-rose-200">
          {error} <button type="button" className={`ml-2 ${link}`} onClick={() => setRefresh((n) => n + 1)}>Retry</button>
        </div>
      )}
      {!job && !error && <p role="status" className="text-zinc-400">Loading review…</p>}
      {job && viewed && (
        <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1.1fr)_minmax(0,0.9fr)]">
          <div className="space-y-5">
            <section className={panel}>
              <div className="flex flex-wrap items-end justify-between gap-4">
                <h2 className="text-xl font-semibold">Draft</h2>
                <label className="space-y-1 text-sm">
                  <span className="block text-zinc-300">Draft history</span>
                  <select className={field} value={viewed.version} onChange={(event) => {
                    const version = Number(event.target.value);
                    setSelectedVersion(version === job.current_version ? null : version);
                  }}>
                    {[...job.versions].reverse().map((version) => (
                      <option key={version.version} value={version.version}>
                        Version {version.version}{version.version === job.current_version ? " (current)" : ""}
                      </option>
                    ))}
                  </select>
                </label>
              </div>
              <p className="mt-3 text-sm text-zinc-400">{viewed.created_by === "writer" ? "Writer draft" : "AI revision"} · {formattedDate(viewed.created_at)}</p>
              <DraftComparison current={viewed} previous={previous} />
            </section>

            <section className={panel}>
              <h2 className="text-xl font-semibold">Decision history</h2>
              {job.decisions.length ? (
                <ol className="mt-3 divide-y divide-white/10">
                  {job.decisions.map((decision) => (
                    <li key={decision.id} className="space-y-2 py-3">
                      <p className="font-medium">{actionLabels[decision.action]} · Version {decision.version}</p>
                      <p className="text-sm text-zinc-400">{decision.editor_name} · {formattedDate(decision.created_at)}</p>
                      {decision.notes && <p className="whitespace-pre-wrap text-sm break-words">{decision.notes}</p>}
                      {decision.overrides.map((override) => (
                        <p className="text-sm break-words" key={override.claim_id}>
                          {override.claim_id} → <strong>{verdictLabels[override.label]}</strong> · {override.reason}
                        </p>
                      ))}
                    </li>
                  ))}
                </ol>
              ) : <p className="mt-2 text-zinc-400">No editor decisions yet.</p>}
            </section>
          </div>

          <div className="space-y-5">
            {job.status === "waiting_for_editor" && (
              <EditorPanel ref={editorPanel} key={`${job.id}:${job.current_version}`} id={job.id} version={job.current_version}
                claims={job.results?.fact_check_result?.results ?? []}
                onDecision={(action) => {
                  setReview({ ...job, status: action === "send_back" ? "revising" : "running" });
                  setSelectedVersion(null);
                  setRefresh((n) => n + 1);
                }}
                onConflict={() => setRefresh((n) => n + 1)}
              />
            )}
            {activeStatuses.has(job.status) && (
              <p role="status" className={panel}>
                {job.status === "revising" ? "Revising the draft…" : "Waiting for review results…"}
              </p>
            )}
            {job.status === "failed" && <p role="alert" className={panel}>The background review failed.</p>}
            <AssistantPanel
              key={job.id}
              reviewId={job.id}
              onAddToNotes={job.status === "waiting_for_editor" && job.current_version < 4
                ? (answer) => editorPanel.current?.appendRevisionNotes(answer)
                : undefined}
            />
            {job.results && <SavedReviewResults results={job.results} />}
          </div>
        </div>
      )}
    </ReviewsWorkspace>
  );
}

function DraftComparison({ current, previous }: { current: DraftVersion; previous?: DraftVersion }) {
  const textStyle = "whitespace-pre-wrap break-words text-sm leading-7";
  if (!previous) return <p className={`mt-4 ${textStyle}`}>{current.text}</p>;

  // Preserve shared text on both sides and emphasize the differing passage.
  const before = Array.from(previous.text);
  const after = Array.from(current.text);
  const shared = Math.min(before.length, after.length);
  let start = 0;
  while (start < shared && before[start] === after[start]) start++;
  let suffix = 0;
  while (suffix < shared - start && before[before.length - 1 - suffix] === after[after.length - 1 - suffix]) {
    suffix++;
  }

  return (
    <div className="mt-4 grid gap-4 sm:grid-cols-2">
      {[{ version: previous, text: before, color: "bg-rose-300/20 text-rose-100" }, {
        version: current, text: after, color: "bg-emerald-300/20 text-emerald-100",
      }].map(({ version, text, color }) => (
        <div key={version.version} className="min-w-0 rounded-md border border-white/10 p-3">
          <h3 className="mb-2 text-sm font-semibold">Version {version.version}</h3>
          <p className={textStyle}>
            {text.slice(0, start).join("")}
            <mark className={color}>{text.slice(start, text.length - suffix).join("")}</mark>
            {text.slice(text.length - suffix).join("")}
          </p>
        </div>
      ))}
    </div>
  );
}
