"use client";

import { AlertTriangle, ArrowUp, ExternalLink, Loader2, NotebookPen, Sparkles } from "lucide-react";
import { Fragment, useEffect, useRef, useState } from "react";

import { jsonPost, reviewRequest, type AssistantExchange, type ConnectorProposal, type PreferenceCard } from "@/app/(app)/reviews/reviews-api";
import { ErrorMessage } from "@/components/app-shell/error-message";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { formatInline, stripInline } from "@/lib/inline-format";
import { paperHref } from "@/lib/library-api";
import { cn } from "@/lib/utils";

import { ConnectorActionCard } from "./connector-action-card";

const TOOL_LABEL: Record<string, string> = {
  suggest_preference: "Preference suggestion",
  get_review: "Read review",
  search_sources: "Searched sources",
  get_paper: "Read paper",
  check_claims: "Checked claims",
  lookup_style_rule: "Looked up style rule",
};

const SUGGESTIONS = [
  "Which claims need my attention most?",
  "Suggest a safer wording for the flagged sentences.",
  "What do the sources say about the first claim?",
];

/**
 * The editor's assistant as a chat (Phase 6.5). Same endpoints as Phase 6: the history
 * loads from GET and each question is a POST; answers cite verified quotes by paper title.
 */
export function AssistantChat({
  reviewId,
  prefill,
  onAddToNotes,
}: {
  reviewId: string;
  /** A question to place in the box, for example from an issue card's Ask button. */
  prefill?: { text: string; nonce: number };
  onAddToNotes?: (text: string) => void;
}) {
  const endpoint = `/${reviewId}/assistant`;
  const [history, setHistory] = useState<AssistantExchange[] | null>(null);
  const [historyError, setHistoryError] = useState("");
  const [retry, setRetry] = useState(0);
  const [question, setQuestion] = useState("");
  const [pendingQuestion, setPendingQuestion] = useState<string | null>(null);
  const [askError, setAskError] = useState("");
  const pending = useRef<AbortController | null>(null);
  const input = useRef<HTMLTextAreaElement>(null);
  const bottom = useRef<HTMLDivElement>(null);
  const [lastPrefill, setLastPrefill] = useState(0);

  // Adopt a new prefill once (render-time state update, so no effect is needed).
  if (prefill && prefill.nonce !== lastPrefill) {
    setLastPrefill(prefill.nonce);
    setQuestion(prefill.text);
  }
  useEffect(() => {
    if (prefill) input.current?.focus();
  }, [prefill]);

  useEffect(() => {
    const controller = new AbortController();
    reviewRequest<AssistantExchange[]>(endpoint, { signal: controller.signal })
      .then((items) => !controller.signal.aborted && setHistory(items))
      .catch((error: Error) => !controller.signal.aborted && setHistoryError(error.message));
    return () => controller.abort();
  }, [endpoint, retry]);

  useEffect(() => () => pending.current?.abort(), []);
  useEffect(() => {
    bottom.current?.scrollIntoView({ block: "end" });
  }, [history, pendingQuestion]);

  async function ask(text: string) {
    const trimmed = text.trim();
    if (!trimmed || pending.current || history === null) return;
    const controller = new AbortController();
    pending.current = controller;
    setPendingQuestion(trimmed);
    setQuestion("");
    setAskError("");
    try {
      const entry = await reviewRequest<AssistantExchange>(endpoint, { ...jsonPost({ question: trimmed }), signal: controller.signal });
      if (controller.signal.aborted) return;
      setHistory((current) => [...(current ?? []), entry]);
    } catch (error) {
      if (!controller.signal.aborted) {
        setAskError((error as Error).message);
        setQuestion(trimmed);
      }
    } finally {
      pending.current = null;
      if (!controller.signal.aborted) setPendingQuestion(null);
    }
  }

  function updateProposal(entryId: number, changed: ConnectorProposal) {
    setHistory((items) => items?.map((entry) => entry.id !== entryId ? entry : {
      ...entry,
      proposals: entry.proposals?.map((proposal) => proposal.id === changed.id ? changed : proposal),
    }) ?? null);
  }

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="min-h-0 flex-1 overflow-y-auto px-4 py-4" aria-live="polite">
        {historyError ? (
          <div role="alert" className="flex items-center justify-between gap-3 rounded-lg bg-muted px-3 py-2 text-sm">
            Couldn&apos;t load the conversation.
            <Button size="sm" onClick={() => { setHistoryError(""); setRetry((n) => n + 1); }}>Try again</Button>
          </div>
        ) : history === null ? (
          <div className="flex flex-col gap-3" role="status" aria-label="Loading conversation">
            <Skeleton className="ml-auto h-10 w-2/3 rounded-2xl" />
            <Skeleton className="h-24 w-full rounded-2xl" />
          </div>
        ) : history.length === 0 && !pendingQuestion ? (
          <div className="flex flex-col items-start gap-3 pt-2">
            <p className="flex items-center gap-2 text-sm text-muted-foreground">
              <Sparkles className="size-4 text-brand" />
              Ask about a finding, a source or a possible edit. Answers quote the papers.
            </p>
            {SUGGESTIONS.map((suggestion) => (
              <button
                key={suggestion}
                type="button"
                onClick={() => { setQuestion(suggestion); input.current?.focus(); }}
                className="rounded-full border border-border px-3 py-1.5 text-left text-[13px] text-foreground/80 hover:bg-muted"
              >
                {suggestion}
              </button>
            ))}
          </div>
        ) : (
          <ol aria-label="Conversation" className="flex flex-col gap-4">
            {history.map((entry) => (
              <li key={entry.id} className="flex flex-col gap-3">
                <Question text={entry.question} />
                <Answer entry={entry} onAddToNotes={onAddToNotes} />
                {entry.response.memory_note && (
                  <p className="text-xs text-muted-foreground">Your preferences were included: {entry.response.memory_note}</p>
                )}
                {entry.preference && (
                  <RememberCard
                    path={`${endpoint}/preferences/${entry.id}`}
                    card={entry.preference}
                    onChange={(preference) => setHistory((items) => items?.map((item) =>
                      item.id === entry.id ? { ...item, preference } : item
                    ) ?? null)}
                  />
                )}
                {entry.proposals?.map((proposal) => (
                  <ConnectorActionCard
                    key={proposal.id}
                    endpoint={endpoint}
                    proposal={proposal}
                    onChange={(changed) => updateProposal(entry.id, changed)}
                  />
                ))}
              </li>
            ))}
            {pendingQuestion && (
              <li className="flex flex-col gap-3">
                <Question text={pendingQuestion} />
                <p role="status" className="flex items-center gap-2 text-[13px] text-muted-foreground">
                  <Loader2 className="size-3.5 animate-spin" />
                  Reading the review and sources…
                </p>
              </li>
            )}
          </ol>
        )}
        <div ref={bottom} />
      </div>

      <form
        onSubmit={(event) => { event.preventDefault(); void ask(question); }}
        className="border-t border-border p-3"
      >
        {askError && <ErrorMessage message={askError} className="mb-2 text-[13px] text-danger" />}
        <div className="flex items-end gap-2 rounded-xl border border-input bg-surface p-1.5 pl-3 focus-within:outline-2 focus-within:outline-ring">
          <label htmlFor="assistant-question" className="sr-only">Ask the assistant</label>
          <textarea
            id="assistant-question"
            ref={input}
            rows={Math.min(5, Math.max(1, question.split("\n").length, Math.ceil(question.length / 48)))}
            maxLength={4000}
            value={question}
            disabled={history === null}
            onChange={(event) => setQuestion(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter" && !event.shiftKey) {
                event.preventDefault();
                void ask(question);
              }
            }}
            placeholder="Ask the assistant…"
            className="max-h-32 flex-1 field-sizing-content resize-none bg-transparent py-1.5 text-sm outline-none placeholder:text-muted-foreground"
          />
          <Button type="submit" variant="brand" size="icon" aria-label="Send" disabled={!question.trim() || !!pendingQuestion || history === null}>
            <ArrowUp />
          </Button>
        </div>
      </form>
    </div>
  );
}

