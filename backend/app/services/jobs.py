"""Database-backed job queue. Safe with several workers, on SQLite and PostgreSQL."""

import logging
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta

from sqlalchemy import ColumnElement, and_, or_, select, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.errors import ConflictError, NotFoundError
from app.ingestion.storage import Storage
from app.models import Job
from app.models.base import utc_now

logger = logging.getLogger(__name__)

INVENTORY = "inventory"
ANALYSIS = "analysis"
UNDERSTANDING = "understanding"
QUESTION = "question"
QUEUED, RUNNING, SUCCEEDED, FAILED = "queued", "running", "succeeded", "failed"

HEARTBEAT_SECONDS = 1.0
# A running job without a heartbeat for this long belongs to a worker that died.
STALE_AFTER = timedelta(minutes=2)
MAX_ATTEMPTS = 3


class JobLostError(Exception):
    """The job was deleted or taken over by another worker."""


def is_running() -> ColumnElement[bool]:
    return and_(Job.state == RUNNING, Job.heartbeat_at >= utc_now() - STALE_AFTER)


def get_job(session: Session, job_id: int) -> Job:
    job = session.get(Job, job_id)
    if job is None:
        raise NotFoundError("Job not found.")
    return job


def retry_job(session: Session, storage: Storage, job_id: int) -> Job:
    job = get_job(session, job_id)
    if job.state != FAILED:
        raise ConflictError("Only a failed job can be retried.")
    if job.type == INVENTORY and not (
        job.upload_key and storage.archive(job.project_id, job.upload_key).is_file()
    ):
        raise ConflictError("The uploaded file is no longer available. Upload it again.")
    try:
        queued = session.scalar(
            update(Job)
            .where(Job.id == job_id, Job.state == FAILED)
            .values(state=QUEUED, progress=0, error=None, started_at=None, finished_at=None)
            .returning(Job.id)
        )
        session.commit()
    except IntegrityError as error:
        session.rollback()
        raise ConflictError("Another job is already active for this project.") from error
    if queued is None:
        raise ConflictError("Only a failed job can be retried.")
    logger.info("Job %s queued again", job_id)
    session.refresh(job)
    return job


def claim_next(sessions: sessionmaker[Session]) -> Job | None:
    """Start the oldest waiting job, or one whose worker died."""
    now = utc_now()
    waiting = or_(
        Job.state == QUEUED,
        and_(Job.state == RUNNING, Job.heartbeat_at < now - STALE_AFTER),
    )
    with sessions.begin() as session:
        job = session.scalar(select(Job).where(waiting).order_by(Job.id).limit(1))
        if job is None:
            return None
        if job.state == RUNNING and job.attempts >= MAX_ATTEMPTS:
            values = {
                "state": FAILED,
                "error": "The worker stopped several times during this job.",
                "finished_at": now,
            }
        else:
            values = {
                "state": RUNNING,
                "attempts": job.attempts + 1,
                "progress": 0,
                "started_at": now,
                "heartbeat_at": now,
            }
        # The condition fails if another worker was faster.
        claimed = session.scalar(
            update(Job)
            .where(Job.id == job.id, Job.attempts == job.attempts, waiting)
            .values(values)
            .returning(Job.id)
            .execution_options(synchronize_session=False)
        )
        if claimed is None:
            return None
        session.refresh(job)
        return job if job.state == RUNNING else None


def finish(session: Session, job: Job, state: str, error: str | None = None) -> None:
    """Set the final state in the caller's transaction."""
    values: dict[str, object] = {"state": state, "error": error, "finished_at": utc_now()}
    if state == SUCCEEDED:
        values["progress"] = 100
    _update_owned(session, job, values)


def release(session: Session, job: Job) -> None:
    """Give an interrupted job back to the queue."""
    _update_owned(session, job, {"state": QUEUED, "progress": 0, "started_at": None})


class Heartbeat:
    """Stores progress about once a second, which also shows that the worker is alive."""

    def __init__(self, sessions: sessionmaker[Session], job: Job) -> None:
        self._sessions = sessions
        self._job = job
        self._next = 0.0

    def __call__(self, progress: int) -> None:
        if time.monotonic() < self._next:
            return
        # 100 is reserved for finished jobs.
        values: dict[str, object] = {"progress": min(progress, 99), "heartbeat_at": utc_now()}
        with self._sessions.begin() as session:
            _update_owned(session, self._job, values)
        self._next = time.monotonic() + HEARTBEAT_SECONDS


KEEP_ALIVE_SECONDS = 15.0


@contextmanager
def keep_alive(sessions: sessionmaker[Session], job: Job) -> Iterator[None]:
    """Send heartbeats from a thread while the worker waits for one long AI answer."""
    stopped = threading.Event()

    def beat() -> None:
        while not stopped.wait(KEEP_ALIVE_SECONDS):
            try:
                with sessions.begin() as session:
                    _update_owned(session, job, {"heartbeat_at": utc_now()})
            except JobLostError:
                return  # the worker notices at its next progress update
            except SQLAlchemyError:
                logger.warning("Heartbeat of job %s failed; trying again", job.id)

    thread = threading.Thread(target=beat, daemon=True)
    thread.start()
    try:
        yield
    finally:
        stopped.set()
        thread.join()


def _update_owned(session: Session, job: Job, values: dict[str, object]) -> None:
    owned = session.scalar(
        update(Job)
        .where(Job.id == job.id, Job.state == RUNNING, Job.attempts == job.attempts)
        .values(values)
        .returning(Job.id)
        .execution_options(synchronize_session=False)
    )
    if owned is None:
        raise JobLostError(f"Job {job.id} is no longer owned by this worker")


def has_active_job(session: Session, project_id: int) -> bool:
    active = select(Job.id).where(Job.project_id == project_id, Job.state.in_([QUEUED, RUNNING]))
    return session.scalar(active.limit(1)) is not None
