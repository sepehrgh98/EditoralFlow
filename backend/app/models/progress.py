"""Progress exposed for active saved reviews."""

from typing import Literal, TypedDict

type ReviewStage = Literal["grammar", "style", "fact_check"]


class SectionProgress(TypedDict):
    stage: ReviewStage
    label: str
    done: int
    total: int


type ReviewProgress = dict[ReviewStage, SectionProgress]
