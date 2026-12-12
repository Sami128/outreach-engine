"""Which drafts have been put in Gmail: ``outputs/gmail-drafts.json``.

Kept beside the batches, like the Reviewed ticks, and filed under the same key.
It records that a draft was created and how to open it. It does not keep the
recipient's address.
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any

from src import settings

FILE_NAME = "gmail-drafts.json"
_LOCK = threading.Lock()


def _path(directory: Path | None = None) -> Path:
    return (directory or settings.OUTPUTS_DIR) / FILE_NAME


def load(directory: Path | None = None) -> dict[str, dict[str, dict[str, Any]]]:
    """Every batch's saved drafts, by lead number. A missing or damaged file reads as none."""
    try:
        raw = json.loads(_path(directory).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(raw, dict):
        return {}
    return {
        str(key): {str(n): record for n, record in drafts.items() if isinstance(record, dict)}
        for key, drafts in raw.items()
        if isinstance(drafts, dict)
    }


def for_batch(key: str, directory: Path | None = None) -> dict[str, dict[str, Any]]:
    return load(directory).get(key, {})


def remember(
    key: str, number: int, record: dict[str, Any], directory: Path | None = None
) -> None:
    """Note that lead ``number`` of a batch now has a draft in Gmail.

    Raises ``OSError`` if the file cannot be written. Written through a
    temporary file, so a crash never leaves half a file behind.
    """
    with _LOCK:
        drafts = load(directory)
        drafts.setdefault(key, {})[str(number)] = record
        path = _path(directory)
        path.parent.mkdir(parents=True, exist_ok=True)
        scratch = path.with_suffix(".json.tmp")
        scratch.write_text(json.dumps(drafts, indent=2) + "\n", encoding="utf-8")
        os.replace(scratch, path)
