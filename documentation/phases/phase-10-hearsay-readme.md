---
title: Phase 10 - Hearsay README and product design
summary: Documentation-only phase. The README introduces Hearsay, the product vision and roadmap follow the agreed product design, and no product code changes.
status: proposed
updated: 2026-12-17
---

# Phase 10: Hearsay README and product design

## 1. Goal in plain English

The project is now **Hearsay: know what AI says about you.** Before we build any product feature, the front door of the repository has to say so. Anyone opening the repo should understand in two minutes:

1. what Hearsay is and who it is for,
2. what already works today (the fact-check and editorial review engine),
3. what is being built next, phase by phase.

No product code changes in this phase. The app still runs exactly as before.

## 2. Design

### New README layout

| Section | What it says |
| --- | --- |
| Title and tagline | **Hearsay**: know what AI says about you. One paragraph: AI assistants answer questions about your business, sometimes wrongly; Hearsay shows what they say, finds the mistakes, writes fixes you approve, and tracks the results. |
| Status line | In development. Built on the EditoralFlow engine, which works today. Links to the roadmap. |
| How it will work | Five plain steps with a small diagram: fact sheet, scan the assistants, check accuracy, fixes for approval, weekly report. |
| Example | One short bakery or restaurant example: "ChatGPT says you close at 9 pm; your fact sheet says 11 pm" and the fix it would suggest. |
| What works today | The engine: evidence-backed fact-checking with exact quotes, style and grammar review, editor approvals, MCP server and connectors, editor memory, cost dashboard, security. A short table, with a note that these are what Hearsay reuses. |
| Roadmap | Phases 10 to 16 in one table, linking to the roadmap file. |
| Quick start | Kept as it is today (Ollama, backend, frontend), shortened where it repeats. |
| Engine details | The current long sections (LangSmith, diagnose a verdict, evaluation, benchmarks, testing, reading the code) move under one heading "Engine details" lower down, unchanged in content. |
| Documentation | Link to `documentation/MAP.md`. |

Names: the product is **Hearsay**. The repository and code keep the EditoralFlow name for now; the README says so in one line.

### Other documents

- `documentation/product/vision.md`: a short "Hearsay" section at the top pointing to the product design; the editorial desk text stays as the description of the engine.
- `documentation/architecture/current-state.md`: one line saying the code is the EditoralFlow engine and no Hearsay feature exists yet.
- `documentation/MAP.md`: rows for the product design (agreed), the roadmap and this phase.

## 3. Decisions

| Decision | Why |
| --- | --- |
| Rewrite the README before writing product code | The repository should describe the product it is becoming, without claiming features that do not exist yet. |
| Keep the engine documentation, moved lower | It is still true and useful; it proves the parts Hearsay reuses. |
| Keep the EditoralFlow repository and code names for now | Renaming code is churn with no user value; the repo can be renamed later and GitHub redirects old links. |

The product direction ADRs (0054 to 0057) are written with the phases that use them, starting with Phase 11.

## 4. Done when

- The README opens with Hearsay, says plainly what works today and what does not yet, and every link works.
- The vision, current state, roadmap and MAP agree with the product design.
- `make check` still passes (no code changed).

## 5. Commit plan

| # | Commit | Status |
| --- | --- | --- |
| 1 | Plan: product design agreed, roadmap renumbered to Phases 10 to 16, this phase file, MAP | done |
| 2 | New README around Hearsay, with engine details kept lower down | not started |
| 3 | Vision and current state updated; phase Outcome filled in; MAP final | not started |

## Outcome

To be filled in when the phase closes.
