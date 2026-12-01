---
title: Current state
summary: What the code does today, file by file, and its known weaknesses. Update after every phase.
status: current
updated: 2026-11-30
---

# Current state

Snapshot through Phase 4 commit 8. The bounded verification loop, confidence evaluation, verification ablation runner, and review badges are implemented on `phase-4`. The measured comparison, default confidence cutoff, and new baseline are pending. The frontend offers one Review workflow for grammar and style. When fact-checking is enabled in review, it also displays highlighted draft sentences and citations. The API exposes standalone fact-checking through `POST /fact-check`.

With LangSmith tracing enabled in the backend process, the graph run is named `EditoralFlow Review`. Traces include full inputs, outputs and error messages (ADR 0012), plus span metadata such as claim ID, retrieved documents, model, latency, verdict and citation IDs. Search, verification and structured model calls add child spans under the graph nodes.

The public SciFact trace command in `backend/scripts/trace_scifact.py` runs a dataset claim by ID and records full inputs and outputs for that run.

From `backend/`, run `uv run python -m evals datasets` after `make data` to see the gold label counts for SciFact dev and the fixed dev-100 sample. The loader keeps the evidence abstract IDs and each alternative set of rationale sentence indices.

`make eval-retrieval` uses the configured retriever on SciFact dev and writes JSON and Markdown scorecards under `backend/evals/results/`. Pass `ARGS="--ci-sample"` to use the 50-claim CI sample.

`make eval-ablation` compares all six Phase 3 retrieval configurations on the same 300 SciFact dev claims. It times each search call and writes the complete per-mode results under `backend/evals/results/ablation/`.

The standalone verifier evaluation CLI runs the verifier on whole abstracts with the configured retriever (BM25 + MiniLM by default) and with gold abstracts on SciFact dev-100. Its JSON scorecard contains paired verdict and citation metrics. Agent prompt versions are explicit class attributes. Verifier prompt version 3 uses six worked examples from SciFact train, asks for confidence in the chosen label from 0 to 1, and tells the model to cite only the sentences that carry evidence. Verifier evals use temperature zero and seed 42 with Ollama. Anthropic uses provider sampling defaults.

The `claim_loop` stage runs each SciFact dev-100 claim directly through the same claim workflow used by the API. Its scorecard saves per-claim verdicts and confidence, accuracy versus coverage for decisive verdicts that passed the evidence checks, and calibration by confidence decile. Calibration compares the last model-stated label and confidence with the answer key and skips claims with no model answer on the last attempt. Retry and needs-review rates use all claims as the denominator. Critic rejection rate uses all critic calls, including both attempts when applicable. Time per claim is wall-clock elapsed time, including retrieval and reranking. Cost per claim is unavailable if any call lacks pricing.

The verification ablation is available from `backend/` via `uv run --extra embeddings python -m evals run claim_loop --ablation`. It compares the historical verifier prompt and three full abstracts against budgeted context and prompt v3, then adds the critic and retry separately. All four variants use BM25 + MiniLM and the same dev-100 claims with the confidence cutoff unset. It saves a scorecard for each completed variant and a comparison table. Use `--ablation-row` to select one variant and `--ablation-dir` to resume from the same directory with matching data, settings, and Git revision. Measured results are pending.

The extraction and end-to-end evaluation commands use 16 committed SciFact paragraphs. The first grades claim coverage and precision. The second grades verdicts from the full fact-check graph, counting missed gold claims as wrong. Both use the same one-to-one claim judge.

The grammar evaluation uses 20 committed SciFact sentence cases, including four clean controls. The seeded generator records edits that the runner uses to score precision and recall against the production grammar agent.

`make eval` runs all six evaluations and writes one JSON and Markdown scorecard. Each model-based stage records its calls, tokens and estimated cost (from `app/llm/pricing.py`) under `spend`, and the command prints the run's estimated total. `make eval-compare` compares a saved run with the committed baseline in `backend/evals/baseline.json`, a full Claude run from 2026-11-29 (results in the README). For a retrieval-only comparison, `ARGS="--stage retrieval"` uses `backend/evals/retrieval_baseline.json`. LangSmith experiment uploads are opt-in and run after local files are written.

