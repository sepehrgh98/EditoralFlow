# EditoralFlow

**An editorial review workspace with evidence-backed fact-checking.**

Paste a draft to get grammar and style feedback. Turn on fact-checking to see which claims are supported, contradicted, or lack enough evidence. Select a highlighted sentence to inspect the exact source lines behind its verdict.

[Quick start](#quick-start) · [How it works](#how-it-works) · [Benchmarks](#evaluation) · [Roadmap](documentation/product/roadmap.md)

## What you can do

| Feature | What you get |
| --- | --- |
| **Review a draft** | Grammar and style scores, issue lists, and summaries from two agents running in parallel. |
| **Check factual claims** | Verdicts grounded in SciFact abstracts. The verifier cites the source sentences it used and abstains when the evidence is insufficient. |
| **Compare retrieval modes** | Switch between BM25, vector search, hybrid search, and reranked variants. The default uses BM25 to find candidates and MiniLM to rerank them. |
| **Inspect evaluations** | Run smoke tests and full evaluations from the local Evaluation tab. Inspect results, download scorecards, and track estimated model spend. |

**Phase 3 is merged.** On SciFact dev, the default retrieved **89.07% recall@3**, up from **85.15%** for BM25 alone. The paid Claude verdict comparison remains deferred. [Retrieval ablation](#phase-3-retrieval-ablation)

## How it works

```mermaid
flowchart LR
    Draft["Draft in Next.js"] --> API["FastAPI review endpoint"]
    API --> Graph["LangGraph workflow"]
    Graph --> Grammar["Grammar agent"]
    Graph --> Style["Style agent"]
    Graph --> Claims["Claim extraction (optional)"]
    Claims --> Search["Search SciFact abstracts"]
    Search --> Verify["Verify and cite sentences"]
    Grammar --> Review["Review results"]
    Style --> Review
    Verify --> Review
```

Run the review models locally with Ollama or configure Claude. The backend records model latency, token usage, and estimated cost. Fact-checking is also available through `POST /fact-check`.

## Requirements

- macOS or Linux
- [uv](https://docs.astral.sh/uv/) (Python packages; installs Python 3.12 for you)
- [Node.js](https://nodejs.org/) for the frontend
- [Ollama](https://ollama.com/) for the free local model
- Docker (optional; to run the backend in a container)

## Quick start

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

**6. Open http://localhost:3000**, paste an article and click **Review**. A review takes about 10 to 30 seconds on the local model. With `REVIEW_INCLUDE_FACT_CHECK=true`, Review also checks the draft against SciFact. Select a highlighted sentence to inspect the verdict and cited evidence.

### Fact-check an article through the API

Open http://localhost:8000/docs and try `POST /fact-check` with `{"article":"Your draft here."}`. The response includes each claim's verdict, any cited SciFact sentences, and counts by verdict.

If the corpus is missing, `POST /fact-check` returns 503 with setup instructions and grammar and style review remain available. To include fact-checking in `POST /review`, set `REVIEW_INCLUDE_FACT_CHECK=true` and restart. The review then shows highlighted claims and citations alongside grammar and style. With that flag enabled the server requires a loadable corpus at startup.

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
| `LLM_PROVIDER` | `ollama` | `ollama` (local, free) or `anthropic` (Claude, paid) |
| `OLLAMA_FAST_MODEL` | `qwen3:8b` | Local model for the agents |
| `OLLAMA_THINK` | `false` | Let the model reason first: slower, sometimes better |
| `ANTHROPIC_FAST_MODEL` | `claude-haiku-5-5` | Claude model for the agents |
| `LLM_TIMEOUT_SECONDS` | `120` | Give up on one model call after this long |
| `LOG_LEVEL` | `INFO` | `DEBUG` shows more detail |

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

## Evaluation

Install SciFact with `make data` before running the evaluations. Model-based stages use the provider set by `LLM_PROVIDER` (local Ollama by default; the committed baseline used `anthropic`). Each run records its estimated cost.

```sh
make eval-retrieval          # Full SciFact dev retrieval, no model needed
make eval-ablation           # All six retrieval configurations (local, no LLM)
make eval                    # All evaluation stages
make eval ARGS="--limit 2"   # Smoke-test the model-based stages
make eval-compare            # Compare the latest scorecard with the saved baseline
```

The verification loop stage checks the fixed SciFact dev-100 claims and reports accuracy at each confidence cutoff, calibration, retries, critic rejections, review flags, and time and estimated cost per claim. Run it alone from `backend/` with `uv run --extra embeddings python -m evals run claim_loop`.

To compare the four Phase 4 variants, add `--ablation` to that command. It uses the configured LLM provider and writes a comparison table plus per-variant JSON and Markdown scorecards. Use `--ablation-row base|context|self-check|retry` to run a single variant, and `--ablation-dir PATH` to resume with the same settings, data and commit. The measured comparison is pending.

With the local backend running via `make dev`, open the **Evaluation** tab in the frontend to start a smoke test or full run, follow progress, and inspect saved runs. A stopped run keeps scores for completed stages. The tab provides JSON and Markdown downloads.

CLI runs write JSON and Markdown scorecards under `backend/evals/results/`. The committed baseline is [backend/evals/baseline.json](backend/evals/baseline.json). Pull requests targeting `main` check the BM25 + MiniLM default on a [fixed 50-claim sample](backend/evals/retrieval_ci_baseline.json). A manual CI run compares all 300 claims against [the full retrieval baseline](backend/evals/retrieval_baseline.json). [Phase 2 evaluation design](documentation/phases/phase-2-evaluation-harness.md)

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

## Testing

| Command | What it does | Cost |
| --- | --- | --- |
| `make check` | Lint and format check (ruff), types (pyright), all tests with a fake model | Free |
| `make test-live` | Two tests against the real model in your settings | Free with Ollama |
| `make hooks` | Turn on pre-commit: ruff runs on changed files at each `git commit` | Free |

GitHub Actions runs `make check`'s steps on every push and pull request ([workflow](.github/workflows/ci.yml)).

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
| [`backend/tests/`](backend/tests/) | Tests; `fakes.py` holds the fake model |
| [`frontend/`](frontend/) | Next.js page |

A good reading order: `api/review.py` → `workflows/review_graph.py` → `agents/base.py` → `llm/base.py` → `llm/ollama.py`.

## Documentation

Design, decisions (ADRs) and the phase plans are in [`documentation/`](documentation/MAP.md). [Current state](documentation/architecture/current-state.md) describes the code file by file.
