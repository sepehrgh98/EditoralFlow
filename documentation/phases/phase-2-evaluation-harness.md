---
title: Phase 2 design - Evaluation harness
summary: Measure how good the fact-checker is, step by step, against SciFact's answer key; record a baseline; fail CI when retrieval gets worse.
status: agreed
updated: 2026-12-16
---

# Phase 2: Evaluation harness

## Goal

Right now nobody knows how good the fact-checker is. When a prompt, model or search changes, we can't tell whether it got better or worse. Phase 2 gives it an **exam with an answer key**, a **report card** after every run, and a **saved baseline** to compare against, so quality changes are visible like any other change.

Effort follows the product's promise:

| Part | How deeply it is evaluated |
| --- | --- |
| Fact-check (extract, retrieve, verify, cite) | Deeply, step by step |
| Grammar agent | Lightly, with errors planted on purpose |
| Style agent | Not scored until Phase 5 (no ground truth for "better style" yet) |
| Review graph as a whole | Structurally, by the existing tests; cost and latency on the scorecard |

## Each step gets its own exam

A single end-to-end score can say a result got worse but not *why*. Each step is graded separately, so a drop points to its cause.

```mermaid
flowchart LR
    subgraph app[The app, unchanged]
        ext[Extract claims] --> ret[Retrieve<br/>BM25] --> ver[Verify<br/>label + cited sentences]
        gram[Grammar agent]
    end
    ext -.grades.-> e1[Extraction eval<br/>LLM judge]
    ret -.grades.-> e2[Retrieval eval<br/>no LLM]
    ver -.grades.-> e3[Verdict + citation eval]
    gram -.grades.-> e4[Grammar eval]
    e1 & e2 & e3 & e4 --> card[Scorecard<br/>+ cost and latency]
    card --> base[baseline.json]
    card --> ci[CI gate<br/>retrieval only]
    card --> ls[LangSmith experiment<br/>optional]
```

### Oracle mode

When a verdict is wrong, either retrieval brought the wrong abstract or the verifier misread the right one. **Oracle mode** hands the verifier the gold abstract straight from the answer key, skipping retrieval. It exists only in the eval; the product never uses it.

| Normal mode | Oracle mode | Meaning |
| --- | --- | --- |
| Bad | Good | Retrieval is the weak link (Phase 3 targets it) |
| Bad | Bad | The verifier is the weak link (prompt or model) |

## Datasets

| Dataset | Source | Gives us | Used by |
| --- | --- | --- | --- |
| SciFact dev | `claims_dev.jsonl`, about 300 claims | Gold abstract(s), gold rationale sentence numbers, gold label (SUPPORT, CONTRADICT, or none = not enough info) | Retrieval, verdict, citations |
| Assembled paragraphs | Built by us: 15 to 20 short paragraphs mixing SciFact claims with filler and opinion sentences | Which sentences hold checkable claims, and each claim's gold verdict | Extraction, end-to-end |
| Grammar injected errors | Seeded script plants known mistakes (agreement, tense, articles, spelling) in clean abstract sentences | Position and fix of every planted error | Grammar |

Rules:

- **No tuning on dev.** If prompts get tuned against the scorecard, the SciFact train split is the tuning set and dev stays the report set.
- **Every dataset is a committed file or a seeded script**, so any number can be reproduced.
- **dev-100:** a fixed 100-claim sample (chosen once with a seed) for quick local runs, about 25 minutes with local models instead of an hour.

The committed sample IDs were selected once with Python 3.12 using `Random(42).sample(sorted(dev_ids), 100)` and stored in ascending order. With SciFact installed via `make data`, run `uv run python -m evals datasets` from `backend/` to see the label counts for both sets.

The committed paragraph set contains 16 short paragraphs with two SciFact dev claim occurrences each. Sentence entries mark checkable claims by SciFact ID and record their gold label. The other sentences are opinions, transitions, or questions.

The grammar set uses seed 42 to select and shuffle 16 single-edit examples and four clean controls from reviewed SciFact abstract sentences. Each error category has four examples. After `make data`, regenerate the committed file from `backend/` with `uv run python -m scripts.make_grammar_cases`.

## Metrics

