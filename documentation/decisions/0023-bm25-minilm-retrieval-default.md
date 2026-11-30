---
title: ADR 0023 - Confirm BM25 and MiniLM as the retrieval default
summary: The complete SciFact retrieval ablation confirms BM25 with MiniLM under the one-point recall rule.
status: accepted
updated: 2026-11-29
---

# ADR 0023: Confirm BM25 and MiniLM as the retrieval default

- **Status:** Accepted
- **Date:** 2026-11-29
- **Supersedes:** [ADR 0021](0021-provisional-bm25-minilm-default.md)

## Context

ADR 0021 selected BM25 with MiniLM provisionally while the hybrid BGE Base run was pending. The BGE Base row now covers all 300 SciFact dev claims, with retrieval metrics scored on the 188 claims with gold papers.

## Options considered

1. BM25 with MiniLM, with 89.07% recall@3.
2. Hybrid with MiniLM, with 90.03% recall@3.
3. Hybrid with BGE Base, with 87.65% recall@3.

## Decision

Keep BM25 with MiniLM as the default. Under ADR 0020's rule, it is the fastest configuration within one percentage point of the best recall@3, at 0.96 percentage points below hybrid with MiniLM. BGE Base reaches 96.12% recall@10 and falls outside the recall@3 window.

## Consequences

- The retrieval configuration and its CI baselines stay in place. The default uses a BM25 candidate index.
- The BGE Base latency was measured with one CPU thread and excluded cooldowns. Earlier MiniLM timings used the original benchmark settings.
- The Claude dev-100 comparison remains open.
