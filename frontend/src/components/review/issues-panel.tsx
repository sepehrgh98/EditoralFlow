"use client";

import { ChevronDown, Copy, MessageSquare, MoreHorizontal, NotebookPen, Pencil, Sparkles, Undo2, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";

import type { DismissReason, GroupedFinding, Precedent, SavedResults, Verdict } from "@/app/(app)/reviews/reviews-api";
import { Button } from "@/components/ui/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Textarea } from "@/components/ui/textarea";
import { habitName, type Finding, type Tone } from "@/lib/findings";
import { paperHref } from "@/lib/library-api";
import { fullTime, relativeTime } from "@/lib/time";
import { cn } from "@/lib/utils";

const NONE: ReadonlySet<string> = new Set();
const NO_GROUPED: ReadonlyMap<string, GroupedFinding> = new Map();
const DISMISS_REASONS: [DismissReason, string][] = [
  ["not_an_error", "Not an error"],
  ["house_exception", "House exception"],
  ["dont_care", "Don\u2019t care"],
];

export type DraftOverride = { label: Verdict; reason: string };

export const VERDICT_LABEL: Record<Verdict, string> = {
  supported: "Supported",
  contradicted: "Contradicted",
  not_enough_info: "Not enough info",
};

const DOT: Record<Tone, string> = {
  supported: "bg-supported-line",
  contradicted: "bg-contradicted-line",
  review: "bg-review-line",
  style: "bg-style-line",
  grammar: "bg-grammar-line",
};

const HEADING: Record<Tone, string> = {
  supported: "Supported by source",
  contradicted: "Contradicted by source",
  review: "Needs review",
  style: "House style",
  grammar: "Grammar",
};

const SECTION_NAMES = { grammar: "Grammar", style: "Style", fact_check: "Fact-check", editor_in_chief: "Summary" } as const;

/**
 * The Issues tab: a one-line brief, open findings as one-line rows, and the selected one
 * expanded with its evidence and actions (Phase 6.5, ADR 0034).
 */
export function IssuesPanel({
  results,
  findings,
  unlocated,
  selected,
  onSelect,
  overrides,
  onOverride,
  precedent,
  dismissed = NONE,
  onDismiss,
  onUndoDismiss,
  grouped = NO_GROUPED,
  onRestore,
  onForgetHabit,
  onAddToNotes,
  onAsk,
  message,
}: {
  results: SavedResults | null;
  /** Shown instead of findings when there are none to show yet. */
  message?: string;
  findings: Finding[];
  unlocated: Set<string>;
  selected: string | null;
  onSelect: (id: string | null) => void;
  overrides: Record<string, DraftOverride>;
  /** Present only while the editor can still decide; `null` removes an override. */
  onOverride?: (claimId: string, override: DraftOverride | null) => void;
  /** A similar claim this editor overrode before, for the selected claim. */
  precedent?: Precedent | null;
  /** Style and grammar findings this editor dismissed, by finding ID. */
  dismissed?: ReadonlySet<string>;
  /** Present only while the editor can still decide. Claims cannot be dismissed. */
  onDismiss?: (finding: Finding, reason?: DismissReason) => void;
  onUndoDismiss?: (finding: Finding) => void;
  /** Findings that match the editor's habits, by finding ID. */
  grouped?: ReadonlyMap<string, GroupedFinding>;
  onRestore?: (finding: Finding) => void;
  /** Switch a habit off, from the note shown when it first takes effect. */
  onForgetHabit?: (preferenceId: number) => void;
  onAddToNotes?: (text: string, finding?: Finding) => void;
  /** Open the assistant with a question about this finding. */
  onAsk?: (finding: Finding) => void;
}) {
  const [showSupported, setShowSupported] = useState(false);
  const [showDismissed, setShowDismissed] = useState(false);
  const [showGrouped, setShowGrouped] = useState(false);
  const open = findings.filter((finding) => finding.tone !== "supported" && !dismissed.has(finding.id) && !grouped.has(finding.id));
  const groupedFindings = findings.filter((finding) => grouped.has(finding.id));
  const newHabits = [...new Map([...grouped.values()].filter((item) => item.new).map((item) => [item.preference_id, item])).values()];
  const dismissedFindings = findings.filter((finding) => dismissed.has(finding.id));
  const supported = findings.filter((finding) => finding.tone === "supported");

  const row = (finding: Finding) => (
    <IssueRow
      key={finding.id}
      finding={finding}
      selected={selected === finding.id}
      unlocated={unlocated.has(finding.id)}
      onSelect={onSelect}
      override={finding.kind === "claim" ? overrides[finding.claim.claim.id] : undefined}
      onOverride={onOverride}
      precedent={finding.kind === "claim" && selected === finding.id ? precedent : undefined}
      dismissed={dismissed.has(finding.id)}
      onDismiss={finding.kind === "claim" ? undefined : onDismiss}
      onUndoDismiss={onUndoDismiss}
      grouped={grouped.get(finding.id)}
      onRestore={onRestore}
      onAddToNotes={onAddToNotes}
      onAsk={onAsk}
    />
  );

  if (!results) {
    return <p className="px-5 py-6 text-sm text-muted-foreground">{message ?? "Findings appear here when the checks finish."}</p>;
  }

  const failed = Object.entries(results.failed_sections ?? {}) as [keyof typeof SECTION_NAMES, string][];

  return (
    <div className="flex flex-col gap-1.5 px-4 py-4">
      {!!results.instruction_warnings?.length && (
        <section aria-label="Possible hidden instructions" className="mx-1 mb-2 rounded-lg bg-review-bg px-3 py-2 text-[13px] text-review">
          <h3 className="font-semibold">Possible hidden instructions</h3>
          <ul className="mt-1 space-y-1">
            {results.instruction_warnings.map((passage) => (
              <li key={passage}><mark className="break-words rounded bg-review/15 px-1 text-inherit">{passage}</mark></li>
            ))}
          </ul>
        </section>
      )}
      <Brief results={results} />
      {failed.map(([section, reason]) => (
        <p key={section} className="mx-1 mb-1 rounded-lg bg-review-bg px-3 py-2 text-[13px] text-review">
          {SECTION_NAMES[section]} didn&apos;t finish. {reason}
        </p>
      ))}

      {newHabits.map((habit) => (
        <div key={habit.preference_id} role="status" className="mx-1 mb-2 flex items-start gap-2 rounded-lg bg-muted px-3 py-2 text-[13px]">
          <p className="flex-1">New: you usually dismiss {habitName(habit, findings)}. These are now grouped.</p>
          {onForgetHabit && (
            <button type="button" className="shrink-0 font-semibold underline" onClick={() => onForgetHabit(habit.preference_id)}>Undo</button>
          )}
        </div>
      ))}
      {open.length === 0 && (
        <p className="px-1 py-3 text-sm text-muted-foreground">
          {dismissedFindings.length + groupedFindings.length > 0 ? "Nothing left to resolve." : "Nothing to resolve. Every check passed."}
        </p>
      )}
      {open.map(row)}

      {dismissedFindings.length > 0 && (
        <Group
          label={`Dismissed (${dismissedFindings.length})`}
          open={showDismissed || dismissedFindings.some((finding) => finding.id === selected)}
          onToggle={() => setShowDismissed((value) => !value)}
        >
          {dismissedFindings.map(row)}
        </Group>
      )}
      {supported.length > 0 && (
        <Group
          label={`${supported.length} ${supported.length === 1 ? "claim" : "claims"} supported`}
          open={showSupported || supported.some((finding) => finding.id === selected)}
          onToggle={() => setShowSupported((value) => !value)}
        >
          {supported.map(row)}
        </Group>
      )}
      {groupedFindings.length > 0 && (
        <Group
          label={`You usually dismiss these (${groupedFindings.length})`}
          open={showGrouped || groupedFindings.some((finding) => finding.id === selected)}
          onToggle={() => setShowGrouped((value) => !value)}
        >
          {groupedFindings.map(row)}
        </Group>
      )}
    </div>
  );
}

function Group({ label, open, onToggle, children }: { label: string; open: boolean; onToggle: () => void; children: React.ReactNode }) {
  return (
    <>
      <button
        type="button"
        aria-expanded={open}
        onClick={onToggle}
        className="mt-2 flex items-center gap-1.5 px-1 py-1.5 text-[13px] text-muted-foreground hover:text-foreground"
      >
        <ChevronDown className={cn("size-3.5 transition-transform", !open && "-rotate-90")} />
        {label}
      </button>
      {open && children}
    </>
  );
}

function Brief({ results }: { results: SavedResults }) {
  const [expanded, setExpanded] = useState(false);
  const scores = [
    results.grammar_result && `Grammar ${results.grammar_result.score}`,
    results.style_result && `Style ${results.style_result.score}`,
  ].filter(Boolean);
  if (!results.summary && scores.length === 0) return null;
  return (
    <button
      type="button"
      aria-expanded={expanded}
      onClick={() => setExpanded((value) => !value)}
      className="mb-2 flex gap-2.5 rounded-lg px-1 py-1 text-left text-[13.5px] leading-relaxed text-muted-foreground hover:text-foreground"
    >
      <Sparkles className="mt-0.5 size-4 shrink-0 text-brand" aria-hidden />
      <span>
        <span className={cn(!expanded && "line-clamp-2")}>{results.summary ?? "Checks complete."}</span>
        {expanded && scores.length > 0 && <span className="mt-1.5 block text-xs">{scores.join(" · ")} out of 100</span>}
      </span>
    </button>
  );
}

function IssueRow({
  finding,
  selected,
  unlocated,
  onSelect,
  override,
  onOverride,
  precedent,
  dismissed,
  onDismiss,
  onUndoDismiss,
  grouped,
  onRestore,
  onAddToNotes,
  onAsk,
}: {
  finding: Finding;
  selected: boolean;
  unlocated: boolean;
  onSelect: (id: string | null) => void;
  override?: DraftOverride;
  onOverride?: (claimId: string, override: DraftOverride | null) => void;
  precedent?: Precedent | null;
  dismissed: boolean;
  onDismiss?: (finding: Finding, reason?: DismissReason) => void;
  onUndoDismiss?: (finding: Finding) => void;
  grouped?: GroupedFinding;
  onRestore?: (finding: Finding) => void;
  onAddToNotes?: (text: string, finding?: Finding) => void;
  onAsk?: (finding: Finding) => void;
}) {
  const reason = grouped && `Based on your past decisions: dismissed ${grouped.dismissed} of ${grouped.total} times.`;
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (selected) ref.current?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [selected]);

  if (!selected) {
    return (
      <div ref={ref}>
        <button
          type="button"
          title={reason}
          onClick={() => onSelect(finding.id)}
          className="flex w-full items-center gap-2.5 rounded-lg px-3 py-2.5 text-left text-[13.5px] text-foreground/85 hover:bg-muted"
        >
          <span aria-hidden className={cn("size-2 shrink-0 rounded-full", DOT[finding.tone])} />
          <span className="sr-only">{HEADING[finding.tone]}: </span>
          <span className="truncate">{rowText(finding)}</span>
          {override && <span className="ml-auto shrink-0 text-xs text-muted-foreground">Overridden</span>}
        </button>
      </div>
    );
  }

  return (
    <div
      ref={ref}
      className={cn(
        "rounded-xl border p-4",
        finding.tone === "contradicted" ? "border-contradicted-line/40 bg-contradicted-bg/40" : "border-border bg-background/60",
      )}
    >
      <div className="flex items-center gap-1">
        <button type="button" onClick={() => onSelect(null)} className="flex min-w-0 flex-1 items-center gap-2 text-left text-[12.5px] font-semibold">
          <span aria-hidden className={cn("size-2 rounded-full", DOT[finding.tone])} />
          <span className={finding.tone === "contradicted" ? "text-contradicted" : "text-foreground/80"}>
            {finding.kind === "style" && finding.issue.rule ? `${HEADING.style} · ${finding.issue.rule.title}` : HEADING[finding.tone]}
          </span>
          {unlocated && <span className="ml-auto font-normal text-muted-foreground">Not located in the text</span>}
        </button>
        {onDismiss && !dismissed && !grouped && (
          <Button size="icon" variant="ghost" aria-label="Dismiss" title="Dismiss" className="-my-2 -mr-2 shrink-0" onClick={() => onDismiss(finding)}><X /></Button>
        )}
      </div>

      {finding.kind === "claim" ? <ClaimDetail finding={finding} /> : <IssueDetail finding={finding} />}

      {finding.kind === "claim" && override && (
        <p className="mt-3 rounded-lg bg-muted px-3 py-2 text-[13px]">
          You marked this <strong>{VERDICT_LABEL[override.label]}</strong>: {override.reason}
        </p>
      )}
      {precedent && <PrecedentHint precedent={precedent} />}

      {reason && <p className="mt-3 rounded-lg bg-muted px-3 py-2 text-[13px]">{reason}</p>}

      <Actions
        finding={finding}
        override={override}
        onOverride={onOverride}
        dismissed={dismissed}
        onDismiss={onDismiss}
        onUndoDismiss={onUndoDismiss}
        grouped={!!grouped}
        onRestore={onRestore}
        onAddToNotes={onAddToNotes}
        onAsk={onAsk}
      />
    </div>
  );
}

