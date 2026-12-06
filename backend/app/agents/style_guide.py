"""Style review against retrieved rules from the committed house guide."""

import json
from pathlib import Path
from re import Pattern

from pydantic import BaseModel, Field, TypeAdapter

from app.agents.base import BaseAgent
from app.llm.base import LLMClient, LLMResponse
from app.llm.context import call_context
from app.models.review import Issue, StyleGuideIssue, StyleGuideResult, StyleRuleCitation
from app.observability.ledger import measure_step
from app.retrieval.base import Retriever
from app.retrieval.corpus import Corpus, Document

GUIDE_PATH = Path(__file__).resolve().parents[1] / "data" / "house_style.json"
RULES_PER_REVIEW = 12


class StyleRule(BaseModel):
    id: str = Field(pattern=r"^STYLE-[0-9]{3}$")
    title: str = Field(min_length=1)
    text: str = Field(min_length=1)
    applies_if: Pattern[str] | None = None


class StyleGuide(Corpus):
    def __init__(self, rules: list[StyleRule]) -> None:
        if not rules or len({rule.id for rule in rules}) != len(rules):
            raise ValueError("House style guide must contain rules with unique IDs.")
        super().__init__(
            [Document(doc_id=rule.id, title=rule.title, sentences=[rule.text]) for rule in rules]
        )
        self._patterns = {rule.id: rule.applies_if for rule in rules if rule.applies_if is not None}

    def applies_to(self, rule_id: str, quote: str) -> bool:
        pattern = self._patterns.get(rule_id)
        return pattern is None or pattern.search(quote) is not None


def load_style_guide(path: Path = GUIDE_PATH) -> StyleGuide:
    rules = TypeAdapter(list[StyleRule]).validate_json(path.read_bytes())
    return StyleGuide(rules)


class StyleGuideAnswerIssue(Issue):
    rule_id: str = Field(description="The ID of a supplied rule that this issue violates.")


class StyleGuideAnswer(BaseModel):
    score: int = Field(ge=0, le=100)
    issues: list[StyleGuideAnswerIssue]
    summary: str


class StyleGuideAgent(BaseAgent[StyleGuideAnswer]):
    name = "style_guide"
    prompt_version = "1"
    output_schema = StyleGuideAnswer
    slots = ("article", "rules")

    def __init__(self, llm: LLMClient, retriever: Retriever, guide: StyleGuide) -> None:
        super().__init__(llm)
        self._retriever = retriever
        self._guide = guide

    async def review(self, article: str) -> LLMResponse[StyleGuideResult]:
        with call_context(agent=self.name), measure_step("retrieval"):
            passages = await self._retriever.search(
                article.replace("%", " percent "), k=RULES_PER_REVIEW
            )
        rules = {
            passage.document.doc_id: rule
            for passage in passages
            if (rule := self._guide.get(passage.document.doc_id)) is not None
        }
        if not rules:
            # A short draft may share no indexed terms with any rule.
            rules = {rule.doc_id: rule for rule in self._guide}

        response = await self.run(
            article=article,
            rules=json.dumps(
                [
                    {"id": rule.doc_id, "title": rule.title, "text": rule.text}
                    for rule in rules.values()
                ],
                ensure_ascii=False,
            ),
        )
        issues = [
            StyleGuideIssue(
                **issue.model_dump(exclude={"rule_id"}),
                rule=StyleRuleCitation(rule_id=rule.doc_id, title=rule.title, text=rule.text),
            )
            for issue in response.content.issues
            if issue.is_actionable_in(article)
            and (rule := rules.get(issue.rule_id)) is not None
            and self._guide.applies_to(rule.doc_id, issue.text)
        ]
        return LLMResponse(
            content=StyleGuideResult(
                score=response.content.score, issues=issues, summary=response.content.summary
            ),
            usage=response.usage,
        )
