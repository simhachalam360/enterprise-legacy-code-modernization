"""The main flow through the HTTP API and the worker."""

import hashlib
import io
import zipfile
from collections.abc import Callable, Iterator
from datetime import timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update
from sqlalchemy.orm import Session, sessionmaker

from app.config import MEGABYTE, PROJECT_ROOT, Settings
from app.ingestion import inventory
from app.main import create_app
from app.models import Job
from app.models.base import utc_now
from app.services import jobs
from app.worker import run_next_job

MakeZip = Callable[[dict[str, bytes]], bytes]
SAMPLE = PROJECT_ROOT / "samples" / "payroll"
COBOL = b"       IDENTIFICATION DIVISION.\n"


def create(client: TestClient, name: str = "Payroll") -> int:
    response = client.post("/api/projects", json={"name": name})
    assert response.status_code == 201, response.text
    project_id: int = response.json()["id"]
    return project_id


def upload(client: TestClient, project_id: int, data: bytes, name: str = "code.zip") -> Any:
    return client.post(f"/api/projects/{project_id}/upload", files={"file": (name, data)})


def stored_files(settings: Settings) -> list[str]:
    root = settings.storage_path
    return sorted(p.name for p in root.rglob("*") if p.is_file())


def test_sample_inventory(
    client: TestClient, sessions: sessionmaker[Session], settings: Settings
) -> None:
    buffer = io.BytesIO()
    paths = [path for path in SAMPLE.rglob("*") if path.is_file()]
    with zipfile.ZipFile(buffer, "w") as archive:
        for path in paths:
            archive.write(path, path.relative_to(SAMPLE))
    project_id = create(client)

    response = upload(client, project_id, buffer.getvalue())
    assert response.status_code == 202, response.text
    job = response.json()
    assert (job["state"], job["project_id"]) == ("queued", project_id)
    assert run_next_job(sessions, settings) is True
    assert run_next_job(sessions, settings) is False

    job = client.get(f"/api/jobs/{job['id']}").json()
    assert (job["state"], job["progress"], job["error"]) == ("succeeded", 100, None)
    assert job["finished_at"].endswith("Z")

    # Checked by hand against the sample.
    files = client.get(f"/api/projects/{project_id}/files").json()
    assert files["total"] == 6
    found = {f["path"]: (f["language"], f["line_count"]) for f in files["items"]}
    assert found == {
        "README.md": (None, 5),
        "copybooks/EMPREC.cpy": ("copybook", 5),
        "db/schema.sql": ("sql", 4),
        "jcl/PAYJOB.jcl": ("jcl", 4),
        "src/PAYROLL.cbl": ("cobol", 45),
        "src/TAXCALC.cbl": ("cobol", 15),
    }
    for item in files["items"]:
        content = (SAMPLE / item["path"]).read_bytes()
        assert item["sha256"] == hashlib.sha256(content).hexdigest()
        assert item["size_bytes"] == len(content)

    project = client.get(f"/api/projects/{project_id}").json()
    assert (project["file_count"], project["line_count"]) == (6, 78)
    assert project["languages"][0]["language"] == "cobol"
    assert project["latest_job"]["id"] == job["id"]
    assert client.get("/api/projects").json()["items"][0]["file_count"] == 6
    assert "archive.zip" not in stored_files(settings)

    files_url = f"/api/projects/{project_id}/files"
    assert client.get(files_url, params={"language": "cobol"}).json()["total"] == 2
    assert client.get(files_url, params={"language": "other"}).json()["total"] == 1
    page = client.get(files_url, params={"limit": 2, "offset": 4}).json()
    assert (page["total"], len(page["items"])) == (6, 2)


def test_project_validation(client: TestClient) -> None:
    project_id = create(client, "  Billing ")
    project = client.get(f"/api/projects/{project_id}").json()
    assert (project["name"], project["local_only"]) == ("Billing", True)
    assert project["latest_job"] is None

    assert client.post("/api/projects", json={"name": "Billing"}).status_code == 409
    for body in ({"name": " "}, {"name": "a\0b"}, {"name": "x" * 201}, {"name": "a\nb"}):
        assert client.post("/api/projects", json=body).status_code == 422
    big = {"name": "x", "description": "x" * MEGABYTE}
    assert client.post("/api/projects", json=big).status_code == 413


