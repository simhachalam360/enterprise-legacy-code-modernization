"""Measures explanations, business rules and answers against the hand-checked samples.

Run in the backend folder:
    python -m evals.understanding [payroll|orders|claims] [rules|questions|calculations] [--fresh]
"payroll" and "orders" were used while the prompts were written. "claims" is the independent test.

AI answers are kept in data/eval-cache, so a stopped run continues; --fresh asks again.
A reader decides whether a rule is right, wrong, or true but technical: see reviewed_rules.json.
"""

import hashlib
import json
import re
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.ai.analysis import cobol_files, save_graph
from app.ai.context import Codebase, Note, load_codebase, program_contexts, question_context
from app.ai.factory import build_provider
from app.ai.provider import AIProvider, Answer, Message, UnusableAnswerError
from app.ai.understanding import ask, understand
from app.config import PROJECT_ROOT, get_settings
from app.database import build_engine
from app.ingestion.languages import Language
from app.ingestion.source import read_lines
from app.ingestion.storage import Storage
from app.models import AIExtraction, Base, Project, SourceFile

HERE = Path(__file__).parent
SYSTEMS = ("payroll", "orders", "claims")
PARTS = ("rules", "questions", "calculations")
MIN_ANSWERED = 0.80
MIN_CALCULATED = 0.80
MIN_RULES_FOUND = 0.80
MAX_RULES_WRONG = 0.10


class CachingProvider:
    def __init__(self, provider: AIProvider, folder: Path, fresh: bool) -> None:
        self._provider = provider
        self._folder = folder
        self._fresh = fresh
        self.model = provider.model
        self.is_external = provider.is_external
        folder.mkdir(parents=True, exist_ok=True)

    def generate(self, system: str, messages: list[Message], schema: dict[str, Any]) -> Answer:
        request = json.dumps([self.model, system, [vars(m) for m in messages], schema])
        path = self._folder / f"{hashlib.sha256(request.encode()).hexdigest()}.json"
        if path.exists() and not self._fresh:
            return Answer(**json.loads(path.read_text("utf-8")))
        answer = self._provider.generate(system, messages, schema)
        path.write_text(json.dumps(vars(answer)), "utf-8")
        return answer


def main(arguments: list[str]) -> int:
    settings = get_settings()
    provider = CachingProvider(
        build_provider(settings), PROJECT_ROOT / "data" / "eval-cache", "--fresh" in arguments
    )
    expected = json.loads((HERE / "understanding.json").read_text("utf-8"))
    verdicts = json.loads((HERE / "reviewed_rules.json").read_text("utf-8"))
    systems = [name for name in SYSTEMS if name in arguments] or list(SYSTEMS)
    parts = [name for name in PARTS if name in arguments] or list(PARTS)
    print(f"Model: {provider.model}", flush=True)
    totals: Counter[str] = Counter()
    for system in systems:
        codebase = build_codebase(system, provider)
        if "rules" in parts:
            wanted = [rule for rule in expected["rules"] if rule["path"].startswith(system)]
            totals += measure_rules(
                provider,
                codebase,
                wanted,
                verdicts,
                settings.llm_chunk_lines,
                settings.llm_context_chars,
            )
        if "questions" in parts or "calculations" in parts:
            # As in the application, the answers can use the explanations and rules.
            add_notes(provider, codebase, settings.llm_chunk_lines, settings.llm_context_chars)
        for part in ("questions", "calculations"):
            if part in parts:
                asked = [item for item in expected[part] if item["system"] == system]
                right = measure_questions(provider, codebase, asked, settings.llm_context_chars)
                totals += Counter({part: right, f"{part} asked": len(asked)})

    print(f"\nTotal for {' and '.join(systems)}")
    print_rules(totals)
    for part in ("questions", "calculations"):
        print(f"{part.capitalize()} right {totals[part]}/{totals[f'{part} asked']}")
    passed = (
        totals["found"] >= MIN_RULES_FOUND * totals["wanted"]
        and totals["wrong"] <= MAX_RULES_WRONG * totals["rules"]
        and not totals["not reviewed"]
        and totals["questions"] >= MIN_ANSWERED * totals["questions asked"]
        and totals["calculations"] >= MIN_CALCULATED * totals["calculations asked"]
    )
    print("Target reached" if passed else "Target NOT reached")
    return 0 if passed else 1


