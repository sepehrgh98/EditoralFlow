"use client";

import { ArrowLeft, GitCompare, Loader2 } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";

import { ArticleView } from "@/components/review/article-view";
import { VersionCompare } from "@/components/review/version-compare";
import { VersionMenu } from "@/components/review/version-menu";
import { StatusBadge } from "@/components/reviews/status-badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { collectFindings } from "@/lib/findings";
import { fullTime } from "@/lib/time";
import { deriveTitle } from "@/lib/title";

import { AssistantPanel } from "../assistant-panel";
import { EditorPanel, type EditorPanelHandle } from "../editor-panel";
import { reviewRequest, type ReviewDetail } from "../reviews-api";
import { actionLabels, formattedDate, panel, verdictLabels } from "../review-ui";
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

  const [comparing, setComparing] = useState(false);
  const [selected, setSelected] = useState<string | null>(null);
  const findings = useMemo(() => collectFindings(job?.results), [job?.results]);
  const isCurrent = !!job && viewed?.version === job.current_version;

  return (
    <div className="flex h-screen min-h-0 flex-col">
      <header className="flex h-14 shrink-0 items-center gap-3 border-b border-border bg-surface px-5">
        <Button asChild variant="ghost" size="icon" aria-label="Back to Inbox">
          <Link href="/"><ArrowLeft /></Link>
        </Button>
        {job && viewed ? (
          <>
            <span className="min-w-0 truncate font-semibold">{deriveTitle(job.versions[0]?.text ?? viewed.text)}</span>
            <VersionMenu
              versions={job.versions}
              current={job.current_version}
              viewed={viewed.version}
              onChange={(version) => {
                setSelectedVersion(version === job.current_version ? null : version);
                if (version === 1) setComparing(false);
              }}
            />
            <span role="status"><StatusBadge status={job.status} /></span>
            {previous && (
              <Button variant="ghost" size="sm" aria-pressed={comparing} onClick={() => setComparing((value) => !value)} className="ml-auto">
                <GitCompare />
                {comparing ? "Hide changes" : `Compare with v${previous.version}`}
              </Button>
            )}
          </>
        ) : (
          <Skeleton className="h-4 w-72" />
        )}
      </header>

      <div className="flex min-h-0 flex-1">
        <div className="min-w-0 flex-1 overflow-y-auto px-10 py-12" onClick={() => setSelected(null)}>
          {error && (
            <div role="alert" className="mx-auto flex max-w-[40rem] items-center justify-between rounded-xl border border-border bg-surface px-5 py-4">
              <span className="text-sm">Couldn&apos;t load this review. {error}</span>
              <Button size="sm" onClick={() => setRefresh((n) => n + 1)}>Try again</Button>
            </div>
          )}
          {!job && !error && (
            <div className="mx-auto flex max-w-[40rem] flex-col gap-4" role="status" aria-label="Loading review">
              <Skeleton className="h-9 w-3/4" />
              <Skeleton className="h-4 w-full" />
              <Skeleton className="h-4 w-full" />
              <Skeleton className="h-4 w-2/3" />
            </div>
          )}
          {job && viewed && (comparing && previous ? (
            <div className="mx-auto max-w-5xl">
              <VersionCompare current={viewed} previous={previous} />
            </div>
          ) : (
            <ArticleView
              text={viewed.text}
              findings={isCurrent ? findings : []}
              selected={selected}
              onSelect={setSelected}
              note={
                activeStatuses.has(job.status) && isCurrent ? (
                  <span className="inline-flex items-center gap-1.5 text-running">
                    <Loader2 className="size-3.5 animate-spin" />
                    {job.status === "revising" ? "Revising the flagged sentences…" : "Checking claims, grammar and house style…"}
                  </span>
                ) : (
                  <>
                    {viewed.created_by === "writer" ? "Writer draft" : "AI revision"} · {fullTime(viewed.created_at)}
                    {!isCurrent && " · findings are shown on the current version"}
                  </>
                )
              }
            />
          ))}
        </div>

        {/* Existing panels, unchanged until commits 6 to 8 move them into the new side panel. */}
        {job && (
          <aside className="w-[26rem] shrink-0 space-y-5 overflow-y-auto border-l border-border bg-[#101215] p-4 text-zinc-100">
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
            {job.status === "failed" && <p role="alert" className={panel}>The background review failed.</p>}
            <AssistantPanel
              key={job.id}
              reviewId={job.id}
              onAddToNotes={job.status === "waiting_for_editor" && job.current_version < 4
                ? (answer) => editorPanel.current?.appendRevisionNotes(answer)
                : undefined}
            />
            {job.results && <SavedReviewResults results={job.results} />}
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
          </aside>
        )}
      </div>
    </div>
  );
}
