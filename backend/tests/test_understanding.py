"""Explanations, rules, review and questions, with an AI stand-in that quotes real lines."""

import io
import json
import re
import zipfile
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, sessionmaker

from app import worker
from app.ai.context import (
    Codebase,
    Context,
    Line,
    load_codebase,
    program_contexts,
    question_context,
    render,
)
from app.ai.context import CodeFile as File
from app.ai.provider import AIError, Answer, Message
from app.ai.understanding import Evidence, ask, check_evidence
from app.api import analysis as analysis_api
from app.api import understanding as understanding_api
from app.config import PROJECT_ROOT, Settings
from app.ingestion.storage import Storage
from app.models import AIUnderstanding, BusinessRule, Finding, Project, Question

SAMPLE = PROJECT_ROOT / "samples" / "orders"
EXPECTED = json.loads((Path(__file__).parents[1] / "evals" / "expected.json").read_text("utf-8"))


def reply(**values: Any) -> Answer:
    return Answer(json.dumps(values), 10, 5, 0.0)


class QuotingProvider:
    """Turns every COMPUTE into a rule, and adds one statement with an invented quote."""

    def __init__(self) -> None:
        self.model = "quoting"
        self.is_external = False
        self.calls = 0
        self.fail_on = ""
        self.seen: list[str] = []

    def generate(self, system: str, messages: list[Message], schema: dict[str, Any]) -> Answer:
        self.calls += 1
        fields = schema["properties"]
        self.seen.append(messages[-1].content)
        if "rating" in fields:
            return reply(rating="low", reason="Small.")
        if "items" in fields:
            return self._extract("\n".join(m.content for m in messages[4:]))
        if "summary" in fields:
            return reply(summary="Does the work.")
        if "found" in fields:
            return self._answer(
                next(m.content for m in reversed(messages) if "Question:" in m.content)
            )
        source = messages[4].content
        if self.fail_on and self.fail_on in source:
            raise AIError("Cannot reach Ollama. Check that it is running.")
        statements = [
            {"text": f"Calculates {code}", "evidence": [{"line": 1, "code": code}]}
            for code in re.findall(r"^\d+: +(COMPUTE .*)$", source, re.MULTILINE)
        ]
        invented = {"text": "Pays a bonus.", "evidence": [{"line": 1, "code": "ADD BONUS TO PAY"}]}
        return reply(statements=[*statements, invented])

    def _extract(self, text: str) -> Answer:
        for path, entries in EXPECTED.items():
            lines = (PROJECT_ROOT / "samples" / path).read_text("utf-8").split("\n")
            if path.startswith("orders") and f"1: {lines[0]}\n2: {lines[1]}" in text:
                return reply(items=[{"line": n, "kind": k, "name": m} for n, k, m in entries])
        return reply(items=[])

    def _answer(self, text: str) -> Answer:
        if "discount" in text.rsplit("Question:", 1)[1]:
            evidence = [{"line": 1, "code": "COMPUTE LK-AMOUNT ROUNDED = LK-AMOUNT * 0.95"}]
            return reply(evidence=evidence, found=True, answer="5%.")
        if "bonus" in text.rsplit("Question:", 1)[1]:
            evidence = [{"line": 1, "code": "ADD BONUS TO PAY"}]
            return reply(evidence=evidence, found=True, answer="A lot.")
        return reply(evidence=[], found=False, answer="")


@pytest.fixture
def provider(monkeypatch: pytest.MonkeyPatch) -> QuotingProvider:
    provider = QuotingProvider()
    for module in (worker, analysis_api, understanding_api):
        monkeypatch.setattr(module, "build_provider", lambda _settings: provider)
    return provider


