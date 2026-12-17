.PHONY: start stop restart rebuild logs ps dev worker data embed install hooks lint format typecheck test test-live test-integration check eval-retrieval eval-ablation eval-memory eval-precedents eval eval-compare

# --- Docker ---
start:
	docker compose up -d backend worker

stop:
	docker compose stop backend worker qdrant postgres

restart:
	docker compose restart backend worker

rebuild:
	docker compose up -d --build backend worker

logs:
	docker compose logs -f backend worker

ps:
	docker compose ps

# --- Local development (uv) ---
# Run the backend without Docker, reloading on code changes
dev:
	uv run --extra embeddings uvicorn --factory evals.web:create_app --reload --port 8000

worker:
	uv run --extra embeddings python -m app.worker

# Download the SciFact corpus once into data/ (gitignored)
data:
	uv run python -m scripts.download_scifact

install:
	uv sync

lint:
	uv run ruff check .
	uv run ruff format --check .

format:
	uv run ruff format .

typecheck:
	uv run pyright

test:
	uv run pytest

# Calls the real model from your settings (Ollama: free). Not run by check or CI.
test-live:
	uv run --extra embeddings pytest -m live -v

test-integration:
	uv run pytest -m integration

# Turn on the pre-commit checks for this clone (once)
hooks:
	cd .. && uv run --project backend pre-commit install

check: lint typecheck test

embed:
	uv run --extra embeddings python -m scripts.embed_corpus $(ARGS)

eval-retrieval:
	uv run --extra embeddings python -m evals run retrieval $(ARGS)

eval-ablation:
	uv run --extra embeddings python -m evals.experiments.ablation

# Replays scripted editors. No model calls.
eval-memory:
	uv run python -m evals run memory $(ARGS)

eval-precedents:
	uv run --extra embeddings python -m evals run precedents

eval:
	uv run --extra embeddings python -m evals run all $(ARGS)

eval-compare:
	uv run python -m evals compare $(ARGS)
