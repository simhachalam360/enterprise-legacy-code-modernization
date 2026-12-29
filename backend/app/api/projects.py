from fastapi import APIRouter, status

from app.api.dependencies import Limit, Offset, RecordId, SessionDep, StorageDep
from app.schemas.error import ErrorMessage
from app.schemas.project import (
    FileFilter,
    ProjectCreate,
    ProjectDetail,
    ProjectList,
    ProjectUpdate,
    SourceFileList,
)
from app.services import projects

router = APIRouter(prefix="/api/projects", tags=["projects"])


@router.post("", status_code=status.HTTP_201_CREATED, responses={409: {"model": ErrorMessage}})
def create_project(data: ProjectCreate, session: SessionDep) -> ProjectDetail:
    return projects.create_project(session, data)


@router.get("")
def list_projects(session: SessionDep, limit: Limit = 100, offset: Offset = 0) -> ProjectList:
    return projects.list_projects(session, limit, offset)


@router.get("/{project_id}", responses={404: {"model": ErrorMessage}})
def get_project(project_id: RecordId, session: SessionDep) -> ProjectDetail:
    return projects.describe_project(session, project_id)


@router.patch("/{project_id}", responses={404: {"model": ErrorMessage}})
def update_project(project_id: RecordId, data: ProjectUpdate, session: SessionDep) -> ProjectDetail:
    return projects.update_project(session, project_id, data)


@router.delete(
    "/{project_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={404: {"model": ErrorMessage}, 409: {"model": ErrorMessage}},
)
def delete_project(project_id: RecordId, session: SessionDep, storage: StorageDep) -> None:
    projects.delete_project(session, storage, project_id)


@router.get("/{project_id}/files", responses={404: {"model": ErrorMessage}})
def list_files(
    project_id: RecordId,
    session: SessionDep,
    language: FileFilter | None = None,
    limit: Limit = 100,
    offset: Offset = 0,
) -> SourceFileList:
    return projects.list_files(session, project_id, language, limit, offset)
