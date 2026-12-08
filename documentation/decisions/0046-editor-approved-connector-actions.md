---
title: Editor-approved connector actions
summary: Outside writes become proposals and run through the editor approval endpoint with a single-use token bound to the full arguments.
status: accepted
updated: 2026-12-07
---

# ADR 0046: Editor-approved connector actions

- **Status:** Accepted
- **Date:** 2026-12-07

## Context

Outside tools can change another app. A message or tool description can also ask the assistant to send private text to a third party. The editor needs to see exactly what will run and make the decision.

## Options considered

1. Save the proposed action and require the editor to run it with a single-use approval for the displayed arguments.
2. Let the assistant dispatch writes after a conversational confirmation.

## Decision

The assistant can propose an enabled write, but its tool loop only creates a draft card. Save the card alongside the chat exchange in the same transaction. Show the entire canonical JSON argument object, including recipients and links. Warn if a turn read the draft or an outside result and the arguments include an address, a URL, or a text field being passed to the outside app.

The owner can edit, dismiss, or run a proposal. A ten-minute token authenticates the proposal, editor, exact argument hash, and pinned tool definition. Editing saves a new displayed snapshot and replaces the token. Run checks the token and consumes it atomically in Postgres before dispatch. It uses the stored arguments and rechecks the live tool definition and current enablement. The model never receives the approval token.

The audit records the proposal, run, and outcome with the tool, connection, editor, and review. It omits arguments, hashes, tokens, and upstream result text. Dismissed and expired cards remain in chat as actions that did not run.

## Consequences

Replays and concurrent clicks cannot dispatch a second write from the same approval. A stopped process or interrupted request can leave the remote outcome unknown after dispatch. The app keeps the approval consumed and does not retry it automatically.
