"""State of the fact-check graph and of each per-claim branch."""

import operator
from typing import Annotated, TypedDict

from app.agents.context import NumberedSources
from app.agents.critic import CriticAnswer
from app.llm.base import ModelTier, Usage
from app.models.fact_check import Citation, Claim, ClaimResult, FactCheckResponse, Label
from app.retrieval.base import Passage


class FactCheckInput(TypedDict):
    """What a fact-check starts with."""

    article: str


class FactCheckState(FactCheckInput):
    claims: list[Claim]
    # Reducers: every claim branch adds its result and usage; none overwrites another
    results: Annotated[list[ClaimResult], operator.add]
    usage: Annotated[list[Usage], operator.add]
    response: FactCheckResponse


class FactCheckUpdate(TypedDict, total=False):
    """What a node of the fact-check graph returns."""

    claims: list[Claim]
    results: list[ClaimResult]
    usage: list[Usage]
    response: FactCheckResponse


class ClaimInput(TypedDict):
    """What one claim branch starts with (sent by `Send`)."""

    claim: Claim


class ClaimOutput(TypedDict):
    """What one claim branch hands back to the fact-check graph."""

    results: Annotated[list[ClaimResult], operator.add]
    usage: Annotated[list[Usage], operator.add]
    verified: ClaimResult
    stated_prediction: tuple[Label, float] | None
    evidence_passed: bool
    critic_checks: Annotated[int, operator.add]
    critic_rejections: Annotated[int, operator.add]


class ClaimState(ClaimInput, ClaimOutput):
    passages: list[Passage]
    retries: int
    rewritten_queries: list[str]
    context: NumberedSources
    critique: CriticAnswer | None
    proof_citations: list[Citation]
    proof_cache_key: str | None
    proof_cache_hit: bool
    verifier_tier: ModelTier
    verifier_usage: Usage | None
    critic_usage: Usage | None


class ClaimUpdate(TypedDict, total=False):
    """What a node of a claim branch returns."""

    passages: list[Passage]
    retries: int
    rewritten_queries: list[str]
    context: NumberedSources
    verified: ClaimResult
    critique: CriticAnswer | None
    proof_citations: list[Citation]
    proof_cache_key: str | None
    proof_cache_hit: bool
    verifier_tier: ModelTier
    verifier_usage: Usage | None
    critic_usage: Usage | None
    stated_prediction: tuple[Label, float] | None
    evidence_passed: bool
    critic_checks: int
    critic_rejections: int
    results: list[ClaimResult]
    usage: list[Usage]
