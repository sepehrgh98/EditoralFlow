"""App factory. Start with: uvicorn --factory app.main:create_app

Nothing is built when this module is imported. `create_app()` reads the settings, and at
startup the LLM client, the corpus search index and the graphs are built once and shared
by all requests.
"""

import logging
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import fact_check, health, review, reviews
from app.core.config import Settings, get_settings
from app.core.logging import setup_logging
from app.llm.base import LLMClient
from app.llm.factory import build_llm_client
from app.retrieval.corpus import CorpusError
from app.retrieval.factory import build_context_assembler, build_retriever, build_style_guide_agent
from app.storage.checkpoints import open_review_checkpointer
from app.storage.reviews import ReviewRepository
from app.workflows.fact_check_graph import FactCheckGraph, build_fact_check_graph
from app.workflows.review_graph import build_review_graph
from app.workflows.review_worker import ReviewWorker

logger = logging.getLogger(__name__)


@asynccontextmanager
async def build_fact_check(settings: Settings, llm: LLMClient) -> AsyncIterator[FactCheckGraph]:
    """Build the fact-check graph and keep its retriever open for the caller."""
    async with build_retriever(settings) as retriever:
        yield build_fact_check_graph(
            llm,
            retriever,
            top_k=settings.fact_check_top_k,
            context_assembler=await build_context_assembler(settings, retriever),
            max_retries=settings.max_retries,
            reranker_relevance_threshold=settings.reranker_relevance_threshold,
            confidence_threshold=settings.confidence_threshold,
            max_claims=settings.fact_check_max_claims,
        )


def create_app(settings: Settings | None = None, llm: LLMClient | None = None) -> FastAPI:
    """Build the FastAPI app. Tests pass their own settings and a FakeLLM."""
    settings = settings or get_settings()
    setup_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        client = llm or build_llm_client(settings)

        async with AsyncExitStack() as resources:
            review_repository = None
            if settings.database_url:
                review_repository = ReviewRepository(settings.database_url.get_secret_value())
                await review_repository.initialize()
            app.state.review_repository = review_repository

            fact_check_graph: FactCheckGraph | None = None
            fact_check_error = ""
            try:
                fact_check_graph = await resources.enter_async_context(
                    build_fact_check(settings, client)
                )
                logger.info("Fact-check ready: retriever=%s", settings.retriever)
            except CorpusError as exc:
                if settings.review_include_fact_check:
                    # The review itself would not work, so refuse to start
                    raise RuntimeError(f"REVIEW_INCLUDE_FACT_CHECK is true, but: {exc}") from exc
                # Grammar and style do not need the corpus: start, without fact-checking
                fact_check_error = str(exc)
                logger.warning("Fact-checking unavailable: %s", exc)

            app.state.settings = settings
            app.state.fact_check_graph = fact_check_graph
            app.state.fact_check_error = fact_check_error
            app.state.graph = build_review_graph(
                client,
                fact_check=fact_check_graph if settings.review_include_fact_check else None,
                fact_check_max_concurrency=settings.fact_check_max_concurrency,
            )
            app.state.editorial_graph = None
            if review_repository is not None and settings.database_url is not None:
                checkpointer = await resources.enter_async_context(
                    open_review_checkpointer(settings.database_url.get_secret_value())
                )
                editorial_graph = build_review_graph(
                    client,
                    fact_check=fact_check_graph,
                    fact_check_max_concurrency=settings.fact_check_max_concurrency,
                    checkpointer=checkpointer,
                    editorial=True,
                    revision_store=review_repository,
                    style_guide=await build_style_guide_agent(settings, client),
                )
                worker = ReviewWorker(
                    review_repository,
                    editorial_graph,
                    concurrency=settings.review_worker_concurrency,
                )
                await resources.enter_async_context(worker.run())
                app.state.editorial_graph = editorial_graph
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
    return app
