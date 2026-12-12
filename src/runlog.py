"""An append-only log of finished runs: one JSON object per line in ``outputs/runs.jsonl``.

Both agents add an entry after saving their output. The web app reads the log
for the dashboard, the history lists and the cost totals. It is a convenience
on top of the saved files, never the only copy of a brief or a draft, so a
problem writing it must not fail a run that has already been paid for.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import json
from pathlib import Path
from typing import Any

from . import settings
from .llm import Usage, estimate_cost

FILE_NAME = "runs.jsonl"

BRIEF = "competitive_brief"
LEADS = "lead_followup"

COMPLETE = "complete"
INCOMPLETE = "incomplete"


def log_path(directory: Path | None = None) -> Path:
    return (directory or settings.OUTPUTS_DIR) / FILE_NAME


def now() -> dt.datetime:
    """The current local time, with its UTC offset, so entries sort and display correctly."""
    return dt.datetime.now().astimezone()


def record(
    agent: str,
    *,
    file: str,
    model: str,
    usage: Usage,
    status: str,
    started_at: dt.datetime | None = None,
    fell_back: bool = False,
    details: dict[str, Any] | None = None,
    directory: Path | None = None,
) -> dict[str, Any]:
    """Build the entry for one finished run and append it to the log.

    The entry is returned even when it could not be written, because the caller
    still wants to show it; a full disk must not turn a saved brief into an error.
    """
    finished = now()
    entry = {
        "id": f"{finished:%Y%m%d-%H%M%S}-{agent}",
        "agent": agent,
        "started_at": (started_at or finished).isoformat(timespec="seconds"),
        "finished_at": finished.isoformat(timespec="seconds"),
        "file": file,
        "model": model,
        "status": status,
        "usage": dataclasses.asdict(usage),
        "cost": estimate_cost(model, usage),
        "cost_is_approximate": fell_back,
        "details": details or {},
    }
    try:
        append(entry, directory)
    except Exception:
        pass
    return entry


def append(entry: dict[str, Any], directory: Path | None = None) -> None:
    path = log_path(directory)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry, ensure_ascii=False) + "\n")


def load(directory: Path | None = None) -> list[dict[str, Any]]:
    """Every readable entry, newest first. A damaged line is skipped, not fatal."""
    path = log_path(directory)
    if not path.is_file():
        return []
    entries = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict) and "agent" in entry and "finished_at" in entry:
            entries.append(entry)
    entries.sort(key=lambda entry: str(entry["finished_at"]), reverse=True)
    return entries