def test_unknown_records(client: TestClient, make_zip: MakeZip) -> None:
    assert client.get("/api/projects/99").json() == {"detail": "Project not found."}
    for url in ("/api/projects/99", "/api/projects/99/files", "/api/jobs/99"):
        assert client.get(url).status_code == 404
    assert client.delete("/api/projects/99").status_code == 404
    assert client.post("/api/jobs/99/retry").status_code == 404
    assert upload(client, 99, make_zip({"a.cbl": COBOL})).status_code == 404
    assert client.get(f"/api/projects/{2**70}").status_code == 422


def test_bad_uploads_leave_nothing_behind(
    client: TestClient, settings: Settings, make_zip: MakeZip
) -> None:
    project_id = create(client)
    good = make_zip({"a.cbl": COBOL})
    assert upload(client, project_id, good, "code.tar").status_code == 400
    assert upload(client, project_id, b"not a zip").status_code == 400
    response = upload(client, project_id, make_zip({"../../evil.cbl": COBOL}))
    assert response.status_code == 400
    assert "leave the project folder" in response.json()["detail"]
    assert client.post(f"/api/projects/{project_id}/upload").status_code == 422
    assert stored_files(settings) == []
    assert client.get(f"/api/projects/{project_id}").json()["latest_job"] is None


@pytest.mark.parametrize("chunked", [False, True])
def test_oversized_upload(settings: Settings, chunked: bool) -> None:
    small = settings.model_copy(update={"max_upload_mb": 1})
    with TestClient(create_app(small)) as client:
        project_id = create(client)
        # Over the ZIP limit, but inside the request limit.
        assert upload(client, project_id, b"x" * (MEGABYTE + 1)).status_code == 413

        head = b'--b\r\nContent-Disposition: form-data; name="file"; filename="a.zip"\r\n\r\n'

        def body() -> Iterator[bytes]:
            yield head
            for _ in range(3):
                yield b"x" * MEGABYTE
            yield b"\r\n--b--\r\n"

        response = client.post(
            f"/api/projects/{project_id}/upload",
            content=body() if chunked else b"".join(body()),
            headers={"Content-Type": "multipart/form-data; boundary=b"},
        )
        assert response.status_code == 413
    assert stored_files(settings) == []


def test_new_upload_replaces_inventory_only_on_success(
    client: TestClient, sessions: sessionmaker[Session], settings: Settings, make_zip: MakeZip
) -> None:
    project_id = create(client)

    def paths() -> list[str]:
        items = client.get(f"/api/projects/{project_id}/files").json()["items"]
        return [item["path"] for item in items]

    upload(client, project_id, make_zip({"old.cbl": COBOL}))
    assert upload(client, project_id, make_zip({"x.cbl": COBOL})).status_code == 409
    run_next_job(sessions, settings)
    assert paths() == ["old.cbl"]

    job = upload(client, project_id, make_zip({"notes.md": b"x"})).json()
    run_next_job(sessions, settings)
    job = client.get(f"/api/jobs/{job['id']}").json()
    assert job["state"] == "failed"
    assert "No COBOL" in job["error"]
    assert paths() == ["old.cbl"]
    assert "old.cbl" in stored_files(settings)

    upload(client, project_id, make_zip({"new.cbl": COBOL}))
    run_next_job(sessions, settings)
    assert paths() == ["new.cbl"]
    assert stored_files(settings) == ["new.cbl"]


