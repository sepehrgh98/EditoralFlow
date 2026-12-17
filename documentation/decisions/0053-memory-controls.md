---
title: ADR 0053 - Separate review choices from editor memory
summary: Pausing stops learning and use. Editors can erase cross-review history while keeping decisions, chats and manual dismissals intact.
status: accepted
updated: 2026-12-16
---

# ADR 0053 — Separate review choices from editor memory

- **Status** Accepted
- **Date** 2026-12-16

## Context

The app originally read the latest learning signal to tell whether the editor dismissed a finding. Clearing those signals would bring dismissed findings back and could change which sentences a revision edits.

## Options considered

1. Keep recording signals while paused and stop displaying the results.
2. Keep a separate record of the editor’s current choice on each finding. Stop both learning and use while paused.

## Decision

Choose option 2. The current choice needs only the editor, review, version, finding reference and action. The learning history holds the quote, category, place and optional reason. Only the latter feeds the habit rules.

Pause suppresses grouping, reminders and assistant memory. It prevents new learning, including changes from send-backs submitted while paused. Resume makes retained items available again. Time still counts toward habit decay.

Forget removes a saved preference or override reminder, or resets one habit and releases its groups. Delete all clears learning signals, habits, groups, saved and pending chat cards and past override reminders. It keeps the pause setting, review choices, conversations and decisions. Audit events record the action without memory content.

## Consequences

An editor can continue reviewing work while paused. After resuming, activities from that period do not become new training signals. A past answer can still mention a forgotten preference because it remains part of its review’s chat history.

See [ADR 0049](0049-editor-only-memory-signals.md) and [ADR 0052](0052-assistant-memory.md).
