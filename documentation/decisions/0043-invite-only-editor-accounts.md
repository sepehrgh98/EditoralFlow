---
title: Invite-only editor accounts
summary: Editors sign in with a verified email and password and have private review workspaces.
status: accepted
updated: 2026-12-07
---

# ADR 0043: Invite-only editor accounts

- **Status:** Accepted
- **Date:** 2026-12-07

## Context

A cookie-only visitor workspace lets people try EditoralFlow, but it does not identify an editor or give them access to the same inbox on another device.

## Options considered

1. Keep the anonymous workspace as the only editor identity.
2. Let anyone create an account with a verified email.
3. Let admins invite editors who verify their email and set a password.

## Decision

Use invite-only editor accounts with email and password sign-in. Send expiring, single-use links for setup and reset. Store scrypt password hashes and digests of session and link tokens. Revoke sessions on password reset and account disable. Keep the existing administrator account separate.

Editor workspaces, verified attribution on review decisions, and the editor dashboard land in the following two commits. Guests will remain able to try prepared samples.

## Consequences

The service needs SMTP configuration and a trusted frontend URL. Anonymous guest reviews stay in their original workspace. The account commit adds authentication endpoints and admin account controls before review ownership uses editor identity.
