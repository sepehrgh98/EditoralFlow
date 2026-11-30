---
title: ADR 0020 - Hybrid retrieval with RRF and reranking
summary: BM25 and vector search are merged with hand-written Reciprocal Rank Fusion, optionally reranked by a cross-encoder, with one vector per paper; the default retriever is chosen by an ablation rule.
status: accepted
updated: 2026-11-29
---

# ADR 0020: Hybrid retrieval with RRF and reranking

- **Status:** Accepted
- **Date:** 2026-11-29

## Context

Phase 2 showed the gold paper is in the BM25 top 10 for 94% of claims but in the top 3 for only 85%. Word and meaning search fail in different ways, and their scores are on different scales.

## Options considered

1. **Hand-written RRF over BM25 and vector results, optional cross-encoder reranking, default chosen by measurement.** **(chosen)**
2. Weighted sum of normalised scores.
3. A framework's built-in hybrid search (e.g. LangChain).

## Decision

- `reciprocal_rank_fusion(lists, k=60)` merges ranked lists by position; `HybridRetriever` runs both searches concurrently and fuses their top 20.
- `RerankingRetriever` wraps any retriever, reranks 20 candidates and returns the best `k`.
- One vector per paper (title + abstract), not per sentence.
- The `RETRIEVER` setting selects `bm25`, `vector`, `hybrid`, `bm25_rerank` or `hybrid_rerank`. The default is the cheapest option whose recall@3 is within 1 point of the best in the ablation table.

## Consequences

- Each part's gain and latency cost is measured and documented.
- Fusion and reranking code is ours to explain; no framework dependency.
- Sentence-level vectors remain a possible next step if long abstracts are missed.
