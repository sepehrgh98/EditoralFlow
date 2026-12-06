---
title: Phase 6.6 design - Answer quality
summary: Proposed fixes for the three answer-quality problems found in the second Phase 6.5 live test - the assistant re-checking instead of reading the review, weak extra citations, and style and grammar false positives - each measured on the eval before and after.
status: agreed
updated: 2026-12-05
---

# Phase 6.6: Answer quality

## Goal

Make the AI's answers trustworthy enough to show strangers. The second Phase 6.5 live test on local Ollama models found three problems (see the [roadmap](../product/roadmap.md#answer-quality-follow-ups-phase-66-next)). This phase fixes each one, and proves the fix with a number, before Phase 7 puts the app on a public URL.

**Rule for every fix:** prefer a check in code over a longer prompt. Code checks are free, predictable and testable. Prompt changes come second, and model calls third.

| Problem | Fix in one line | Measured by |
| --- | --- | --- |
| The assistant re-checks a claim and contradicts the saved review | Give it the saved findings up front, and flag any disagreement in code | Assistant eval, new "why" cases |
| Extra citations that don't bear on the claim | The proof critic marks which cited sentences carry the evidence; the rest are dropped | Citation precision on SciFact dev-100 |
| Style and grammar findings that aren't errors | Code drops findings that change nothing, can't be found, or break a rule's own check; one critic pass on the rest | Grammar and style evals, with the live-test cases added |

## 1. The assistant reads the review first

**What happened.** Asked "why is this claim marked contradicted?", the assistant called `check_claims`, got a different result from a fresh check, and answered against the saved verdict with no quotes.

**Why.** The assistant has to choose to call `get_review`, and the local model chose the wrong tool. Even when it does call `get_review`, the saved evidence has no `[S1]` labels, so it can't cite it.

**Fix.**

- **Saved findings in the context.** When a question starts, the workflow reads the review in code and gives the model a compact list: each claim with its saved verdict, explanation and evidence sentences, each sentence with an `[S]` label like paper search results. The model no longer has to choose to look.
- **Prompt rule.** Answer questions about the review from the saved findings. Call `check_claims` only when the editor asks for a fresh check or the claim is not in the review.
- **Disagreement flagged in code.** If `check_claims` runs on a claim that matches a saved one and returns a different verdict, the tool result says so ("The saved review says contradicted; this fresh check says not enough info"). The answer must mention it, and the workflow appends a one-line note if the model leaves it out. The saved verdict is never silently replaced.

**Proof.** Five new assistant eval cases ask "why" about saved findings. Pass means: no `check_claims` call, the stated verdict matches the saved one, and at least one valid citation from the saved evidence. One more case asks for a fresh check where the fresh result differs, and passes only if the answer says so.

## 2. Only citations that bear on the claim

**What happened.** For an obesity claim, the verifier cited two type 1 diabetes sentences, and one of them did not contradict the claim.

**Why.** The verifier is asked to cite "every sentence needed", and small models over-cite to be safe. The proof critic checks that the cited sentences *together* justify the verdict, so one good sentence lets a weak one through.

**Fix.**

- The proof critic, which already reads every cited sentence of a decisive verdict, also returns `evidence_sentences`: the ones that actually carry the evidence. Cited sentences outside that list are dropped from the result. No extra model call.
- If none remain, the critic's existing rejection path runs (retry once, then `not_enough_info` with `needs_review`), as in Phase 4.
- The verifier prompt gains one line: cite the fewest sentences that settle the claim, and never a sentence about a different population or condition.
- Dropped citations stay in the trace, so a wrong drop can be found.

**Proof.** Citation precision and recall on SciFact dev-100 against gold rationale sentences (the Phase 2 metric), before and after, with verdict accuracy and flip rate unchanged or better. Run on Ollama first. A hosted run needs the owner's OK with its estimated cost.

## 3. No false style and grammar findings

**What happened.** "Avoid all capitals" on text with no capitals, "missing preposition" on correct English, and a grammar finding whose own explanation said the sentence is correct.

**Fix, in two layers.**

**Code checks (free), applied to every finding before it is saved:**

| Drop the finding when | Example from the live test |
| --- | --- |
| The suggestion equals the quoted text, ignoring case and spacing | A "fix" that changes nothing |
| The quoted text is not in the draft | Invented quote |
| The rule has a machine check and the quote fails it | "Avoid all capitals" on a quote with no all-capital word |

Rules where a pattern can decide applicability (capitals, numbers and units, abbreviations, dates) get an optional `applies_if` regular expression in `house_style.json`. Rules without one skip that check.

**One critic pass (fast tier, one call per section):** the remaining findings are sent with their sentences, and the model answers for each one whether it is a real error under the given rule or category. Rejected findings are dropped. This catches "missing preposition" on correct English, and findings that admit there is no error. Saved reviews only, as part of the existing Grammar and Style branches. Quick check gets the code checks only, to stay fast.

**Proof.** Add every false positive from the live test, plus similar correct sentences, as clean controls to the grammar (20 sentences) and style (12 cases) evals. Report precision and recall before and after. Recall on planted errors must not drop by more than one case.

## Done when

- The assistant eval's new "why" cases pass on Ollama, and the existing 20 cases do not get worse.
- Deferred measurement: citation precision on dev-100 rises with no loss in verdict accuracy or rise in flip rate.
- Style and grammar precision rise on the extended evals without losing more than one planted error.
- The same three runs on the hosted model, after the owner approves the estimated cost.
- The live-test draft no longer shows the three reported problems.
- current-state, roadmap, MAP and an ADR for the citation and finding filters are updated.

## Commit plan

One commit at a time: explain before, explain module by module after, then stop for the owner's go.

