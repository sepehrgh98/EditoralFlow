---
title: ADR 0031 - MCP server with the official SDK
summary: The MCP server uses the official MCP Python SDK over Streamable HTTP (/mcp) and stdio, read-only by default; replaces the roadmap's hand-written JSON-RPC.
status: accepted
updated: 2026-12-01
---

# ADR 0031: MCP server with the official SDK

- **Status:** Accepted
- **Date:** 2026-12-01

## Context

The roadmap planned hand-written JSON-RPC to show protocol understanding. The goal is a server that real MCP clients can use reliably.

## Options considered

1. **Official MCP Python SDK, with a doc explaining the protocol underneath.** **(chosen)**
2. Hand-written JSON-RPC with Pydantic validation.

## Decision

Use the official SDK. Serve the shared tools over Streamable HTTP mounted at `/mcp` and over stdio for desktop clients. Only read tools are listed unless `MCP_ALLOW_WRITE=true`, which adds `create_review`. Every tool caps its inputs; `check_claims` is exposed with text-length and claim-count caps because it spends LLM calls.

## Consequences

- Protocol details (initialisation, capability negotiation, transports) are handled by maintained code.
- Protocol understanding is shown through documentation and contract tests rather than a custom implementation.
- Outside clients can trigger paid model calls through `check_claims`; the caps bound it, and Phase 7 adds rate and cost limits.
