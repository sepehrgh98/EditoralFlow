from app.agents.base import ReviewAgent


class GrammarAgent(ReviewAgent):
    """Checks grammar, spelling and punctuation."""

    name = "grammar"
    prompt_version = "1"
