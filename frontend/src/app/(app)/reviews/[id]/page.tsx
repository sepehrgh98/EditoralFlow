"use client";

import { ArrowLeft, GitCompare, Loader2 } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import { toast } from "sonner";

import { ReviewCostLabel } from "@/components/metrics/review-cost-label";
import { ArticleView } from "@/components/review/article-view";
import { AssistantChat } from "@/components/review/assistant-chat";
import { DecisionBar, MAX_SEND_BACK_VERSION } from "@/components/review/decision-bar";
import { HistoryTimeline } from "@/components/review/history-timeline";
import { IssuesPanel, type DraftOverride } from "@/components/review/issues-panel";
import { VersionCompare } from "@/components/review/version-compare";
import { VersionMenu } from "@/components/review/version-menu";
import { StatusBadge } from "@/components/reviews/status-badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { collectFindings, locateDraft, type Finding } from "@/lib/findings";
import { fullTime } from "@/lib/time";
import { deriveTitle } from "@/lib/title";

import {
  apiRequest, fetchWorkspaceSession, jsonPost, reviewRequest, type Action, type DismissReason, type FindingMemory, type Override, type Precedent, type ReviewDetail,
  type WorkspaceSession,
} from "../reviews-api";

const reviewStages = ["grammar", "style", "fact_check"] as const;
const activeStatuses = new Set(["queued", "running", "revising"]);
const TONE_PHRASE = { supported: "marked supported", contradicted: "marked contradicted", review: "flagged for review" };

