"use client";

import { ArrowLeft } from "lucide-react";
import Link from "next/link";
import { useParams, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";

import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { getPaper, type Paper } from "@/lib/library-api";
import { cn } from "@/lib/utils";

export default function PaperPage() {
  return (
    <Suspense>
      <PaperView />
    </Suspense>
  );
}

/** One paper's abstract as numbered sentences; `?s=N` highlights the quoted sentence. */
function PaperView() {
  const { id } = useParams<{ id: string }>();
  const quoted = useSearchParams().get("s");
  const [paper, setPaper] = useState<Paper | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    getPaper(id, controller.signal)
      .then((result) => {
        if (controller.signal.aborted) return;
        setPaper(result);
        setError("");
      })
      .catch((err: Error) => !controller.signal.aborted && setError(err.message));
    return () => controller.abort();
  }, [id]);

  useEffect(() => {
    if (paper && quoted !== null) document.getElementById(`sentence-${quoted}`)?.scrollIntoView({ block: "center" });
  }, [paper, quoted]);

  const current = paper?.doc_id === id ? paper : null;

  return (
    <main className="mx-auto w-full max-w-3xl px-10 py-10">
      <Button asChild variant="ghost" size="sm" className="-ml-2.5">
        <Link href="/library"><ArrowLeft />Library</Link>
      </Button>
      {error && <p role="alert" className="mt-6 text-sm text-danger">{error}</p>}
      {!current && !error && (
        <div className="mt-6 flex flex-col gap-3" role="status" aria-label="Loading paper">
          <Skeleton className="h-8 w-4/5" />
          <Skeleton className="h-4 w-full" />
          <Skeleton className="h-4 w-full" />
          <Skeleton className="h-4 w-2/3" />
        </div>
      )}
      {current && (
        <article className="mt-6">
          <p className="text-[13px] text-muted-foreground">Paper {current.doc_id} · {current.sentences.length} sentences</p>
          <h1 className="mt-2 font-serif text-[1.75rem] font-semibold leading-tight">{current.title}</h1>
          <ol className="mt-7 flex flex-col gap-1">
            {current.sentences.map((sentence) => {
              const isQuoted = String(sentence.sentence_index) === quoted;
              return (
                <li
                  key={sentence.sentence_index}
                  id={`sentence-${sentence.sentence_index}`}
                  className={cn("flex gap-4 rounded-lg px-3 py-1.5", isQuoted && "bg-running-bg")}
                  aria-current={isQuoted ? "true" : undefined}
                >
                  <span className="w-6 shrink-0 pt-1 text-right font-mono text-xs text-muted-foreground">{sentence.sentence_index}</span>
                  <span className="font-serif text-[17px] leading-relaxed text-article">{sentence.text}</span>
                </li>
              );
            })}
          </ol>
        </article>
      )}
    </main>
  );
}
