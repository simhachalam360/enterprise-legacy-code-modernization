from pathlib import Path
from typing import Any

from sqlalchemy import Engine, create_engine, event, make_url


def build_engine(url: str) -> Engine:
    parsed = make_url(url)
    engine = create_engine(parsed, pool_pre_ping=True)
    if parsed.get_backend_name() == "sqlite":
        if parsed.database and parsed.database != ":memory:":
            Path(parsed.database).parent.mkdir(parents=True, exist_ok=True)
        event.listen(engine, "connect", _enable_foreign_keys)
    return engine


def describe_database(engine: Engine) -> str:
    """Type, host and name, without user or password. Safe to log."""
    url = engine.url
    return " ".join(filter(None, [url.get_backend_name(), url.host, url.database]))


def _enable_foreign_keys(connection: Any, _record: Any) -> None:
    # SQLite ignores foreign keys unless each connection turns them on.
    connection.execute("PRAGMA foreign_keys=ON")
