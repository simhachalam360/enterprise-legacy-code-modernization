"""uploads and job ownership"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ACTIVE = sa.text("state IN ('queued', 'running')")


def upgrade() -> None:
    op.add_column("projects", sa.Column("source_dir", sa.String(length=100), nullable=True))

    # The temporary default fills rows that already exist.
    op.add_column(
        "source_files", sa.Column("size_bytes", sa.Integer(), nullable=False, server_default="0")
    )
    op.add_column("jobs", sa.Column("upload_key", sa.String(length=32), nullable=True))
    op.add_column("jobs", sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("jobs", sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True))
    # Nothing could run jobs before this version, so an active one can only be left over.
    op.execute(
        "UPDATE jobs SET state = 'failed', error = 'Upload the file again.' "
        "WHERE state IN ('queued', 'running')"
    )
    op.create_index(
        "uq_jobs_active_project",
        "jobs",
        ["project_id"],
        unique=True,
        sqlite_where=ACTIVE,
        postgresql_where=ACTIVE,
    )


def downgrade() -> None:
    op.drop_index("uq_jobs_active_project", table_name="jobs")
    op.drop_column("jobs", "heartbeat_at")
    op.drop_column("jobs", "attempts")
    op.drop_column("jobs", "upload_key")
    op.drop_column("source_files", "size_bytes")
    op.drop_column("projects", "source_dir")
