import type { AgentResult, ClaimResult, SavedResults } from "@/app/(app)/reviews/reviews-api";

/**
 * One problem or check result the editor can see in the text (Phase 6.5, ADR 0034).
 * Claims carry their draft sentence word for word, and grammar and style issues carry the
 * exact words they are about, so each can be located by plain text search.
 */
export type Tone = "supported" | "contradicted" | "review" | "style" | "grammar";

export type Finding =
  | { id: string; kind: "claim"; tone: "supported" | "contradicted" | "review"; quote: string; claim: ClaimResult }
  | { id: string; kind: "style" | "grammar"; tone: "style" | "grammar"; quote: string; index: number; issue: AgentResult["issues"][number] };

export function claimTone(claim: ClaimResult): "supported" | "contradicted" | "review" {
  if (claim.verdict.label === "contradicted") return "contradicted";
  if (claim.needs_review || claim.verdict.label === "not_enough_info") return "review";
  return "supported";
}

/** Order: contradicted, needs review, style, grammar, then supported claims. */
const ORDER: Record<Tone, number> = { contradicted: 0, review: 1, style: 2, grammar: 3, supported: 4 };

export function collectFindings(results: SavedResults | null | undefined): Finding[] {
  if (!results) return [];
  const findings: Finding[] = [];
  for (const claim of results.fact_check_result?.results ?? []) {
    findings.push({
      id: `claim:${claim.claim.id}`,
      kind: "claim",
      tone: claimTone(claim),
      quote: claim.claim.source_sentence ?? claim.claim.text,
      claim,
    });
  }
  for (const [kind, result] of [["style", results.style_result], ["grammar", results.grammar_result]] as const) {
    result?.issues.forEach((issue, index) => {
      findings.push({ id: `${kind}:${index}`, kind, tone: kind, quote: issue.text, index, issue });
    });
  }
  return findings.sort((a, b) => ORDER[a.tone] - ORDER[b.tone]);
}

export type Segment = {
  start: number;
  text: string;
  /** The claim covering this stretch, if any (claims are whole sentences). */
  claim?: Finding;
  /** A style or grammar finding covering this stretch, if any. */
  mark?: Finding;
};

/**
 * Split the draft into stretches that each carry at most one claim and one style or
 * grammar mark. Every occurrence of a quote is marked. Findings whose words are not in
 * the text are returned as `unlocated` so they can still be listed.
 */
export function locate(text: string, findings: Finding[]): { segments: Segment[]; unlocated: Finding[] } {
  const ranges: { start: number; end: number; finding: Finding }[] = [];
  const unlocated: Finding[] = [];
  for (const finding of findings) {
    const quote = finding.quote.trim();
    let start = quote ? text.indexOf(quote) : -1;
    if (start === -1) unlocated.push(finding);
    while (start !== -1) {
      ranges.push({ start, end: start + quote.length, finding });
      start = text.indexOf(quote, start + quote.length);
    }
  }

  const cuts = [...new Set([0, text.length, ...ranges.flatMap(({ start, end }) => [start, end])])].sort((a, b) => a - b);
  const segments = cuts.slice(0, -1).map((start, index) => {
    const covering = ranges.filter((range) => range.start <= start && start < range.end).map(({ finding }) => finding);
    return {
      start,
      text: text.slice(start, cuts[index + 1]),
      claim: covering.find((finding) => finding.kind === "claim"),
      mark: covering.find((finding) => finding.kind !== "claim"),
    };
  });
  return { segments, unlocated };
}