The frontend **Evaluation** tab connects to the local development backend from `make dev`. It starts smoke and full runs, displays progress and results, and keeps a history of stopped, failed, interrupted and completed runs. Downloads include completed results from incomplete runs.

## What it does

Paste an article in the frontend; a grammar agent and a style agent review it in parallel and each return a score from 0 to 100, a list of issues and a summary. By default the agents run on a local model through Ollama (free); Claude can be used by setting `LLM_PROVIDER=anthropic`.

## Request flow

1. `frontend/src/app/page.tsx` sends the draft to `POST /review`.
2. `backend/app/api/review.py` validates the body and runs the review graph built at startup.
3. `backend/app/workflows/review_graph.py`: Prepare draft tidies the text, then Grammar and Style run at the same time, then Merge results builds the response and logs the review's total tokens, time and cost.
4. Each agent (`backend/app/agents/`) sends its system prompt and the article to `LLMClient.generate_structured(..., AgentResult)`.
5. `backend/app/llm/ollama.py` (or `anthropic.py`) asks the model for an answer in the `AgentResult` shape, validates it, retries once if invalid, and logs model, tokens, latency and cost.
6. The API returns `{grammar_result, style_result}` by default and includes `fact_check_result` when `REVIEW_INCLUDE_FACT_CHECK=true`. LLM failures return 503 (unreachable, timeout) or 502 (invalid answer) with a clear `detail`.

`POST /fact-check` validates the same article body as `/review` and runs the fact-check graph. It extracts claims, uses the configured `RETRIEVER` to search SciFact, and returns verdicts, citations, per-claim confidence, `needs_review` flags, retry counts and verdict counts. The verification trace includes confidence. A fast-tier proof critic checks decisive verdicts using the claim, label and exact cited sentences. The `Check cited proof` span records the judgment and reason, or a skip when the verifier abstains. The verifier uses zero confidence when no source sentences are available or when a verdict is discarded for missing valid citations. BM25 with MiniLM reranking is the default. The graph searches for five papers by default, uses the configured cross-encoder to rank sentences, and includes whole sentences and their neighbours within the configured source budget. It renders the chosen sentences in paper and sentence order. The `Assemble context` trace span includes the selected text and its map to original paper IDs and sentence indices. Selecting a vector-based mode requires a populated model-specific Qdrant index. The backend fails at startup with a `make embed` hint if the index is missing. The server builds the index at startup. If the corpus cannot load, fact-check requests return 503 with the reason and health reports `fact_check: unavailable`. When review is configured to include fact-checking, a corpus load failure stops startup.

If the critic rejects the proof, or the verifier abstains with empty or off-topic context, the graph can retry once. A fast-tier query rewriter suggests two searches. The graph fuses those rankings with the original ranking using reciprocal rank fusion and checks the new sources against the original claim. Off-topic means the best raw sentence score is below `RERANKER_RELEVANCE_THRESHOLD` (zero for the default MiniLM model). After the last attempt, rejected proof or an off-topic or empty abstention gives `not_enough_info` with `needs_review=true`. An optional `CONFIDENCE_THRESHOLD` flags below-threshold results at the same gate. Each result retains the last verifier confidence even if the gate changes the label. The Review UI shows the flag on draft highlights, claim lists, and the selected evidence.

## Files

