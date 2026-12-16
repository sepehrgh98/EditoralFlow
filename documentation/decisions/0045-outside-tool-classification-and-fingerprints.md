---
title: Outside tool classification and fingerprints
summary: Treat outside descriptions as untrusted, require the editor to confirm read access, and disable changed tools.
status: accepted
updated: 2026-12-15
---

# ADR 0045: Outside tool classification and fingerprints

- **Status:** Accepted
- **Date:** 2026-12-07

## Context

Each MCP server supplies its own tool descriptions, input schemas, and read-only hints. An outside server can mislabel a tool or change it after an editor reviewed it.

## Options considered

1. Require the server's read-only hint and the editor's confirmation. Store the reviewed definition and disable changed tools.
2. Accept the server's annotation and use the latest tool definition immediately.

## Decision

Classify an outside tool as read only once both the server supplies `readOnlyHint=true` and the editor confirms that tool. Unconfirmed tools count as capable of changes and start disabled. The editor can enable or disable the pinned tool. Enabling a tool that can change something makes it eligible to be proposed once proposed actions are implemented.

In Settings, switching on a tool that carries the hint is the editor's confirmation. The screen says so above those tools and lists tools without the hint separately. One action replaces a separate confirm button that duplicated the switch. The API still receives the confirmation explicitly.

Hash the original tool name, description, and canonical JSON input schema. On discovery, a changed hash or changed read-only hint clears confirmation and disables the tool until reviewed again. A settings update includes the fingerprint and hint the editor reviewed. An update for an obsolete definition is rejected.

Assign each imported tool a connection-prefixed name and record the connection as its origin. Built-in tools have `builtin` origin. EditoralFlow's own MCP server exposes built-in tools only.

Treat outside descriptions as untrusted text. Shorten descriptions for display and screened context, use the existing instruction detector, and wrap descriptions with the shared untrusted-text helper before supplying them to a model.

## Consequences

Discovery preserves the editor's switches for unchanged tools and clears stale approvals. A removed tool disappears from the catalog. Restoring a previously removed tool requires a new review. Tool discovery and settings updates establish eligibility. Execution and rechecking the live definition before use belong to the later assistant and proposed-action paths.
