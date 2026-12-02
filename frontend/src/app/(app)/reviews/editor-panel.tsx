"use client";

import { useEffect, useImperativeHandle, useRef, useState, type FormEvent, type Ref } from "react";

import { useEditorName } from "@/lib/editor-name";

import { actionLabels, field, panel, primary } from "./review-ui";
import {
  jsonPost,
  reviewRequest,
  type Action,
  type DecisionRecord,
  type DecisionRequest,
  type Override,
} from "./reviews-api";

export type EditorPanelHandle = {
  appendRevisionNotes: (answer: string) => void;
};

export function EditorPanel({ ref, id, version, overrides, onDecision, onConflict }: {
  ref?: Ref<EditorPanelHandle>;
  id: string;
  version: number;
  /** Verdict overrides made on the issue cards (Phase 6.5); sent with an approval. */
  overrides: Override[];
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
  const valid = editor.trim() && (action === "approve"
    ? overrides.every(({ reason }) => reason.trim())
    : notes.trim());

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

          {action === "approve" && overrides.length > 0 && (
            <p className="text-sm text-zinc-300">
              {overrides.length} verdict {overrides.length === 1 ? "override" : "overrides"} from the issue cards will be saved.
            </p>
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
