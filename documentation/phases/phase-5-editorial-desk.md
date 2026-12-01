---
title: Phase 5 design - Editorial desk
summary: A review becomes a saved job that runs in the background, pauses for a human editor (approve with overrides, send back, reject), survives crashes via a Postgres checkpointer, and adds a house-style-guide RAG agent and an editor-in-chief step.
status: done
updated: 2026-12-01
---

# Phase 5: Editorial desk

## Goal

Today a review is a one-minute report that disappears. After Phase 5 it is an **editorial process**: the AI prepares everything, the review **pauses for a human editor**, and only the editor finishes it. Reviews are saved jobs that can wait for days and survive a crash.

The writer still pastes a draft and sees the same results. The draft is never changed silently: the AI rewrites only when the editor sends it back, every version is kept, and every decision is logged.

![Phase 5 editorial flow](images/phase-5-editorial-flow.png)

## 1. Reviews become jobs

| Endpoint | Does |
| --- | --- |
| `POST /reviews` | Creates a review job and returns its ID immediately; a background worker runs it |
| `GET /reviews/{id}` | Status, current version, results, decision history |
| `GET /reviews` | List with status |
| `POST /reviews/{id}/decision` | The editor's decision (below) |
| `POST /review` | Unchanged **quick mode**: synchronous report, nothing saved |

```mermaid
stateDiagram-v2
    [*] --> Queued
    Queued --> Running
    Running --> WaitingForEditor
    WaitingForEditor --> Approved: approve (+ overrides)
    WaitingForEditor --> Rejected: reject
    WaitingForEditor --> Revising: send back + notes
    Revising --> Running: version N+1
    Running --> Failed: a step keeps failing
    Approved --> [*]
    Rejected --> [*]
    Failed --> [*]
```

Postgres tables: `reviews` (id, status, current version, timestamps), `review_versions` (review id, version, text, created by AI or writer), `editor_decisions` (review id, version, action, overrides with reasons, notes, editor name, time). No logins in this phase: the editor types a name that is logged with each decision. Users and permissions are Phase 7.

## 2. The editorial graph

```mermaid
flowchart LR
    prep[Prepare draft<br/>version N] --> g[Grammar]
    prep --> sg[Style guide<br/>house rules, rule IDs]
    prep --> fc[Fact-check<br/>Phase 4 claim loop]
    g & sg & fc --> eic[Editor-in-chief<br/>to-do list + summary]
    eic --> pause{{PAUSE<br/>interrupt: editor decides}}
    pause -->|approve + overrides| ok[Approved]
    pause -->|reject| no[Rejected]
    pause -->|send back + notes| rev[Revise<br/>flagged sentences only]
    rev -->|version N+1, max 3 rounds| prep
    classDef new fill:#e7f1fb,stroke:#2f6fd0,stroke-width:2px
    class sg,eic,pause,rev new
```

| Node | What it does | Model |
| --- | --- | --- |
| Prepare draft | Tidies the text of the current version | code |
| Grammar | Unchanged | fast LLM |
| Style guide | Replaces the generic style agent. Retrieves the relevant rules from a committed house style guide (about 40 numbered rules) with the existing BM25 + reranker retrieval, and reports issues citing rule IDs. Rule text is looked up by code, never quoted by the model (same idea as ADR 0008) | fast LLM |
| Fact-check | The Phase 4 subgraph, unchanged | as Phase 4 |
| Editor-in-chief | Builds the to-do list **in code** from the results (counts of contradicted, needs-review, rule violations), so counts cannot be wrong; an LLM writes only a short summary paragraph | fast LLM + code |
| PAUSE | LangGraph `interrupt()`; the run stops with its state saved | code |
| Revise | On send back: rewrites only the flagged sentences following the editor's notes, producing version N+1, which is reviewed again. At most 3 rounds | strong LLM |

The duplicate-content agent from the roadmap is **dropped**: there is no archive of past articles to compare against. "Already published?" can return later once approved articles accumulate.

## 3. The editor's decision

`POST /reviews/{id}/decision` with one of:

- **approve**, optionally with `overrides`: per-claim new label plus a required reason
- **send_back** with notes
- **reject** with a reason

The decision resumes the **same** run with `Command(resume=decision)`. Approved reviews store the final version and the overrides.

## 4. Crash safety and retries

- A LangGraph **Postgres checkpointer** (`AsyncPostgresSaver`) saves state after every step, with `thread_id` = review ID.
- At the PAUSE nothing waits in memory.
- On startup the worker resumes every job still marked Running from its last checkpoint. Completed steps are not re-run.
- Each node has a **RetryPolicy** for transient model errors (bounded attempts with backoff). If a helper still fails, the review continues and that section is marked failed (fixes "one agent fails, the whole review fails").
- The worker is an in-process background task with a concurrency limit. Separate worker processes and a real queue are Phase 7.

## 5. Frontend

- **Reviews list** with status chips.
- **Review page:** today's results plus an **editor panel** (Approve, per-claim Override with reason, Send back with notes, Reject, editor name).
- **Version history** showing what changed between rounds.

