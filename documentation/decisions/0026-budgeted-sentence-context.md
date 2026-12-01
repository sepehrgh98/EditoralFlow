---
title: ADR 0026 - Budgeted sentence context
summary: The verifier receives the most relevant sentences (plus neighbours) from 5 retrieved papers within a token budget, ranked by the existing cross-encoder, instead of 3 whole abstracts.
status: accepted
updated: 2026-11-30
---

# ADR 0026: Budgeted sentence context

- **Status:** Accepted
- **Date:** 2026-11-30

## Context

The verifier reads 3 whole abstracts. Phase 3 showed relevant papers often sit just below the top 3, and whole abstracts add noise and tokens.

## Options considered

1. **Rank sentences from 5 papers with the cross-encoder; keep the best plus neighbours within a token budget.** **(chosen)**
2. Pass 5 whole abstracts.
3. Keep 3 whole abstracts.

## Decision

`ContextAssembler` scores each sentence against the claim with the configured cross-encoder, keeps the top sentences with one neighbour each side, groups them by paper in original order, and stops at `CONTEXT_TOKEN_BUDGET`. Numbering still maps to `(document, sentence index)`, so citation lookup (ADR 0008) is unchanged.

## Consequences

- More papers considered at similar cost.
- Dropping sentences may lower citation recall; the ablation measures it.
