from typing import Annotated

from fastapi import APIRouter, Query, status

from app.ai.factory import build_provider
from app.api.dependencies import RecordId, SessionDep, SettingsDep, StorageDep
from app.graph import dependencies
from app.schemas.analysis import AnalysisSummary, Graph, Impact, SourceLines
from app.schemas.error import ErrorMessage
from app.schemas.job import JobRead
from app.services import analysis
from app.services.projects import get_project

router = APIRouter(
    prefix="/api/projects/{project_id}",
    tags=["analysis"],
    responses={404: {"model": ErrorMessage}},
)


@router.post(
    "/analysis",
    status_code=status.HTTP_202_ACCEPTED,
    responses={code: {"model": ErrorMessage} for code in (400, 409)},
)
def start_analysis(project_id: RecordId, session: SessionDep, settings: SettingsDep) -> JobRead:
    """Queue the AI analysis of all COBOL files."""
    job = analysis.start_analysis(session, build_provider(settings), project_id)
    return JobRead.model_validate(job)


@router.get("/analysis")
def get_analysis(
    project_id: RecordId, session: SessionDep, settings: SettingsDep
) -> AnalysisSummary:
    return analysis.summarize(session, build_provider(settings), project_id)


@router.get("/graph")
def get_graph(project_id: RecordId, session: SessionDep) -> Graph:
    get_project(session, project_id)
    return dependencies.load_graph(session, project_id)


@router.get("/impact")
def get_impact(
    project_id: RecordId, session: SessionDep, node: Annotated[str, Query(max_length=300)]
) -> Impact:
    """What is affected when the given graph node changes."""
    get_project(session, project_id)
    return dependencies.find_impact(session, project_id, node)


@router.get("/files/{file_id}/source", responses={400: {"model": ErrorMessage}})
def get_source(
    project_id: RecordId,
    file_id: RecordId,
    session: SessionDep,
    storage: StorageDep,
    start: Annotated[int, Query(ge=1, le=2**31 - 1)] = 1,
    limit: Annotated[int, Query(ge=1, le=1000)] = 500,
) -> SourceLines:
    return analysis.read_source(session, storage, project_id, file_id, start, limit)
