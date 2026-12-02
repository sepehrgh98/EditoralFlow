"use client";

import { ArrowLeft, Check, Copy, ExternalLink, RefreshCw } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";

import { API } from "../../reviews/reviews-api";

const GUIDE = "https://github.com/sepehrgh98/EditoralFlow/blob/main/documentation/mcp-client-setup.md";
const ENDPOINT = `${API}/mcp`;
const CLAUDE_CODE = `claude mcp add --transport http editoralflow ${ENDPOINT}`;

type McpTool = { name: string; description?: string; annotations?: { readOnlyHint?: boolean } };
type ServerState = { status: "checking" } | { status: "down"; error: string } | { status: "up"; tools: McpTool[] };

/**
 * Integrations (Phase 6.5). EditoralFlow's own MCP server (Phase 6, ADR 0031), with its live
 * status and tools read by a plain `tools/list` call; the server is stateless, so no session
 * is needed. Connected apps (EditoralFlow as an MCP client) are a later phase.
 */
export default function Integrations() {
  const [server, setServer] = useState<ServerState>({ status: "checking" });
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    fetch(ENDPOINT, {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/json, text/event-stream" },
      body: JSON.stringify({ jsonrpc: "2.0", id: 1, method: "tools/list" }),
      signal: controller.signal,
      cache: "no-store",
    })
      .then(async (response) => {
        const data = await response.json();
        if (!response.ok || !Array.isArray(data?.result?.tools)) throw new Error(data?.error?.message ?? "The server did not list its tools.");
        if (!controller.signal.aborted) setServer({ status: "up", tools: data.result.tools });
      })
      .catch((err: Error) => {
        if (!controller.signal.aborted) setServer({ status: "down", error: err.message === "Failed to fetch" ? "The backend is not reachable." : err.message });
      });
    return () => controller.abort();
  }, [retry]);

  const writable = server.status === "up" && server.tools.some((tool) => !tool.annotations?.readOnlyHint);

  return (
    <main className="mx-auto flex w-full max-w-2xl flex-col gap-10 px-10 py-10">
      <div>
        <Button asChild variant="ghost" size="sm" className="-ml-2.5">
          <Link href="/settings"><ArrowLeft />Settings</Link>
        </Button>
        <h1 className="mt-3 text-2xl font-semibold tracking-tight">Integrations</h1>
      </div>

      <section className="flex flex-col gap-3">
        <div>
          <h2 className="font-semibold">Use EditoralFlow from other apps</h2>
          <p className="text-sm text-muted-foreground">Claude and other MCP clients can use the same tools as the assistant.</p>
        </div>

        <div className="overflow-hidden rounded-xl border border-border bg-surface">
          <div className="flex items-center gap-3 px-4 py-3.5" role="status" aria-live="polite">
            <span
              aria-hidden
              className={cn(
                "size-2 rounded-full",
                server.status === "up" ? "bg-supported" : server.status === "down" ? "bg-contradicted" : "bg-muted-foreground",
              )}
            />
            <span className="font-medium">
              {server.status === "up" ? "MCP server running" : server.status === "down" ? "MCP server not reachable" : "Checking the MCP server…"}
            </span>
            {server.status === "up" && (
              <Badge className="ml-auto" title={writable ? "Clients can also use write tools." : "Clients can read, never approve or change a review."}>
                {writable ? "Read and write" : "Read only"}
              </Badge>
            )}
            {server.status === "down" && (
              <Button variant="ghost" size="sm" className="ml-auto" onClick={() => { setServer({ status: "checking" }); setRetry((n) => n + 1); }}>
                <RefreshCw />
                Retry
              </Button>
            )}
          </div>
          <div className="flex items-center gap-2 border-t border-border px-4 py-3">
            <code className="flex-1 truncate font-mono text-[13px]">{ENDPOINT}</code>
            <CopyButton text={ENDPOINT} label="Copy the MCP URL" />
          </div>
          {server.status === "down" && <p className="border-t border-border px-4 py-3 text-sm text-muted-foreground">{server.error}</p>}
          {server.status === "checking" && (
            <div className="flex flex-col gap-2.5 border-t border-border px-4 py-4" aria-hidden>
              <Skeleton className="h-4 w-2/3" />
              <Skeleton className="h-4 w-1/2" />
            </div>
          )}
          {server.status === "up" && (
            <ul className="divide-y divide-border border-t border-border">
              {server.tools.map((tool) => (
                <li key={tool.name} className="flex items-baseline gap-3 px-4 py-2.5">
                  <code className="w-40 shrink-0 font-mono text-[13px]">{tool.name}</code>
                  <span className="flex-1 text-sm text-muted-foreground">{tool.description}</span>
                  {!tool.annotations?.readOnlyHint && <Badge>Write</Badge>}
                </li>
              ))}
            </ul>
          )}
        </div>

        <div className="mt-2 flex flex-col gap-2">
          <p className="text-sm font-medium">Claude Code</p>
          <div className="flex items-center gap-2 rounded-lg bg-muted px-3 py-2.5">
            <code className="flex-1 overflow-x-auto whitespace-nowrap font-mono text-[12.5px]">{CLAUDE_CODE}</code>
            <CopyButton text={CLAUDE_CODE} label="Copy the Claude Code command" />
          </div>
          <p className="text-sm text-muted-foreground">
            Claude Desktop starts its own local server from a config file.{" "}
            <a href={GUIDE} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 font-medium text-running hover:underline">
              Setup guide <ExternalLink className="size-3.5" />
            </a>
          </p>
        </div>
      </section>

      <section className="flex flex-col gap-3">
        <div>
          <h2 className="font-semibold">Connected apps</h2>
          <p className="text-sm text-muted-foreground">Apps the assistant can use, such as email.</p>
        </div>
        <p className="rounded-xl border border-dashed border-border px-4 py-5 text-center text-sm text-muted-foreground">No apps connected yet.</p>
      </section>
    </main>
  );
}

function CopyButton({ text, label }: { text: string; label: string }) {
  const [copied, setCopied] = useState(false);
  useEffect(() => {
    if (!copied) return;
    const timer = setTimeout(() => setCopied(false), 1500);
    return () => clearTimeout(timer);
  }, [copied]);
  return (
    <Button
      variant="ghost"
      size="icon"
      aria-label={copied ? "Copied" : label}
      onClick={() => navigator.clipboard.writeText(text).then(() => setCopied(true), () => undefined)}
    >
      {copied ? <Check /> : <Copy />}
    </Button>
  );
}
