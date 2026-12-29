from typing import Any

import anthropic
from anthropic.types.beta import BetaMessageParam, BetaTextBlock

from app.ai.provider import AIError, Answer, Message, UnusableAnswerError

_MAX_OUTPUT_TOKENS = 64_000
# US dollars per million input and output tokens. Update together with the model.
_PRICES = {"claude-opus-5-6": (4.0, 20.0)}


class ClaudeProvider:
    is_external = True

    def __init__(self, model: str, api_key: str | None, timeout: float, client: Any = None) -> None:
        self.model = model
        # Without a key the SDK looks for other credentials in the environment.
        self._client: anthropic.Anthropic = client or anthropic.Anthropic(
            api_key=api_key, timeout=timeout
        )

    def generate(self, system: str, messages: list[Message], schema: dict[str, Any]) -> Answer:
        params: list[BetaMessageParam] = []
        for m in messages:
            if m.role == "assistant":
                params.append({"role": "assistant", "content": m.content})
            else:
                params.append({"role": "user", "content": m.content})
        try:
            with self._client.beta.messages.stream(
                model=self.model,
                max_tokens=_MAX_OUTPUT_TOKENS,
                system=system,
                messages=params,
                output_config={
                    "effort": "medium",
                    "format": {"type": "json_schema", "schema": schema},
                },
                # A request declined by a safety filter is repeated on another Claude model.
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            ) as stream:
                message = stream.get_final_message()
        except anthropic.AuthenticationError as error:
            raise AIError("Claude rejected the credentials. Check ANTHROPIC_API_KEY.") from error
        except anthropic.RateLimitError as error:
            raise AIError("The Claude rate limit is reached. Retry later.") from error
        except anthropic.APIStatusError as error:
            raise AIError(f"Claude reported error {error.status_code}.") from error
        except anthropic.APIConnectionError as error:
            raise AIError("Cannot reach the Claude API.") from error
        except anthropic.AnthropicError as error:
            raise AIError("Claude is not configured. Set ANTHROPIC_API_KEY.") from error

        if message.stop_reason != "end_turn":
            raise UnusableAnswerError(f"Claude stopped: {message.stop_reason}")
        texts = [block.text for block in message.content if isinstance(block, BetaTextBlock)]
        if not texts:
            raise UnusableAnswerError("Claude returned no text")
        usage = message.usage
        prices = _PRICES.get(message.model)
        cost = None
        if prices:
            cost = (usage.input_tokens * prices[0] + usage.output_tokens * prices[1]) / 1e6
        return Answer(texts[-1], usage.input_tokens, usage.output_tokens, cost)
