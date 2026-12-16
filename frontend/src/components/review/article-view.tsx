"use client";

import type { Finding, Segment, Tone } from "@/lib/findings";
import { locateDraft } from "@/lib/findings";
import { cn } from "@/lib/utils";

const CLAIM_STYLE: Record<Tone, string> = {
  supported: "border-b-2 border-supported-line",
  contradicted: "rounded-[2px] border-b-2 border-contradicted-line bg-contradicted-bg",
  review: "border-b-2 border-review-line bg-review-bg/40",
  style: "",
  grammar: "",
};
const MARK_STYLE: Record<Tone, string> = {
  style: "underline decoration-dotted decoration-2 underline-offset-[5px] decoration-style-line",
  grammar: "underline decoration-dotted decoration-2 underline-offset-[5px] decoration-grammar-line",
  supported: "",
  contradicted: "",
  review: "",
};
const LABEL: Record<Tone, string> = {
  supported: "Supported claim",
  contradicted: "Contradicted claim",
  review: "Claim that needs review",
  style: "House style issue",
  grammar: "Grammar issue",
};

const NONE: ReadonlySet<string> = new Set();

/**
 * The draft as a readable article with findings drawn in the text (ADR 0034).
 * Clicking a highlight selects its finding; the selected one gets a ring.
 */
export function ArticleView({
  text,
  findings,
  faded = NONE,
  selected,
  onSelect,
  note,
}: {
  text: string;
  findings: Finding[];
  /** Dismissed and grouped findings keep their highlight, faded. */
  faded?: ReadonlySet<string>;
  selected?: string | null;
  onSelect?: (id: string) => void;
  /** A short line above the article, for example "AI revision · Dec 1, 2:02 PM". */
  note?: React.ReactNode;
}) {
  // The headline is shown as the title; drafts without one start straight with the text.
  const { headline, body, unlocated } = locateDraft(text, findings);
  const view = (segment: Segment) => (
    <SegmentView key={segment.start} segment={segment} faded={faded} selected={selected} onSelect={onSelect} />
  );
  const flagged = unlocated.filter((finding) => finding.tone !== "supported" && !faded.has(finding.id));

  return (
    <article className="mx-auto w-full max-w-[40rem]">
      {note && <p className="mb-3 text-[13px] text-muted-foreground">{note}</p>}
      {headline && <h1 className="mb-7 font-serif text-[2.1rem] font-semibold leading-tight tracking-[-0.01em]">{headline.map(view)}</h1>}
      <div className="whitespace-pre-wrap break-words font-serif text-[19px] leading-[1.8] text-article">
        {body.map(view)}
      </div>
      {flagged.length > 0 && (
        <p className="mt-8 border-t border-border pt-4 text-[13px] text-muted-foreground">
          {flagged.length === 1 ? "1 finding isn\u2019t" : `${flagged.length} findings aren\u2019t`} located in the text. See the side panel.
        </p>
      )}
    </article>
  );
}

function SegmentView({ segment, faded, selected, onSelect }: { segment: Segment; faded: ReadonlySet<string>; selected?: string | null; onSelect?: (id: string) => void }) {
  let content: React.ReactNode = segment.text;
  if (segment.mark) content = <Highlight finding={segment.mark} faded={faded.has(segment.mark.id)} styles={MARK_STYLE} selected={selected} onSelect={onSelect}>{content}</Highlight>;
  if (segment.claim) content = <Highlight finding={segment.claim} styles={CLAIM_STYLE} selected={selected} onSelect={onSelect}>{content}</Highlight>;
  return <>{content}</>;
}

function Highlight({
  finding,
  faded,
  styles,
  selected,
  onSelect,
  children,
}: {
  finding: Finding;
  faded?: boolean;
  styles: Record<Tone, string>;
  selected?: string | null;
  onSelect?: (id: string) => void;
  children: React.ReactNode;
}) {
  return (
    <mark
      data-finding={finding.id}
      title={faded ? `${LABEL[finding.tone]}, set aside` : LABEL[finding.tone]}
      onClick={(event) => {
        event.stopPropagation();
        onSelect?.(finding.id);
      }}
      className={cn(
        "bg-transparent text-inherit",
        styles[finding.tone],
        faded && "decoration-1 decoration-muted-foreground/40",
        onSelect && "cursor-pointer",
        // A tint rather than an outline, so a highlight split across lines reads as one.
        selected === finding.id && "bg-running-bg",
      )}
    >
      {children}
    </mark>
  );
}
