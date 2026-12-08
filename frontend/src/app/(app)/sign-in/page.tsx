"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import {
  apiRequest, fetchWorkspaceSession, jsonPost, WORKSPACE_SESSION_CHANGED, type WorkspaceSession,
} from "@/app/(app)/reviews/reviews-api";
import { Button } from "@/components/ui/button";

const inputClass = "rounded-lg border border-input bg-surface px-3 py-2";
const SIGNED_OUT: WorkspaceSession = { demo: true, admin: false, editorEmail: null };

type Mode = "editor" | "reset" | "admin";

/** One sign-in page for editors (ADR 0043) and the administrator. */
export default function SignInPage() {
  const router = useRouter();
  const [session, setSession] = useState<WorkspaceSession>();
  const [mode, setMode] = useState<Mode>("editor");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    fetchWorkspaceSession()
      .then((value) => {
        if (controller.signal.aborted) return;
        setSession(value);
        if (new URLSearchParams(window.location.search).get("as") === "admin") setMode("admin");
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

  const switchTo = (next: Mode) => {
    setError("");
    setNotice("");
    setMode(next);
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

  const signedIn = session?.demo && (session.admin || session.editorEmail);
  const signOut = (path: string) => run(async () => {
    await apiRequest(path, { method: "DELETE" });
    changed(SIGNED_OUT);
    setMode("editor");
  }, "Couldn’t sign out.");

  return (
    <main className="mx-auto w-full max-w-md px-5 py-10">
      <h1 className="mb-5 text-2xl font-semibold">
        {signedIn ? "Account" : mode === "admin" ? "Admin sign in" : mode === "reset" ? "Reset your password" : "Sign in"}
      </h1>
      {error && <p role="alert" className="mb-4 text-sm text-contradicted">{error}</p>}
      {notice && <p role="status" className="mb-4 text-sm">{notice}</p>}
      {session?.demo === false && <p>Sign-in is available in demo mode.</p>}

      {session?.demo && session.admin && (
        <div className="space-y-4">
          <p>Signed in as the <span className="font-semibold">admin</span>.</p>
          <div className="flex items-center gap-4">
            <Link className="underline" href="/dashboard">Open dashboard</Link>
            <Link className="underline" href="/admin">Editor accounts</Link>
            <Button type="button" variant="outline" disabled={busy} onClick={() => signOut("/workspace/admin")}>Sign out</Button>
          </div>
        </div>
      )}

      {session?.demo && !session.admin && session.editorEmail && (
        <div className="space-y-4">
          <p>Signed in as <span className="font-semibold">{session.editorEmail}</span>.</p>
          <div className="flex items-center gap-4">
            <Link className="underline" href="/my-dashboard">Open My Dashboard</Link>
            <Button type="button" variant="outline" disabled={busy} onClick={() => signOut("/editor/session")}>Sign out</Button>
          </div>
        </div>
      )}

      {session?.demo && !signedIn && mode === "editor" && (
        <form className="space-y-4" onSubmit={(event) => {
          event.preventDefault();
          const form = event.currentTarget;
          const data = new FormData(form);
          void run(async () => {
            await apiRequest("/editor/login", jsonPost({ email: data.get("email"), password: data.get("password") }));
            form.reset();
            changed({ ...SIGNED_OUT, editorEmail: String(data.get("email")) });
            router.replace("/my-dashboard");
          }, "Couldn’t sign in.");
        }}>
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
            <button type="button" className="text-sm underline" onClick={() => switchTo("reset")}>Forgot password?</button>
          </div>
          <p className="border-t border-border pt-4 text-sm text-muted-foreground">
            Administrator?{" "}
            <button type="button" className="underline" onClick={() => switchTo("admin")}>Sign in as admin</button>
          </p>
        </form>
      )}

      {session?.demo && !signedIn && mode === "reset" && (
        <form className="space-y-4" onSubmit={(event) => {
          event.preventDefault();
          const email = new FormData(event.currentTarget).get("email");
          void run(async () => {
            await apiRequest("/editor/password/reset", jsonPost({ email }));
            setMode("editor");
            setNotice("If that email has an editor account, we’ve sent a password link.");
          }, "Couldn’t request a password link.");
        }}>
          <label className="grid gap-2 text-sm">
            Email
            <input className={inputClass} name="email" type="email" autoComplete="username" required />
          </label>
          <div className="flex items-center gap-4">
            <Button type="submit" disabled={busy}>Send password link</Button>
            <button type="button" className="text-sm underline" onClick={() => switchTo("editor")}>Back to sign in</button>
          </div>
        </form>
      )}

      {session?.demo && !signedIn && mode === "admin" && (
        <form className="space-y-4" onSubmit={(event) => {
          event.preventDefault();
          const form = event.currentTarget;
          const password = new FormData(form).get("password");
          void run(async () => {
            await apiRequest("/workspace/admin", jsonPost({ password }));
            form.reset();
            changed({ ...SIGNED_OUT, admin: true });
            router.replace("/dashboard");
          }, "Couldn’t sign in.");
        }}>
          <label className="grid gap-2 text-sm">
            Admin password
            <input className={inputClass} name="password" type="password" autoComplete="current-password" required />
          </label>
          <div className="flex items-center gap-4">
            <Button type="submit" disabled={busy}>Sign in</Button>
            <button type="button" className="text-sm underline" onClick={() => switchTo("editor")}>Editor sign in</button>
          </div>
        </form>
      )}
    </main>
  );
}
