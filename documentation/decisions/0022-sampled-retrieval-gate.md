---
title: ADR 0022 - Sampled retrieval gate for pull requests
summary: Pull requests to main run the fixed 50-claim retrieval sample. The full SciFact dev check runs on manual dispatch.
status: accepted
updated: 2026-11-29
---

# ADR 0022: Sampled retrieval gate for pull requests

- **Status:** Accepted
- **Date:** 2026-11-29

## Context

The Phase 3 default uses MiniLM to rescore up to 20 papers per claim. Running all 300 SciFact dev claims on every pull request to main lengthened the retrieval check. ADR 0015 specified the full split, and ADR 0016 restricted automatic runs to pull requests targeting main.

## Options considered

1. Use a fixed 50-claim sample on pull requests and run the full check on demand.
2. Continue running all 300 claims on every pull request targeting main.

## Decision

Use the first 50 IDs from the committed dev-100 sample, in recorded order. The gate runs the real default retriever and compares against a baseline measured on those same claims. A manual run of the CI workflow evaluates the full 300-claim dev set against its existing baseline.

## Consequences

- Pull request feedback is faster and reproducible.
- The smaller sample can miss regressions visible on the full dev set.
- The full comparison stays available through workflow dispatch after the updated workflow reaches the default branch.