class App:
    def __init__(
        self, client: TestClient, sessions: sessionmaker[Session], settings: Settings
    ) -> None:
        self.client, self.sessions, self.settings = client, sessions, settings
        self.id: int = client.post("/api/projects", json={"name": "Orders"}).json()["id"]
        self.url = f"/api/projects/{self.id}"

    def upload(self, change: dict[str, tuple[str, str]] | None = None) -> None:
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            for path in SAMPLE.rglob("*"):
                if path.is_file():
                    text = path.read_text("utf-8")
                    text = text.replace(*(change or {}).get(path.name, ("", "")))
                    archive.writestr(path.relative_to(SAMPLE).as_posix(), text)
        self.client.post(f"{self.url}/upload", files={"file": ("o.zip", buffer.getvalue())})
        assert self.work()

    def work(self) -> bool:
        return worker.run_next_job(self.sessions, self.settings)

    def run(self, kind: str) -> Any:
        response = self.client.post(f"{self.url}/{kind}")
        assert response.status_code == 202, response.text
        assert self.work()
        return self.client.get(f"/api/jobs/{response.json()['id']}").json()

    def programs(self) -> dict[str, Any]:
        summary = self.client.get(f"{self.url}/understanding").json()
        return {
            item["name"]: self.client.get(f"{self.url}/programs/{item['id']}").json()
            for item in summary["programs"]
        }

    def ask(self, text: str) -> Any:
        response = self.client.post(f"{self.url}/questions", json={"text": text})
        assert response.status_code == 202, response.text
        assert response.json()["status"] == "pending"
        assert self.work()
        return self.client.get(f"{self.url}/questions").json()["items"][0]


@pytest.fixture
def app(
    client: TestClient,
    sessions: sessionmaker[Session],
    settings: Settings,
    provider: QuotingProvider,
) -> App:
    app = App(client, sessions, settings)
    app.upload()
    assert app.run("analysis")["state"] == "succeeded"
    return app


def test_explains_programs_with_checked_citations(app: App) -> None:
    assert app.run("understanding")["state"] == "succeeded"
    programs = app.programs()
    assert set(programs) == {"ORDMAIN", "ORDPRICE", "DISCOUNT"}
    price = programs["ORDPRICE"]
    assert price["summary"] == "Does the work."
    assert [rule["text"] for rule in price["rules"]] == [
        "Calculates COMPUTE LK-AMOUNT = LK-QUANTITY * WS-PRICE"
    ]
    assert price["rules"][0]["status"] == "pending"
    # The stand-in always cites line 1; the quote decides.
    citation = price["rules"][0]["citations"][0]
    source = app.client.get(
        f"{app.url}/files/{citation['file_id']}/source",
        params={"start": citation["line"], "limit": 1},
    ).json()
    assert "COMPUTE LK-AMOUNT = LK-QUANTITY" in source["lines"][0]

    summary = app.client.get(f"{app.url}/understanding").json()
    assert summary["rejected_items"] > 0
    assert "bonus" not in json.dumps(programs).lower()


def test_review_survives_a_new_analysis_but_not_changed_code(app: App) -> None:
    app.run("understanding")
    rule = app.programs()["DISCOUNT"]["rules"][0]
    review = f"{app.url}/rules/{rule['id']}"
    assert app.client.patch(review, json={"status": "maybe"}).status_code == 422
    approved = app.client.patch(review, json={"status": "approved"}).json()
    assert approved["status"] == "approved" and approved["reviewed_at"]

    # A new analysis replaces all symbols; earlier results appear again without new AI work.
    app.run("analysis")
    kept = app.programs()["DISCOUNT"]
    assert (kept["approved"], kept["rules"][0]["id"]) == (1, rule["id"])
    assert kept["summary"]

    # Only the line numbers move.
    app.upload({"DISCOUNT.cbl": ("       DATA DIVISION.", "\n       DATA DIVISION.")})
    app.run("analysis")
    assert app.programs()["DISCOUNT"]["rules"] == []
    app.run("understanding")
    moved = app.programs()["DISCOUNT"]["rules"][0]
    assert moved["status"] == "approved"
    assert moved["citations"][0]["line"] == rule["citations"][0]["line"] + 1

    # The rule itself changes: the old decision is kept aside, the new rule needs a review.
    app.upload({"DISCOUNT.cbl": ("0.95", "0.90")})
    app.run("analysis")
    app.run("understanding")
    changed = app.programs()["DISCOUNT"]["rules"][0]
    assert "0.90" in changed["text"] and changed["status"] == "pending"
    assert app.client.get(f"{app.url}/understanding").json()["outdated_reviews"] == 1
    assert app.client.patch(review, json={"status": "rejected"}).status_code == 404


