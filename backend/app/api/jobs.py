from fastapi import APIRouter, status

from app.api.dependencies import RecordId, SessionDep, StorageDep
from app.schemas.error import ErrorMessage
from app.schemas.job import JobRead
from app.services import jobs

router = APIRouter(prefix="/api/jobs", tags=["jobs"])


@router.get("/{job_id}", responses={404: {"model": ErrorMessage}})
def get_job(job_id: RecordId, session: SessionDep) -> JobRead:
    return JobRead.model_validate(jobs.get_job(session, job_id))


@router.post(
    "/{job_id}/retry",
    status_code=status.HTTP_202_ACCEPTED,
    responses={404: {"model": ErrorMessage}, 409: {"model": ErrorMessage}},
)
def retry_job(job_id: RecordId, session: SessionDep, storage: StorageDep) -> JobRead:
    return JobRead.model_validate(jobs.retry_job(session, storage, job_id))
