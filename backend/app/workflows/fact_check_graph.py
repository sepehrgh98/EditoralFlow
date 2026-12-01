"""The fact-check graph (ADR 0010):

extract_claims --Send, one per claim--> check_claim --> collect
check_claim: retrieve -> assemble -> verify -> self_check
"""

import logging
from collections import Counter

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Send
from langsmith import trace

from app.agents.claim_extractor import DEFAULT_MAX_CLAIMS, ClaimExtractor
from app.agents.context import ContextAssembler, number_sources
from app.agents.critic import ProofCritic
from app.agents.verifier import Verifier
from app.core.config import DEFAULT_FACT_CHECK_TOP_K
from app.core.tracing import graph_tracing
from app.llm.base import LLMClient, Usage
from app.models.fact_check import ClaimResult, FactCheckResponse
from app.retrieval.base import Retriever
from app.workflows.fact_check_state import (
    ClaimInput,
    ClaimOutput,
    ClaimState,
    ClaimUpdate,
    FactCheckInput,
    FactCheckState,
    FactCheckUpdate,
)

logger = logging.getLogger(__name__)

# Claims checked at the same time; local models serve one request at a time anyway
DEFAULT_MAX_CONCURRENCY = 4

type FactCheckGraph = CompiledStateGraph[FactCheckState, None, FactCheckInput, FactCheckState]


def build_fact_check_graph(
    llm: LLMClient,
    retriever: Retriever,
    *,
    top_k: int = DEFAULT_FACT_CHECK_TOP_K,
    context_assembler: ContextAssembler | None = None,
    max_claims: int = DEFAULT_MAX_CLAIMS,
) -> FactCheckGraph:
    """Build and compile the graph once; it can then run any number of fact-checks."""
    extractor = ClaimExtractor(llm, max_claims=max_claims)
    verifier = Verifier(llm)
    critic = ProofCritic(llm)

    # --- one claim ---
    async def retrieve(state: ClaimState) -> ClaimUpdate:
        claim = state["claim"]
        with trace(
            "Search evidence",
            run_type="retriever",
            metadata={"claim_id": claim.id},
            inputs={"query": claim.text, "top_k": top_k},
        ) as run:
            passages = await retriever.search(claim.text, k=top_k)
            run.add_outputs({"passages": [passage.model_dump(mode="json") for passage in passages]})
            run.add_metadata(
                {
                    "retrieved_documents": [
                        {"doc_id": passage.document.doc_id, "score": passage.score}
                        for passage in passages
                    ],
                }
            )
        return {"passages": passages}

    async def assemble(state: ClaimState) -> ClaimUpdate:
        claim = state["claim"]
        passages = state["passages"]
        with trace(
            "Assemble context",
            metadata={"claim_id": claim.id},
            inputs={"doc_ids": [hit.document.doc_id for hit in passages]},
        ) as run:
            context = (
                await context_assembler.assemble(claim.text, passages)
                if context_assembler is not None
                else number_sources(passages)
            )
            run.add_outputs(
                {
                    "text": context.text,
                    "sentence_map": [
                        {"number": number, "doc_id": document.doc_id, "sentence_index": index}
                        for number, (document, index) in context.sentences.items()
                    ],
                }
            )
        return {"context": context}

    async def verify(state: ClaimState) -> ClaimUpdate:
        passages = state["passages"]
        claim = state["claim"]
        with trace(
            "Verify claim",
            metadata={"claim_id": claim.id},
            inputs={"claim": claim.model_dump(mode="json")},
        ) as run:
            checked = await verifier.verify_sources(claim, state["context"])
            run.add_outputs(
                {**checked.verdict.model_dump(mode="json"), "confidence": checked.confidence}
            )
            run.add_metadata(
                {
                    "verdict": checked.verdict.label,
                    "citation_ids": [
                        {"doc_id": citation.doc_id, "sentence_index": citation.sentence_index}
                        for citation in checked.verdict.citations
                    ],
                }
            )
        result = ClaimResult(
            claim=state["claim"],
            verdict=checked.verdict,
            confidence=checked.confidence,
            retrieved_doc_ids=[p.document.doc_id for p in passages],
        )
        return {"verified": result, "usage": [checked.usage] if checked.usage else []}

    async def self_check(state: ClaimState) -> ClaimUpdate:
        verified = state["verified"]
        verdict = verified.verdict
        with trace(
            "Check cited proof",
            metadata={"claim_id": verified.claim.id},
            inputs={
                "claim": verified.claim.text,
                "label": verdict.label,
                "citations": [citation.text for citation in verdict.citations],
            },
        ) as run:
            if verdict.label == "not_enough_info":
                run.add_outputs({"skipped": True, "reason": "No proof to check."})
                return {"results": [verified], "critique": None}

            checked = await critic.check(verified.claim, verdict)
            run.add_outputs(checked.content.model_dump(mode="json"))
            return {
                "results": [verified],
                "critique": checked.content,
                "usage": [checked.usage],
            }

    check_claim = StateGraph(ClaimState, input_schema=ClaimInput, output_schema=ClaimOutput)
    check_claim.add_node("retrieve", retrieve)
    check_claim.add_node("assemble", assemble)
    check_claim.add_node("verify", verify)
    check_claim.add_node("self_check", self_check)
    check_claim.add_edge(START, "retrieve")
    check_claim.add_edge("retrieve", "assemble")
    check_claim.add_edge("assemble", "verify")
    check_claim.add_edge("verify", "self_check")
    check_claim.add_edge("self_check", END)

    # --- the whole draft ---
    async def extract_claims(state: FactCheckState) -> FactCheckUpdate:
        extracted = await extractor.extract(state["article"])
        return {"claims": extracted.content, "usage": [extracted.usage]}

    def send_each_claim(state: FactCheckState) -> list[Send] | str:
        """One branch per claim. With no claims, go straight to collect: zero branches
        would otherwise never reach it."""
        if not state["claims"]:
            return "collect"
        return [Send("check_claim", {"claim": claim}) for claim in state["claims"]]

    graph = StateGraph(FactCheckState, input_schema=FactCheckInput)
    graph.add_node("extract_claims", extract_claims)
    graph.add_node("check_claim", check_claim.compile())
    graph.add_node("collect", collect)
    graph.add_edge(START, "extract_claims")
    graph.add_conditional_edges("extract_claims", send_each_claim, ["check_claim", "collect"])
    graph.add_edge("check_claim", "collect")
    graph.add_edge("collect", END)
    return graph.compile()


