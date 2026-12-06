"""The fact-check graph (ADR 0010):

extract_claims --Send, one per claim--> check_claim --> collect
check_claim: retrieve -> assemble -> verify -> self_check -> finalize
A rejected proof or off-topic abstention can loop back through query rewriting once.
"""

import asyncio
import logging
from collections import Counter
from functools import partial
from time import perf_counter

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Send
from langsmith import trace

from app.agents.claim_extractor import DEFAULT_MAX_CLAIMS, ClaimExtractor
from app.agents.context import ContextAssembler, number_sources
from app.agents.critic import ProofCritic
from app.agents.query_rewriter import QueryRewriter
from app.agents.verifier import BaseVerifier, VerdictAnswer, Verifier
from app.cache.storage import cache_key
from app.cache.verdicts import VerdictCache
from app.core.config import (
    DEFAULT_FACT_CHECK_TOP_K,
    DEFAULT_MAX_RETRIES,
    DEFAULT_RERANKER_RELEVANCE_THRESHOLD,
    VerificationMode,
)
from app.core.tracing import graph_tracing
from app.llm.base import LLMClient, Usage
from app.llm.context import call_context, llm_call_context
from app.llm.router import FastVerifier, escalation_reason
from app.models.fact_check import ClaimResult, FactCheckResponse, Verdict
from app.observability.ledger import measure_step, record_cached_usage
from app.retrieval.base import Retriever
from app.retrieval.fusion import reciprocal_rank_fusion
from app.workflows.fact_check_state import (
    ClaimInput,
    ClaimOutput,
    ClaimState,
    ClaimUpdate,
    FactCheckInput,
    FactCheckState,
    FactCheckUpdate,
)
from app.workflows.progress import review_progress

logger = logging.getLogger(__name__)

# Claims checked at the same time; local models serve one request at a time anyway
DEFAULT_MAX_CONCURRENCY = 4

type FactCheckGraph = CompiledStateGraph[FactCheckState, None, FactCheckInput, FactCheckState]


type ClaimGraph = CompiledStateGraph[ClaimState, None, ClaimInput, ClaimOutput]


