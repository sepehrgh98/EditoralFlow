"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import {
  apiRequest, fetchWorkspaceSession, jsonPost, WORKSPACE_SESSION_CHANGED, type WorkspaceSession,
} from "@/app/(app)/reviews/reviews-api";
import { EditorAccounts } from "@/components/app-shell/editor-accounts";
import { Button } from "@/components/ui/button";

export default function AdminPage() {
  const router = useRouter();
  const [session, setSession] = useState<WorkspaceSession>();
  const [error, setError] = useState<string>();
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    fetchWorkspaceSession()
      .then((value) => {
        if (!controller.signal.aborted) setSession(value);
      })
      .catch((failure: Error) => {
        if (!controller.signal.aborted) setError(failure.message);
      });
    return () => controller.abort();
  }, []);

  return (
    <main className="mx-auto w-full max-w-md px-5 py-10">
      <h1 className="mb-5 text-2xl font-semibold">Admin</h1>
      {error && <p role="alert" className="mb-4 text-sm text-contradicted">{error}</p>}
      {session?.demo === false && <p>Admin login is available in demo mode.</p>}
      {session?.admin && (
        <div className="flex items-center gap-4">
          <Link className="underline" href="/dashboard">Open dashboard</Link>
          <Button type="button" variant="outline" disabled={busy} onClick={async () => {
            setBusy(true);
            setError(undefined);
            try {
              await apiRequest("/workspace/admin", { method: "DELETE" });
              setSession({ demo: true, admin: false });
              window.dispatchEvent(new Event(WORKSPACE_SESSION_CHANGED));
            } catch (failure) {
              setError(failure instanceof Error ? failure.message : "Couldn’t log out.");
            } finally {
              setBusy(false);
            }
          }}>Log out</Button>
        </div>
      )}
      {session?.admin && <EditorAccounts />}
      {session?.demo && !session.admin && (
        <form className="space-y-4" onSubmit={async (event) => {
          event.preventDefault();
          const form = event.currentTarget;
          const password = new FormData(form).get("password");
          setError(undefined);
          setBusy(true);
          try {
            await apiRequest("/workspace/admin", jsonPost({ password }));
            form.reset();
            setSession({ demo: true, admin: true });
            window.dispatchEvent(new Event(WORKSPACE_SESSION_CHANGED));
            router.replace("/dashboard");
          } catch (failure) {
            setError(failure instanceof Error ? failure.message : "Couldn’t log in.");
          } finally {
            setBusy(false);
          }
        }}>
          <label className="grid gap-2 text-sm">
            Password
            <input className="rounded-lg border border-input bg-surface px-3 py-2" name="password"
              type="password" autoComplete="current-password" required />
          </label>
          <Button type="submit" disabled={busy}>Log in</Button>
        </form>
      )}
    </main>
  );
}
