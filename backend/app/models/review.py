"""Data shapes of a review. The JSON the frontend receives is built from these."""

from typing import Literal

from pydantic import BaseModel, Field

from app.models.fact_check import FactCheckResponse


class Issue(BaseModel):
    """One problem found in the article."""

    type: str = Field(description="Category of the problem, e.g. grammar, spelling, tone.")
    text: str = Field(description="The exact words from the article that have the problem.")
    issue: str = Field(description="Short explanation of what is wrong.")
    suggestion: str = Field(description="The corrected or improved text.")

    def is_actionable_in(self, article: str) -> bool:
        """Check that a finding quotes the draft and proposes an actual edit."""
        if not self.text.strip() or self.text not in article:
            return False
        return self.text.casefold().split() != self.suggestion.casefold().split()


class AgentResult(BaseModel):
    """What one review agent returns."""

    score: int = Field(ge=0, le=100, description="0 to 100; 100 means no problems found.")
    issues: list[Issue] = Field(description="Every problem found; empty if there are none.")
    summary: str = Field(description="One or two sentences on the overall result.")


class ReviewResponse(BaseModel):
    """The response of POST /review."""

    grammar_result: AgentResult
    style_result: AgentResult
    # Only when fact-checking is part of the review (ADR 0010); left out of the JSON
    # entirely otherwise, so the default response is unchanged
    fact_check_result: FactCheckResponse | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


class StyleRuleCitation(BaseModel):
    rule_id: str
    title: str
    text: str


class StyleGuideIssue(Issue):
    rule: StyleRuleCitation


class StyleGuideResult(BaseModel):
    score: int = Field(ge=0, le=100)
    issues: list[StyleGuideIssue]
    summary: str


type ReviewSection = Literal["grammar", "style", "fact_check", "editor_in_chief"]


class EditorialCounts(BaseModel):
    contradicted_claims: int | None
    claims_needing_review: int | None
    style_violations: int | None
    # Style and grammar findings the editor usually dismisses, left out of the items
    grouped_findings: int = Field(default=0, exclude_if=lambda count: count == 0)


class ClaimTask(BaseModel):
    kind: Literal["claim"] = "claim"
    claim_id: str
    text: str
    contradicted: bool
    needs_review: bool


class StyleTask(BaseModel):
    kind: Literal["style"] = "style"
    issue_index: int
    rule_id: str
    text: str


class EditorialBrief(BaseModel):
    counts: EditorialCounts
    items: list[ClaimTask | StyleTask]


class EditorialReviewResponse(BaseModel):
    """Prepared results for a saved review, including any sections that failed."""

    grammar_result: AgentResult | None = None
    style_result: StyleGuideResult | AgentResult | None = None
    fact_check_result: FactCheckResponse | None = None
    failed_sections: dict[ReviewSection, str] = Field(default_factory=dict)
    instruction_warnings: list[str] = Field(
        default_factory=list, exclude_if=lambda warnings: not warnings
    )
    brief: EditorialBrief | None = None
    summary: str | None = None
