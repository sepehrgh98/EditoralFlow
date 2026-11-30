---
title: Phase 3 design - Smarter search and a confident checker
summary: Fix the over-cautious verifier first, then add meaning search (bge-small + Qdrant), hybrid fusion with hand-written RRF and a cross-encoder reranker behind the existing Retriever interface; prove each part with an ablation table.
status: agreed
updated: 2026-11-29
---

# Phase 3: Smarter search and a confident checker

## Goal

**Find the right paper more often, and decide with confidence once it is found. Prove both with the Phase 2 exam.**

What the Phase 2 report card says:

| Finding | Number | Meaning | Fix in Phase 3 |
| --- | --- | --- | --- |
| The checker says "not enough info" when the evidence settles the claim | 12 of 18 verdict errors | The checker is too timid | Step 0: clearer verifier instructions |
| Oracle mode still abstains on claims the gold abstract settles | 15 claims | It is the checker, not the search | Step 0 |
| Gold paper missing from the top 3 | 15% of claims (recall@3 = 85.2%) | Search ranks it too low | Meaning search, hybrid, reranker |
| Gold paper in the top 10 | 94% of claims (recall@10 = 94.2%) | Usually found, just not near the top | The reranker targets this gap |

**Baseline to beat:** recall@3 85.2%, MRR 0.81, verdict accuracy 82 of 100.

**Out of scope:** query rewriting and a second search round (Phase 4); metadata filters (SciFact has no real metadata, moved to later); sentence-level search (only if the numbers ask for it).

## How a claim is checked after Phase 3

```mermaid
flowchart LR
    claim[Claim<br/>from the extractor] --> word[Word search<br/>BM25, top 20]
    claim --> meaning[Meaning search<br/>bge-small + Qdrant, top 20]
    word --> merge[Merge lists<br/>RRF]
    meaning --> merge
    merge --> rerank[Reranker<br/>reads 20, keeps best 3]
    rerank --> checker[Checker<br/>clearer rule for enough]
    checker --> verdict[Verdict<br/>label + citations]
    classDef new fill:#e7f1fb,stroke:#2f6fd0,stroke-width:2px
    class meaning,merge,rerank,checker new
```

Blue boxes are new or changed. The claim goes to both searches at once; their lists are merged; the reranker rereads the candidates next to the claim and keeps the best 3; the checker decides. Extraction, the subgraph, the API and the frontend do not change, because every search option implements `Retriever.search(query, k)`.

## Step 0: the checker fix

Only the verifier prompt and its version string change. The new instructions say when evidence is enough:

- **Supported** when a sentence states the claim, or something that directly implies it (same direction, same or clearly broader population).
- **Contradicted** when a sentence states the opposite, or a result that rules the claim out.
- **Not enough info** only when no sentence addresses the claim, or the evidence is about something genuinely different (population, outcome, intervention).
- Differences in wording, units or detail are not a reason to abstain.
- Two or three worked examples of each case, from the SciFact **train** split, never dev.
- Citations: cite every sentence that carries the evidence, and only those.

**Measured by** the verifier eval on dev-100, normal and oracle mode, same models as the baseline: accuracy, abstention rate, flip rate, citation precision/recall before and after.

**Risk:** pushed to decide, the checker may start guessing. If the flip rate rises, the fix went too far.

Prompt version 2 uses SciFact train claims 22 and 30 for supported, 2 and 58 for contradicted, and 15 and 17 for not enough info. The excerpts come from those claims’ associated abstracts in the SciFact corpus. The Claude app run reached 20 of 100 verifier cases before Anthropic rejected requests for insufficient credits. The full baseline-model comparison is deferred until the end of Phase 3. Local Ollama tests can exercise the workflow in the meantime.

## Meaning search: embeddings and Qdrant

A small model turns text into 384 numbers (its location on a map of meaning). Papers nearest to the claim, by cosine similarity, are the results.

