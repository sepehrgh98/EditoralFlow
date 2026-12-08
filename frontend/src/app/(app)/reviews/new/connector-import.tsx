"use client";

import { FileInput } from "lucide-react";
import Link from "next/link";
import { useEffect, useState, type FormEvent } from "react";

import { Button } from "@/components/ui/button";
import {
  Dialog, DialogContent, DialogDescription, DialogFooter, DialogTitle, DialogTrigger,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { listConnections, listConnectorTools, type Connection, type ConnectorTool } from "@/lib/connectors-api";

import { apiRequest, jsonPost } from "../reviews-api";

type Item = { id: string; title: string; url: string | null };
type Preview = { kind: "items"; items: Item[] } | { kind: "document"; article: string; title: string | null };
type Parameter = { name: string; required: boolean };

const selectClass = "h-9 w-full rounded-lg border border-input bg-surface px-3 text-sm";

function stringParameters(schema: Record<string, unknown>): Parameter[] | null {
  const { properties, required } = schema;
  if (!properties || typeof properties !== "object" || Array.isArray(properties)) return null;
  const fields = Object.entries(properties as Record<string, unknown>);
  if (fields.some(([, value]) => !value || typeof value !== "object" || !("type" in value) || value.type !== "string")) {
    return null;
  }
  return fields.map(([name]) => ({ name, required: Array.isArray(required) && required.includes(name) }));
}

function itemValue(name: string, item: Item | null): string {
  if (!item) return "";
  if (["id", "item_id", "document_id", "page_id", "file_id"].includes(name.toLowerCase())) return item.id;
  if (["url", "uri", "link"].includes(name.toLowerCase())) return item.url ?? "";
  return "";
}

function message(error: unknown) {
  return error instanceof Error ? error.message : "This request could not be completed.";
}

export function ConnectorImport({ submitting, onConfirm }: {
  submitting: boolean;
  onConfirm: (article: string) => Promise<void>;
}) {
  const [open, setOpen] = useState(false);
  return (
    <Dialog open={open} onOpenChange={(next) => { if (!submitting) setOpen(next); }}>
      <DialogTrigger asChild>
        <Button type="button" size="sm" disabled={submitting}><FileInput /> Import from a connected app</Button>
      </DialogTrigger>
      <DialogContent className="max-h-[90dvh] max-w-xl overflow-y-auto">
        <DialogTitle>Import from a connected app</DialogTitle>
        <DialogDescription>Choose a read tool to find or preview a document.</DialogDescription>
        <ImportPicker submitting={submitting} onConfirm={onConfirm} onClose={() => setOpen(false)} />
      </DialogContent>
    </Dialog>
  );
}

function ImportPicker({ submitting, onConfirm, onClose }: {
  submitting: boolean;
  onConfirm: (article: string) => Promise<void>;
  onClose: () => void;
}) {
  const [apps, setApps] = useState<Connection[] | null>(null);
  const [appId, setAppId] = useState("");
  const [tools, setTools] = useState<ConnectorTool[] | null>(null);
  const [toolName, setToolName] = useState("");
  const [values, setValues] = useState<Record<string, string>>({});
  const [json, setJson] = useState("{}");
  const [item, setItem] = useState<Item | null>(null);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const tool = tools?.find(({ name }) => name === toolName);
  const fields = tool ? stringParameters(tool.input_schema) : null;
  const busy = loading || submitting;

  useEffect(() => {
    const controller = new AbortController();
    listConnections(controller.signal)
      .then((apps) => {
        if (!controller.signal.aborted) setApps(apps.filter((app) => app.connected));
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) setError(message(error));
      });
    return () => controller.abort();
  }, []);

  useEffect(() => {
    if (!appId) return;
    const controller = new AbortController();
    listConnectorTools(appId, controller.signal)
      .then((tools) => {
        if (!controller.signal.aborted) {
          setTools(tools.filter((tool) => tool.access === "read" && tool.enabled && !tool.needs_review));
        }
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) setError(message(error));
      });
    return () => controller.abort();
  }, [appId]);

  function changeApp(id: string) {
    setAppId(id);
    setTools(null);
    setToolName("");
    setItem(null);
    setPreview(null);
    setError("");
  }

  function changeTool(name: string) {
    setToolName(name);
    setPreview(null);
    setError("");
    const schema = tools?.find((tool) => tool.name === name)?.input_schema;
    const properties = schema?.properties;
    const names = properties && typeof properties === "object" ? Object.keys(properties) : [];
    const initial = Object.fromEntries(names.map((field) => [field, itemValue(field, item)]).filter(([, value]) => value));
    setValues(initial);
    setJson(JSON.stringify(initial, null, 2));
  }

  function chooseItem(item: Item) {
    setItem(item);
    setToolName("");
    setPreview(null);
  }

  async function read(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!tool || busy) return;
    let args: unknown;
    try {
      args = fields ? Object.fromEntries(fields
        .filter(({ name, required }) => required || values[name] !== undefined)
        .map(({ name }) => [name, values[name] ?? ""])) : JSON.parse(json);
      if (!args || Array.isArray(args) || typeof args !== "object") throw new Error();
    } catch {
      setError("Enter the tool arguments as a JSON object.");
      return;
    }
    setLoading(true);
    setError("");
    try {
      setPreview(await apiRequest<Preview>(`/connectors/${appId}/import-preview`, jsonPost({
        remote_name: tool.remote_name,
        fingerprint: tool.fingerprint,
        arguments: args,
      })));
    } catch (error) {
      setPreview(null);
      setError(message(error));
    } finally {
      setLoading(false);
    }
  }

  async function confirm() {
    if (preview?.kind !== "document" || busy) return;
    setError("");
    try {
      await onConfirm(preview.article);
    } catch (error) {
      setError(message(error));
    }
  }

  return (
    <>
      {!apps && !error && <p className="mt-4 text-sm text-muted-foreground" role="status">Loading connected apps…</p>}
      {apps?.length === 0 && <p className="mt-4 text-sm text-muted-foreground">No apps are connected.</p>}
      {(apps?.length === 0 || (!apps && error) || (appId && tools?.length === 0)) && (
        <Link href="/settings/integrations" className="mt-2 inline-block text-sm font-medium text-running hover:underline">
          Manage connected apps
        </Link>
      )}
      {apps && apps.length > 0 && (
        <form onSubmit={read} className="mt-4 space-y-3">
          <label className="block space-y-1 text-sm">
            <span className="font-medium">Connected app</span>
            <select className={selectClass} value={appId} onChange={(event) => changeApp(event.target.value)} disabled={busy}>
              <option value="">Choose an app</option>
              {apps.map((app) => <option key={app.id} value={app.id}>{app.endpoint}</option>)}
            </select>
          </label>
          {appId && !tools && !error && <p className="text-sm text-muted-foreground" role="status">Loading read tools…</p>}
          {appId && tools?.length === 0 && <p className="text-sm text-muted-foreground">Enable a read-only tool in Settings first.</p>}
          {item && <p className="break-words text-sm">Selected item: <strong>{item.title}</strong> <code>({item.id})</code></p>}
          {!!tools?.length && (
            <label className="block space-y-1 text-sm">
              <span className="font-medium">Read tool</span>
              <select className={selectClass} value={toolName} onChange={(event) => changeTool(event.target.value)} disabled={busy}>
                <option value="">Choose a read tool</option>
                {tools.map((tool) => <option key={tool.name} value={tool.name}>{tool.remote_name}</option>)}
              </select>
            </label>
          )}
          {tool && (
            <>
              {tool.description && <p className="whitespace-pre-wrap break-words text-xs text-muted-foreground">{tool.description}</p>}
              {fields ? fields.map(({ name, required }) => (
                <label key={name} className="block space-y-1 text-sm">
                  <span className="font-mono">{name}</span>
                  <Input
                    value={values[name] ?? ""}
                    onChange={(event) => { setValues({ ...values, [name]: event.target.value }); setPreview(null); }}
                    required={required}
                    disabled={busy}
                  />
                </label>
              )) : (
                <label className="block space-y-1 text-sm">
                  <span className="font-medium">Arguments (JSON)</span>
                  <Textarea
                    value={json}
                    onChange={(event) => { setJson(event.target.value); setPreview(null); }}
                    rows={4}
                    spellCheck={false}
                    disabled={busy}
                    className="font-mono"
                  />
                </label>
              )}
              <Button size="sm" type="submit" disabled={busy}>{loading ? "Reading…" : "Read from app"}</Button>
            </>
          )}
        </form>
      )}
      {preview?.kind === "items" && (
        <div className="mt-4 space-y-2">
          {preview.items.length ? (
            <ul className="max-h-56 divide-y divide-border overflow-auto rounded-lg border border-border">
              {preview.items.map((candidate, index) => (
                <li key={`${candidate.id}-${index}`}>
                  <button type="button" className="w-full break-words px-3 py-2 text-left text-sm hover:bg-muted" onClick={() => chooseItem(candidate)} disabled={busy}>
                    {candidate.title}
                  </button>
                </li>
              ))}
            </ul>
          ) : <p className="text-sm text-muted-foreground">No matching items.</p>}
        </div>
      )}
      {preview?.kind === "document" && (
        <div className="mt-4 space-y-2">
          <h3 id="import-preview-title" className="break-words text-sm font-semibold">{preview.title ?? item?.title ?? "Document preview"}</h3>
          <pre
            aria-labelledby="import-preview-title"
            tabIndex={0}
            className="max-h-64 overflow-auto whitespace-pre-wrap rounded-lg border border-border bg-muted p-3 font-serif text-sm [overflow-wrap:anywhere]"
          >
            {preview.article}
          </pre>
        </div>
      )}
      {error && <p role="alert" className="mt-3 break-words text-sm text-danger">{error}</p>}
      <DialogFooter>
        <Button type="button" variant="ghost" disabled={submitting} onClick={onClose}>Cancel</Button>
        {preview?.kind === "document" && (
          <Button type="button" variant="primary" onClick={() => void confirm()} disabled={busy}>
            {submitting ? "Submitting…" : "Import and submit for review"}
          </Button>
        )}
      </DialogFooter>
    </>
  );
}
