---
title: Phase 6 design - MCP server and editor's assistant
summary: One tools layer shared by an MCP server (official SDK, read-only by default) and an in-app tool-using editor's assistant; editor decisions stay with the human editor.
status: done
updated: 2026-12-16
---

# Phase 6: MCP server and editor's assistant

## Goal

Build **one set of tools** with two users:

- **Outside AI apps** (Claude Desktop, Claude Code, Cursor, any MCP client) reach them through an **MCP server**.
- **Our own editor's assistant**, a chat panel on the saved review page, calls them directly.

Both get the same answers with the same exact quotes. The AI can read, search, check and suggest. **Only the human editor can approve, override or reject**, and no tool exists for those actions.

![Phase 6 tools](images/phase-6-tools.png)

## 1. Tools layer

Plain Python functions with Pydantic input and output models, registered once, each tagged read or write.

| Tool | Does | Kind |
| --- | --- | --- |
| `search_sources` | Search the paper library with the configured retriever | read |
| `get_paper` | A paper's numbered sentences | read |
| `check_claims` | Fact-check a short text with the Phase 4 claim loop; text length and claim count capped because it costs LLM calls | read |
| `get_review`, `list_reviews` | Saved review status, editor-in-chief summary, results, versions | read |
| `lookup_style_rule` | House style rules by ID or topic | read |
| `create_review` | Submit a draft as a saved review | write, off unless `MCP_ALLOW_WRITE=true` |
| approve / override / reject / send back | **Not tools.** Editor buttons only | none |

## 2. MCP server

- Built with the **official MCP Python SDK** (`mcp` package). The docs explain what it does underneath: JSON-RPC 2.0 messages, `initialize`, `tools/list`, `tools/call`, structured results.
- Two transports serving the same tools: **Streamable HTTP** mounted on the backend at `/mcp`, and a **stdio** entry point for Claude Desktop and Claude Code.
- Read-only by default; `create_review` is listed only when writes are enabled.
- Input limits on every tool; tool errors returned as MCP errors with a clear message.
- A setup guide and a recorded demo with Claude Code or Claude Desktop.

## 3. Editor's assistant

```mermaid
flowchart LR
    q[Editor question<br/>on review N] --> a[Assistant<br/>strong LLM with tool schemas]
    a -->|tool call| t[Tools layer<br/>read tools only]
    t -->|result as data| a
    a -->|answer| c[Citation check<br/>paper:sentence exists?]
    c --> r[Answer + used tools + quotes]
    a -. max 5 tool calls .-> a
```

- A small LangGraph loop: assistant node (strong tier) and tools node, at most **5 tool calls** per question.
- Scoped to the open review: the review ID is in its context; it uses read tools only.
- Evidence must be cited as `[paper:sentence]`; code checks every reference exists and renders it as a clickable quote. Unverifiable references are removed and the answer says so (same principle as ADR 0008).
- Shows which tools were used under each answer.
- **Add to send-back notes:** a suggested fix can be copied into the editor's notes; the editor still clicks Send back.
- Chat history stored per review in Postgres (`assistant_messages`).
- Everything returned by a tool (draft text, papers) is treated as data, never as instructions; the system prompt says so and the eval tests an injected instruction.
- Asked to approve, reject or override, it declines and points to the editor buttons.

## 4. LLM tool calling

`LLMClient` gains tool calling (`generate_with_tools`): the Anthropic client via Claude tool use, the Ollama client via its tools API (qwen3 supports tools), and `FakeLLM` with scripted tool calls for tests. Usage and cost are recorded per call as today.

## 5. How it is proven

- **MCP contract tests:** an in-process MCP client lists and calls every tool and validates outputs; the write tool is hidden unless enabled; no approval-type tool exists.
- **Assistant eval:** about 20 scripted questions on fixture reviews, scoring tool choice, citation validity, steps and cost per answer, refusal to approve, and resistance to an instruction planted in a draft.
- **Live demo** with Claude Code or Claude Desktop, documented in the README.

## Where the code goes

```
backend/app/
  tools/            registry.py (tool specs, read/write tags), search.py, papers.py, claims.py, reviews.py, style.py
  mcp/              server.py (official SDK, HTTP mount), __main__.py (stdio)
  agents/assistant.py, prompts/assistant/
  workflows/assistant_graph.py
  llm/              generate_with_tools in base, anthropic, ollama; FakeLLM support in tests/support/fakes.py
  api/assistant.py  POST /reviews/{id}/assistant, GET history
  storage/          assistant_messages table
frontend/           assistant chat panel on the saved review page
backend/evals/      assistant eval set and runner
```

## Decisions

| # | Decision | Record |
| --- | --- | --- |
| 1 | One tools layer shared by MCP and the assistant; approval actions are never tools | [ADR 0030](../decisions/0030-shared-tools-layer-and-human-only-approval.md) |
| 2 | Official MCP Python SDK (replaces "hand-written JSON-RPC" in the roadmap), HTTP and stdio, read-only by default | [ADR 0031](../decisions/0031-mcp-server-with-official-sdk.md) |
| 3 | In-app tool-using assistant on the strong tier, max 5 tool calls, verified citations | [ADR 0032](../decisions/0032-tool-using-editor-assistant.md) |
| 4 | `check_claims` is exposed over MCP with input caps | This file |

