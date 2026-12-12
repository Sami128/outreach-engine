"""What every agent shares: prompt assembly, run notes, reporting and safe saving.

An agent module (``competitive_brief``, ``lead_followup``) owns what it
researches and what its output file looks like. Everything else lives here,
once, so the agents cannot drift apart.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import sys
from collections.abc import Callable
from pathlib import Path

from . import context, report
from .llm import LLMRequest, LLMResponse, Usage, estimate_cost
from .settings import LLMSettings, Settings, display_path

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_INCOMPLETE = 3  # not 2: argparse already uses 2 for a bad command line
EXIT_INTERRUPTED = 130

_INCOMPLETE_REASONS = {
    "max_tokens": (
        "the output hit max_tokens and is cut off; raise llm.max_tokens in config/settings.yaml"
    ),
    "model_context_window_exceeded": (
        "the model's context window filled up before it finished; "
        "lower the web search and fetch budgets in config/settings.yaml"
    ),
    "pause_turn": "the research loop was still paused when the run gave up",
}


# ----------------------------------------------------------------------- prompt assembly


def system_prompt(instructions: str, brand_brain: context.BrandBrain, what: str = "brief") -> str:
    """The part of a request that never changes within a run: agent file, then brand brain.

    Keeping this identical from request to request is what lets the provider
    cache it, so nothing that varies (the date, a lead, a budget) belongs here.
    """
    return f"{instructions}\n\n{brand_brain_section(brand_brain, what)}"


def brand_brain_section(brand_brain: context.BrandBrain, what: str = "brief") -> str:
    parts = [
        "# Brand brain",
        "The documents below describe the consultant you work for. "
        "Use them to decide what matters and how to write.",
    ]
    absent = [f"{name} (missing)" for name in brand_brain.missing]
    absent += [f"{name} (empty)" for name in brand_brain.empty]
    if absent:
        # Without this the model is told it has the files and fills the gap by guessing.
        parts.append(
            f"Not provided: {', '.join(absent)}. Do not guess their contents. "
            f"Where the {what} depends on one of them, say it was not provided."
        )
    if brand_brain.documents:
        parts.append(context.render_documents(brand_brain.documents))
    return "\n\n".join(parts)


def searches(count: int) -> str:
    return "1 web search" if count == 1 else f"{count} web searches"


def fetches(count: int) -> str:
    return "1 page fetch" if count == 1 else f"{count} page fetches"


def run_notes(
    search_budget: int,
    fetch_budget: int = 0,
    *,
    scope: str = "this run",
    share: str = "",
    what: str = "brief",
    pages: str = "a competitor's homepage, blog or pricing page",
    where: str = "in the Checked line",
    extra: tuple[str, ...] = (),
) -> str:
    """Facts about a request that the model cannot see for itself.

    ``scope`` is what the budget covers ("this run", "this lead"), ``share`` an
    optional hint on how to spread it, ``where`` the place in the output where
    the model should report a refused call, and ``extra`` any further notes an
    agent needs. The output rule mirrors the client exactly: only text after
    the last tool call of any kind is kept.
    """
    budget = f"at most {searches(search_budget)} for {scope}"
    if share:
        budget += f", {share}"
    if fetch_budget > 0:
        tools = (
            "- Tools: web search and web fetch. Web fetch opens a page so you can read it "
            f"directly: {pages}, or a source that a "
            "search turned up. It can only open a URL that already appears in this "
            "conversation or in a search result. Do not spend a fetch on LinkedIn: the tool "
            "refuses linkedin.com and the refused attempt still uses up a fetch. Use web "
            f"search for LinkedIn and say {where} that the page could not be "
            "opened. If another site refuses a fetch, say so there too. Search results are "
            "indexed snapshots that can be weeks or months old, so prefer the page itself.\n"
        )
        budget += f"{', and' if share else ' and'} at most {fetches(fetch_budget)}"
        budget_line = (
            f"- Budget: {budget}. Plan them before you start, and spend fetches on the "
            "pages that carry the facts you will state. If a search or fetch fails or is "
            f"refused, name the error {where}. Do not report a limit unless a "
            "call returned one.\n"
        )
    else:
        tools = (
            "- Tools: web search. Nothing can open a URL directly, though you may be able to "
            "run code to filter search results. You see search results and indexed snapshots "
            "of pages, which can be weeks or months old. When a finding comes from a "
            "snapshot, say how old it is if you can tell.\n"
        )
        budget_line = (
            f"- Budget: {budget}. Plan them "
            "before you start. If a search fails or is refused, name the error "
            f"{where}. Do not report a limit unless a search returned one.\n"
        )
    lines = (
        "## Run notes from the app\n\n"
        f"{tools}"
        f"{budget_line}"
        "- Output: finish all research and all tool use before you start writing. Only what "
        "you write after your last tool call of any kind is saved, exactly as written, so "
        f"write only the {what} and do not call a tool once you have started it."
    )
    return lines + "".join(f"\n- {note}" for note in extra)


def with_model(settings: Settings, model: str | None) -> Settings:
    """``settings`` with the model replaced, for a one-off ``--model`` override."""
    if model is None:
        return settings
    return dataclasses.replace(settings, llm=dataclasses.replace(settings.llm, model=model))


# ------------------------------------------------------------------- judging a response


def dropped_draft(response: LLMResponse) -> bool:
    """True when the text set aside as working notes contains headings.

    The answer is whatever the model wrote after its last tool call. Headings in
    the earlier text mean it started writing, used a tool, and carried on, so
    part of the output is missing from the saved file.
    """
    return bool(report.headings(response.interim_text, max_level=6))


def notes_worth_keeping(response: LLMResponse) -> bool:
    """Keep the notes when they may hold real content: headings, or more text than the answer."""
    notes = response.interim_text
    return bool(notes) and (dropped_draft(response) or len(notes) > len(response.text))


def is_complete(response: LLMResponse) -> bool:
    return response.complete and not dropped_draft(response)


def run_warnings(
    response: LLMResponse,
    search_cap: int,
    notes_path: Path | None = None,
    what: str = "brief",
) -> list[str]:
    """Everything about a response that the user should not have to take on trust."""
    warnings = []
    if not response.complete:
        reason = response.stop_reason
        warnings.append(
            _INCOMPLETE_REASONS.get(reason, f"the model stopped early ({reason})")
            + f"; the {what} is marked incomplete"
        )
    for error in response.tool_errors:
        calls_word = "call" if error.count == 1 else "calls"
        tool = error.tool.replace("_", " ")
        warnings.append(f"{error.count} {tool} {calls_word} did not run: {error.code}")

    if response.indirect_tool_calls:
        count = response.indirect_tool_calls
        calls_word = "call" if count == 1 else "calls"
        warnings.append(
            f"{count} search or fetch {calls_word} ran inside the model's code sandbox, where "
            "a failed or refused call is not visible to the app; check the model's own notes"
        )

    searched = response.usage.web_searches
    if searched == 0:
        warnings.append(f"no web search ran; this {what} was written without research")
    elif searched > search_cap:
        warnings.append(
            f"{searches(searched)} ran, over the cap of {search_cap}; "
            "the cap applies per API request and this run was resumed"
        )

    if notes_worth_keeping(response):
        size = f"{len(response.interim_text):,} characters"
        kept = f"kept in {display_path(notes_path)}" if notes_path else "not saved"
        if dropped_draft(response):
            warnings.append(
                f"the model wrote {size}, including headings, before its last tool call; "
                f"that text is not in the {what}, which is marked possibly incomplete. "
                f"It was {kept}"
            )
        else:
            warnings.append(
                f"the model's working notes ({size}) are longer than the {what}; "
                f"they were {kept}"
            )
    return warnings


# ----------------------------------------------------------------------------- reporting


def calls(usage: Usage, search_cap: int, fetch_cap: int) -> str:
    """Searches used out of the cap, plus page fetches when web fetch is on."""
    text = f"{usage.web_searches} of {search_cap} web searches"
    if fetch_cap > 0:
        text += f", {usage.web_fetches} of {fetch_cap} page fetches"
    return text


def tokens_text(usage: Usage) -> str:
    """Token counts for a provenance line, with cached input shown apart."""
    text = f"{usage.input_tokens:,} input / {usage.output_tokens:,} output tokens"
    if usage.cached_tokens:
        text += f", {usage.cached_tokens:,} cached input tokens"
    return text


def cost_line(model: str, usage: Usage, fell_back: bool = False) -> str:
    cost = estimate_cost(model, usage)
    if cost is None:
        return f"Estimated cost: unknown (no price on file for {model})"
    caveats = ["list prices"]
    if fell_back:
        caveats.append("approximate, a fallback model served part of the run")
    return (
        f"Estimated cost: ${cost:.4f} ({'; '.join(caveats)}). "
        "The console's billing page is authoritative."
    )


def print_header(
    title: str, llm: LLMSettings, brand_brain: context.BrandBrain, limits: str
) -> None:
    """The opening lines every agent prints: what will run, and with which context."""
    print(f"Marketing Engine: {title}")
    print(f"  model: {llm.model}, effort: {llm.effort}, {limits}")
    loaded = ", ".join(d.name for d in brand_brain.documents) or "none"
    print(f"  brand brain: {loaded}")
    for name in brand_brain.missing:
        print(f"  warning: brand-brain/{name} not found")
    for name in brand_brain.empty:
        print(f"  warning: brand-brain/{name} is empty and was left out")


def limits_text(search_cap: int, fetch_cap: int) -> str:
    text = f"up to {searches(search_cap)}"
    if fetch_cap > 0:
        text += f" and {fetches(fetch_cap)}"
    return text


def print_dry_run(request: LLMRequest) -> None:
    print(f"\n{'=' * 20} SYSTEM PROMPT ({len(request.system):,} chars) {'=' * 20}\n")
    print(request.system)
    print(f"\n{'=' * 20} USER MESSAGE ({len(request.user):,} chars) {'=' * 20}\n")
    print(request.user)
    print("\nDry run: no API call was made.")


def fail(reason: object) -> int:
    print(f"error: {reason}", file=sys.stderr)
    return EXIT_ERROR


def no_brand_brain(what: str) -> int:
    return fail(
        f"brand-brain/ has no usable .md files, so the {what} would not be grounded in "
        "anything. Add your files (see brand-brain/README.md) or use --dry-run."
    )


# ------------------------------------------------------------------------- safe saving


def save_notes(text: str, stem: str, today: dt.date) -> Path | None:
    """Keep text that is not in the main output. Returns ``None`` if it could not be written."""
    try:
        return report.save_report(text.strip() + "\n", stem, today)
    except Exception:
        return None


def print_unsaved(text: str, what: str) -> None:
    """Last resort for text that could not be written to a file: put it on stdout."""
    print(f"  {what} could not be saved; it follows on stdout", file=sys.stderr)
    print(f"\n----- {what} -----\n{text.strip()}\n----- end -----")


def keep_partial_text(text: str, stem: str, today: dt.date) -> None:
    """After a failed request, keep whatever the model had written; it was paid for."""
    if not text.strip():
        return
    path = save_notes(text, stem, today)
    if path is not None:
        print(f"  the text the model had written was kept in {display_path(path)}", file=sys.stderr)
    else:
        print_unsaved(text, "the text the model had written")


# ------------------------------------------------------------------------ command line


def prepare_streams() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            # A console that cannot show a character must not end a run that was paid for.
            stream.reconfigure(errors="replace")


def guarded(run: Callable[[list[str] | None], int], argv: list[str] | None) -> int:
    """Run an agent's entry point so that Ctrl-C at any moment exits cleanly."""
    try:
        return run(argv)
    except KeyboardInterrupt:
        print("\ninterrupted", file=sys.stderr)
        return EXIT_INTERRUPTED
