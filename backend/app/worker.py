"""Background job process. Start it with: python -m app.worker"""

import logging
import signal
import sys
import time
from types import FrameType

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.ai.analysis import run_analysis
from app.ai.factory import build_provider
from app.ai.understanding_job import restore_understanding, run_question, run_understanding
from app.config import Settings, get_settings
from app.database import build_engine, describe_database
from app.errors import AppError
from app.ingestion.archive import ArchiveLimits
from app.ingestion.inventory import run_inventory
from app.ingestion.storage import Storage
from app.logging import configure_logging
from app.models import Job
from app.services import jobs

logger = logging.getLogger(__name__)

POLL_SECONDS = 1.0


def run_next_job(sessions: sessionmaker[Session], settings: Settings) -> bool:
    """Run one job. Returns False when nothing is waiting."""
    job = jobs.claim_next(sessions)
    if job is None:
        return False
    logger.info("Job %s (%s) started, attempt %s", job.id, job.type, job.attempts)
    try:
        storage = Storage(settings.storage_path)
        if job.type == jobs.INVENTORY:
            run_inventory(sessions, storage, ArchiveLimits.from_settings(settings), job)
        elif job.type == jobs.ANALYSIS:
            provider = build_provider(settings)
            run_analysis(
                sessions,
                storage,
                provider,
                settings.llm_chunk_lines,
                job,
                lambda session, project: restore_understanding(
                    session, storage, provider, settings, project
                ),
            )
        elif job.type == jobs.UNDERSTANDING:
            run_understanding(sessions, storage, build_provider(settings), settings, job)
        elif job.type == jobs.QUESTION:
            run_question(sessions, storage, build_provider(settings), settings, job)
        else:
            raise ValueError(f"Unknown job type {job.type}")
    except jobs.JobLostError:
        logger.warning("Job %s was deleted or taken over; result dropped", job.id)
    except AppError as error:
        logger.warning("Job %s failed: %s", job.id, error.message)
        _fail(sessions, job, error.message)
    except Exception:
        logger.exception("Job %s failed", job.id)
        _fail(sessions, job, "Unexpected error. See the worker log, then retry.")
    except BaseException:
        # The worker is being stopped.
        with sessions.begin() as session:
            jobs.release(session, job)
        logger.info("Job %s returned to the queue", job.id)
        raise
    return True


def _fail(sessions: sessionmaker[Session], job: Job, message: str) -> None:
    try:
        with sessions.begin() as session:
            jobs.finish(session, job, jobs.FAILED, message)
    except jobs.JobLostError:
        logger.warning("Job %s was deleted or taken over", job.id)


def _stop(_signal: int, _frame: FrameType | None) -> None:
    sys.exit(0)


def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level)
    signal.signal(signal.SIGTERM, _stop)
    engine = build_engine(settings.database_url)
    sessions = sessionmaker(engine, expire_on_commit=False)
    logger.info("Worker started, database: %s", describe_database(engine))
    try:
        while True:
            try:
                if run_next_job(sessions, settings):
                    continue
            except SQLAlchemyError:
                logger.exception("Database error; trying again")
            time.sleep(POLL_SECONDS)
    except KeyboardInterrupt:
        pass
    finally:
        engine.dispose()
        logger.info("Worker stopped")


if __name__ == "__main__":
    main()
