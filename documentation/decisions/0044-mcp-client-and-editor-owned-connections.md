---
title: MCP client and editor-owned connections
summary: Use the official MCP Python SDK and store OAuth tokens in editor-scoped, encrypted Postgres records.
status: accepted
updated: 2026-12-07
---

# ADR 0044: MCP client and editor-owned connections

- **Status:** Accepted
- **Date:** 2026-12-07

## Context

Editors need to connect outside apps without sharing credentials across accounts. EditoralFlow already uses the official MCP Python SDK to serve its built-in tools.

## Options considered

1. Use the official SDK for outbound sessions and OAuth. Keep durable, encrypted credentials in Postgres.
2. Implement the protocol in the app or delegate connections and credentials to an external gateway.

## Decision

Use the official SDK for Streamable HTTP and local stdio client sessions. Use the SDK's OAuth flow for remote authorization and refresh. The SDK handles protocol negotiation and transport lifecycle. For local stdio, only trusted local configuration may start a subprocess.

Associate each connection with a verified editor account or with the single local user. Require the owner for reads and updates. In demo mode, guests and the admin have no connector identity. Deleting an editor account deletes its connections. Disconnect removes that connection's credentials.

Encrypt the OAuth token payload with AES-256-GCM and a fresh nonce before sending it to Postgres. Use the connection ID and editor identity as authenticated data so a token cannot be opened under another connection or editor. Keep the key in `CONNECTOR_TOKEN_KEY`. Connector credentials stay out of logs, traces and the call ledger.

## Consequences

Connections remain available across restarts while the same key is configured. Losing or replacing that key makes tokens already stored with it unreadable. The initial storage commit supports internal session tests and encrypted persistence. The sign-in and refresh implementation follows in the next commit.