**Fingerprint the library once** with `make embed` (`scripts/embed_corpus.py`):

1. Read the 5,183 SciFact papers; join title and abstract, as BM25 does.
2. Embed with `BAAI/bge-small-en-v1.5` (sentence-transformers, about 130 MB, CPU). Up to 512 tokens; longer abstracts are truncated. The embedder uses the optional `embeddings` dependency extra, so BM25-only installs and fake-based unit tests can use the base environment. A CPU smoke check returned normalized 384-dimensional vectors and ranked a paraphrase above an unrelated sentence (cosine 0.776 vs. 0.344).
3. Store each vector with its paper ID in a model-specific Qdrant collection. Search uses the stable alias `scifact__bge-small-en-v1.5` for the default model. The indexer switches the alias after a complete upload, so a rebuild keeps the previous index available while it runs.

**Search per claim:** embed the claim with the bge query prefix ("Represent this sentence for searching relevant passages: ", applied inside the retriever), ask Qdrant for the nearest 20, return `Passage` objects. Class: `VectorRetriever`.

| Where | How Qdrant runs |
| --- | --- |
| App (`make start`) | Qdrant service in `backend/docker-compose.yml`, data on a volume |
| Tests and CI | Qdrant local mode (same client, in-process, no server) |

To build the index, run `make data`, start Qdrant with `docker compose -f backend/docker-compose.yml up -d qdrant` (or `make start`), then run `make embed`. The command defaults to `http://localhost:6333` and accepts `--url`, `--model`, and `--corpus` via `ARGS`.

If the collection is missing at startup, the backend stops with "run `make embed` first". It never silently falls back.

Known weakness: meaning search can miss exact tokens (gene names, "IL-6", "40%"), which word search handles. Hence hybrid. One vector per paper, not per sentence: the exam grades papers, and the checker already picks sentences.

## Merging with Reciprocal Rank Fusion

Scores are in different units (BM25 12.4, cosine 0.83), so RRF uses positions only:

`score(paper) = Σ over lists of 1 / (60 + position in that list)`; a paper missing from a list gets nothing from it.

| Paper | Word position | Meaning position | RRF score | Merged |
| --- | --- | --- | --- | --- |
| B | 3 | 3 | 1/63 + 1/63 = 0.0317 | 1st |
| A | 1 | 8 | 1/61 + 1/68 = 0.0311 | 2nd |
| C | not listed | 1 | 1/61 = 0.0164 | 3rd |

`reciprocal_rank_fusion(lists, k=60)` is a pure, hand-written function, unit tested with this table. `HybridRetriever` runs both searches concurrently and merges their top 20. Tied scores retain first-seen order, starting with the BM25 list.

## Reranker

Meaning search embeds claim and paper separately. A cross-encoder reads them **together** and scores relevance, so it notices details like "in mice" vs. "in humans". Too slow for 5,183 papers, fine for 20.

| Model | Size | Role |
| --- | --- | --- |
| `cross-encoder/ms-marco-MiniLM-L-6-v2` | about 90 MB | Default, light on the laptop |
| `BAAI/bge-reranker-base` | about 1.1 GB | Extra ablation row: does a bigger reranker earn its cost? |

The small model is trained on web search, not science; the ablation measures whether it helps. `RerankingRetriever(inner, reranker, candidates=20)` wraps any retriever and returns the best `k` with the reranker score. It passes the claim and joined title and abstract as a pair, with ties retaining the first-stage ranking. The MiniLM model uses the same optional `embeddings` extra as the embedder.

## Switchable retriever and the ablation table

`RETRIEVER` setting and `--retriever` eval option: `bm25`, `vector`, `hybrid`, `bm25_rerank`, `hybrid_rerank`. `build_retriever(settings)` builds it at API startup and for retrieval-dependent eval stages. BM25 with MiniLM reranking is the provisional default. The CLI override takes precedence over the environment setting and is recorded in the scorecard.

