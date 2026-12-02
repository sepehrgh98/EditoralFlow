"use client";

import { useEffect, useImperativeHandle, useRef, useState, type FormEvent, type Ref } from "react";

import { useEditorName } from "@/lib/editor-name";

import { actionLabels, field, panel, primary, verdictLabels } from "./review-ui";
import {
  jsonPost,
  reviewRequest,
  type Action,
  type ClaimResult,
  type DecisionRecord,
  type DecisionRequest,
  type Override,
  type Verdict,
} from "./reviews-api";

export type EditorPanelHandle = {
  appendRevisionNotes: (answer: string) => void;
};

export function EditorPanel({ ref, id, version, claims, onDecision, onConflict }: {
  ref?: Ref<EditorPanelHandle>;
  id: string;
  version: number;
  claims: ClaimResult[];
  onDecision: (action: Action) => void;
  onConflict: () => void;
}) {
  const [action, setAction] = useState<Action>("approve");
  // Pre-filled from Settings; the form still lets the editor change it for this decision.
  const savedName = useEditorName();
  const [editorDraft, setEditor] = useState<string | null>(null);
  const editor = editorDraft ?? savedName;
  const [revisionNotes, setRevisionNotes] = useState("");
  const [rejectionReason, setRejectionReason] = useState("");
  const [focusRequest, setFocusRequest] = useState(0);
  const revisionField = useRef<HTMLTextAreaElement>(null);
  const [draftOverrides, setDraftOverrides] = useState<
    Record<string, { label: Verdict | ""; reason: string }>
  >({});
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  useImperativeHandle(ref, () => ({
    appendRevisionNotes(answer: string) {
      if (saving || version >= 4) return;
      setRevisionNotes((current) => current.trim() ? `${current.trimEnd()}

${answer}` : answer);
      setAction("send_back");
      setFocusRequest((current) => current + 1);
    },
  }), [saving, version]);

  useEffect(() => {
    if (focusRequest > 0) revisionField.current?.focus();
  }, [focusRequest]);

  const notes = action === "reject" ? rejectionReason : revisionNotes;
  const overrides = claims.flatMap(({ claim }): Override[] => {
    const override = draftOverrides[claim.id];
    return override?.label ? [{ claim_id: claim.id, label: override.label, reason: override.reason }] : [];
  });
  const valid = editor.trim() && (action === "approve"
    ? overrides.every(({ reason }) => reason.trim())
    : notes.trim());

  function editOverride(claimId: string, update: Partial<{ label: Verdict | ""; reason: string }>) {
    setDraftOverrides((current) => ({
      ...current,
      [claimId]: { ...(current[claimId] ?? { label: "", reason: "" }), ...update },
    }));
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!valid || saving) return;
    setSaving(true);
    setError("");
    const editor_name = editor.trim();
    let decision: DecisionRequest;
    if (action === "approve") {
      decision = { action, editor_name, overrides };
    } else if (action === "reject") {
      decision = { action, editor_name, reason: notes.trim() };
    } else {
      decision = { action, editor_name, notes: notes.trim() };
    }

    try {
      await reviewRequest<DecisionRecord>(`/${id}/decision`, jsonPost(decision));
      onDecision(action);
    } catch (error) {
      setError((error as Error).message);
      setSaving(false);
      onConflict();
    }
  }

  return (
    <section className={panel}>
      <h2 className="text-xl font-semibold">Editor decision</h2>
      <form onSubmit={submit} className="mt-4">
        <fieldset disabled={saving} className="min-w-0 space-y-4">
          <label className="block space-y-1 text-sm">
            <span>Editor name</span>
            <input required autoComplete="name" value={editor} onChange={(event) => setEditor(event.target.value)}
              className={field} />
          </label>
          <label className="block space-y-1 text-sm">
            <span>Decision</span>
            <select className={field} value={action} onChange={(event) => {
              setAction(event.target.value as Action);
            }}>
              {(Object.keys(actionLabels) as Action[]).map((value) => (
                <option key={value} value={value} disabled={value === "send_back" && version >= 4}>
                  {actionLabels[value]}
                </option>
              ))}
            </select>
          </label>
          {version >= 4 && <p className="text-sm text-zinc-400">Three revision rounds completed.</p>}

          {action === "approve" && claims.length > 0 && (
            <details className="rounded-md border border-white/10 p-3">
              <summary className="cursor-pointer text-sm font-medium">Override claim verdicts</summary>
              <div className="mt-3 space-y-4">
                {claims.map(({ claim, verdict }) => (
                  <fieldset key={claim.id} className="min-w-0 space-y-2 border-t border-white/10 pt-3">
                    <legend className="text-sm text-zinc-200">{claim.text}</legend>
                    <label className="block space-y-1 text-sm">
                      <span>Verdict for {claim.id}</span>
                      <select className={field} value={draftOverrides[claim.id]?.label ?? ""}
                        onChange={(event) => editOverride(claim.id, { label: event.target.value as Verdict | "" })}>
                        <option value="">Keep AI verdict ({verdictLabels[verdict.label]})</option>
                        {(Object.keys(verdictLabels) as Verdict[]).map((label) => (
                          <option key={label} value={label}>{verdictLabels[label]}</option>
                        ))}
                      </select>
                    </label>
                    {draftOverrides[claim.id]?.label && (
                      <label className="block space-y-1 text-sm">
                        <span>Reason for {claim.id}</span>
                        <textarea required className={field} value={draftOverrides[claim.id].reason}
                          onChange={(event) => editOverride(claim.id, { reason: event.target.value })} />
                      </label>
                    )}
                  </fieldset>
                ))}
              </div>
            </details>
          )}
          {action !== "approve" && (
            <label className="block space-y-1 text-sm">
              <span>{action === "reject" ? "Rejection reason" : "Revision notes"}</span>
              <textarea
                ref={action === "send_back" ? revisionField : undefined}
                required
                className={field}
                rows={4}
                value={notes}
                onChange={(event) => {
                  const setNotes = action === "reject" ? setRejectionReason : setRevisionNotes;
                  setNotes(event.target.value);
                }}
              />
            </label>
          )}
          {error && <p role="alert" className="text-sm text-rose-200">{error}</p>}
          <button className={primary} disabled={!valid || saving}>
            {saving ? "Saving…" : actionLabels[action]}
          </button>
        </fieldset>
      </form>
    </section>
  );
}
