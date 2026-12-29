"""The analysis from upload to graph, with an AI stand-in that knows the right answers."""

import io
import json
import re
import zipfile
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app import worker
from app.ai.provider import AIError, Answer, Message
from app.api import analysis as analysis_api
from app.config import PROJECT_ROOT, Settings
from app.models import AIExtraction, Edge, Symbol

SAMPLE = PROJECT_ROOT / "samples" / "orders"
EXPECTED = json.loads((Path(__file__).parents[1] / "evals" / "expected.json").read_text("utf-8"))


class PerfectProvider:
    def __init__(self, external: bool = False) -> None:
        self.model = "perfect"
        self.is_external = external
        self.calls = 0
        self.fail_on = ""

    def generate(self, system: str, messages: list[Message], schema: dict[str, Any]) -> Answer:
        self.calls += 1
        if "rating" in schema["properties"]:
            return Answer('{"rating":"high","reason":"Many calls."}', 1, 1, 0.0)
        text = "\n".join(m.content for m in messages[4:])
        if self.fail_on and self.fail_on in text:
            raise AIError("Cannot reach Ollama. Check that it is running.")
        for path, entries in EXPECTED.items():
            lines = (PROJECT_ROOT / "samples" / path).read_text("utf-8").split("\n")
            if path.startswith("orders") and f"1: {lines[0]}\n2: {lines[1]}" in text:
                items = [{"line": n, "kind": k, "name": m} for n, k, m in entries]
                return Answer(json.dumps({"items": items}), 10, 5, 0.0)
        return Answer('{"items":[]}', 1, 1, 0.0)


@pytest.fixture
def provider(monkeypatch: pytest.MonkeyPatch) -> PerfectProvider:
    provider = PerfectProvider()
    monkeypatch.setattr(worker, "build_provider", lambda _settings: provider)
    monkeypatch.setattr(analysis_api, "build_provider", lambda _settings: provider)
    return provider


@pytest.fixture
def project_id(client: TestClient, sessions: sessionmaker[Session], settings: Settings) -> int:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for path in SAMPLE.rglob("*"):
            if path.is_file():
                archive.write(path, path.relative_to(SAMPLE))
    project_id: int = client.post("/api/projects", json={"name": "Orders"}).json()["id"]
    client.post(f"/api/projects/{project_id}/upload", files={"file": ("o.zip", buffer.getvalue())})
    assert worker.run_next_job(sessions, settings)
    return project_id


def analyze(
    client: TestClient, sessions: sessionmaker[Session], settings: Settings, project_id: int
) -> Any:
    response = client.post(f"/api/projects/{project_id}/analysis")
    assert response.status_code == 202, response.text
    assert worker.run_next_job(sessions, settings)
    return client.get(f"/api/jobs/{response.json()['id']}").json()


def test_graph_and_impact(
    client: TestClient,
    sessions: sessionmaker[Session],
    settings: Settings,
    provider: PerfectProvider,
    project_id: int,
) -> None:
    job = analyze(client, sessions, settings, project_id)
    assert (job["state"], job["type"]) == ("succeeded", "analysis")

    url = f"/api/projects/{project_id}"
    graph = client.get(f"{url}/graph").json()
    names = {node["id"]: node["name"] for node in graph["nodes"]}
    links = {(names[e["source"]], e["kind"], names[e["target"]]) for e in graph["edges"]}
    assert links == {
        ("ORDMAIN", "includes", "ORDREC"),
        ("ORDMAIN", "includes", "ORDCOMM"),
        ("ORDMAIN", "includes", "SQLCA"),
        ("ORDMAIN", "reads", "ORDER-FILE"),
        ("ORDMAIN", "calls", "CUSTCHK"),
        ("ORDMAIN", "writes", "REJECT-RECORD"),
        ("ORDMAIN", "calls", "ORDPRICE"),
        ("ORDMAIN", "calls", "WS-HANDLER"),
        ("ORDMAIN", "writes", "ORDERS"),
        ("ORDMAIN", "writes", "CUSTOMER"),
        ("ORDPRICE", "includes", "SQLCA"),
        ("ORDPRICE", "reads", "ITEM_PRICE"),
        ("ORDPRICE", "calls", "DISCOUNT"),
        ("DISCOUNT", "calls", "ORDPRICE"),
        ("ORDREC", "includes", "ORDITEM"),
    }
    nodes = {node["name"]: node for node in graph["nodes"]}
    missing = {name for name, node in nodes.items() if not node["resolved"]}
    assert missing == {"SQLCA", "CUSTCHK", "WS-HANDLER"}
    assert [{names[i] for i in cycle} for cycle in graph["cycles"]] == [{"ORDPRICE", "DISCOUNT"}]
    assert {names[i] for i in graph["unused"]} == {"ORDMAIN"}
    assert nodes["ORDMAIN"]["complexity"] == "high"
    assert nodes["ORDMAIN"]["level"] < nodes["ORDPRICE"]["level"] == nodes["DISCOUNT"]["level"]

    impact = client.get(f"{url}/impact", params={"node": nodes["ORDITEM"]["id"]}).json()
    assert [names[i] for i in impact["direct"]] == ["ORDREC"]
    assert [names[i] for i in impact["indirect"]] == ["ORDMAIN"]
    assert client.get(f"{url}/impact", params={"node": "s0"}).status_code == 404

    # Every citation leads to a line that contains the name.
    for edge in graph["edges"]:
        for citation in edge["citations"]:
            source = client.get(
                f"{url}/files/{citation['file_id']}/source",
                params={"start": citation["line"], "limit": 1},
            ).json()
            assert re.search(re.escape(names[edge["target"]]), source["lines"][0])

    with sessions() as session:
        performs = session.scalars(select(Edge).where(Edge.kind == "performs")).all()
        assert len(performs) == 8 and all(edge.target_symbol_id for edge in performs)
        exit_paragraph = session.scalars(select(Symbol).where(Symbol.name == "2000-EXIT")).one()
        assert (exit_paragraph.start_line, exit_paragraph.end_line) == (46, 47)


