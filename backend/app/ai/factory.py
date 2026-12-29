from app.ai.claude import ClaudeProvider
from app.ai.ollama import OllamaProvider
from app.ai.provider import AIProvider
from app.config import Settings


def build_provider(settings: Settings) -> AIProvider:
    if settings.llm_provider == "anthropic":
        key = settings.anthropic_api_key
        return ClaudeProvider(
            settings.llm_model,
            key.get_secret_value() if key else None,
            settings.llm_timeout_seconds,
        )
    return OllamaProvider(settings.ollama_url, settings.llm_model, settings.llm_timeout_seconds)
