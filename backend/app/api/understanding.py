from fastapi import APIRouter, status

from app.ai.factory import build_provider
from app.api.dependencies import Limit, Offset, RecordId, SessionDep, SettingsDep
from app.schemas.error import ErrorMessage
from app.schemas.job import JobRead
from app.schemas.understanding import (
    ProgramDetail,
    QuestionCreate,
    QuestionList,
    QuestionRead,
    RuleRead,
    RuleReview,
    UnderstandingSummary,
)
from app.services import understanding

router = APIRouter(
    prefix="/api/projects/{project_id}",
    tags=["understanding"],
    responses={404: {"model": ErrorMessage}},
)


@router.post(
    "/understanding",
    status_code=status.HTTP_202_ACCEPTED,
    responses={code: {"model": ErrorMessage} for code in (400, 409)},
)
def start_understanding(
    project_id: RecordId, session: SessionDep, settings: SettingsDep
) -> JobRead:
    """Queue the explanation of all programs and the search for business rules."""
    job = understanding.start_understanding(session, build_provider(settings), project_id)
    return JobRead.model_validate(job)


@router.get("/understanding")
def get_understanding(
    project_id: RecordId, session: SessionDep, settings: SettingsDep
) -> UnderstandingSummary:
    return understanding.summarize(session, build_provider(settings), project_id)


@router.get("/programs/{program_id}")
def get_program(project_id: RecordId, program_id: RecordId, session: SessionDep) -> ProgramDetail:
    return understanding.describe_program(session, project_id, program_id)


@router.patch("/rules/{rule_id}")
def review_rule(
    project_id: RecordId, rule_id: RecordId, data: RuleReview, session: SessionDep
) -> RuleRead:
    return understanding.review_rule(session, project_id, rule_id, data.status)


@router.post(
    "/questions",
    status_code=status.HTTP_202_ACCEPTED,
    responses={code: {"model": ErrorMessage} for code in (400, 409)},
)
def ask_question(
    project_id: RecordId, data: QuestionCreate, session: SessionDep, settings: SettingsDep
) -> QuestionRead:
    """Queue a question. The answer appears in the list of questions."""
    return understanding.ask_question(session, build_provider(settings), project_id, data.text)


@router.get("/questions")
def list_questions(
    project_id: RecordId, session: SessionDep, limit: Limit = 50, offset: Offset = 0
) -> QuestionList:
    return understanding.list_questions(session, project_id, limit, offset)