def test_unchanged_files_are_not_analyzed_again(
    client: TestClient,
    sessions: sessionmaker[Session],
    settings: Settings,
    provider: PerfectProvider,
    project_id: int,
) -> None:
    provider.fail_on = "PROGRAM-ID. ORDPRICE."
    job = analyze(client, sessions, settings, project_id)
    assert (job["state"], job["error"]) == (
        "failed",
        "Cannot reach Ollama. Check that it is running.",
    )
    summary = client.get(f"/api/projects/{project_id}/analysis").json()
    assert (summary["cobol_files"], summary["analyzed_files"]) == (6, 5)

    provider.fail_on = ""
    before = provider.calls
    assert client.post(f"/api/jobs/{job['id']}/retry").status_code == 202
    assert worker.run_next_job(sessions, settings)
    # Only the missing file: two questions and the complexity rating.
    assert provider.calls - before == 3
    summary = client.get(f"/api/projects/{project_id}/analysis").json()
    assert (summary["analyzed_files"], summary["possible_misses"]) == (6, [])

    before = provider.calls
    analyze(client, sessions, settings, project_id)
    assert provider.calls == before

    client.delete(f"/api/projects/{project_id}")
    with sessions() as session:
        assert session.scalar(select(func.count()).select_from(AIExtraction)) == 0


def test_local_only_projects_never_use_an_external_service(
    client: TestClient,
    sessions: sessionmaker[Session],
    settings: Settings,
    provider: PerfectProvider,
    project_id: int,
) -> None:
    url = f"/api/projects/{project_id}"
    provider.is_external = True
    response = client.post(f"{url}/analysis")
    assert response.status_code == 400
    assert "local only" in response.json()["detail"]

    # The worker checks again, because the setting can change while a job waits.
    provider.is_external = False
    job_id = client.post(f"{url}/analysis").json()["id"]
    provider.is_external = True
    worker.run_next_job(sessions, settings)
    assert "local only" in client.get(f"/api/jobs/{job_id}").json()["error"]
    assert provider.calls == 0

    assert client.patch(url, json={"local_only": False}).json()["local_only"] is False
    assert client.post(f"{url}/analysis").status_code == 202


def test_analysis_needs_cobol_and_one_job_at_a_time(
    client: TestClient, provider: PerfectProvider, project_id: int
) -> None:
    empty = client.post("/api/projects", json={"name": "Empty"}).json()["id"]
    assert client.post(f"/api/projects/{empty}/analysis").status_code == 400
    assert client.post("/api/projects/999/analysis").status_code == 404
    assert client.post(f"/api/projects/{project_id}/analysis").status_code == 202
    assert client.post(f"/api/projects/{project_id}/analysis").status_code == 409


def test_source_viewer(client: TestClient, project_id: int) -> None:
    files = client.get(f"/api/projects/{project_id}/files").json()["items"]
    file = next(f for f in files if f["path"] == "src/ORDPRICE.cbl")
    url = f"/api/projects/{project_id}/files/{file['id']}/source"
    page = client.get(url, params={"start": 2, "limit": 1}).json()
    assert (page["total"], page["lines"]) == (file["line_count"], ["       PROGRAM-ID. ORDPRICE."])
    assert client.get(url, params={"start": 9999}).json()["lines"] == []
    other = client.post("/api/projects", json={"name": "Other"}).json()["id"]
    response = client.get(f"/api/projects/{other}/files/{file['id']}/source")
    assert response.status_code == 404
