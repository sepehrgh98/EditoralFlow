---
title: Phase 4 design - Self-correcting verification
summary: Each claim branch becomes a loop - budgeted sentence context, verifier with confidence, a self-check of the cited proof, one query-rewrite retry - ending in a confidence gate that flags claims for review; to be measured with an ablation and an accuracy vs. coverage curve.
status: agreed
updated: 2026-11-30
---

# Phase 4: Self-correcting verification

## Goal

The checker stops trusting its first attempt. It checks its own proof, searches again once if the proof is weak, and says how sure it is. Every piece is measured, and a piece stays only if it earns its cost.

Human-in-the-loop is **not** in this phase. Phase 4 decides *which* claims need a human (the `needs_review` flag); Phase 5 pauses the graph and sends them to the editor.

## The claim loop

![Phase 4 claim loop](images/phase-4-claim-loop.png)

```mermaid
flowchart LR
    extract[Extract claims] -->|Send, one per claim| retrieve
    subgraph claim[Check one claim]
        retrieve[Retrieve<br/>search + rerank, top 5] --> assemble[Assemble context<br/>best sentences, token budget]
        assemble --> verify[Verify<br/>label, citations, confidence]
        verify --> critic[Self-check<br/>do cited sentences prove it?]
        critic --> holds{Proof holds?<br/>evidence on topic?}
        holds -->|no, 1 retry left| rewrite[Rewrite query<br/>2 alternatives, merged with RRF]
        rewrite --> retrieve
        holds -->|yes, or retry used| gate[Final gate<br/>low confidence or failed proof<br/>-> needs review]
    end
    gate --> collect[Collect] --> response[Response<br/>verdicts, quotes, flags]
    classDef new fill:#e7f1fb,stroke:#2f6fd0,stroke-width:2px
    class assemble,verify,critic,holds,rewrite,gate new
```

This is the graph's first cycle. A `retries` counter in `ClaimState` and a conditional edge after the self-check bound it to one extra round.

## The pieces

