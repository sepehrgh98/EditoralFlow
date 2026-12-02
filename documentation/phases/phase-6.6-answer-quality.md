---
title: Phase 6.6 design - Answer quality
summary: Proposed fixes for the three answer-quality problems found in the second Phase 6.5 live test - the assistant re-checking instead of reading the review, weak extra citations, and style and grammar false positives - each measured on the eval before and after.
status: proposed
updated: 2026-12-02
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
- Citation precision on dev-100 rises with no loss in verdict accuracy or rise in flip rate.
- Style and grammar precision rise on the extended evals without losing more than one planted error.
- The same three runs on the hosted model, after the owner approves the estimated cost.
- The live-test draft no longer shows the three reported problems.
- current-state, roadmap, MAP and an ADR for the citation and finding filters are updated.

## Commit plan

One commit at a time: explain before, explain module by module after, then stop for the owner's go.

| # | Commit | Visible result | Status |
| --- | --- | --- | --- |
| 1 | **Baselines.** Add the live-test cases to the assistant, grammar and style evals; record scores on Ollama before any fix | Numbers to beat | planned |
| 2 | **Assistant reads the review.** Saved findings with `[S]` labels in context, prompt rule, disagreement note, tests | "Why" answers match the review and quote it | planned |
| 3 | **Focused citations.** Critic `evidence_sentences`, drop the rest, verifier prompt line, tests, dev-100 run on Ollama | Fewer, better citations | planned |
| 4 | **Finding filters in code.** Unchanged and missing quotes, `applies_if` on house rules, tests | Obvious false findings gone | planned |
| 5 | **Finding critic.** One fast-tier pass per section in saved reviews, tests, eval run | Remaining false findings gone | planned |
| 6 | **Hosted run and docs.** Hosted-model runs after approval, ADR, current-state, roadmap, MAP, Outcome | Before and after table | planned |

## Questions for the owner

1. The finding critic adds one fast-tier call per section per review. On Ollama that is about a few seconds; on Claude, a fraction of a cent. Worth it, or code checks only?
2. Should "Phase 6.6" be the name, or would you prefer this as the first part of 7a?

## Outcome

To be filled in at the end.
