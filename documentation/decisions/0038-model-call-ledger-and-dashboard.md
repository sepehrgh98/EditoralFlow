---
title: Record model usage in a Postgres ledger
summary: A metadata-only ledger feeds cost, latency, and queue metrics in the editorial dashboard.
status: accepted
updated: 2026-12-05
---

# ADR 0038: Record model usage in a Postgres ledger

- **Status:** Accepted
- **Date:** 2026-12-05

## Context

Editors need to see what a review costs, where it spends time, and whether jobs are waiting. The application needs to answer those questions from its own data.

## Options considered

1. Use external tracing as the source for product metrics.
2. Record call metadata and stage timings in Postgres and aggregate them in the API.

## Decision

Store model and agent attribution, usage, cost, durations and cache status in `llm_calls` and `step_timings`. Collect metadata without prompts, drafts, model responses or error text. A bounded queue batches writes. The metrics API aggregates usage for the dashboard and the saved review's cost and time breakdown. Ollama has zero model charge and a separately labeled Claude estimate.

## Consequences

The metrics are available locally with Postgres. Queue saturation, a failed database write or a hard process stop can lose measurements. Active review time and avoided model charges are estimates based on recorded data.