def test_a_retry_continues_and_unchanged_programs_are_not_asked_again(
    app: App, provider: QuotingProvider
) -> None:
    provider.fail_on = "PROGRAM-ID. ORDPRICE."
    job = app.run("understanding")
    assert (job["state"], "Ollama" in job["error"]) == ("failed", True)
    provider.fail_on = ""
    provider.calls = 0
    app.client.post(f"/api/jobs/{job['id']}/retry")
    assert app.work()
    only_missing = provider.calls
    assert 0 < only_missing <= 4  # steps, rules, overlooked lines and the summary
    app.run("understanding")
    assert provider.calls == only_missing


def test_questions(app: App) -> None:
    answer = app.ask("How large is the discount?")
    assert (answer["status"], answer["answer"]) == ("answered", "5%.")
    assert (answer["citations"][0]["path"], answer["citations"][0]["line"]) == (
        "src/DISCOUNT.cbl",
        14,
    )
    # An answer whose quotes do not exist is never shown.
    unproven = app.ask("Which bonus is paid?")
    assert (unproven["status"], unproven["answer"], unproven["citations"]) == ("unproven", None, [])
    assert app.ask("What is the weather?")["status"] == "not_found"
    assert app.client.post(f"{app.url}/questions", json={"text": " "}).status_code == 422

    app.upload({"DISCOUNT.cbl": ("0.95", "0.90")})
    old = app.client.get(f"{app.url}/questions").json()["items"][-1]
    assert (old["outdated"], old["citations"]) == (True, [])


def test_local_only_and_missing_analysis(app: App, provider: QuotingProvider) -> None:
    question = {"text": "How large is the discount?"}
    job_id = app.client.post(f"{app.url}/questions", json=question).json()["job"]["id"]
    assert app.client.post(f"{app.url}/understanding").status_code == 409
    assert app.client.post(f"{app.url}/questions", json=question).status_code == 409
    provider.calls = 0
    provider.is_external = True
    app.work()
    assert "local only" in app.client.get(f"/api/jobs/{job_id}").json()["error"]
    assert app.client.post(f"{app.url}/understanding").status_code == 400
    assert app.client.post(f"{app.url}/questions", json=question).status_code == 400
    assert provider.calls == 0

    provider.is_external = False
    empty = app.client.post("/api/projects", json={"name": "Empty"}).json()["id"]
    response = app.client.post(f"/api/projects/{empty}/understanding")
    assert "Analyze the source code first" in response.json()["detail"]
    assert app.client.get(f"/api/projects/{empty}/programs/1").status_code == 404


def test_deleting_the_project_deletes_everything(app: App) -> None:
    app.run("understanding")
    app.ask("How large is the discount?")
    assert app.client.delete(app.url).status_code == 204
    with app.sessions() as session:
        for model in (AIUnderstanding, BusinessRule, Finding, Question):
            assert session.scalar(select(func.count()).select_from(model)) == 0


def context(*lines: str) -> Context:
    file = File("A.cbl", "0" * 64, list(lines), list(lines))
    return render([Line(file, number) for number in range(1, len(lines) + 1)])


@pytest.mark.parametrize(
    ("quote", "cited", "found"),
    [
        ("IF A-SUM > 100", 2, [2]),
        ("if a-sum  >  100.", 9, [2]),  # case, spaces and line number do not matter
        ("2: IF A-SUM > 100", 2, [2]),
        ("COMPUTE A-SUM = B-SUM * 2 + C-SUM", 3, [3]),  # continues on the next line
        ("+ C-SUM", 3, [4]),
        ("MOVE 0 TO A-SUM", 7, [7]),  # equal lines: the nearest one
        ("MOVE 0 TO A-SUM", 5, [5]),
        ("IF A-SUM > 200", 2, []),  # invented number
        ("Pay everyone twice", 1, []),  # a comment proves nothing
        ("END-IF", 6, []),
        ("", 2, []),
    ],
)
def test_evidence_must_stand_in_the_source(quote: str, cited: int, found: list[int]) -> None:
    shown = context(
        "      * Pay everyone twice",
        "           IF A-SUM > 100",
        "               COMPUTE A-SUM = B-SUM * 2",
        "                   + C-SUM",
        "               MOVE 0 TO A-SUM",
        "           END-IF",
        "           MOVE 0 TO A-SUM.",
    )
    citations = check_evidence([Evidence(line=cited, code=quote)], shown)
    assert [citation["line"] for citation in citations] == found


