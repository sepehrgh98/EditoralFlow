"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";

import ReviewsWorkspace from "./workspace";
import { field, formattedDate, panel, primary, StatusChip } from "./review-ui";
import { jsonPost, reviewRequest, type ReviewJob } from "./reviews-api";

export default function SavedReviews() {
  const router = useRouter();
  const [composing, setComposing] = useState(false);
  const [article, setArticle] = useState("");
  const [jobs, setJobs] = useState<ReviewJob[] | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [listError, setListError] = useState("");
  const [submitError, setSubmitError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    reviewRequest<ReviewJob[]>("", { signal: controller.signal })
      .then(setJobs)
      .catch((error: Error) => {
        if (!controller.signal.aborted) setListError(error.message);
      });
    return () => controller.abort();
  }, []);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!article.trim() || submitting) return;
    setSubmitting(true);
    setSubmitError("");
    try {
      const job = await reviewRequest<{ id: string }>("", jsonPost({ article }));
      router.push(`/reviews/${job.id}`);
    } catch (error) {
      setSubmitError((error as Error).message);
      setSubmitting(false);
    }
  }

  const waiting = jobs?.filter((job) => job.status === "waiting_for_editor").length ?? 0;

  return (
    <ReviewsWorkspace>
      <header className="flex flex-wrap items-end justify-between gap-5 rounded-2xl border border-sky-200/15 bg-linear-to-br from-[#142837] to-[#171a20] p-6 sm:p-8">
        <div>
          <h1 className="text-3xl font-semibold tracking-tight sm:text-4xl">Saved Reviews</h1>
          <p className="mt-2 text-sm text-zinc-300">Review drafts, compare revisions, and record editorial decisions.</p>
        </div>
        <button type="button" onClick={() => setComposing(true)} aria-expanded={composing} className={primary}>New review</button>
      </header>
      {composing && (
        <form onSubmit={submit} className={`space-y-4 ${panel}`}>
          <h2 className="text-xl font-semibold">New review</h2>
          <label htmlFor="saved-draft" className="block text-sm text-zinc-300">Draft</label>
          <textarea id="saved-draft" autoFocus required value={article} onChange={(event) => setArticle(event.target.value)}
            className={`min-h-48 resize-y leading-7 ${field}`} />
          {submitError && <p role="alert" className="text-sm text-rose-200">{submitError}</p>}
          <div className="flex flex-wrap gap-3">
            <button disabled={submitting || !article.trim()} className={primary}>
              {submitting ? "Submitting…" : "Submit for review"}
            </button>
            <button type="button" disabled={submitting} onClick={() => setComposing(false)} className="rounded-md border border-white/15 px-4 py-2 text-sm hover:bg-white/5">Close</button>
          </div>
        </form>
      )}
      <section className="overflow-hidden rounded-xl border border-white/10 bg-[#171a1f]">
        <div className="flex flex-wrap items-center justify-between gap-2 px-5 py-4 sm:px-6">
          <h2 className="text-lg font-semibold">Review history</h2>
          {waiting > 0 && <span className="text-sm text-amber-200">{waiting} waiting for editor</span>}
        </div>
        {listError && <p role="alert" className="border-t border-white/10 p-5 text-sm text-rose-200">{listError}</p>}
        {jobs === null && !listError && <p role="status" className="border-t border-white/10 p-5 text-zinc-400">Loading reviews…</p>}
        {jobs?.length === 0 && <p className="border-t border-white/10 p-5 text-zinc-400">No saved reviews yet.</p>}
        {!!jobs?.length && (
          <ul className="divide-y divide-white/10 border-t border-white/10">
            {jobs.map((job) => (
              <li key={job.id}>
                <Link href={`/reviews/${job.id}`} className="grid gap-2 px-5 py-4 hover:bg-sky-300/5 focus-visible:bg-sky-300/10 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-center sm:px-6">
                  <div className="min-w-0">
                    <p className="truncate font-medium text-zinc-100">{job.preview?.trim() || `Review ${job.id.slice(0, 8)}`}</p>
                    <p className="mt-1 text-sm text-zinc-400">Version {job.current_version} · Updated {formattedDate(job.updated_at)}</p>
                  </div>
                  <div><StatusChip status={job.status} /></div>
                </Link>
              </li>
            ))}
          </ul>
        )}
      </section>
    </ReviewsWorkspace>
  );
}
