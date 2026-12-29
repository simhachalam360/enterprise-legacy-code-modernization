from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.schemas.common import UtcDatetime


class JobRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    project_id: int
    type: str
    state: Literal["queued", "running", "succeeded", "failed"]
    progress: int
    error: str | None
    attempts: int
    created_at: UtcDatetime
    started_at: UtcDatetime | None
    finished_at: UtcDatetime | None
