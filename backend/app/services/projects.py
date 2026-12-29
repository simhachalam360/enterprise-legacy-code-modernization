import logging

from sqlalchemy import ColumnElement, delete, func, not_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.errors import ConflictError, NotFoundError
from app.ingestion.languages import Language
from app.ingestion.storage import Storage
from app.models import Job, Project, SourceFile
from app.schemas.job import JobRead
from app.schemas.project import (
    FileFilter,
    LanguageSummary,
    ProjectCreate,
    ProjectDetail,
    ProjectList,
    ProjectSummary,
    ProjectUpdate,
    SourceFileList,
    SourceFileRead,
)
from app.services import jobs

logger = logging.getLogger(__name__)


def get_project(session: Session, project_id: int) -> Project:
    project = session.get(Project, project_id)
    if project is None:
        raise NotFoundError("Project not found.")
    return project


def create_project(session: Session, data: ProjectCreate) -> ProjectDetail:
    project = Project(**data.model_dump())
    session.add(project)
    try:
        session.commit()
    except IntegrityError as error:
        session.rollback()
        raise ConflictError("A project with this name already exists.") from error
    logger.info("Project %s created", project.id)
    return describe_project(session, project.id)


def update_project(session: Session, project_id: int, data: ProjectUpdate) -> ProjectDetail:
    project = get_project(session, project_id)
    project.local_only = data.local_only
    session.commit()
    logger.info("Project %s: local_only set to %s", project_id, data.local_only)
    return describe_project(session, project_id)


def list_projects(session: Session, limit: int, offset: int) -> ProjectList:
    file_count = (
        select(func.count())
        .select_from(SourceFile)
        .where(SourceFile.project_id == Project.id)
        .scalar_subquery()
    )
    rows = session.execute(
        select(Project, file_count)
        .order_by(Project.created_at.desc(), Project.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return ProjectList(
        total=session.scalar(select(func.count()).select_from(Project)) or 0,
        items=[_summary(project, count) for project, count in rows],
    )


def describe_project(session: Session, project_id: int) -> ProjectDetail:
    project = get_project(session, project_id)
    languages = [
        LanguageSummary(
            language=Language(language) if language else None,
            files=files,
            lines=lines,
            size_bytes=size,
        )
        for language, files, lines, size in session.execute(
            select(
                SourceFile.language,
                func.count(),
                func.sum(SourceFile.line_count),
                func.sum(SourceFile.size_bytes),
            )
            .where(SourceFile.project_id == project_id)
            .group_by(SourceFile.language)
            .order_by(func.count().desc(), SourceFile.language)
        )
    ]
    latest_job = session.scalar(
        select(Job).where(Job.project_id == project_id).order_by(Job.id.desc()).limit(1)
    )
    return ProjectDetail(
        **_summary(project, sum(item.files for item in languages)).model_dump(),
        line_count=sum(item.lines for item in languages),
        size_bytes=sum(item.size_bytes for item in languages),
        languages=languages,
        latest_job=JobRead.model_validate(latest_job) if latest_job else None,
    )


def list_files(
    session: Session, project_id: int, language: FileFilter | None, limit: int, offset: int
) -> SourceFileList:
    get_project(session, project_id)
    conditions: list[ColumnElement[bool]] = [SourceFile.project_id == project_id]
    if language == "other":
        conditions.append(SourceFile.language.is_(None))
    elif language is not None:
        conditions.append(SourceFile.language == Language(language))
    files = session.scalars(
        select(SourceFile).where(*conditions).order_by(SourceFile.path).limit(limit).offset(offset)
    )
    total = session.scalar(select(func.count()).select_from(SourceFile).where(*conditions))
    return SourceFileList(
        total=total or 0, items=[SourceFileRead.model_validate(file) for file in files]
    )


def delete_project(session: Session, storage: Storage, project_id: int) -> None:
    """Delete the project, its derived data and its uploaded files."""
    project = get_project(session, project_id)
    upload_keys = session.scalars(
        delete(Job)
        .where(Job.project_id == project_id, not_(jobs.is_running()))
        .returning(Job.upload_key)
        .execution_options(synchronize_session=False)
    ).all()
    # A job that is still there is running, and its worker is writing files.
    if session.scalar(select(Job.id).where(Job.project_id == project_id).limit(1)) is not None:
        session.rollback()
        raise ConflictError("The project is being processed. Try again when the job has finished.")
    session.delete(project)
    session.commit()
    for key in upload_keys:
        if key is not None:
            storage.remove_upload(project_id, key)
    logger.info("Project %s deleted", project_id)


def _summary(project: Project, file_count: int) -> ProjectSummary:
    return ProjectSummary(
        id=project.id,
        name=project.name,
        description=project.description,
        local_only=project.local_only,
        created_at=project.created_at,
        file_count=file_count,
    )
