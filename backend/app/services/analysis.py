import logging
from collections import Counter

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.ai.analysis import check_allowed, cobol_files
from app.ai.extraction import PROMPT_VERSION
from app.ai.provider import AIProvider
from app.errors import AppError, ConflictError, NotFoundError
from app.ingestion.source import read_lines
from app.ingestion.storage import Storage
from app.models import AIExtraction, Job, SourceFile
from app.schemas.analysis import AnalysisSummary, Citation, SourceLines
from app.services import jobs
from app.services.projects import get_project

logger = logging.getLogger(__name__)


def start_analysis(session: Session, provider: AIProvider, project_id: int) -> Job:
    project = get_project(session, project_id)
    check_allowed(project, provider)
    if not cobol_files(session, project_id):
        raise AppError("Upload COBOL source code first.")
    job = Job(project_id=project_id, type=jobs.ANALYSIS)
    session.add(job)
    try:
        session.commit()
    except IntegrityError as error:
        session.rollback()
        get_project(session, project_id)
        raise ConflictError("Another job is already active for this project.") from error
    logger.info("Project %s: analysis queued as job %s", project_id, job.id)
    return job


def summarize(session: Session, provider: AIProvider, project_id: int) -> AnalysisSummary:
    get_project(session, project_id)
    files = cobol_files(session, project_id)
    hashes = Counter(file.sha256 for file in files)
    stored = session.scalars(
        select(AIExtraction).where(
            AIExtraction.project_id == project_id,
            AIExtraction.model == provider.model,
            AIExtraction.prompt_version == PROMPT_VERSION,
        )
    )
    rows = [row for row in stored if row.sha256 in hashes]
    costs = [row.cost_usd for row in rows]
    return AnalysisSummary(
        model=provider.model,
        external=provider.is_external,
        cobol_files=hashes.total(),
        analyzed_files=sum(hashes[row.sha256] for row in rows),
        rejected_items=sum(row.rejected_items for row in rows),
        failed_chunks=sum(row.failed_chunks for row in rows),
        possible_misses=[
            Citation(file_id=file.id, path=file.path, line=line)
            for file in files
            for row in rows
            if row.sha256 == file.sha256
            for line in row.unexplained_lines
        ],
        input_tokens=sum(row.input_tokens for row in rows),
        output_tokens=sum(row.output_tokens for row in rows),
        cost_usd=None if None in costs else sum(cost or 0 for cost in costs),
        seconds=sum(row.seconds for row in rows),
    )


def read_source(
    session: Session, storage: Storage, project_id: int, file_id: int, start: int, limit: int
) -> SourceLines:
    project = get_project(session, project_id)
    file = session.scalar(
        select(SourceFile).where(SourceFile.id == file_id, SourceFile.project_id == project_id)
    )
    if file is None or project.source_dir is None:
        raise NotFoundError("File not found.")
    if file.line_count == 0 and file.size_bytes > 0:
        raise AppError("This is a binary file.")
    try:
        lines = read_lines(storage.source_file(project_id, project.source_dir, file.path))
    except FileNotFoundError as error:
        raise NotFoundError("The stored file is missing. Upload the source code again.") from error
    return SourceLines(
        path=file.path, total=len(lines), start=start, lines=lines[start - 1 : start - 1 + limit]
    )
