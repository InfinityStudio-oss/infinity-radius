"""Resolves the configured AIProvider. Returns None when Infinity AI is
switched off or not fully configured, so callers degrade cleanly."""

from app.core.config import get_settings
from app.services.ai.openai_provider import OpenAIProvider
from app.services.ai.provider import AIProvider

_override: AIProvider | None = None
_override_set = False


def set_provider_override(provider: AIProvider | None) -> None:
    """Tests only: install a fake provider (or None for 'not configured')."""
    global _override, _override_set
    _override = provider
    _override_set = True


def clear_provider_override() -> None:
    global _override, _override_set
    _override = None
    _override_set = False


def provider_configured() -> bool:
    settings = get_settings()
    if settings.ai_provider == "openai":
        return bool(
            settings.openai_api_key
            and settings.openai_api_key.get_secret_value()
            and settings.ai_model
        )
    return False


def get_ai_provider() -> AIProvider | None:
    if _override_set:
        return _override
    settings = get_settings()
    if not provider_configured() or settings.openai_api_key is None or settings.ai_model is None:
        return None
    return OpenAIProvider(
        api_key=settings.openai_api_key.get_secret_value(),
        model=settings.ai_model,
        base_url=settings.openai_base_url,
        timeout_seconds=settings.ai_request_timeout_seconds,
        max_output_tokens=settings.ai_max_output_tokens,
        embedding_model=settings.ai_embedding_model,
    )
