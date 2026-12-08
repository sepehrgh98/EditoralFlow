"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { apiRequest, jsonPost } from "@/app/(app)/reviews/reviews-api";
import { Button } from "@/components/ui/button";

import { fullTime } from "@/lib/time";

type Editor = {
  id: string;
  email: string;
  status: "invited" | "active" | "disabled";
  created_at: string;
  last_sign_in: string | null;
  last_active: string | null;
  reviews_submitted: number;
  decisions_made: number;
};

export function EditorAccounts() {
  const [editors, setEditors] = useState<Editor[] | null>(null);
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
      {editors?.length === 0 && <p className="text-sm text-muted-foreground">No editor accounts yet.</p>}
      {!!editors?.length && (
        <div className="overflow-x-auto rounded-lg border border-border">
          <table className="w-full text-left text-sm [&_td]:px-3 [&_td]:py-2 [&_th]:px-3 [&_th]:py-2">
            <thead className="bg-surface text-muted-foreground">
              <tr>
                {["Editor", "Status", "Invited", "Last sign-in", "Last active", "Reviews", "Decisions", "Actions"].map((heading) => (
                  <th key={heading} scope="col" className="whitespace-nowrap">{heading}</th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {editors.map((editor) => (
                <tr key={editor.id}>
                  <th scope="row" className="max-w-64 break-all font-medium">{editor.email}</th>
                  <td className="capitalize">{editor.status}</td>
                  <td>{fullTime(editor.created_at)}</td>
                  <td>{editor.last_sign_in ? fullTime(editor.last_sign_in) : "—"}</td>
                  <td>{editor.last_active ? fullTime(editor.last_active) : "—"}</td>
                  <td>{editor.reviews_submitted}</td>
                  <td>{editor.decisions_made}</td>
                  <td>
                    <div className="flex items-center gap-2">
                      <Link
                        className="underline"
                        href={`/dashboard/audit?actor=${encodeURIComponent(`editor:${editor.id}`)}`}
                        aria-label={`Activity for ${editor.email}`}
                      >
                        Activity
                      </Link>
                      {editor.status !== "disabled" && (
                        <Button type="button" variant="outline" size="sm" disabled={busy}
                          aria-label={`Disable ${editor.email}`}
                          onClick={() => void update(`/editor/accounts/${editor.id}/disable`)}>
                          Disable
                        </Button>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
