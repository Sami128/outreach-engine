"""LLM client package. Agents import from here, never from a provider module."""

from __future__ import annotations

from ..settings import LLMSettings
from .base import (
    Citation,
    LLMClient,
    LLMError,
    LLMRequest,
    LLMResponse,
    ProgressCallback,
    ToolError,
    Usage,
)
from .pricing import estimate_cost


def create_client(settings: LLMSettings, on_progress: ProgressCallback | None = None) -> LLMClient:
    """Build the client named by ``settings.provider``.

    To add a provider, write a module next to ``anthropic_client.py`` that
    implements :class:`LLMClient` and add a branch here. Provider modules are
    imported lazily so each provider's SDK stays an optional dependency.
    """
    if settings.provider == "anthropic":
        from . import credentials
        from .anthropic_client import AnthropicClient

        sdk_client = None
        key = credentials.current_key()
        if key:
            import anthropic

            sdk_client = anthropic.Anthropic(api_key=key)
        elif credentials.explicit_key_required():
            raise LLMError("No API key was given for this run.")
        return AnthropicClient(
            sdk_client=sdk_client,
            model=settings.model,
            max_tokens=settings.max_tokens,
            effort=settings.effort,
            web_search_max_uses=settings.web_search_max_uses,
            web_fetch_max_uses=settings.web_fetch_max_uses,
            web_fetch_max_content_tokens=settings.web_fetch_max_content_tokens,
            prompt_caching=settings.prompt_caching,
            direct_tool_calls=settings.direct_tool_calls,
            on_progress=on_progress,
        )
    if settings.provider == "demo":
        from .demo_client import DemoClient

        return DemoClient(model=settings.model, on_progress=on_progress)
    raise LLMError(
        f"Unknown LLM provider {settings.provider!r} in config/settings.yaml. "
        "Implemented providers: anthropic, demo"
    )


__all__ = [
    "Citation",
    "LLMClient",
    "LLMError",
    "LLMRequest",
    "LLMResponse",
    "ProgressCallback",
    "ToolError",
    "Usage",
    "create_client",
    "estimate_cost",
]
