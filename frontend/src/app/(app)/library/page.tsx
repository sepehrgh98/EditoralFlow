"use client";

import { BookOpen, ChevronRight, Ruler, Search } from "lucide-react";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { listStyleRules, paperHref, searchSources, type SourceMatch, type StyleRule } from "@/lib/library-api";

/** The paper library and the house style guide, read through the shared tools (ADR 0035). */
export default function Library() {
  return (
    <main className="mx-auto w-full max-w-3xl px-10 py-10">
      <h1 className="text-2xl font-semibold tracking-tight">Library</h1>
      <p className="mt-1.5 text-muted-foreground">The papers claims are checked against, and the house style rules.</p>
      <Tabs defaultValue="sources" className="mt-6">
        <TabsList className="px-0">
          <TabsTrigger value="sources">Sources</TabsTrigger>
          <TabsTrigger value="style">House style guide</TabsTrigger>
        </TabsList>
        <TabsContent value="sources" className="pt-6">
          <Sources />
        </TabsContent>
        <TabsContent value="style" className="pt-6">
          <StyleGuide />
        </TabsContent>
      </Tabs>
    </main>
  );
}

function Sources() {
  const [query, setQuery] = useState("");
  const [matches, setMatches] = useState<SourceMatch[] | null>(null);
  const [searched, setSearched] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const pending = useRef<AbortController | null>(null);

  useEffect(() => () => pending.current?.abort(), []);

  async function search() {
    const text = query.trim();
    if (!text) return;
    pending.current?.abort();
    const controller = new AbortController();
    pending.current = controller;
    setLoading(true);
    setError("");
    try {
      const result = await searchSources(text, controller.signal);
      if (controller.signal.aborted) return;
      setMatches(result.matches);
      setSearched(text);
    } catch (err) {
      if (!controller.signal.aborted) setError((err as Error).message);
    } finally {
      if (!controller.signal.aborted) setLoading(false);
    }
  }

  return (
    <div className="flex flex-col gap-5">
      <form
        role="search"
        className="flex gap-2"
        onSubmit={(event) => {
          event.preventDefault();
          void search();
        }}
      >
        <div className="relative flex-1">
          <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
          <label htmlFor="source-query" className="sr-only">Search sources</label>
          <Input
            id="source-query"
            type="search"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="A topic or a claim, for example vitamin D and birth weight"
            className="pl-9"
            maxLength={500}
          />
        </div>
        <Button variant="brand" disabled={!query.trim() || loading}>Search</Button>
      </form>

      {error && <p role="alert" className="text-sm text-danger">{error}</p>}

      {loading && (
        <div className="divide-y divide-border rounded-xl border border-border bg-surface" role="status" aria-label="Searching">
          {[0, 1, 2].map((index) => (
            <div key={index} className="px-5 py-4"><Skeleton className="h-4 w-4/5" /></div>
          ))}
        </div>
      )}

      {!loading && matches === null && !error && (
        <Empty icon={<BookOpen />} title="Search the paper library" text="Every fact-check quote comes from these papers." />
      )}

      {!loading && matches?.length === 0 && <Empty icon={<Search />} title="No papers found" text="Try different words." />}

      {!loading && matches && matches.length > 0 && (
        <div>
          <p className="mb-2 text-sm text-muted-foreground" aria-live="polite">
            {matches.length} {matches.length === 1 ? "paper" : "papers"} for &ldquo;{searched}&rdquo;
          </p>
          <ol className="divide-y divide-border overflow-hidden rounded-xl border border-border bg-surface">
            {matches.map((match) => (
              <li key={match.doc_id}>
                <Link href={paperHref(match.doc_id)} className="flex items-center gap-3 px-5 py-3.5 hover:bg-muted">
                  <span className="flex-1 font-serif text-[15.5px] leading-snug">{match.title}</span>
                  <ChevronRight className="size-4 shrink-0 text-muted-foreground" />
                </Link>
              </li>
            ))}
          </ol>
        </div>
      )}
    </div>
  );
}

function StyleGuide() {
  const [rules, setRules] = useState<StyleRule[] | null>(null);
  const [filter, setFilter] = useState("");
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    listStyleRules(controller.signal)
      .then((result) => !controller.signal.aborted && setRules(result.rules))
      .catch((err: Error) => !controller.signal.aborted && setError(err.message));
    return () => controller.abort();
  }, [retry]);

  const words = filter.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const shown = rules?.filter((rule) => {
    const haystack = `${rule.rule_id} ${rule.title} ${rule.text}`.toLowerCase();
    return words.every((word) => haystack.includes(word));
  });

  if (error) {
    return (
      <div role="alert" className="flex items-center justify-between rounded-xl border border-border bg-surface px-5 py-4">
        <span className="text-sm">{error}</span>
        <Button size="sm" onClick={() => { setError(""); setRetry((n) => n + 1); }}>Try again</Button>
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-5">
      <div className="relative">
        <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
        <label htmlFor="rule-filter" className="sr-only">Filter style rules</label>
        <Input
          id="rule-filter"
          type="search"
          value={filter}
          onChange={(event) => setFilter(event.target.value)}
          placeholder="Filter by rule ID or topic"
          className="pl-9"
        />
      </div>
      {shown === undefined ? (
        <div className="flex flex-col gap-3" role="status" aria-label="Loading style guide">
          {[0, 1, 2].map((index) => <Skeleton key={index} className="h-14 w-full" />)}
        </div>
      ) : shown.length === 0 ? (
        <Empty icon={<Ruler />} title="No matching rules" text="Try a different word." />
      ) : (
        <ol className="divide-y divide-border overflow-hidden rounded-xl border border-border bg-surface">
          {shown.map((rule) => (
            <li key={rule.rule_id} id={rule.rule_id} className="px-5 py-4">
              <p className="flex items-baseline gap-2.5">
                <span className="font-mono text-xs text-style">{rule.rule_id}</span>
                <span className="font-medium">{rule.title}</span>
              </p>
              <p className="mt-1 text-sm leading-relaxed text-muted-foreground">{rule.text}</p>
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}

function Empty({ icon, title, text }: { icon: React.ReactNode; title: string; text: string }) {
  return (
    <div className="flex flex-col items-center gap-2 rounded-xl border border-dashed border-border py-14 text-center [&>svg]:size-6 [&>svg]:text-muted-foreground">
      {icon}
      <p className="mt-1 font-medium">{title}</p>
      <p className="text-sm text-muted-foreground">{text}</p>
    </div>
  );
}
