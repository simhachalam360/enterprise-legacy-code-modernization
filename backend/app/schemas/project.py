from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.ingestion.languages import Language
from app.schemas.common import UtcDatetime
from app.schemas.job import JobRead

# "other" selects files whose language was not recognized.
FileFilter = Literal["cobol", "copybook", "jcl", "sql", "bms", "other"]


class ProjectCreate(BaseModel):
    # PostgreSQL cannot store the NUL character; a name is also a single line.
    name: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, min_length=1, max_length=200, pattern=r"^[^\x00-\x1f\x7f]+$"
        ),
    ]
    description: Annotated[str, StringConstraints(max_length=5000, pattern=r"^[^\x00]*$")] = ""
    local_only: bool = Field(
        default=True, description="Never send this project's code to an external AI service"
    )


class ProjectUpdate(BaseModel):
    local_only: bool


class ProjectSummary(BaseModel):
    id: int
    name: str
    description: str
    local_only: bool
    created_at: UtcDatetime
    file_count: int


class ProjectList(BaseModel):
    total: int
    items: list[ProjectSummary]


class LanguageSummary(BaseModel):
    language: Language | None
    files: int
    lines: int
    size_bytes: int


class ProjectDetail(ProjectSummary):
    line_count: int
    size_bytes: int
    languages: list[LanguageSummary]
    latest_job: JobRead | None


class SourceFileRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    path: str
    language: Language | None
    size_bytes: int
    line_count: int
    sha256: str


class SourceFileList(BaseModel):
    total: int
    items: list[SourceFileRead]
