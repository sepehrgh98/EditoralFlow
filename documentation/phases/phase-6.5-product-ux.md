---
title: Phase 6.5 design - Product UI and UX
summary: Redesign the frontend so EditoralFlow feels like a real product (app shell, inbox, document-centric review workspace, light and dark design system) without changing what the system does.
status: done
updated: 2026-12-02
---

# Phase 6.5: Product UI and UX

## Goal

Make EditoralFlow look and feel like a real product, not a course project.

**Nothing the system does changes.** The same reviews, fact-checks, style checks, editor decisions, revise loop, assistant and evaluation stay exactly as they are. This phase changes how they are **presented**, plus two small read-only API additions that the new screens need (section 6).

Guiding rule from the owner's review of the first mockups: **less text.** Show the article and the problems; reveal detail only when the editor asks for it.

| Review workspace | Inbox |
| --- | --- |
| ![Review workspace](images/phase-6.5-review.png) | ![Inbox](images/phase-6.5-inbox.png) |

Mockup sources (HTML, regenerated with Playwright) are in [images/phase-6.5-mockups/](images/phase-6.5-mockups/).

## 1. Why the current app feels like a course project

| Today | Effect |
| --- | --- |
| Reviews have no titles; lists show the first 100 characters | Nothing to scan; every row looks the same |
| Results sit in separate cards (Grammar, Style, Fact-check) away from the text | The editor has to match findings to sentences by eye |
| The decision form comes first, before the evidence | Asks for a verdict before showing why |
| Editor name typed on every decision | Feels like a demo form |
| Raw labels: `[5678:5]`, "Can't tell", status codes | Engineer language in front of editors |
| Evaluation in the main navigation | Developer tooling shown to end users |
| Assistant is a textarea and an Ask button | Not a conversation |
| No search, filters, progress, empty states or onboarding | A first-time user sees an empty page |
| Generic dark theme, native selects, cyan buttons | No visual identity |

## 2. Information architecture

A left sidebar replaces the top navigation.

| Sidebar item | Route | Content |
| --- | --- | --- |
| **New review** (button) | `/reviews/new` | Paste a draft, or "Try a sample draft" |
| **Inbox** (count badge) | `/` | Reviews that need the editor, plus in-progress and done tabs |
| **All reviews** | `/reviews` | Full list with search |
| **Quick check** | `/quick-check` | Today's Quick Review: instant, not saved |
| **Library** | `/library` | Sources (search the paper library, open a paper) and House style guide |
| **Settings** (bottom) | `/settings` | Your name, theme, and a **Developer** section: Evaluation, Integrations |

Old routes keep working: `/quick-review` redirects to `/quick-check`, `/evaluation` to `/settings/evaluation`.

## 3. Screens

### Inbox (`/`)

- Title "Inbox" and one line: "N reviews need your decision."
- Tabs: **Needs you** (`waiting_for_editor`), **In progress** (queued, running, revising), **Done** (approved, rejected), **All**. Failed jobs show under All and In progress with a Failed badge.
- Search by title and text, client-side.
- One row per review: **title**, **findings as coloured dots with counts** (red contradicted, amber needs review, purple style; green supported when nothing else), **status pill**, **relative time**.
- Running rows show an indeterminate progress bar (real per-step progress needs Phase 7 events; the API does not expose it today).
- Empty state: a short line and the "Try a sample draft" button. Loading: skeleton rows.

### Review workspace (`/reviews/[id]`)

Three zones: top bar, article, side panel.

**Top bar.** Title, version switcher (`v1 ▾`), then Reject (quiet), Send back, Approve. Approve carries a small **"N open"** badge: contradicted plus needs-review claims not yet overridden. Approving with open items is allowed; the modal says so in one line.

**Article.** The draft in a serif reading font, with findings drawn in the text:

| Mark | Meaning |
| --- | --- |
| Green underline | Supported |
| Red tint and underline | Contradicted |
| Amber underline | Needs review (needs_review flag, or not enough info) |
| Purple dotted underline | Style rule broken |
| Grey dotted underline | Grammar |

Highlights are found by exact text match: claims carry `source_sentence` word for word, and grammar and style issues carry the exact `text`. A finding that cannot be matched still appears in the side panel, marked "not located in the text". Clicking a highlight selects its issue in the panel and the other way round. **J / K** move between issues.

