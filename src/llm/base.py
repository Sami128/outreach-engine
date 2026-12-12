"""Provider-agnostic contract between agents and language models.

Agents build an :class:`LLMRequest`, hand it to any :class:`LLMClient`, and get
an :class:`LLMResponse` back. Nothing outside ``src/llm`` imports a vendor SDK,
so adding a provider means one new module here and one branch in
:func:`src.llm.create_client`.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

FINISHED = "end_turn"
"""The ``stop_reason`` of a response that ended normally. Anything else is incomplete."""


@dataclass(frozen=True)
class LLMRequest:
    system: str
    user: str
    web_search: bool = False
    web_fetch: bool = False
    """Let the model open pages directly, not only read search results."""


@dataclass(frozen=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    web_searches: int = 0
    cache_write_tokens: int = 0
    cache_read_tokens: int = 0
    """Cached input is billed at its own rates and is not included in ``input_tokens``."""
    web_fetches: int = 0

    def __add__(self, other: Usage) -> Usage:
        return Usage(
            self.input_tokens + other.input_tokens,
            self.output_tokens + other.output_tokens,
            self.web_searches + other.web_searches,
            self.cache_write_tokens + other.cache_write_tokens,
            self.cache_read_tokens + other.cache_read_tokens,
            self.web_fetches + other.web_fetches,
        )

    @property
    def cached_tokens(self) -> int:
        return self.cache_write_tokens + self.cache_read_tokens


@dataclass(frozen=True)
class Citation:
    url: str
    title: str


@dataclass(frozen=True)
class ToolError:
    """A server-side tool call that was refused or failed, e.g. a search over the limit."""

    tool: str
    code: str
    count: int = 1


@dataclass(frozen=True)
class LLMResponse:
    text: str
    """The final answer only: what the model wrote after its last tool call."""
    model: str
    """The model that answered. Can differ from the one requested if a fallback ran."""
    usage: Usage
    citations: tuple[Citation, ...] = ()
    stop_reason: str | None = None
    """Why generation stopped. A provider must report a normal finish as :data:`FINISHED`
    and an output-cap cut-off as ``max_tokens``. Any other value is the provider's own
    reason, passed through for display."""
    interim_text: str = ""
    """Text written before the last tool call, one paragraph per run of text between
    tool calls. It is not part of the answer; callers decide whether it looks like a
    draft that should have been."""
    tool_errors: tuple[ToolError, ...] = ()
    indirect_tool_calls: int = 0
    """Search or fetch calls the model made from inside a code sandbox. A failure there
    is not reported to the caller, so ``tool_errors`` cannot be trusted to be complete
    when this is above zero."""
    fell_back: bool = False
    """True when a fallback model served part of the run; the cost estimate is then approximate."""
    opening_cache_read: int | None = None
    """Tokens of the opening prompt that were read from the cache: 0 means it was not
    cached yet, ``None`` that the provider did not say. Shows whether one request reused
    the shared prompt of an earlier one."""

    @property
    def complete(self) -> bool:
        return self.stop_reason == FINISHED

    @property
    def truncated(self) -> bool:
        return self.stop_reason == "max_tokens"


ProgressCallback = Callable[[str], None]
"""Called with short status lines while a request runs, e.g. the query of each web search."""

# The start of each kind of status line. A client writes "searching: <query>"; a caller
# that wants structure (the web app) reads the kind back from the same names.
SEARCHING = "searching"
OPENING = "opening"
SEARCH_NOT_RUN = "search not run"
PAGE_NOT_OPENED = "page not opened"


class LLMError(RuntimeError):
    """Any provider failure, with a message written for the terminal.

    ``partial_text`` carries text the model had written when the run failed without a
    final answer, so a caller can keep it instead of losing what was paid for.
    """

    def __init__(self, message: str, partial_text: str = "") -> None:
        super().__init__(message)
        self.partial_text = partial_text


class LLMClient(Protocol):
    def complete(self, request: LLMRequest) -> LLMResponse: ...
