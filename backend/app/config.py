from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SQLITE_PREFIX = "sqlite:///"
MEGABYTE = 1024 * 1024


class Settings(BaseSettings):
    # The shared .env also holds settings for the frontend and later phases.
    model_config = SettingsConfigDict(env_file=PROJECT_ROOT / ".env", extra="ignore")

    app_env: Literal["development", "production"] = "development"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    database_url: str = "sqlite:///./data/app.db"

    # Uploaded source code and the limits that protect against oversized archives.
    storage_path: Path = Path("./data/uploads")
    max_upload_mb: int = Field(default=200, ge=1, le=2000)
    max_extracted_mb: int = Field(default=1000, ge=1)
    max_source_file_mb: int = Field(default=50, ge=1, le=2000)
    max_archive_files: int = Field(default=20_000, ge=1, le=65_000)

    llm_provider: Literal["ollama", "anthropic"] = "ollama"
    llm_model: str = "qwen2.5-coder:3b"
    # Source lines per AI request. Small local models need small parts.
    llm_chunk_lines: int = Field(default=60, ge=20, le=5000)
    # Source characters per AI request, for explanations and questions.
    llm_context_chars: int = Field(default=10_000, ge=2_000, le=2_000_000)
    llm_timeout_seconds: int = Field(default=900, ge=10)
    ollama_url: str = "http://127.0.0.1:11434"
    anthropic_api_key: SecretStr | None = None

    @field_validator("storage_path")
    @classmethod
    def resolve_storage_path(cls, value: Path) -> Path:
        """Make a relative path independent of the current directory."""
        return (PROJECT_ROOT / value).resolve()

    @field_validator("database_url")
    @classmethod
    def resolve_sqlite_path(cls, value: str) -> str:
        """Make relative SQLite paths independent of the current directory."""
        if not value.startswith(SQLITE_PREFIX):
            return value
        path = value.removeprefix(SQLITE_PREFIX)
        if path in ("", ":memory:"):
            return value
        return SQLITE_PREFIX + (PROJECT_ROOT / path).resolve().as_posix()


@lru_cache
def get_settings() -> Settings:
    return Settings()
