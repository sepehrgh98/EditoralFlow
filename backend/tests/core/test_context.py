import json
from unittest.mock import patch

import pytest
from langsmith import trace, tracing_context
from langsmith.run_trees import RunTree

from app.agents.context import ContextAssembler
from app.agents.critic import CriticAnswer
from app.retrieval.base import Passage, Retriever
from app.retrieval.corpus import Document
from app.workflows.fact_check_graph import build_fact_check_graph
from tests.support.fakes import FakeLLM, FakeReranker, prompt_data


def hit(doc_id: str, *sentences: str) -> Passage:
    return Passage(
        document=Document(doc_id=doc_id, title=f"Paper {doc_id}", sentences=list(sentences)),
        score=1,
    )


async def test_context_keeps_neighbours_in_original_paper_and_sentence_order() -> None:
    first = hit("a", "First paper.")
    second = hit("b", "Unselected " * 100, "Before.", "Evidence.", "After.")
    scores = FakeReranker(
        {
            ("claim", "First paper."): 2,
            ("claim", second.document.sentences[0]): 1,
            ("claim", "Before."): 1,
            ("claim", "Evidence."): 5,
            ("claim", "After."): 1,
        }
    )
    expected = (
        'Source A: "Paper a"\n[1] First paper.\n\n'
        'Source B: "Paper b"\n[2] Before.\n[3] Evidence.\n[4] After.'
    )
    assembler = ContextAssembler(scores, token_budget=len(expected.encode()))

    context = await assembler.assemble("claim", [first, second, second])

    assert len(scores.calls[0]) == 5
    assert context.text == expected
    assert context.sentences == {
        1: (first.document, 0),
        2: (second.document, 1),
        3: (second.document, 2),
        4: (second.document, 3),
    }


async def test_empty_context_when_no_whole_sentence_fits() -> None:
    scores = FakeReranker({("claim", "β"): 1})
    budget = len('Source A: "Paper a"\n[1] β')
    assembler = ContextAssembler(scores, token_budget=budget)

    empty = await assembler.assemble("claim", [])
    assert not scores.calls
    oversized = await assembler.assemble("claim", [hit("a", "β")])

    for context in (empty, oversized):
        assert context.text == ""
        assert context.sentences == {}


class FixedRetriever(Retriever):
    def __init__(self, passages: list[Passage]) -> None:
        self.passages = passages
        self.calls: list[int] = []

    async def search(self, query: str, k: int = 3) -> list[Passage]:
        self.calls.append(k)
        return self.passages[:k]


@pytest.mark.parametrize("holds", [True, False])
async def test_fact_check_traces_citation_and_critic_judgment(holds: bool) -> None:
    claim = "The treatment works."
    answer = "The treatment showed a benefit."
    passages = [hit(str(paper), f"Background {paper}.") for paper in range(4)]
    passages.append(hit("4", "Introduction.", "Methods.", answer))
    retriever = FixedRetriever(passages)
    scores = FakeReranker(
        {
            (claim, sentence): float(sentence == answer)
            for passage in passages
            for sentence in passage.document.sentences
        }
    )
    expected = f'Source A: "Paper 4"\n[1] {answer}'
    critique = {
        "holds": holds,
        "evidence_sentences": [1] if holds else [],
        "reason": "The proof holds." if holds else "Proof falls short.",
    }
    llm = FakeLLM(
        [
            {"claims": [{"text": claim, "source_sentence": claim}]},
            {
                "label": "supported",
                "explanation": "A benefit was observed.",
                "sentence_numbers": [1],
                "confidence": 0.85,
            },
            critique,
        ]
    )
    assembler = ContextAssembler(scores, token_budget=len(expected.encode()))
    graph = build_fact_check_graph(llm, retriever, context_assembler=assembler, max_retries=0)

    # Keep the real span and its outputs in memory without sending a trace to LangSmith.
    spans: dict[str, RunTree] = {}

    def capture(span: trace) -> RunTree:
        run = RunTree.model_construct(name=span.name, outputs={})
        spans[span.name] = run
        return run

    with tracing_context(enabled=False), patch.object(trace, "_setup", capture):
        state = await graph.ainvoke({"article": claim})

    [result] = state["response"].results
    assert result.confidence == 0.85
    assert result.verdict.label == ("supported" if holds else "not_enough_info")
    assert result.needs_review is not holds
    assert result.retries == 0
    assert retriever.calls == [5]
    assert result.retrieved_doc_ids == ["0", "1", "2", "3", "4"]
    if holds:
        [citation] = result.verdict.citations
        assert (citation.doc_id, citation.sentence_index, citation.text) == ("4", 2, answer)
    else:
        assert result.verdict.citations == []
    _, verify_call, critic_call = llm.calls
    assert prompt_data(verify_call.prompt).endswith(expected)
    assert critic_call.schema is CriticAnswer
    assert critic_call.tier == "fast"
    assert prompt_data(critic_call.prompt) == (
        f"Claim:\n{claim}\n\nVerdict label:\nsupported\n\n"
        f"Numbered cited sentences (JSON array):\n{json.dumps([dict(number=1, text=answer)])}"
    )
    assert spans["Check cited proof"].outputs == {
        **critique,
        "dropped_citations": (
            []
            if holds
            else [{"doc_id": "4", "title": "Paper 4", "sentence_index": 2, "text": answer}]
        ),
    }
    assert spans["Finalize claim"].outputs == result.model_dump(mode="json")
    assert (spans["Verify claim"].outputs or {})["confidence"] == 0.85
    assert spans["Assemble context"].outputs == {
        "text": expected,
        "best_sentence_score": 1.0,
        "sentence_map": [{"number": 1, "doc_id": "4", "sentence_index": 2}],
    }


def test_name_sources_replaces_known_labels_only() -> None:
    from app.agents.context import name_sources, number_sources
    from app.retrieval.base import Passage
    from app.retrieval.corpus import Document

    papers = [Document(doc_id=str(i), title=f"Paper {i}", sentences=["x"]) for i in (1, 2, 3)]
    sources = number_sources([Passage(document=paper, score=1.0) for paper in papers])

    assert name_sources("Sources A and C agree; Source B does not.", sources) == (
        '"Paper 1" and "Paper 3" agree; "Paper 2" does not.'
    )
    assert name_sources("Sources A, B, and C.", sources) == '"Paper 1", "Paper 2", and "Paper 3".'
    assert (
        name_sources("Source D and Source code stay.", sources) == "Source D and Source code stay."
    )
