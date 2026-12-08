"use client";

import { AlertTriangle } from "lucide-react";
import { useEffect, useState } from "react";

import {
  ApiRequestError, jsonPost, reviewRequest, type AssistantExchange, type ConnectorProposal,
} from "@/app/(app)/reviews/reviews-api";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";

const statusLabel = {
  pending: "Waiting for your approval",
  running: "Run started. Check the app if the outcome is unavailable.",
  succeeded: "Ran successfully",
  unconfirmed: "Outcome unconfirmed. Check the connected app before trying again.",
  dismissed: "Dismissed. Not run.",
  expired: "Expired. Not run.",
} satisfies Record<ConnectorProposal["status"], string>;

export function ConnectorActionCard({
  endpoint, proposal, onChange,
}: {
  endpoint: string;
  proposal: ConnectorProposal;
  onChange: (proposal: ConnectorProposal) => void;
}) {
  const [draft, setDraft] = useState<string | null>(null);
  const [pending, setPending] = useState<"edit" | "run" | "dismiss" | null>(null);
  const [expiredToken, setExpiredToken] = useState<string | null>(null);
  const [error, setError] = useState("");
  const { token, expires_at } = proposal;
  const path = `${endpoint}/proposals/${proposal.id}`;

  useEffect(() => {
    if (!token) return;
    const timer = setTimeout(() => setExpiredToken(token), Math.max(0, Date.parse(expires_at) - Date.now()));
    return () => clearTimeout(timer);
  }, [expires_at, token]);

  const status = proposal.status === "pending" && token && token === expiredToken
    ? "expired" : proposal.status;
  const canAct = status === "pending" && !!token;

  async function action(kind: "edit" | "run" | "dismiss") {
    if (!token || !canAct || pending) return;
    setError("");
    setPending(kind);
    try {
      const next = kind === "edit"
        ? await reviewRequest<ConnectorProposal>(path, {
          ...jsonPost({ token, arguments_json: draft }),
          method: "PATCH",
        })
        : await reviewRequest<ConnectorProposal>(`${path}/${kind}`, jsonPost({ token }));
      onChange(next);
      setDraft(null);
    } catch (error) {
      setError(error instanceof Error ? error.message : "The request failed.");
      if (!(error instanceof ApiRequestError && error.status === 422)) {
        try {
          const history = await reviewRequest<AssistantExchange[]>(endpoint);
          const latest = history.flatMap((entry) => entry.proposals ?? [])
            .find((candidate) => candidate.id === proposal.id);
          if (latest) {
            onChange(latest);
            if (latest.token !== token) setDraft(null);
          }
        } catch {
          // Keep the original error visible if history is also unavailable.
        }
      }
    } finally {
      setPending(null);
    }
  }

  return (
    <section className="min-w-0 space-y-3 rounded-lg border border-border bg-surface p-3" aria-label="Proposed action">
      <div className="space-y-1">
        <h4 className="break-words text-sm font-semibold">
          <span className="font-mono">{proposal.tool}</span> · {proposal.app}
        </h4>
        <p className="text-xs text-muted-foreground" role="status">
          {pending === "run" ? "Running…" : statusLabel[status]}
        </p>
      </div>
      {proposal.leak_warning && (
        <p className="flex items-start gap-1.5 rounded-md bg-review-bg p-2 text-xs text-review">
          <AlertTriangle aria-hidden className="size-3.5 shrink-0" />
          <span>This action may send text from your draft or a connected app to an outside address.</span>
        </p>
      )}
      {draft !== null && canAct ? (
        <div className="space-y-1">
          <label htmlFor={`action-arguments-${proposal.id}`} className="text-xs font-medium">Arguments (JSON)</label>
          <Textarea
            id={`action-arguments-${proposal.id}`}
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            maxLength={65_536}
            rows={8}
            spellCheck={false}
            disabled={pending !== null}
            className="font-mono text-xs"
          />
        </div>
      ) : (
        <pre className="whitespace-pre-wrap rounded-md bg-muted p-2 text-xs [overflow-wrap:anywhere]" aria-label="Arguments">
          {proposal.arguments_json}
        </pre>
      )}
      {error && <p role="alert" className="text-xs text-danger">{error}</p>}
      {canAct && (
        <div className="flex flex-wrap gap-2">
          {draft !== null ? (
            <>
              <Button type="button" variant="primary" size="sm" disabled={pending !== null} onClick={() => void action("edit")}>
                Save edit
              </Button>
              <Button type="button" variant="ghost" size="sm" disabled={pending !== null} onClick={() => { setDraft(null); setError(""); }}>
                Cancel edit
              </Button>
            </>
          ) : (
            <>
              <Button type="button" variant="primary" size="sm" disabled={pending !== null} onClick={() => void action("run")}>Run</Button>
              <Button type="button" variant="ghost" size="sm" disabled={pending !== null} onClick={() => { setDraft(proposal.arguments_json); setError(""); }}>Edit</Button>
              <Button type="button" variant="ghost" size="sm" disabled={pending !== null} onClick={() => void action("dismiss")}>Dismiss</Button>
            </>
          )}
        </div>
      )}
    </section>
  );
}
