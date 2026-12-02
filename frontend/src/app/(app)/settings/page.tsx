"use client";

import { BarChart3, ChevronRight, Plug } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";

import { ThemeSwitcher } from "@/components/theme-switcher";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { setEditorName, useEditorName } from "@/lib/editor-name";

export default function SettingsPage() {
  const saved = useEditorName();
  const [draft, setDraft] = useState<string | null>(null);
  const name = draft ?? saved;

  return (
    <main className="mx-auto flex w-full max-w-2xl flex-col gap-10 px-10 py-10">
      <h1 className="text-2xl font-semibold tracking-tight">Settings</h1>

      <Section title="Your name" hint="Recorded with every editorial decision you make.">
        <form
          className="flex gap-2"
          onSubmit={(event) => {
            event.preventDefault();
            setEditorName(name);
            setDraft(null);
            toast.success("Name saved");
          }}
        >
          <label htmlFor="editor-name" className="sr-only">Your name</label>
          <Input id="editor-name" autoComplete="name" value={name} onChange={(e) => setDraft(e.target.value)} className="max-w-xs" />
          <Button disabled={!name.trim() || name.trim() === saved}>Save</Button>
        </form>
      </Section>

      <Section title="Appearance">
        <ThemeSwitcher />
      </Section>

      <Section title="Developer" hint="Tools for measuring and connecting EditoralFlow.">
        <div className="divide-y divide-border overflow-hidden rounded-xl border border-border bg-surface">
          <DevLink href="/settings/evaluation" icon={<BarChart3 />} title="Evaluation" text="Run the benchmark suites and compare results." />
          <DevLink href="/settings/integrations" icon={<Plug />} title="Integrations" text="Use EditoralFlow's tools from Claude and other MCP clients." />
        </div>
      </Section>
    </main>
  );
}

function Section({ title, hint, children }: { title: string; hint?: string; children: React.ReactNode }) {
  return (
    <section className="flex flex-col gap-3">
      <div>
        <h2 className="font-semibold">{title}</h2>
        {hint && <p className="text-sm text-muted-foreground">{hint}</p>}
      </div>
      {children}
    </section>
  );
}

function DevLink({ href, icon, title, text }: { href: string; icon: React.ReactNode; title: string; text: string }) {
  return (
    <Link href={href} className="flex items-center gap-3 px-4 py-3.5 hover:bg-muted [&_svg]:size-4">
      <span className="text-muted-foreground">{icon}</span>
      <span className="flex-1">
        <span className="block font-medium">{title}</span>
        <span className="block text-sm text-muted-foreground">{text}</span>
      </span>
      <ChevronRight className="text-muted-foreground" />
    </Link>
  );
}
