<h1 align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="documentation/images/brand/logo-dark.svg">
    <img src="documentation/images/brand/logo.svg" width="450" alt="Hearsay — Know what AI says about you.">
  </picture>
</h1>

<p align="center">
  <a href="#how-it-will-work">How it will work</a> ·
  <a href="#what-works-today">What works today</a> ·
  <a href="#roadmap">Roadmap</a> ·
  <a href="#quick-start">Quick start</a>
</p>

<p align="center">
  <img alt="Status — in development" src="https://img.shields.io/badge/status-in_development-6D5BFF">
  <img alt="Python 3.12+" src="https://img.shields.io/badge/Python-3.12%2B-3776AB">
  <img alt="Next.js 16" src="https://img.shields.io/badge/Next.js-16-1B1F3B">
</p>

A customer asks an AI assistant if your bakery is still open. The answer could cost you a visit. **Hearsay** will show business owners what assistants tell customers, check those answers against confirmed facts, and draft corrections for approval. Weekly reports will show whether assistants mention your business more often and make fewer mistakes.

> **In development.** Hearsay is being built on the [EditoralFlow engine](#what-works-today). You can run the engine today. All Hearsay features are still [planned](#roadmap). The repository and code keep the EditoralFlow name.

## How it will work

1. **Confirm your facts.** Review hours, prices and services pulled from your website and menu, with a source for each fact.
2. **Ask the assistants.** Choose customer questions for weekly scans, starting with ChatGPT and Perplexity.
3. **Check the answers.** See each claim beside the exact line that supports or contradicts it. Claims missing from your fact sheet will be marked “Not on file.”
4. **Review a fix.** Approve, edit or skip suggested website copy. Nothing will be published without your approval.
5. **Track the results.** Compare mentions and mistakes by assistant in your weekly report.

![Hearsay concept showing an incorrect closing time, the confirmed hours and a homepage correction awaiting approval](documentation/images/brand/banner.svg)

```mermaid
flowchart LR
    Facts[Confirmed facts] --> Check[Check claims]
    Scan[Weekly AI answers] --> Check
    Check --> Fix[Fixes for approval]
    Check --> Report[Weekly report]
```

### Example — Rosa’s Bakery

At 9:30 pm on Friday, a customer asks ChatGPT if Rosa’s is open. Imagine it says **“Rosa’s closes at 9 pm.”** The owner’s fact sheet lists Friday hours as **7 am to 11 pm**.

Hearsay would flag the two-hour difference and suggest adding **“Open until 11 pm every Friday”** to the homepage. The next scan would check whether the answer changed.

## What works today

The EditoralFlow engine reviews drafts and checks claims against scientific abstracts. Hearsay will reuse these capabilities.

| Capability | What you can do now |
| --- | --- |
| Fact-checking | Inspect a verdict and the exact sentences cited from SciFact papers. |
| Editorial review | Check grammar and house style, then approve a revision or send it back. |
| Assistant and memory | Ask about a saved review and manage remembered preferences. |
| MCP and connectors | [Connect Claude](documentation/mcp-client-setup.md) or look up information through enabled integrations. |
| Cost and security | Track model usage on the dashboard, keep editor workspaces separate and audit actions. |

## Roadmap

| Phase | Milestone |
| --- | --- |
| **10 · In progress** | Introduce Hearsay and document the product design. |
| 11 · Business fact sheet | Collect website and menu facts for owner confirmation. |
| 12 · AI answer scanner | Run weekly questions and record mentions, rankings and sources. |
| 13 · Accuracy checks | Check answers against confirmed facts and measure how well mistakes are detected. |
| 14 · Fixes and approval | Explain missed recommendations, draft fixes and publish approved changes to a demo site. |
| 15 · Reports and pilot | Track results for six weeks, connect Google Business Profile and pilot with local businesses. |
| 16 · Launch write-up | Share the demo, results and architecture. |

[Full roadmap](documentation/product/roadmap.md) · [Product design](documentation/product/ai-visibility-product.md)

## Quick start

These steps run the EditoralFlow engine.

### Requirements

- macOS or Linux
- [uv](https://docs.astral.sh/uv/) (Python packages; installs Python 3.12 for you)
- [Node.js](https://nodejs.org/) for the frontend
- [Ollama](https://ollama.com/) for the free local model
- Docker (optional; to run the backend in a container)

All `make` commands work from the repository root.

**1. Start Ollama and download the model** (once, about 5 GB):

```bash
brew services start ollama      # or open the Ollama app
ollama pull qwen3:8b
```

**2. Configure the backend** (optional; the defaults use Ollama and need no key):

```bash
cp backend/.env.example backend/.env
```

**3. Set up fact-checking** (optional, before starting the backend):

```bash
make data
ollama pull qwen3:14b   # when using Ollama
```

**4. Start the backend**, either way:

```bash
make dev      # without Docker, logs in this terminal
make start    # in Docker; then: make logs
```

Open http://localhost:8000/health to check the backend. The `fact_check` field is `ready` when the corpus is indexed and `unavailable` when it could not be loaded.

**5. Start the frontend** in a second terminal:

```bash
cd frontend
npm install   # first time only
npm run dev
```

**6. Open http://localhost:3000** to see the Inbox. Click **New review** in the sidebar to submit a draft, then reopen it from the list to compare versions and record editor decisions. Saved reviews require Postgres and a worker, both started by `make start`. For native development, set `DATABASE_URL` to the same reachable Postgres database for `make dev` and `make worker`, then run them in separate terminals. Quick check can run with `make dev` alone.

Open **Dashboard** to see review cost, agent timing, and queue health. A saved review's header opens its own cost and time breakdown. With Ollama, the dashboard shows the local model charge and a separate estimate based on Claude's prices.

Use **Quick check** in the sidebar for a one-off check that is not saved; **Save as review** turns it into a saved review. With `REVIEW_INCLUDE_FACT_CHECK=true`, Quick check also checks claims against SciFact. **Try a sample draft** on New review or Quick check fills in a short example. **Library** searches the papers and lists the house style rules, and **Settings → Integrations** shows the MCP server status and setup.

## Engine details

<details>
<summary><strong>Draft review and fact-check workflow</strong></summary>

## What you can do

| Feature | What you get |
| --- | --- |
| **Review a draft** | Grammar and style scores, issue lists, and summaries from two agents running in parallel. |
| **Check factual claims** | Verdicts grounded in SciFact abstracts. The verifier cites exact source sentences and flags claims for review when the evidence falls short. |
| **Compare retrieval modes** | Switch between BM25, vector search, hybrid search, and reranked variants. The default uses BM25 to find candidates and MiniLM to rerank them. |
| **Manage editor memory** | Group recurring style and grammar findings, see reminders of earlier overrides and save chat preferences. Pause or clear memory in Settings. [Phase 9 results](documentation/phases/phase-9-editor-memory.md#outcome) |
| **Inspect evaluations** | Run smoke tests and full evaluations from the local Evaluation tab. Inspect results, download scorecards, and track estimated model spend. |

**Phase 3 is merged.** On SciFact dev, the default retrieved **89.07% recall@3**, up from **85.15%** for BM25 alone. The verification loop and review badge are implemented on `phase-4`. The dev-100 comparison and confidence cutoff are pending. [Retrieval ablation](#phase-3-retrieval-ablation) · [Phase 4 status](#phase-4-verification-ablation)

## How it works

```mermaid
flowchart LR
    Draft["Draft in Next.js"] --> API["FastAPI review endpoint"]
    API --> Graph["LangGraph workflow"]
    Graph --> Grammar["Grammar agent"]
    Graph --> Style["Style agent"]
    Graph --> Claims["Claim extraction (optional)"]
    Claims --> Search["Search SciFact abstracts"]
    Search --> Assemble["Select relevant sentences"]
    Assemble --> Verify["Verify and cite sentences"]
    Verify --> Proof["Check cited proof"]
    Proof -->|Weak evidence, retry available| Rewrite["Rewrite search queries"]
    Rewrite --> Search
    Proof -->|Finish| Gate["Return verdict and review flag"]
    Grammar --> Review["Review results"]
    Style --> Review
    Gate --> Review
```

The fact-checker searches five papers by default and selects the most relevant sentences plus nearby context. Every quote comes from its original paper and sentence index. A second model checks whether the quotes justify the verdict. If the proof fails, or search finds little relevant evidence and the checker abstains, the workflow rewrites the search and tries once more. Claims whose evidence still falls short display **Needs review**.

Run the review models locally with Ollama or configure Claude. The backend records model latency, token usage, and estimated cost. Fact-checking is also available through `POST /fact-check`.

</details>

<details>
<summary><strong>API, MCP, Claude and model settings</strong></summary>

### Fact-check an article through the API

Open http://localhost:8000/docs and try `POST /fact-check` with `{"article":"Your draft here."}`. The response includes each claim's verdict, any cited SciFact sentences, the verifier's confidence, a review flag, and the retry count. It also gives counts by verdict.

If the corpus is missing, `POST /fact-check` returns 503 with setup instructions and grammar and style review remain available. To include fact-checking in `POST /review`, set `REVIEW_INCLUDE_FACT_CHECK=true` and restart. The review then shows highlighted claims and citations alongside grammar and style. With that flag enabled the server requires a loadable corpus at startup.

### Connect Claude using MCP

The [MCP setup guide](documentation/mcp-client-setup.md) shows how to connect Claude Code over HTTP and Claude Desktop over stdio, then ask for a verdict with a source quote.

**Live demo (2026-12-01).** Claude Code with Haiku 4.5 called `check_claims` over Streamable HTTP for the open-access example. Local Ollama returned **Supported**. Claude fetched the cited paper with `get_paper` and matched the quote to *Open Access Increases Citation Rate*, SciFact paper `27768226`, zero-based sentence index `2`. Claude Code reported **$0.0171 USD** for the conversation. The local Ollama calls had no API cost.

### Using Claude instead of the local model

Set these in `backend/.env` and restart the backend:

```bash
LLM_PROVIDER=anthropic
ANTHROPIC_API_KEY=your-key
```

API keys come from [console.anthropic.com](https://console.anthropic.com/) and are billed per use, separately from a claude.ai subscription. A review costs roughly $0.002 with the default fast model (Claude Haiku 5.5). Claude gives noticeably better reviews than the 8B local model.

### Main settings

All settings are listed with defaults in [`backend/.env.example`](backend/.env.example).

| Setting | Default | Meaning |
| --- | --- | --- |
| `RETRIEVER` | `bm25_rerank` | Search mode for fact-checking and evaluations |
| `FACT_CHECK_TOP_K` | `5` | Maximum papers considered per claim |
| `CONTEXT_TOKEN_BUDGET` | `4096` | Budget for rendered evidence, conservatively estimated using UTF-8 bytes |
| `MAX_RETRIES` | `1` | Maximum retry rounds per claim, with two rewritten queries per round |
| `CONFIDENCE_THRESHOLD` | Unset | Optional cutoff below which a claim is flagged for review |
| `LLM_PROVIDER` | `ollama` | `ollama` (local, free) or `anthropic` (Claude, paid) |
| `OLLAMA_FAST_MODEL` | `qwen3:8b` | Local model for the agents |
| `OLLAMA_THINK` | `false` | Let the model reason first: slower, sometimes better |
| `ANTHROPIC_FAST_MODEL` | `claude-haiku-5-5` | Claude model for the agents |
| `LLM_TIMEOUT_SECONDS` | `120` | Give up on one model call after this long |
| `LOG_LEVEL` | `INFO` | `DEBUG` shows more detail |

</details>

<details>
<summary><strong>LangSmith tracing and verdict diagnosis</strong></summary>

## Inspect a Review in LangSmith

Create an EditoralFlow agent in LangSmith and obtain its local environment’s tracing project name and an API key. Stop the existing local backend before launching the traced instance. Set the following in the terminal that starts the backend. With tracing on, every trace includes full inputs and outputs (draft text, prompts, retrieved abstracts, model answers) and real error messages, so only trace drafts that may be stored on LangSmith's hosted service ([ADR 0012](documentation/decisions/0012-full-content-langsmith-traces.md)).

```zsh
read -rs 'LANGSMITH_API_KEY?LangSmith API key: '
export LANGSMITH_API_KEY
export LANGSMITH_PROJECT='editoralflow-local'
export LANGSMITH_TRACING=true
REVIEW_INCLUDE_FACT_CHECK=true make dev
```

If your key is already stored in the ignored `backend/.env`, run `uv run --env-file .env make dev` from `backend/` after exporting the project name and enabling tracing and review fact-checking.

For a workspace outside the default US region, set `LANGSMITH_ENDPOINT` to the API URL for that region. Use a public SciFact draft, run **Review**, and open **EditoralFlow Review** in the agent's local traces. Grammar, Style and Fact-check appear under that run. Each step's **Input** and **Output** tabs show what it received and returned. In each claim branch, **Search evidence** shows the query and the ranked abstracts with scores from the configured retriever. **Verify claim** shows the claim and the verdict with its citations. **Generate structured answer** shows the exact system and user prompts, the model's validated answer, the model and elapsed model-call time, including model retries when they occur. To turn tracing off, stop the backend and restart with `LANGSMITH_TRACING=false`. [LangSmith setup](https://docs.langchain.com/langsmith/trace-with-langgraph)

### Inspect full inputs and outputs for a public SciFact claim

From `backend/`, run this with your key already in the ignored `.env`:

```bash
uv run --extra embeddings --env-file .env python -m scripts.trace_scifact 130
```

Open **Public SciFact claim 130** in the **EditoralFlow → Local → Tracing** view. Use **Input** and **Output** on `extract_claims` to see the public draft and extracted claim. Open **Search evidence** for the ranked abstracts and **Verify claim** for the verdict. Its **Generate structured answer** child shows the exact model prompt and its validated answer. The command accepts a SciFact development claim ID and always uses the local SciFact dataset. Normal app reviews show the same full inputs and outputs; this command is a shortcut for tracing a dataset claim by ID.

### Diagnose a verdict

For a reproducible smoke test, submit this public SciFact development claim (ID 130):

> Articles published in open access format are more likely to be cited than traditional journals.

1. Open **EditoralFlow Review** and expand **Fact-check**. Select the **Search evidence** span for claim `c1` and look at `retrieved_documents`. The supporting paper in SciFact has document ID `27768226`.
2. If the expected paper is absent, investigate retrieval first. If it is present, compare the cited sentence indices and verdict against the actual abstract in `backend/data/scifact/corpus.jsonl`. A verifier error is a plausible diagnosis when the retrieved evidence settles the claim and the verdict disagrees with it.
3. Expand **Verify claim** and its **Generate structured answer** span. Compare `verdict` and `citation_ids` with the Review response and use `model` and `latency_ms` to identify which model call ran and how long it took. Graph inputs and outputs should be empty.

The latest local smoke test retrieved document `27768226` at rank 1 and returned Supported with citations to zero-based sentence indices 2, 10 and 11. Model responses and timings can vary between runs.

</details>

<details>
<summary><strong>Evaluation and benchmarks</strong></summary>

## Evaluation

Install SciFact with `make data` before running the evaluations. Model-based stages use the provider set by `LLM_PROVIDER` (local Ollama by default; the committed baseline used `anthropic`). Each run records its estimated cost.

Run the standalone assistant evaluation from `backend/` with `LLM_PROVIDER=ollama uv run python -m evals run assistant`. It uses 20 questions on fixture reviews and papers. Each scorecard includes tool choice, citations, refusal and instruction-injection checks, plus cost per answer. The [first Ollama scorecard summary](documentation/phases/phase-6-mcp-and-assistant.md#assistant-evaluation) records the citation formatting failures.

```sh
make eval-retrieval          # Full SciFact dev retrieval, no model needed
make eval-ablation           # All six retrieval configurations (local, no LLM)
make eval-memory             # Editor memory on scripted editors, no model needed
make eval-precedents         # Claim hint cutoff, local reranker only
make eval                    # All evaluation stages
make eval ARGS="--limit 2"   # Smoke-test the model-based stages
make eval-compare            # Compare the latest scorecard with the saved baseline
```

The verification loop stage checks the fixed SciFact dev-100 claims and reports accuracy at each confidence cutoff, calibration, retries, critic rejections, review flags, and time and estimated cost per claim. Run it alone from `backend/` with `uv run --extra embeddings python -m evals run claim_loop`.

With the local backend running via `make dev`, open the **Evaluation** tab in the frontend to start a smoke test or full run, follow progress, and inspect saved runs. A stopped run keeps scores for completed stages. The tab provides JSON and Markdown downloads.

CLI runs write JSON and Markdown scorecards under `backend/evals/results/`. The committed baseline is [backend/evals/benchmarks/baselines/baseline.json](backend/evals/benchmarks/baselines/baseline.json). Pull requests targeting `main` check the BM25 + MiniLM default on a [fixed 50-claim sample](backend/evals/benchmarks/baselines/retrieval_ci.json). A manual CI run compares all 300 claims against [the full retrieval baseline](backend/evals/benchmarks/baselines/retrieval.json). [Phase 2 evaluation design](documentation/phases/phase-2-evaluation-harness.md)

### Baseline results

Full run on 2026-11-29 with Claude (Sonnet 5.5 for verdicts and the judge, Haiku 5.5 for extraction and grammar), commit `0578c6d`. Estimated cost $1.31, 11.7 minutes.

| Stage | Data | Metric | Score |
| --- | --- | --- | ---: |
| Retrieval (BM25) | 300 SciFact dev claims | Recall@1 / @3 / @10 | 71.2% / 85.2% / 94.2% |
| Retrieval (BM25) | 300 SciFact dev claims | Mean reciprocal rank | 0.809 |
| Verification | 100 claims (dev-100) | Verdict accuracy / macro-F1 | 82.0% / 0.821 |
| Verification | 100 claims (dev-100) | Flip rate / abstention rate | 4.3% / 39.0% |
| Verification, paired | 70 claims with gold evidence | Accuracy: retrieved vs. gold abstracts | 78.6% vs. 75.7% |
| Verification, paired | 70 claims with gold evidence | Citation precision / recall (retrieved) | 48.1% / 62.7% |
| Claim extraction | 16 paragraphs | Recall / precision | 93.8% / 85.7% |
| End-to-end | 16 paragraphs, 32 claims | Verdict accuracy | 84.4% |
| Grammar | 20 sentences | Recall / precision | 93.8% / 93.8% |

The claim judge agrees with all 20 hand-labelled pairs when run on Sonnet 5.5. Citations are scored per sentence, so loose sentence choice inside the right abstract lowers citation precision. Paragraph and grammar sets are small: one case moves those scores by three to six points.

### Phase 3 retrieval ablation

Run `make embed` against the local Qdrant service, then `make eval-ablation`. Each configuration searches the same 300 SciFact dev claims, and recall and MRR are scored on the 188 claims with gold papers.

| Retriever | Recall@1 | Recall@3 | Recall@10 | MRR | Mean search time per claim |
| --- | ---: | ---: | ---: | ---: | ---: |
| BM25 | 71.2% | 85.2% | 94.2% | 0.8088 | 0.1 ms |
| Vector (BGE Small) | 75.2% | 86.6% | 95.7% | 0.8400 | 12.4 ms |
| Hybrid (BM25 + vector) | 75.1% | 88.5% | 95.3% | 0.8440 | 12.2 ms |
| BM25 + MiniLM reranker | 75.4% | 89.1% | 94.1% | 0.8377 | 186.9 ms |
| Hybrid + MiniLM reranker | 76.6% | 90.0% | 95.8% | 0.8534 | 201.3 ms |
| Hybrid + BGE Base reranker | 74.4% | 87.7% | 96.1% | 0.8379 | 1,935.7 ms |

BM25 + MiniLM is the fastest option within one percentage point of the best recall@3. Times are means on the development Mac with Docker Qdrant. They include query embedding, search and reranking where applicable. Model loading and corpus indexing are outside the timed calls. BGE Base was measured with one CPU thread and cooldowns excluded from timing. The paid Claude dev-100 verdict comparison remains pending.

### Phase 4 verification ablation

The comparison runs the same dev-100 claims four ways. Base uses three full abstracts and prompt v2. The next version adds five-paper retrieval, budgeted sentences, and prompt v3. The final two versions add the citation critic and then the single retry.

From `backend/`, run one version and then resume the comparison in the same directory.

```sh
uv run --extra embeddings python -m evals run claim_loop --ablation \
  --ablation-dir evals/results/phase-4-dev100 --ablation-row base
uv run --extra embeddings python -m evals run claim_loop --ablation \
  --ablation-dir evals/results/phase-4-dev100
```

The second command runs all unfinished versions. The runner uses the configured LLM provider and writes JSON and Markdown scorecards plus `comparison.md`. It reuses completed rows when the data, settings, and Git revision match. With `LLM_PROVIDER=anthropic`, these runs incur model charges.

Dev-100 measurements are deferred. The results will determine whether the full loop improves accuracy without increasing verdicts that flip between supported and contradicted, and will inform the default confidence cutoff and new baseline. [Phase 4 outcome](documentation/phases/phase-4-self-correcting-verification.md#outcome)

</details>

<details>
<summary><strong>Running tests</strong></summary>

## Testing

| Command | What it does | Cost |
| --- | --- | --- |
| `make check` | Lint and format check (ruff), types (pyright), all tests with a fake model | Free |
| `make test-live` | Two tests against the real model in your settings | Free with Ollama |
| `make hooks` | Turn on pre-commit: ruff runs on changed files at each `git commit` | Free |

GitHub Actions runs `make check`'s steps on every push and pull request ([workflow](.github/workflows/ci.yml)).

</details>

<details>
<summary><strong>Code structure</strong></summary>

## Reading the code

The backend is split into layers; each layer only calls the one below it.

| Folder | Job |
| --- | --- |
| [`backend/app/api/`](backend/app/api/) | HTTP routes: `POST /review`, `POST /fact-check`, `GET /health` |
| [`backend/app/workflows/`](backend/app/workflows/) | The LangGraph graph: which agents run, in what order |
| [`backend/app/agents/`](backend/app/agents/) | One kind of review each; prompts in `prompts/<agent>/system.txt` and `user.txt` |
| [`backend/app/llm/`](backend/app/llm/) | LLM interface, Ollama and Anthropic clients, and pricing |
| [`backend/app/retrieval/`](backend/app/retrieval/) | Corpus loading, keyword and vector search, rank fusion, and reranking |
| [`backend/evals/`](backend/evals/) | SciFact datasets, evaluation runners, and scorecards |
| [`backend/app/models/`](backend/app/models/) | Data shapes (Pydantic) shared by all layers |
| [`backend/app/core/`](backend/app/core/) | Settings and logging |
| [`backend/app/main.py`](backend/app/main.py) | App factory: builds everything once at startup |
| [`backend/tests/`](backend/tests/) | Tests by feature, with separate integration and live suites. Shared helpers live in [support/](backend/tests/support/). |
| [`frontend/`](frontend/) | Next.js page |

A good reading order: `api/review.py` → `workflows/review_graph.py` → `agents/base.py` → `llm/base.py` → `llm/ollama.py`.

</details>

## Documentation

Design, decisions (ADRs) and the phase plans are in [`documentation/`](documentation/MAP.md). [Current state](documentation/architecture/current-state.md) describes the code file by file.
