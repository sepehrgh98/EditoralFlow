"""Retry temporary model failures and record unavailable editorial sections."""

import logging
from collections.abc import Awaitable
from typing import Protocol

from langgraph.runtime import get_runtime
from langgraph.types import RetryPolicy

from app.llm.base import LLMError, LLMOutputError, LLMTransientError
from app.llm.context import call_context, llm_call_context
from app.models.review import ReviewSection
from app.workflows.progress import review_progress
from app.workflows.state import ReviewState, ReviewUpdate

logger = logging.getLogger(__name__)

EDITORIAL_RETRY_POLICY = RetryPolicy(
    max_attempts=3, initial_interval=0.25, retry_on=LLMTransientError
)


class ReviewStep(Protocol):
    def __call__(self, state: ReviewState) -> Awaitable[ReviewUpdate]: ...


def editorial_step(section: ReviewSection, step: ReviewStep) -> ReviewStep:
    async def run(state: ReviewState) -> ReviewUpdate:
        context = llm_call_context.get()
        version = state.get("review_version", context.version) if context.review_id else None
        reporter = review_progress.get()
        if reporter is not None and version is not None and section != "editor_in_chief":
            reporter.start_section(version, section)
        try:
            with call_context(version=version):
                result = await step(state)
        except LLMError as exc:
            if isinstance(exc, LLMTransientError):
                execution = get_runtime().execution_info
                assert execution is not None
                if execution.node_attempt < EDITORIAL_RETRY_POLICY.max_attempts:
                    raise
            logger.warning("Editorial section %s failed: %s", section, type(exc).__name__)
            message = (
                "The model returned an invalid answer."
                if isinstance(exc, LLMOutputError)
                else "The model could not complete this section."
            )
            if reporter is not None and version is not None and section != "editor_in_chief":
                reporter.finish_section(version, section, failed=True)
            return {"failed_sections": {section: message}}
        if reporter is not None and version is not None and section != "editor_in_chief":
            reporter.finish_section(version, section)
        return result

    return run
