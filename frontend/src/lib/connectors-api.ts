import { apiRequest } from "@/app/(app)/reviews/reviews-api";

export type Connection = {
  id: string;
  endpoint: string;
  connected: boolean;
};

export type ConnectorTool = {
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

export function listConnections(signal?: AbortSignal) {
  return apiRequest<Connection[]>("/connectors", { signal }, "Couldn’t load connected apps.");
}

export function listConnectorTools(connectionId: string, signal?: AbortSignal) {
  return apiRequest<ConnectorTool[]>(`/connectors/${connectionId}/tools`, { signal });
}