def build_codebase(system: str, provider: AIProvider) -> Codebase:
    """The sample with its hand-checked symbols, so that only the understanding is measured."""
    items = json.loads((HERE / "expected.json").read_text("utf-8"))
    engine = build_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    ai = {"model": "hand-checked", "prompt_version": "1"}
    with tempfile.TemporaryDirectory() as folder, Session(engine) as session:
        storage = Storage(Path(folder))
        project = Project(name=system, source_dir="source")
        session.add(project)
        session.flush()
        extractions = {}
        for path, entries in items.items():
            if not path.startswith(system):
                continue
            source = PROJECT_ROOT / "samples" / path
            target = storage.source_file(project.id, "source", path)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(source.read_bytes())
            digest = hashlib.sha256(source.read_bytes()).hexdigest()
            session.add(
                SourceFile(
                    project_id=project.id,
                    path=path,
                    language=Language.COPYBOOK if path.endswith(".cpy") else Language.COBOL,
                    sha256=digest,
                    size_bytes=source.stat().st_size,
                    line_count=len(read_lines(source)),
                )
            )
            extractions[digest] = AIExtraction(
                items=[{"line": n, "kind": kind, "name": name} for n, kind, name in entries], **ai
            )
        session.flush()
        save_graph(session, project.id, cobol_files(session, project.id), extractions)
        session.flush()
        codebase = load_codebase(session, storage, project, provider)
        session.expunge_all()
    engine.dispose()
    return codebase


def measure_rules(
    provider: AIProvider,
    codebase: Codebase,
    wanted: list[dict[str, Any]],
    verdicts: dict[str, str],
    chunk_lines: int,
    max_chars: int,
) -> Counter[str]:
    found: set[str] = set()
    totals = Counter({"wanted": len(wanted)})
    for program in codebase.programs:
        result = understand(provider, program, program_contexts(program, chunk_lines, max_chars))
        print(
            f"\n{program.symbol.name}: {result.rejected_items} rejected, {result.failed_parts} "
            f"failed parts, {result.seconds} s, {result.input_tokens}+{result.output_tokens} tokens"
        )
        print(f"  summary: {result.summary}")
        for step in result.steps:
            print(f"  step {_places(step.citations)}: {step.text}")
        for rule in result.rules:
            verdict = verdicts.get(f"{program.symbol.name}: {rule.text}", "not reviewed")
            totals += Counter({"rules": 1, verdict: 1})
            matches = [
                want["id"]
                for want in wanted
                if any(
                    c["path"] == want["path"] and c["line"] in want["lines"] for c in rule.citations
                )
                and _contains(rule.text, want["terms"])
            ]
            # Only a rule that a reader judged as right counts as found.
            found |= set(matches) if verdict == "right" else set()
            print(f"  rule {_places(rule.citations)} {matches} {verdict}: {rule.text}")
        sys.stdout.flush()
    for want in wanted:
        if want["id"] not in found:
            print(f"  not found: {want['id']} {want['rule']}")
    totals["found"] = len(found)
    print()
    print_rules(totals)
    return totals


def print_rules(totals: Counter[str]) -> None:
    print(
        f"Rules found {totals['found']}/{totals['wanted']}; of {totals['rules']} given: "
        f"{totals['wrong']} wrong, {totals['technical']} technical, "
        f"{totals['not reviewed']} not reviewed",
        flush=True,
    )


def add_notes(provider: AIProvider, codebase: Codebase, chunk_lines: int, max_chars: int) -> None:
    results = [
        understand(provider, program, program_contexts(program, chunk_lines, max_chars))
        for program in codebase.programs
    ]
    codebase.notes = [
        Note(item.text, frozenset((c["path"], c["line"]) for c in item.citations))
        for kind in ("rules", "steps")
        for result in results
        for item in getattr(result, kind)
    ]


def measure_questions(
    provider: AIProvider, codebase: Codebase, asked: list[dict[str, Any]], max_chars: int
) -> int:
    right = 0
    for item in asked:
        started = time.monotonic()
        context = question_context(codebase, item["question"], max_chars)
        try:
            answer = ask(provider, context, item["question"])
            status, text, citations = answer.status, answer.text, answer.citations
        except UnusableAnswerError as error:
            status, text, citations = "failed", str(error), []
        if item.get("not_found"):
            correct = status in ("not_found", "unproven")
        else:
            correct = (
                status == "answered"
                # The steps of a calculation do not count, only the answer.
                and _contains((text or "").split(" Steps: ")[0], item["terms"])
                and any(
                    first <= c["line"] <= last
                    for c in citations
                    for path, (first, last) in item["cite"].items()
                    if c["path"] == path
                )
            )
        right += correct
        print(
            f"{'ok   ' if correct else 'WRONG'} {item['id']} {item['question']}\n"
            f"      {status}: {text} [{_places(citations)}] {time.monotonic() - started:.0f} s",
            flush=True,
        )
    print(f"\nRight {right}/{len(asked)}")
    return right


def _contains(text: str, terms: list[str]) -> bool:
    return all(re.search(term, text, re.IGNORECASE) for term in terms)


def _places(citations: list[dict[str, Any]]) -> str:
    return ", ".join(f"{Path(c['path']).name}:{c['line']}" for c in citations)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
