"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import {
  apiRequest, fetchWorkspaceSession, jsonPost, WORKSPACE_SESSION_CHANGED, type WorkspaceSession,
} from "@/app/(app)/reviews/reviews-api";
import { Button } from "@/components/ui/button";

const inputClass = "rounded-lg border border-input bg-surface px-3 py-2";

/** Editor sign-in, sign-out and password reset requests (ADR 0043). */
export default function EditorSignInPage() {
  const router = useRouter();
  const [session, setSession] = useState<WorkspaceSession>();
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [resetting, setResetting] = useState(false);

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

  const changed = (value: WorkspaceSession) => {
    setSession(value);
    window.dispatchEvent(new Event(WORKSPACE_SESSION_CHANGED));
  };

  const run = async (action: () => Promise<void>, failure: string) => {
    setError("");
    setNotice("");
    setBusy(true);
    try {
      await action();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : failure);
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="mx-auto w-full max-w-md px-5 py-10">
      <h1 className="mb-5 text-2xl font-semibold">Editor sign in</h1>
      {error && <p role="alert" className="mb-4 text-sm text-contradicted">{error}</p>}
      {notice && <p role="status" className="mb-4 text-sm">{notice}</p>}
      {session?.demo === false && <p>Editor accounts are available in demo mode.</p>}

      {session?.demo && session.editorEmail && (
        <div className="space-y-4">
          <p>Signed in as <span className="font-semibold">{session.editorEmail}</span>.</p>
          <div className="flex items-center gap-4">
            <Link className="underline" href="/my-dashboard">Open My Dashboard</Link>
            <Button type="button" variant="outline" disabled={busy} onClick={() => run(async () => {
              await apiRequest("/editor/session", { method: "DELETE" });
              changed({ demo: true, admin: false, editorEmail: null });
            }, "Couldn’t sign out.")}>Sign out</Button>
          </div>
        </div>
      )}

      {session?.demo && !session.editorEmail && !resetting && (
        <form className="space-y-4" onSubmit={(event) => {
          event.preventDefault();
          const form = event.currentTarget;
          const data = new FormData(form);
          void run(async () => {
            await apiRequest("/editor/login", jsonPost({ email: data.get("email"), password: data.get("password") }));
            form.reset();
            changed({ demo: true, admin: false, editorEmail: String(data.get("email")) });
            router.replace("/my-dashboard");
          }, "Couldn’t sign in.");
        }}>
          {session.admin && (
            <p className="text-sm text-muted-foreground">Signing in as an editor ends the admin session in this browser.</p>
          )}
          <label className="grid gap-2 text-sm">
            Email
            <input className={inputClass} name="email" type="email" autoComplete="username" required />
          </label>
          <label className="grid gap-2 text-sm">
            Password
            <input className={inputClass} name="password" type="password" autoComplete="current-password" required />
          </label>
          <div className="flex items-center gap-4">
            <Button type="submit" disabled={busy}>Sign in</Button>
            <button type="button" className="text-sm underline" onClick={() => {
              setError("");
              setNotice("");
              setResetting(true);
            }}>Forgot password?</button>
          </div>
        </form>
      )}

      {session?.demo && !session.editorEmail && resetting && (
        <form className="space-y-4" onSubmit={(event) => {
          event.preventDefault();
          const email = new FormData(event.currentTarget).get("email");
          void run(async () => {
            await apiRequest("/editor/password/reset", jsonPost({ email }));
            setResetting(false);
            setNotice("If that email has an editor account, we’ve sent a password link.");
          }, "Couldn’t request a password link.");
        }}>
          <label className="grid gap-2 text-sm">
            Email
            <input className={inputClass} name="email" type="email" autoComplete="username" required />
          </label>
          <div className="flex items-center gap-4">
            <Button type="submit" disabled={busy}>Send password link</Button>
            <button type="button" className="text-sm underline" onClick={() => setResetting(false)}>Back to sign in</button>
          </div>
        </form>
      )}
    </main>
  );
}