| Step | Metric | Plain question | LLM? |
| --- | --- | --- | --- |
| Retrieve | Recall@1, @3, @10 | What share of gold abstracts are in the top 1, 3, 10? | No |
| Retrieve | MRR | On average, how high is the gold abstract ranked? | No |
| Verify | Accuracy, macro-F1 | How often is the label right, weighting the three labels equally? | Yes |
| Verify | Confusion matrix | Which labels get mixed up? | Yes |
| Verify | Flip rate | How often is *supported* given for *contradicted*, or the reverse (the worst error)? | Yes |
| Verify | Abstention rate | How often is *not enough info* given? | Yes |
| Cite | Citation precision, recall | Are cited sentences the gold rationale sentences, and are all of them found? | Yes |
| Extract | Claim recall, precision | Is every checkable claim extracted, and nothing else? An LLM judge matches extracted to gold claims. | Judge |
| End-to-end | Paragraph verdict accuracy | From raw text, does each gold claim end with the right label? | Yes |
| Grammar | Error recall, precision | Are planted errors found, and how many are invented? | Yes |
| All | Cost and latency per claim | Dollars and seconds, from existing `Usage` records | No |

Retrieval scores average over claims with gold abstracts. A miss contributes zero to recall and MRR. MRR uses the rank of the first gold abstract returned.

Verdict accuracy and abstention use all claims. Macro-F1 averages all three labels, assigning zero to a label absent from both gold and predictions. The confusion matrix uses gold labels as rows and predictions as columns. Flip rate uses claims whose gold label is supported or contradicted.

Citation precision and recall compare unique (abstract ID, sentence index) pairs against the supplied gold rationale sentences. Rates with a zero denominator return zero.

**The LLM judge** does one narrow job: "does extracted claim A mean the same as gold claim B?" It uses the strong tier at temperature 0 and is spot-checked by hand on 20 pairs before its numbers are trusted; the agreement rate is recorded.

The judge agreed with all 20 hand-labeled pairs in the initial spot check using Ollama `qwen3:14b`, judge prompt version 1, temperature 0, seed 42, and thinking disabled. The pairs and the recorded agreement live in `backend/evals/data/`. Run `uv run python -m evals check-judge` from `backend/` to repeat the check with the configured model.

Matching uses each extracted claim and each gold claim at most once. Extraction precision and recall use the total counts across the selected paragraphs. End-to-end verdict accuracy divides correct verdicts by all gold claim occurrences, including gold claims the graph missed.

Grammar matches a reported issue when replacing its exact source text with its suggestion restores the clean sentence at the planted edit. Each planted edit earns credit once. All reports count toward the precision denominator, including duplicates and reports on clean controls. Review unmatched reports for other valid edits.

## How it runs

```
make eval-retrieval          # all ~300 dev claims, seconds, no LLM
make eval                    # all stages (verifier uses dev-100)
make eval ARGS="--limit 2"   # quick smoke run
make eval-compare            # this run vs. baseline.json
```

