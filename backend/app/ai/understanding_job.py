"""The jobs that explain programs, find business rules and answer questions."""

import logging
from collections.abc import Callable
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session, sessionmaker

from app.ai.analysis import check_allowed
from app.ai.context import Codebase, load_codebase, program_contexts, question_context
from app.ai.provider import AIError, AIProvider, UnusableAnswerError
from app.ai.understanding import (
    ANSWER_VERSION,
    PROMPT_VERSION,
    Proven,
    ask,
    context_hash,
    understand,
)
from app.config import Settings
from app.errors import AppError
from app.ingestion.storage import Storage
from app.models import AIUnderstanding, BusinessRule, Finding, Job, Project, Question
from app.services import jobs

logger = logging.getLogger(__name__)

ANALYZE_FIRST = "Analyze the source code first."


def run_understanding(
    sessions: sessionmaker[Session],
    storage: Storage,
    provider: AIProvider,
    settings: Settings,
    job: Job,
) -> None:
    codebase = _load(sessions, storage, provider, job)
    heartbeat = jobs.Heartbeat(sessions, job)
    work = [
        (program, program_contexts(program, settings.llm_chunk_lines, settings.llm_context_chars))
        for program in codebase.programs
    ]
    total = sum(len(contexts) for _, contexts in work) or 1
    finished = 0
    results: dict[int, AIUnderstanding] = {}
    for program, contexts in work:
        key = _key(job.project_id, context_hash(program, contexts), provider)
        with sessions() as session:
            row = _load_cached(session, key)
        if row is None:
            # Each program is stored when it is ready, so a retry continues from here.
            with jobs.keep_alive(sessions, job):
                result = understand(
                    provider, program, contexts, _progress(heartbeat, finished, total)
                )
            row = AIUnderstanding(**key, **result.values())
            with sessions.begin() as session:
                # An incomplete earlier answer is replaced.
                session.execute(delete(AIUnderstanding).filter_by(**key))
                session.add(row)
            logger.info(
                "Job %s: %s, %s rules, %s rejected, %s failed parts, %s s",
                job.id,
                ascii(program.symbol.name),
                len(result.rules),
                result.rejected_items,
                result.failed_parts,
                result.seconds,
            )
        results[program.symbol.id] = row
        finished += len(contexts)
        heartbeat(finished * 100 // total)

    if all(row.failed_parts and not row.content["steps"] for row in results.values()):
        raise AIError("The AI gave no usable answer for any program. Try a stronger model.")
    with sessions.begin() as session:
        jobs.finish(session, job, jobs.SUCCEEDED)
        save_understanding(session, job.project_id, results)


def restore_understanding(
    session: Session, storage: Storage, provider: AIProvider, settings: Settings, project: Project
) -> None:
    """After a new analysis, show earlier results again for programs that did not change."""
    codebase = load_codebase(session, storage, project, provider)
    results = {}
    for program in codebase.programs:
        contexts = program_contexts(program, settings.llm_chunk_lines, settings.llm_context_chars)
        key = _key(project.id, context_hash(program, contexts), provider)
        row = _load_cached(session, key)
        if row is not None:
            results[program.symbol.id] = row
    save_understanding(session, project.id, results)


def run_question(
    sessions: sessionmaker[Session],
    storage: Storage,
    provider: AIProvider,
    settings: Settings,
    job: Job,
) -> None:
    codebase = _load(sessions, storage, provider, job)
    with sessions() as session:
        question = session.scalars(select(Question).where(Question.job_id == job.id)).one()
    context = question_context(codebase, question.text, settings.llm_context_chars)
    try:
        with jobs.keep_alive(sessions, job):
            answer = ask(provider, context, question.text)
    except UnusableAnswerError as error:
        raise AIError("The AI gave no usable answer. Retry, or ask in other words.") from error
    with sessions.begin() as session:
        jobs.finish(session, job, jobs.SUCCEEDED)
        stored = session.get_one(Question, question.id)
        stored.status = answer.status
        stored.answer = answer.text
        stored.citations = answer.citations
        stored.model = provider.model
        stored.prompt_version = ANSWER_VERSION


def save_understanding(
    session: Session, project_id: int, results: dict[int, AIUnderstanding]
) -> None:
    """Replace the explanations. Rules that did not change keep their review."""
    session.execute(
        delete(Finding).where(
            Finding.project_id == project_id, Finding.kind.in_(["summary", "step"])
        )
    )
    earlier: dict[tuple[Any, ...], BusinessRule] = {}
    for rule in session.scalars(
        select(BusinessRule).where(BusinessRule.project_id == project_id).order_by(BusinessRule.id)
    ):
        key = _rule_key(rule.text, rule.citations)
        # Of equal rules, a reviewed one is the one to keep.
        if key not in earlier or earlier[key].review_status == "pending":
            earlier[key] = rule
        rule.symbol_id = None

    for symbol_id, row in results.items():
        ai = {"model": row.model, "prompt_version": row.prompt_version}
        steps = [Proven(**step) for step in row.content["steps"]]
        rules = [Proven(**rule) for rule in row.content["rules"]]
        findings = [("step", step.text, step.citations) for step in steps]
        if row.content["summary"]:
            # The summary is made from the checked statements, so their lines prove it.
            lines = {(c["path"], c["line"]): c for s in [*steps, *rules] for c in s.citations}
            citations = [lines[place] for place in sorted(lines)]
            findings.insert(0, ("summary", row.content["summary"], citations))
        session.add_all(
            Finding(
                project_id=project_id,
                symbol_id=symbol_id,
                kind=kind,
                text=text,
                citations=citations,
                **ai,
            )
            for kind, text, citations in findings
        )
        for item in rules:
            known = earlier.pop(_rule_key(item.text, item.citations), None)
            if known is None:
                known = BusinessRule(project_id=project_id, text=item.text, **ai)
                session.add(known)
            known.symbol_id = symbol_id
            known.citations = item.citations
    session.flush()
    # Reviewed rules stay, without a program, so that a person's decision is never lost.
    session.execute(
        delete(BusinessRule).where(
            BusinessRule.project_id == project_id,
            BusinessRule.symbol_id.is_(None),
            BusinessRule.review_status == "pending",
        )
    )


def _rule_key(text: str, citations: list[dict[str, Any]]) -> tuple[Any, ...]:
    """The same words about the same code. Line numbers may move."""
    return (text, *sorted((c["path"], c["code"]) for c in citations))


def _load(
    sessions: sessionmaker[Session], storage: Storage, provider: AIProvider, job: Job
) -> Codebase:
    with sessions() as session:
        project = session.get_one(Project, job.project_id)
        # Checked again here, because the setting can change while a job waits.
        check_allowed(project, provider)
        codebase = load_codebase(session, storage, project, provider)
    if not codebase.programs:
        raise AppError(ANALYZE_FIRST)
    return codebase


def _key(project_id: int, digest: str, provider: AIProvider) -> dict[str, Any]:
    return {
        "project_id": project_id,
        "context_hash": digest,
        "model": provider.model,
        "prompt_version": PROMPT_VERSION,
    }


def _load_cached(session: Session, key: dict[str, Any]) -> AIUnderstanding | None:
    return session.scalar(
        select(AIUnderstanding).filter_by(**key).where(AIUnderstanding.failed_parts == 0)
    )


def _progress(heartbeat: jobs.Heartbeat, finished: int, total: int) -> Callable[[int], None]:
    return lambda part: heartbeat((finished + part) * 100 // total)
