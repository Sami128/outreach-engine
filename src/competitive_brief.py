"""Competitive brief agent.

Loads the brand brain, the agent instructions, the competitor list and the
previous brief, asks Claude to research each competitor with web search and
web fetch, and saves a dated brief to ``outputs/``. Run from the project root::

    python -m src.competitive_brief                 # research and save the brief
    python -m src.competitive_brief --dry-run       # print the prompt, call nothing
    python -m src.competitive_brief --model claude-opus-5-5
    python -m src.competitive_brief --no-baseline   # ignore the previous brief

Exit codes:

* 0: a complete brief was saved (or a dry run finished).
* 1: the run failed; one line says why. If a brief existed but could not be
  saved, it is printed to stdout.
* 2: the command line was wrong (argparse's own code).
* 3: a brief was saved but is incomplete or possibly incomplete; the file says so.
* 130: interrupted.
"""

from __future__ import annotations

import argparse
import dataclasses
import datetime as dt
import re
import sys
from pathlib import Path
from typing import Any

from . import common, context, report, runlog
from .common import (
    EXIT_ERROR,
    EXIT_INCOMPLETE,
    EXIT_INTERRUPTED,
    EXIT_OK,
    dropped_draft,
    is_complete,
    notes_worth_keeping,
    run_warnings,
)
from .llm import LLMError, LLMRequest, LLMResponse, create_client
from .settings import Settings, display_path, load_settings

AGENT_FILE = "competitive-intel-agent.md"
OUTPUT_STEM = "competitive-brief"
NOTES_STEM = "competitive-brief-notes"
_EARLY_TEXT = "the text written before the last tool call"

_THREAT = re.compile(r"Threat\s+Level[\s*_:–-]*(Low|Medium|High)\b[\s*_.:,–-]*([^\n]*)", re.I)
_COMPETITOR_PREFIX = re.compile(r"^Competitor\s+\d+\s*[-–:]\s*", re.I)

__all__ = ["EXIT_ERROR", "EXIT_INCOMPLETE", "EXIT_INTERRUPTED", "EXIT_OK", "main"]


@dataclasses.dataclass(frozen=True)
class Baseline:
    """The previous brief, used so a new one reports changes instead of repeating itself."""

    name: str
    day: dt.date
    text: str


@dataclasses.dataclass(frozen=True)
class BriefInputs:
    request: LLMRequest
    brand_brain: context.BrandBrain
    competitors: tuple[context.Competitor, ...]
    baseline: Baseline | None = None


def build_inputs(
    settings: Settings, today: dt.date, use_baseline: bool = True, only: str | None = None
) -> BriefInputs:
    """Assemble the prompt.

    The agent file is the system prompt, followed by the brand-brain documents.
    The user message carries what changes per run: the date, the competitors,
    the previous brief as a baseline, and run notes that tell the model what
    this app can and cannot do.
    """
    brand_brain = context.load_brand_brain(settings.brand_brain_files)
    instructions = context.load_agent_instructions(AGENT_FILE)
    competitors = context.load_competitors()
    if only is not None:
        # A brief about one tracked competitor (the hosted demo's small run).
        competitors = tuple(c for c in competitors if c.name.casefold() == only.casefold())
        if not competitors:
            raise ValueError(f"No tracked competitor is called {only!r}.")
    baseline = load_baseline() if use_baseline else None
    llm = settings.llm

    system = common.system_prompt(instructions, brand_brain)
    parts = [
        f"Today is {today:%A, %d %B %Y}.",
        "Research each of these competitors and write this week's competitive brief.",
        context.render_competitors(competitors),
    ]
    if baseline is not None:
        parts.append(_baseline_section(baseline, today))
    parts.append(_run_notes(llm.web_search_max_uses, len(competitors), llm.web_fetch_max_uses))
    request = LLMRequest(
        system=system,
        user="\n\n".join(parts),
        web_search=True,
        web_fetch=llm.web_fetch_max_uses > 0,
    )
    return BriefInputs(
        request=request, brand_brain=brand_brain, competitors=competitors, baseline=baseline
    )


