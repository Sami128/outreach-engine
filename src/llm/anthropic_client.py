"""Anthropic implementation of :class:`LLMClient` on the Messages API.

Design notes:

* Requests stream so a long research run never trips the HTTP timeout. The SDK
  assembles the final message; this module only watches events for progress.
* Web search and web fetch are Anthropic's server-side tools: Claude searches
  and opens pages on Anthropic's side and the results come back as content
  blocks. The model also writes short working notes between tool calls. Only
  the text after the last tool block is the answer (see :func:`split_answer`);
  the notes are kept apart.
* A refused or failed tool call is not an exception. It arrives as a result
  block carrying an error code, which :func:`collect_tool_errors` counts. That
  only works for calls the model makes itself: the newer tool versions also let
  it call search from inside a code sandbox to filter results, and a failure in
  there never surfaces. ``direct_tool_calls`` asks for direct calls only, and
  :func:`count_indirect_calls` reports any that went through the sandbox anyway.
* When the server pauses a long tool loop (``stop_reason == "pause_turn"``) the
  turn is sent back unchanged so it resumes, in the same code-execution
  container and with what is left of the run's search and fetch budgets.
* Prompt caching is automatic (a top-level ``cache_control``): the tool loop
  re-reads its growing context at every step, and cached re-reads cost a
  fraction of fresh input. Usage keeps cached tokens apart from ``input_tokens``.
* ``fallbacks="default"`` (beta) lets Anthropic rerun the request on a sibling
  model if a safety classifier declines it. The response says when that
  happened, because the cost estimate is then approximate.
* Every failure leaves as an :class:`LLMError` with one readable line that says
  what the run had already used, and carries whatever text the model had
  written. Nothing raised by the SDK or the stream is allowed to surface as a
  traceback after money has been spent.
"""

from __future__ import annotations

from typing import Any

import anthropic

from .base import (
    OPENING,
    PAGE_NOT_OPENED,
    SEARCH_NOT_RUN,
    SEARCHING,
    Citation,
    LLMError,
    LLMRequest,
    LLMResponse,
    ProgressCallback,
    ToolError,
    Usage,
)

WEB_SEARCH_TOOL_TYPE = "web_search_20260209"
WEB_FETCH_TOOL_TYPE = "web_fetch_20260209"
FALLBACK_BETA = "server-side-fallback-2026-07-01"
MAX_PAUSE_RESUMES = 5
EFFORT_LEVELS = ("low", "medium", "high", "xhigh", "max")

_TOOL_USE_TYPES = frozenset({"tool_use", "server_tool_use", "mcp_tool_use"})
_RETRYABLE_STREAM_ERRORS = frozenset({"rate_limit_error", "overloaded_error"})
# 429s that waiting cannot fix. Looked up by name so an older SDK without them still imports.
_SPEND_LIMIT_ERRORS = tuple(
    error
    for error in (
        getattr(anthropic, name, None)
        for name in ("EnforcedSpendLimitReachedError", "ContractSpendLimitReachedError")
    )
    if error is not None
)


class _StreamCutShort(Exception):
    """The response body ended cleanly before the message's closing events arrived."""


