import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from importlib.metadata import version

from fastapi import FastAPI
from sqlalchemy.orm import sessionmaker

from app.api import analysis, health, jobs, projects, understanding, uploads
from app.config import MEGABYTE, Settings, get_settings
from app.database import build_engine, describe_database
from app.errors import register_error_handlers
from app.ingestion.storage import Storage
from app.logging import configure_logging

logger = logging.getLogger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        configure_logging(settings.log_level)
        app.state.engine = build_engine(settings.database_url)
        app.state.sessions = sessionmaker(app.state.engine, expire_on_commit=False)
        app.state.storage = Storage(settings.storage_path)
        app.state.settings = settings
        logger.info(
            "API started in %s mode, database: %s",
            settings.app_env,
            describe_database(app.state.engine),
        )
        yield
        app.state.engine.dispose()

    app = FastAPI(
        title="Legacy Code Modernization Intelligence",
        version=version("legacy-intelligence"),
        lifespan=lifespan,
        max_body_size=MEGABYTE,
    )
    register_error_handlers(app)
    app.include_router(health.router)
    app.include_router(projects.router)
    app.include_router(jobs.router)
    app.include_router(analysis.router)
    app.include_router(understanding.router)
    # Only uploads may be large. The extra megabyte covers the multipart wrapping.
    app.include_router(uploads.router, max_body_size=(settings.max_upload_mb + 1) * MEGABYTE)
    return app


app = create_app()
