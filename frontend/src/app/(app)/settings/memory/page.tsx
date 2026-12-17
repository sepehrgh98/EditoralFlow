"use client";

import { ArrowLeft, Pause, Play, Trash2 } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { toast } from "sonner";

import { apiRequest, jsonPost } from "@/app/(app)/reviews/reviews-api";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogTitle } from "@/components/ui/dialog";
import { listStyleRules } from "@/lib/library-api";

type Preference = { id: number; last_used_at: string | null };
type Memory = {
  paused: boolean;
  saved: (Preference & { wording: string; review_id: string; saved_at: string })[];
  habits: (Preference & {
    category: string; place: string; active: boolean; dismissed: number; total: number; reviews: number;
  })[];
  overrides: {
    id: number; review_id: string; created_at: string; claim_text: string;
    ai_label: string; label: string; reason: string;
  }[];
};

function date(value: string) {
  return new Date(value).toLocaleDateString(undefined, { dateStyle: "medium" });
}

function usage(item: Preference) {
  return item.last_used_at ? `Last used ${date(item.last_used_at)}` : "No recorded use";
}

function Group({ title, empty, children }: { title: string; empty: string; children: React.ReactNode[] }) {
  return (
    <section className="space-y-3">
      <h2 className="font-semibold">{title} <span className="ml-1 text-muted-foreground">{children.length}</span></h2>
      {children.length ? <ul className="divide-y rounded-xl border bg-surface">{children}</ul>
        : <p className="text-sm text-muted-foreground">{empty}</p>}
    </section>
  );
}

export default function MemoryPage() {
  const [data, setData] = useState<Memory>();
  const [rules, setRules] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    const signal = controller.signal;
    apiRequest<Memory>("/memory", { signal }).then(setData)
      .catch((err: Error) => { if (!signal.aborted) setError(err.message); });
    listStyleRules(signal).then(({ rules }) => setRules(Object.fromEntries(rules.map((rule) => [rule.rule_id, rule.title]))))
      .catch(() => {}); // Rule IDs remain useful when the library is unavailable.
    return () => controller.abort();
  }, []);

  async function change(path: string, message: string, options: RequestInit = { method: "DELETE" }) {
    setBusy(true);
    setError("");
    try {
      await apiRequest("/memory" + path, options);
      setConfirm(false);
      toast.success(message);
      setData(undefined);
      setData(await apiRequest<Memory>("/memory"));
    } catch (err) {
      setConfirm(false);
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  function item(path: string, title: string, evidence: string, review?: string) {
    return (
      <li key={path} className="flex items-start gap-3 p-4">
        <div className="min-w-0 flex-1 space-y-1 break-words text-sm">
          <p className="font-medium">{title}</p>
          <p className="text-muted-foreground">{evidence}</p>
          {review && <Link href={`/reviews/${review}`} className="inline-block underline underline-offset-2">View review</Link>}
        </div>
        <Button size="sm" variant="ghost" disabled={busy} aria-label={`Forget ${title}`}
          onClick={() => change(path, "Memory item forgotten")}>Forget</Button>
      </li>
    );
  }

  return (
    <main className="mx-auto flex w-full max-w-2xl flex-col gap-8 px-5 py-10">
      <header>
        <Link href="/settings" className="mb-4 inline-flex items-center gap-2 text-sm text-muted-foreground"><ArrowLeft size={16} />Settings</Link>
        <h1 className="text-2xl font-semibold tracking-tight">Memory</h1>
        <p className="mt-2 text-sm text-muted-foreground">Only you can manage these preferences. You still make every editorial decision.</p>
      </header>
      {error && <p role="alert" className="text-sm text-danger">{error}</p>}
      {!data && !error && <p role="status">Loading memory…</p>}
      {data && <>
        <section className="flex flex-wrap items-center justify-between gap-4 rounded-xl border bg-surface p-4">
          <div className="min-w-48 flex-1">
            <h2 className="font-semibold">{data.paused ? "Memory is paused" : "Memory is on"}</h2>
            <p className="text-sm text-muted-foreground">{data.paused
              ? "Your saved items are here. New actions won’t teach memory until you resume."
              : "Pause to stop learning and using memory across reviews."}</p>
          </div>
          <Button disabled={busy} onClick={() => change("/pause", data.paused ? "Memory resumed" : "Memory paused",
            jsonPost({ paused: !data.paused }))}>
            {data.paused ? <><Play />Resume memory</> : <><Pause />Pause memory</>}
          </Button>
        </section>
        <Group title="Saved preferences" empty="Choose Remember in the Assistant tab to save a preference.">
          {data.saved.map((s) => item(`/saved/${s.id}`, s.wording, `Saved from chat on ${date(s.saved_at)} · ${usage(s)}`, s.review_id))}
        </Group>
        <Group title="Learned habits" empty="No dismissal patterns yet.">
          {data.habits.map((h) => item(`/preferences/${h.id}`,
            `${rules[h.category] ?? h.category.replaceAll("_", " ")} · ${h.place}`,
            `${h.active ? "Active" : "Inactive"} · Dismissed ${h.dismissed} of ${h.total} times in ${h.reviews} review${h.reviews === 1 ? "" : "s"} · ${usage(h)}`))}
        </Group>
        <Group title="Past overrides" empty="Overrides you make when approving a review will appear here.">
          {data.overrides.map((o) => item(`/overrides/${o.id}`, o.claim_text,
            `${date(o.created_at)} · ${o.ai_label.replaceAll("_", " ")} → ${o.label.replaceAll("_", " ")} · ${o.reason}`, o.review_id))}
        </Group>
        <section className="border-t pt-5">
          <Button variant="danger" disabled={busy} onClick={() => setConfirm(true)}><Trash2 />Delete all memory</Button>
          <Dialog open={confirm} onOpenChange={setConfirm}>
            <DialogContent>
              <DialogTitle>Delete all memory?</DialogTitle>
              <DialogDescription>This permanently removes saved preferences, pending cards, learning history and override reminders. Your reviews, decisions, dismissed findings and chats stay intact.</DialogDescription>
              <DialogFooter>
                <Button disabled={busy} onClick={() => setConfirm(false)}>Cancel</Button>
                <Button variant="danger" disabled={busy} onClick={() => change("", "All memory deleted")}>Delete all memory</Button>
              </DialogFooter>
            </DialogContent>
          </Dialog>
        </section>
      </>}
    </main>
  );
}