def load(app: App, provider: QuotingProvider | None = None) -> Codebase:
    with app.sessions() as session:
        project = session.get_one(Project, app.id)
        storage = Storage(app.settings.storage_path)
        return load_codebase(session, storage, project, provider or QuotingProvider())


def test_program_context_holds_the_used_definitions(app: App) -> None:
    program = next(p for p in load(app).programs if p.symbol.name == "ORDMAIN")
    assert (program.uses, program.used_by) == (["CUSTCHK", "ORDPRICE", "WS-HANDLER"], [])
    assert [Path(file.path).name for file in program.copybooks] == [
        "ORDREC.cpy",
        "ORDCOMM.cpy",
        "ORDITEM.cpy",  # through ORDREC
    ]
    (whole,) = program_contexts(program, 60, 10_000)
    assert "OC-STATUS           PIC X(2)" in whole.text
    assert "ORD-QUANTITY " not in whole.text  # defined, but not used by this program
    parts = program_contexts(program, 20, 10_000)
    assert len(parts) > 1
    shown = [line.number for part in parts for line in part.lines if line.file is program.file]
    assert set(range(20, 60)) <= set(shown)  # no statement is lost
    for part in program_contexts(program, 60, 800):
        assert len(part.text) < 1000


@pytest.mark.parametrize(
    ("question", "path", "line"),
    [
        ("How large is the discount?", "src/DISCOUNT.cbl", 14),
        ("What happens when the customer check fails?", "src/ORDMAIN.cbl", 35),
        ("From which table does the price come?", "src/ORDPRICE.cbl", 15),
    ],
)
def test_question_context_finds_the_code_in_a_small_budget(
    app: App, question: str, path: str, line: int
) -> None:
    codebase = load(app)
    everything = question_context(codebase, question, 100_000)
    small = question_context(codebase, question, 2_500)
    assert len(small.text) < 2_800 < len(everything.text)
    assert (path, line) in {(item.file.path, item.number) for item in small.lines}


class FixedProvider:
    model = "fixed"
    is_external = False

    def __init__(self, *answers: str) -> None:
        self.answers = list(answers)
        self.asked = 0

    def generate(self, system: str, messages: list[Message], schema: dict[str, Any]) -> Answer:
        self.asked += 1
        evidence = [{"line": 1, "code": "CALL PRICING"}]
        return reply(evidence=evidence, found=True, answer=self.answers.pop(0))


def test_names_in_an_answer_must_stand_in_the_source() -> None:
    shown = context("       CALL PRICING", "       SELECT PRICE", "       FROM ITEM_PRICE")
    # The line of a name that is not cited yet is added.
    answer = ask(FixedProvider("From ITEM_PRICE."), shown, "Which table?")
    assert [citation["line"] for citation in answer.citations] == [1, 3]
    # An invented name gets one second chance.
    provider = FixedProvider("From OLD-PRICE.", "From ITEM_PRICE.")
    assert (ask(provider, shown, "Which table?").text, provider.asked) == ("From ITEM_PRICE.", 2)
    provider = FixedProvider("From OLD-PRICE.", "From NEW-PRICE.")
    assert ask(provider, shown, "Which table?").status == "unproven"


def test_questions_use_checked_statements_but_not_rejected_rules(
    app: App, provider: QuotingProvider
) -> None:
    app.run("understanding")
    app.ask("How is the amount calculated?")
    note = "- Calculates COMPUTE LK-AMOUNT = LK-QUANTITY * WS-PRICE (lines "
    assert note in provider.seen[-1]
    rule = app.programs()["ORDPRICE"]["rules"][0]
    with app.sessions.begin() as session:
        session.execute(delete(Finding))  # the steps hold the same statement
    app.client.patch(f"{app.url}/rules/{rule['id']}", json={"status": "rejected"})
    app.ask("How is the amount calculated?")
    assert note not in provider.seen[-1]


def test_an_external_service_gets_no_notes_of_a_local_model(app: App) -> None:
    app.run("understanding")
    provider = QuotingProvider()
    assert load(app, provider).notes
    provider.is_external = True
    provider.model = "external"
    assert load(app, provider).notes == []