def build_claim_graph(
    llm: LLMClient,
    retriever: Retriever,
    *,
    top_k: int = DEFAULT_FACT_CHECK_TOP_K,
    context_assembler: ContextAssembler | None = None,
    max_retries: int = DEFAULT_MAX_RETRIES,
    reranker_relevance_threshold: float = DEFAULT_RERANKER_RELEVANCE_THRESHOLD,
    confidence_threshold: float | None = None,
    verifier: BaseVerifier[VerdictAnswer] | None = None,
    self_check_enabled: bool = True,
    verdict_cache: VerdictCache | None = None,
    verification_mode: VerificationMode = "strong",
    escalation_threshold: float = 0.8,
) -> ClaimGraph:
    """Compile the evidence and verdict workflow for one already-extracted claim."""
    if max_retries not in (0, 1):
        raise ValueError("max_retries must be zero or one")
    if verification_mode == "routed" and not self_check_enabled:
        raise ValueError("routed verification requires the proof critic")
    if verifier is not None and verification_mode != "strong":
        raise ValueError("a custom verifier requires the default verification mode")
    strong_verifier = verifier if verifier is not None else Verifier(llm)
    first_verifier = strong_verifier if verification_mode == "strong" else FastVerifier(llm)
    escalation_threshold = max(escalation_threshold, confidence_threshold or 0.0)
    critic = ProofCritic(llm)
    rewriter = QueryRewriter(llm)
    proof_cache = verdict_cache if self_check_enabled else None
    prompt_key = (
        cache_key(
            first_verifier.prompt_version,
            first_verifier.system_prompt,
            first_verifier.user_template,
            first_verifier.tier,
            verification_mode,
            escalation_threshold if verification_mode == "routed" else None,
            confidence_threshold,
            critic.prompt_version,
            critic.system_prompt,
            critic.user_template,
        )
        if proof_cache is not None
        else ""
    )

    # --- one claim ---
    async def retrieve(state: ClaimState) -> ClaimUpdate:
        claim = state["claim"]
        retries = state.get("retries", 0)
        queries = state.get("rewritten_queries", [])
        with (
            trace(
                "Search evidence",
                run_type="retriever",
                metadata={"claim_id": claim.id, "retries": retries},
                inputs={"query": claim.text, "rewritten_queries": queries, "top_k": top_k},
            ) as run,
            call_context(agent="verifier"),
            measure_step("retrieval"),
        ):
            if queries:
                alternative_rankings = await asyncio.gather(
                    *(retriever.search(query, k=top_k) for query in queries)
                )
                passages = reciprocal_rank_fusion([state["passages"], *alternative_rankings])[
                    :top_k
                ]
            else:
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
        return {"passages": passages, "retries": retries}

    async def assemble(state: ClaimState) -> ClaimUpdate:
        claim = state["claim"]
        passages = state["passages"]
        with (
            trace(
                "Assemble context",
                metadata={"claim_id": claim.id},
                inputs={"doc_ids": [hit.document.doc_id for hit in passages]},
            ) as run,
            call_context(agent="verifier"),
        ):
            context = (
                await context_assembler.assemble(claim.text, passages)
                if context_assembler is not None
                else number_sources(passages)
            )
            run.add_outputs(
                {
                    "text": context.text,
                    "best_sentence_score": context.best_sentence_score,
                    "sentence_map": [
                        {"number": number, "doc_id": document.doc_id, "sentence_index": index}
                        for number, (document, index) in context.sentences.items()
                    ],
                }
            )
        return {"context": context}

    async def verify(state: ClaimState, *, escalated: bool = False) -> ClaimUpdate:
        active_verifier = strong_verifier if escalated else first_verifier
        passages = state["passages"]
        claim = state["claim"]
        with trace(
            "Verify claim",
            metadata={"claim_id": claim.id, "tier": active_verifier.tier},
            inputs={"claim": claim.model_dump(mode="json")},
        ) as run:
            context = state["context"]
            key = state.get("proof_cache_key") if escalated else None
            if not escalated and proof_cache is not None and context.sentences:
                key = proof_cache.key(claim.text, context, prompt_key)
                started = perf_counter()
                proof = await proof_cache.get(key)
                if proof is not None and (verdict := proof.restore(context)) is not None:
                    record_cached_usage(
                        proof.verifier_usage,
                        provider=proof_cache.provider,
                        agent=first_verifier.name,
                        tier=proof.verifier_tier,
                        latency_ms=(perf_counter() - started) * 1000,
                    )
                    record_cached_usage(
                        proof.critic_usage,
                        provider=proof_cache.provider,
                        agent=critic.name,
                        tier=critic.tier,
                    )
                    run.add_outputs({"cache_hit": True, **verdict.model_dump(mode="json")})
                    return {
                        "verified": ClaimResult(
                            claim=claim,
                            verdict=verdict,
                            confidence=proof.confidence,
                            retrieved_doc_ids=[passage.document.doc_id for passage in passages],
                        ),
                        "stated_prediction": (verdict.label, proof.confidence),
                        "critique": None,
                        "proof_citations": verdict.citations,
                        "proof_cache_hit": True,
                    }

            checked = await active_verifier.verify_sources(claim, state["context"])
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
        return {
            "verified": result,
            "stated_prediction": checked.stated_prediction,
            "proof_cache_hit": False,
            "proof_cache_key": key,
            "verifier_usage": checked.usage,
            "verifier_tier": active_verifier.tier,
            "usage": [checked.usage] if checked.usage else [],
        }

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
                return {"critique": None, "proof_citations": [], "critic_usage": None}

            checked = await critic.check(verified.claim, verdict)
            critique = checked.content
            selected = set(critique.evidence_sentences) if critique.holds else set()
            kept, dropped = [], []
            for number, citation in enumerate(verdict.citations, start=1):
                (kept if number in selected else dropped).append(citation)
            if critique.holds and not kept:
                critique = critique.model_copy(
                    update={"holds": False, "reason": "The proof critic kept no valid citations."}
                )
            run.add_outputs(
                {
                    **critique.model_dump(mode="json"),
                    "dropped_citations": [citation.model_dump(mode="json") for citation in dropped],
                }
            )
            return {
                "critique": critique,
                "proof_citations": kept,
                "critic_checks": 1,
                "critic_rejections": int(not critique.holds),
                "critic_usage": checked.usage,
                "usage": [checked.usage],
            }

    def evidence_failure(state: ClaimState) -> str | None:
        if not self_check_enabled:
            return None
        critique = state["critique"]
        if critique is not None and not critique.holds:
            return critique.reason
        if state["verified"].verdict.label == "not_enough_info":
            context = state["context"]
            if not context.sentences:
                return state["verified"].verdict.explanation
            score = context.best_sentence_score
            if score is not None and score < reranker_relevance_threshold:
                return "The retrieved evidence was off-topic."
        return None

    def after_self_check(state: ClaimState) -> str:
        if verification_mode == "routed" and state["verifier_tier"] == "fast":
            reason = escalation_reason(
                state["verified"],
                state["stated_prediction"],
                state["critique"],
                escalation_threshold,
            )
            if state["verifier_usage"] is not None and reason is not None:
                with trace("Escalate verification", inputs={"reason": reason}):
                    return "verify_strong"
        if state["retries"] < max_retries and evidence_failure(state) is not None:
            return "rewrite"
        return "finalize"

    async def rewrite(state: ClaimState) -> ClaimUpdate:
        claim = state["claim"]
        with trace(
            "Rewrite search queries",
            metadata={"claim_id": claim.id},
            inputs={"claim": claim.text, "reason": evidence_failure(state)},
        ) as run:
            rewritten = await rewriter.rewrite(claim)
            run.add_outputs(rewritten.content.model_dump(mode="json"))
        return {
            "rewritten_queries": rewritten.content.queries,
            "retries": state["retries"] + 1,
            "usage": [rewritten.usage],
        }

    async def finalize(state: ClaimState) -> ClaimUpdate:
        verified = state["verified"]
        reason = evidence_failure(state)
        evidence_passed = reason is None
        if (
            reason is None
            and confidence_threshold is not None
            and verified.confidence < confidence_threshold
        ):
            reason = "The verifier's confidence was below the review threshold."

        verdict = verified.verdict
        if self_check_enabled:
            verdict = verdict.model_copy(update={"citations": state["proof_citations"]})
        result = verified.model_copy(update={"retries": state["retries"], "verdict": verdict})
        if reason is not None:
            result = result.model_copy(
                update={
                    "verdict": Verdict(label="not_enough_info", explanation=reason),
                    "needs_review": True,
                }
            )

        if (
            proof_cache is not None
            and not state.get("proof_cache_hit", False)
            and (key := state.get("proof_cache_key")) is not None
            and reason is None
            and (verifier_usage := state["verifier_usage"]) is not None
            and (critic_usage := state["critic_usage"]) is not None
        ):
            await proof_cache.put(
                key,
                state["context"],
                verdict,
                verified.confidence,
                verifier_usage,
                critic_usage,
                verifier_tier=state["verifier_tier"],
            )

        with trace(
            "Finalize claim",
            metadata={"claim_id": verified.claim.id},
            inputs={
                "confidence": verified.confidence,
                "confidence_threshold": confidence_threshold,
            },
        ) as run:
            run.add_outputs(result.model_dump(mode="json"))
        reporter = review_progress.get()
        version = llm_call_context.get().version
        if reporter is not None and version is not None:
            reporter.finish_claim(version, verified.claim.id)
        return {"results": [result], "evidence_passed": evidence_passed}

    check_claim = StateGraph(ClaimState, input_schema=ClaimInput, output_schema=ClaimOutput)
    check_claim.add_node("retrieve", retrieve)
    check_claim.add_node("assemble", assemble)
    check_claim.add_node("verify", verify)
    check_claim.add_node("self_check", self_check)
    check_claim.add_node("rewrite", rewrite)
    check_claim.add_node("finalize", finalize)
    check_claim.add_edge(START, "retrieve")
    check_claim.add_edge("retrieve", "assemble")
    check_claim.add_edge("assemble", "verify")
    if self_check_enabled:
        if proof_cache is None:
            check_claim.add_edge("verify", "self_check")
        else:

            def after_verify(state: ClaimState) -> str:
                return "finalize" if state["proof_cache_hit"] else "self_check"

            check_claim.add_conditional_edges("verify", after_verify, ["self_check", "finalize"])
        destinations = ["rewrite", "finalize"]
        if verification_mode == "routed":
            check_claim.add_node("verify_strong", partial(verify, escalated=True))
            check_claim.add_edge("verify_strong", "self_check")
            destinations.append("verify_strong")
        check_claim.add_conditional_edges("self_check", after_self_check, destinations)
    else:
        check_claim.add_edge("verify", "finalize")
    check_claim.add_edge("rewrite", "retrieve")
    check_claim.add_edge("finalize", END)

    return check_claim.compile()