def collect(state: FactCheckState) -> FactCheckUpdate:
    """Put the results back in claim order (branches finish in any order) and log a summary."""
    order = {claim.id: position for position, claim in enumerate(state["claims"])}
    results = sorted(state.get("results", []), key=lambda r: order[r.claim.id])
    usage = state.get("usage", [])
    labels = Counter(r.verdict.label for r in results)
    logger.info(
        "fact-check done claims=%d supported=%d contradicted=%d not_enough_info=%d "
        "calls=%d tokens=%d llm_time=%.0fms cost=$%.6f",
        len(results),
        labels["supported"],
        labels["contradicted"],
        labels["not_enough_info"],
        len(usage),
        sum(u.total_tokens for u in usage),
        sum(u.latency_ms for u in usage),
        sum(u.cost_usd or 0.0 for u in usage),
    )
    return {"response": FactCheckResponse(results=results)}


async def run_fact_check(
    graph: FactCheckGraph, article: str, *, max_concurrency: int = DEFAULT_MAX_CONCURRENCY
) -> tuple[FactCheckResponse, list[Usage]]:
    """Run one fact-check. Returns the response and the usage of every LLM call."""
    with graph_tracing():
        final = await graph.ainvoke(
            {"article": article}, config={"max_concurrency": max_concurrency}
        )
    return final["response"], final.get("usage", [])
