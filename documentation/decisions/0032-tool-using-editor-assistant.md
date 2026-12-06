---
title: ADR 0032 - Tool-using editor's assistant
summary: A chat assistant on the saved review page lets the strong LLM choose read-only tools in a bounded LangGraph loop (max 5 calls), with citations verified by code and tool output treated as data.
status: accepted
updated: 2026-12-05
---

# ADR 0032: Tool-using editor's assistant

- **Status:** Accepted
- **Date:** 2026-12-01

## Context

Everything so far is a fixed workflow. Editors need to ask follow-up questions about a review ("why is this contradicted?", "find more sources"), which a fixed pipeline cannot anticipate.

## Options considered

1. **A bounded tool-using agent over the shared read tools.** **(chosen)**
2. A plain chatbot without tools.
3. No assistant.

## Decision

`LLMClient` gains tool calling for Claude, Ollama and FakeLLM. The assistant is a LangGraph loop (assistant node on the strong tier, tools node) limited to 5 tool calls per question, scoped to one review and to read tools. Evidence is cited as `[paper:sentence]` and verified by code; unverifiable references are removed. Tool results are treated as data, never instructions. Chat history is stored per review. Requests to approve, override or reject are declined.

### Phase 6.6 refinement

The workflow reads the open review before the first model call and supplies just its saved claim verdicts, explanations and corpus-verified source sentences. An explicit request for a fresh check, or a claim absent from the review, can use `check_claims`. If the fresh verdict differs for matching claim text, the tool result reports both verdicts and the workflow ensures the answer includes that note. The saved review remains the source for questions about its verdicts.

## Consequences

- The project shows both a fixed agentic workflow and an open tool-using agent, and when each fits.
- Tool choice is less predictable than a fixed pipeline, so an assistant eval measures tool choice, citation validity, refusal, injection resistance and cost.
- Extra strong-tier calls per question; cost is recorded per answer.