**Side panel**, three tabs:

- **Issues.** One line from the editor-in-chief brief at the top, expandable to the full brief. Open issues as one-line rows; the selected one expands to: verdict, the claim, the evidence quote, the **paper title** (never `[doc:sentence]`), and actions **Override**, **Ask** (opens the Assistant tab with the claim quoted) and a "⋯" menu (Add to send-back notes, Copy). Supported claims collapse into one line: "N claims supported". Grammar and style scores sit in the expanded brief, not on the page.
- **Assistant.** A chat: message bubbles, the question box at the bottom, citations as quote cards with paper titles, the tools used as small muted chips. History loads from the existing endpoint.
- **History.** Timeline of versions and decisions (who, what, notes). Selecting a version shows it in the article; a "Compare with previous" toggle shows a word-level diff (client-side).

**Decision modals.** Approve (with any overrides listed), Send back (notes, pre-filled from "Add to send-back notes"), Reject (reason). Same request bodies as today. The editor name comes from Settings, so the forms no longer ask for it. Success shows a toast; while the job runs again, the workspace shows a calm "Revising…" state and polls as today.

### New review (`/reviews/new`)

A large text area, word count, **Submit for review**, and **Try a sample draft** (fills a built-in draft). After submit, go straight to the workspace in its running state.

### Quick check (`/quick-check`)

Same article view and highlights as the workspace, but nothing is saved. A **Save as review** button submits the same text through the existing create-review endpoint.

### Library (`/library`)

Two tabs. **Sources:** search box over the paper library, results by title (the search tool returns titles and scores, not sentences), open a paper to read its numbered sentences; evidence quotes elsewhere link to the paper at the quoted sentence. **House style guide:** the rules with their IDs, searchable. Both read through the existing tools layer (section 6).

### Settings (`/settings`)