export default function SavedReviewPage() {
  const { id } = useParams<{ id: string }>();
  const [session, setSession] = useState<WorkspaceSession>();
  useEffect(() => {
    let active = true;
    fetchWorkspaceSession().then((value) => {
      if (active) setSession(value);
    }).catch(() => {});
    return () => { active = false; };
  }, []);
  const guest = session?.demo && !session.admin && !session.editorEmail;
  const [review, setReview] = useState<ReviewDetail | null>(null);
  const [error, setError] = useState("");
  const [refresh, setRefresh] = useState(0);
  const [selectedVersion, setSelectedVersion] = useState<number | null>(null);
  const [comparing, setComparing] = useState(false);
  const [selected, setSelected] = useState<string | null>(null);
  const [tab, setTab] = useState("issues");
  const [dialog, setDialog] = useState<Action | null>(null);
  // A question for the assistant, placed by an issue card's Ask button.
  const [askPrefill, setAskPrefill] = useState<{ text: string; nonce: number } | undefined>();
  // Send-back notes collected from issue cards and assistant answers (one review at a time).
  const [notesState, setNotesState] = useState({ key: "", text: "" });
  // Overrides belong to one draft version; a revision starts with none.
  const [overrideState, setOverrideState] = useState<{ version: number; map: Record<string, DraftOverride> }>({
    version: 0,
    map: {},
  });

  // What editor memory says about one draft version. Changes are saved as soon as they are made.
  const [memoryState, setMemoryState] = useState<{ key: string; memory: FindingMemory } | null>(null);
  const [memoryRefresh, setMemoryRefresh] = useState(0);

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
    () => new Set(viewed ? locateDraft(viewed.text, findings).unlocated.map((finding) => finding.id) : []),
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
  const hasResults = !!job?.results;
  useEffect(() => {
    if (!notesKey || !hasResults) return;
    const controller = new AbortController();
    reviewRequest<FindingMemory>(`/${id}/findings/memory`, { signal: controller.signal })
      .then((memory) => {
        if (!controller.signal.aborted) setMemoryState({ key: notesKey, memory });
      })
      // Without this the review still works; every finding stays in the main list.
      .catch(() => {});
    return () => controller.abort();
  }, [id, notesKey, hasResults, refresh, memoryRefresh]);
  const memory = memoryState?.key === notesKey && memoryState.memory.available ? memoryState.memory : null;
  const dismissed = useMemo(() => new Set(memory?.dismissed), [memory]);
  const grouped = useMemo(() => new Map(memory?.grouped.map((item) => [item.ref, item])), [memory]);
  const setAside = useMemo(() => new Set([...dismissed, ...grouped.keys()]), [dismissed, grouped]);
  const canDismiss = waiting && !!memory;

  // A similar claim this editor overrode before, looked up when a claim is first selected.
  const [precedents, setPrecedents] = useState<Record<string, Precedent | null>>({});
  const selectedClaim = shownFindings.find((finding) => finding.id === selected && finding.kind === "claim");
  const claimId = selectedClaim?.kind === "claim" ? selectedClaim.claim.claim.id : "";
  const precedentKey = memory && claimId ? `${notesKey}:${claimId}` : "";
  const precedent = precedents[precedentKey];
  const precedentLoaded = precedent !== undefined;
  useEffect(() => {
    if (!precedentKey || precedentLoaded) return;
    const controller = new AbortController();
    reviewRequest<Precedent | null>(`/${id}/claims/${encodeURIComponent(claimId)}/precedent`, { signal: controller.signal })
      .then((found) => {
        if (!controller.signal.aborted) setPrecedents((current) => ({ ...current, [precedentKey]: found }));
      })
      // Without the hint the claim card is still complete.
      .catch(() => {});
    return () => controller.abort();
  }, [id, claimId, precedentKey, precedentLoaded]);

  /** Save one change to memory, then read the result back: it can affect other findings too. */
  async function changeMemory(change: () => Promise<unknown>): Promise<boolean> {
    try {
      await change();
    } catch (error) {
      toast.error((error as Error).message);
      setRefresh((n) => n + 1);
      return false;
    }
    setMemoryRefresh((n) => n + 1);
    return true;
  }

  async function setDismissed(finding: Finding, value: boolean, reason?: DismissReason) {
    if (!job) return;
    const path = `/${job.id}/findings/${finding.id}/dismiss`;
    const saved = await changeMemory(() =>
      reviewRequest(
        value ? path : `${path}?version=${job.current_version}`,
        value ? jsonPost({ version: job.current_version, reason }) : { method: "DELETE" },
      ),
    );
    if (saved && value) {
      setSelected(null);
      toast("Finding dismissed", { action: { label: "Undo", onClick: () => void setDismissed(finding, false) } });
    }
  }

  function restore(finding: Finding) {
    if (!job) return;
    void changeMemory(() => reviewRequest(`/${job.id}/findings/${finding.id}/restore`, jsonPost({ version: job.current_version })));
  }

  async function forgetHabit(preferenceId: number) {
    if (await changeMemory(() => apiRequest(`/memory/preferences/${preferenceId}`, { method: "DELETE" }))) {
      toast("These findings are back in the main list");
    }
  }
  const canSendBack = waiting && !!job && job.current_version <= MAX_SEND_BACK_VERSION;
  function addToNotes(text: string, finding?: Finding) {
    if (job && finding && finding.kind !== "claim" && canDismiss) {
      // Adding a finding to the notes tells memory it was worth keeping. The notes do not depend on it.
      reviewRequest(`/${job.id}/findings/${finding.id}/keep`, jsonPost({ version: job.current_version })).catch(() => {});
    }
    setNotes(notes.trim() ? `${notes.trimEnd()}\n\n${text}` : text);
    toast("Added to send-back notes", { action: { label: "Review", onClick: () => setDialog("send_back") } });
  }

  const claimText = (claimId: string) =>
    job?.results?.fact_check_result?.results.find((item) => item.claim.id === claimId)?.claim.text ?? claimId;

  function ask(finding: Finding) {
    const text =
      finding.kind === "claim"
        ? `Why is this claim ${TONE_PHRASE[finding.tone]}? "${finding.claim.claim.text}"`
        : `How should I fix "${finding.issue.text}"?`;
    setAskPrefill({ text, nonce: Date.now() });
    setTab("assistant");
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
      const steps = shownFindings.filter((finding) => !setAside.has(finding.id));
      if (steps.length === 0) return;
      event.preventDefault();
      const index = steps.findIndex((finding) => finding.id === selected);
      const step = event.key === "j" ? 1 : -1;
      const next = index === -1 ? (step === 1 ? 0 : steps.length - 1) : (index + step + steps.length) % steps.length;
      select(steps[next].id);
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
            <ReviewCostLabel
              key={job.id}
              reviewId={job.id}
              updatedAt={job.updated_at}
              active={activeStatuses.has(job.status)}
            />
            {previous && (
              <Button variant="ghost" size="sm" aria-pressed={comparing} onClick={() => setComparing((value) => !value)} className={waiting ? "" : "ml-auto"}>
                <GitCompare />
                {comparing ? "Hide changes" : `Compare with v${previous.version}`}
              </Button>
            )}
            {waiting && (!guest || job.is_sample) && (
              <DecisionBar
                reviewId={job.id}
                editorEmail={session?.editorEmail}
                canRevise={!guest}
                version={job.current_version}
                openCount={openCount}
                overrides={overrideList}
                claimText={claimText}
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
              faded={setAside}
              selected={selected}
              onSelect={select}
              note={
                activeStatuses.has(job.status) && isCurrent ? (
                  <span role="status" className="inline-flex items-start gap-1.5 text-running">
                    <Loader2 aria-hidden className="mt-0.5 size-3.5 shrink-0 animate-spin" />
                    <span>
                      {job.progress && Object.keys(job.progress).length > 0
                        ? reviewStages.map((stage) => {
                            const section = job.progress?.[stage];
                            return section && <span className="block" key={stage}>{section.label}</span>;
                          })
                        : job.status === "revising"
                          ? "Revising the flagged sentences…"
                          : job.status === "queued" ? "Waiting for a worker…" : "Starting checks…"}
                    </span>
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
              Press <kbd className="rounded border border-border px-1 font-sans font-semibold">J</kbd> or{" "}
              <kbd className="rounded border border-border px-1 font-sans font-semibold">K</kbd> to move between issues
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
                    {job.last_error ?? "The background review failed."}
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
                  precedent={precedent}
                  dismissed={dismissed}
                  onDismiss={canDismiss ? (finding, reason) => void setDismissed(finding, true, reason) : undefined}
                  onUndoDismiss={canDismiss ? (finding) => void setDismissed(finding, false) : undefined}
                  grouped={grouped}
                  onRestore={canDismiss ? restore : undefined}
                  onForgetHabit={(preferenceId) => void forgetHabit(preferenceId)}
                  onAddToNotes={canSendBack ? addToNotes : undefined}
                  onAsk={ask}
                />
              </TabsContent>

              {/* forceMount keeps the chat (and any question being typed) when switching tabs. */}
              <TabsContent value="assistant" forceMount className="flex min-h-0 flex-1 flex-col data-[state=inactive]:hidden">
                <AssistantChat
                  key={job.id}
                  reviewId={job.id}
                  prefill={askPrefill}
                  onAddToNotes={canSendBack ? addToNotes : undefined}
                />
              </TabsContent>

              <TabsContent value="history" className="min-h-0 flex-1 overflow-y-auto">
                <HistoryTimeline
                  versions={job.versions}
                  decisions={job.decisions}
                  current={job.current_version}
                  viewed={viewed?.version ?? job.current_version}
                  onView={(version) => {
                    setSelectedVersion(version === job.current_version ? null : version);
                    if (version === 1) setComparing(false);
                  }}
                  claimText={claimText}
                />
              </TabsContent>
            </Tabs>
          </aside>
        )}
      </div>
    </div>
  );
}