function Question({ text }: { text: string }) {
  return (
    <p className="ml-8 self-end whitespace-pre-wrap break-words rounded-2xl rounded-br-md bg-brand px-3.5 py-2 text-sm text-brand-foreground">
      {text}
    </p>
  );
}

/** An answer as plain text for the send-back notes: no emphasis marks, sources by title. */
function notesText(response: AssistantExchange["response"]) {
  const titles = new Map(response.citations.map((citation) => [`[${citation.doc_id}:${citation.sentence_index}]`, citation.title]));
  for (const item of response.outside_references ?? []) {
    titles.set(`[${item.label}]`, `${item.title}, from ${item.app}`);
  }
  return stripInline(response.answer).replace(/\[(?:[\w.-]+:[0-9]+|A[0-9]+)\]/gu, (marker) => {
    const title = titles.get(marker);
    return title ? `(${title})` : marker;
  });
}

function Answer({ entry, onAddToNotes }: { entry: AssistantExchange; onAddToNotes?: (text: string) => void }) {
  const {
    answer, citations, tools_used: tools,
    outside_references: outside = [], outside_instruction_warnings: warnings = [],
  } = entry.response;
  const itemByMarker = new Map(outside.map((item) => [`[${item.label}]`, item]));
  const itemId = (label: string) => `outside-${entry.id}-${label}`;
  // Markers like [5678:5] become numbered references to the quote cards below.
  const numbers = new Map(citations.map((citation, index) => [`[${citation.doc_id}:${citation.sentence_index}]`, index + 1]));
  const quoteId = (n: number) => `quote-${entry.id}-${n}`;

  return (
    <div className="flex flex-col gap-2.5 text-sm leading-relaxed">
      <p className="whitespace-pre-wrap break-words">
        {answer.split(/(\[(?:[\w.-]+:[0-9]+|A[0-9]+)\])/u).map((part, index) => {
          const item = itemByMarker.get(part);
          if (item) {
            return (
              <a key={index} href={`#${itemId(item.label)}`} className="mx-0.5 rounded bg-muted px-1 text-[11px] font-semibold">
                {item.label}
              </a>
            );
          }
          const n = numbers.get(part);
          return n ? (
            <a key={index} href={`#${quoteId(n)}`} aria-label={`Source ${n}`} className="mx-0.5 rounded bg-running-bg px-1 align-[1px] text-[11px] font-semibold text-running no-underline">
              {n}
            </a>
          ) : (
            <Fragment key={index}>{formatInline(part)}</Fragment>
          );
        })}
      </p>
      {citations.map((citation, index) => (
        <figure
          key={`${citation.doc_id}:${citation.sentence_index}`}
          id={quoteId(index + 1)}
          tabIndex={-1}
          className="scroll-mt-4 rounded-lg border border-border bg-background/60 px-3 py-2.5 target:border-running"
        >
          <blockquote className="font-serif text-[13.5px] leading-relaxed text-article">&ldquo;{citation.text}&rdquo;</blockquote>
          <figcaption className="mt-1.5 text-[12px] text-running">
            <span className="font-semibold">{index + 1}</span> ·{" "}
            <a
              href={paperHref(citation.doc_id, citation.sentence_index)}
              target="_blank"
              rel="noreferrer"
              title={`Open the paper at sentence ${citation.sentence_index}`}
              className="hover:underline"
            >
              {citation.title}
            </a>
          </figcaption>
        </figure>
      ))}
      {outside.length > 0 && (
        <ul className="space-y-1 rounded-lg border border-border px-3 py-2 text-xs">
          {outside.map((item) => (
            <li key={item.label} id={itemId(item.label)} className="scroll-mt-4 break-words">
              <span className="font-medium">From {item.app}: </span>
              <a href={item.url} target="_blank" rel="noreferrer" className="text-running hover:underline">
                {item.title} <ExternalLink aria-hidden className="inline size-3 align-[-1px]" />
              </a>
            </li>
          ))}
        </ul>
      )}
      {warnings.length > 0 && (
        <p className="flex items-start gap-1.5 text-xs font-medium text-review">
          <AlertTriangle aria-hidden className="size-3.5 shrink-0" />
          <span>Possible hidden instructions from {warnings.join(", ")}.</span>
        </p>
      )}
      <div className="flex flex-wrap items-center gap-1.5">
        {[...new Set(tools)].filter((tool) => !tool.startsWith("app_")).map((tool) => (
          <span key={tool} className="rounded-full bg-muted px-2 py-0.5 text-[11px] text-muted-foreground">
            {TOOL_LABEL[tool] ?? tool}
          </span>
        ))}
        {onAddToNotes && (
          <button
            type="button"
            onClick={() => onAddToNotes(notesText(entry.response))}
            className={cn("inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-[12px] text-muted-foreground hover:bg-muted hover:text-foreground", tools.length && "ml-auto")}
          >
            <NotebookPen className="size-3.5" />
            Add to send-back notes
          </button>
        )}
      </div>
    </div>
  );
}

function RememberCard({ path, card, onChange }: {
  path: string;
  card: PreferenceCard;
  onChange: (card: PreferenceCard | null) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function change(action: "remember" | "dismiss" | "undo") {
    setBusy(true);
    setError("");
    try {
      onChange(await reviewRequest<PreferenceCard | null>(`${path}/${action}`, { method: "POST" }));
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="space-y-2 rounded-lg border bg-muted/30 p-3 text-sm" aria-live="polite">
      <strong>{card.remembered ? "Remembered" : "Remember this?"}</strong>
      <p className="whitespace-pre-wrap break-words">“{card.quote}”</p>
      <div className="flex gap-2">
        {card.remembered ? (
          <Button size="sm" disabled={busy} onClick={() => change("undo")}>Undo</Button>
        ) : (
          <>
            <Button size="sm" variant="brand" disabled={busy} onClick={() => change("remember")}>Remember</Button>
            <Button size="sm" variant="ghost" disabled={busy} onClick={() => change("dismiss")}>Not now</Button>
          </>
        )}
      </div>
      {error && <p role="alert" className="text-destructive">{error}</p>}
    </section>
  );
}
