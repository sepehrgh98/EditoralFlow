"use client";

import { Check, CornerUpLeft, FilePen, FileText, X } from "lucide-react";

import type { Action, DecisionRecord, DraftVersion } from "@/app/(app)/reviews/reviews-api";
import { VERDICT_LABEL } from "@/components/review/issues-panel";
import { fullTime } from "@/lib/time";
import { cn } from "@/lib/utils";

const DECISION: Record<Action, { verb: string; icon: typeof Check; tone: string }> = {
  approve: { verb: "Approved", icon: Check, tone: "bg-supported-bg text-supported" },
  send_back: { verb: "Sent back", icon: CornerUpLeft, tone: "bg-running-bg text-running" },
  reject: { verb: "Rejected", icon: X, tone: "bg-contradicted-bg text-contradicted" },
};

type Event =
  | { kind: "version"; at: string; version: DraftVersion }
  | { kind: "decision"; at: string; decision: DecisionRecord };

/** Versions and editor decisions, newest first. Clicking a version opens it in the article. */
export function HistoryTimeline({
  versions,
  decisions,
  current,
  viewed,
  onView,
  claimText,
}: {
  versions: DraftVersion[];
  decisions: DecisionRecord[];
  current: number;
  viewed: number;
  onView: (version: number) => void;
  claimText: (claimId: string) => string;
}) {
  const events: Event[] = [
    ...versions.map((version): Event => ({ kind: "version", at: version.created_at, version })),
    ...decisions.map((decision): Event => ({ kind: "decision", at: decision.created_at, decision })),
  ].sort((a, b) => b.at.localeCompare(a.at));

  return (
    <ol className="relative flex flex-col gap-5 px-5 py-5 before:absolute before:bottom-6 before:left-[2.05rem] before:top-7 before:w-px before:bg-border">
      {events.map((event) =>
        event.kind === "version" ? (
          <li key={`v${event.version.version}`} className="relative flex gap-3">
            <Icon className="bg-muted text-muted-foreground">
              {event.version.created_by === "writer" ? <FileText /> : <FilePen />}
            </Icon>
            <button
              type="button"
              onClick={() => onView(event.version.version)}
              className={cn("flex-1 rounded-lg px-2 py-1 text-left hover:bg-muted", viewed === event.version.version && "bg-muted")}
            >
              <span className="block text-[13.5px] font-semibold">
                Version {event.version.version}
                {event.version.version === current && <span className="font-normal text-muted-foreground"> · current</span>}
              </span>
              <span className="block text-[12.5px] text-muted-foreground">
                {event.version.created_by === "writer" ? "Writer draft" : "AI revision"} · {fullTime(event.at)}
              </span>
            </button>
          </li>
        ) : (
          <li key={`d${event.decision.id}`} className="relative flex gap-3">
            <DecisionIcon action={event.decision.action} />
            <div className="flex-1 px-2 py-1">
              <p className="text-[13.5px]">
                <span className="font-semibold">{DECISION[event.decision.action].verb}</span> v{event.decision.version} by {event.decision.editor_name}
              </p>
              <p className="text-[12.5px] text-muted-foreground">{fullTime(event.at)}</p>
              {event.decision.notes && (
                <p className="mt-1.5 whitespace-pre-wrap break-words rounded-lg bg-muted px-3 py-2 text-[13px]">{event.decision.notes}</p>
              )}
              {event.decision.overrides.map((override) => (
                <p key={override.claim_id} className="mt-1.5 text-[13px]">
                  <span className="text-muted-foreground">Marked </span>
                  <span className="font-medium">{VERDICT_LABEL[override.label]}</span>
                  <span className="text-muted-foreground">: </span>
                  &ldquo;{claimText(override.claim_id)}&rdquo; · {override.reason}
                </p>
              ))}
            </div>
          </li>
        ),
      )}
    </ol>
  );
}

function DecisionIcon({ action }: { action: Action }) {
  const { icon: Glyph, tone } = DECISION[action];
  return (
    <Icon className={tone}>
      <Glyph />
    </Icon>
  );
}

function Icon({ className, children }: { className: string; children: React.ReactNode }) {
  return (
    <span aria-hidden className={cn("relative z-10 mt-1 grid size-7 shrink-0 place-items-center rounded-full ring-4 ring-surface [&_svg]:size-3.5", className)}>
      {children}
    </span>
  );
}
