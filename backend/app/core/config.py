"""Application settings, loaded once from environment variables and `backend/.env`."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]
# backend/.env, independent of the directory the app is started from
ENV_FILE = BACKEND_DIR / ".env"
# backend/data/scifact/corpus.jsonl, written by `make data`
DEFAULT_CORPUS_PATH = BACKEND_DIR / "data" / "scifact" / "corpus.jsonl"

# ollama: free, local models (default for development). anthropic: Claude API (paid).
Provider = Literal["ollama", "anthropic"]
DEFAULT_EMBEDDING_MODEL = "BAAI/bge-small-en-v1.5"
DEFAULT_RERANKER_MODEL = "cross-encoder/ms-marco-MiniLM-L6-v2"
DEFAULT_FACT_CHECK_TOP_K = 5
DEFAULT_MAX_RETRIES = 1
DEFAULT_RERANKER_RELEVANCE_THRESHOLD = 0.0
DEFAULT_QDRANT_URL = "http://localhost:6333"
VerificationMode = Literal["strong", "fast", "routed"]
RetrieverMode = Literal["bm25", "vector", "hybrid", "bm25_rerank", "hybrid_rerank"]


class Settings(BaseSettings):
    """All configuration in one place. Field names map to upper-case env variables."""

    model_config = SettingsConfigDict(
        env_file=ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Which LLM provider the app uses
    llm_provider: Provider = "ollama"

    # Ollama (local). No API key needed.
    ollama_host: str = "http://localhost:11434"
    ollama_fast_model: str = "qwen3:8b"
    ollama_strong_model: str = "qwen3:14b"
    ollama_num_ctx: int = Field(default=16384, gt=0)  # context window; Ollama's default is small
    ollama_think: bool = False  # let thinking models reason first (slower, sometimes better)

    # Anthropic (Claude API). SecretStr hides the key in logs and reprs.
    anthropic_api_key: SecretStr | None = None
    anthropic_fast_model: str = "claude-haiku-5-5"
    anthropic_strong_model: str = "claude-sonnet-5-5"

    # Optional sampling overrides used by the eval harness
    ollama_temperature: float | None = Field(default=None, ge=0, le=1)
    ollama_seed: int | None = Field(default=None, ge=0)

    # LLM call reliability
    llm_timeout_seconds: float = Field(default=120.0, gt=0)
    llm_max_retries: int = Field(default=3, ge=0)
    # Models think before answering and that counts toward this limit, so keep it generous
    llm_max_tokens: int = Field(default=16000, gt=0)

    # Fact-checking
    verification_mode: VerificationMode = "strong"
    verification_escalation_threshold: float = Field(default=0.8, ge=0, le=1)
    fact_check_cache_enabled: bool = True
    retriever: RetrieverMode = "bm25_rerank"
    embedding_model: str = DEFAULT_EMBEDDING_MODEL
    reranker_model: str = DEFAULT_RERANKER_MODEL
    qdrant_url: str = DEFAULT_QDRANT_URL
    rerank_candidates: int = Field(default=20, gt=0)
    corpus_path: Path = DEFAULT_CORPUS_PATH
    fact_check_top_k: int = Field(default=DEFAULT_FACT_CHECK_TOP_K, gt=0)
    context_token_budget: int = Field(default=4096, gt=0)  # source block only
    max_retries: int = Field(default=DEFAULT_MAX_RETRIES, ge=0, le=1)  # claim search retries
    reranker_relevance_threshold: float = Field(
        default=DEFAULT_RERANKER_RELEVANCE_THRESHOLD, allow_inf_nan=False
    )
    confidence_threshold: float | None = Field(default=None, ge=0, le=1)
    fact_check_max_claims: int = Field(default=20, gt=0)  # claims checked per draft
    fact_check_max_concurrency: int = Field(default=4, gt=0)  # claims checked at once
    # Also fact-check inside POST /review (ADR 0010); off because it makes many model calls
    review_include_fact_check: bool = False

    # Durable editorial reviews
    database_url: SecretStr | None = None
    demo_mode: bool = False
    demo_secure_cookies: bool = True
    workspace_ttl_days: int = Field(default=7, ge=1)
    admin_password_hash: SecretStr | None = None
    editor_smtp_host: str | None = None
    editor_smtp_port: int = Field(default=587, ge=1, le=65535)
    editor_smtp_starttls: bool = True
    editor_smtp_username: str | None = None
    editor_smtp_password: SecretStr | None = None
    editor_email_from: str | None = None
    editor_app_url: str | None = None
    audit_local_enabled: bool = False
    audit_ip_hash_key: SecretStr | None = None
    review_worker_concurrency: int = Field(default=2, gt=0)

    # MCP exposes only read tools unless explicitly enabled.
    mcp_allow_write: bool = False
    mcp_token: SecretStr | None = None

    # Encryption key for editor-owned MCP client credentials.
    connector_token_key: SecretStr | None = None
    connector_oauth_callback_url: str | None = None
    connector_github_client_id: str | None = None
    connector_github_client_secret: SecretStr | None = None
    connector_allowed_hosts: list[str] = []
    demo_connector_calls_per_minute: int = Field(default=12, gt=0)

    # Demo admission limits
    demo_max_draft_words: int = Field(default=1500, gt=0)
    demo_reviews_per_hour: int = Field(default=5, gt=0)
    demo_reviews_per_day: int = Field(default=20, gt=0)
    demo_questions_per_review: int = Field(default=10, gt=0)
    ip_writes_per_minute: int = Field(default=60, gt=0)
    admin_logins_per_minute: int = Field(default=5, gt=0)
    daily_budget_usd: float = Field(default=1.0, ge=0, allow_inf_nan=False)
    monthly_budget_usd: float = Field(default=30.0, ge=0, allow_inf_nan=False)

    # App
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    cors_origins: list[str] = ["http://localhost:3000"]

    @model_validator(mode="after")
    def _require_provider_key(self) -> "Settings":
        if self.demo_mode and not self.database_url:
            raise ValueError("DEMO_MODE requires DATABASE_URL.")
        if self.llm_provider == "anthropic" and self.anthropic_api_key is None:
            raise ValueError(
                "LLM_PROVIDER is 'anthropic' but ANTHROPIC_API_KEY is not set. "
                "Add it to backend/.env (see backend/.env.example) or the environment, "
                "or use LLM_PROVIDER=ollama for free local models."
            )
        return self


@lru_cache
def get_settings() -> Settings:
    """Return the settings, reading the environment only on the first call."""
    return Settings()
