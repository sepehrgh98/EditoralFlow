import type { Findings } from "@/app/(app)/reviews/reviews-api";

const KINDS = [
  { key: "contradicted", color: "bg-contradicted-line", label: "contradicted" },
  { key: "needs_review", color: "bg-review-line", label: "need review" },
  { key: "style", color: "bg-style-line", label: "style" },
] as const;

/**
 * Coloured dots with counts. Shows only what needs attention; a review with nothing to
 * flag shows its supported claims in green. Each dot has a text label for screen readers
 * and a hover title, so colour is never the only signal.
 */
export function FindingDots({ findings }: { findings: Findings }) {
  return (
    <span className="flex items-center gap-3">
      <Dots findings={findings} />
      {!!findings.grouped && (
        <span className="text-xs text-muted-foreground" title={`${findings.grouped} you usually dismiss`}>
          +{findings.grouped}
          <span className="sr-only"> you usually dismiss</span>
        </span>
      )}
    </span>
  );
}

function Dots({ findings }: { findings: Findings }) {
  const shown = KINDS.filter(({ key }) => findings[key] > 0);
  if (shown.length === 0) {
    if (findings.supported === 0) return <span className="text-sm text-muted-foreground">No issues</span>;
    return <Dot color="bg-supported-line" count={findings.supported} label="supported" />;
  }
  return (
    <span className="flex items-center gap-3">
      {shown.map(({ key, color, label }) => (
        <Dot key={key} color={color} count={findings[key]} label={label} />
      ))}
    </span>
  );
}

function Dot({ color, count, label }: { color: string; count: number; label: string }) {
  return (
    <span className="inline-flex items-center gap-1.5 text-sm tabular-nums text-foreground/80" title={`${count} ${label}`}>
      <span aria-hidden className={`size-2 rounded-full ${color}`} />
      {count}
      <span className="sr-only"> {label}</span>
    </span>
  );
}
