/**
 * Same rule as the backend's `derive_title` (ADR 0035), for pages that read one review:
 * a short first line without a full stop is the headline, otherwise the first sentence,
 * cut to 80 characters at a word boundary.
 */
const MAX = 80;

export function deriveTitle(text: string): string {
  const stripped = text.trim();
  if (!stripped) return "Untitled draft";
  const [firstRaw, ...restLines] = stripped.split("\n");
  const first = firstRaw.trim().replace(/^#+/, "").trim();
  if (first && restLines.join("").trim() && first.length <= MAX && !first.endsWith(".")) return first;
  const flat = stripped.split(/\s+/).join(" ");
  const sentence = flat.split(/(?<=[.!?])\s/, 1)[0];
  if (sentence.length <= MAX) return sentence;
  let cut = sentence.slice(0, MAX - 1);
  if (cut.includes(" ")) cut = cut.slice(0, cut.lastIndexOf(" "));
  return cut.replace(/[ ,;:]+$/, "") + "…";
}

/** A draft's own headline line, if it has one, and the text after it. */
export function splitHeadline(text: string): { headline: string | null; body: string } {
  const stripped = text.replace(/^\s+/, "");
  const newline = stripped.indexOf("\n");
  if (newline === -1) return { headline: null, body: text };
  const first = stripped.slice(0, newline).trim().replace(/^#+/, "").trim();
  const body = stripped.slice(newline + 1).replace(/^\s+/, "");
  if (first && body.trim() && first.length <= MAX && !first.endsWith(".")) return { headline: first, body };
  return { headline: null, body: text };
}
