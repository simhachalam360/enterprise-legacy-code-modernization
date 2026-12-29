"""Separate from the other project routes because only this one accepts a large body."""

from fastapi import APIRouter, UploadFile, status

from app.api.dependencies import RecordId, SessionDep, SettingsDep, StorageDep
from app.schemas.error import ErrorMessage
from app.schemas.job import JobRead
from app.services import uploads

router = APIRouter(prefix="/api/projects", tags=["projects"])


@router.post(
    "/{project_id}/upload",
    status_code=status.HTTP_202_ACCEPTED,
    responses={code: {"model": ErrorMessage} for code in (400, 404, 409, 413)},
)
def upload_archive(
    project_id: RecordId,
    file: UploadFile,
    session: SessionDep,
    storage: StorageDep,
    settings: SettingsDep,
) -> JobRead:
    """Check a ZIP of source code and queue its inventory. Replaces an earlier upload."""
    job = uploads.upload_archive(session, storage, settings, project_id, file.filename, file.file)
    return JobRead.model_validate(job)
