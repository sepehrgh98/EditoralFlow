import { Fragment, type ReactNode } from "react";

/**
 * The small part of Markdown that model answers use inline: **bold** and *italic*.
 * Everything else stays plain text, so an answer can never inject links or HTML.
 */
const EMPHASIS = /(\*\*[^*\n]+\*\*|\*[^*\s][^*\n]*\*)/u;

export function formatInline(text: string): ReactNode[] {
  return text.split(EMPHASIS).map((part, index) => {
    if (part.startsWith("**") && part.endsWith("**") && part.length > 4) {
      return <strong key={index} className="font-semibold">{part.slice(2, -2)}</strong>;
    }
    if (part.startsWith("*") && part.endsWith("*") && part.length > 2) {
      return <em key={index}>{part.slice(1, -1)}</em>;
    }
    return <Fragment key={index}>{part}</Fragment>;
  });
}

/** The same text without the emphasis markers, for plain-text places like notes. */
export function stripInline(text: string): string {
  return text.split(EMPHASIS).map((part) => {
    if (part.startsWith("**") && part.endsWith("**") && part.length > 4) return part.slice(2, -2);
    if (part.startsWith("*") && part.endsWith("*") && part.length > 2) return part.slice(1, -1);
    return part;
  }).join("");
}
