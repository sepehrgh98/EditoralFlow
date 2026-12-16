---
title: GitHub read-only sign-in
summary: Use a registered GitHub App, not an OAuth app, for public repository reads through GitHub's official MCP endpoint.
status: accepted
updated: 2026-12-15
---

# ADR 0048: GitHub read-only sign-in

- **Status:** Accepted (corrected the same day, after the first live test)
- **Date:** 2026-12-15

## Context

GitHub's remote MCP server advertises an authorization server that requires an existing client registration. The settings dialog accepts an MCP URL and starts an SDK OAuth flow.

This decision first chose a GitHub OAuth app with an unscoped token. In the live test, sign-in and tool listing worked but `get_latest_release` failed, even for a public repository. GitHub's published server code requires the `repo` scope from OAuth app tokens for that tool and skips this check for GitHub App user tokens. The same question succeeded after switching to a GitHub App.

## Options considered

1. A GitHub OAuth app with an unscoped token. Public reads such as `get_latest_release` fail.
2. A GitHub OAuth app with the `repo` scope. It works around the check, but the token can read and write the editor's private repositories.
3. A GitHub App with no added permissions. Its user tokens can read public repositories.
4. A personal access token entry and storage flow.

## Decision

Use an operator-registered GitHub App for the official GitHub read-only MCP URL. Use the SDK's PKCE flow and restrict where GitHub OAuth requests can go. Send the client secret only to GitHub's token endpoint. Request no scopes. Store the resulting editor credentials and OAuth registration through the existing encrypted store.

When any connected app answers a saved session with an `insufficient_scope` challenge, stop the call and tell the editor that the sign-in lacks a permission. Do not start a new sign-in or request a broader scope in the middle of a question.

## Consequences

- The operator must register the GitHub App and configure its callback and client credentials before editors can sign in. The app needs no webhook, private key or installation.
- GitHub App user tokens can expire. The SDK renews them with the stored refresh token.
- A saved connection keeps the client registration it signed in with. After the operator changes the client ID or secret, editors must disconnect and sign in again.
- Tool review and demo destination limits still apply.
