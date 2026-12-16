import { Fragment, type ReactNode } from "react";

/**
 * The small part of Markdown that model answers use inline: **bold**, *italic* and web links.
 * Outside content can influence an answer, so only http(s) links work, and the address that
 * opens is always the text shown. Everything else stays plain text and can never inject HTML.
 */
const EMPHASIS = /(\*\*[^*\n]+\*\*|\*[^*\s][^*\n]*\*)/u;
const LINK = /\[([^[\]\n]+)\]\((https?:\/\/[^\s()<>]+)\)|https?:\/\/[^\s()<>[\]"]+/giu;

function webAddress(text: string): string | null {
  try {
    const url = new URL(text);
    const web = url.protocol === "https:" || url.protocol === "http:";
    return web && !url.username && !url.password ? url.href : null;
  } catch {
    return null;
  }
}

function formatLinks(text: string): ReactNode[] {
  const nodes: ReactNode[] = [];
  let end = 0;
  for (const match of text.matchAll(LINK)) {
    const [whole, label, target] = match;
    // A sentence's punctuation is not part of a bare address.
    const source = target ?? whole.replace(/[.,;:!?'*]+$/u, "");
    const href = webAddress(source);
    if (!href) continue;
    nodes.push(
      text.slice(end, match.index),
      label && label !== source ? `${label}: ` : "",
      <a key={match.index} href={href} target="_blank" rel="noopener noreferrer" className="break-all text-running hover:underline">
        {href}
      </a>,
    );
    end = match.index + (target ? whole.length : source.length);
  }
  nodes.push(text.slice(end));
  return nodes;
}

export function formatInline(text: string): ReactNode[] {
  return text.split(EMPHASIS).map((part, index) => {
    if (part.startsWith("**") && part.endsWith("**") && part.length > 4) {
      return <strong key={index} className="font-semibold">{formatLinks(part.slice(2, -2))}</strong>;
    }
    if (part.startsWith("*") && part.endsWith("*") && part.length > 2) {
      return <em key={index}>{formatLinks(part.slice(1, -1))}</em>;
    }
    return <Fragment key={index}>{formatLinks(part)}</Fragment>;
  });
}

/** The same text without the markers, for plain-text places like notes. */
export function stripInline(text: string): string {
  return text.split(EMPHASIS).map((part) => {
    if (part.startsWith("**") && part.endsWith("**") && part.length > 4) return part.slice(2, -2);
    if (part.startsWith("*") && part.endsWith("*") && part.length > 2) return part.slice(1, -1);
    return part;
  }).join("").replace(LINK, (whole, label?: string, target?: string) => (label && target ? `${label}: ${target}` : whole));
}
