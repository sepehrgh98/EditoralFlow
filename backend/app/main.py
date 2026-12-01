"""App factory. Start with: uvicorn --factory app.main:create_app

Nothing is built when this module is imported. `create_app()` reads the settings, and at
startup the LLM client, the corpus search index and the graphs are built once and shared
by all requests.
"""

import logging
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.routing import Route

from app.agents.style_guide import load_style_guide
from app.api import fact_check, health, review, reviews
from app.core.config import Settings, get_settings
from app.core.logging import setup_logging
from app.llm.base import LLMClient
from app.llm.factory import build_llm_client
from app.mcp.server import MCPHTTP, create_http_manager
from app.retrieval.base import Retriever
from app.retrieval.bm25 import BM25Retriever
from app.retrieval.corpus import Corpus, CorpusError, load_corpus
from app.retrieval.factory import build_context_assembler, build_retriever, build_style_guide_agent
from app.storage.checkpoints import open_review_checkpointer
from app.storage.reviews import ReviewRepository
from app.tools.catalog import build_tools
from app.tools.registry import ToolRegistry
from app.workflows.fact_check_graph import FactCheckGraph, build_fact_check_graph
from app.workflows.review_graph import ReviewGraph, build_review_graph
from app.workflows.review_worker import ReviewWorker

logger = logging.getLogger(__name__)


async def _fact_check_graph(
    settings: Settings, llm: LLMClient, retriever: Retriever
) -> FactCheckGraph:
    return build_fact_check_graph(
        llm,
        retriever,
        top_k=settings.fact_check_top_k,
        context_assembler=await build_context_assembler(settings, retriever),
        max_retries=settings.max_retries,
        reranker_relevance_threshold=settings.reranker_relevance_threshold,
        confidence_threshold=settings.confidence_threshold,
        max_claims=settings.fact_check_max_claims,
    )


@asynccontextmanager
async def build_fact_check(settings: Settings, llm: LLMClient) -> AsyncIterator[FactCheckGraph]:
    """Build the fact-check graph and keep its retriever open for the caller."""
    async with build_retriever(settings) as retriever:
        yield await _fact_check_graph(settings, llm, retriever)


@dataclass(frozen=True)
class BackendServices:
    repository: ReviewRepository | None
    fact_check_graph: FactCheckGraph | None
    fact_check_error: str
    editorial_graph: ReviewGraph | None
    tools: ToolRegistry


@asynccontextmanager
async def open_services(settings: Settings, client: LLMClient) -> AsyncIterator[BackendServices]:
    """Keep the data sources open for the HTTP app or a stdio connection."""
    async with AsyncExitStack() as resources:
        corpus: Corpus | None = None
        retriever: Retriever | None = None
        fact_check_graph: FactCheckGraph | None = None
        fact_check_error = ""
        try:
            corpus = load_corpus(settings.corpus_path)
            retriever = await resources.enter_async_context(build_retriever(settings, corpus))
            fact_check_graph = await _fact_check_graph(settings, client, retriever)
            logger.info("Fact-check ready: retriever=%s", settings.retriever)
        except CorpusError as exc:
            if settings.review_include_fact_check:
                raise RuntimeError(f"REVIEW_INCLUDE_FACT_CHECK is true, but: {exc}") from exc
            fact_check_error = str(exc)
            logger.warning("Fact-checking unavailable: %s", exc)

        repository = None
        editorial_graph = None
        if settings.database_url:
            database_url = settings.database_url.get_secret_value()
            repository = ReviewRepository(database_url)
            await repository.initialize()
            checkpointer = await resources.enter_async_context(
                open_review_checkpointer(database_url)
            )
            editorial_graph = build_review_graph(
                client,
                fact_check=fact_check_graph,
                fact_check_max_concurrency=settings.fact_check_max_concurrency,
                checkpointer=checkpointer,
                editorial=True,
                revision_store=repository,
                style_guide=await build_style_guide_agent(settings, client),
            )

        guide = load_style_guide()
        tools = build_tools(
            corpus=corpus,
            retriever=retriever,
            fact_check_graph=fact_check_graph,
            fact_check_max_concurrency=settings.fact_check_max_concurrency,
            repository=repository,
            review_graph=editorial_graph,
            style_guide=guide,
            style_retriever=BM25Retriever(guide),
        )
        yield BackendServices(
            repository, fact_check_graph, fact_check_error, editorial_graph, tools
        )


def create_app(settings: Settings | None = None, llm: LLMClient | None = None) -> FastAPI:
    """Build the FastAPI app. Tests pass their own settings and a FakeLLM."""
    settings = settings or get_settings()
    setup_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        client = llm or build_llm_client(settings)
        async with open_services(settings, client) as services, AsyncExitStack() as resources:
            app.state.settings = settings
            app.state.review_repository = services.repository
            app.state.fact_check_graph = services.fact_check_graph
            app.state.fact_check_error = services.fact_check_error
            app.state.graph = build_review_graph(
                client,
                fact_check=services.fact_check_graph
                if settings.review_include_fact_check
                else None,
                fact_check_max_concurrency=settings.fact_check_max_concurrency,
            )
            app.state.editorial_graph = services.editorial_graph
            if services.repository is not None and services.editorial_graph is not None:
                worker = ReviewWorker(
                    services.repository,
                    services.editorial_graph,
                    concurrency=settings.review_worker_concurrency,
                )
                await resources.enter_async_context(worker.run())
            mcp_http = create_http_manager(services.tools)
            await resources.enter_async_context(mcp_http.run())
            app.state.mcp_http = mcp_http
            logger.info("EditoralFlow ready, LLM provider=%s", settings.llm_provider)
            yield

    app = FastAPI(title="EditoralFlow", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(review.router)
    app.include_router(reviews.router)
    app.include_router(fact_check.router)
    app.include_router(health.router)
    app.router.routes.append(Route("/mcp", endpoint=MCPHTTP()))
    return app
