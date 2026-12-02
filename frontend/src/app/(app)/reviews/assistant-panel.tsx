"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";

import { jsonPost, reviewRequest, type AssistantExchange } from "./reviews-api";
import { field, link, panel, primary } from "./review-ui";

const toolLabels: Record<string, string> = {
  get_review: "Read review",
  search_sources: "Search sources",
  get_paper: "Read paper",
  check_claims: "Check claims",
  lookup_style_rule: "Look up style rule",
};

export function AssistantPanel({ reviewId, onAddToNotes }: {
  reviewId: string;
  onAddToNotes?: (answer: string) => void;
}) {
  const endpoint = `/${reviewId}/assistant`;
  const [history, setHistory] = useState<AssistantExchange[] | null>(null);
  const [historyError, setHistoryError] = useState("");
  const [retry, setRetry] = useState(0);
  const [question, setQuestion] = useState("");
  const [askError, setAskError] = useState("");
  const [asking, setAsking] = useState(false);
  const pending = useRef<AbortController | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    reviewRequest<AssistantExchange[]>(endpoint, { signal: controller.signal })
      .then((items) => {
        if (!controller.signal.aborted) setHistory(items);
      })
      .catch((error: Error) => {
        if (!controller.signal.aborted) setHistoryError(error.message);
      });
    return () => controller.abort();
  }, [endpoint, retry]);

  useEffect(() => () => pending.current?.abort(), []);

  async function ask(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!question.trim() || pending.current || history === null) return;

    const controller = new AbortController();
    pending.current = controller;
    setAsking(true);
    setAskError("");
    try {
      const entry = await reviewRequest<AssistantExchange>(endpoint, {
        ...jsonPost({ question: question.trim() }),
        signal: controller.signal,
      });
      if (controller.signal.aborted) return;
      setHistory((current) => [...(current ?? []), entry]);
      setQuestion("");
    } catch (error) {
      if (!controller.signal.aborted) setAskError((error as Error).message);
    } finally {
      pending.current = null;
      if (!controller.signal.aborted) setAsking(false);
    }
  }

  return (
    <section aria-labelledby="assistant-heading" className={panel}>
      <h2 id="assistant-heading" className="text-xl font-semibold">Ask the assistant</h2>
      {historyError ? (
        <p role="alert" className="mt-3 text-sm text-rose-200">
          {historyError}{" "}
          <button type="button" className={link} onClick={() => {
            setHistoryError("");
            setRetry((current) => current + 1);
          }}>Retry</button>
        </p>
      ) : history === null ? (
        <p role="status" className="mt-3 text-sm text-zinc-400">Loading conversation…</p>
      ) : history.length === 0 ? (
        <p className="mt-3 text-sm text-zinc-400">Ask about a finding, a cited claim, or a possible edit.</p>
      ) : (
        <ol aria-label="Assistant conversation" className="mt-4 space-y-4">
          {history.map((entry) => (
            <li key={entry.id} className="space-y-3">
              <p className="ml-6 whitespace-pre-wrap break-words rounded-lg bg-sky-300/10 px-4 py-3 text-sm">
                <strong className="mb-1 block text-sky-200">You</strong>
                {entry.question}
              </p>
              <AssistantReply entry={entry} onAddToNotes={onAddToNotes} />
            </li>
          ))}
        </ol>
      )}
      <form onSubmit={ask} className="mt-5 space-y-3 border-t border-white/10 pt-4">
        <label className="block space-y-1 text-sm">
          <span>Question</span>
          <textarea
            className={field}
            rows={2}
            maxLength={4000}
            required
            disabled={asking}
            value={question}
            onChange={(event) => setQuestion(event.target.value)}
          />
        </label>
        {askError && <p role="alert" className="text-sm text-rose-200">{askError}</p>}
        {asking && <p role="status" className="text-sm text-zinc-400">Waiting for the assistant…</p>}
        <button className={primary} disabled={!question.trim() || asking || history === null}>Ask</button>
      </form>
    </section>
  );
}

function AssistantReply({ entry, onAddToNotes }: {
  entry: AssistantExchange;
  onAddToNotes?: (answer: string) => void;
}) {
  const { answer, citations, tools_used: tools } = entry.response;
  const evidence = new Map(
    citations.map((citation, index) => [
      `[${citation.doc_id}:${citation.sentence_index}]`,
      `assistant-quote-${entry.id}-${index}`,
    ]),
  );

  return (
    <div className="space-y-3 rounded-lg border border-white/10 bg-black/10 px-4 py-3 text-sm leading-relaxed">
      <strong className="text-zinc-200">Assistant</strong>
      <p className="whitespace-pre-wrap break-words">
        {answer.split(/(\[[\w.-]+:[0-9]+\])/u).map((part, index) => {
          const target = evidence.get(part);
          return target ? <a key={index} href={`#${target}`} className={link}>{part}</a> : part;
        })}
      </p>
      {citations.length > 0 && (
        <ul aria-label="Verified source quotes" className="space-y-2">
          {citations.map((citation, index) => (
            <li key={`${citation.doc_id}:${citation.sentence_index}`} id={`assistant-quote-${entry.id}-${index}`}
              tabIndex={-1} className="scroll-mt-4 rounded-md border-l-2 border-sky-300/60 bg-sky-300/5 px-3 py-2 target:bg-sky-300/15">
              <p className="font-medium">{citation.title} · [{citation.doc_id}:{citation.sentence_index}]</p>
              <blockquote className="mt-1 break-words text-zinc-300">{citation.text}</blockquote>
            </li>
          ))}
        </ul>
      )}
      {tools.length > 0 && (
        <ul aria-label="Tools used" className="flex flex-wrap gap-1.5">
          {[...new Set(tools)].map((tool) => (
            <li key={tool} className="rounded-full bg-white/10 px-2.5 py-0.5 text-xs text-zinc-300">
              {toolLabels[tool] ?? tool}
            </li>
          ))}
        </ul>
      )}
      {onAddToNotes && (
        <button type="button" onClick={() => onAddToNotes(answer)} className={link}>
          Add to send-back notes
        </button>
      )}
    </div>
  );
}
