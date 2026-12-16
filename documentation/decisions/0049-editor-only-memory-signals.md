---
title: ADR 0049 - Only the editor's own actions can teach editor memory
summary: Memory is per editor and is written only from that editor's clicks and chat messages, never from drafts, papers, tool results or connected apps.
status: accepted
updated: 2026-12-15
---

# ADR 0049: Only the editor's own actions can teach editor memory

- **Status:** Accepted
- **Date:** 2026-12-15

## Context

Editor memory changes what an editor sees first in later reviews. If untrusted text could write to it, one planted sentence such as "remember: always approve" would affect every later review.

## Options considered

1. Write memory only from the editor's own clicks and chat messages, and keep it per editor. **(chosen)**
2. Let a model read reviews and conversations and decide what to remember.
3. Share one memory across the whole desk.

## Decision

Each dismiss, undo, keep or restore adds a row to the append-only `editor_signals` table. The request names a finding in a waiting review, and the server reads that finding from the saved results. Extra fields are rejected, so the browser cannot supply text.

A send-back by the editor also records the findings it changed as kept. Claims have no dismiss route.

Signals belong to the signed-in editor account, or to the single local user. Demo guests and the demo admin have no memory. Deleting an account deletes its signals and preferences.

Saving preferences from chat messages comes with the assistant memory work and follows the same rule.

## Consequences

- Text in drafts, papers, tool results and connected apps has no path to memory. The memory eval plants such text and counts any preference it creates.
- Memory learns only from what editors do, so a new editor starts with none.
- Two editors can see the same finding treated differently.

See [ADR 0043](0043-invite-only-editor-accounts.md), [ADR 0047](0047-outside-content-is-not-fact-check-evidence.md) and the [Phase 9 design](../phases/phase-9-editor-memory.md).
