"use client";

import { Sparkles } from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState, type FormEvent } from "react";

import { ErrorMessage } from "@/components/app-shell/error-message";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { SAMPLE_DRAFT } from "@/lib/sample-draft";

import { jsonPost, reviewRequest } from "../reviews-api";

export default function NewReviewPage() {
  return (
    <Suspense>
      <NewReview />
    </Suspense>
  );
}

/** Submit a draft as a saved review (same request as before). `?sample=1` starts with the sample. */
function NewReview() {
  const router = useRouter();
  const sample = useSearchParams().has("sample");
  const [article, setArticle] = useState(sample ? SAMPLE_DRAFT : "");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const words = article.trim().split(/\s+/).filter(Boolean).length;

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!article.trim() || submitting) return;
    setSubmitting(true);
    setError("");
    try {
      const job = await reviewRequest<{ id: string }>("", jsonPost({ article }));
      router.push(`/reviews/${job.id}`);
    } catch (err) {
      setError((err as Error).message);
      setSubmitting(false);
    }
  }

  return (
    <main className="mx-auto w-full max-w-3xl px-10 py-10">
      <h1 className="text-2xl font-semibold tracking-tight">New review</h1>
      <p className="mt-1.5 text-muted-foreground">Paste a draft. Its claims, grammar and house style are checked.</p>
      <form onSubmit={submit} className="mt-6 flex flex-col gap-3">
        <label htmlFor="draft" className="sr-only">Draft</label>
        <Textarea
          id="draft"
          autoFocus
          required
          value={article}
          onChange={(event) => setArticle(event.target.value)}
          placeholder="Paste or write the article here…"
          className="min-h-80 resize-y p-4 font-serif text-[17px] leading-relaxed"
        />
        {error && <ErrorMessage message={error} className="text-sm text-danger" />}
        <div className="flex items-center gap-3">
          <span className="text-sm text-muted-foreground">{words} {words === 1 ? "word" : "words"}</span>
          <Button type="button" variant="ghost" size="sm" className="ml-auto" onClick={() => setArticle(SAMPLE_DRAFT)}>
            <Sparkles />
            Try a sample draft
          </Button>
          <Button variant="primary" disabled={submitting || !article.trim()}>
            {submitting ? "Submitting…" : "Submit for review"}
          </Button>
        </div>
      </form>
    </main>
  );
}
