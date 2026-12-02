"""Look up the original numbered sentences in a paper."""

from pydantic import BaseModel, Field

from app.models.fact_check import Citation
from app.retrieval.corpus import Corpus
from app.tools.registry import Nonblank, ToolError, ToolInput


class GetPaperInput(ToolInput):
    doc_id: Nonblank = Field(max_length=128)


class GetPaperOutput(BaseModel):
    doc_id: str
    title: str
    sentences: list[Citation]


async def get_paper(request: GetPaperInput, corpus: Corpus | None) -> GetPaperOutput:
    if corpus is None:
        raise ToolError("The paper library is unavailable.")
    document = corpus.get(request.doc_id)
    if document is None:
        raise ToolError(f"Paper {request.doc_id} was not found.")
    return GetPaperOutput(
        doc_id=document.doc_id,
        title=document.title,
        sentences=[
            Citation(doc_id=document.doc_id, title=document.title, sentence_index=index, text=text)
            for index, text in enumerate(document.sentences)
        ],
    )
