"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";

import { field, formattedDate, link, panel, primary, StatusChip } from "./review-ui";
import { jsonPost, reviewRequest, type ReviewJob } from "./reviews-api";

export default function SavedReviews() {
  const router = useRouter();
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

  return (
    <>
      <header className="border-b border-white/10 pb-5">
        <h1 className="text-3xl font-semibold sm:text-4xl">Saved Reviews</h1>
      </header>
      <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
        <form onSubmit={submit} className={`space-y-4 ${panel}`}>
          <h2 className="text-xl font-semibold">Submit a draft</h2>
          <label htmlFor="saved-draft" className="block text-sm text-zinc-300">Draft</label>
          <textarea id="saved-draft" required value={article} onChange={(event) => setArticle(event.target.value)}
            className={`min-h-64 resize-y leading-7 ${field}`} />
          {submitError && <p role="alert" className="text-sm text-rose-200">{submitError}</p>}
          <button disabled={submitting || !article.trim()} className={primary}>
            {submitting ? "Submitting…" : "Submit for review"}
          </button>
        </form>
        <section className={panel}>
          <h2 className="text-xl font-semibold">Review history</h2>
          {listError && <p role="alert" className="mt-3 text-sm text-rose-200">{listError}</p>}
          {jobs === null && !listError && <p role="status" className="mt-3 text-zinc-400">Loading reviews…</p>}
          {jobs?.length === 0 && <p className="mt-3 text-zinc-400">No saved reviews yet.</p>}
          {!!jobs?.length && (
            <ul className="mt-3 divide-y divide-white/10">
              {jobs.map((job) => (
                <li key={job.id} className="flex flex-wrap items-center justify-between gap-3 py-3">
                  <div>
                    <Link href={`/reviews/${job.id}`} className={link}>Review {job.id.slice(0, 8)}</Link>
                    <p className="mt-1 text-sm text-zinc-400">Version {job.current_version} · {formattedDate(job.updated_at)}</p>
                  </div>
                  <StatusChip status={job.status} />
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>
    </>
  );
}