def build_fact_check_graph(
    llm: LLMClient,
    retriever: Retriever,
    *,
    top_k: int = DEFAULT_FACT_CHECK_TOP_K,
    context_assembler: ContextAssembler | None = None,
    max_claims: int = DEFAULT_MAX_CLAIMS,
    max_retries: int = DEFAULT_MAX_RETRIES,
    reranker_relevance_threshold: float = DEFAULT_RERANKER_RELEVANCE_THRESHOLD,
    confidence_threshold: float | None = None,
    verdict_cache: VerdictCache | None = None,
    verification_mode: VerificationMode = "strong",
    escalation_threshold: float = 0.8,
) -> FactCheckGraph:
    """Compile claim extraction, claim checking and result collection."""
    extractor = ClaimExtractor(llm, max_claims=max_claims)
    check_claim = build_claim_graph(
        llm,
        retriever,
        top_k=top_k,
        context_assembler=context_assembler,
        max_retries=max_retries,
        reranker_relevance_threshold=reranker_relevance_threshold,
        confidence_threshold=confidence_threshold,
        verdict_cache=verdict_cache,
        verification_mode=verification_mode,
        escalation_threshold=escalation_threshold,
    )

    # --- the whole draft ---
    async def extract_claims(state: FactCheckState) -> FactCheckUpdate:
        extracted = await extractor.extract(state["article"])
        reporter = review_progress.get()
        version = llm_call_context.get().version
        if reporter is not None and version is not None:
            reporter.start_claims(version, len(extracted.content))
        return {"claims": extracted.content, "usage": [extracted.usage]}

    def send_each_claim(state: FactCheckState) -> list[Send] | str:
        """One branch per claim. With no claims, go straight to collect: zero branches
        would otherwise never reach it."""
        if not state["claims"]:
            return "collect"
        return [Send("check_claim", {"claim": claim}) for claim in state["claims"]]

    graph = StateGraph(FactCheckState, input_schema=FactCheckInput)
    graph.add_node("extract_claims", extract_claims)
    graph.add_node("check_claim", check_claim)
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
