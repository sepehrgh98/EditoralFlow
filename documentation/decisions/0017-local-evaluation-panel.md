---
title: ADR 0017 - Keep evaluation run controls in the local development app
summary: Share the evaluation runner with a local API and store panel history on disk.
status: accepted
updated: 2026-11-27
---

# ADR 0017: Keep evaluation run controls in the local development app

- **Status:** Accepted
- **Date:** 2026-11-27

## Context

Full evaluations can take long enough that editors need progress, cancellation, and results from completed stages. The harness already runs independently of the product API.

## Options considered

1. Add run management to the production API.
2. Wrap the product API with a local development app that also serves evaluation runs. **(chosen)**

## Decision

`make dev` starts the local app with a loopback-only evaluation API. The CLI and panel use the same evaluation stages. The local app owns one active panel run and stores progress and completed results on disk so the browser can reconnect after a refresh.

## Consequences

Stopping a panel run or restarting the backend preserves completed results. The production app factory and container continue to serve the existing product API.
