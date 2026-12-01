---
title: ADR 0027 - Reviews as durable jobs
summary: Editorial reviews are Postgres-backed jobs with an ID and status, run by an in-process background worker; the synchronous POST /review stays as quick mode.
status: accepted
updated: 2026-11-30
---

# ADR 0027: Reviews as durable jobs

- **Status:** Accepted
- **Date:** 2026-11-30

## Context

Phase 5 adds a pause for a human editor that can last hours or days. A review that lives inside one HTTP request cannot wait that long or survive a restart.

## Options considered

1. **Postgres-backed review jobs with statuses, an in-process worker now, a real queue in Phase 7.** **(chosen)**
2. A full queue (Redis plus separate workers) now.
3. Keep synchronous requests and store only the final result.

## Decision

`POST /reviews` creates a job and returns its ID; a background worker with a concurrency limit runs it. Statuses: queued, running, waiting_for_editor, revising, approved, rejected, failed. Tables `reviews`, `review_versions` and `editor_decisions` keep every version and decision. `POST /review` remains as synchronous quick mode.

## Consequences

- Reviews can wait for an editor and be listed and reopened.
- Postgres becomes a required service for the editorial flow.
- Phase 7 replaces the in-process worker with separate workers and a real queue without changing the job model.
