"""Saves agent output under ``outputs/`` without ever overwriting a file,
plus the small markdown helpers behind the terminal summary."""

from __future__ import annotations

import contextlib
import datetime as dt
import re
from collections.abc import Iterator
from pathlib import Path

from . import settings

# A fence line: up to three spaces, then three or more backticks or tildes, then the rest.
_FENCE_LINE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
# An ATX heading: up to three spaces, 1-6 hashes, a space, the title.
_HEADING = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.*)$")


def report_filename(stem: str, day: dt.date, version: int = 1, suffix: str = ".md") -> str:
    """``competitive-brief-2026-12-08.md`` for version 1; ``-v2``, ``-v3`` and up after that."""
    name = f"{stem}-{day.isoformat()}"
    if version > 1:
        name += f"-v{version}"
    return name + suffix


def save_report(
    body: str, stem: str, day: dt.date | None = None, directory: Path | None = None
) -> Path:
    """Write ``body`` to a new file, bumping the version until a free name is found.

    Raises ``OSError`` if the file cannot be created or written. A file that was
    created but not fully written is removed, so a failed run leaves nothing
    half-finished behind.
    """
    day = day or dt.date.today()
    directory = directory or settings.OUTPUTS_DIR
    directory.mkdir(parents=True, exist_ok=True)
    version = 1
    while True:
        path = directory / report_filename(stem, day, version)
        try:
            # Mode "x" fails if the file exists, so an earlier brief is never overwritten.
            # A character UTF-8 cannot encode is written as an escape, not allowed to fail.
            handle = path.open("x", encoding="utf-8", errors="backslashreplace")
        except FileExistsError:
            version += 1
            continue
        try:
            with handle:
                handle.write(body)
        except BaseException:
            # Safe to remove: mode "x" guarantees this call created the file.
            with contextlib.suppress(OSError):
                path.unlink()
            raise
        return path


def split_app_footer(saved: str) -> tuple[str, str]:
    """A saved report as ``(what the model wrote, the footer this app appended)``."""
    rule = saved.rfind("\n---\n")
    if rule != -1 and "by Marketing Engine" in saved[rule:]:
        return saved[:rule].strip(), saved[rule + len("\n---\n") :].strip()
    return saved.strip(), ""


def saved_reports(stem: str, directory: Path | None = None) -> list[tuple[Path, dt.date, int]]:
    """Every saved report for ``stem`` as ``(path, date, version)``, newest first.

    "Newest" goes by the date and version in the file name, not by name order
    (``-v10`` is newer than ``-v2``) and not by modification time. Only exact
    report names match, so a notes file is never mistaken for a brief.
    """
    directory = directory or settings.OUTPUTS_DIR
    if not directory.is_dir():
        return []
    name = re.compile(rf"{re.escape(stem)}-(\d{{4}}-\d{{2}}-\d{{2}})(?:-v(\d+))?\.md")
    found = []
    for path in directory.iterdir():
        match = name.fullmatch(path.name)
        if not match or not path.is_file():
            continue
        try:
            day = dt.date.fromisoformat(match.group(1))
        except ValueError:
            continue
        found.append((path, day, int(match.group(2) or 1)))
    found.sort(key=lambda report: report[1:], reverse=True)
    return found


def latest_report(stem: str, directory: Path | None = None) -> tuple[Path, dt.date] | None:
    """The newest saved report for ``stem`` and its date, or ``None`` if there is none."""
    found = saved_reports(stem, directory)
    return (found[0][0], found[0][1]) if found else None


def _next_fence(fence: str, line: str) -> str:
    """Fence state after ``line``: the marker of the open code block, or ``""`` outside one.

    Follows CommonMark: a block is closed only by the same character, at least as long
    as the opener, with nothing after it. A backtick line with another backtick after
    the run is an inline code span, not a fence.
    """
    match = _FENCE_LINE.match(line)
    if not match:
        return fence
    marker, rest = match.group(1), match.group(2)
    if fence:
        closes = marker[0] == fence[0] and len(marker) >= len(fence) and not rest.strip()
        return "" if closes else fence
    if marker[0] == "`" and "`" in rest:
        return ""
    return marker


def open_fence(markdown: str) -> str:
    """The marker of a fenced code block left open at the end of ``markdown``, or ``""``."""
    fence = ""
    for line in markdown.splitlines():
        fence = _next_fence(fence, line)
    return fence


def _strip_closing_hashes(title: str) -> str:
    """Drop an optional closing run of hashes (``## Title ##``) but keep ``C#``."""
    bare = title.rstrip("#")
    if bare != title and (not bare or bare[-1] in " \t"):
        return bare.rstrip(" \t")
    return title


def _iter_headings(markdown: str) -> Iterator[tuple[int, int, str]]:
    """Yield ``(line index, level, title)`` for headings outside fenced code blocks."""
    fence = ""
    for index, line in enumerate(markdown.splitlines()):
        was_open = fence
        fence = _next_fence(fence, line)
        if was_open or fence:
            continue  # inside a code block, or the line that opens or closes one
        match = _HEADING.match(line.rstrip())
        if match:
            yield index, len(match.group(1)), _strip_closing_hashes(match.group(2))


def headings(markdown: str, max_level: int = 2) -> list[str]:
    """Headings up to ``max_level`` deep, for the terminal summary."""
    return [title for _, level, title in _iter_headings(markdown) if level <= max_level]


def split_title(markdown: str) -> tuple[str, str]:
    """A document's first level-1 heading, and the document without that line."""
    for index, level, title in _iter_headings(markdown):
        if level == 1:
            lines = markdown.splitlines()
            return title, "\n".join(lines[:index] + lines[index + 1 :]).strip()
    return "", markdown.strip()


def lead_in(markdown: str, level: int = 2) -> str:
    """The text before the first heading of ``level`` or higher."""
    lines = markdown.splitlines()
    first = next(
        (index for index, depth, _ in _iter_headings(markdown) if depth <= level), len(lines)
    )
    return "\n".join(lines[:first]).strip()


def sections(markdown: str, level: int = 2) -> list[tuple[str, str]]:
    """Every heading of ``level`` with its body, in order: ``[(title, body), ...]``.

    A body runs to the next heading of the same or a higher level, so it keeps
    its own sub-headings.
    """
    lines = markdown.splitlines()
    found = list(_iter_headings(markdown))
    result = []
    for position, (index, heading_level, title) in enumerate(found):
        if heading_level != level:
            continue
        later_headings = found[position + 1 :]
        end = next((line for line, depth, _ in later_headings if depth <= level), len(lines))
        result.append((title, "\n".join(lines[index + 1 : end]).strip()))
    return result


def section(markdown: str, keyword: str, level: int | None = None) -> str:
    """Body of the first heading containing ``keyword`` (case-insensitive), or ``""``.

    Pass ``level`` to accept only headings of that depth, e.g. ``2`` for ``##``.
    The body runs to the next heading of the same or a higher level.
    """
    lines = markdown.splitlines()
    found = list(_iter_headings(markdown))
    for position, (index, heading_level, title) in enumerate(found):
        if keyword.lower() not in title.lower():
            continue
        if level is not None and heading_level != level:
            continue
        later_headings = found[position + 1 :]
        end = next(
            (line for line, depth, _ in later_headings if depth <= heading_level),
            len(lines),
        )
        return "\n".join(lines[index + 1 : end]).strip()
    return ""
