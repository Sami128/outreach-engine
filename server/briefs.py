"""Saved briefs, read back for the Competitive Brief page: the history list, and one
brief split into the parts the page lays out.

The files in ``outputs/`` are the source of truth. The run log only adds what a file
cannot say for itself, such as what the run cost.
"""

from __future__ import annotations

import datetime as dt
import re
from pathlib import Path
from typing import Any

from src import competitive_brief as brief
from src import report, runlog

from . import dashboard

_RULE = "\n---\n"
_CHECKED = re.compile(r"[\s*_]*Checked\b", re.I)
_INCOMPLETE = ("**Incomplete", "**Possibly incomplete")


def history(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Every saved brief, newest first, each with what the run log knows about it."""
    logged = _logged(entries)
    return [
        _item(path, day, version, logged.get(path.name))
        for path, day, version in report.saved_reports(brief.OUTPUT_STEM)
    ]


def read(name: str, entries: list[dict[str, Any]]) -> dict[str, Any] | None:
    """One saved brief with its text and its parts, or ``None`` if there is no such brief.

    ``name`` is looked up among the saved briefs and never joined to a path, so a
    request can only ever read a brief. Raises ``OSError`` or ``UnicodeDecodeError``
    if the file cannot be read.
    """
    for path, day, version in report.saved_reports(brief.OUTPUT_STEM):
        if path.name == name:
            text = path.read_text(encoding="utf-8")
            item = _item(path, day, version, _logged(entries).get(name), text)
            return {**item, "markdown": text, **parse(text)}
    return None


def parse(text: str) -> dict[str, Any]:
    """Split a saved brief into its title, opening lines, sections, notes and app footer.

    Nothing is dropped: every part of the file ends up in exactly one field.
    """
    body, footer = brief.split_app_footer(text)
    body, checked = _split_checked(body)
    title, rest = report.split_title(body)
    if report.headings(rest, max_level=1):
        # A second title is not a shape the agent writes. Show the text whole, not a guess.
        intro, sections = rest, []
    else:
        intro = report.lead_in(rest)
        sections = [_section(heading, part) for heading, part in report.sections(rest)]
    return {
        "title": title,
        "intro": intro,
        "sections": sections,
        "checked": checked,
        "footer": footer,
    }


def _logged(entries: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """The newest log entry for each brief file. ``entries`` are newest first."""
    by_file: dict[str, dict[str, Any]] = {}
    for entry in entries:
        if entry.get("agent") == runlog.BRIEF and entry.get("file"):
            by_file.setdefault(str(entry["file"]), entry)
    return by_file


def _item(
    path: Path,
    day: dt.date,
    version: int,
    entry: dict[str, Any] | None,
    text: str | None = None,
) -> dict[str, Any]:
    card = dashboard.brief_card(entry) if entry else _card_from_file(path, text)
    return {
        **card,
        "file": path.name,
        "date": day.isoformat(),
        "version": version,
        "logged": entry is not None,
    }


def _card_from_file(path: Path, text: str | None = None) -> dict[str, Any]:
    """The summary of a brief the run log does not know, worked out from the file itself."""
    if text is None:
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            text = ""
    body, footer = brief.split_app_footer(text)
    warnings = _incomplete_notes(footer)
    return {
        "id": path.name,
        "finished_at": None,
        "status": runlog.INCOMPLETE if warnings else runlog.COMPLETE,
        "cost": None,
        "model": None,
        "usage": {},
        "executive_summary": brief.executive_summary(body),
        "threat_levels": brief.threat_levels(body),
        "warnings": warnings,
        "search_cap": None,
        "fetch_cap": None,
    }


def _incomplete_notes(footer: str) -> list[str]:
    """The footer's own "incomplete" warnings, as plain sentences."""
    blocks = (block.strip() for block in footer.split("\n\n"))
    return [
        block.strip("*").replace("`", "") for block in blocks if block.startswith(_INCOMPLETE)
    ]


def _split_checked(body: str) -> tuple[str, str]:
    """The brief, and the "Checked" notes the agent writes below a final rule."""
    rule = body.rfind(_RULE)
    if rule != -1 and _CHECKED.match(body[rule + len(_RULE) :]):
        return body[:rule].strip(), body[rule + len(_RULE) :].strip()
    return body, ""


def _section(heading: str, body: str) -> dict[str, Any]:
    threat = brief.threat_level(heading, body)
    if threat:
        kind, title = "competitor", threat["competitor"]
        threat = {"level": threat["level"], "reason": threat["reason"]}
    else:
        kind, title = ("summary" if "summary" in heading.lower() else "section"), heading
    return {"kind": kind, "title": title, "heading": heading, "threat": threat, "body": body}
