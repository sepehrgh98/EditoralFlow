import { ExternalLink } from "lucide-react";

const API = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
const GUIDE = "https://github.com/sepehrgh98/EditoralFlow/blob/main/documentation/mcp-client-setup.md";

/** Where MCP clients connect, and a pointer to the setup guide (Phase 6, ADR 0031). */
export default function McpPage() {
  return (
    <main className="mx-auto flex w-full max-w-2xl flex-col gap-6 px-10 py-10">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">MCP and integrations</h1>
        <p className="mt-1.5 text-muted-foreground">
          Claude Code, Claude Desktop and other MCP clients can search sources, read papers and check claims with the same tools the assistant uses. They can read, never approve.
        </p>
      </div>
      <div className="rounded-xl border border-border bg-surface p-4">
        <p className="text-sm text-muted-foreground">Streamable HTTP endpoint</p>
        <code className="mt-1 block font-mono text-sm">{API}/mcp</code>
      </div>
      <a href={GUIDE} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1.5 font-medium text-running hover:underline">
        Setup guide <ExternalLink className="size-3.5" />
      </a>
    </main>
  );
}
