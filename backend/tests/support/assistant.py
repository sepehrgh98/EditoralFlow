from langgraph.checkpoint.memory import InMemorySaver

from app.agents.assistant import EditorAssistant
from app.agents.style_guide import load_style_guide
from app.retrieval.bm25 import BM25Retriever
from app.retrieval.corpus import Corpus
from app.tools.catalog import build_tools
from app.workflows.assistant_graph import build_assistant_graph
from app.workflows.review_graph import build_review_graph
from tests.support.fakes import FakeLLM
from tests.support.reviews import JobRepository


def tool_call(name: str, call_id: str, **arguments: str) -> dict[str, object]:
    return {"id": call_id, "name": name, "arguments": arguments}


def make_graph(llm: FakeLLM, corpus: Corpus, jobs: JobRepository):
    guide = load_style_guide()
    registry = build_tools(
        corpus=corpus,
        retriever=BM25Retriever(corpus),
        fact_check_graph=None,
        fact_check_max_concurrency=1,
        repository=jobs,
        review_graph=build_review_graph(llm, checkpointer=InMemorySaver(), editorial=True),
        style_guide=guide,
        style_retriever=BM25Retriever(guide),
    )
    return build_assistant_graph(EditorAssistant(llm), registry, corpus)
