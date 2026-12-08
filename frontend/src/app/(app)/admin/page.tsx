"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import {
  apiRequest, fetchWorkspaceSession, WORKSPACE_SESSION_CHANGED, type WorkspaceSession,
} from "@/app/(app)/reviews/reviews-api";
import { EditorAccounts } from "@/components/app-shell/editor-accounts";
import { Button } from "@/components/ui/button";

export default function AdminPage() {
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
    <main className={`mx-auto w-full px-5 py-10 ${session?.admin ? "max-w-7xl" : "max-w-md"}`}>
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
              setError(failure instanceof Error ? failure.message : "Couldn’t sign out.");
            } finally {
              setBusy(false);
            }
          }}>Sign out</Button>
        </div>
      )}
      {session?.admin && <EditorAccounts />}
      {session?.demo && !session.admin && (
        <p>
          Admin access required.{" "}
          <Link className="underline" href="/sign-in?as=admin">Sign in as admin</Link>
        </p>
      )}
    </main>
  );
}