def test_failed_job_can_be_retried(
    client: TestClient,
    sessions: sessionmaker[Session],
    settings: Settings,
    make_zip: MakeZip,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_id = create(client)
    job_id = upload(client, project_id, make_zip({"a.cbl": COBOL})).json()["id"]
    assert client.post(f"/api/jobs/{job_id}/retry").status_code == 409

    def broken(*_args: object) -> None:
        raise OSError("secret path /srv/data")

    with monkeypatch.context() as patch:
        patch.setattr(inventory, "extract_archive", broken)
        run_next_job(sessions, settings)
    job = client.get(f"/api/jobs/{job_id}").json()
    assert job["state"] == "failed"
    assert "secret" not in job["error"]

    response = client.post(f"/api/jobs/{job_id}/retry")
    assert (response.status_code, response.json()["state"]) == (202, "queued")
    run_next_job(sessions, settings)
    job = client.get(f"/api/jobs/{job_id}").json()
    assert (job["state"], job["attempts"], job["error"]) == ("succeeded", 2, None)
    assert client.post(f"/api/jobs/{job_id}/retry").status_code == 409


def test_delete_removes_files_but_waits_for_a_running_job(
    client: TestClient, sessions: sessionmaker[Session], settings: Settings, make_zip: MakeZip
) -> None:
    project_id = create(client)
    upload(client, project_id, make_zip({"a.cbl": COBOL}))
    job = jobs.claim_next(sessions)
    assert job is not None
    assert client.delete(f"/api/projects/{project_id}").status_code == 409
    with sessions.begin() as session:
        jobs.release(session, job)
    run_next_job(sessions, settings)

    assert client.delete(f"/api/projects/{project_id}").status_code == 204
    assert client.get(f"/api/projects/{project_id}").status_code == 404
    assert list(settings.storage_path.iterdir()) == []


def test_job_of_a_dead_worker_is_taken_over(
    client: TestClient, sessions: sessionmaker[Session], make_zip: MakeZip
) -> None:
    project_id = create(client)
    upload(client, project_id, make_zip({"a.cbl": COBOL}))

    def make_stale() -> None:
        with sessions.begin() as session:
            old = utc_now() - jobs.STALE_AFTER - timedelta(seconds=1)
            session.execute(update(Job).values(heartbeat_at=old))

    first = jobs.claim_next(sessions)
    assert first is not None
    assert jobs.claim_next(sessions) is None  # still alive
    make_stale()
    second = jobs.claim_next(sessions)
    assert second is not None and second.attempts == 2

    # The first worker wakes up, but may not change the job any more.
    with pytest.raises(jobs.JobLostError):
        jobs.Heartbeat(sessions, first)(50)
    with pytest.raises(jobs.JobLostError), sessions.begin() as session:
        jobs.finish(session, first, jobs.SUCCEEDED)

    make_stale()
    third = jobs.claim_next(sessions)
    assert third is not None and third.attempts == jobs.MAX_ATTEMPTS
    make_stale()
    assert jobs.claim_next(sessions) is None
    assert client.get(f"/api/jobs/{third.id}").json()["state"] == "failed"


def test_leftovers_of_a_killed_worker_are_removed(
    client: TestClient, sessions: sessionmaker[Session], settings: Settings, make_zip: MakeZip
) -> None:
    upload(client, create(client), make_zip({"a.cbl": COBOL}))
    job = jobs.claim_next(sessions)
    assert job is not None and job.upload_key is not None
    partial = settings.storage_path / str(job.project_id) / job.upload_key / "source-1"
    partial.mkdir()
    (partial / "partial.cbl").write_bytes(b"x")
    with sessions.begin() as session:
        jobs.release(session, job)

    run_next_job(sessions, settings)
    assert stored_files(settings) == ["a.cbl"]


def test_stopped_worker_returns_the_job(
    client: TestClient,
    sessions: sessionmaker[Session],
    settings: Settings,
    make_zip: MakeZip,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    job_id = upload(client, create(client), make_zip({"a.cbl": COBOL})).json()["id"]

    def stop(*_args: object) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(jobs.Heartbeat, "__call__", stop)
    with pytest.raises(KeyboardInterrupt):
        run_next_job(sessions, settings)
    assert client.get(f"/api/jobs/{job_id}").json()["state"] == "queued"
    assert stored_files(settings) == ["archive.zip"]


def test_database_allows_one_active_job(
    client: TestClient,
    sessions: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    settings: Settings,
    make_zip: MakeZip,
) -> None:
    """Two uploads at the same moment both pass the first check."""
    project_id = create(client)
    monkeypatch.setattr(jobs, "has_active_job", lambda *_args: False)
    assert upload(client, project_id, make_zip({"a.cbl": COBOL})).status_code == 202
    assert upload(client, project_id, make_zip({"b.cbl": COBOL})).status_code == 409
    assert stored_files(settings) == ["archive.zip"]
