from app.agents.critic import CriticAnswer
from tests.support.api import by_agent
from tests.support.fakes import FakeAnswer, FakeCall

CLAIMS = {
    "claims": [
        {
            "text": "Statin therapy reduces cardiovascular mortality.",
            "source_sentence": "Statins cut heart deaths.",
        }
    ]
}
SUPPORTED = {
    "explanation": "Trial shows it.",
    "sentence_numbers": [2],
    "label": "supported",
    "confidence": 0.85,
}


async def fact_check_steps(call: FakeCall) -> FakeAnswer:
    if call.schema is CriticAnswer:
        return {
            "holds": True,
            "evidence_sentences": [1],
            "reason": "The cited evidence supports the label.",
        }
    if "<draft>" in call.prompt:
        return CLAIMS
    if call.prompt.startswith("Claim:"):
        return SUPPORTED
    return await by_agent(call)  # grammar and style
