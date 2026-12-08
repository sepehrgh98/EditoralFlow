"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import {
  fetchWorkspaceSession, type ReviewJob, type Status, type WorkspaceSession,
} from "@/app/(app)/reviews/reviews-api";
import { ReviewRow, useReviews } from "@/components/reviews/review-list";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";

const IN_PROGRESS: Status[] = ["queued", "running", "revising", "failed"];
const RECENT_LIMIT = 10;

/** The signed-in editor's own review queue (ADR 0043). No costs: those stay on the admin Dashboard. */
export default function MyDashboardPage() {
  const [session, setSession] = useState<WorkspaceSession>();
  const [sessionError, setSessionError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    fetchWorkspaceSession()
      .then((value) => {
        if (!controller.signal.aborted) setSession(value);
      })
      .catch((failure: Error) => {
        if (!controller.signal.aborted) setSessionError(failure.message);
      });
    return () => controller.abort();
  }, []);

  return (
    <main className="mx-auto w-full max-w-6xl px-10 py-10">
      <header className="mb-7">
        <h1 className="text-2xl font-semibold tracking-tight">My Dashboard</h1>
        {session?.editorEmail && <p className="mt-1.5 text-muted-foreground">Signed in as {session.editorEmail}</p>}
      </header>
      {sessionError ? (
        <p role="alert" className="text-sm text-danger">{sessionError}</p>
      ) : !session ? (
        <Skeleton className="h-24 w-full" />
      ) : session.demo && !session.editorEmail ? (
        <p>
          <Link href="/sign-in" className="font-medium underline">Sign in as an editor</Link> to see your reviews.
        </p>
      ) : (
        <Queues />
      )}
    </main>
  );
}

function Queues() {
  const { jobs, error, reload } = useReviews();

  if (error) {
    return (
      <div role="alert" className="flex items-center justify-between rounded-xl border border-border bg-surface px-5 py-4">
        <span className="text-sm">Couldn&apos;t load reviews. {error}</span>
        <Button size="sm" onClick={reload}>Try again</Button>
      </div>
    );
  }
  if (jobs === null) return <Skeleton className="h-64 w-full" />;

  const newest = [...jobs].sort((left, right) => right.updated_at.localeCompare(left.updated_at));
  const waiting = newest.filter((job) => job.status === "waiting_for_editor");
  const inProgress = newest.filter((job) => IN_PROGRESS.includes(job.status));
  const decided = newest.filter((job) => job.status === "approved" || job.status === "rejected");
  const count = (status: Status) => jobs.filter((job) => job.status === status).length;

  return (
    <>
      <dl className="mb-8 grid grid-cols-2 gap-3 md:grid-cols-4">
        <Stat label="Waiting for you" value={waiting.length} />
        <Stat label="In progress" value={inProgress.length} />
        <Stat label="Approved" value={count("approved")} />
        <Stat label="Rejected" value={count("rejected")} />
      </dl>
      <Section title="Waiting for your decision" jobs={waiting} empty="Nothing needs your decision." />
      <Section title="In progress" jobs={inProgress} empty="No reviews are running." />
      <Section title="Recently decided" jobs={decided.slice(0, RECENT_LIMIT)} empty="You haven’t decided any reviews yet." />
      {jobs.length === 0 && (
        <p className="text-sm text-muted-foreground">
          <Link href="/reviews/new" className="font-medium underline">Start a new review</Link> to fill your queue.
        </p>
      )}
    </>
  );
}

function Stat({ label, value }: { label: string; value: number }) {
  return (
    <div className="rounded-xl border border-border bg-surface px-4 py-3">
      <dt className="text-xs font-medium text-muted-foreground">{label}</dt>
      <dd className="mt-1 text-2xl font-semibold tabular-nums">{value}</dd>
    </div>
  );
}

function Section({ title, jobs, empty }: { title: string; jobs: ReviewJob[]; empty: string }) {
  return (
    <section className="mb-8" aria-label={title}>
      <h2 className="mb-3 text-sm font-semibold">{title}</h2>
      {jobs.length === 0 ? (
        <p className="text-sm text-muted-foreground">{empty}</p>
      ) : (
        <ul className="divide-y divide-border overflow-hidden rounded-xl border border-border bg-surface">
          {jobs.map((job) => (
            <li key={job.id}>
              <ReviewRow job={job} />
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
