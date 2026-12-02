---
title: ADR 0034 - Sidebar app shell and document-centric review workspace
summary: A left sidebar organises the app around the editor's work, and the review page puts the article at the centre with findings drawn in the text.
status: accepted
updated: 2026-12-01
---

# ADR 0034: Sidebar app shell and document-centric review workspace

- **Status:** Accepted
- **Date:** 2026-12-01

## Context

Today the review page stacks separate cards (decision form, assistant, brief, grammar, style, fact-check) beside the draft. The editor has to match each finding to a sentence by eye, and is asked to decide before seeing the evidence. Developer tools (Evaluation) sit in the main navigation.

## Options considered

1. **Restyle the existing card layout.** Least work, but keeps the disconnect between findings and text.
2. **Document-centric workspace.** The article in the middle with findings drawn in the text, a side panel for detail, decisions in the top bar.

## Decision

Option 2, inside a sidebar shell: New review, Inbox, All reviews, Quick check, Library, and Settings (which holds the Developer section with Evaluation and MCP). Findings are located by exact text match: claims carry `source_sentence` word for word, and grammar and style issues carry their exact `text`. A finding that cannot be matched is still listed in the panel. The side panel has Issues, Assistant and History tabs. The guiding rule is less text: detail appears only for the selected issue.

## Consequences

- Editors see each problem where it is, with its evidence one click away.
- Highlighting depends on exact matching; paraphrased claims fall back to the panel list.
- Old routes (`/quick-review`, `/evaluation`) must redirect.
