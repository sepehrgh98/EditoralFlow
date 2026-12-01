"""Register each shared tool once, with its configured dependencies."""

from functools import partial

from app.models.fact_check import FactCheckResponse
from app.retrieval.base import Retriever
from app.retrieval.corpus import Corpus
from app.tools.claims import CheckClaimsInput, check_claims
from app.tools.papers import GetPaperInput, GetPaperOutput, get_paper
from app.tools.registry import ToolRegistry, define_tool
from app.tools.reviews import (
    CreateReviewInput,
    CreateReviewOutput,
    GetReviewInput,
    GetReviewOutput,
    ListReviewsInput,
    ListReviewsOutput,
    ToolReviewRepository,
    create_review,
    get_review,
    list_reviews,
)
from app.tools.search import SearchSourcesInput, SearchSourcesOutput, search_sources
from app.tools.style import LookupStyleRuleInput, LookupStyleRuleOutput, lookup_style_rule
from app.workflows.fact_check_graph import FactCheckGraph
from app.workflows.review_graph import ReviewGraph


def build_tools(
    *,
    corpus: Corpus | None,
    retriever: Retriever | None,
    fact_check_graph: FactCheckGraph | None,
    fact_check_max_concurrency: int,
    repository: ToolReviewRepository | None,
    review_graph: ReviewGraph | None,
    style_guide: Corpus,
    style_retriever: Retriever,
) -> ToolRegistry:
    return ToolRegistry(
        define_tool(
            "search_sources",
            "Search the paper library for sources relevant to a query.",
            "read",
            SearchSourcesInput,
            SearchSourcesOutput,
            partial(search_sources, retriever=retriever),
        ),
        define_tool(
            "get_paper",
            "Get a paper's original sentences and their zero-based indices.",
            "read",
            GetPaperInput,
            GetPaperOutput,
            partial(get_paper, corpus=corpus),
        ),
        define_tool(
            "check_claims",
            "Fact-check the claims in text against the paper library.",
            "read",
            CheckClaimsInput,
            FactCheckResponse,
            partial(
                check_claims, graph=fact_check_graph, max_concurrency=fact_check_max_concurrency
            ),
        ),
        define_tool(
            "get_review",
            "Read a saved review, including its findings and draft versions.",
            "read",
            GetReviewInput,
            GetReviewOutput,
            partial(get_review, repository=repository, graph=review_graph),
        ),
        define_tool(
            "list_reviews",
            "List saved reviews with status, current version, and draft previews.",
            "read",
            ListReviewsInput,
            ListReviewsOutput,
            partial(list_reviews, repository=repository),
        ),
        define_tool(
            "lookup_style_rule",
            "Find house style rules by ID or by topic.",
            "read",
            LookupStyleRuleInput,
            LookupStyleRuleOutput,
            partial(lookup_style_rule, guide=style_guide, retriever=style_retriever),
        ),
        define_tool(
            "create_review",
            "Queue a draft as a saved review for human editorial review.",
            "write",
            CreateReviewInput,
            CreateReviewOutput,
            partial(create_review, repository=repository),
        ),
    )
