import logging
from collections import Counter, defaultdict
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.ai.analysis import check_allowed
from app.ai.provider import AIProvider
from app.ai.understanding import PROMPT_VERSION
from app.ai.understanding_job import ANALYZE_FIRST
from app.errors import AppError, ConflictError, NotFoundError
from app.models import (
    AIUnderstanding,
    BusinessRule,
    Finding,
    Job,
    Question,
    SourceFile,
    Symbol,
)
from app.models.base import utc_now
from app.schemas.analysis import Citation
from app.schemas.job import JobRead
from app.schemas.understanding import (
    ProgramDetail,
    ProgramRead,
    QuestionList,
    QuestionRead,
    ReviewStatus,
    RuleRead,
    Statement,
    UnderstandingSummary,
)
from app.services import jobs
from app.services.projects import get_project

logger = logging.getLogger(__name__)


def start_understanding(session: Session, provider: AIProvider, project_id: int) -> Job:
    _check_ready(session, provider, project_id)
    job = Job(project_id=project_id, type=jobs.UNDERSTANDING)
    session.add(job)
    _commit(session, project_id)
    logger.info("Project %s: understanding queued as job %s", project_id, job.id)
    return job


def ask_question(
    session: Session, provider: AIProvider, project_id: int, text: str
) -> QuestionRead:
    _check_ready(session, provider, project_id)
    job = Job(project_id=project_id, type=jobs.QUESTION)
    session.add(job)
    try:
        session.flush()
    except IntegrityError as error:
        raise _busy(session, project_id) from error
    question = Question(project_id=project_id, job_id=job.id, text=text)
    session.add(question)
    _commit(session, project_id)
    # The text is not logged: it can hold business information.
    logger.info("Project %s: question queued as job %s", project_id, job.id)
    return _question(question, job, {})