/** The old claim is quoted in full because a similar claim can say the opposite (ADR 0051). */
function PrecedentHint({ precedent }: { precedent: Precedent }) {
  return (
    <section aria-label="Similar past override" className="mt-3 rounded-lg bg-muted px-3 py-2 text-[13px] leading-relaxed">
      <p className="font-semibold">You overrode a similar claim before.</p>
      <p className="mt-1">&ldquo;{precedent.claim_text}&rdquo;</p>
      <p className="mt-1 text-muted-foreground">
        AI said {VERDICT_LABEL[precedent.ai_label]}, you set {VERDICT_LABEL[precedent.label]}: {precedent.reason}
      </p>
      <p className="mt-1 text-muted-foreground">
        <time dateTime={precedent.created_at} title={fullTime(precedent.created_at)}>{relativeTime(precedent.created_at)}</time>
        {" · "}
        <a href={`/reviews/${precedent.review_id}`} target="_blank" rel="noreferrer" className="text-running hover:underline">Open review</a>
      </p>
      <p className="mt-1 text-muted-foreground">Check the wording: it may differ from this claim.</p>
    </section>
  );
}

function ClaimDetail({ finding }: { finding: Extract<Finding, { kind: "claim" }> }) {
  const { verdict, claim } = finding.claim;
  return (
    <>
      <p className="mb-2 mt-2.5 text-[14px] font-semibold leading-snug">{claim.text}</p>
      {verdict.explanation && <p className="text-[13px] leading-relaxed text-muted-foreground">{verdict.explanation}</p>}
      {verdict.citations.map((citation) => (
        <figure key={`${citation.doc_id}:${citation.sentence_index}`} className="mt-3">
          <blockquote className="border-l-2 border-current pl-3 font-serif text-[14px] leading-relaxed text-article">
            &ldquo;{citation.text}&rdquo;
          </blockquote>
          <figcaption className="mt-1.5 pl-3.5 text-[12.5px]">
            <a
              href={paperHref(citation.doc_id, citation.sentence_index)}
              target="_blank"
              rel="noreferrer"
              title={`Open the paper at sentence ${citation.sentence_index}`}
              className="text-running hover:underline"
            >
              {citation.title}
            </a>
          </figcaption>
        </figure>
      ))}
      {verdict.citations.length === 0 && (
        <p className="mt-2 text-[13px] italic text-muted-foreground">No supporting source was found in the library.</p>
      )}
    </>
  );
}

