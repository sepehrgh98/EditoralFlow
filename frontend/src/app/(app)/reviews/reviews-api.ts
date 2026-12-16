export const API = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export type Status = "queued" | "running" | "waiting_for_editor" | "revising" | "approved" | "rejected" | "failed";
export type Verdict = "supported" | "contradicted" | "not_enough_info";
export type Action = "approve" | "send_back" | "reject";
export type Override = { claim_id: string; label: Verdict; reason: string };

export type ReviewStage = "grammar" | "style" | "fact_check";
export type SectionProgress = { stage: ReviewStage; label: string; done: number; total: number };

export type ReviewJob = {
  id: string;
  status: Status;
  current_version: number;
  created_at: string;
  updated_at: string;
  preview?: string;
  progress?: Partial<Record<ReviewStage, SectionProgress>> | null;
  /** Derived by the list endpoint (ADR 0035); absent on single-review responses. */
  title?: string;
  owner_label?: string;
  /** Finding counts once results exist, otherwise null (ADR 0035). */
  findings?: Findings | null;
};

export type Findings = {
  supported: number;
  contradicted: number;
  needs_review: number;
  style: number;
  grammar: number;
  /** Set aside by the editor's habits and not counted above. */
  grouped?: number;
};

export type DraftVersion = {
  version: number;
  text: string;
  created_by: "writer" | "ai";
  created_at: string;
};

export type Issue = {
  type: string;
  text: string;
  issue: string;
  suggestion: string;
  rule?: { rule_id: string; title: string; text: string };
};
export type AgentResult = { score: number; summary: string; issues: Issue[] };
export type Citation = { doc_id: string; sentence_index: number; title: string; text: string };

export type ClaimResult = {
  claim: { id: string; text: string; source_sentence?: string };
  verdict: {
    label: Verdict;
    explanation: string;
    citations: Citation[];
  };
  needs_review: boolean;
};

export type SavedResults = {
  grammar_result?: AgentResult | null;
  style_result?: AgentResult | null;
  fact_check_result?: { results: ClaimResult[] } | null;
  instruction_warnings?: string[];
  failed_sections?: Partial<Record<"grammar" | "style" | "fact_check" | "editor_in_chief", string>>;
  summary?: string | null;
  brief?: {
    counts: {
      contradicted_claims: number | null;
      claims_needing_review: number | null;
      style_violations: number | null;
    };
    items: ({ kind: "claim"; claim_id: string; text: string } | { kind: "style"; issue_index: number; rule_id: string; text: string })[];
  } | null;
};

export type DecisionRecord = {
  id: number;
  version: number;
  action: Action;
  editor_name: string;
  notes: string | null;
  overrides: Override[];
  created_at: string;
};
export type ReviewDetail = ReviewJob & {
  is_sample?: boolean;
  last_error?: string | null;
  version: DraftVersion;
  versions: DraftVersion[];
  decisions: DecisionRecord[];
  results: SavedResults | null;
};

/** A finding set aside because it matches one of the editor's habits. */
export type GroupedFinding = {
  ref: string;
  preference_id: number;
  category: string;
  place: "headline" | "quote" | "body";
  dismissed: number;
  total: number;
  /** The habit took effect for the first time in this draft version. */
  new: boolean;
};
/** What the signed-in editor's memory says about the current draft version. Guests have none. */
export type FindingMemory = { available: boolean; dismissed: string[]; grouped: GroupedFinding[] };
/** The editor's own past verdict override on a similar claim. A hint only. */
export type Precedent = {
  review_id: string;
  claim_text: string;
  ai_label: Verdict;
  label: Verdict;
  reason: string;
  created_at: string;
};
export type DismissReason = "not_an_error" | "house_exception" | "dont_care";

export type OutsideReference = { label: string; app: string; title: string; url: string };

export type ConnectorProposal = {
  id: string;
  app: string;
  tool: string;
  arguments_json: string;
  expires_at: string;
  status: "pending" | "running" | "succeeded" | "unconfirmed" | "dismissed" | "expired";
  leak_warning: boolean;
  token: string | null;
};

export type PreferenceCard = { quote: string; remembered: boolean };

export type AssistantExchange = {
  preference?: PreferenceCard | null;
  id: number;
  question: string;
  proposals?: ConnectorProposal[];
  response: {
    answer: string;
    memory_note?: string;
    citations: Citation[];
    tools_used: string[];
    outside_references?: OutsideReference[];
    outside_instruction_warnings?: string[];
  };
};

export type DecisionRequest = { editor_name: string } & (
  | { action: "approve"; overrides: Override[] }
  | { action: "send_back"; notes: string }
  | { action: "reject"; reason: string }
);

export type WorkspaceSession = { demo: boolean; admin: boolean; editorEmail?: string | null };

export const WORKSPACE_SESSION_CHANGED = "editoralflow:workspace-session-changed";

let sessionRequest: Promise<WorkspaceSession> | undefined;
let workspaceReady: Promise<WorkspaceSession> | undefined;

export function fetchWorkspaceSession(): Promise<WorkspaceSession> {
  sessionRequest ??= apiRequest<WorkspaceSession>("/workspace", undefined, "Couldn’t initialize the workspace.")
    .finally(() => { sessionRequest = undefined; });
  return sessionRequest;
}

function ensureWorkspace() {
  workspaceReady ??= fetchWorkspaceSession().catch((error: unknown) => {
    workspaceReady = undefined;
    throw error;
  });
  return workspaceReady;
}

export class ApiRequestError extends Error {
  constructor(message: string, readonly status: number) {
    super(message);
    this.name = "ApiRequestError";
  }
}

/** Any backend request; a failure throws the API's `detail` message when it has one. */
export async function apiRequest<T>(path: string, options?: RequestInit, failure = "The request failed."): Promise<T> {
  if (path.startsWith("/reviews")) await ensureWorkspace();
  const response = await fetch(`${API}${path}`, { credentials: "include", ...options, cache: "no-store" });
  if (!response.ok) {
    const data = await response.json().catch(() => null);
    throw new ApiRequestError(typeof data?.detail === "string" ? data.detail : failure, response.status);
  }
  if (response.status === 204) return undefined as T;
  return response.json();
}

export function reviewRequest<T>(path: string, options?: RequestInit): Promise<T> {
  return apiRequest<T>(`/reviews${path}`, options, "The review request failed.");
}

export function jsonPost(body: object): RequestInit {
  return {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  };
}
