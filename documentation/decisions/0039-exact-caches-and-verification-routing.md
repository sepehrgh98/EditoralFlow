---
title: Use exact caches and keep routing opt-in
summary: Reuse exact retrieval and proven verdicts, and keep strong-only verification as the default.
status: accepted
updated: 2026-12-05
---

# ADR 0039: Use exact caches and keep routing opt-in

- **Status:** Accepted
- **Date:** 2026-12-05

## Context

Retrieval and verification repeat work across reviews. Reusing a plausible-looking verdict can be costly if the underlying claim or evidence has changed.

## Options considered

1. Keep every check uncached and always verify on strong.
2. Reuse exact retrieval and verdict results and evaluate fast-first verification with escalation.
3. Reuse verdicts for semantically similar claims.

## Decision

Enable the exact Postgres caches when a database is configured. Retrieval entries expire after seven days and are keyed by query, settings and index version. Verdicts expire after 24 hours and are keyed by exact claim and evidence context, model settings, prompts and verification policy. Reuse only decisive verdicts that passed the proof and confidence checks, and rebuild citations from the original paper and sentence index in the current evidence. Cache misses and failures use the normal workflow. Semantic verdict matching stays out of the implementation.

Keep strong-only as the default. Routed verification escalates on low confidence, rejected proof, failed citation validation, or a Contradicted verdict. In the local Ollama comparison, routing matched strong-only on six standalone claims and two end-to-end claims, with a 50.4% lower estimated hosted cost per standalone claim. That sample is too small to establish the one-percentage-point accuracy margin required for rollout.

## Consequences

Repeat checks can avoid retrieval or model calls. Reviewers can opt in to fast-only or routed verification for comparisons. The [routing scorecard](../phases/phase-7-production-hardening.md#routing-comparison) records the scope and results. The savings estimate reflects local model token counts priced at the configured hosted rates.