def list_questions(session: Session, project_id: int, limit: int, offset: int) -> QuestionList:
    get_project(session, project_id)
    rows = session.execute(
        select(Question, Job)
        .join(Job, Question.job_id == Job.id)
        .where(Question.project_id == project_id)
        .order_by(Question.id.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    files = _files(session, project_id)
    total = select(func.count()).select_from(Question).where(Question.project_id == project_id)
    return QuestionList(
        total=session.scalar(total) or 0,
        items=[_question(question, job, files) for question, job in rows],
    )


def summarize(session: Session, provider: AIProvider, project_id: int) -> UnderstandingSummary:
    get_project(session, project_id)
    used = session.scalars(
        select(AIUnderstanding).where(
            AIUnderstanding.project_id == project_id,
            AIUnderstanding.model == provider.model,
            AIUnderstanding.prompt_version == PROMPT_VERSION,
        )
    ).all()
    costs = [row.cost_usd for row in used]
    outdated = select(func.count()).where(
        BusinessRule.project_id == project_id,
        BusinessRule.symbol_id.is_(None),
        BusinessRule.review_status != "pending",
    )
    return UnderstandingSummary(
        model=provider.model,
        external=provider.is_external,
        programs=_programs(session, project_id),
        outdated_reviews=session.scalar(outdated) or 0,
        rejected_items=sum(row.rejected_items for row in used),
        failed_parts=sum(row.failed_parts for row in used),
        input_tokens=sum(row.input_tokens for row in used),
        output_tokens=sum(row.output_tokens for row in used),
        cost_usd=None if None in costs else sum(cost or 0 for cost in costs),
        seconds=sum(row.seconds for row in used),
    )


def describe_program(session: Session, project_id: int, symbol_id: int) -> ProgramDetail:
    get_project(session, project_id)
    programs = _programs(session, project_id, symbol_id)
    if not programs:
        raise NotFoundError("Program not found.")
    files = _files(session, project_id)
    steps = session.scalars(
        select(Finding)
        .where(Finding.symbol_id == symbol_id, Finding.kind == "step")
        .order_by(Finding.id)
    )
    rules = session.scalars(
        select(BusinessRule).where(BusinessRule.symbol_id == symbol_id).order_by(BusinessRule.id)
    )
    return ProgramDetail(
        **programs[0].model_dump(),
        steps=[Statement(text=s.text, citations=_citations(s.citations, files)) for s in steps],
        rules=[_rule(rule, files) for rule in rules],
    )


def review_rule(session: Session, project_id: int, rule_id: int, status: ReviewStatus) -> RuleRead:
    rule = session.scalar(
        select(BusinessRule).where(
            BusinessRule.id == rule_id,
            BusinessRule.project_id == project_id,
            BusinessRule.symbol_id.is_not(None),
        )
    )
    if rule is None:
        raise NotFoundError("Rule not found. The analysis may have changed; reload the page.")
    rule.review_status = status
    rule.reviewed_at = None if status == "pending" else utc_now()
    session.commit()
    logger.info("Project %s: rule %s set to %s", project_id, rule_id, status)
    return _rule(rule, _files(session, project_id))


def _check_ready(session: Session, provider: AIProvider, project_id: int) -> None:
    check_allowed(get_project(session, project_id), provider)
    if not _programs(session, project_id):
        raise AppError(ANALYZE_FIRST)


def _commit(session: Session, project_id: int) -> None:
    try:
        session.commit()
    except IntegrityError as error:
        raise _busy(session, project_id) from error


def _busy(session: Session, project_id: int) -> ConflictError:
    session.rollback()
    get_project(session, project_id)  # it can have been deleted in the meantime
    return ConflictError("Another job is already active for this project.")


def _programs(session: Session, project_id: int, symbol_id: int | None = None) -> list[ProgramRead]:
    query = (
        select(Symbol, SourceFile.path)
        .join(SourceFile, Symbol.source_file_id == SourceFile.id)
        .where(SourceFile.project_id == project_id, Symbol.kind == "program")
        .order_by(Symbol.name, Symbol.id)
    )
    if symbol_id is not None:
        query = query.where(Symbol.id == symbol_id)
    summaries = {
        finding.symbol_id: finding.text
        for finding in session.scalars(
            select(Finding).where(Finding.project_id == project_id, Finding.kind == "summary")
        )
    }
    counts: dict[int, Counter[str]] = defaultdict(Counter)
    for owner, status, count in session.execute(
        select(BusinessRule.symbol_id, BusinessRule.review_status, func.count())
        .where(BusinessRule.project_id == project_id, BusinessRule.symbol_id.is_not(None))
        .group_by(BusinessRule.symbol_id, BusinessRule.review_status)
    ):
        counts[owner or 0][status] = count
    return [
        ProgramRead(
            id=symbol.id,
            name=symbol.name,
            citation=Citation(file_id=symbol.source_file_id, path=path, line=symbol.start_line),
            summary=summaries.get(symbol.id),
            pending=counts[symbol.id]["pending"],
            approved=counts[symbol.id]["approved"],
            rejected=counts[symbol.id]["rejected"],
        )
        for symbol, path in session.execute(query)
    ]


def _files(session: Session, project_id: int) -> dict[tuple[str, str], int]:
    """File ids by path and content. A citation of changed code finds no file."""
    rows = session.execute(
        select(SourceFile.path, SourceFile.sha256, SourceFile.id).where(
            SourceFile.project_id == project_id
        )
    )
    return {(path, digest): file_id for path, digest, file_id in rows}


def _citations(stored: list[dict[str, Any]], files: dict[tuple[str, str], int]) -> list[Citation]:
    return [
        Citation(file_id=files[key], path=item["path"], line=item["line"])
        for item in stored
        if (key := (item["path"], item["sha256"])) in files
    ]


def _rule(rule: BusinessRule, files: dict[tuple[str, str], int]) -> RuleRead:
    return RuleRead.model_validate(
        {
            "id": rule.id,
            "text": rule.text,
            "citations": _citations(rule.citations, files),
            "status": rule.review_status,
            "reviewed_at": rule.reviewed_at,
        }
    )


def _question(question: Question, job: Job, files: dict[tuple[str, str], int]) -> QuestionRead:
    citations = _citations(question.citations, files)
    outdated = len(citations) < len(question.citations)
    return QuestionRead.model_validate(
        {
            "id": question.id,
            "text": question.text,
            "status": question.status,
            "answer": question.answer,
            "citations": [] if outdated else citations,
            "outdated": outdated,
            "created_at": question.created_at,
            "job": JobRead.model_validate(job),
        }
    )
