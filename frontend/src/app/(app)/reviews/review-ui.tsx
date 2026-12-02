import type { Action, Status, Verdict } from "./reviews-api";

export const panel = "rounded-lg border border-white/10 bg-[#171a1f] p-5 sm:p-6";
export const field = "w-full rounded-md border border-white/15 bg-black/20 px-3 py-2 text-zinc-100";
export const primary = "rounded-md bg-sky-400 px-4 py-2 font-semibold text-slate-950 hover:bg-sky-300 disabled:opacity-50";
export const link = "text-sky-300 underline underline-offset-4 hover:text-sky-200";

const statusLabels: Record<Status, string> = {
  queued: "Queued",
  running: "Running",
  waiting_for_editor: "Waiting for editor",
  revising: "Revising",
  approved: "Approved",
  rejected: "Rejected",
  failed: "Failed",
};
const statusColors: Record<Status, string> = {
  queued: "bg-white/10 text-zinc-200",
  running: "bg-sky-300/15 text-sky-200",
  waiting_for_editor: "bg-amber-300/15 text-amber-200",
  revising: "bg-sky-300/15 text-sky-200",
  approved: "bg-emerald-300/15 text-emerald-200",
  rejected: "bg-rose-300/15 text-rose-200",
  failed: "bg-rose-300/15 text-rose-200",
};

export const verdictLabels: Record<Verdict, string> = {
  supported: "Supported",
  contradicted: "Contradicted",
  not_enough_info: "Not enough info",
};

export const actionLabels: Record<Action, string> = {
  approve: "Approve",
  send_back: "Send back",
  reject: "Reject",
};

export function StatusChip({ status }: { status: Status }) {
  return (
    <span className={`inline-block rounded px-2 py-1 text-xs font-medium ${statusColors[status]}`}>
      {statusLabels[status]}
    </span>
  );
}

export function formattedDate(value: string) {
  return new Date(value).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}