def load_baseline() -> Baseline | None:
    """The most recent saved brief, without the app's own footer, or ``None`` on a first run."""
    found = report.latest_report(OUTPUT_STEM)
    if found is None:
        return None
    path, day = found
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ValueError(f"Could not read the previous brief {display_path(path)}: {exc}") from exc
    text = strip_app_footer(text)
    return Baseline(name=path.name, day=day, text=text) if text else None


def split_app_footer(brief: str) -> tuple[str, str]:
    """A saved brief as ``(what the model wrote, the footer this app appended)``."""
    return report.split_app_footer(brief)


def strip_app_footer(brief: str) -> str:
    """Remove the footer this app appends, leaving only what the model wrote."""
    return split_app_footer(brief)[0]


def _baseline_section(baseline: Baseline, today: dt.date) -> str:
    age = (today - baseline.day).days
    when = "earlier today" if age <= 0 else "1 day ago" if age == 1 else f"{age} days ago"
    return (
        "## Previous brief\n\n"
        f"The brief below is your own earlier output, saved as {baseline.name} "
        f"({baseline.day:%d %B %Y}, {when}). Use it as the baseline:\n\n"
        "- Report what has changed since it. Do not present something it already covers as "
        "new. Where nothing has changed for a competitor, say so in one line.\n"
        "- It was not verified. Re-check any fact you carry forward, and if you find it was "
        "wrong, correct it and say that the earlier brief had it wrong.\n\n"
        f"<previous_brief>\n{baseline.text}\n</previous_brief>"
    )


def _run_notes(search_budget: int, competitor_count: int, fetch_budget: int = 0) -> str:
    """The shared run notes, with the search budget spread across the competitors."""
    if search_budget >= competitor_count:
        share = f"about {search_budget // competitor_count} per competitor"
    else:
        share = (
            f"fewer than one per competitor ({competitor_count} tracked), so cover the most "
            "important first and say in the Checked line which you skipped"
        )
    return common.run_notes(search_budget, fetch_budget, share=share)


def render_brief(
    response: LLMResponse,
    today: dt.date,
    search_cap: int,
    notes_name: str | None = None,
    fetch_cap: int = 0,
) -> str:
    """The saved file: the brief, then one app footer below a rule.

    The footer lists the sources the API attached as citations, if any, says
    when the brief is or may be incomplete, and ends with a provenance line.
    Links inside the brief are written by the model.
    """
    text = response.text.strip()
    fence = report.open_fence(text)
    if fence:
        # A cut-off brief can end inside a code block, which would swallow the footer.
        text += f"\n{fence}"

    usage = response.usage
    footer = []
    if response.citations:
        links = "\n".join(
            f"- [{_link_text(c.title, c.url)}]({_link_target(c.url)})" for c in response.citations
        )
        footer.append(f"**Sources cited by the model**\n\n{links}")
    if not response.complete:
        footer.append(f"**Incomplete: the model stopped early ({response.stop_reason}).**")
    if dropped_draft(response):
        where = f" It was kept in `{notes_name}`." if notes_name else ""
        footer.append(
            "**Possibly incomplete: the model wrote text with headings before its last tool "
            f"call, and that text is not in this brief.{where}**"
        )
    footer.append(
        f"*Generated {today.isoformat()} by Marketing Engine with {response.model}. "
        f"{common.tokens_text(usage)}, {common.calls(usage, search_cap, fetch_cap)}.*"
    )
    return f"{text}\n\n---\n\n" + "\n\n".join(footer) + "\n"


def _link_text(title: str, url: str) -> str:
    """A page title made safe to sit inside markdown link brackets."""
    text = " ".join(title.split()) or url
    return re.sub(r"([\\\[\]<>`*_&])", r"\\\1", text)