| Path | Role |
| --- | --- |
| `backend/app/main.py` | `create_app()` factory: settings, logging, CORS; at startup builds the LLM client, configured retriever and graphs once. Started with `uvicorn --factory app.main:create_app` |
| `backend/app/api/review.py` | `POST /review`: rejects blank articles (422), maps `LLMError` to 503 and `LLMOutputError` to 502 |
| `backend/app/api/fact_check.py` | `POST /fact-check`: runs the fact-check graph with the configured concurrency limit |
| `backend/app/api/schemas.py`, `errors.py` | Shared article validation (422 for blank text) and model error mapping (502 or 503) |
| `backend/app/api/health.py` | `GET /health`: status, LLM provider and fact-check readiness |
| `backend/app/api/deps.py` | Reads settings and graphs from app state; returns 503 when fact-checking is unavailable |
| `backend/app/core/config.py` | `Settings` (pydantic-settings) from env and `backend/.env`: provider (`ollama` default, or `anthropic`), Ollama host/models/context/thinking, Anthropic key and models, LLM timeout/retries/max tokens, corpus path, fact-check limits, `CONTEXT_TOKEN_BUDGET` (4,096 by default, conservatively estimated at one token per UTF-8 byte of rendered sources), `MAX_RETRIES` (one by default), relevance and confidence thresholds, review fact-check flag, log level and CORS. Fails clearly if Anthropic is chosen without a key |
| `backend/app/core/tracing.py` | Configures an opt-in LangSmith client for both graph entry points and filters trace data |
| `backend/app/core/logging.py` | `setup_logging(level)`: one log format; quiets routine logs from `httpx` and `bm25s` |
| `backend/app/llm/base.py` | `LLMClient` async interface (`generate`, `generate_structured`, tier `fast`/`strong`), `LLMResponse`, `Usage`, `LLMError`, `LLMOutputError`, `log_usage()` |
| `backend/app/llm/ollama.py` | `OllamaClient`: local models (default `qwen3:8b` / `qwen3:14b`), JSON-schema `format`, one retry on an invalid answer, clear errors when Ollama is down or a model is missing |
| `backend/app/llm/anthropic.py` | `AnthropicClient`: Claude via JSON outputs; SDK retries/backoff and timeout from settings; refusal and cut-off errors; one retry on an invalid answer |
| `backend/app/llm/pricing.py` | Price table and `estimate_cost()` |
| `backend/app/llm/factory.py` | `build_llm_client(settings)` picks the client from `LLM_PROVIDER` |
| `backend/app/agents/base.py` | Generic `BaseAgent[R]`: loads `prompts/<agent>/system.txt` and `user.txt`, checks the declared slots, fills them in one pass (`run(**values)`), calls `generate_structured` with the agent's `output_schema` and `tier`, returns result + usage. `ReviewAgent` adds `review(article)` with `AgentResult` |
| `backend/app/agents/grammar.py`, `style.py` | `GrammarAgent`, `StyleAgent`: `ReviewAgent`s that name their prompt folder |
| `backend/app/agents/claim_extractor.py` | `ClaimExtractor` (fast tier, slot `article`): `extract(draft)` returns `Claim`s numbered `c1`..., empty and repeated claims removed, at most `max_claims` (20) |
| `backend/app/agents/context.py` | Ranks retrieved sentences with the cross-encoder, fits relevant sentences and neighbours into the budget, and produces the numbered source block and corpus coordinates |
| `backend/app/agents/verifier.py` | `Verifier` (strong tier, slots `claim`, `passages`): reads numbered source sentences, asks for `explanation`, `sentence_numbers`, `label` and `confidence`, builds citations from the corpus, downgrades unproven verdicts to `not_enough_info`; no model call when there are no source sentences |
| `backend/app/agents/critic.py` | `ProofCritic` (fast tier) checks whether the cited sentences justify the verifier’s label and returns `holds` and a short reason |
| `backend/app/agents/query_rewriter.py` | `QueryRewriter` (fast tier) produces two distinct alternatives for corpus search |
| `backend/app/agents/prompts/` | `verifier/` (judge only from the given sentences; when unsure, can't tell); `critic/` (judge whether the cited proof is sufficient); `query_rewriter/` (suggest alternative searches); `claim_extractor/` (rules for atomic, self-contained claims plus one worked example); `grammar/` and `style/`, each with `system.txt` (job, rules, 0-100 score scale) and `user.txt` (`{article}` slot) |
| `backend/app/retrieval/corpus.py` | `Document` (doc id, title, numbered sentences), `Corpus` (count, iterate, lookup by id), `load_corpus(path)` for SciFact-format files; clear errors for a missing or broken file |
| `backend/app/retrieval/base.py` | `Passage` (document + score) and the async `Retriever` interface: `search(query, k)` |
| `backend/app/retrieval/bm25.py` | `BM25Retriever` (`bm25s` + English stemming, stopwords dropped), title + abstract indexed in memory (about 0.35 s for 5,183 abstracts); returns up to k passages with score > 0 |
| `backend/app/retrieval/embeddings.py` | `Embedder` runs BGE Small on CPU via the optional `embeddings` dependency extra. It returns normalized 384-dimensional vectors by default, batches paper text and prefixes queries for passage search. |
| `backend/app/retrieval/vector.py` | `VectorRetriever` uses Qdrant cosine search and maps result IDs to the original corpus documents. Available to standalone retrieval evals. |
| `backend/app/retrieval/fusion.py` | `HybridRetriever` runs BM25 and vector search concurrently, takes up to 20 papers from each, and merges by reciprocal rank before returning the requested count. Available to standalone retrieval evals. |
| `backend/app/retrieval/rerank.py` | `CrossEncoderReranker` scores claim and paper pairs on CPU via the optional `embeddings` extra. `RerankingRetriever` takes up to 20 candidates by default, sorts by the new scores, and preserves first-stage order on ties. Available to standalone retrieval evals. |
| `backend/app/retrieval/factory.py` | Builds and manages the configured retriever for API startup and evals. Reuses the paper reranker for sentence scoring or loads the configured cross-encoder for modes without paper reranking. Vector modes validate their index before loading the embedding model. |
| `backend/scripts/embed_corpus.py` | `make embed` embeds each title and abstract in batches and publishes the completed model-specific Qdrant index. An index rebuild switches the search alias after upload. |
| `backend/evals/web.py`, `progress.py`, `spend.py` | Local evaluation API, progress and spend callbacks, cancellation and persisted run history. `spend.py` adds up each stage's LLM usage through the `usage_listener` hook in `app/llm/base.py`, so the panel shows live and per-run estimated cost. The development app wraps the product app |
| `frontend/src/app/evaluation/page.tsx` | Evaluation controls, run history, live stage progress, scores and case details |
| `backend/scripts/make_grammar_cases.py` | Regenerates the committed grammar cases from reviewed SciFact source sentences with seed 42 |
| `backend/scripts/download_scifact.py` | `make data`: downloads the official SciFact release once into `backend/data/scifact/` (gitignored), keeps `corpus.jsonl` (5,183 abstracts) and the claim files, extracting only those named files |
| `backend/app/models/review.py` | `Issue`, `AgentResult` (score 0-100), `ReviewResponse` (with optional `fact_check_result`, left out of the JSON when absent), with field descriptions the model reads |
| `backend/app/models/fact_check.py` | `Claim`, `Citation`, `Verdict` (labels `supported` / `contradicted` / `not_enough_info`), `ClaimResult` with `confidence`, `needs_review` and `retries`, and `FactCheckResponse` with `counts` computed from results |
| `backend/app/workflows/state.py` | `ReviewInput`, `ReviewState` (with a `usage` reducer and optional `fact_check_result`), `ReviewUpdate` |
| `backend/app/workflows/review_graph.py` | LangGraph graph: Prepare draft -> Grammar and Style (and Fact-check, if a fact-check graph is given) in parallel -> Merge results; `build_review_graph(llm, fact_check=None, *, fact_check_max_concurrency=4)`, `run_review(graph, article)` |
| `backend/app/workflows/fact_check_state.py` | `FactCheckState` (`results` and `usage` reducers) and the per-claim `ClaimState` (evidence, verdict, critique and retry state) |
| `backend/app/workflows/fact_check_graph.py` | `build_fact_check_graph()` extracts claims, sends each to the shared `build_claim_graph()` workflow, and collects results in claim order. The claim graph retrieves, assembles, verifies, checks the proof, and may rewrite the searches and retry once before its final gate |
| `backend/evals/` | Offline evaluation package. `datasets.py` loads the SciFact dev answer key and selects dev-100 using `data/dev100_ids.json`. `__main__.py` provides the datasets command. `metrics.py` computes retrieval, verdict and citation scores from supplied data. `runners/retrieval.py` scores rankings from the configured retriever, `runners/verifier.py` scores normal and oracle verdicts and citations, `runners/extraction.py` and `runners/end_to_end.py` grade paragraphs using `judge.py`, `runners/grammar.py` scores planted edits, `runners/claim_loop.py` scores the claim loop and confidence, and `report.py` writes JSON and Markdown scorecards and compares metrics. `langsmith_upload.py` publishes completed runs on request |
| `backend/tests/` | pytest suite (config, fake, Ollama, Anthropic, factory, pricing, agent, graph and API tests); `fixtures/scifact_corpus.jsonl` is a 5-abstract fictional corpus used instead of the download; `fakes.py` holds deterministic `FakeEmbedder` and `FakeReranker` doubles and `FakeLLM` (canned answers in order or from a responder function, schema validation, call recording); async tests via pytest-asyncio |
| `backend/.env.example` | Every setting with defaults and comments |
| `backend/pyproject.toml`, `uv.lock`, `.python-version` | Dependencies and ruff/pyright/pytest config, managed by uv; Python pinned to 3.12 to match the Docker image |
| `backend/Dockerfile`, `docker-compose.yml` | Backend image installed from the lock with the embeddings extra for sentence scoring; Compose points `OLLAMA_HOST` at the Mac (`host.docker.internal`) and starts a Qdrant service with a persistent volume and a localhost-only port |
| `Makefile`, `backend/Makefile` | `make start` / `stop` / `logs` (Docker), `make dev` (without Docker), `make check` (ruff lint + format check, pyright, tests), `make test-live` (real model), `make hooks` (turn on pre-commit), `make data` (download SciFact), `make embed` (write the SciFact vectors to Qdrant), `make eval-retrieval` (score the selected retriever on SciFact dev), `make eval-ablation` (compare six retrieval configurations), `make eval` (all stages), `make eval-compare` (compare with the baseline) |
| `.github/workflows/ci.yml` | GitHub Actions: on every push and pull request, ruff, pyright and pytest for the backend. On PRs targeting `main`, a separate job runs the default BM25 + MiniLM mode on a fixed 50-claim sample, caches the MiniLM weights and checks the sample baseline. A manual run checks all 300 claims |
| `.pre-commit-config.yaml` | ruff check and format on changed backend files at each commit |
| `backend/tests/test_live.py` | Live tests against the model in settings; marker `live`, skipped unless `make test-live` |
| `frontend/src/app/page.tsx` | Sends the draft to the review API and displays scores, issues and optional fact-check evidence |
| `frontend/src/app/fact-check.tsx` | Matches claim source sentences against the draft, highlights verdicts, shows evidence for matched and unmatched claims, and displays a Needs review badge when the API flags a claim |

## Known weaknesses

- In the historical baseline, the verifier over-abstained: 12 of its 18 wrong verdicts on dev-100 were "not enough info" when the evidence settled the claim, and oracle mode abstained on 15 of 70 claims with gold evidence. See the [Phase 3 Checker fix](../phases/phase-3-hybrid-retrieval.md#step-0-the-checker-fix) for the prompt change and the status of the dev-100 comparison.
- The provisional default raised recall@3 from 85.2% to 89.1% on SciFact dev. The Phase 4 dev-100 comparison is pending, so the impact of the completed verification loop on accuracy and flip rate remains unmeasured.
- The paragraph (16) and grammar (20) evaluation sets are small, so their scores move several points per case.
- Frontend has no automated checks in CI. Phase 1 verified the live browser flow on five SciFact claims. Phase 2 evaluates the backend stages and the fact-check graph.
- The local 8B model sometimes reports an issue under the wrong agent (a style issue from the grammar agent) or merges two problems into one issue. The Phase 2 grammar evaluation measures planted-error precision and recall on 20 sentences.
- Ollama answers one request at a time unless `OLLAMA_NUM_PARALLEL` is raised, so the two agents' calls queue there.
- The style check judges against general good writing, not a house style guide; the Phase 5 style-guide agent will retrieve the publication's rules and cite them.
- If one agent fails, the whole review fails; partial results are left for a later phase.
- The frontend shows a generic review error. The API supplies the error detail.
