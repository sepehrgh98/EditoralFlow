import { apiRequest, type Citation } from "@/app/(app)/reviews/reviews-api";

/** Read-only Library endpoints over the Phase 6 tools layer (ADR 0035). */
export type SourceMatch = { doc_id: string; title: string; score: number };
export type Paper = { doc_id: string; title: string; sentences: Citation[] };
export type StyleRule = { rule_id: string; title: string; text: string };

export function searchSources(query: string, signal?: AbortSignal) {
  const params = new URLSearchParams({ q: query, k: "10" });
  return apiRequest<{ matches: SourceMatch[] }>(`/library/sources?${params}`, { signal }, "Search failed.");
}

export function getPaper(docId: string, signal?: AbortSignal) {
  return apiRequest<Paper>(`/library/papers/${encodeURIComponent(docId)}`, { signal }, "The paper could not be loaded.");
}

export function listStyleRules(signal?: AbortSignal) {
  return apiRequest<{ rules: StyleRule[] }>("/library/style-rules", { signal }, "The style guide could not be loaded.");
}

/** Where a quote's paper opens, with its sentence highlighted. */
export function paperHref(docId: string, sentenceIndex?: number) {
  const base = `/library/papers/${encodeURIComponent(docId)}`;
  return sentenceIndex === undefined ? base : `${base}?s=${sentenceIndex}`;
}
