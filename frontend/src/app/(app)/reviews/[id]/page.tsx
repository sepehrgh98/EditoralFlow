"use client";

import { ArrowLeft, GitCompare, Loader2 } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import { toast } from "sonner";

import { ArticleView } from "@/components/review/article-view";
import { DecisionBar, MAX_SEND_BACK_VERSION } from "@/components/review/decision-bar";
import { IssuesPanel, type DraftOverride } from "@/components/review/issues-panel";
import { VersionCompare } from "@/components/review/version-compare";
import { VersionMenu } from "@/components/review/version-menu";
import { StatusBadge } from "@/components/reviews/status-badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { collectFindings, locate } from "@/lib/findings";
import { fullTime } from "@/lib/time";
import { deriveTitle, splitHeadline } from "@/lib/title";

import { AssistantPanel } from "../assistant-panel";
import { reviewRequest, type Action, type Override, type ReviewDetail } from "../reviews-api";
import { actionLabels, formattedDate, panel, verdictLabels } from "../review-ui";

const activeStatuses = new Set(["queued", "running", "revising"]);
// Panels that keep the pre-6.5 styling until commit 8 replaces them.
const legacy = "bg-[#101215] p-3 text-zinc-100";

export default function SavedReviewPage() {
  const { id } = useParams<{ id: string }>();
  const [review, setReview] = useState<ReviewDetail | null>(null);
  const [error, setError] = useState("");
  const [refresh, setRefresh] = useState(0);
  const [selectedVersion, setSelectedVersion] = useState<number | null>(null);
  const [comparing, setComparing] = useState(false);
  const [selected, setSelected] = useState<string | null>(null);
  const [tab, setTab] = useState("issues");
  const [dialog, setDialog] = useState<Action | null>(null);
  // Send-back notes collected from issue cards and assistant answers (one review at a time).
  const [notesState, setNotesState] = useState({ key: "", text: "" });
  // Overrides belong to one draft version; a revision starts with none.
  const [overrideState, setOverrideState] = useState<{ version: number; map: Record<string, DraftOverride> }>({
    version: 0,
    map: {},
  });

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
  const isCurrent = !!job && viewed?.version === job.current_version;
  const waiting = job?.status === "waiting_for_editor";

  const findings = useMemo(() => collectFindings(job?.results), [job?.results]);
  const shownFindings = isCurrent ? findings : [];
  const unlocated = useMemo(
    () => new Set(viewed ? locate(splitHeadline(viewed.text).body, findings).unlocated.map((finding) => finding.id) : []),
    [viewed, findings],
  );
  const overrides = job && overrideState.version === job.current_version ? overrideState.map : {};
  const overrideList: Override[] = Object.entries(overrides).map(([claim_id, value]) => ({ claim_id, ...value }));
  const openCount = shownFindings.filter(
    (finding) => finding.kind === "claim" && finding.tone !== "supported" && !overrides[finding.claim.claim.id],
  ).length;
  const notesKey = job ? `${job.id}:${job.current_version}` : "";
  const notes = notesState.key === notesKey ? notesState.text : "";
  const setNotes = (text: string) => setNotesState({ key: notesKey, text });
  const canSendBack = waiting && !!job && job.current_version <= MAX_SEND_BACK_VERSION;
  function addToNotes(text: string) {
    setNotes(notes.trim() ? `${notes.trimEnd()}\n\n${text}` : text);
    toast("Added to send-back notes", { action: { label: "Review", onClick: () => setDialog("send_back") } });
  }

  function select(findingId: string | null) {
    setSelected(findingId);
    if (findingId) {
      setTab("issues");
      document.querySelector(`[data-finding="${CSS.escape(findingId)}"]`)?.scrollIntoView({ block: "center", behavior: "smooth" });
    }
  }

  // J and K step through findings in panel order, unless the editor is typing.
  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      const target = event.target as HTMLElement;
      if (event.metaKey || event.ctrlKey || event.altKey || target.closest("input, textarea, select, [contenteditable]")) return;
      if (event.key !== "j" && event.key !== "k") return;
      if (shownFindings.length === 0) return;
      event.preventDefault();
      const index = shownFindings.findIndex((finding) => finding.id === selected);
      const step = event.key === "j" ? 1 : -1;
      const next = index === -1 ? (step === 1 ? 0 : shownFindings.length - 1) : (index + step + shownFindings.length) % shownFindings.length;
      select(shownFindings[next].id);
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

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
              <Button variant="ghost" size="sm" aria-pressed={comparing} onClick={() => setComparing((value) => !value)} className={waiting ? "" : "ml-auto"}>
                <GitCompare />
                {comparing ? "Hide changes" : `Compare with v${previous.version}`}
              </Button>
            )}
            {waiting && (
              <DecisionBar
                reviewId={job.id}
                version={job.current_version}
                openCount={openCount}
                overrides={overrideList}
                claimText={(claimId) => job.results?.fact_check_result?.results.find((item) => item.claim.id === claimId)?.claim.text ?? claimId}
                notes={notes}
                onNotesChange={setNotes}
                dialog={dialog}
                onDialogChange={setDialog}
                onDecided={(action) => {
                  setReview({ ...job, status: action === "send_back" ? "revising" : "running" });
                  setSelectedVersion(null);
                  setSelected(null);
                  setRefresh((n) => n + 1);
                }}
                onConflict={() => setRefresh((n) => n + 1)}
              />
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
              findings={shownFindings}
              selected={selected}
              onSelect={select}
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
          {job && (
            <p className="mx-auto mt-10 max-w-[40rem] text-xs text-muted-foreground">
              <kbd className="font-sans font-semibold">J</kbd> / <kbd className="font-sans font-semibold">K</kbd> next and previous issue
            </p>
          )}
        </div>

        {job && (
          <aside className="flex w-[26rem] shrink-0 flex-col border-l border-border bg-surface">
            <Tabs value={tab} onValueChange={setTab} className="flex min-h-0 flex-1 flex-col">
              <TabsList>
                <TabsTrigger value="issues">Issues</TabsTrigger>
                <TabsTrigger value="assistant">Assistant</TabsTrigger>
                <TabsTrigger value="history">History</TabsTrigger>
              </TabsList>

              <TabsContent value="issues" className="min-h-0 flex-1 overflow-y-auto">
                {job.status === "failed" && (
                  <p role="alert" className="mx-5 mt-4 rounded-lg bg-contradicted-bg px-3 py-2 text-sm text-contradicted">
                    The background review failed.
                  </p>
                )}
                <IssuesPanel
                  results={isCurrent ? job.results : null}
                  message={isCurrent ? undefined : `Findings describe version ${job.current_version}, the current one.`}
                  findings={shownFindings}
                  unlocated={unlocated}
                  selected={selected}
                  onSelect={select}
                  overrides={overrides}
                  onOverride={waiting ? (claimId, value) => {
                    setOverrideState((current) => {
                      const map = current.version === job.current_version ? { ...current.map } : {};
                      if (value) map[claimId] = value;
                      else delete map[claimId];
                      return { version: job.current_version, map };
                    });
                  } : undefined}
                  onAddToNotes={canSendBack ? addToNotes : undefined}
                />
              </TabsContent>

              {/* forceMount keeps the chat (and any question being typed) when switching tabs. */}
              <TabsContent value="assistant" forceMount className={`min-h-0 flex-1 overflow-y-auto data-[state=inactive]:hidden ${legacy}`}>
                <AssistantPanel
                  key={job.id}
                  reviewId={job.id}
                  onAddToNotes={canSendBack ? addToNotes : undefined}
                />
              </TabsContent>

              <TabsContent value="history" className={`min-h-0 flex-1 overflow-y-auto ${legacy}`}>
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
              </TabsContent>
            </Tabs>
          </aside>
        )}
      </div>
    </div>
  );
}
