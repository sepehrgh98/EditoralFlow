---
title: ADR 0051 - Verdict overrides are precedents shown as hints
summary: A past override on a similar claim is quoted on the claim card. It never changes a verdict, because similar claims can say opposite things.
status: accepted
updated: 2026-12-16
---

# ADR 0051: Verdict overrides are precedents shown as hints

- **Status:** Accepted
- **Date:** 2026-12-16

## Context

Editors can override a claim's verdict when they approve a review. When a similar claim comes up later, the earlier decision is useful. It is not proof: evidence changes, and one correction does not make the next claim right or wrong.

The existing search could find similar claims, but the MiniLM reranker measures whether two texts are about the same thing, not whether they agree. On sample pairs, opposite claims ("more likely" and "less likely") scored 7.5 to 9.6, as high as rewordings.

## Options considered

1. Show the closest past override as a hint. **(chosen)**
2. Apply the past verdict to similar claims.
3. Turn repeated overrides into a learned preference, like dismissals.
4. Ask a model whether the two claims agree before showing a hint.

## Decision

An approval saves each changed verdict in `editor_precedents` with the claim text, the AI's verdict, the editor's verdict and the reason. It is written in the same transaction as the decision.

When an editor selects a claim, BM25 finds up to 20 candidates among their own past overrides and the reranker scores each pair in both directions. The lower score must be at least 4. The card shows one hint: the closest match, or the newest decision for the same claim.

The hint quotes the old claim in full, links to its review and says the wording may differ. The verdict, evidence and Approve count do not change. No language model is called.

## Consequences

- The cutoff was chosen on 17 pairs and then checked on 32 new ones with `make eval-precedents`: 16 of 17 expected hints shown, none on the 15 other pairs. The pairs are short and hand-written, so real claims may score differently.
- The cutoff belongs to the default reranker. Changing `RERANKER_MODEL` means checking it again.
- Opposite claims do get a hint, so the editor must read the quoted text.
- A rewording that shares no keywords with the old claim is not found.
- Overrides made before this change are not used, because decisions did not store the claim text.
- Guests and the demo admin save no precedents and see no hints.

See [ADR 0019](0019-local-embedding-and-reranker-models.md), [ADR 0049](0049-editor-only-memory-signals.md) and the [Phase 9 design](../phases/phase-9-editor-memory.md).