Your name (stored in `localStorage`, used for decisions), theme (System, Light, Dark). **Developer:** Evaluation (today's panel, unchanged) and **Integrations** (`/settings/integrations`, renamed from MCP during commit 9). "Use EditoralFlow from other apps" shows whether the MCP server answers a `tools/list` request, its tools and read or write mode, the `/mcp` URL and the Claude Code command, with a link to the setup guide. "Connected apps" is an empty section for the future Connectors phase on the roadmap.

## 4. Design system

| Part | Choice |
| --- | --- |
| Components | **shadcn/ui** (Radix primitives, copied into `frontend/src/components/ui`, Tailwind 4). Dialog, Tabs, DropdownMenu, Tooltip, Toast (Sonner), Skeleton, Badge, Button, Input, Textarea |
| Icons | lucide-react |
| Fonts | Inter for the interface, Source Serif 4 for the article, both through `next/font` |
| Themes | Light and dark from the start, through CSS variables; `next-themes` with System default |
| Colour | Neutral warm greys, navy brand (`#1f3a5f` light), green primary action. Verdict colours are semantic tokens (`--verdict-supported`, `--verdict-contradicted`, `--verdict-review`, `--finding-style`, `--finding-grammar`), tuned for both themes |
| Density | 14 px interface text, generous white space, one accent per screen |
| Accessibility | WCAG AA contrast; colour never the only signal (icon or label on every verdict); full keyboard use; focus rings; `aria-live` for status changes |

### Microcopy

| Before | After |
| --- | --- |
| Can't tell | Needs review |
| `waiting_for_editor` | Needs you |
| running / revising | Checking… / Revising… |
| `[5678:5]` | Dietary reference intakes for vitamin D (sentence 5 on hover) |
| Saved Reviews | Inbox |

## 5. What does not change

- Every backend workflow, agent, prompt, model, threshold and job status.
- Every existing endpoint and request or response field (only additions, section 6).
- Editor control: no new action can approve, override, reject or send back without the editor clicking it (ADR 0030).
- The Evaluation panel's behaviour.

## 6. Read-only API additions

All additive; existing clients keep working.

1. **`GET /reviews` list items gain `title` and `findings`.**
   - `title`: derived server-side, no new input. The first line if it is short and has no final full stop (a headline), otherwise the first sentence, cut to 80 characters at a word boundary.
   - `findings`: counts from the saved results of the current version: `supported`, `contradicted`, `needs_review` (not enough info or flagged), `style`, `grammar`. `null` while results are not ready.
2. **Library reads**, thin `GET` endpoints over the Phase 6 tools layer: `/library/sources?q=` (`search_sources`), `/library/papers/{id}` (`get_paper`), `/library/style-rules?q=` (`lookup_style_rule`). No new logic.

## Decisions

| ADR | Decision |
| --- | --- |
| [0033](../decisions/0033-design-system-shadcn-light-dark.md) | shadcn/ui on Radix and Tailwind 4, Inter plus Source Serif, light and dark themes from the start |
| [0034](../decisions/0034-app-shell-and-document-centric-review.md) | Sidebar app shell and a document-centric review workspace with findings drawn in the text |
| [0035](../decisions/0035-read-only-api-additions-for-ux.md) | Read-only API additions for the new screens; no workflow changes |

## Done when

- Every Phase 5 and 6 action works from the new screens: create, poll, approve with overrides, send back, reject, revise, assistant chat, quick check, evaluation.
- All existing backend tests pass unchanged; new tests cover `title`, `findings` and the library endpoints.
- Both themes pass an AA contrast check; the review page works with keyboard only.
- `npm run build` and `npm run lint` pass.
- Screenshots of every screen in light and dark are added to this file's Outcome.

## Commit plan

One commit at a time: explain before, explain module by module after, then stop for the owner's go.

| # | Commit | Visible result | Status |
| --- | --- | --- | --- |
| 1 | **Design system.** shadcn/ui setup, tokens for light and dark, fonts, base components, theme provider | A token preview page at `/dev/ui` in both themes | done |
| 2 | **App shell.** Sidebar, new routes, redirects, Settings page with name and theme | Every existing screen reachable from the sidebar | done |
| 3 | **API additions.** `title`, `findings`, library endpoints, tests | Tests show titles, counts and library reads | done |
| 4 | **Inbox and All reviews.** Tabs, search, finding dots, status pills, skeletons, empty state | Inbox matches the mockup | done |
| 5 | **Article view.** Serif article, text matching, highlights, version switcher | Findings drawn in the draft | done |
| 6 | **Issues panel.** Brief line, issue rows, selected card with evidence, Override, highlight sync, J/K | Click a highlight, see its evidence | done |
| 7 | **Decisions.** Top bar buttons, open-items badge, modals, toasts, revising state | Approve, send back and reject work from the new UI | done |
| 8 | **Assistant and History.** Chat tab, quote cards, tool chips, Ask from an issue, timeline, compare versions | Chat and history in the panel | done |
| 9 | **New review, Quick check, Library.** Sample draft, Quick check reusing the article view with Save as review, Sources and style guide, Settings → Integrations | All sidebar items complete | done |
| 10 | **Polish and docs.** Accessibility pass, both themes, screenshots, current-state, roadmap, MAP, Outcome | Light and dark screenshots of every screen | done |

## Outcome

Done on `phase-6.5` in ten commits (2026-12-02). Every Phase 5 and 6 action works from the new screens, and nothing the system does changed.

**Built**

- A sidebar app shell (Inbox, All reviews, Quick check, Library, Settings) on a shadcn/ui design system with light and dark themes (ADR 0033, ADR 0034).
- The review workspace: the draft as a serif article with findings drawn in the text, an Issues panel linked to the highlights both ways with J / K, decisions from the top bar, the assistant as a chat, and a history timeline.
- New review with a sample draft, Quick check on the same article view with Save as review, the Library (sources, papers, house style guide) and Settings → Integrations with live MCP server status.
- Backend: only the read-only additions of ADR 0035 (`title` and `findings` on the review list, three `/library` routes).

**Checked**

- Backend: 289 unit tests and 11 Postgres integration tests pass; existing tests are unchanged apart from the list response gaining fields. ruff and pyright are clean.
- Frontend: `npm run build` and `npm run lint` pass.
- Accessibility: an axe-core WCAG 2 A and AA scan of 14 screens and dialogs in both themes reports no violations, after two contrast fixes in this commit (secondary text in light theme, the "N open" badge). The review page works by keyboard alone: a skip link, every control in tab order with a visible focus ring, J / K through findings, and Radix dialogs that trap and return focus. Verdicts always carry a label or icon as well as colour.
- Decision, assistant, Quick check and submit requests were compared with the earlier request bodies through a mock backend; the Library and MCP status ran against the real routes over the SciFact corpus.

**Changed from the design**

- Library search results show paper titles only, because `search_sources` returns titles and scores; a "best sentence" would need new backend logic.
- Settings → MCP became **Integrations**, with an empty Connected apps section and a future Connectors entry on the roadmap.
- The Evaluation panel moved onto the design tokens so it follows the theme; its behaviour and requests are unchanged.

**Live test (2026-12-02).** The owner ran the sample draft through the full loop on local Ollama models: check (about 1.5 minutes; 2 supported, 1 contradicted, 1 needs review, 4 style), evidence in the Library, Ask, Override, Send back, the AI revision to v2 (contradiction fixed), compare and Approve. It found five issues, fixed in a follow-up pull request:

| Issue | Fix |
| --- | --- |
| Claim explanations and send-back notes said "Source A" / "Source B", the prompt's labels | The verifier replaces each label with the paper title after the model answers; prompt, verdicts and citations unchanged |
| Assistant answers showed raw `**bold**` markers | Bold and italic are rendered; notes get plain text with sources by title |
| Save override was disabled with no reason given | A line says "Choose a verdict different from the AI's" or "Add a reason" |
| "J / K next and previous issue" was unclear | "Press J or K to move between issues" |
| The Inbox progress stripe looked empty between sweeps | The track is tinted, so a running row reads as running at every moment |

**Retest (2026-12-02).** A second draft ("Exercise, alcohol and weight") confirmed paper titles in explanations, the override hint, the J / K wording and the tinted stripe live. Bold rendering passed the automated check but no live answer used bold. The retest also found answer-quality issues outside this phase's scope, listed under [Answer quality follow-ups](../product/roadmap.md#answer-quality-follow-ups-next-not-yet-designed) on the roadmap.

### Screens

| Screen | Light | Dark |
| --- | --- | --- |
| Inbox | ![Inbox, light](images/phase-6.5-screens/inbox-light.png) | ![Inbox, dark](images/phase-6.5-screens/inbox-dark.png) |
| Review workspace, Issues | ![Review workspace, Issues, light](images/phase-6.5-screens/review-light.png) | ![Review workspace, Issues, dark](images/phase-6.5-screens/review-dark.png) |
| Assistant | ![Assistant, light](images/phase-6.5-screens/assistant-light.png) | ![Assistant, dark](images/phase-6.5-screens/assistant-dark.png) |
| History | ![History, light](images/phase-6.5-screens/history-light.png) | ![History, dark](images/phase-6.5-screens/history-dark.png) |
| Approve dialog | ![Approve dialog, light](images/phase-6.5-screens/approve-light.png) | ![Approve dialog, dark](images/phase-6.5-screens/approve-dark.png) |
| New review with the sample draft | ![New review with the sample draft, light](images/phase-6.5-screens/new-review-light.png) | ![New review with the sample draft, dark](images/phase-6.5-screens/new-review-dark.png) |
| Quick check | ![Quick check, light](images/phase-6.5-screens/quick-check-light.png) | ![Quick check, dark](images/phase-6.5-screens/quick-check-dark.png) |
| Library, Sources | ![Library, Sources, light](images/phase-6.5-screens/library-light.png) | ![Library, Sources, dark](images/phase-6.5-screens/library-dark.png) |
| Paper view | ![Paper view, light](images/phase-6.5-screens/paper-light.png) | ![Paper view, dark](images/phase-6.5-screens/paper-dark.png) |
| House style guide | ![House style guide, light](images/phase-6.5-screens/style-guide-light.png) | ![House style guide, dark](images/phase-6.5-screens/style-guide-dark.png) |
| Settings | ![Settings, light](images/phase-6.5-screens/settings-light.png) | ![Settings, dark](images/phase-6.5-screens/settings-dark.png) |
| Integrations | ![Integrations, light](images/phase-6.5-screens/integrations-light.png) | ![Integrations, dark](images/phase-6.5-screens/integrations-dark.png) |
| Evaluation | ![Evaluation, light](images/phase-6.5-screens/evaluation-light.png) | ![Evaluation, dark](images/phase-6.5-screens/evaluation-dark.png) |
