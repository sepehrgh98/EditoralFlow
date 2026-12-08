"use client";

import { useEffect, useState } from "react";

import { apiRequest, jsonPost } from "@/app/(app)/reviews/reviews-api";
import { Button } from "@/components/ui/button";

type Editor = { id: string; email: string; status: "invited" | "active" | "disabled" };

export function EditorAccounts() {
  const [editors, setEditors] = useState<Editor[]>([]);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    apiRequest<Editor[]>("/editor/accounts", { signal: controller.signal })
      .then(setEditors)
      .catch((failure: Error) => {
        if (!controller.signal.aborted) setError(failure.message);
      });
    return () => controller.abort();
  }, []);

  async function update(path: string, body?: object) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await apiRequest(path, body ? jsonPost(body) : { method: "POST" });
      setNotice(body ? "Invitation sent." : "Editor disabled.");
      setEditors(await apiRequest<Editor[]>("/editor/accounts"));
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Couldn’t update editor accounts.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="mt-8 space-y-4">
      <h2 className="text-lg font-semibold">Editor accounts</h2>
      <form className="flex flex-wrap items-end gap-2" onSubmit={(event) => {
        event.preventDefault();
        const email = new FormData(event.currentTarget).get("email");
        void update("/editor/accounts/invite", { email });
      }}>
        <label className="grid gap-2 text-sm">
          Editor email
          <input name="email" type="email" required maxLength={254}
            className="rounded-lg border border-input bg-surface px-3 py-2" />
        </label>
        <Button type="submit" disabled={busy}>Send invitation</Button>
      </form>
      {notice && <p role="status" className="text-sm">{notice}</p>}
      {error && <p role="alert" className="text-sm text-contradicted">{error}</p>}
      <ul className="divide-y divide-border">
        {editors.map((editor) => (
          <li key={editor.id} className="flex items-center justify-between gap-2 py-2">
            <span className="min-w-0 break-words text-sm">
              {editor.email} <span className="text-muted-foreground">· {editor.status}</span>
            </span>
            {editor.status !== "disabled" && (
              <Button type="button" variant="outline" disabled={busy}
                aria-label={`Disable ${editor.email}`}
                onClick={() => void update(`/editor/accounts/${editor.id}/disable`)}>
                Disable
              </Button>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}
