"""The analysis job: extract facts from every COBOL file and store them as symbols and edges."""

import logging
from collections import defaultdict
from collections.abc import Callable
from pathlib import PurePosixPath
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session, sessionmaker

from app.ai.extraction import PROMPT_VERSION, SYMBOL_KINDS, Complexity, Item, extract
from app.ai.provider import AIError, AIProvider
from app.errors import AppError
from app.ingestion.languages import COBOL_LANGUAGES, Language
from app.ingestion.source import read_lines
from app.ingestion.storage import Storage
from app.models import AIExtraction, Edge, Finding, Job, Project, SourceFile, Symbol
from app.services import jobs

logger = logging.getLogger(__name__)

LOCAL_ONLY = (
    "This project is local only, and the configured AI service is external. "
    "Use a local model, or turn off local only for this project."
)


def run_analysis(
    sessions: sessionmaker[Session],
    storage: Storage,
    provider: AIProvider,
    chunk_lines: int,
    job: Job,
    after_save: Callable[[Session, Project], None] = lambda _session, _project: None,
) -> None:
    with sessions() as session:
        project = session.get_one(Project, job.project_id)
        files = cobol_files(session, project.id)
        check_allowed(project, provider)
    if project.source_dir is None or not files:
        raise AppError("Upload COBOL source code first.")

    heartbeat = jobs.Heartbeat(sessions, job)
    total = sum(file.line_count for file in files) or 1
    finished = 0
    extractions: dict[str, AIExtraction] = {}
    for file in files:
        cached = extractions.get(file.sha256) or _load_cached(sessions, provider, file)
        if cached is None:
            path = storage.source_file(project.id, project.source_dir, file.path)
            before = finished
            # Each file is stored when it is ready, so a retry continues from here.
            with jobs.keep_alive(sessions, job):
                result = extract(
                    provider,
                    read_lines(path),
                    chunk_lines,
                    lambda lines, before=before: heartbeat(  # type: ignore[misc]
                        (before + lines) * 100 // total
                    ),
                )
            cached = _store(sessions, provider, file, result.values())
            logger.info(
                "Job %s: %s, %s items, %s rejected, %s failed parts, %s s",
                job.id,
                ascii(file.path),
                len(result.items),
                result.rejected_items,
                result.failed_chunks,
                result.seconds,
            )
        extractions[file.sha256] = cached
        finished += file.line_count
        heartbeat(finished * 100 // total)

    if all(row.failed_chunks and not row.items for row in extractions.values()):
        raise AIError("The AI gave no usable answer for any file. Try a stronger model.")
    with sessions.begin() as session:
        jobs.finish(session, job, jobs.SUCCEEDED)
        save_graph(session, project.id, files, extractions)
        session.flush()
        after_save(session, project)


def check_allowed(project: Project, provider: AIProvider) -> None:
    if project.local_only and provider.is_external:
        raise AppError(LOCAL_ONLY)


def cobol_files(session: Session, project_id: int) -> list[SourceFile]:
    return list(
        session.scalars(
            select(SourceFile)
            .where(SourceFile.project_id == project_id, SourceFile.language.in_(COBOL_LANGUAGES))
            .order_by(SourceFile.path)
        )
    )


def _load_cached(
    sessions: sessionmaker[Session], provider: AIProvider, file: SourceFile
) -> AIExtraction | None:
    with sessions() as session:
        return session.scalar(
            select(AIExtraction).where(
                AIExtraction.project_id == file.project_id,
                AIExtraction.sha256 == file.sha256,
                AIExtraction.model == provider.model,
                AIExtraction.prompt_version == PROMPT_VERSION,
                AIExtraction.failed_chunks == 0,
            )
        )


def _store(
    sessions: sessionmaker[Session],
    provider: AIProvider,
    file: SourceFile,
    values: dict[str, Any],
) -> AIExtraction:
    key = {
        "project_id": file.project_id,
        "sha256": file.sha256,
        "model": provider.model,
        "prompt_version": PROMPT_VERSION,
    }
    row = AIExtraction(**key, **values)
    with sessions.begin() as session:
        # An incomplete earlier answer is replaced.
        session.execute(delete(AIExtraction).filter_by(**key))
        session.add(row)
    return row


def save_graph(
    session: Session,
    project_id: int,
    files: list[SourceFile],
    extractions: dict[str, AIExtraction],
) -> None:
    """Replace the project's symbols. Edges and complexity findings go with them."""
    file_ids = select(SourceFile.id).where(SourceFile.project_id == project_id)
    session.execute(delete(Symbol).where(Symbol.source_file_id.in_(file_ids)))

    references: list[tuple[Symbol, Item, AIExtraction]] = []
    by_name: dict[tuple[str, str], list[Symbol]] = defaultdict(list)
    paragraphs: dict[tuple[int, str], list[Symbol]] = defaultdict(list)
    for file in files:
        row = extractions[file.sha256]
        items = [Item.model_validate(item) for item in row.items]
        symbols = _symbols(file, row, items)
        session.add_all(symbols)
        for symbol in symbols:
            if symbol.kind == "paragraph":
                paragraphs[(file.id, symbol.name)].append(symbol)
            else:
                by_name[(symbol.kind, symbol.name)].append(symbol)
        for item in items:
            if item.kind in SYMBOL_KINDS:
                continue
            # The innermost symbol: the last one that starts before the reference.
            owner = max(
                (s for s in symbols if s.start_line <= item.line <= s.end_line),
                key=lambda s: s.start_line,
                default=None,
            )
            if owner is None:
                logger.warning("%s line %s: no program found", ascii(file.path), item.line)
                continue
            references.append((owner, item, row))
        programs = [symbol for symbol in symbols if symbol.kind == "program"]
        session.flush()
        if row.complexity and programs:
            rating = Complexity.model_validate(row.complexity)
            session.add(
                Finding(
                    project_id=project_id,
                    symbol_id=programs[0].id,
                    kind="complexity",
                    rating=rating.rating,
                    text=rating.reason,
                    citations=[
                        {"path": file.path, "start_line": 1, "end_line": programs[0].end_line}
                    ],
                    model=row.model,
                    prompt_version=row.prompt_version,
                )
            )

    for owner, item, row in references:
        if item.kind == "performs":
            targets = paragraphs[(owner.source_file_id, item.name)]
        elif item.kind == "calls":
            targets = by_name[("program", item.name)]
        elif item.kind == "includes":
            targets = by_name[("copybook", item.name)]
        else:
            targets = []  # files and tables have no symbol
        session.add(
            Edge(
                source_symbol_id=owner.id,
                # Two programs with the same name are ambiguous, so the link stays open.
                target_symbol_id=targets[0].id if len(targets) == 1 else None,
                target_name=item.name,
                kind=item.kind,
                line=item.line,
                model=row.model,
                prompt_version=row.prompt_version,
            )
        )


def _symbols(file: SourceFile, row: AIExtraction, items: list[Item]) -> list[Symbol]:
    def symbol(kind: str, name: str, start: int, end: int) -> Symbol:
        return Symbol(
            source_file_id=file.id,
            kind=kind,
            name=name,
            start_line=start,
            end_line=end,
            model=row.model,
            prompt_version=row.prompt_version,
        )

    last = max(file.line_count, 1)
    if file.language == Language.COPYBOOK:
        # A copybook is known by its file name.
        return [symbol("copybook", PurePosixPath(file.path).stem.upper(), 1, last)]
    programs = [item for item in items if item.kind == "program"]
    paragraphs = [item for item in items if item.kind == "paragraph"]
    result = []
    for position, item in enumerate(programs):
        end = programs[position + 1].line - 1 if position + 1 < len(programs) else last
        result.append(symbol("program", item.name, 1 if position == 0 else item.line, end))
    starts = [item.line for item in programs + paragraphs]
    for item in paragraphs:
        end = min((line - 1 for line in starts if line > item.line), default=last)
        result.append(symbol("paragraph", item.name, item.line, end))
    return result
