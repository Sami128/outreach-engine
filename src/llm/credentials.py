"""Which Anthropic key a request uses, when the app is told explicitly.

The local app never sets this: the SDK reads ANTHROPIC_API_KEY from the environment
(loaded from .env), exactly as before. The hosted web edition serves many visitors
with different keys, so it sets the key for each run here, and create_client builds
the SDK client with that key. In hosted mode a client cannot be built without one,
so a run can never fall back to whatever key happens to be in the environment.
"""

from __future__ import annotations

from contextvars import ContextVar, Token

_KEY: ContextVar[str | None] = ContextVar("anthropic_api_key", default=None)
_required = False


def use_key(key: str | None) -> Token:
    return _KEY.set(key)


def reset_key(token: Token) -> None:
    _KEY.reset(token)


def current_key() -> str | None:
    return _KEY.get()


def require_explicit_key(required: bool = True) -> None:
    """Hosted mode: refuse to build a client unless use_key() set a key for this run."""
    global _required
    _required = required


def explicit_key_required() -> bool:
    return _required
