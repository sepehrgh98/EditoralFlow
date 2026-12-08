"use client";

import { useState } from "react";

import { apiRequest, jsonPost } from "@/app/(app)/reviews/reviews-api";
import { Button } from "@/components/ui/button";

export default function EditorPasswordPage() {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [changed, setChanged] = useState(false);

  return (
    <main className="mx-auto w-full max-w-md px-5 py-10">
      <h1 className="mb-5 text-2xl font-semibold">Set your editor password</h1>
      {changed ? (
        <p role="status">Your editor password has been saved.</p>
      ) : (
        <form className="space-y-4" onSubmit={async (event) => {
          event.preventDefault();
          const form = event.currentTarget;
          const password = new FormData(form).get("password");
          const token = window.location.hash.slice(1);
          setError("");
          if (!token) {
            setError("Open the password link from your email.");
            return;
          }
          setBusy(true);
          try {
            await apiRequest("/editor/password", jsonPost({ password, token }));
            window.history.replaceState(window.history.state, "", window.location.pathname);
            form.reset();
            setChanged(true);
          } catch (failure) {
            setError(failure instanceof Error ? failure.message : "Couldn’t save your password.");
          } finally {
            setBusy(false);
          }
        }}>
          <label className="grid gap-2 text-sm">
            Password
            <input name="password" type="password" autoComplete="new-password"
              minLength={12} maxLength={1024} required
              className="rounded-lg border border-input bg-surface px-3 py-2" />
          </label>
          <p className="text-sm text-muted-foreground">Use at least 12 characters.</p>
          {error && <p role="alert" className="text-sm text-contradicted">{error}</p>}
          <Button type="submit" disabled={busy}>Save password</Button>
        </form>
      )}
    </main>
  );
}