def _link_target(url: str) -> str:
    """A URL made safe as a markdown link destination."""
    url = "".join(url.split())
    if re.search(r"[()<>]", url):
        return "<" + url.replace("<", "%3C").replace(">", "%3E") + ">"
    return url


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m src.competitive_brief",
        description="Research tracked competitors and save a dated competitive brief.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="assemble and print the prompt without calling the API",
    )
    parser.add_argument("--model", help="override llm.model from config/settings.yaml for this run")
    parser.add_argument(
        "--no-baseline",
        action="store_true",
        help="do not give the model the previous brief to compare against",
    )
    return parser.parse_args(argv)


def print_header(settings: Settings, inputs: BriefInputs) -> None:
    llm = settings.llm
    limits = common.limits_text(llm.web_search_max_uses, llm.web_fetch_max_uses)
    common.print_header("competitive brief", llm, inputs.brand_brain, limits)
    print(f"  competitors: {', '.join(c.name for c in inputs.competitors)}")
    baseline = inputs.baseline
    print(f"  baseline: {baseline.name if baseline else 'none, so this brief stands alone'}")


def print_summary(
    path: Path,
    response: LLMResponse,
    search_cap: int,
    notes_path: Path | None = None,
    fetch_cap: int = 0,
) -> None:
    print(f"\nSaved: {display_path(path)}")
    for warning in run_warnings(response, search_cap, notes_path):
        print(f"  warning: {warning}")

    text = response.text
    summary = executive_summary(text)
    if summary:
        print("\nSummary:")
        for line in summary.splitlines()[:8]:
            print(f"  {line}")
    sections = report.headings(text)
    if sections:
        print("\nSections: " + " | ".join(sections))

    usage = response.usage
    print(
        f"\nTokens: {usage.input_tokens:,} input, {usage.output_tokens:,} output; "
        f"web searches: {usage.web_searches} of {search_cap}"
        + (f"; page fetches: {usage.web_fetches} of {fetch_cap}" if fetch_cap > 0 else "")
    )
    if usage.cached_tokens:
        print(
            f"Cached input tokens: {usage.cache_write_tokens:,} written, "
            f"{usage.cache_read_tokens:,} read"
        )
    print(common.cost_line(response.model, response.usage, response.fell_back))


@dataclasses.dataclass(frozen=True)
class BriefRun:
    """One finished request and what became of it on disk."""

    response: LLMResponse
    body: str
    """The rendered file content, kept even when it could not be saved."""
    path: Path | None = None
    notes_path: Path | None = None
    notes_wanted: bool = False
    save_error: BaseException | None = None
    entry: dict[str, Any] | None = None
    """The run log entry, when the brief was saved."""


def research(settings: Settings, inputs: BriefInputs, on_progress: Any = None) -> LLMResponse:
    """Make the one request. Raises ``LLMError`` if it fails."""
    client = create_client(settings.llm, on_progress=on_progress)
    return client.complete(inputs.request)


def save(
    response: LLMResponse,
    settings: Settings,
    today: dt.date,
    started_at: dt.datetime | None = None,
) -> BriefRun:
    """Save the brief and any notes, then log the run.

    Used by the command line and the web app alike. It never raises for a failed
    save: the request is already paid for, so the caller always gets the
    rendered text back and decides how to show it.
    """
    search_cap = settings.llm.web_search_max_uses
    fetch_cap = settings.llm.web_fetch_max_uses
    keep_notes = notes_worth_keeping(response)
    notes_path: Path | None = None
    body = ""
    try:
        if keep_notes:
            notes_path = common.save_notes(response.interim_text, NOTES_STEM, today)
        notes_name = notes_path.name if notes_path else None
        body = render_brief(response, today, search_cap, notes_name, fetch_cap)
        path = report.save_report(body, OUTPUT_STEM, today)
    except (Exception, KeyboardInterrupt) as exc:
        body = body or render_brief(response, today, search_cap, fetch_cap=fetch_cap)
        return BriefRun(response, body, None, notes_path, keep_notes, exc)

    entry = runlog.record(
        runlog.BRIEF,
        file=path.name,
        model=response.model,
        usage=response.usage,
        status=runlog.COMPLETE if is_complete(response) else runlog.INCOMPLETE,
        started_at=started_at,
        fell_back=response.fell_back,
        details=brief_details(response, search_cap, fetch_cap, notes_path),
    )
    return BriefRun(response, body, path, notes_path, keep_notes, None, entry)


