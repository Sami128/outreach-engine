"""Which drafts the user has ticked as reviewed: ``outputs/reviewed.json``.

The saved batch files are never edited. The ticks live beside them, filed under a
key the caller chooses for each batch (its file name and a mark of its content)
and the lead's number in that batch. They can be thrown away without losing a draft.
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path

from src import settings

FILE_NAME = "reviewed.json"
_LOCK = threading.Lock()


def _path(directory: Path | None = None) -> Path:
    return (directory or settings.OUTPUTS_DIR) / FILE_NAME


def load(directory: Path | None = None) -> dict[str, list[int]]:
    """Every batch's reviewed lead numbers. A missing or damaged file reads as no ticks."""
    try:
        raw = json.loads(_path(directory).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(raw, dict):
        return {}
    ticks = {}
    for name, numbers in raw.items():
        if isinstance(numbers, list):
            kept = sorted({n for n in numbers if isinstance(n, int) and not isinstance(n, bool)})
            if kept:
                ticks[str(name)] = kept
    return ticks


def mark(key: str, number: int, done: bool, directory: Path | None = None) -> list[int]:
    """Tick or untick one lead of one batch and return that batch's reviewed numbers.

    Raises ``OSError`` if the file cannot be written. The write goes to a
    temporary file first, so a crash never leaves half a file behind.
    """
    with _LOCK:
        ticks = load(directory)
        numbers = set(ticks.get(key, []))
        if done:
            numbers.add(number)
        else:
            numbers.discard(number)
        if numbers:
            ticks[key] = sorted(numbers)
        else:
            ticks.pop(key, None)

        path = _path(directory)
        path.parent.mkdir(parents=True, exist_ok=True)
        scratch = path.with_suffix(".json.tmp")
        scratch.write_text(json.dumps(ticks, indent=2) + "\n", encoding="utf-8")
        os.replace(scratch, path)
        return sorted(numbers)