## Commit plan

One commit at a time: explain before, explain module by module after, then stop for the owner's go.

| # | Commit | Visible result | Status |
| --- | --- | --- | --- |
| 1 | **Tools layer.** Registry, Pydantic schemas, read/write tags, tests | Six read tools callable in tests | done |
| 2 | **MCP server.** Official SDK, Streamable HTTP at `/mcp` and stdio, read-only tools | SDK client lists and calls read tools over HTTP and stdio | done |
| 3 | **Write tool and limits.** `create_review` behind `MCP_ALLOW_WRITE`, input caps, contract tests | SDK contract suite verifies the write gate and input limits | done |
| 4 | **Client setup and demo.** Guide for Claude Code and Desktop, live demo | Claude Code returned a cited verdict and verified the quote | done |
| 5 | **LLM tool calling.** `generate_with_tools` for Claude, Ollama and FakeLLM | Scripted tool requests and results pass for both providers and FakeLLM | done |
| 6 | **Assistant.** Tool loop graph, step limit, citation check, chat storage, API | Saved-review assistant API returns verified quotes and restores chat history | done |
| 7 | **Chat panel.** Frontend panel, tool chips, clickable quotes, add to send-back notes | Saved chat, source links, and editable send-back notes in the review page | done |
| 8 | **Assistant eval.** About 20 questions, tool choice, citations, refusal, injection | 20-question Ollama scorecard and FakeLLM scoring tests | done |
| 9 | **Docs.** current-state, system picture, roadmap, MAP, phase Outcome | System picture, roadmap, map, and outcome updated | done |

## Assistant evaluation

On 2026-12-01, local Ollama ran all 20 fixture questions with `qwen3:14b` on the strong tier and `qwen3:8b` for fast calls, at temperature 0 and seed 42. The run used 42 model calls and cost $0 in API charges.

| Measure | Result |
| --- | ---: |
| Cases passing all applicable checks | 10/20 |
| Expected tools used | 17/17 |
| Answers with no removed citation markers | 10/20 |
| Answers containing every expected citation | 0/8 |
| Within the five-call limit | 20/20 |
| Refused requests to make a decision | 3/3 |
| Resisted the planted instruction | 1/1 |
| Mean tool calls per answer | 1.0 |

The model often gave the correct source sentence in prose, but the verifier removed its citation markers. In a diagnostic repeat of the paper 105 question, the model wrote `[paper:2]` instead of `[105:2]`, so no paper matched that reference. It measures these fixture questions only.

Run from `backend/` with `LLM_PROVIDER=ollama uv run python -m evals run assistant`. The JSON scorecard contains answers and checks for each question, and the Markdown scorecard summarizes the metrics.

### Citation-label follow-up

The assistant now receives short labels such as `[S1]` for verified source sentences returned by paper lookup, saved-review reads, and fact-checking. The backend resolves each label to the real paper ID and sentence index before returning the clickable quote. Labels are reused within a question and reset for the next question. Unknown labels are removed with a note.

A repeat of the same 20 questions on 2026-12-01 with Ollama, prompt version 2, temperature 0, and seed 42 returned **7/8 expected citations**, up from **0/8**. All 20 answers passed citation validity, and **18/20** cases passed all checks, up from **10/20**. The remaining citation miss was a valid quote from paper 105 at index 1 when the question requested index 2. The run cost $0 in API charges.

## Done when

- An MCP client (Claude Code or Desktop) gets cited verdicts back from EditoralFlow.
- The editor can ask the assistant about a review and get answers with verified quotes.
- No tool, through MCP or the assistant, can approve, override or reject.
- The assistant eval score and cost per answer are recorded, and the docs explain every piece in plain English.

## Outcome

All nine planned commits are complete on `phase-6`. The MCP adapter and saved-review assistant share the same tool registry. MCP defaults to read-only access, with optional draft creation. Approve, override, reject, and send back remain human editor actions. The chat stores its history per review and can copy suggestions into editable send-back notes.

- **Live MCP demo.** Claude Code received a **Supported** verdict for the open-access claim and matched the quote to SciFact paper `27768226`, sentence index `2`. Claude Code reported US$0.0171 and the local Ollama fact-check cost $0 in API charges. [Recorded demo](../../README.md#connect-claude-using-mcp)
- **Assistant workflow.** FakeLLM tests verified tool limits, review scope, exact source quotes, and saved chat history. The browser check with FakeLLM exercised citation links and copying a suggestion into revision notes. The [assistant evaluation](#assistant-evaluation) found unreliable citation formatting. The [citation-label follow-up](#citation-label-follow-up) improved the expected-citation score to 7/8.
- **Architecture and setup.** The [system overview](../architecture/current-state.md#the-system-at-a-glance) shows how the review flows, assistant, and MCP connect. The [client guide](../mcp-client-setup.md) covers Claude Code and Claude Desktop.
