"use client";

import { AlertTriangle, ExternalLink, Plus, RefreshCw } from "lucide-react";
import { type FormEvent, useEffect, useRef, useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { cn } from "@/lib/utils";

import { ApiRequestError, apiRequest, fetchWorkspaceSession, jsonPost } from "../../reviews/reviews-api";

type Connection = {
  id: string;
  endpoint: string;
  connected: boolean;
};

type ConnectorTool = {
  name: string;
  remote_name: string;
  description: string;
  input_schema: Record<string, unknown>;
  fingerprint: string;
  read_only_hint: boolean;
  access: "read" | "write";
  enabled: boolean;
  needs_review: boolean;
  instruction_warning: boolean;
};

type SignIn = {
  id: string;
  authorization_url: string;
  deadline: number;
};

const SIGN_IN_MS = 5 * 60_000;
const accessGroups = [
  { access: "read", title: "Read only" },
  { access: "write", title: "Changes something" },
] as const;

function errorMessage(error: unknown) {
  return error instanceof Error ? error.message : "Something went wrong.";
}

function connectionTitle(endpoint: string) {
  try {
    return new URL(endpoint).host;
  } catch {
    return endpoint;
  }
}

function listConnections(signal?: AbortSignal) {
  return apiRequest<Connection[]>("/connectors", { signal }, "Couldn’t load connected apps.");
}

export function ConnectedApps() {
  const [connections, setConnections] = useState<Connection[] | null>(null);
  const [reload, setReload] = useState(0);
  const [formOpen, setFormOpen] = useState(false);
  const [endpoint, setEndpoint] = useState("");
  const [starting, setStarting] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [signIn, setSignIn] = useState<SignIn | null>(null);
  const [error, setError] = useState("");
  const [blocked, setBlocked] = useState("");
  const popup = useRef<Window | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    async function load() {
      try {
        const session = await fetchWorkspaceSession();
        if (controller.signal.aborted) return;
        if (session.demo) {
          setBlocked("Connecting apps is currently available in local mode.");
          return;
        }
        const apps = await listConnections(controller.signal);
        if (!controller.signal.aborted) setConnections(apps);
      } catch (error) {
        if (!controller.signal.aborted) setError(errorMessage(error));
      }
    }
    void load();
    return () => controller.abort();
  }, [reload]);

  useEffect(() => {
    if (!signIn || cancelling) return;
    const { id, deadline } = signIn;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;

    function finish(message?: string) {
      popup.current?.close();
      popup.current = null;
      setSignIn(null);
      if (message) setError(message);
    }

    async function poll() {
      try {
        const apps = await listConnections(controller.signal);
        if (controller.signal.aborted) return;
        const app = apps.find((app) => app.id === id);
        if (app?.connected) {
          setConnections(apps);
          setFormOpen(false);
          setEndpoint("");
          finish();
          return;
        }
        if (!app) {
          finish("Sign-in was cancelled or expired. Try connecting again.");
          return;
        }
      } catch {
        if (controller.signal.aborted) return;
      }
      if (Date.now() >= deadline) {
        finish("Sign-in expired. Try connecting again.");
        setReload((value) => value + 1);
        return;
      }
      timer = setTimeout(poll, 1000);
    }

    timer = setTimeout(poll, 1000);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [signIn, cancelling]);

  async function start(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setStarting(true);
    const signInWindow = window.open("about:blank", "_blank", "popup,width=560,height=700");
    if (signInWindow) {
      signInWindow.opener = null;
      signInWindow.document.title = "Connect app";
      signInWindow.document.body.textContent = "Preparing sign-in…";
    }
    popup.current = signInWindow;
    try {
      const flow = await apiRequest<Omit<SignIn, "deadline">>(
        "/connectors",
        jsonPost({ endpoint: endpoint.trim() }),
        "Couldn’t start sign-in.",
      );
      setSignIn({ ...flow, deadline: Date.now() + SIGN_IN_MS });
      if (signInWindow && !signInWindow.closed) signInWindow.location.replace(flow.authorization_url);
    } catch (error) {
      signInWindow?.close();
      popup.current = null;
      setError(errorMessage(error));
    } finally {
      setStarting(false);
    }
  }

  async function cancelSignIn() {
    if (!signIn) return;
    setCancelling(true);
    setError("");
    try {
      await apiRequest<void>(`/connectors/${signIn.id}`, { method: "DELETE" });
    } catch (error) {
      if (!(error instanceof ApiRequestError && error.status === 404)) {
        setError(errorMessage(error));
        return;
      }
    } finally {
      setCancelling(false);
    }
    popup.current?.close();
    popup.current = null;
    setSignIn(null);
    setConnections((apps) => apps?.filter(({ id }) => id !== signIn.id) ?? null);
  }

  return (
    <section className="flex flex-col gap-3" aria-labelledby="connected-apps-title">
      <div className="flex items-center justify-between gap-3">
        <h2 className="font-semibold" id="connected-apps-title">Connected apps</h2>
        {connections && !formOpen && (
          <Button size="sm" onClick={() => { setError(""); setFormOpen(true); }}>
            <Plus /> Add app
          </Button>
        )}
      </div>
      {blocked && <p className="text-sm text-muted-foreground">{blocked}</p>}
      {!connections && !blocked && !error && (
        <p className="text-sm text-muted-foreground" role="status">Loading connected apps…</p>
      )}
      {error && (
        <div className="flex items-center justify-between gap-3 text-sm">
          <p role="alert" className="text-danger">{error}</p>
          {!connections && (
            <Button size="sm" variant="ghost" onClick={() => { setError(""); setReload((value) => value + 1); }}>
              Retry
            </Button>
          )}
        </div>
      )}
      {formOpen && (
        <form onSubmit={start} className="space-y-3 rounded-xl border border-border bg-surface p-4">
          <label className="block text-sm font-medium" htmlFor="connector-endpoint">MCP server URL</label>
          <Input
            id="connector-endpoint"
            type="url"
            value={endpoint}
            onChange={(event) => setEndpoint(event.target.value)}
            placeholder="https://example.com/mcp"
            required
            maxLength={2048}
            disabled={starting || !!signIn}
          />
          {signIn ? (
            <div className="flex flex-wrap items-center gap-2">
              <span className="mr-auto text-sm text-muted-foreground" role="status">Waiting for sign-in…</span>
              <Button asChild size="sm" variant="ghost">
                <a href={signIn.authorization_url} target="_blank" rel="noopener noreferrer">
                  Open sign-in <ExternalLink />
                </a>
              </Button>
              <Button type="button" size="sm" disabled={cancelling} onClick={cancelSignIn}>Cancel sign-in</Button>
            </div>
          ) : (
            <div className="flex justify-end gap-2">
              <Button type="button" size="sm" variant="ghost" disabled={starting} onClick={() => { setFormOpen(false); setError(""); }}>
                Cancel
              </Button>
              <Button type="submit" size="sm" variant="primary" disabled={starting}>
                {starting ? "Starting sign-in…" : "Sign in"}
              </Button>
            </div>
          )}
        </form>
      )}
      {connections?.length === 0 && !formOpen && (
        <p className="rounded-xl border border-dashed border-border px-4 py-5 text-center text-sm text-muted-foreground">
          No apps connected yet.
        </p>
      )}
      {connections?.filter(({ id }) => id !== signIn?.id).map((connection) => (
        <ConnectedApp
          key={connection.id}
          connection={connection}
          onDisconnect={() => setConnections((apps) => apps?.filter(({ id }) => id !== connection.id) ?? null)}
        />
      ))}
    </section>
  );
}

