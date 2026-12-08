"use client";

import { Check, CornerUpLeft, X } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { jsonPost, reviewRequest, type Action, type DecisionRecord, type DecisionRequest, type Override } from "@/app/(app)/reviews/reviews-api";
import { VERDICT_LABEL } from "@/components/review/issues-panel";
import { Button } from "@/components/ui/button";
import { Dialog, DialogClose, DialogContent, DialogDescription, DialogFooter, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from "@/components/ui/tooltip";
import { setEditorName, useEditorName } from "@/lib/editor-name";

/** Send back is offered for versions 1 to 3 (three revision rounds, as the API enforces). */
export const MAX_SEND_BACK_VERSION = 3;

const DONE: Record<Action, string> = {
  approve: "Approved",
  send_back: "Sent back for revision",
  reject: "Rejected",
};

/**
 * Reject, Send back and Approve in the review top bar (Phase 6.5). Each opens a dialog
 * and sends the same decision request as before; only the editor can decide (ADR 0030).
 */
export function DecisionBar({
  reviewId,
  editorEmail,
  canRevise = true,
  version,
  openCount,
  overrides,
  claimText,
  notes,
  onNotesChange,
  dialog,
  onDialogChange,
  onDecided,
  onConflict,
}: {
  reviewId: string;
  editorEmail?: string | null;
  canRevise?: boolean;
  version: number;
  /** Contradicted or needs-review claims the editor has not overridden. */
  openCount: number;
  overrides: Override[];
  claimText: (claimId: string) => string;
  notes: string;
  onNotesChange: (notes: string) => void;
  dialog: Action | null;
  onDialogChange: (action: Action | null) => void;
  onDecided: (action: Action) => void;
  onConflict: () => void;
}) {
  const canSendBack = version <= MAX_SEND_BACK_VERSION;
  return (
    <TooltipProvider>
      <div className="ml-auto flex items-center gap-2">
        <Button variant="ghost" size="sm" onClick={() => onDialogChange("reject")}>Reject</Button>
        {canRevise && (canSendBack ? (
          <Button size="sm" onClick={() => onDialogChange("send_back")}>
            Send back
            {notes.trim() && <span aria-label="notes added" className="size-1.5 rounded-full bg-running" />}
          </Button>
        ) : (
          <Tooltip>
            <TooltipTrigger asChild>
              <span tabIndex={0}><Button size="sm" disabled>Send back</Button></span>
            </TooltipTrigger>
            <TooltipContent>Three revision rounds completed</TooltipContent>
          </Tooltip>
        ))}
        <Button variant="primary" size="sm" onClick={() => onDialogChange("approve")}>
          Approve
          {openCount > 0 && (
            <span className="rounded-full bg-primary-foreground px-1.5 text-[11.5px] font-semibold text-primary">{openCount} open</span>
          )}
        </Button>
      </div>

      <Dialog open={dialog !== null} onOpenChange={(open) => !open && onDialogChange(null)}>
        {dialog && (
          <DecisionDialog
            key={dialog}
            action={dialog}
            reviewId={reviewId}
            editorEmail={editorEmail}
            version={version}
            openCount={openCount}
            overrides={overrides}
            claimText={claimText}
            notes={notes}
            onNotesChange={onNotesChange}
            onDone={(action) => {
              onDialogChange(null);
              toast.success(DONE[action]);
              onDecided(action);
            }}
            onConflict={onConflict}
          />
        )}
      </Dialog>
    </TooltipProvider>
  );
}

function DecisionDialog({
  action,
  reviewId,
  editorEmail,
  version,
  openCount,
  overrides,
  claimText,
  notes,
  onNotesChange,
  onDone,
  onConflict,
}: {
  action: Action;
  reviewId: string;
  editorEmail?: string | null;
  version: number;
  openCount: number;
  overrides: Override[];
  claimText: (claimId: string) => string;
  notes: string;
  onNotesChange: (notes: string) => void;
  onDone: (action: Action) => void;
  onConflict: () => void;
}) {
  const savedName = useEditorName();
  const [name, setName] = useState("");
  const [reason, setReason] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const editor = (editorEmail || savedName || name).trim();
  const text = action === "reject" ? reason : notes;
  const valid = !!editor && (action === "approve" || !!text.trim());

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (!valid || saving) return;
    setSaving(true);
    setError("");
    if (!editorEmail && !savedName) setEditorName(editor);
    const decision: DecisionRequest =
      action === "approve"
        ? { action, editor_name: editor, overrides }
        : action === "reject"
          ? { action, editor_name: editor, reason: reason.trim() }
          : { action, editor_name: editor, notes: notes.trim() };
    try {
      await reviewRequest<DecisionRecord>(`/${reviewId}/decision`, jsonPost(decision));
      if (action === "send_back") onNotesChange("");
      onDone(action);
    } catch (err) {
      setError((err as Error).message);
      setSaving(false);
      onConflict();
    }
  }

  return (
    <DialogContent>
      <form onSubmit={submit}>
        <DialogTitle>
          {action === "approve" ? `Approve version ${version}?` : action === "reject" ? "Reject this article?" : "Send back for revision"}
        </DialogTitle>
        <DialogDescription>
          {action === "approve"
            ? openCount > 0
              ? `${openCount} flagged ${openCount === 1 ? "claim isn\u2019t" : "claims aren\u2019t"} resolved yet. You can approve anyway.`
              : "Every flagged claim is resolved."
            : action === "reject"
              ? "The review closes and the draft is not revised."
              : "The AI rewrites only the flagged sentences, then the review comes back to you."}
        </DialogDescription>

        <div className="mt-5 flex flex-col gap-3">
          {action === "approve" && overrides.length > 0 && (
            <div>
              <p className="mb-1.5 text-[13px] font-medium">Your overrides</p>
              <ul className="flex flex-col gap-1.5 text-[13px]">
                {overrides.map((override) => (
                  <li key={override.claim_id} className="rounded-lg bg-muted px-3 py-2">
                    <span className="line-clamp-1">{claimText(override.claim_id)}</span>
                    <span className="text-muted-foreground">
                      {VERDICT_LABEL[override.label]} · {override.reason}
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          )}
          {action === "send_back" && (
            <>
              <label htmlFor="send-back-notes" className="text-[13px] font-medium">Notes for the revision</label>
              <Textarea
                id="send-back-notes"
                autoFocus
                rows={6}
                value={notes}
                onChange={(event) => onNotesChange(event.target.value)}
                placeholder="What should change? Issues you added from the panel appear here."
              />
            </>
          )}
          {action === "reject" && (
            <>
              <label htmlFor="reject-reason" className="text-[13px] font-medium">Reason</label>
              <Textarea id="reject-reason" autoFocus rows={4} value={reason} onChange={(event) => setReason(event.target.value)} />
            </>
          )}
          {!editorEmail && !savedName && (
            <>
              <label htmlFor="decision-name" className="text-[13px] font-medium">Your name</label>
              <Input id="decision-name" autoComplete="name" value={name} onChange={(event) => setName(event.target.value)} />
              <p className="text-xs text-muted-foreground">Saved for next time. You can change it in Settings.</p>
            </>
          )}
          {(editorEmail || savedName) && <p className="text-xs text-muted-foreground">Recorded as {editorEmail || savedName}.</p>}
          {error && <p role="alert" className="text-sm text-danger">{error}</p>}
        </div>

        <DialogFooter>
          <DialogClose asChild>
            <Button type="button" variant="ghost">Cancel</Button>
          </DialogClose>
          <Button variant={action === "approve" ? "primary" : action === "reject" ? "danger" : "brand"} disabled={!valid || saving}>
            {action === "approve" ? <Check /> : action === "reject" ? <X /> : <CornerUpLeft />}
            {saving ? "Saving…" : action === "approve" ? "Approve" : action === "reject" ? "Reject" : "Send back"}
          </Button>
        </DialogFooter>
      </form>
    </DialogContent>
  );
}