function IssueDetail({ finding }: { finding: Extract<Finding, { kind: "style" | "grammar" }> }) {
  const { issue } = finding;
  return (
    <>
      <p className="mb-2 mt-2.5 font-serif text-[14.5px] text-article">&ldquo;{issue.text}&rdquo;</p>
      <p className="text-[13px] leading-relaxed text-muted-foreground">{issue.issue}</p>
      {issue.suggestion && (
        <p className="mt-2 text-[13px]">
          <span className="text-muted-foreground">Suggestion: </span>
          <span className="text-supported">{issue.suggestion}</span>
        </p>
      )}
      {issue.rule && (
        <p className="mt-2 text-[12.5px] text-muted-foreground">
          {issue.rule.rule_id}: {issue.rule.text}
        </p>
      )}
    </>
  );
}

function Actions({
  finding,
  override,
  onOverride,
  dismissed,
  onDismiss,
  onUndoDismiss,
  grouped,
  onRestore,
  onAddToNotes,
  onAsk,
}: {
  finding: Finding;
  override?: DraftOverride;
  onOverride?: (claimId: string, override: DraftOverride | null) => void;
  dismissed: boolean;
  onDismiss?: (finding: Finding, reason?: DismissReason) => void;
  onUndoDismiss?: (finding: Finding) => void;
  grouped: boolean;
  onRestore?: (finding: Finding) => void;
  onAddToNotes?: (text: string, finding?: Finding) => void;
  onAsk?: (finding: Finding) => void;
}) {
  const [editing, setEditing] = useState(false);
  const canOverride = finding.kind === "claim" && !!onOverride;

  if (editing && finding.kind === "claim" && onOverride) {
    return (
      <OverrideForm
        initial={override ?? { label: finding.claim.verdict.label, reason: "" }}
        aiLabel={finding.claim.verdict.label}
        onCancel={() => setEditing(false)}
        onSave={(value) => {
          onOverride(finding.claim.claim.id, value);
          setEditing(false);
        }}
      />
    );
  }

  return (
    <div className="mt-4 flex items-center gap-1.5">
      {canOverride && !override && (
        <Button size="sm" onClick={() => setEditing(true)}><Pencil />Override</Button>
      )}
      {canOverride && override && (
        <>
          <Button size="sm" onClick={() => setEditing(true)}><Pencil />Edit override</Button>
          <Button size="sm" variant="ghost" onClick={() => onOverride!(finding.claim.claim.id, null)}><Undo2 />Undo</Button>
        </>
      )}
      {grouped && onRestore && (
        <Button size="sm" onClick={() => onRestore(finding)}><Undo2 />Restore</Button>
      )}
      {dismissed && onUndoDismiss && (
        <Button size="sm" onClick={() => onUndoDismiss(finding)}><Undo2 />Undo dismiss</Button>
      )}
      {onAsk && (
        <Button size="sm" onClick={() => onAsk(finding)}><MessageSquare />Ask</Button>
      )}
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button size="icon" variant="ghost" aria-label="More actions"><MoreHorizontal /></Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="start">
          {onDismiss && !dismissed && !grouped && DISMISS_REASONS.map(([reason, label]) => (
            <DropdownMenuItem key={reason} onSelect={() => onDismiss(finding, reason)}>
              <X />Dismiss: {label}
            </DropdownMenuItem>
          ))}
          {onAddToNotes && !dismissed && !grouped && (
            <DropdownMenuItem onSelect={() => onAddToNotes(noteFor(finding), finding)}>
              <NotebookPen />Add to send-back notes
            </DropdownMenuItem>
          )}
          <DropdownMenuItem
            onSelect={() => {
              void navigator.clipboard?.writeText(noteFor(finding)).then(() => toast.success("Copied"));
            }}
          >
            <Copy />Copy
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
    </div>
  );
}

