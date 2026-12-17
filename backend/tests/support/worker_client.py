"""Run the independent worker alongside an HTTP client in integration tests."""

from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.main import create_app
from app.worker.__main__ import run_worker
from tests.support.api import make_settings
from tests.support.fakes import FakeLLM


@contextmanager
def client_with_worker(llm: FakeLLM, **overrides: object) -> Iterator[TestClient]:
    settings = make_settings(**overrides)
    app = create_app(settings=settings, llm=llm)
    api_lifespan = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        async with api_lifespan(application), run_worker(settings, llm):
            yield

    app.router.lifespan_context = lifespan
    with TestClient(app) as client:
        yield client
