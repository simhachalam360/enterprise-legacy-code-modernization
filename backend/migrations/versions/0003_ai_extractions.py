"""AI extraction cache and complexity rating"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "ai_extractions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("items", sa.JSON(), nullable=False),
        sa.Column("complexity", sa.JSON(none_as_null=True), nullable=True),
        sa.Column("rejected_items", sa.Integer(), nullable=False),
        sa.Column("unexplained_lines", sa.JSON(), nullable=False),
        sa.Column("failed_chunks", sa.Integer(), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=False),
        sa.Column("output_tokens", sa.Integer(), nullable=False),
        sa.Column("cost_usd", sa.Double(), nullable=True),
        sa.Column("seconds", sa.Double(), nullable=False),
        sa.Column("model", sa.String(length=100), nullable=False),
        sa.Column("prompt_version", sa.String(length=50), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_ai_extractions_project_id"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ai_extractions")),
        sa.UniqueConstraint(
            "project_id",
            "sha256",
            "model",
            "prompt_version",
            name=op.f("uq_ai_extractions_project_id_sha256_model_prompt_version"),
        ),
    )
    op.add_column("findings", sa.Column("rating", sa.String(length=20), nullable=True))


def downgrade() -> None:
    op.drop_column("findings", "rating")
    op.drop_table("ai_extractions")
