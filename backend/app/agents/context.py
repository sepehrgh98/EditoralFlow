"""Select source sentences and retain their original corpus coordinates."""

import asyncio
import re
import string
from dataclasses import dataclass, field, replace

from app.observability.ledger import measure_step
from app.retrieval.base import Passage
from app.retrieval.corpus import Document
from app.retrieval.rerank import Reranker


@dataclass(frozen=True)
class NumberedSources:
    """The sources as the model sees them, and what each number points to."""

    text: str
    sentences: dict[int, tuple[Document, int]]  # number -> (document, sentence index)
    best_sentence_score: float | None = None
    labels: dict[str, Document] = field(default_factory=dict)  # "A" -> the paper named Source A


def _render_sources(groups: list[tuple[Document, list[int]]]) -> NumberedSources:
    blocks: list[str] = []
    sentences: dict[int, tuple[Document, int]] = {}
    labels: dict[str, Document] = {}
    for position, (document, indices) in enumerate(groups):
        letter = string.ascii_uppercase[position] if position < 26 else str(position + 1)
        labels[letter] = document
        lines = [f'Source {letter}: "{document.title}"']
        for index in indices:
            number = len(sentences) + 1
            sentences[number] = (document, index)
            lines.append(f"[{number}] {document.sentences[index]}")
        blocks.append("\n".join(lines))
    return NumberedSources(text="\n\n".join(blocks), sentences=sentences, labels=labels)


# "Source B", "Sources A and C", "Sources A, B, and D"
_SOURCE_LABELS = re.compile(r"\bSources? ([A-Z](?:(?:,? and |,? or |, )[A-Z])*)\b")
_LABEL = re.compile(r"\b[A-Z]\b")


def name_sources(text: str, sources: NumberedSources) -> str:
    """Replace the prompt's "Source B" labels with the paper titles they stand for.

    The labels only mean something next to the prompt, so readers of a verdict see the
    title instead. Unknown labels are left as they are.
    """

    def titled(match: re.Match[str]) -> str:
        letters = _LABEL.findall(match.group(1))
        if not letters or any(letter not in sources.labels for letter in letters):
            return match.group(0)
        return _LABEL.sub(lambda m: f'"{sources.labels[m.group(0)].title}"', match.group(1))

    return _SOURCE_LABELS.sub(titled, text)


def number_sources(passages: list[Passage]) -> NumberedSources:
    """Number whole abstracts for standalone verification and baseline comparisons."""
    if len(passages) > len(string.ascii_uppercase):
        raise ValueError("At most 26 passages can be numbered")
    return _render_sources(
        [(passage.document, list(range(len(passage.document.sentences)))) for passage in passages]
    )


class ContextAssembler:
    """Rank evidence, add adjacent context and fit whole sentences into the budget."""

    def __init__(self, reranker: Reranker, token_budget: int) -> None:
        if token_budget < 1:
            raise ValueError("token_budget must be positive")
        self._reranker = reranker
        self._token_budget = token_budget

    async def assemble(self, claim: str, passages: list[Passage]) -> NumberedSources:
        documents = list({hit.document.doc_id: hit.document for hit in passages}.values())
        candidates = [
            (paper, index)
            for paper, document in enumerate(documents)
            for index, sentence in enumerate(document.sentences)
            if sentence.strip()
        ]
        pairs = [(claim, documents[paper].sentences[index]) for paper, index in candidates]
        if not pairs:
            return NumberedSources(text="", sentences={})
        with measure_step("reranking"):
            scores = await asyncio.to_thread(self._reranker.score, pairs)
        ranked = sorted(zip(candidates, scores, strict=True), key=lambda pair: -pair[1])

        selected: list[set[int]] = [set() for _ in documents]
        sources = NumberedSources(text="", sentences={})
        for (paper, index), _ in ranked:
            indices = selected[paper]
            for nearby in (index, index - 1, index + 1):
                sentences = documents[paper].sentences
                if not 0 <= nearby < len(sentences) or nearby in indices:
                    continue
                if not sentences[nearby].strip():
                    continue
                indices.add(nearby)
                trial = _render_sources(
                    [
                        (document, sorted(chosen))
                        for document, chosen in zip(documents, selected, strict=True)
                        if chosen
                    ]
                )
                # Use one token per UTF-8 byte as a conservative, provider-independent
                # estimate for the complete source block, including titles and numbering.
                if len(trial.text.encode("utf-8")) > self._token_budget:
                    indices.remove(nearby)
                    if nearby == index:
                        break
                else:
                    sources = trial
        return replace(sources, best_sentence_score=ranked[0][1])
