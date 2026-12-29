"""The inventory job: extract an uploaded ZIP and record its files."""

import logging

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session, sessionmaker

from app.ingestion.archive import ArchiveError, ArchiveLimits, extract_archive
from app.ingestion.languages import COBOL_LANGUAGES
from app.ingestion.storage import Storage, remove_tree
from app.models import Job, Project, SourceFile
from app.services import jobs

logger = logging.getLogger(__name__)


def run_inventory(
    sessions: sessionmaker[Session], storage: Storage, limits: ArchiveLimits, job: Job
) -> None:
    """Replace the project's inventory. The previous one stays until this succeeds."""
    if job.upload_key is None:
        raise ValueError(f"Job {job.id} has no upload")
    upload_dir = storage.upload_dir(job.project_id, job.upload_key)
    # Each attempt has its own folder, so an interrupted run cannot disturb the next one.
    source_dir = upload_dir / f"source-{job.attempts}"
    try:
        with storage.archive(job.project_id, job.upload_key).open("rb") as file:
            files = extract_archive(file, source_dir, limits, jobs.Heartbeat(sessions, job))
        if not any(item.language in COBOL_LANGUAGES for item in files):
            raise ArchiveError("No COBOL programs or copybooks were found in the archive.")

        with sessions.begin() as session:
            # Finishing first locks the job row and proves that this run still owns it.
            jobs.finish(session, job, jobs.SUCCEEDED)
            old_uploads = set(
                session.scalars(
                    select(Job.upload_key).where(
                        Job.project_id == job.project_id,
                        Job.upload_key.is_not(None),
                        Job.upload_key != job.upload_key,
                    )
                )
            )
            session.execute(delete(SourceFile).where(SourceFile.project_id == job.project_id))
            session.add_all(
                SourceFile(
                    project_id=job.project_id,
                    path=item.path,
                    language=item.language,
                    sha256=item.sha256,
                    size_bytes=item.size_bytes,
                    line_count=item.line_count,
                )
                for item in files
            )
            session.execute(
                update(Project)
                .where(Project.id == job.project_id)
                .values(source_dir=f"{job.upload_key}/{source_dir.name}")
            )
    except BaseException:
        remove_tree(source_dir)
        raise

    logger.info("Job %s: recorded %s files", job.id, len(files))
    # The ZIP is no longer needed, nor is anything left by an attempt that was cut off.
    storage.archive(job.project_id, job.upload_key).unlink(missing_ok=True)
    for folder in upload_dir.glob("source-*"):
        if folder != source_dir:
            remove_tree(folder)
    for key in old_uploads:
        if key is not None:
            storage.remove_upload(job.project_id, key)
