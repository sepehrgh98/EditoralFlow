---
title: Use Postgres for the review queue
summary: Separate worker processes claim and resume saved reviews using Postgres.
status: accepted
updated: 2026-12-05
---

# ADR 0037: Use Postgres for the review queue

- **Status:** Accepted
- **Date:** 2026-12-05

## Context

Saved reviews, editor decisions and LangGraph checkpoints already use Postgres. Multiple workers need to pick up queued jobs and recover interrupted reviews.

## Options considered

1. Add Redis and arq for job delivery.
2. Use the saved review rows as the queue and run a separate worker process.

## Decision

Use Postgres with `FOR UPDATE SKIP LOCKED` to claim jobs and a per-review advisory lock while a worker processes one. Workers use `LISTEN/NOTIFY` to wake up and poll every five seconds as a fallback. A worker refreshes the heartbeat every ten seconds. After 60 seconds without a heartbeat and once the advisory lock is free, another worker can resume the saved checkpoint. Three unsuccessful attempts mark the job failed.

## Consequences

The API can enqueue a review and return immediately. Workers can scale independently of the API, and a saved editor decision can resume the same review. Postgres integration tests exercise two worker processes processing ten jobs once each and recovery after a worker is killed. Model calls completed before a checkpoint is saved may run again after recovery.