## 6. How it is proven

- **Crash test (automated):** start a review, kill the worker mid-run, restart, and assert it completes with no completed step re-run (no double model calls, checked with FakeLLM call counts).
- **Pause tests:** each decision type resumes correctly; a decision on a review that is not waiting is rejected (409).
- **Style-guide eval:** seeded rule violations planted in clean sentences, scored by rule-ID precision and recall (like the grammar eval).
- **Overrides export:** a command turns editor overrides into labelled cases for the Phase 2 harness.
- Unit tests use the in-memory checkpointer; an integration test runs against Postgres (service container in CI).

## Decisions

| # | Decision | Record |
| --- | --- | --- |
| 1 | Reviews are durable jobs with statuses; quick mode stays | [ADR 0027](../decisions/0027-reviews-as-durable-jobs.md) |
| 2 | Human approval via LangGraph interrupt with a Postgres checkpointer; one run per review, resumed by the decision | [ADR 0028](../decisions/0028-editor-approval-with-interrupt-and-checkpointer.md) |
| 3 | Own short house style guide, retrieved with existing retrieval, issues cite rule IDs | [ADR 0029](../decisions/0029-house-style-guide-rag.md) |
| 4 | Duplicate-content agent dropped (no article archive) | This file, roadmap |
| 5 | No logins; editor name typed and logged; auth in Phase 7 | This file |

## Commit plan

One commit at a time: explain before, explain module by module after, then stop for the owner's go.

| # | Commit | Visible result | Status |
| --- | --- | --- | --- |
| 1 | **Postgres and job tables.** Compose service, tables for reviews, versions and decisions, settings | Tables created on startup; repository tests | done |
| 2 | **Checkpointer and worker.** Postgres checkpointer, background worker with statuses and concurrency limit, resume on startup | A job moves Queued → Running → Waiting for editor in tests | done |
| 3 | **Jobs API.** `POST /reviews`, `GET /reviews/{id}`, `GET /reviews`; quick mode kept | Create a review and poll its status | done |
| 4 | **Retries and partial failure.** RetryPolicy per node; failed helper marked, review continues | Test: style fails, review still completes | done |
| 5 | **House style guide and agent.** Committed guide, rule retrieval, rule-ID citations, style-guide eval | Issues cite rule IDs; first style-guide scores | done |
| 6 | **Editor-in-chief.** Code-built to-do list plus LLM summary | Summary and counts in the review result | done |
| 7 | **Pause and decision API.** `interrupt()`, `POST /reviews/{id}/decision` for approve (with overrides) and reject | A review waits, then resumes on a decision | done |
| 8 | **Send back and revise.** Revise node for flagged sentences, versions, max 3 rounds | Version N+1 reviewed again | done |
| 9 | **Frontend.** Reviews list, editor panel, version history | Full flow in the browser | done |
| 10 | **Crash and pause tests, overrides export, docs.** | Kill-and-resume test green; Phase 5 written up | done |

## First style-guide scores

On 2026-12-01, local Ollama with `qwen3:8b`, MiniLM reranking, temperature 0, and seed 42 scored **100% rule-ID precision and 100% recall**. It found all six planted violations and cited no rules on the six clean controls. The score covers these 12 test cases. API cost was $0.

Run the evaluation from `backend/` with `LLM_PROVIDER=ollama uv run --extra embeddings python -m evals run style_guide`. The case set is in [style_guide_cases.jsonl](../../backend/evals/data/style_guide_cases.jsonl).

## Frontend verification

A local browser run with FakeLLM and a disposable Postgres database submitted a draft, displayed its style rule and fact-check citations, sent it back, compared versions 1 and 2, and approved version 2 with a claim override and reason. Both decisions appeared in the review history.

## Done when

- A review killed mid-run resumes after restart without re-running completed steps.
- Nothing is approved without an editor decision, and every decision is logged.
- Send back produces a new version that is reviewed again, and the writer's text changes only there.
- Style issues cite real rule IDs, with a style-guide eval score recorded.
- The docs explain every piece in plain English.

## Outcome

Saved Reviews can survive a process restart, pause for an editor, and resume the same review on approve, reject, or send back. Send back makes a new version with targeted edits. The editor panel shows versions, decisions and per-claim overrides. Quick review remains available through `POST /review`.

The Postgres integration suite kills a worker after its grammar result has been saved. The restarted worker finishes the other steps without another grammar call. A second restart preserves the editor pause, and approval resumes the original thread. A decision submitted after approval returns HTTP 409. CI runs this suite in a separate job with Postgres and FakeLLM.

From `backend/`, run `uv run python -m evals export-overrides overrides.jsonl` with `DATABASE_URL` pointing to the saved reviews database. Each case records the extracted claim, the original AI verdict, the editor's label, and the reason. Run `uv run --extra embeddings python -m evals run claim_loop --editor-overrides overrides.jsonl` to score verdicts against those labels using the configured model and retriever. The export has no editor-annotated citation evidence.

The workspace UI follow-up makes Saved Reviews the home page and adds current-draft previews to its list. Quick Review remains available from the header.
