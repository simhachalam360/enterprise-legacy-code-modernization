from pathlib import Path

import pytest

from app.config import PROJECT_ROOT, Settings


def test_relative_sqlite_path_uses_project_root() -> None:
    settings = Settings(database_url="sqlite:///./data/app.db")
    assert settings.database_url == f"sqlite:///{PROJECT_ROOT.as_posix()}/data/app.db"


@pytest.mark.parametrize("url", ["sqlite:///:memory:", "postgresql+psycopg://u:p@db/app"])
def test_other_addresses_are_unchanged(url: str) -> None:
    assert Settings(database_url=url).database_url == url


def test_relative_storage_path_uses_project_root() -> None:
    assert Settings(storage_path=Path("data/x")).storage_path == PROJECT_ROOT / "data" / "x"
