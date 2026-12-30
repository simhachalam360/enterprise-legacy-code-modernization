"""AI-generated results. Every row records its source lines, model and prompt version."""

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, DateTime, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CreatedAt


class AIGenerated(CreatedAt):
    model: Mapped[str] = mapped_column(String(100))
    prompt_version: Mapped[str] = mapped_column(String(50))


class AIExtraction(AIGenerated, Base):
    """The checked AI answer for one file. Reused while file, model and prompt are the same."""

    __tablename__ = "ai_extractions"
    __table_args__ = (UniqueConstraint("project_id", "sha256", "model", "prompt_version"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    sha256: Mapped[str] = mapped_column(String(64))
    items: Mapped[list[dict[str, Any]]] = mapped_column(JSON)
    complexity: Mapped[dict[str, Any] | None] = mapped_column(JSON(none_as_null=True))
    rejected_items: Mapped[int]  # failed the citation check twice
    # Lines that look important, but for which the AI gave no valid item.
    unexplained_lines: Mapped[list[int]] = mapped_column(JSON)
    failed_chunks: Mapped[int]  # the AI gave no usable answer
    input_tokens: Mapped[int]
    output_tokens: Mapped[int]
    cost_usd: Mapped[float | None]  # estimate; empty when the price is unknown
    seconds: Mapped[float]


class AIUnderstanding(AIGenerated, Base):
    """The checked explanation and rules of one program. Reused while its context is the same."""

    __tablename__ = "ai_understandings"
    __table_args__ = (UniqueConstraint("project_id", "context_hash", "model", "prompt_version"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    context_hash: Mapped[str] = mapped_column(String(64))  # of everything the AI was shown
    content: Mapped[dict[str, Any]] = mapped_column(JSON)
    rejected_items: Mapped[int]
    failed_parts: Mapped[int]
    input_tokens: Mapped[int]
    output_tokens: Mapped[int]
    cost_usd: Mapped[float | None]
    seconds: Mapped[float]


class Question(CreatedAt, Base):
    """A question about the code. A job of its own finds the answer."""

    __tablename__ = "questions"

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    job_id: Mapped[int] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), unique=True)
    text: Mapped[str] = mapped_column(Text)
    # pending, answered, not_found, unproven (the answer had no valid citation)
    status: Mapped[str] = mapped_column(String(20), default="pending")
    answer: Mapped[str | None] = mapped_column(Text)
    citations: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    model: Mapped[str | None] = mapped_column(String(100))
    prompt_version: Mapped[str | None] = mapped_column(String(50))


class Symbol(AIGenerated, Base):
    __tablename__ = "symbols"

    id: Mapped[int] = mapped_column(primary_key=True)
    source_file_id: Mapped[int] = mapped_column(
        ForeignKey("source_files.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(30))  # program, paragraph, copybook
    name: Mapped[str] = mapped_column(String(255), index=True)
    start_line: Mapped[int]
    end_line: Mapped[int]


class Edge(AIGenerated, Base):
    __tablename__ = "edges"

    id: Mapped[int] = mapped_column(primary_key=True)
    source_symbol_id: Mapped[int] = mapped_column(
        ForeignKey("symbols.id", ondelete="CASCADE"), index=True
    )
    # Empty while the reference is unresolved; target_name is always kept.
    target_symbol_id: Mapped[int | None] = mapped_column(
        ForeignKey("symbols.id", ondelete="SET NULL"), index=True
    )
    target_name: Mapped[str] = mapped_column(String(255))
    kind: Mapped[str] = mapped_column(String(30))  # calls, performs, includes, reads, writes
    line: Mapped[int]


class Finding(AIGenerated, Base):
    __tablename__ = "findings"

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    symbol_id: Mapped[int | None] = mapped_column(
        ForeignKey("symbols.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(30))  # complexity, summary, step
    rating: Mapped[str | None] = mapped_column(String(20))  # low, medium, high
    text: Mapped[str] = mapped_column(Text)
    citations: Mapped[list[dict[str, Any]]] = mapped_column(JSON)


class BusinessRule(AIGenerated, Base):
    __tablename__ = "business_rules"

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    symbol_id: Mapped[int | None] = mapped_column(
        ForeignKey("symbols.id", ondelete="SET NULL"), index=True
    )
    text: Mapped[str] = mapped_column(Text)
    citations: Mapped[list[dict[str, Any]]] = mapped_column(JSON)
    # pending, approved, rejected
    review_status: Mapped[str] = mapped_column(String(20), default="pending")
    reviewer_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
