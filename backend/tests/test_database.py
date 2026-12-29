from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, func, inspect, select, text
from sqlalchemy.orm import Session

from app.models import Base, Edge, Project, SourceFile, Symbol


def test_migration_matches_models(engine: Engine, alembic_config: Config) -> None:
    assert set(Base.metadata.tables) <= set(inspect(engine).get_table_names())
    command.check(alembic_config)  # raises if the models and migrations differ


def test_deleting_project_deletes_derived_data(engine: Engine) -> None:
    ai = {"model": "test", "prompt_version": "1"}
    with Session(engine) as session:
        project = Project(name="Payroll")
        session.add(project)
        session.flush()
        file = SourceFile(
            project_id=project.id, path="PAY.cbl", sha256="0" * 64, size_bytes=800, line_count=10
        )
        session.add(file)
        session.flush()
        symbol = Symbol(
            source_file_id=file.id, kind="program", name="PAY", start_line=1, end_line=10, **ai
        )
        session.add(symbol)
        session.flush()
        session.add(Edge(source_symbol_id=symbol.id, target_name="TAX", kind="calls", line=5, **ai))
        session.commit()

        session.delete(project)
        session.commit()
        for model in (SourceFile, Symbol, Edge):
            assert session.scalar(select(func.count()).select_from(model)) == 0


def test_upgrade_keeps_phase_1_data(engine: Engine, alembic_config: Config) -> None:
    engine.dispose()
    command.downgrade(alembic_config, "0001")
    with engine.begin() as connection:
        for statement in (
            "INSERT INTO projects VALUES (1, 'Old', '', true, '2026-01-01 00:00:00')",
            "INSERT INTO source_files "
            "VALUES (1, 1, 'A.cbl', 'cobol', 'x', 3, '2026-01-01 00:00:00')",
            "INSERT INTO jobs (id, project_id, type, state, progress, created_at) "
            "VALUES (1, 1, 'x', 'queued', 0, '2026-01-01 00:00:00'), "
            "(2, 1, 'x', 'queued', 0, '2026-01-01 00:00:00')",
        ):
            connection.execute(text(statement))
    engine.dispose()

    command.upgrade(alembic_config, "head")

    with engine.connect() as connection:
        assert connection.scalar(text("SELECT size_bytes FROM source_files")) == 0
        states = connection.scalars(text("SELECT state FROM jobs")).all()
    assert states == ["failed", "failed"]
