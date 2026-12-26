from __future__ import annotations

from app.core.config import get_settings
from app.services.llm.base import LLMProvider
from app.services.llm.gemini import GeminiLLMProvider
from app.services.llm.mock import MockLLMProvider
from app.services.llm.openai_provider import OpenAILLMProvider


def get_llm_provider() -> LLMProvider:
    """Return configured LLM provider (gemini, openai, or mock for local dev/testing)."""
    settings = get_settings()
    if settings.llm_provider == "gemini":
        return GeminiLLMProvider(api_key=settings.gemini_api_key, model=settings.gemini_model)
    if settings.llm_provider == "openai":
        return OpenAILLMProvider(api_key=settings.openai_api_key, model=settings.openai_model)
    return MockLLMProvider()


__all__ = [
    "GeminiLLMProvider",
    "LLMProvider",
    "MockLLMProvider",
    "OpenAILLMProvider",
    "get_llm_provider",
]
