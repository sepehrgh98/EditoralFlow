---
title: Outside content informs assistant answers separately from paper evidence
summary: Label and link connected-app items as outside context and keep fact-check evidence scoped to the paper library.
status: accepted
updated: 2026-12-07
---

# ADR 0047: Outside content informs assistant answers separately from paper evidence

- **Status:** Accepted
- **Date:** 2026-12-07

## Context

Connected mail and documents may help answer an editor's question. Treating them as paper evidence would make saved-review verdicts harder to interpret and break the meaning of sentence-number citations.

## Options considered

1. Give outside items their own references in the assistant. Keep fact-check verification and paper citations on the existing corpus path.
2. Add outside results to the fact-check evidence set and let the verifier cite them.

## Decision

Wrap outside results as untrusted data with the shared prompt boundary. Remove hidden control characters, cap each result at 20,000 characters, and screen its text with the existing instruction detector. Show warnings under the answer with the app name. Suppress traces for connected turns and follow-ups that replay outside context. Save the final answer, its references and warnings, and usage metadata. The transient outside tool results stay out of stored chat and the call ledger.

Give an outside item its own label and a link supplied by the tool result. Paper citations keep the `[paper:sentence]` format and resolve only against the corpus. In turns where outside tools were offered, direct paper references must also match paper sentences seen in that turn. A connector read never populates the paper citation map or the verifier's evidence set.

## Consequences

Editors can tell what came from an app and open the original item. The existing fact-check evidence and evaluation stay comparable. A connector that returns no supported item link can still supply labelled app context.
