"""The AI services are replaced by stand-ins; no test sends anything over the network."""

import json
from types import SimpleNamespace
from typing import Any

import anthropic
import httpx2 as httpx
import pytest
from anthropic.types.beta import BetaTextBlock

from app.ai.claude import ClaudeProvider
from app.ai.ollama import OllamaProvider
from app.ai.provider import AIError, Message, UnusableAnswerError
from app.ai.redaction import MASK, redact

ASK: list[Message] = [Message("user", "hello")]
LOCAL = "http://127.0.0.1:11434"


def ollama(reply: httpx.Response | Exception) -> OllamaProvider:
    def handle(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert (body["model"], body["stream"], body["format"]) == ("m", False, {"type": "object"})
        assert body["messages"][0] == {"role": "system", "content": "rules"}
        if isinstance(reply, Exception):
            raise reply
        return reply

    return OllamaProvider(LOCAL, "m", 5, httpx.MockTransport(handle))


def test_ollama_answer() -> None:
    reply = {"message": {"content": "{}"}, "prompt_eval_count": 7, "eval_count": 3}
    answer = ollama(httpx.Response(200, json=reply)).generate("rules", ASK, {"type": "object"})
    assert (answer.text, answer.input_tokens, answer.output_tokens) == ("{}", 7, 3)
    assert answer.cost_usd == 0


@pytest.mark.parametrize(
    ("reply", "error", "text"),
    [
        (httpx.Response(404, json={}), AIError, "ollama pull m"),
        (httpx.Response(500, json={}), AIError, "reported an error"),
        (httpx.ConnectError("refused"), AIError, "Cannot reach Ollama"),
        (httpx.ReadTimeout("slow"), UnusableAnswerError, "too long"),
        (
            httpx.Response(200, json={"done_reason": "length", "message": {"content": "{"}}),
            UnusableAnswerError,
            "cut off",
        ),
    ],
)
def test_ollama_errors(reply: Any, error: type[Exception], text: str) -> None:
    with pytest.raises(error, match=text):
        ollama(reply).generate("rules", ASK, {"type": "object"})


@pytest.mark.parametrize(
    ("url", "model", "external"),
    [
        (LOCAL, "qwen2.5-coder:3b", False),
        ("http://localhost:11434", "m", False),
        ("http://gpu-server:11434", "m", True),
        ("http://127.0.0.1.example.com", "m", True),
        (LOCAL, "gpt-oss:120b-cloud", True),
    ],
)
def test_ollama_knows_when_code_leaves_the_machine(url: str, model: str, external: bool) -> None:
    assert OllamaProvider(url, model, 5).is_external is external


class FakeStream:
    def __init__(self, result: Any) -> None:
        self.result = result

    def __enter__(self) -> FakeStream:
        return self

    def __exit__(self, *_args: object) -> None:
        pass

    def get_final_message(self) -> Any:
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def claude(result: Any, sent: dict[str, Any] | None = None) -> ClaudeProvider:
    def stream(**kwargs: Any) -> FakeStream:
        if sent is not None:
            sent.update(kwargs)
        return FakeStream(result)

    client = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(stream=stream)))
    return ClaudeProvider("claude-opus-5-6", None, 5, client)


def message(stop_reason: str = "end_turn", model: str = "claude-opus-5-6") -> SimpleNamespace:
    return SimpleNamespace(
        stop_reason=stop_reason,
        model=model,
        content=[BetaTextBlock(type="text", text="{}", citations=None)],
        usage=SimpleNamespace(input_tokens=1_000_000, output_tokens=100_000),
    )


def test_claude_request_and_cost() -> None:
    sent: dict[str, Any] = {}
    provider = claude(message(), sent)
    answer = provider.generate("rules", ASK, {"type": "object"})
    assert provider.is_external
    assert answer.cost_usd == pytest.approx(6.0)
    assert sent["output_config"]["format"] == {
        "type": "json_schema",
        "schema": {"type": "object"},
    }
    # Another model answered, so its price is unknown.
    assert claude(message(model="other")).generate("", ASK, {}).cost_usd is None


@pytest.mark.parametrize("reason", ["refusal", "max_tokens", "schema_enforcement_failed"])
def test_claude_unusable_answers(reason: str) -> None:
    with pytest.raises(UnusableAnswerError, match=reason):
        claude(message(reason)).generate("", ASK, {})


@pytest.mark.parametrize(
    ("status", "kind", "text"),
    [
        (401, anthropic.AuthenticationError, "credentials"),
        (429, anthropic.RateLimitError, "rate limit"),
        (500, anthropic.InternalServerError, "error 500"),
    ],
)
def test_claude_errors(status: int, kind: Any, text: str) -> None:
    response = httpx.Response(status, request=httpx.Request("POST", "https://example.invalid"))
    with pytest.raises(AIError, match=text):
        claude(kind("secret detail", response=response, body=None)).generate("", ASK, {})


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ('05 DB-PASSWORD PIC X(8) VALUE "hunter2".', f'05 DB-PASSWORD PIC X(8) VALUE "{MASK}".'),
        ("MOVE 'abc' TO WS-API-KEY", f"MOVE '{MASK}' TO WS-API-KEY"),
        ('CALL "GETTOKEN" USING X', 'CALL "GETTOKEN" USING X'),
        ('CONNECT "db://scott:tiger@host/x"', f'CONNECT "db://{MASK}@host/x"'),
        ("KEY AKIAABCDEFGHIJKLMNOP", f"KEY {MASK}"),
        ('MOVE "N" TO WS-DONE', 'MOVE "N" TO WS-DONE'),
    ],
)
def test_redaction(line: str, expected: str) -> None:
    assert redact([line]) == [expected]


def test_redaction_keeps_line_numbers() -> None:
    lines = [
        "05 WS-PWD PIC X(8)",
        '   VALUE "hunter2".',
        "-----BEGIN RSA PRIVATE KEY-----",
        "MIIEow",
        "-----END RSA PRIVATE KEY-----",
        "MOVE A TO B",
    ]
    assert redact(lines) == [lines[0], f'   VALUE "{MASK}".', MASK, MASK, MASK, lines[5]]
