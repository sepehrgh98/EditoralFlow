"""Check a batch of findings against their original sentences."""

import json
import logging
import re
from typing import Literal

from pydantic import BaseModel, Field, StrictInt

from app.agents.base import BaseAgent
from app.llm.base import LLMError, LLMResponse, Usage
from app.models.review import AgentResult, StyleGuideResult
from app.services.draft_sentences import sentence_spans

logger = logging.getLogger(__name__)

type FindingSection = Literal["grammar", "style"]


class FindingCriticAnswer(BaseModel):
    rejected_findings: list[StrictInt] = Field(
        description="Only the numbers of findings that identify no real error."
    )


class FindingCritic(BaseAgent[FindingCriticAnswer]):
    name = "finding_critic"
    prompt_version = "2"
    output_schema = FindingCriticAnswer
    slots = ("section", "findings")

    async def filter[R: AgentResult | StyleGuideResult](
        self, article: str, response: LLMResponse[R], section: FindingSection
    ) -> tuple[R, list[Usage]]:
        result = response.content
        usage = [response.usage]
        if not result.issues:
            return result, usage

        sentences = sentence_spans(article)
        findings = []
        for number, issue in enumerate(result.issues, start=1):
            matches = [match.span() for match in re.finditer(re.escape(issue.text), article)]
            context = [
                sentence.group()
                for sentence in sentences
                if any(start < sentence.end() and end > sentence.start() for start, end in matches)
            ]
            findings.append(
                {"number": number, "sentences": context, **issue.model_dump(mode="json")}
            )

        try:
            checked = await self.run(
                section=section, findings=json.dumps(findings, ensure_ascii=False)
            )
        except LLMError:
            logger.warning("Finding critic failed for %s; keeping the original findings.", section)
            return result, usage

        rejected = set(checked.content.rejected_findings)
        issues = [
            issue for number, issue in enumerate(result.issues, start=1) if number not in rejected
        ]
        return result.model_copy(update={"issues": issues}), [*usage, checked.usage]
