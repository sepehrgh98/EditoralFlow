---
title: ADR 0036 - Filter citations and editorial findings
summary: Keep evidence selected by the existing proof critic, filter obvious false findings in code, and use one finding critic pass per nonempty saved-review section.
status: accepted
updated: 2026-12-05
---

# ADR 0036: Filter citations and editorial findings

- **Status:** Accepted
- **Date:** 2026-12-05

## Context

The Phase 6.5 live test found citations that did not bear on the claim and grammar and style findings that proposed edits to already-correct text.

## Options considered

1. Select the supporting citations in the existing proof call, filter findings in code, and use one fast critic pass on each nonempty saved-review section.
2. Address both problems through verifier and review-agent prompt changes alone.
3. Add a separate model call to review each citation or finding.

## Decision

The existing proof critic returns the numbers of the citations that establish the verdict. The graph keeps those citations in their original order, preserving the original paper and sentence index. Dropped citations stay in the proof trace. A decisive verdict with no valid selected evidence follows the existing retry and review path.

Grammar and style checks discard absent quotes and case- or whitespace-only changes. Optional house-rule applicability patterns run against the quoted passage. Saved reviews send the remaining findings and original sentences to the finding critic in one fast call per nonempty section. Quick check runs the code filters alone. If the critic is unavailable, a saved review keeps the code-filtered findings.

## Consequences

- The proof critic uses its existing model call. Each saved review can add up to two finding-critic calls.
- A pattern can rule out applicability. The editor and the model still apply rules that require context.
- Citation quality needs a full before-and-after run against the same claims and evidence labels. The dev-100 comparison is deferred.
- The phase outcome records measured precision and recall alongside scripted coverage of the filters.

See [ADR 0008](0008-citations-by-sentence-number.md), [ADR 0024](0024-self-correcting-claim-loop.md), and the [Phase 6.6 outcome](../phases/phase-6.6-answer-quality.md#outcome).