function OverrideForm({
  initial,
  aiLabel,
  onSave,
  onCancel,
}: {
  initial: DraftOverride;
  aiLabel: Verdict;
  onSave: (value: DraftOverride) => void;
  onCancel: () => void;
}) {
  const [label, setLabel] = useState<Verdict>(initial.label);
  const [reason, setReason] = useState(initial.reason);
  const valid = label !== aiLabel && reason.trim().length > 0;
  return (
    <form
      className="mt-4 flex flex-col gap-2.5 border-t border-border pt-3"
      onSubmit={(event) => {
        event.preventDefault();
        if (valid) onSave({ label, reason: reason.trim() });
      }}
    >
      <fieldset className="flex flex-wrap gap-1.5">
        <legend className="mb-1.5 text-[12.5px] font-medium text-muted-foreground">Your verdict</legend>
        {(Object.keys(VERDICT_LABEL) as Verdict[]).map((value) => (
          <label
            key={value}
            className={cn(
              "cursor-pointer rounded-lg border border-input px-2.5 py-1 text-[13px] has-[:checked]:border-brand has-[:checked]:bg-muted has-[:checked]:font-semibold",
              value === aiLabel && "text-muted-foreground",
            )}
          >
            <input type="radio" name="verdict" value={value} checked={label === value} onChange={() => setLabel(value)} className="sr-only" />
            {VERDICT_LABEL[value]}
            {value === aiLabel && " (AI)"}
          </label>
        ))}
      </fieldset>
      <label className="sr-only" htmlFor="override-reason">Reason</label>
      <Textarea
        id="override-reason"
        rows={2}
        value={reason}
        onChange={(event) => setReason(event.target.value)}
        placeholder="Why? This is saved with your decision."
      />
      <div className="flex items-center justify-end gap-1.5">
        {!valid && (
          <p id="override-hint" className="mr-auto text-[12.5px] text-muted-foreground" aria-live="polite">
            {label === aiLabel ? "Choose a verdict different from the AI\u2019s." : "Add a reason."}
          </p>
        )}
        <Button type="button" size="sm" variant="ghost" onClick={onCancel}>Cancel</Button>
        <Button size="sm" variant="brand" disabled={!valid} aria-describedby={valid ? undefined : "override-hint"}>Save override</Button>
      </div>
    </form>
  );
}

function rowText(finding: Finding): string {
  if (finding.kind === "claim") return finding.claim.claim.text;
  if (finding.kind === "style" && finding.issue.rule) return finding.issue.rule.title;
  return finding.issue.issue || finding.issue.text;
}

/** Plain text for send-back notes and the clipboard. */
function noteFor(finding: Finding): string {
  if (finding.kind === "claim") {
    const { claim, verdict } = finding.claim;
    return `"${claim.text}" (${VERDICT_LABEL[verdict.label]}): ${verdict.explanation}`.trim();
  }
  const { issue } = finding;
  const rule = issue.rule ? ` [${issue.rule.rule_id} ${issue.rule.title}]` : "";
  return `"${issue.text}"${rule}: ${issue.issue}${issue.suggestion ? ` Suggestion: ${issue.suggestion}` : ""}`;
}
