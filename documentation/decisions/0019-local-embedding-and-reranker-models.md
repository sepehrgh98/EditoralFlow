---
title: ADR 0019 - Local embedding and reranker models
summary: Embeddings use BAAI/bge-small-en-v1.5 and reranking uses cross-encoder/ms-marco-MiniLM-L-6-v2, both run locally with sentence-transformers; bge-reranker-base is measured as an alternative.
status: accepted
updated: 2026-11-29
---

# ADR 0019: Local embedding and reranker models

- **Status:** Accepted
- **Date:** 2026-11-29

## Context

Meaning search needs an embedding model and reranking needs a cross-encoder. The development laptop overheated on a full local LLM run in Phase 2, so models must be light. ADR 0002 planned local open models via sentence-transformers.

## Options considered

1. **Small local models: bge-small-en-v1.5 and MiniLM-L-6 cross-encoder.** **(chosen)**
2. Larger local models (e.g. bge-base, bge-reranker-base) as defaults.
3. A paid embedding API.

## Decision

Embed with `BAAI/bge-small-en-v1.5` (384 dimensions, query prefix applied inside the retriever). Rerank with `cross-encoder/ms-marco-MiniLM-L-6-v2`. Both run on CPU through sentence-transformers. `BAAI/bge-reranker-base` is evaluated as an extra ablation row. Model names are settings.

## Consequences

- Free, offline, reproducible; light enough for the laptop.
- The MiniLM reranker is trained on web search, not science; the ablation shows whether it helps on SciFact.
- Changing the embedding model requires re-running `make embed` (a new collection).
