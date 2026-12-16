---
title: GitHub read-only OAuth
summary: Use a registered OAuth app for public repository reads through GitHub's official MCP endpoint.
status: accepted
updated: 2026-12-15
---

# ADR 0048: GitHub read-only OAuth

- **Status:** Accepted
- **Date:** 2026-12-15

## Context

GitHub's remote MCP server advertises an OAuth authorization server that requires an existing client registration. The settings dialog accepts an MCP URL and starts an SDK OAuth flow.

## Options considered

1. Use a registered GitHub OAuth app with the existing browser flow.
2. Add a personal access token entry and storage flow.

## Decision

Use an operator-configured OAuth client for the official GitHub read-only MCP URL. Use the SDK's PKCE flow and restrict where GitHub OAuth requests can go. Send the client secret only to GitHub's token endpoint. Request an unscoped token for public repository reads. Store the resulting editor credentials and OAuth registration through the existing encrypted store.

## Consequences

The operator must register the GitHub OAuth app and configure its callback and client credentials before editors can sign in. Tool review and demo destination limits still apply.