`make dev` installs the optional model dependencies for local development. Set `RETRIEVER` to override the default. For Docker, set `RETRIEVER` in `backend/.env` and use `make rebuild` to install the model dependencies in the image. From the repository root, `make eval-retrieval ARGS="--retriever hybrid"` runs the free retrieval-only evaluation against the Qdrant index built by `make embed`.

| Retriever | Recall@1 | Recall@3 | Recall@10 | MRR | Verdict accuracy (dev-100) | Search time per claim |
| --- | --- | --- | --- | --- | --- | --- |
| bm25 (baseline) | 71.2% | 85.2% | 94.2% | 0.8088 | deferred | 0.1 ms |
| vector | 75.2% | 86.6% | 95.7% | 0.8400 | | 12.4 ms |
| hybrid | 75.1% | 88.5% | 95.3% | 0.8440 | | 12.2 ms |
| bm25_rerank | 75.4% | 89.1% | 94.1% | 0.8377 | | 186.9 ms |
| hybrid_rerank | 76.6% | 90.0% | 95.8% | 0.8534 | | 201.3 ms |
| hybrid_rerank, bge-reranker-base | pending | pending | pending | pending | | pending |

- Search columns use all 300 dev claims with no LLM. Retrieval metrics are scored on the 188 claims with gold papers. Mean search times on the development Mac with Docker Qdrant exclude model loading and index construction. The BGE Base row stopped after 150 claims because the laptop was heating up.

- Verdict accuracy (paid): BM25 after Step 0 and the top two search rows.
- **Default rule:** the cheapest option whose recall@3 is within 1 point of the best.

BM25 + MiniLM is the provisional default. It scored 89.07% recall@3 at 186.9 ms per claim, within 0.96 percentage points of hybrid + MiniLM at 90.03%. CI gates the default on 50 fixed dev claims against a matching sample baseline and caches the MiniLM weights. Manual CI runs use all 300 dev claims and the full retrieval baseline. See [ADR 0022](../decisions/0022-sampled-retrieval-gate.md). The default uses a BM25 candidate index and has no Qdrant fingerprints. Revisit the choice after the BGE Base row is measured. See [ADR 0021](../decisions/0021-provisional-bm25-minilm-default.md).

## Where the code goes

```
backend/
  app/
    agents/verifier.py         Step 0: new prompt + version string
    core/config.py             RETRIEVER, EMBEDDING_MODEL, RERANKER_MODEL, QDRANT_URL, RERANK_CANDIDATES
    retrieval/
      base.py, bm25.py         unchanged
      embeddings.py            Embedder (bge-small, query prefix, batching)
      vector.py                VectorRetriever (Qdrant)
      fusion.py                reciprocal_rank_fusion() + HybridRetriever
      rerank.py                CrossEncoderReranker + RerankingRetriever
      factory.py               build_retriever(settings)
    api/deps.py                uses build_retriever()
  scripts/embed_corpus.py      make embed
  evals/                       --retriever option; retrieval runner records retriever and search time
  tests/retrieval/             fusion table, fake embedder, local-mode Qdrant, reranker order
  docker-compose.yml           + qdrant service with a data volume
Makefile                       + embed, eval-ablation
```

Unit tests use a fake embedder (deterministic vectors), a fake reranker and FakeLLM. Indexing, model-based retrieval evaluations and app startup for model-based modes can download the local model weights on first use.

## Decisions

