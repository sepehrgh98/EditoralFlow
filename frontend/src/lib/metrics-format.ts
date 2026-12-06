import type { CallMetrics } from "@/lib/metrics-api";

export const unavailable = "—";
export const count = new Intl.NumberFormat("en-US");
const decimal = new Intl.NumberFormat("en-US", { maximumFractionDigits: 1 });
const percent = new Intl.NumberFormat("en-US", { style: "percent", maximumFractionDigits: 1 });
const currency = new Intl.NumberFormat("en-US", {
  style: "currency", currency: "USD", minimumFractionDigits: 0, maximumFractionDigits: 6,
});

export function money(value: number | null): string {
  if (value === null) return unavailable;
  if (value > 0 && value < 0.000001) return "< $0.000001";
  return currency.format(value);
}

export function modelCost(calls: CallMetrics): string {
  if (calls.calls === 0) return calls.cached_calls ? money(0) : unavailable;
  if (calls.unpriced_calls === calls.calls) return unavailable;
  const amount = money(calls.cost_usd);
  return calls.unpriced_calls ? `≥ ${amount}` : amount;
}

export function duration(milliseconds: number | null): string {
  if (milliseconds === null) return unavailable;
  if (milliseconds < 1000) return `${Math.round(milliseconds)} ms`;
  const seconds = milliseconds / 1000;
  if (seconds < 60) return `${decimal.format(seconds)} s`;
  const minutes = seconds / 60;
  if (minutes < 60) return `${decimal.format(minutes)} min`;
  return `${decimal.format(minutes / 60)} h`;
}

export function ratio(value: number | null): string {
  return value === null ? unavailable : percent.format(value);
}

export function average(value: number | null): string {
  return value === null ? unavailable : decimal.format(value);
}

const agentNames: Record<string, string> = {
  assistant: "Assistant",
  claim_extractor: "Claim extraction",
  claim_judge: "Claim judge",
  critic: "Proof critic",
  editor_in_chief: "Editor-in-chief",
  finding_critic: "Finding critic",
  query_rewriter: "Query rewriting",
  revise: "Revision",
  style: "Style",
  style_guide: "House style",
  verifier: "Verification",
};

export function agentName(agent: string): string {
  return agentNames[agent] ?? agent.replaceAll("_", " ").replace(/^./, (first) => first.toUpperCase());
}
