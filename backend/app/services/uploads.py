import logging
import shutil
from typing import BinaryIO
from uuid import uuid4

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import MEGABYTE, Settings
from app.errors import AppError, ConflictError, TooLargeError
from app.ingestion.archive import ArchiveLimits, check_archive
from app.ingestion.storage import Storage
from app.models import Job
from app.services import jobs
from app.services.projects import get_project

logger = logging.getLogger(__name__)

_ACTIVE = "Another job is already active for this project."


def upload_archive(
    session: Session,
    storage: Storage,
    settings: Settings,
    project_id: int,
    filename: str | None,
    file: BinaryIO,
) -> Job:
    """Check and store a ZIP, then queue the job that extracts it."""
    get_project(session, project_id)
    if jobs.has_active_job(session, project_id):
        raise ConflictError(_ACTIVE)
    # End the read transaction; checking and copying can take a while.
    session.rollback()

    if not (filename or "").lower().endswith(".zip"):
        raise AppError("Upload a file with the extension .zip.")
    if file.seek(0, 2) > settings.max_upload_mb * MEGABYTE:
        raise TooLargeError(f"The ZIP file is larger than {settings.max_upload_mb} MB.")
    check_archive(file, ArchiveLimits.from_settings(settings))

    # The client's file name is never used on disk.
    key = uuid4().hex
    try:
        path = storage.archive(project_id, key)
        path.parent.mkdir(parents=True)
        file.seek(0)
        with path.open("xb") as output:
            shutil.copyfileobj(file, output, 1024 * 1024)
        job = Job(project_id=project_id, type=jobs.INVENTORY, upload_key=key)
        session.add(job)
        session.commit()
    except IntegrityError as error:
        session.rollback()
        storage.remove_upload(project_id, key)
        get_project(session, project_id)  # it may have been deleted meanwhile
        raise ConflictError(_ACTIVE) from error
    except BaseException:
        session.rollback()
        storage.remove_upload(project_id, key)
        raise
    logger.info("Project %s: upload queued as job %s", project_id, job.id)
    return job
