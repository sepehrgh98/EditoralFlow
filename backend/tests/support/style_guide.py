from app.agents.style_guide import StyleGuideAgent, load_style_guide
from app.retrieval.bm25 import BM25Retriever
from app.retrieval.rerank import RerankingRetriever
from tests.support.corpus import EqualScoreReranker
from tests.support.fakes import FakeLLM

ARTICLE = "Of the 200 respondents, 25% said they would return."
PERCENT_ISSUE = {
    "rule_id": "STYLE-002",
    "type": "house style",
    "text": "25%",
    "issue": "Use the word percent.",
    "suggestion": "25 percent",
}


def agent_for(llm: FakeLLM) -> StyleGuideAgent:
    guide = load_style_guide()
    return StyleGuideAgent(
        llm, RerankingRetriever(BM25Retriever(guide), EqualScoreReranker()), guide
    )