| # | Commit | Visible result | Status |
| --- | --- | --- | --- |
| 1 | **Baselines.** Add the live-test cases to the assistant, grammar and style evals; record scores on Ollama before any fix | Numbers to beat | complete, dev-100 deferred |
| 2 | **Assistant reads the review.** Saved findings with `[S]` labels in context, prompt rule, disagreement note, tests | "Why" answers match the review and quote it | complete |
| 3 | **Focused citations.** Critic `evidence_sentences`, drop the rest, verifier prompt line, tests | Fewer, better citations | complete, dev-100 deferred |
| 4 | **Finding filters in code.** Unchanged and missing quotes, `applies_if` on house rules, tests | Obvious false findings gone | complete |
| 5 | **Finding critic.** One fast-tier pass per section in saved reviews, tests, eval run | Remaining false findings gone | complete, local scores unchanged |
| 6 | **Hosted run and docs.** Hosted-model runs after approval, ADR, current-state, roadmap, MAP, Outcome | Before and after table | docs complete, hosted eval blocked |

## Ollama baselines

The before runs used the production behaviour at `9111aa5` with the expanded fixtures and scoring in this commit. Total model cost was $0. The runs use the production workflows on local Ollama with `qwen3:8b` and `qwen3:14b`, temperature 0, and seed 42. Citation precision and recall average the Phase 2 metric over dev-100 claims with gold rationale sentences, including missed citations. Verdict accuracy and flip rate use the full 100-claim set. Assistant results separate the original 20 questions, the five saved-verdict questions, and the fresh-check disagreement. Grammar and style keep their original planted errors and add five clean controls each. The new controls reconstruct the reported failure patterns from the Phase 6.5 retest notes.

| Before metric | Cases | Score |
| --- | ---: | --- |
| Assistant | 26 | 23/26 passed (18/20 original, 5/5 saved-verdict questions, 0/1 fresh-check disagreement) |
| Grammar | 25 | 92.86% precision, 81.25% recall (13 of 16 planted errors) |
| Style | 17 | 100% precision, 100% recall (6 of 6 planted violations) |

The owner deferred the full SciFact dev-100 run. The stopped run saved 11 of 100 claim results and produced no baseline score. To measure the citation change later, run the full before evaluation from the Baselines commit and compare it with a full after run using the same Ollama settings.

## Assistant after saved findings

The 26-question Ollama comparison used the same fixtures and model settings as the baseline. It cost $0.

| Cases | Before | After |
| --- | ---: | ---: |
| Original questions | 18/20 | 19/20 |
| Saved-verdict questions | 5/5 | 5/5 |
| Fresh-check disagreement | 0/1 | 1/1 |
| All questions | 23/26 | 25/26 |

The remaining failure returned the exact expected quote and citation from the preloaded findings, but skipped the explicit `get_review` call expected by the original fixture.

## Focused citation verification

Scripted tests verify that the original paper and sentence index survive filtering, duplicate and out-of-range selection numbers cannot add citations, dropped citations appear in the trace, and an empty selection retries once before flagging a failed proof for review. The full dev-100 comparison remains deferred.

## Finding filters in code

Quick check and saved-review agents reject missing draft quotes and unchanged suggestions before returning findings. House-style findings also use the optional patterns on rules covering abbreviations, percent signs, dates, units and all-capital emphasis. These are checks on the quoted passage. The model still decides whether a matching rule was violated. The checks use no model calls and leave the model's scores and prose summaries as returned. The grammar and style after scores are planned for commit 5, when the saved-review critic is added.

## Grammar and style after the finding critic

The saved-review critic checks the findings that remain after the code filters. Each nonempty section uses one fast-tier call. If that call fails, the section keeps its code-filtered findings. Quick check uses the code filters alone.

| Local Ollama metric | Before | After |
| --- | ---: | ---: |
| Grammar precision | 92.86% | 92.86% |
| Grammar recall | 81.25% (13/16) | 81.25% (13/16) |
| Style precision | 100% | 100% |
| Style recall | 100% (6/6) | 100% (6/6) |

Both evals used the same fixtures and model settings as the baseline and cost $0. Scripted workflows show the critic can remove a false finding while keeping a genuine one. The live grammar eval still returned the same unmatched finding and missed the same three planted edits. The phase's precision improvement has yet to be demonstrated.

## Owner's answers (2026-12-02)

- **Finding critic:** yes, one fast-tier pass per section in saved reviews.
- **Name:** Phase 6.6, built on branch `phase-6.6` before Phase 7a.

## Outcome

The implementation is complete. The table compares the commit 1 local baseline with the applicable after runs. All Ollama runs used the same fixture sets, model settings, and scoring, at $0 total model cost.

| Measure | Ollama before | Ollama after | Anthropic before and after |
| --- | ---: | ---: | --- |
| Assistant questions passed | 23/26 | 25/26 | Blocked |
| Assistant fresh-check disagreement | 0/1 | 1/1 | Blocked |
| Grammar precision / recall | 92.86% / 81.25% | 92.86% / 81.25% | Blocked |
| Style precision / recall | 100% / 100% | 100% / 100% | Blocked |
| Full SciFact dev-100 citation precision, recall, verdict accuracy and flip rate | Deferred | Deferred | Deferred |

Anthropic rejected the first baseline grammar request because the configured API account had insufficient credits. No hosted result was produced. The baseline ref is `5e45c44` and the final implementation ref is `c9df7bc`. Those refs preserve the before and after code and use the same case files.

The local assistant target passed. The grammar and style evals preserved recall and did not show a precision gain. The live-test draft has not been rerun end to end for Phase 6.6. Tests verify the proof and finding filters. The full citation comparison and hosted results are still needed to assess the remaining quality gates.

See [ADR 0036](../decisions/0036-filter-citations-and-editorial-findings.md) for the citation and finding filters.
