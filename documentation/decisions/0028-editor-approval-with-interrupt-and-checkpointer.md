---
title: ADR 0028 - Editor approval with interrupt and a Postgres checkpointer
summary: The editorial graph pauses with LangGraph interrupt(), state is checkpointed to Postgres per review, and the editor's decision resumes the same run; interrupted runs resume on startup.
status: accepted
updated: 2026-11-30
---

# ADR 0028: Editor approval with interrupt and a Postgres checkpointer

- **Status:** Accepted
- **Date:** 2026-11-30

## Context

Nothing should be approved without a human editor, and a run must survive a crash or restart while waiting or working.

## Options considered

1. **LangGraph `interrupt()` with `AsyncPostgresSaver`, `thread_id` = review ID, resume with `Command(resume=decision)`.** **(chosen)**
2. End the graph at the summary and start a second graph after the decision.
3. Keep state only in our own tables and rebuild it on resume.

## Decision

The editorial graph checkpoints after every step. At the PAUSE node it calls `interrupt()` and stops. `POST /reviews/{id}/decision` resumes the same thread with the decision: approve (optional per-claim overrides with reasons), send back (notes; Revise creates version N+1, at most 3 rounds), or reject. On startup, jobs still marked running are resumed from their last checkpoint. Nodes use a bounded `RetryPolicy`; a helper that still fails is marked failed and the review continues.

## Consequences

- One run per review, with its full history replayable.
- Completed steps are not re-run after a crash; a test asserts it with FakeLLM call counts.
- Unit tests use the in-memory saver; CI adds a Postgres service for the integration test.
