"""The interface every AI service implements."""

from dataclasses import dataclass
from typing import Any, Protocol

from app.errors import AppError


class AIError(AppError):
    """The AI service cannot be used at all. The job fails and can be retried."""

    status_code = 502


class UnusableAnswerError(Exception):
    """The service works, but this one answer cannot be used."""


@dataclass(frozen=True)
class Message:
    role: str  # user or assistant
    content: str


@dataclass(frozen=True)
class Answer:
    text: str
    input_tokens: int
    output_tokens: int
    cost_usd: float | None = None


class AIProvider(Protocol):
    @property
    def model(self) -> str: ...

    @property
    def is_external(self) -> bool:
        """True when source code leaves this machine."""

    def generate(self, system: str, messages: list[Message], schema: dict[str, Any]) -> Answer:
        """Return JSON text that follows `schema`."""