- Each run writes `backend/evals/results/<date>-<run-id>/scorecard.json` (machines, CI) and `scorecard.md` (readable table, with every wrong answer listed underneath).
- Each run records its **configuration**: model names, prompt versions, retriever, dataset, sample size, git commit.
- `backend/evals/benchmarks/baselines/baseline.json` is the committed last-known-good scorecard. `make eval-compare` shows each metric against it and fails when a metric drops more than its margin. An intended improvement re-runs and commits the new baseline in the same pull request.
- `--langsmith` also uploads the run as a LangSmith **experiment** (dataset, examples, scores) for side-by-side comparison and click-through to traces. Opt-in; our own files stay the source of truth.
- Temperature 0 and a fixed seed with Ollama. Anthropic uses provider sampling defaults because [Claude Sonnet 5.5 rejects sampling overrides](https://platform.claude.com/docs/en/models/sonnet-5-5/overview). Margins are wide enough that normal run-to-run noise does not fail the build.

The first BM25 baseline searched all 300 dev claims and scored the 188 with gold abstracts. It recorded recall@1 of 0.7123, recall@3 of 0.8515, recall@10 of 0.9418, and MRR of 0.8088 over the top 10 results. Run `make data` once, then `make eval-retrieval` from the repository root. The JSON scorecard lists claims where at least one gold abstract was missing from the top 10.

Run `uv run python -m evals run verifier` from `backend/` with a configured model. Add `--limit 2` for a smoke run on the first two dev-100 claims. The JSON scorecard includes normal verdict scores for the entire sample and a paired normal/oracle comparison on claims with gold evidence. Both paired modes average per-claim citation precision and recall against the union of gold rationale sentences. The scorecard lists verdict and citation mismatches by claim ID and records the prompt version, provider, model, sampling settings and BM25 depth.

From `backend/`, run `uv run python -m evals run extraction` for the extractor or `uv run python -m evals run e2e` for the full fact-check graph. Add `--limit 1` to either command to score the first paragraph. Both write JSON scorecards with claim-level errors.

From `backend/`, run `uv run python -m evals run grammar` for all 20 cases or add `--limit 5` for a smoke run. The JSON scorecard reports precision, recall, counts by error type, missed edits, and unmatched issues.

`make eval` produces one combined scorecard. `ARGS="--limit N"` caps each model-based stage at its first N examples and leaves retrieval on the full dev split. `make eval-compare` compares the latest result by default. Set `ARGS="--scorecard /absolute/path/to/scorecard.json"` to review a saved run, or `ARGS="--stage retrieval"` to compare only retrieval. The initial four retrieval metrics allow an absolute drop of 0.01. A larger drop or a missing baseline metric exits with status 1.

`make eval ARGS="--langsmith"` publishes the benchmark inputs, references, outputs and scores after the local JSON and Markdown files are written. Runs with the same examples reuse the LangSmith dataset, so they can be compared there. The upload path replays saved outputs in LangSmith without making additional model calls.

### Local Evaluation panel

Start the backend with `make dev` and open the frontend's **Evaluation** tab. The smoke test limits each model-based stage to two examples. The full run uses the complete evaluation datasets. Both search the full SciFact dev split. The panel shows stage progress, an elapsed time and stage estimate, the estimated spend so far (in total and per stage, from list prices; local Ollama runs show $0), completed stage scores, case details, and downloadable JSON and Markdown. Run history shows each run's total spend. Select a run from newest-first history to review it.

The local development app serves a loopback-only evaluation API ([ADR 0017](../decisions/0017-local-evaluation-panel.md)). One panel run can be active at a time. The evaluator reports progress after each example and saves results after each stage under `backend/evals/results/panel/`. Cancelled and interrupted runs retain completed results. The container and production app factory continue to serve the product API.

### In CI

Unit tests cover the metric functions using pure maths and fake model responses.

On pull requests targeting `main`, CI runs the **full retrieval eval** on all dev claims and compares it with the committed baseline. It runs when an eligible PR opens, reopens, receives new commits, or is retargeted to `main`. The job writes a scorecard to an explicit path and compares that run with the retrieval section of the baseline. A drop beyond the allowed margin fails the gate.

LLM evals run only locally for now. A paid Claude run in CI is deferred.

## Where the code goes

The harness sits beside the app. The app never imports from `evals/`; the evals import the real agents and graphs, so what ships is what gets tested.

```
backend/
  app/                      unchanged, except prompts get a version string
  evals/
    __main__.py             CLI: python -m evals run retrieval|verifier|extraction|e2e|grammar
    core/datasets.py             SciFact dev, dev-100, paragraphs, grammar cases
    core/metrics.py              pure functions: recall@k, MRR, F1, confusion, flip rate, citation P/R
    core/judge.py                the one LLM judge (claim matching)
    runners/
      retrieval.py          Retriever only
      verifier.py           verifier, normal and oracle mode
      extraction.py         claim extractor + judge
      end_to_end.py         full fact-check subgraph on paragraphs
      grammar.py            grammar agent on injected errors
    core/report.py               scorecard.json + scorecard.md, compare against baseline
    core/langsmith_upload.py     optional experiment upload
    data/
      paragraphs.jsonl      assembled paragraphs (committed)
      grammar_cases.jsonl   built by scripts/make_grammar_cases.py (seeded)
      dev100_ids.json       fixed sample
    benchmarks/baselines/baseline.json
    results/                git-ignored, except runs we choose to keep
  tests/evals/              unit tests for metrics, datasets and report
```

`metrics.py` is plain maths with no LLM, so it gets real unit tests; the runners are thin loops that call the app and pass results to those functions.

## Decisions

| # | Decision | ADR |
| --- | --- | --- |
| 1 | Own eval runner, with optional LangSmith experiments (replaces Langfuse from ADR 0002) | [0013](../decisions/0013-own-eval-runner-with-langsmith-experiments.md) |
| 2 | Step-wise evaluation with oracle mode, and one narrow, spot-checked LLM judge | [0014](../decisions/0014-step-wise-evaluation.md) |
| 3 | CI runs the free retrieval eval on pull requests targeting `main` against a committed baseline. LLM evals run locally | [0015](../decisions/0015-ci-eval-gate.md), [0016](../decisions/0016-retrieval-gate-on-pull-requests-to-main.md) |
| 4 | Fact-check evaluated deeply, grammar lightly, style not scored until Phase 5 | This file (Goal) |

## Commit plan

One commit at a time: explain before, explain module by module after, then stop for the owner's go.

| # | Commit | Visible result | Status |
| --- | --- | --- | --- |
| 1 | **Datasets.** `evals/` package, SciFact dev loader, fixed dev-100 sample, tests | `python -m evals datasets` prints counts per label | done |
| 2 | **Metrics.** `metrics.py`: recall@k, MRR, accuracy, macro-F1, confusion, flip rate, abstention, citation P/R, with unit tests | Tests pass on hand-made examples | done |
| 3 | **Retrieval eval and first baseline.** Runner, scorecard writer, `make eval-retrieval` | First real number: BM25 recall@3 on SciFact dev | done |
| 4 | **Verifier eval with oracle mode and citations.** Prompt version strings added to agents | Verdict and citation scores, normal vs. oracle | done |
| 5 | **Paragraphs, extraction and end-to-end evals.** Paragraph file, the judge, both runners | Claim recall/precision and end-to-end accuracy | done |
| 6 | **Grammar eval.** Seeded error-injection script and runner | Grammar recall/precision | done |
| 7 | **Scorecard, compare and LangSmith.** Markdown report, `make eval-compare`, `--langsmith` | Readable scorecard and a LangSmith experiment | done |
| 8 | **CI gate.** Retrieval eval in GitHub Actions against the baseline, only on pull requests targeting `main` | Red build if search gets worse | done |
| 8a | **Local Evaluation panel.** Live progress, cancellation, saved history, stage results and downloads | Inspect active and past evaluation runs in the frontend | done |
| 8b | **Spend per run.** Count every LLM call's estimated cost per stage; show it live in the panel, in run history and on the scorecard | "Spent so far: $X" while a run is going | done |
| 9 | **Full baseline run and docs.** Run everything, commit `baseline.json`, update `current-state.md`, roadmap, README results table, MAP | Phase 2 scorecard in the repo | done |

## Done when

- `make eval` runs every eval and writes a scorecard readable in two minutes.
- Each fact-check step has its own score, and oracle mode shows whether retrieval or the verifier is the weak link.
- A committed baseline exists, and CI fails when retrieval quality drops.
- Any wrong verdict on the scorecard can be traced back to its inputs (and to LangSmith, if enabled).
- The docs explain every metric in plain English.

## Outcome

Phase 2 finished on 2026-11-29. Commits 1 to 9 are done. The full baseline in `backend/evals/benchmarks/baselines/baseline.json` comes from a Claude run (Sonnet 5.5 for verdicts and the judge, Haiku 5.5 for extraction and grammar) at an estimated cost of $1.31. The README has the results table.

What the numbers show:

- **The verifier is too cautious.** It got 82 of 100 verdicts right. Twelve of the 18 errors were "not enough info" when the evidence settled the claim. Three were flips and three found support where the gold label is not enough info.
- **Oracle mode points at the verifier, not retrieval.** Given the gold abstracts, it still abstained on 15 claims that the abstract settles, and paired accuracy was slightly lower (75.7%) than with retrieved abstracts (78.6%). A clearer verifier prompt on when evidence is enough is the cheapest improvement.
- **Retrieval caps the rest.** The gold abstract is missing from the top 3 for 15% of claims. Phase 3 (hybrid retrieval and reranking) targets this.
- **Citations are loose, not wrong.** With gold abstracts, the verifier never cited a wrong paper. It cited neighbouring sentences or skipped one of several gold sentences, which keeps sentence-level citation precision near 50%.
- **Extraction misses are mostly granularity.** Two of three errors split one gold claim into two finer claims, and one extracted a sentence the answer key does not mark as a claim.
- **The claim judge matches all 20 hand-labelled pairs on Sonnet 5.5** ([judge_agreement.json](../../backend/evals/data/judge_agreement.json)).

Changes during the phase: the CI gate runs on the full SciFact dev retrieval split rather than a subset ([ADR 0016](../decisions/0016-retrieval-gate-on-pull-requests-to-main.md)), the local Evaluation panel was added (commit 8a, [ADR 0017](../decisions/0017-local-evaluation-panel.md)), and every run records its estimated spend (commit 8b). The baseline was produced with Claude because the local 14B model overheated the development laptop on a full run.