| # | Decision | Record |
| --- | --- | --- |
| 1 | Checker fix is Step 0 of Phase 3, measured before any search change | This file |
| 2 | Qdrant for vectors: Docker for the app, local mode for tests and CI | [ADR 0018](../decisions/0018-qdrant-vector-store.md) |
| 3 | Local models: bge-small embeddings, MiniLM cross-encoder reranker | [ADR 0019](../decisions/0019-local-embedding-and-reranker-models.md) |
| 4 | Hybrid search with hand-written RRF, optional reranking, one vector per paper; default chosen by the ablation rule | [ADR 0020](../decisions/0020-hybrid-retrieval-with-rrf-and-reranking.md) |
| 5 | Metadata filters moved out of Phase 3 (SciFact has no real metadata) | This file, roadmap |
| 6 | Provisional BM25 + MiniLM default and dedicated retrieval baseline | [ADR 0021](../decisions/0021-provisional-bm25-minilm-default.md) |

## Commit plan

One commit at a time: explain before, explain module by module after, then stop for the owner's go.

| # | Commit | Visible result | Status |
| --- | --- | --- | --- |
| 1 | **Checker fix.** New verifier prompt with train-split examples, version bump, verifier eval rerun in normal and oracle mode | Before/after: accuracy, abstention, flip rate, citation P/R | done (Claude comparison deferred to phase end) |
| 2 | **Embeddings.** `Embedder` with the bge query prefix; fake embedder for tests | Unit tests; similar sentences score high | done |
| 3 | **Qdrant and `make embed`.** Compose service, embed script, `VectorRetriever` | First meaning-search numbers via the retrieval eval | done |
| 4 | **Hybrid with RRF.** `reciprocal_rank_fusion()`, concurrent `HybridRetriever` | Worked-example test passes; hybrid numbers | done |
| 5 | **Reranker.** `CrossEncoderReranker`, `RerankingRetriever` | bm25_rerank and hybrid_rerank numbers with time per claim | done |
| 6 | **Retriever setting.** `RETRIEVER`, `build_retriever()`, API and eval CLI use it; startup error if fingerprints are missing | Switch search with one setting | done |
| 7 | **Ablation run.** `make eval-ablation`, every table row, verdict accuracy for the top rows | Five completed rows in the README | committed (BGE row pending, Claude comparison deferred) |
| 8 | **New default, baseline and CI.** Default by the rule, new baseline, CI caches model and fingerprints | CI gates on the new search | done (provisional default) |
| 9 | **Docs.** current-state, roadmap, MAP, phase Outcome | Phase 3 written up | done |

## Done when

- Recall@3 beats 85.2% on SciFact dev.
- Verdict accuracy beats 82 of 100, without a higher flip rate.
- The ablation table shows what each part adds and costs per claim.
- The app runs on the chosen default, CI gates on it, and the docs explain every part in plain English.

## Outcome

Implementation is complete on `phase-3`. The backend supports BM25, vector, hybrid, BM25 with reranking, and hybrid with reranking. Verifier prompt version 2 uses six SciFact train cases. The Qdrant indexing command published all 5,183 paper vectors, and `make check` passed with 221 tests.

| Completion criterion | Outcome |
| --- | --- |
| Recall@3 above 85.2% | Met. Provisional BM25 + MiniLM scored 89.07% at 186.9 ms per claim. Hybrid + MiniLM scored 90.03% at 201.3 ms. |
| Verdict accuracy above 82% without a higher flip rate | Pending. Anthropic rejected requests for insufficient credits after 20 of 100 verifier cases. The full dev-100 comparison with the original Claude models is deferred. |
| Ablation shows the effect and latency of each component | Five of six rows completed. The BGE Base run stopped at 150 of 300 claims after the laptop heated up. |
| App default, retrieval gate and documentation | The provisional default passed a local MiniLM smoke test, and the new gate rejected the old BM25-only scorecard in a local check. The updated Docker backend image and hosted pull-request gate still need verification. |

For the Checker comparison, rerun verifier prompt version 2 with BM25 and the Phase 2 Claude configuration, then compare retrieved and gold-abstract results to the historical scorecard. Record accuracy, abstention, flip rate, and citation precision and recall before evaluating verdicts with the strongest retrieval configurations. Confirm API cost and obtain approval before the paid run.
