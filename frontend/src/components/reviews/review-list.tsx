"use client";

import { FileText, Inbox, Plus, Search, Sparkles } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";

import { reviewRequest, type ReviewJob, type Status } from "@/app/(app)/reviews/reviews-api";
import { FindingDots } from "@/components/reviews/finding-dots";
import { StatusBadge } from "@/components/reviews/status-badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { fullTime, relativeTime } from "@/lib/time";
import { cn } from "@/lib/utils";

type Tab = "needs" | "progress" | "done" | "all";

const TABS: { id: Tab; label: string; statuses: Status[] | null }[] = [
  { id: "needs", label: "Needs you", statuses: ["waiting_for_editor"] },
  { id: "progress", label: "In progress", statuses: ["queued", "running", "revising", "failed"] },
  { id: "done", label: "Done", statuses: ["approved", "rejected"] },
  { id: "all", label: "All", statuses: null },
];

const ACTIVE: Status[] = ["queued", "running", "revising"];
const POLL_MS = 3000;
const OWNER_COLUMNS = "md:grid-cols-[minmax(0,1fr)_minmax(7rem,12rem)_9rem_8rem_6rem]";

/** Inbox (`view="inbox"`) and All reviews (`view="all"`) share this list (Phase 6.5). */
export function ReviewList({ view }: { view: "inbox" | "all" }) {
  const [tab, setTab] = useState<Tab>(view === "inbox" ? "needs" : "all");
  const [query, setQuery] = useState("");
  const { jobs, error, reload } = useReviews();

  const showOwners = jobs?.some((job) => job.owner_label !== undefined) ?? false;
  const waiting = jobs?.filter((job) => job.status === "waiting_for_editor").length ?? 0;
  const visible = useMemo(() => {
    const statuses = TABS.find((item) => item.id === tab)!.statuses;
    const needle = query.trim().toLowerCase();
    return (jobs ?? []).filter(
      (job) =>
        (!statuses || statuses.includes(job.status)) &&
        (!needle || `${titleOf(job)} ${job.preview ?? ""}`.toLowerCase().includes(needle)),
    );
  }, [jobs, tab, query]);

  return (
    <main className="mx-auto w-full max-w-6xl px-10 py-10">
      <header>
        <h1 className="text-2xl font-semibold tracking-tight">{view === "inbox" ? "Inbox" : "All reviews"}</h1>
        <p className="mt-1.5 text-muted-foreground" aria-live="polite">
          {jobs === null
            ? " "
            : view === "inbox"
              ? waiting === 0
                ? "Nothing needs your decision."
                : `${waiting} ${waiting === 1 ? "review needs" : "reviews need"} your decision.`
              : `${jobs.length} ${jobs.length === 1 ? "review" : "reviews"}`}
        </p>
      </header>

      <div className="mb-3 mt-7 flex flex-wrap items-center gap-1">
        {TABS.map((item) => (
          <button
            key={item.id}
            type="button"
            aria-pressed={tab === item.id}
            onClick={() => setTab(item.id)}
            className={cn(
              "rounded-lg border border-transparent px-3 py-1.5 text-[13px] font-semibold text-muted-foreground hover:text-foreground",
              tab === item.id && "border-border bg-surface text-foreground",
            )}
          >
            {item.label}
          </button>
        ))}
        <label className="ml-auto flex h-9 w-60 items-center gap-2 rounded-lg border border-input bg-surface px-3 text-muted-foreground focus-within:outline-2 focus-within:outline-ring">
          <Search className="size-4 shrink-0" />
          <span className="sr-only">Search reviews</span>
          <input
            type="search"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Search"
            className="w-full bg-transparent text-sm text-foreground outline-none placeholder:text-muted-foreground"
          />
        </label>
      </div>

      {error ? (
        <div role="alert" className="flex items-center justify-between rounded-xl border border-border bg-surface px-5 py-4">
          <span className="text-sm">Couldn&apos;t load reviews. {error}</span>
          <Button size="sm" onClick={reload}>Try again</Button>
        </div>
      ) : jobs === null ? (
        <ListSkeleton />
      ) : visible.length === 0 ? (
        <EmptyState hasAny={jobs.length > 0} searching={!!query.trim()} tab={tab} />
      ) : (
        <div>
          {showOwners && (
            <div className={cn("hidden gap-x-6 border border-transparent px-5 pb-2 text-xs text-muted-foreground md:grid", OWNER_COLUMNS)}>
              <span className="col-start-2">Owner</span>
            </div>
          )}
          <ul className="divide-y divide-border overflow-hidden rounded-xl border border-border bg-surface">
            {visible.map((job) => (
              <li key={job.id}>
                <ReviewRow job={job} showOwner={showOwners} />
              </li>
            ))}
          </ul>
        </div>
      )}
    </main>
  );
}