| Node | What it does | New / changed |
| --- | --- | --- |
| Retrieve | Current default search (BM25 + MiniLM reranker), now returning 5 papers | changed (k) |
| Assemble context | Scores every sentence of the retrieved papers against the claim with the existing cross-encoder; keeps the best sentences plus their neighbours, up to a token budget. Sentence numbers still map to the real paper and sentence index, so citations stay exact (ADR 0008) | new |
| Verify | Same verifier, plus a `confidence` between 0 and 1 in its structured answer; prompt version bumped | changed |
| Self-check | Fast-tier call that sees only the claim, the label and the cited sentences (not the papers, not the verifier's reasoning) and answers `holds: yes/no` with a one-line reason | new |
| Proof holds? | Routes to rewrite when the self-check fails, or when the verdict is *not enough info* and the evidence was off-topic (low reranker relevance), and a retry is left; otherwise to the final gate | new |
| Rewrite query | Fast-tier call that produces 2 alternative searches (synonyms, scientific terms); results of all queries are merged with Phase 3's `reciprocal_rank_fusion()` | new |
| Final gate | Confidence below the threshold, or a proof that still fails after the retry, gives *not enough info* with `needs_review=true` | new |

What the self-check adds over ADR 0008: ADR 0008 guarantees cited quotes are **real**. The self-check tests that they **prove** the verdict (e.g. evidence about adults cited for a claim about children).

## How it is measured

New on the scorecard:

- **Accuracy vs. coverage curve:** for every threshold, the share of claims answered and the accuracy on those. Computed from one run's stored confidences, no extra cost. The threshold is chosen from it.
- **Calibration:** reliability by confidence bin and expected calibration error (when it says 80%, is it right about 80% of the time?).
- **Retry rate, self-check rejection rate, needs-review rate**, and cost and latency per claim.

Ablation on dev-100, one piece added at a time:

| Version | On | Accuracy | Flip rate | Abstention | Needs review | Cost / claim | Time / claim |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Base | Historical checker using three full abstracts, prompt v2, and BM25 + MiniLM | | | | | | |
| + context | Budgeted sentences from 5 papers and prompt v3 | | | | | | |
| + self-check | Critic, no retry | | | | | | |
| + retry | The full loop | | | | | | |

A piece stays only if it raises accuracy without raising the flip rate, at an acceptable cost.

## Where the code goes

```
backend/app/
  agents/
    context.py           new: ContextAssembler (sentence scoring, neighbours, token budget, numbering map)
    critic.py            new: ProofCritic (self-check)
    query_rewriter.py    new: QueryRewriter (2 alternative queries)
    verifier.py          + confidence, prompt version 3
  models/fact_check.py   ClaimResult + confidence, needs_review, retries
  workflows/
    fact_check_state.py  ClaimState + context, critique, retries
    fact_check_graph.py  new nodes, conditional edge, retry bound
  core/config.py         CONTEXT_TOKEN_BUDGET, MAX_RETRIES=1, CONFIDENCE_THRESHOLD, FACT_CHECK_TOP_K=5
backend/evals/           curve, calibration, retry/critic rates, --ablation steps
frontend/                "needs review" badge on flagged claims
```

Unit tests use FakeLLM scripted answers to drive every route of the loop (pass, fail then pass, fail twice).

## Decisions

| # | Decision | Record |
| --- | --- | --- |
| 1 | Bounded self-correcting loop: self-check of the cited proof, at most one query-rewrite retry | [ADR 0024](../decisions/0024-self-correcting-claim-loop.md) |
| 2 | Verifier's stated confidence, measured for calibration; threshold chosen from the accuracy vs. coverage curve; asking 3 times stays a fallback | [ADR 0025](../decisions/0025-stated-confidence-and-review-threshold.md) |
| 3 | Token-budgeted sentence context from 5 papers, ranked by the existing cross-encoder | [ADR 0026](../decisions/0026-budgeted-sentence-context.md) |
| 4 | The Phase 3 Step 0 measurement is dropped; the ablation's Base row is the "before" number | This file |
| 5 | Human-in-the-loop stays in Phase 5; Phase 4 only sets `needs_review` | This file |
| 6 | Budget: about 4 paid dev-100 runs, roughly $5 of Claude credit; confirm cost before each paid run | This file |

## Commit plan

Present the design and wait for the owner’s approval before starting each commit. After committing, explain what changed module by module and pause.

| # | Commit | Visible result | Status |
| --- | --- | --- | --- |
| 1 | **Context assembler.** `ContextAssembler` with a token budget and numbering map; top_k 5 | Unit tests; a traced run shows the chosen sentences | done |
| 2 | **Confidence.** Verifier returns confidence; `confidence` and `needs_review` on results; prompt v3 | Confidence visible in API responses and traces | done |
| 3 | **Self-check.** `ProofCritic` node after verify | Critic verdicts in traces; tests for pass and fail | done |
| 4 | **Retry loop.** `QueryRewriter`, RRF merge, conditional edge, retry bound | Tests for every route of the loop | done |
| 5 | **Eval additions.** Curve, calibration, retry, critic and needs-review rates on the scorecard | `make eval` shows the new metrics | done |
| 6 | **Ablation.** `--ablation` steps, dev-100 runs (cost confirmed first) | Filled ablation table | runner done, dev-100 runs deferred |
| 7 | **Threshold, badge, baseline.** Pick the operating point from the curve, frontend badge, new baseline | Flagged claims marked in the UI | badge done, threshold and baseline deferred |
| 8 | **Docs.** current-state, roadmap, MAP, README results, phase Outcome | Implementation and remaining measurement gate documented | done |

The context assembler uses one token per UTF-8 byte as a conservative, provider-independent estimate for the rendered source block. The default budget is 4,096, including source titles, numbering and line breaks. The assembly span records the rendered block and maps its numbers to corpus document IDs and zero-based sentence indices.

Prompt version 3 asks how likely the selected label is to be correct on a scale of 0 to 1. A model-issued abstention keeps its stated confidence. The verifier reports zero when it has no source sentences or the citation guard discards its verdict. Claim results include `confidence` and `needs_review`, which defaults to false until the final gate flags a claim.

The proof critic runs after decisive verdicts and skips abstentions. The trace records whether the cited proof holds and the reason. The retry route uses that judgment to decide whether to search again.

The retry route uses the best raw sentence score from the original claim as its relevance signal. Empty assembled context or a score below `RERANKER_RELEVANCE_THRESHOLD` (zero by default for MiniLM) triggers a retry on an abstention. The graph reuses the original ranking and fuses it with both rewritten query rankings. The final gate flags rejected proof or an empty or off-topic abstention once no retry is available. It also flags confidence strictly below `CONFIDENCE_THRESHOLD` when configured. The cutoff is unset by default pending calibration. Results retain the last verifier confidence and the retry count.

The `claim_loop` evaluation uses the production per-claim graph directly on SciFact dev-100. The accuracy versus coverage curve sweeps observed confidence scores on decisive verdicts that passed the evidence checks, before applying the configured confidence cutoff. Calibration uses the last model answer per claim, including model abstentions and excluding attempts without a model answer. Critic rejection rate counts rejections across all critic calls. Both scorecard formats contain the curve and calibration bins.

The ablation runner is implemented and tested with scripted answers. Base uses the archived prompt and answer format from verifier v2. The context row adds prompt v3 along with budgeted sentences from five papers, so its delta covers all three changes. The following rows add self-check and retry separately. Each finished variant is saved so later invocations can resume from the same directory. Real dev-100 measurements are deferred at the owner’s request.

The Review UI displays a **Needs review** badge on flagged draft highlights, claim lists and selected claim evidence. The default confidence cutoff and new baseline remain pending until the measured dev-100 results are available.

## Done when

- The scorecard shows the accuracy vs. coverage curve and calibration, and the chosen threshold is recorded with its reason.
- The ablation shows what each piece adds and costs.
- The full loop beats Base on accuracy without a higher flip rate.
- Flagged claims show "needs review" in the app, and the docs explain every piece in plain English.

## Outcome

The verification workflow, eval runner, review badges, and documentation are in place on `phase-4`. Each claim gets sentence-level evidence from up to five papers, exact corpus citations, and a verifier confidence score. The critic checks the cited proof, and the graph can retry once with two rewritten searches. Review shows **Needs review** when the final gate flags a claim.

The eval runner produces accuracy versus coverage, confidence calibration, retry and rejection rates, review flags, latency, and estimated cost. Scripted FakeLLM tests exercise the loop and all four ablation versions. Completed ablation rows can be reused when a run resumes. See the [README commands](../../README.md#phase-4-verification-ablation).

**Phase 4 remains open.** Real dev-100 runs were deferred at the owner’s request. The results table is blank, the default confidence cutoff is unset, and the committed baseline is still the Phase 2 baseline. Once measurements are available, compare the full loop with Base on accuracy and flip rate, record the evidence for the chosen cutoff, and update the baseline.
