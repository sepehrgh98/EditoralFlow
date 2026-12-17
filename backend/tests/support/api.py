from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.agents.editor_in_chief import EditorSummary
from app.agents.finding_critic import FindingCriticAnswer
from app.core.config import Settings
from app.main import create_app
from tests.support.corpus import FIXTURE_CORPUS_PATH
from tests.support.fakes import FakeAnswer, FakeCall, FakeLLM

GRAMMAR = {
    "score": 85,
    "issues": [
        {"type": "grammar", "text": "Their", "issue": "Wrong word.", "suggestion": "They're"}
    ],
    "summary": "One error.",
}
STYLE = {"score": 70, "issues": [], "summary": "Readable."}


async def by_agent(call: FakeCall) -> FakeAnswer:
    if call.schema is FindingCriticAnswer:
        return {"rejected_findings": []}
    if call.schema is EditorSummary:
        return {"summary": "Inspect the items before approving the draft."}
    return GRAMMAR if "grammar, spelling and punctuation" in call.prompt else STYLE


def make_settings(**overrides: object) -> Settings:
    """Settings without backend/.env, using the 5-abstract fixture corpus."""
    values = {
        "corpus_path": FIXTURE_CORPUS_PATH,
        "retriever": "bm25",
        "database_url": None,
        "fact_check_cache_enabled": False,
        **overrides,
    }
    return Settings(_env_file=None, **values)  # type: ignore[call-arg]


def client_with(llm: FakeLLM, **settings: object) -> TestClient:
    return TestClient(create_app(settings=make_settings(**settings), llm=llm))


def demo_settings(database_url: str, **fields: object):
    return make_settings().model_copy(
        update={"database_url": SecretStr(database_url), "demo_mode": True, **fields}
    )