def brief_details(
    response: LLMResponse, search_cap: int, fetch_cap: int, notes_path: Path | None = None
) -> dict[str, Any]:
    """What the run log keeps about a brief, so a summary can be shown without re-reading it."""
    text = response.text
    return {
        "executive_summary": executive_summary(text),
        "threat_levels": threat_levels(text),
        "search_cap": search_cap,
        "fetch_cap": fetch_cap,
        "warnings": run_warnings(response, search_cap, notes_path),
    }


def executive_summary(brief: str) -> str:
    """The brief's summary section, or ``""`` if it has none."""
    return report.section(brief, "executive summary", level=2) or report.section(
        brief, "summary", level=2
    )


def threat_levels(brief: str) -> list[dict[str, str]]:
    """The threat level the brief gives each competitor: name, Low/Medium/High, and why."""
    found = (threat_level(title, body) for title, body in report.sections(brief, level=2))
    return [threat for threat in found if threat]


def threat_level(title: str, body: str) -> dict[str, str] | None:
    """The threat level one section gives its competitor, or ``None`` if it gives none."""
    match = _THREAT.search(body)
    if not match:
        return None
    return {
        "competitor": _COMPETITOR_PREFIX.sub("", title).strip(),
        "level": match.group(1).capitalize(),
        "reason": match.group(2).strip(),
    }


def _deliver(run: BriefRun, settings: Settings) -> int:
    """Report a finished run in the terminal and choose the exit code."""
    response = run.response
    search_cap = settings.llm.web_search_max_uses
    fetch_cap = settings.llm.web_fetch_max_uses
    notes_unsaved = run.notes_wanted and run.notes_path is None

    if run.path is None:
        interrupted = isinstance(run.save_error, KeyboardInterrupt)
        reason = "interrupted" if interrupted else run.save_error
        problem = f"error: could not save the brief ({reason}); printing it instead\n"
        print(problem, file=sys.stderr)
        print(run.body)
        if notes_unsaved:
            common.print_unsaved(response.interim_text, _EARLY_TEXT)
        for warning in run_warnings(response, search_cap, run.notes_path):
            print(f"  warning: {warning}", file=sys.stderr)
        cost = common.cost_line(response.model, response.usage, response.fell_back)
        print(cost, file=sys.stderr)
        return EXIT_INTERRUPTED if interrupted else EXIT_ERROR

    print_summary(run.path, response, search_cap, run.notes_path, fetch_cap)
    if notes_unsaved:
        common.print_unsaved(response.interim_text, _EARLY_TEXT)
    return EXIT_OK if is_complete(response) else EXIT_INCOMPLETE


def main(argv: list[str] | None = None) -> int:
    return common.guarded(_run, argv)


def _run(argv: list[str] | None) -> int:
    common.prepare_streams()
    args = parse_args(argv)
    today = dt.date.today()

    try:
        settings = common.with_model(load_settings(), args.model)
        inputs = build_inputs(settings, today, use_baseline=not args.no_baseline)
    except (OSError, ValueError) as exc:
        # A missing or malformed config, prompt or brand-brain file. The message names it.
        return common.fail(exc)

    print_header(settings, inputs)
    if args.dry_run:
        common.print_dry_run(inputs.request)
        return EXIT_OK
    if not inputs.brand_brain.documents:
        return common.no_brand_brain("brief")

    started_at = runlog.now()
    print("  researching (this can take a few minutes)...")
    try:
        response = research(settings, inputs, on_progress=lambda line: print(f"    {line}"))
    except LLMError as exc:
        common.fail(exc)
        common.keep_partial_text(exc.partial_text, NOTES_STEM, today)
        return EXIT_ERROR
    except KeyboardInterrupt:
        print("\ninterrupted; nothing was saved", file=sys.stderr)
        return EXIT_INTERRUPTED

    return _deliver(save(response, settings, today, started_at), settings)


if __name__ == "__main__":
    sys.exit(main())
