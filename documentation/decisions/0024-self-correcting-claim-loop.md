---
title: ADR 0024 - Self-correcting claim loop
summary: After verification, a fast-tier critic checks that the cited sentences prove the verdict; on failure or off-topic evidence the claim is searched again once with rewritten queries.
status: accepted
updated: 2026-12-05
---

# ADR 0024: Self-correcting claim loop

- **Status:** Accepted
- **Date:** 2026-11-30

## Context

The verifier answers in one shot. ADR 0008 guarantees cited quotes exist, but not that they prove the verdict, and a poor first search ends in "not enough info" with no second attempt.

## Options considered

1. **Critic on the cited proof plus at most one query-rewrite retry.** **(chosen)**
2. Unbounded retries until the critic passes.
3. No loop; tune the verifier prompt only.

## Decision

A `ProofCritic` (fast tier) sees only the claim, the label and the cited sentences and answers whether they prove the verdict. If it fails, or the verdict is "not enough info" with off-topic evidence, and no retry has been used, a `QueryRewriter` (fast tier) writes 2 alternative queries; results are merged with RRF and the claim is checked again. A `retries` counter in `ClaimState` bounds the loop to one retry. A proof that still fails becomes "not enough info" with `needs_review`.

### Phase 6.6 refinement

The existing critic also returns `evidence_sentences`, selecting from a numbered list of the verifier's citations. The workflow keeps only selected citations, in their original order, and records dropped citations in the proof trace. The selection numbers are local to the critic prompt. The citation always retains the original paper and sentence index from ADR 0008. A decisive verdict with no valid selected citation uses the same failure and retry path as a rejected proof.

## Consequences

- Catches real-but-irrelevant citations and some retrieval misses.
- Up to about 2x model calls for retried claims; measured per claim on the scorecard.
- The graph gains its first cycle; every route needs a FakeLLM test.
