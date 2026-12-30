from typing import Annotated, Literal

from pydantic import BaseModel, StringConstraints

from app.schemas.analysis import Citation
from app.schemas.common import UtcDatetime
from app.schemas.job import JobRead

ReviewStatus = Literal["pending", "approved", "rejected"]


class ProgramRead(BaseModel):
    """AI-generated."""

    id: int
    name: str
    citation: Citation
    summary: str | None
    pending: int
    approved: int
    rejected: int


class UnderstandingSummary(BaseModel):
    model: str  # the model that the next run will use
    external: bool
    programs: list[ProgramRead]
    outdated_reviews: int  # reviewed rules whose code has changed
    rejected_items: int  # AI statements without valid evidence, not shown
    failed_parts: int
    input_tokens: int
    output_tokens: int
    cost_usd: float | None
    seconds: float


class Statement(BaseModel):
    text: str
    citations: list[Citation]


class RuleRead(Statement):
    id: int
    status: ReviewStatus
    reviewed_at: UtcDatetime | None


class ProgramDetail(ProgramRead):
    steps: list[Statement]
    rules: list[RuleRead]


class RuleReview(BaseModel):
    status: ReviewStatus


class QuestionCreate(BaseModel):
    text: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, min_length=3, max_length=500, pattern=r"^[^\x00]*$"
        ),
    ]


class QuestionRead(BaseModel):
    id: int
    text: str
    status: Literal["pending", "answered", "not_found", "unproven"]
    answer: str | None
    citations: list[Citation]
    outdated: bool  # the cited code has changed since
    created_at: UtcDatetime
    job: JobRead


class QuestionList(BaseModel):
    total: int
    items: list[QuestionRead]
