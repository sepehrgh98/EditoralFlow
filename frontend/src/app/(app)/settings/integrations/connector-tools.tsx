"use client";

import { AlertTriangle, ChevronRight, Search } from "lucide-react";
import { type ReactNode, useState } from "react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import type { ConnectorTool } from "@/lib/connectors-api";
import { cn } from "@/lib/utils";

/** "get_latest_release" becomes "Get latest release". The original name stays in the details. */
function toolTitle(remoteName: string, prefix = "") {
  const name = prefix && remoteName.startsWith(prefix) ? remoteName.slice(prefix.length) : remoteName;
  const words = name.replace(/([a-z0-9])([A-Z])/gu, "$1 $2").replace(/[_\-.]+/gu, " ").trim().toLowerCase();
  return words ? words[0].toUpperCase() + words.slice(1) : remoteName;
}

/**
 * A connection's tools: those that need attention and those that are on first, the rest
 * behind "Add more tools". Groups follow the app's own read-only label, so turning on a
 * lookup tool is also the editor's confirmation that it only reads (ADR 0045).
 */
export function ConnectorTools({
  tools,
  namePrefix,
  busy,
  onChange,
}: {
  tools: ConnectorTool[];
  namePrefix?: string;
  busy: boolean;
  onChange: (tool: ConnectorTool, confirmReadOnly: boolean, enabled: boolean) => void;
}) {
  const [moreOpen, setMoreOpen] = useState(false);
  const [search, setSearch] = useState("");

  const needsAttention = (tool: ConnectorTool) => tool.needs_review || tool.instruction_warning;
  const attention = tools.filter(needsAttention);
  const on = tools.filter((tool) => tool.enabled && !needsAttention(tool));
  const off = tools.filter((tool) => !tool.enabled && !needsAttention(tool));
  const query = search.trim().toLowerCase();
  const found = off.filter((tool) =>
    `${tool.remote_name} ${toolTitle(tool.remote_name, namePrefix)} ${tool.description}`.toLowerCase().includes(query));
  const lookups = found.filter((tool) => tool.read_only_hint);
  const changes = found.filter((tool) => !tool.read_only_hint);

  const rows = (items: ConnectorTool[]) => items.map((tool) => (
    <ToolRow key={tool.name} tool={tool} title={toolTitle(tool.remote_name, namePrefix)} busy={busy} onChange={onChange} />
  ));

  return (
    <>
      {attention.length > 0 && <ToolGroup title="Needs your attention">{rows(attention)}</ToolGroup>}
      {on.length > 0 && <ToolGroup title="On">{rows(on)}</ToolGroup>}
      {!tools.some((tool) => tool.enabled) && (
        <p className="border-t border-border px-4 py-3 text-sm text-muted-foreground">
          No tools are on. The assistant can’t use this app until you turn one on.
        </p>
      )}
      {off.length > 0 && (
        <div className="border-t border-border">
          <button
            type="button"
            aria-expanded={moreOpen}
            onClick={() => setMoreOpen((open) => !open)}
            className="flex w-full items-center gap-1.5 px-4 py-3 text-left text-sm font-medium hover:bg-muted/60"
          >
            <ChevronRight aria-hidden className={cn("size-4 text-muted-foreground transition-transform", moreOpen && "rotate-90")} />
            Add more tools ({off.length})
          </button>
          {moreOpen && (
            <>
              {off.length > 8 && (
                <div className="relative mx-4 mb-3">
                  <Search aria-hidden className="pointer-events-none absolute left-3 top-2.5 size-4 text-muted-foreground" />
                  <Input
                    type="search"
                    aria-label="Search tools"
                    placeholder="Search tools…"
                    value={search}
                    onChange={(event) => setSearch(event.target.value)}
                    className="pl-9"
                  />
                </div>
              )}
              {found.length === 0 && (
                <p role="status" className="px-4 pb-4 text-sm text-muted-foreground">No tools match your search.</p>
              )}
              {lookups.length > 0 && (
                <ToolGroup title="Looks things up" note="The app says these only read. Turning one on confirms it.">
                  {rows(lookups)}
                </ToolGroup>
              )}
              {changes.length > 0 && (
                <ToolGroup title="Can make changes" note="The assistant can only suggest these. Nothing happens until you click Run.">
                  {rows(changes)}
                </ToolGroup>
              )}
            </>
          )}
        </div>
      )}
    </>
  );
}

function ToolGroup({ title, note, children }: { title: string; note?: string; children: ReactNode }) {
  return (
    <section aria-label={title} className="border-t border-border pb-1.5">
      <h4 className="px-4 pt-3 text-xs font-semibold text-muted-foreground">{title}</h4>
      {note && <p className="px-4 pt-0.5 text-xs text-muted-foreground">{note}</p>}
      <ul>{children}</ul>
    </section>
  );
}

function ToolRow({
  tool,
  title,
  busy,
  onChange,
}: {
  tool: ConnectorTool;
  title: string;
  busy: boolean;
  onChange: (tool: ConnectorTool, confirmReadOnly: boolean, enabled: boolean) => void;
}) {
  return (
    <li className="flex items-start gap-3 px-4 py-2.5">
      <div className="min-w-0 flex-1">
        <details className="group">
          <summary className="cursor-pointer list-none rounded [&::-webkit-details-marker]:hidden">
            <span className="block break-words text-sm font-medium group-hover:underline">{title}</span>
            {tool.description && (
              <span className="block truncate text-[13px] text-muted-foreground group-open:hidden">{tool.description}</span>
            )}
          </summary>
          <div className="mt-1 space-y-2 text-[13px] text-muted-foreground">
            {tool.description && <p className="whitespace-pre-wrap break-words">{tool.description}</p>}
            <p>Original name: <code className="break-all">{tool.remote_name}</code></p>
            <p>What the assistant can send:</p>
            <pre className="max-h-44 overflow-auto rounded bg-muted p-2 text-xs">{JSON.stringify(tool.input_schema, null, 2)}</pre>
          </div>
        </details>
        {tool.enabled && tool.access === "write" && (
          <p className="mt-0.5 text-xs text-muted-foreground">Suggestions only. Nothing happens until you click Run.</p>
        )}
        {tool.instruction_warning && (
          <p className="mt-1 flex items-center gap-1.5 text-xs font-medium text-review">
            <AlertTriangle aria-hidden className="size-3.5 shrink-0" /> The description may contain hidden instructions.
          </p>
        )}
        {tool.needs_review && (
          <div className="mt-1 flex flex-wrap items-center gap-x-2 text-xs font-medium text-review">
            <AlertTriangle aria-hidden className="size-3.5 shrink-0" />
            This tool changed, so it was turned off. Check it before turning it on again.
            <Button size="sm" variant="ghost" disabled={busy} aria-label={`Keep ${title} off`} onClick={() => onChange(tool, false, false)}>
              Keep off
            </Button>
          </div>
        )}
      </div>
      <button
        type="button"
        role="switch"
        aria-checked={tool.enabled}
        aria-label={title}
        disabled={busy}
        onClick={() => onChange(tool, tool.enabled ? tool.access === "read" : tool.read_only_hint, !tool.enabled)}
        className={cn(
          "relative mt-0.5 h-5 w-9 shrink-0 rounded-full border border-input transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring disabled:opacity-50",
          tool.enabled ? "bg-primary" : "bg-muted",
        )}
      >
        <span aria-hidden className={cn(
          "absolute left-0.5 top-0.5 size-3.5 rounded-full border border-border bg-background transition-transform",
          tool.enabled && "translate-x-4",
        )} />
      </button>
    </li>
  );
}
