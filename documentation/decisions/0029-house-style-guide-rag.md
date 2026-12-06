---
title: ADR 0029 - House style guide with retrieval and rule citations
summary: The style agent checks drafts against a short committed house style guide of numbered rules, retrieved with the existing BM25 + reranker, and cites rule IDs whose text is looked up by code. Answers the roadmap's style guide question and drops the duplicate agent.
status: accepted
updated: 2026-12-05
---

# ADR 0029: House style guide with retrieval and rule citations

- **Status:** Accepted
- **Date:** 2026-11-30

## Context

The style agent judges against "general good writing", which cannot be cited or evaluated. The roadmap left open which style guide to use, and planned a duplicate-content agent.

## Options considered

1. **A short house style guide (about 40 numbered rules) committed to the repo.** **(chosen)**
2. A public guide such as Wikipedia's Manual of Style.
3. Keep the generic style agent.

## Decision

Write a compact house style guide with stable rule IDs. Index its rules with the existing retrieval (BM25 + MiniLM reranker); the style-guide agent receives the relevant rules and reports issues citing rule IDs, and the rule text is looked up by code (as with sentence citations in ADR 0008). A seeded violation set evaluates rule-ID precision and recall. The duplicate-content agent is dropped because there is no archive of past articles.

### Phase 6.6 refinement

Grammar and style findings must quote the working draft exactly and propose a change after case folding and whitespace normalization. The house style guide can provide an optional `applies_if` regular expression, validated when the guide loads. A finding that fails this check on its quote is removed. A match only establishes that the rule could apply. The model still judges whether it was violated. Rule text, citations, model scores and summaries retain their existing formats. In saved reviews, each nonempty grammar or style section then gets one fast-tier critic call, with the original sentences and any cited rules. The critic can remove numbered findings and leaves the code-filtered list in place if it fails. Quick check uses the code checks alone.

## Consequences

- Style feedback becomes citable and measurable.
- The guide is ours, so it is small and clean; it is less authoritative than a public guide.
- "Already published?" can be revisited once approved articles accumulate.
