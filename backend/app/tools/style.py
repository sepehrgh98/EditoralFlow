"""Find the original house style rules by ID or topic."""

from pydantic import BaseModel, Field

from app.models.review import StyleRuleCitation
from app.retrieval.base import Retriever
from app.retrieval.corpus import Corpus
from app.tools.registry import Nonblank, ToolInput


class LookupStyleRuleInput(ToolInput):
    query: Nonblank = Field(max_length=500)


class LookupStyleRuleOutput(BaseModel):
    rules: list[StyleRuleCitation]


async def lookup_style_rule(
    request: LookupStyleRuleInput, guide: Corpus, retriever: Retriever
) -> LookupStyleRuleOutput:
    exact = guide.get(request.query.upper())
    if exact is not None:
        documents = [exact]
    else:
        passages = await retriever.search(request.query)
        documents = [
            rule for item in passages if (rule := guide.get(item.document.doc_id)) is not None
        ]
    return LookupStyleRuleOutput(
        rules=[
            StyleRuleCitation(rule_id=rule.doc_id, title=rule.title, text=rule.text)
            for rule in documents
        ]
    )
