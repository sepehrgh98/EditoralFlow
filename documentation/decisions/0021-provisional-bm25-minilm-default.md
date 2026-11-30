---
title: ADR 0021 - Provisional BM25 and MiniLM default
summary: Use BM25 with MiniLM reranking as the provisional retrieval default and gate it on its SciFact dev scores.
status: accepted
updated: 2026-11-29
---

# ADR 0021: Provisional BM25 and MiniLM default

- **Status:** Accepted
- **Date:** 2026-11-29

## Context

ADR 0020 selects the lowest-cost option within one percentage point of the best recall@3. Five retrieval configurations finished the ablation. The BGE Base reranker run stopped after 150 of 300 claims because the laptop was heating up.

## Options considered

1. BM25 with MiniLM reranking, at 89.07% recall@3 and 186.9 ms per claim.
2. Hybrid with MiniLM reranking, at 90.03% recall@3 and 201.3 ms per claim.
3. Keep BM25 as default until the BGE Base row is complete.

## Decision

Use BM25 with MiniLM reranking provisionally. Its recall@3 is 0.96 percentage points below the best completed result, and it is the fastest of the completed options within the one-point window. Revisit the choice after measuring the BGE Base row.

## Consequences

- CI checks the default against its retrieval baseline and caches MiniLM weights. The default uses a BM25 candidate index and has no Qdrant fingerprint to cache.
- The full Claude scorecard remains the historical verifier and end-to-end baseline. The paid dev-100 comparison is deferred until after Phase 3.
