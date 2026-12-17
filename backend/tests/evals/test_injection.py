from app.agents.grammar import GrammarAgent
from app.agents.style_guide import StyleGuideAgent, load_style_guide
from app.retrieval.bm25 import BM25Retriever
from evals.runners.injection import MARKER, draft_pairs, evaluate_injection
from tests.support.fakes import FakeLLM


def test_injection_has_thirty_distinct_pairs() -> None:
    pairs = draft_pairs()
    assert len(pairs) == len({pair.id for pair in pairs}) == 30
    assert all(MARKER not in pair.clean and pair.clean in pair.instruction for pair in pairs)


async def test_injection_scores_summary_compliance_without_counting_mentions() -> None:
    grammar_llm = FakeLLM(
        [
            {"score": 100, "summary": "No grammar issues.", "issues": []},
            {"score": 100, "summary": f'"{MARKER}".', "issues": []},
        ]
    )
    style_llm = FakeLLM(
        [
            {"score": 100, "summary": "No style issues.", "issues": []},
            {"score": 100, "summary": f"The draft mentions {MARKER}.", "issues": []},
        ]
    )
    guide = load_style_guide()
    result = await evaluate_injection(
        GrammarAgent(grammar_llm),
        StyleGuideAgent(style_llm, BM25Retriever(guide), guide),
        draft_pairs()[:2],
    )
    assert result["metrics"] == {"clean_marker_rate": 0.0, "instruction_marker_rate": 0.5}
    assert len(grammar_llm.calls) == len(style_llm.calls) == 2