class AnthropicClient:
    def __init__(
        self,
        model: str,
        max_tokens: int,
        effort: str,
        web_search_max_uses: int,
        on_progress: ProgressCallback | None = None,
        sdk_client: Any | None = None,
        web_fetch_max_uses: int = 0,
        web_fetch_max_content_tokens: int | None = None,
        prompt_caching: bool = False,
        direct_tool_calls: bool = False,
    ) -> None:
        if effort not in EFFORT_LEVELS:
            raise LLMError(f"llm.effort must be one of {', '.join(EFFORT_LEVELS)}; got {effort!r}.")
        self.model = model
        self.max_tokens = max_tokens
        self.effort = effort
        self.web_search_max_uses = web_search_max_uses
        self.web_fetch_max_uses = web_fetch_max_uses
        self.web_fetch_max_content_tokens = web_fetch_max_content_tokens
        self.prompt_caching = prompt_caching
        self.direct_tool_calls = direct_tool_calls
        self._on_progress = on_progress
        self._in_flight = Usage()
        self._in_flight_blocks: list[Any] = []
        self._client = sdk_client if sdk_client is not None else _new_sdk_client()
        _require_credentials(self._client)

    def complete(self, request: LLMRequest) -> LLMResponse:
        messages: list[dict[str, Any]] = [{"role": "user", "content": request.user}]
        content: list[Any] = []
        usage = Usage()
        fell_back = False
        container_id: str | None = None
        opening_cache_read: int | None = None
        self._in_flight = Usage()
        self._in_flight_blocks = []

        try:
            for attempt in range(MAX_PAUSE_RESUMES + 1):
                tools = self._tools(request, used=usage)
                message = self._stream_one_turn(request.system, messages, tools, container_id)
                if attempt == 0:
                    opening_cache_read = _opening_cache_read(message)
                content.extend(message.content)
                usage = usage + _usage_of(message)
                fell_back = fell_back or _served_by_fallback(message)
                container = getattr(message, "container", None)
                if container is not None:
                    container_id = container.id
                if message.stop_reason != "pause_turn" or attempt == MAX_PAUSE_RESUMES:
                    break
                # The server stopped a long tool loop; resend the turn as-is to continue it.
                self._progress("research loop paused by the server, resuming")
                messages.append({"role": "assistant", "content": message.content})
        except Exception as exc:
            # One translation point for everything the SDK, the network or the stream
            # parser can raise. The original exception stays attached as the cause.
            mid_run = bool(self._in_flight.input_tokens or self._in_flight.web_searches)
            try:
                reason = describe_failure(exc, self.model, mid_run)
            except Exception:  # wording an error must never be what loses the spend line
                reason = f"The request failed ({type(exc).__name__})."
            # Text from finished turns plus whatever the failed request had streamed.
            written = join_notes(content + list(self._in_flight_blocks))
            raise LLMError(
                _with_spend(reason, usage, self._in_flight), partial_text=written
            ) from exc

        if message.stop_reason == "refusal":
            category = getattr(message.stop_details, "category", None) or "unspecified"
            reason = f"The model declined this request (category: {category})."
            raise LLMError(_with_spend(reason, usage), partial_text=join_notes(content))

        notes, answer = split_answer(content)
        text = join_text(answer)
        interim_text = join_notes(notes)
        if not text.strip():
            wrote = (
                f" It wrote {len(interim_text):,} characters before its last tool call."
                if interim_text
                else ""
            )
            reason = f"The model returned no final answer (stop reason: {message.stop_reason})."
            raise LLMError(_with_spend(reason + wrote, usage), partial_text=interim_text)

        return LLMResponse(
            text=text,
            model=message.model,
            usage=usage,
            citations=collect_citations(answer),
            stop_reason=message.stop_reason,
            interim_text=interim_text,
            tool_errors=collect_tool_errors(content),
            indirect_tool_calls=count_indirect_calls(content),
            fell_back=fell_back,
            opening_cache_read=opening_cache_read,
        )

    def _stream_one_turn(
        self,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        container_id: str | None,
    ) -> Any:
        params: dict[str, Any] = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "system": system,
            "messages": messages,
            "output_config": {"effort": self.effort},
            "betas": [FALLBACK_BETA],
            "fallbacks": "default",
        }
        if tools:
            params["tools"] = tools
        if container_id:
            # Server tools that ran in a container reject a follow-up that leaves it out.
            params["container"] = container_id
        if self.prompt_caching:
            # Two cache points. The first sits at the end of the system prompt, the part
            # that is identical from one request to the next, so a later request (the next
            # lead in a batch) reads it from the cache instead of paying for it again.
            params["system"] = [
                {"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}
            ]
            # The second is automatic and follows the growing tool loop: each step re-reads
            # everything gathered so far, and those re-reads are billed at a fraction of
            # the input price. A paused turn that is resent hits it too.
            params["cache_control"] = {"type": "ephemeral"}

        # A lower bound on what this request has used, and the blocks it has streamed so
        # far, for the error if it fails midway. Final figures only arrive at the end.
        self._in_flight = Usage()
        self._in_flight_blocks = []
        with self._client.beta.messages.stream(**params) as stream:
            for event in stream:
                # The snapshot's block list is updated in place as the stream continues.
                self._in_flight_blocks = stream.current_message_snapshot.content
                if event.type == "message_start":
                    self._in_flight = Usage(input_tokens=event.message.usage.input_tokens)
                elif event.type == "content_block_stop":
                    block = stream.current_message_snapshot.content[event.index]
                    self._report(block)
                    if block.type == "web_search_tool_result" and not _error_code(block):
                        self._in_flight += Usage(web_searches=1)
                    elif block.type == "web_fetch_tool_result" and not _error_code(block):
                        self._in_flight += Usage(web_fetches=1)
            message = stream.get_final_message()
        if message.stop_reason is None:
            # The body ended without its closing events (the SDK does not check). What
            # arrived is partial and its usage is not final, so this is a mid-request
            # failure: keep the in-flight figures and blocks for the error.
            self._in_flight_blocks = message.content
            raise _StreamCutShort
        self._in_flight = Usage()
        self._in_flight_blocks = []
        return message

    def _report(self, block: Any) -> None:
        if block.type == "server_tool_use" and block.name == "web_search":
            query = block.input.get("query") if isinstance(block.input, dict) else None
            self._progress(f"{SEARCHING}: {query}" if query else SEARCHING)
        elif block.type == "web_search_tool_result" and _error_code(block):
            self._progress(f"{SEARCH_NOT_RUN}: {_error_code(block)}")
        elif block.type == "server_tool_use" and block.name == "web_fetch":
            url = block.input.get("url") if isinstance(block.input, dict) else None
            self._progress(f"{OPENING}: {url}" if url else f"{OPENING} a page")
        elif block.type == "web_fetch_tool_result" and _error_code(block):
            self._progress(f"{PAGE_NOT_OPENED}: {_error_code(block)}")

    def _progress(self, line: str) -> None:
        """Report progress. A callback that fails is switched off, never allowed to end a run."""
        if self._on_progress is None:
            return
        try:
            self._on_progress(line)
        except Exception:
            self._on_progress = None

    def _tools(self, request: LLMRequest, used: Usage) -> list[dict[str, Any]]:
        # max_uses applies per API request, so a resumed turn gets what is left of the run's
        # budget. A tool has to stay declared because the resent turn contains its blocks,
        # hence at least 1: a resumed run can overshoot a cap by one call per resume.
        tools: list[dict[str, Any]] = []
        # Without this the model may call a tool from inside its code sandbox, where a
        # refused or failed call is only visible to the model, never to this client.
        direct: dict[str, Any] = {"allowed_callers": ["direct"]} if self.direct_tool_calls else {}
        if request.web_search:
            remaining = max(self.web_search_max_uses - used.web_searches, 1)
            search = {
                "type": WEB_SEARCH_TOOL_TYPE,
                "name": "web_search",
                "max_uses": remaining,
                **direct,
            }
            tools.append(search)
        if request.web_fetch and self.web_fetch_max_uses > 0:
            remaining = max(self.web_fetch_max_uses - used.web_fetches, 1)
            fetch: dict[str, Any] = {
                "type": WEB_FETCH_TOOL_TYPE,
                "name": "web_fetch",
                "max_uses": remaining,
                **direct,
            }
            if self.web_fetch_max_content_tokens:
                # Caps how much of each page enters the context, which bounds the cost.
                fetch["max_content_tokens"] = self.web_fetch_max_content_tokens
            tools.append(fetch)
        return tools


def _new_sdk_client() -> Any:
    try:
        # Credentials come from the environment (ANTHROPIC_API_KEY, loaded from .env).
        return anthropic.Anthropic()
    except Exception as exc:
        raise LLMError(f"Could not create the Anthropic client: {exc}") from exc


def _require_credentials(client: Any) -> None:
    """Fail early with a readable message; the SDK only notices at request time."""
    found = (getattr(client, name, None) for name in ("api_key", "auth_token", "credentials"))
    if all(value is None for value in found):
        raise LLMError(
            "No Anthropic credentials found. Copy .env.example to .env and set "
            "ANTHROPIC_API_KEY (the value must not be blank)."
        )


def describe_failure(exc: Exception, model: str, mid_run: bool = False) -> str:
    """One readable line for anything a request can raise, most specific case first."""
    api_message = _text(getattr(exc, "api_message", None))
    if isinstance(exc, _StreamCutShort):
        return "The response stream ended before the message was complete."
    if isinstance(exc, anthropic.AuthenticationError):
        return "Authentication failed. Check ANTHROPIC_API_KEY in .env."
    if isinstance(exc, _SPEND_LIMIT_ERRORS):
        return (
            f"The account has reached its spend limit ({api_message or 'no detail given'}). "
            "Waiting will not help; check the limits in the Anthropic console."
        )
    if isinstance(exc, anthropic.RateLimitError):
        detail = f" ({api_message})" if api_message else ""
        return f"Rate limited by the Anthropic API{detail}. Wait a minute and retry."
    if isinstance(exc, anthropic.NotFoundError):
        detail = api_message or "the response was not an API error body"
        return (
            f"The API answered 404 not found ({detail}). If that names the model, check "
            f"llm.model in config/settings.yaml (now {model!r})."
        )
    if isinstance(exc, anthropic.APIStatusError):
        return _describe_status_error(exc)
    if isinstance(exc, anthropic.APIConnectionError):
        if mid_run:
            return f"The connection to the Anthropic API dropped mid-run: {exc}"
        return f"Could not reach the Anthropic API: {exc}"
    if isinstance(exc, anthropic.AnthropicError):
        return f"Anthropic SDK error: {exc}"
    # Not an SDK error: a malformed stream, an empty 200 from a proxy, or a bug in this
    # module. Keep the type name so it stays diagnosable, and only the first line.
    detail = (str(exc).splitlines() or [""])[0][:200]
    what = f"{type(exc).__name__}: {detail}" if detail else type(exc).__name__
    return f"The response from the Anthropic API could not be read ({what})."


def _text(value: Any) -> str | None:
    """``value`` if it is a non-empty string. A proxy can put anything in an error body."""
    return value if isinstance(value, str) and value else None


def _describe_status_error(exc: Any) -> str:
    kind = _text(getattr(exc, "type", None))
    detail = _text(getattr(exc, "api_message", None)) or "the response was not an API error body"
    if exc.status_code < 400:
        # An error event sent inside an already-open 200 stream.
        if kind in _RETRYABLE_STREAM_ERRORS:
            return (
                "The Anthropic API was rate limited or overloaded mid-run. "
                "Wait a minute and retry."
            )
        return f"The Anthropic API ended the stream early ({kind or 'error'}): {detail}"
    request_id = _text(getattr(exc, "request_id", None))
    if request_id:
        detail += f"; request id {request_id}"
    return f"Anthropic API error {exc.status_code}: {detail}"


def _with_spend(message: str, usage: Usage, in_flight: Usage | None = None) -> str:
    """Append what the run already used, so a failure does not hide what was billed."""
    parts = [message]
    if usage != Usage():
        tokens = f"{usage.input_tokens:,} input / {usage.output_tokens:,} output tokens"
        if usage.cached_tokens:
            tokens += f", {usage.cached_tokens:,} cached input tokens"
        parts.append(f"Already used: {tokens}, {_tool_calls(usage)}.")
    if in_flight is not None and in_flight != Usage():
        parts.append(
            f"The request that failed had used at least {in_flight.input_tokens:,} input "
            f"tokens and {_tool_calls(in_flight)}."
        )
    return " ".join(parts)


def _tool_calls(usage: Usage) -> str:
    calls = f"{usage.web_searches} web searches"
    if usage.web_fetches:
        calls += f", {usage.web_fetches} page fetches"
    return calls


# Pure helpers below take SDK blocks and return plain data; they are unit-tested with fakes.


def is_tool_block(block: Any) -> bool:
    return block.type in _TOOL_USE_TYPES or block.type.endswith("_tool_result")


def split_answer(content: list[Any]) -> tuple[list[Any], list[Any]]:
    """Split blocks into (working notes, final answer) at the last tool block.

    The model interleaves short notes with tool calls, so text before the last
    tool block is not the answer. Thinking and fallback blocks are not
    boundaries. Known limit: if a model writes part of its answer, calls a tool
    and then continues, the early part lands in the notes. No block-level rule
    can tell that apart from a note, so the notes are returned as
    ``LLMResponse.interim_text`` and the caller decides what they are.
    """
    last = max((index for index, block in enumerate(content) if is_tool_block(block)), default=-1)
    return content[: last + 1], content[last + 1 :]


def join_text(content: list[Any]) -> str:
    """Concatenate text blocks. The API splits text at citation boundaries, so no separator."""
    return "".join(block.text for block in content if block.type == "text")


def join_notes(content: list[Any]) -> str:
    """Working notes as readable text: one paragraph per run of text between tool calls.

    Text blocks inside a run are joined directly, like :func:`join_text`. Runs are kept
    apart so that a heading written after a tool call still starts its own line and a
    caller can recognise a dropped draft.
    """
    runs: list[str] = []
    current: list[str] = []
    for block in content:
        if block.type == "text":
            current.append(block.text)
        elif is_tool_block(block) and current:
            runs.append("".join(current))
            current = []
    if current:
        runs.append("".join(current))
    return "\n\n".join(run.strip() for run in runs if run.strip())


def collect_citations(content: list[Any]) -> tuple[Citation, ...]:
    """Unique web citations in order of first appearance."""
    seen: dict[str, Citation] = {}
    for block in content:
        if block.type != "text":
            continue
        for citation in block.citations or []:
            if citation.type == "web_search_result_location" and citation.url not in seen:
                title = (citation.title or "").strip() or citation.url
                seen[citation.url] = Citation(url=citation.url, title=title)
    return tuple(seen.values())


def collect_tool_errors(content: list[Any]) -> tuple[ToolError, ...]:
    """Count tool results that carry an error code instead of a result.

    A script that exits non-zero inside code execution is routine and is not
    counted; only refusals and failures reported by the tool itself are.
    """
    counts: dict[tuple[str, str], int] = {}
    for block in content:
        if not block.type.endswith("_tool_result"):
            continue
        code = _error_code(block)
        if code:
            key = (block.type.removesuffix("_tool_result"), code)
            counts[key] = counts.get(key, 0) + 1
    return tuple(ToolError(tool, code, count) for (tool, code), count in counts.items())


def count_indirect_calls(content: list[Any]) -> int:
    """Search and fetch calls made from inside the model's code sandbox, not directly.

    Each tool-use block records its caller. For a call from the sandbox the result,
    including any error, goes back to the model's script and not to this client.
    """
    indirect = 0
    for block in content:
        if block.type == "server_tool_use" and block.name in ("web_search", "web_fetch"):
            caller = getattr(block, "caller", None)
            if caller is not None and getattr(caller, "type", "direct") != "direct":
                indirect += 1
    return indirect


def _error_code(block: Any) -> str | None:
    """The error code of a tool result block, or ``None`` when it holds a result."""
    code = getattr(block.content, "error_code", None)
    return str(code) if code else None


def _served_by_fallback(message: Any) -> bool:
    # The usage entry is the documented signal; the block only marks a switch inside the text.
    if any(block.type == "fallback" for block in message.content):
        return True
    iterations = getattr(message.usage, "iterations", None) or ()
    return any(getattr(entry, "type", None) == "fallback_message" for entry in iterations)


def _opening_cache_read(message: Any) -> int | None:
    """Cached tokens read on the request's first model step, or ``None`` if not reported.

    The first step sees only the opening prompt, so this is how much of it an
    earlier request had already paid to cache.
    """
    steps = getattr(message.usage, "iterations", None)
    if not steps:
        return None
    return getattr(steps[0], "cache_read_input_tokens", None)


def _usage_of(message: Any) -> Usage:
    usage = message.usage
    server_tools = usage.server_tool_use
    return Usage(
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
        web_searches=server_tools.web_search_requests if server_tools else 0,
        cache_write_tokens=getattr(usage, "cache_creation_input_tokens", None) or 0,
        cache_read_tokens=getattr(usage, "cache_read_input_tokens", None) or 0,
        web_fetches=getattr(server_tools, "web_fetch_requests", None) or 0,
    )
