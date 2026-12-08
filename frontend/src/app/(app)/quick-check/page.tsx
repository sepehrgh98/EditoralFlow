"use client";

import { Loader2, PenLine, Save, Sparkles, Zap } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";

import { ErrorMessage } from "@/components/app-shell/error-message";
import { ArticleView } from "@/components/review/article-view";
import { IssuesPanel } from "@/components/review/issues-panel";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Textarea } from "@/components/ui/textarea";
import { collectFindings, locate } from "@/lib/findings";
import { SAMPLE_DRAFT } from "@/lib/sample-draft";
import { splitHeadline } from "@/lib/title";

import { apiRequest, jsonPost, reviewRequest, type SavedResults } from "../reviews/reviews-api";

/**
 * Quick check (Phase 6.5): the same instant `POST /review` as the old Quick Review, shown
 * with the review workspace's article view and Issues panel. Nothing is saved unless the
 * editor presses Save as review, which submits the same text as a new saved review.
 */
export default function QuickCheck() {
  const router = useRouter();
  const [draft, setDraft] = useState("");
  // The text that was checked; results always describe this, not later edits.
  const [checked, setChecked] = useState<string | null>(null);
  const [result, setResult] = useState<SavedResults | null>(null);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const [selected, setSelected] = useState<string | null>(null);
  const pending = useRef<AbortController | null>(null);
  const words = draft.trim().split(/\s+/).filter(Boolean).length;

  const findings = useMemo(() => collectFindings(result), [result]);
  const unlocated = useMemo(
    () => new Set(checked ? locate(splitHeadline(checked).body, findings).unlocated.map((finding) => finding.id) : []),
    [checked, findings],
  );

  useEffect(() => () => pending.current?.abort(), []);

  async function check() {
    const text = draft.trim();
    if (!text || pending.current) return;
    const controller = new AbortController();
    pending.current = controller;
    setChecked(text);
    setResult(null);
    setSelected(null);
    setError("");
    try {
      const data = await apiRequest<SavedResults>("/review", { ...jsonPost({ article: text }), signal: controller.signal }, "The check failed.");
      if (!controller.signal.aborted) setResult(data);
    } catch (err) {
      if (controller.signal.aborted) return;
      setError((err as Error).message);
      setChecked(null);
    } finally {
      if (pending.current === controller) pending.current = null;
    }
  }

  function edit() {
    pending.current?.abort();
    pending.current = null;
    setChecked(null);
    setResult(null);
    setSelected(null);
  }

  async function save() {
    if (!checked || saving) return;
    setSaving(true);
    try {
      const job = await reviewRequest<{ id: string }>("", jsonPost({ article: checked }));
      router.push(`/reviews/${job.id}`);
    } catch (err) {
      setError((err as Error).message);
      setSaving(false);
    }
  }

  function select(findingId: string | null) {
    setSelected(findingId);
    if (findingId) document.querySelector(`[data-finding="${CSS.escape(findingId)}"]`)?.scrollIntoView({ block: "center", behavior: "smooth" });
  }

  const running = checked !== null && result === null;

  return (
    <div className="flex h-screen min-h-0 flex-col">
      <header className="flex h-14 shrink-0 items-center gap-3 border-b border-border bg-surface px-5">
        <Zap className="size-4 text-muted-foreground" />
        <span className="font-semibold">Quick check</span>
        <span className="text-sm text-muted-foreground">Instant and not saved</span>
        {checked !== null && (
          <div className="ml-auto flex items-center gap-2">
            <Button variant="ghost" size="sm" onClick={edit}>
              <PenLine />
              Edit draft
            </Button>
            <Button variant="primary" size="sm" disabled={running || saving} onClick={save}>
              <Save />
              {saving ? "Saving…" : "Save as review"}
            </Button>
          </div>
        )}
      </header>

      {checked === null ? (
        <main className="mx-auto w-full max-w-3xl overflow-y-auto px-10 py-10">
          <p className="text-muted-foreground">Check grammar, house style and claims right away. Save it as a review when you want an editor&apos;s decision.</p>
          <form
            className="mt-6 flex flex-col gap-3"
            onSubmit={(event) => {
              event.preventDefault();
              void check();
            }}
          >
            <label htmlFor="quick-draft" className="sr-only">Draft</label>
            <Textarea
              id="quick-draft"
              autoFocus
              value={draft}
              onChange={(event) => setDraft(event.target.value)}
              placeholder="Paste or write the article here…"
              className="min-h-80 resize-y p-4 font-serif text-[17px] leading-relaxed"
            />
            {error && <ErrorMessage message={error} className="text-sm text-danger" />}
            <div className="flex items-center gap-3">
              <span className="text-sm text-muted-foreground">{words} {words === 1 ? "word" : "words"}</span>
              <Button type="button" variant="ghost" size="sm" className="ml-auto" onClick={() => setDraft(SAMPLE_DRAFT)}>
                <Sparkles />
                Try a sample draft
              </Button>
              <Button variant="primary" disabled={!draft.trim()}>Check</Button>
            </div>
          </form>
        </main>
      ) : (
        <div className="flex min-h-0 flex-1">
          <div className="min-w-0 flex-1 overflow-y-auto px-10 py-12" onClick={() => setSelected(null)}>
            {error && <ErrorMessage message={error} className="mx-auto mb-6 max-w-[40rem] text-sm text-danger" />}
            <ArticleView
              text={checked}
              findings={findings}
              selected={selected}
              onSelect={select}
              note={
                running ? (
                  <span role="status" className="inline-flex items-center gap-1.5 text-running">
                    <Loader2 className="size-3.5 animate-spin" />
                    Checking claims, grammar and house style…
                  </span>
                ) : (
                  "Quick check · not saved"
                )
              }
            />
          </div>
          <aside className="flex w-[26rem] shrink-0 flex-col overflow-y-auto border-l border-border bg-surface">
            <h2 className="border-b border-border px-5 py-3.5 text-sm font-semibold">Issues</h2>
            {running ? (
              <div className="flex flex-col gap-3 px-5 py-5" aria-hidden>
                <Skeleton className="h-4 w-3/4" />
                <Skeleton className="h-4 w-full" />
                <Skeleton className="h-4 w-2/3" />
              </div>
            ) : (
              <IssuesPanel
                results={result}
                findings={findings}
                unlocated={unlocated}
                selected={selected}
                onSelect={select}
                overrides={{}}
              />
            )}
          </aside>
        </div>
      )}
    </div>
  );
}
