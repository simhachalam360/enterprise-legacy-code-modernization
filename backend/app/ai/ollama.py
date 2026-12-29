from typing import Any
from urllib.parse import urlsplit

import httpx2 as httpx

from app.ai.provider import AIError, Answer, Message, UnusableAnswerError

_LOOPBACK = {"localhost", "127.0.0.1", "::1"}
_CONTEXT_TOKENS = 8192
_MAX_OUTPUT_TOKENS = 3000


class OllamaProvider:
    def __init__(
        self, url: str, model: str, timeout: float, transport: httpx.BaseTransport | None = None
    ) -> None:
        self._model = model
        self._host = urlsplit(url).hostname
        # The address is local; a proxy from the environment must not see the code.
        self._client = httpx.Client(
            base_url=url, timeout=timeout, transport=transport, trust_env=False
        )

    @property
    def model(self) -> str:
        return self._model

    @property
    def is_external(self) -> bool:
        # "cloud" models run on Ollama's servers even though the address is local.
        return self._host not in _LOOPBACK or self._model.endswith("cloud")

    def generate(self, system: str, messages: list[Message], schema: dict[str, Any]) -> Answer:
        body = {
            "model": self._model,
            "stream": False,
            "format": schema,
            "options": {
                "temperature": 0,
                "num_ctx": _CONTEXT_TOKENS,
                "num_predict": _MAX_OUTPUT_TOKENS,
            },
            "messages": [
                {"role": "system", "content": system},
                *({"role": m.role, "content": m.content} for m in messages),
            ],
        }
        try:
            response = self._client.post("/api/chat", json=body)
            if response.status_code == 404:
                raise AIError(
                    f"The model {self._model} is not installed. Run: ollama pull {self._model}"
                )
            response.raise_for_status()
            data = response.json()
        except httpx.TimeoutException as error:
            raise UnusableAnswerError("The local model took too long") from error
        except httpx.TransportError as error:
            raise AIError("Cannot reach Ollama. Check that it is running.") from error
        except (httpx.HTTPStatusError, ValueError) as error:
            raise AIError("Ollama reported an error. See its log for details.") from error
        if data.get("done_reason") == "length":
            raise UnusableAnswerError("The answer was cut off")
        return Answer(
            text=data["message"]["content"],
            input_tokens=data.get("prompt_eval_count", 0),
            output_tokens=data.get("eval_count", 0),
            cost_usd=0.0 if not self.is_external else None,
        )
