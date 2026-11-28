---
title: ADR 0016 - Run the retrieval gate on pull requests targeting main
summary: Run the full SciFact retrieval comparison on pull requests targeting main.
status: accepted
updated: 2026-11-27
---

# ADR 0016: Run the retrieval gate on pull requests targeting main

- **Status:** Accepted
- **Date:** 2026-11-27
- **Supersedes:** The retrieval gate triggers in [ADR 0015](0015-ci-eval-gate.md)

## Context

The retrieval gate catches regressions before they reach `main`. Running the comparison on pushes as well as pull requests can duplicate work when a branch already has an open pull request.

## Options considered

1. Run the retrieval comparison on every push and pull request.
2. Run the retrieval comparison only on pull requests targeting `main`. **(chosen)**

## Decision

Run the full SciFact dev retrieval evaluation and compare it with the committed baseline only on pull requests targeting `main`. Run the gate when an eligible pull request opens, reopens, receives new commits, or is retargeted to `main`. Existing lint, type-check, and unit-test triggers stay in place. LLM evaluations continue to run locally.

## Consequences

The retrieval gate checks proposed changes before they merge into `main`. Developers can run `make eval-retrieval` locally at any time.