function ConnectedApp({ connection, onDisconnect }: { connection: Connection; onDisconnect: () => void }) {
  const [tools, setTools] = useState<ConnectorTool[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [loadFailed, setLoadFailed] = useState(false);
  const [error, setError] = useState("");
  const path = `/connectors/${connection.id}`;
  const title = connectionTitle(connection.endpoint);

  useEffect(() => {
    if (!connection.connected) return;
    const controller = new AbortController();
    async function load() {
      try {
        const stored = await apiRequest<ConnectorTool[]>(`${path}/tools`, { signal: controller.signal });
        const tools = stored.length ? stored : await apiRequest<ConnectorTool[]>(
          `${path}/tools/refresh`, { method: "POST", signal: controller.signal }, "Couldn’t discover tools.",
        );
        if (!controller.signal.aborted) setTools(tools);
      } catch (error) {
        if (!controller.signal.aborted) {
          setError(errorMessage(error));
          setLoadFailed(true);
        }
      }
    }
    void load();
    return () => controller.abort();
  }, [connection.connected, path]);

  async function refresh() {
    setBusy(true);
    setError("");
    try {
      setTools(await apiRequest<ConnectorTool[]>(`${path}/tools/refresh`, { method: "POST" }));
      setLoadFailed(false);
    } catch (error) {
      setError(errorMessage(error));
    } finally {
      setBusy(false);
    }
  }

  async function update(tool: ConnectorTool, confirmed: boolean, enabled: boolean) {
    setBusy(true);
    setError("");
    try {
      const next = await apiRequest<ConnectorTool>(`${path}/tools`, {
        ...jsonPost({
          remote_name: tool.remote_name,
          fingerprint: tool.fingerprint,
          read_only_hint: tool.read_only_hint,
          confirm_read_only: confirmed,
          enabled,
        }),
        method: "PATCH",
      });
      setTools((current) => current?.map((row) => row.name === next.name ? next : row) ?? null);
    } catch (error) {
      setError(errorMessage(error));
      if (error instanceof ApiRequestError && error.status === 409) {
        try {
          setTools(await apiRequest<ConnectorTool[]>(`${path}/tools`));
        } catch (refreshError) {
          setError(errorMessage(refreshError));
        }
      }
    } finally {
      setBusy(false);
    }
  }

  async function disconnect() {
    setBusy(true);
    setError("");
    try {
      await apiRequest<void>(path, { method: "DELETE" });
      onDisconnect();
    } catch (error) {
      if (error instanceof ApiRequestError && error.status === 404) onDisconnect();
      else setError(errorMessage(error));
    } finally {
      setBusy(false);
    }
  }

  const loading = connection.connected && !tools && !loadFailed;

  return (
    <article className="overflow-hidden rounded-xl border border-border bg-surface" aria-label={title}>
      <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
        <div className="min-w-0">
          <h3 className="break-all text-sm font-semibold">{title}</h3>
          <p className="break-all text-xs text-muted-foreground">{connection.endpoint}</p>
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          {connection.connected ? (
            <Button size="sm" variant="ghost" disabled={busy || loading} onClick={refresh}>
              <RefreshCw /> Refresh tools
            </Button>
          ) : <Badge>Sign-in pending</Badge>}
          <Button size="sm" variant="danger" disabled={busy || loading} onClick={disconnect}>
            {connection.connected ? "Disconnect" : "Cancel pending sign-in"}
          </Button>
        </div>
      </div>
      {error && <p role="alert" className="border-t border-border px-4 py-3 text-sm text-danger">{error}</p>}
      {loading && <p role="status" className="border-t border-border px-4 py-3 text-sm text-muted-foreground">Loading tools…</p>}
      {tools?.length === 0 && <p className="border-t border-border px-4 py-3 text-sm text-muted-foreground">This app has no tools.</p>}
      {accessGroups.map(({ access, title }) => {
        const group = tools?.filter((tool) => tool.access === access) ?? [];
        if (!group.length) return null;
        return (
          <section key={access} className="border-t border-border" aria-label={title}>
            <h4 className="bg-muted/60 px-4 py-2 text-xs font-semibold">{title}</h4>
            <ul className="divide-y divide-border">
              {group.map((tool) => (
                <li key={tool.name} className="flex flex-wrap items-start justify-between gap-3 px-4 py-3">
                  <div className="min-w-0 flex-1 basis-48 space-y-1">
                    <p className="flex flex-wrap items-center gap-2">
                      <code className="break-all text-sm font-medium">{tool.remote_name}</code>
                      {tool.needs_review && <Badge>Review required</Badge>}
                    </p>
                    {tool.description && (
                      <p className="whitespace-pre-wrap break-words text-sm text-muted-foreground">{tool.description}</p>
                    )}
                    {tool.instruction_warning && (
                      <p className="flex items-center gap-1.5 text-xs font-medium text-review">
                        <AlertTriangle aria-hidden className="size-3.5 shrink-0" /> Possible hidden instructions
                      </p>
                    )}
                    <details className="text-xs text-muted-foreground">
                      <summary className="cursor-pointer">Input schema</summary>
                      <pre className="mt-1 max-h-44 overflow-auto rounded bg-muted p-2">{JSON.stringify(tool.input_schema, null, 2)}</pre>
                    </details>
                  </div>
                  <div className="flex items-center gap-2">
                    {tool.read_only_hint && tool.access === "write" && (
                      <Button
                        size="sm"
                        disabled={busy}
                        aria-label={`Confirm read-only for ${tool.remote_name}`}
                        onClick={() => void update(tool, true, true)}
                      >
                        Confirm read-only
                      </Button>
                    )}
                    <button
                      type="button"
                      role="switch"
                      aria-checked={tool.enabled}
                      aria-label={`Enable ${tool.remote_name}`}
                      disabled={busy}
                      onClick={() => void update(tool, tool.access === "read", !tool.enabled)}
                      className={cn(
                        "relative h-5 w-9 rounded-full border border-input transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring disabled:opacity-50",
                        tool.enabled ? "bg-primary" : "bg-muted",
                      )}
                    >
                      <span aria-hidden className={cn(
                        "absolute left-0.5 top-0.5 size-3.5 rounded-full border border-border bg-background transition-transform",
                        tool.enabled && "translate-x-4",
                      )} />
                    </button>
                  </div>
                </li>
              ))}
            </ul>
          </section>
        );
      })}
    </article>
  );
}