/** One review in a list; also used by My Dashboard. */
export function ReviewRow({ job, showOwner = false }: { job: ReviewJob; showOwner?: boolean }) {
  const needsYou = job.status === "waiting_for_editor";
  const active = ACTIVE.includes(job.status);
  const slowest = active
    ? Object.values(job.progress ?? {})
        .filter((section) => section.done < section.total)
        .sort((left, right) => left.done / left.total - right.done / right.total)[0]
    : undefined;
  return (
    <Link
      href={`/reviews/${job.id}`}
      className={cn(
        "grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-6 gap-y-2 px-5 py-4 hover:bg-muted/60 ",
        showOwner ? OWNER_COLUMNS : "md:grid-cols-[minmax(0,1fr)_11rem_8rem_6rem]",
        needsYou && "bg-review-bg/40",
      )}
    >
      <span className="min-w-0">
        <span className="block truncate font-semibold">{titleOf(job)}</span>
        {showOwner && <span className="block truncate text-xs text-muted-foreground md:hidden">Owner · {job.owner_label}</span>}
        {slowest && <span className="block truncate text-xs text-muted-foreground md:hidden">{slowest.label}</span>}
      </span>
      {showOwner && (
        <span className="hidden truncate text-sm text-muted-foreground md:block" title={job.owner_label}>
          {job.owner_label}
        </span>
      )}
      <span className="hidden md:block">
        {slowest ? (
          <span className="block text-xs text-running">{slowest.label}</span>
        ) : active ? (
          <span className="block h-1.5 w-28 overflow-hidden rounded-full bg-running-bg" aria-hidden>
            <span className="animate-indeterminate block h-full w-2/5 rounded-full bg-running" />
          </span>
        ) : job.findings ? (
          <FindingDots findings={job.findings} />
        ) : (
          <span className="text-muted-foreground">—</span>
        )}
      </span>
      <span>
        <StatusBadge status={job.status} />
      </span>
      <time dateTime={job.updated_at} title={fullTime(job.updated_at)} className="hidden text-sm text-muted-foreground md:block">
        {relativeTime(job.updated_at)}
      </time>
    </Link>
  );
}

function EmptyState({ hasAny, searching, tab }: { hasAny: boolean; searching: boolean; tab: Tab }) {
  let icon = <FileText />;
  let title = "No reviews yet";
  let text = "Submit a draft to check its claims, grammar and house style.";
  if (searching) {
    title = "No matches";
    text = "Try a different word.";
  } else if (hasAny && tab === "needs") {
    icon = <Inbox />;
    title = "You're all caught up";
    text = "Reviews appear here when they need your decision.";
  } else if (hasAny) {
    title = "Nothing here";
    text = "No reviews have this status.";
  }
  return (
    <div className="flex flex-col items-center gap-2 rounded-xl border border-dashed border-border py-16 text-center [&>svg]:size-6 [&>svg]:text-muted-foreground">
      {icon}
      <p className="mt-1 font-medium">{title}</p>
      <p className="text-sm text-muted-foreground">{text}</p>
      {!hasAny && !searching && (
        <div className="mt-3 flex gap-2">
          <Button asChild variant="outline">
            <Link href="/reviews/new?sample=1"><Sparkles />Try a sample draft</Link>
          </Button>
          <Button asChild variant="brand">
            <Link href="/reviews/new"><Plus />New review</Link>
          </Button>
        </div>
      )}
    </div>
  );
}

function ListSkeleton() {
  return (
    <div className="divide-y divide-border rounded-xl border border-border bg-surface" role="status" aria-label="Loading reviews">
      {[0, 1, 2, 3].map((index) => (
        <div key={index} className="flex items-center gap-6 px-5 py-[1.15rem]">
          <Skeleton className="h-4 flex-1" />
          <Skeleton className="h-4 w-24" />
          <Skeleton className="h-5 w-20 rounded-full" />
          <Skeleton className="h-4 w-14" />
        </div>
      ))}
    </div>
  );
}

function titleOf(job: ReviewJob): string {
  return job.title?.trim() || job.preview?.trim() || "Untitled draft";
}

/** Loads the list and refreshes it every few seconds while any review is still running. */
export function useReviews() {
  const [jobs, setJobs] = useState<ReviewJob[] | null>(null);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const reload = useCallback(() => {
    setError("");
    setJobs(null);
    setAttempt((value) => value + 1);
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;
    const load = () =>
      reviewRequest<ReviewJob[]>("", { signal: controller.signal })
        .then((data) => {
          setJobs(data);
          if (data.some((job) => ACTIVE.includes(job.status))) timer = setTimeout(load, POLL_MS);
        })
        .catch((err: Error) => {
          if (!controller.signal.aborted) setError(err.message);
        });
    load();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [attempt]);

  return { jobs, error, reload };
}
