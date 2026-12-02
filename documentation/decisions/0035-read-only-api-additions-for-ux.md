---
title: ADR 0035 - Read-only API additions for the product UI
summary: The review list gains a derived title and findings counts, and thin library endpoints expose existing read tools; no workflow changes.
status: accepted
updated: 2026-12-01
---

# ADR 0035: Read-only API additions for the product UI

- **Status:** Accepted
- **Date:** 2026-12-01

## Context

The Inbox needs a title and finding counts per review, and the Library needs to search sources and style rules. The list endpoint returns only a 160-character preview, and the read tools from Phase 6 are reachable only through MCP and the assistant.

## Options considered

1. **Frontend only.** Fetch every review's full results to count findings, and derive titles in the browser. One request per row, and no Library.
2. **Small read-only additions.** Compute title and counts in the list query, and add thin `GET` endpoints over the existing tools.

## Decision

Option 2. `GET /reviews` items gain `title` (first short line, else first sentence, cut to 80 characters at a word boundary) and `findings` (`supported`, `contradicted`, `needs_review`, `style`, `grammar`, or `null` while results are not ready). New `GET /library/sources`, `/library/papers/{id}` and `/library/style-rules` call `search_sources`, `get_paper` and `lookup_style_rule` unchanged. No new input fields, statuses or workflow steps.

## Consequences

- Existing clients are unaffected; fields are only added.
- No write path is added, so the human-only approval rule (ADR 0030) is untouched.
