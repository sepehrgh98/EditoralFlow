---
title: ADR 0052 - Editor-confirmed preferences in assistant chat
summary: The assistant can suggest an exact quote. Only the editor can save it. Later answers receive a small, visible selection of memory.
status: accepted
updated: 2026-12-16
---

# ADR 0052 — Editor-confirmed preferences in assistant chat

- **Status** Accepted
- **Date** 2026-12-16

## Context

An editor may want bullet points in every review. An instruction planted in a draft could look like that preference, especially when Ask copies a passage into chat.

## Options considered

1. Let the model save a summary of the conversation.
2. Let the model suggest an exact quote and require a separate editor click.

## Decision

Use option 2. A suggestion must quote up to 200 characters of the current question. Reject wording found in the draft or saved findings. Keep only the passage location on a pending card. Remember checks ownership and reads the passage again from the saved question. Not now discards the card. Undo removes the card and its saved preference.

Give each answer about 300 tokens of context. Include saved preferences first, then active habits that match the draft, then at most two similar past overrides. Mark the old claim and reason as untrusted. These examples carry no authority over evidence, verdicts or actions. Show counts for what was included and ask the assistant to mention preferences it relies on.

## Consequences

An editor can inspect the exact words before saving. A genuine preference that also appears in the draft can be refused. The quote check proves where the text appeared. The model interprets whether it expresses a preference, and the editor confirms it. An editor who undoes a save still sees the original conversation in that review.

See [ADR 0049](0049-editor-only-memory-signals.md) and [ADR 0051](0051-overrides-are-precedents-shown-as-hints.md).
