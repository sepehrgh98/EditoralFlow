---
title: ADR 0030 - Shared tools layer and human-only approval
summary: One registry of typed tools serves both the MCP server and the in-app assistant; editor decisions (approve, override, reject, send back) are never exposed as tools.
status: accepted
updated: 2026-12-01
---

# ADR 0030: Shared tools layer and human-only approval

- **Status:** Accepted
- **Date:** 2026-12-01

## Context

Phase 6 adds two AI consumers of EditoralFlow: outside MCP clients and an in-app assistant. Phase 5 promises that nothing is approved without a human editor.

## Options considered

1. **One tools layer used by both; decision actions are not tools.** **(chosen)**
2. Separate tool code for MCP and the assistant.
3. Expose decision tools guarded by a confirmation prompt.

## Decision

Tools are Python functions with Pydantic inputs and outputs in `app/tools/`, registered once and tagged read or write. The MCP server and the assistant both use the registry. Approve, override, reject and send back are only available through the editor UI and API; no tool wraps them, and a contract test asserts it.

## Consequences

- Same behaviour and quotes for every consumer; one place to test.
- The human-approval boundary is structural, not a prompt instruction.
- New capabilities must be added to the registry and classified read or write.
