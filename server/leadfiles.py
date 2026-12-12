"""The leads files in ``data/``: listing them, previewing one, and taking an upload.

A request only ever names a plain ``.csv`` file inside the data folder. An upload
is checked as a leads file before it is kept, and never replaces a file that is
already there.
"""

from __future__ import annotations

import contextlib
import re
from pathlib import Path
from typing import Any

from src import settings
from src.leads import Lead, load_leads, parse_leads

MAX_UPLOAD_CHARS = 1_000_000
EXAMPLE_NAME = "leads.example.csv"
_UNSAFE = re.compile(r"[^A-Za-z0-9 ._()-]+")


class UploadError(ValueError):
    """An upload was refused, with a message written for the user."""


def listing() -> list[dict[str, Any]]:
    """Every leads file in the data folder: your own first, the made-up example last."""
    folder = settings.DATA_DIR
    if not folder.is_dir():
        return []
    paths = [
        path
        for path in folder.iterdir()
        if path.is_file() and path.suffix.lower() == ".csv" and not path.name.startswith(".")
    ]

    def order(path: Path) -> tuple[int, float, str]:
        rank = 0 if path == settings.LEADS_FILE else 2 if path.name == EXAMPLE_NAME else 1
        return rank, -path.stat().st_mtime, path.name

    return [_describe(path) for path in sorted(paths, key=order)]


def preview(name: str) -> dict[str, Any] | None:
    """One file's leads, or ``None`` if the data folder has no such leads file."""
    for path in (settings.DATA_DIR.iterdir() if settings.DATA_DIR.is_dir() else ()):
        if path.name == name and path.is_file() and path.suffix.lower() == ".csv":
            return _describe(path, with_leads=True)
    return None


def save_upload(name: str, content: str) -> dict[str, Any]:
    """Check ``content`` as a leads file and save it under a free name in the data folder.

    Raises ``UploadError`` when the name or the content is not acceptable, and
    ``OSError`` when the file cannot be written.
    """
    wanted = safe_name(name)
    if len(content) > MAX_UPLOAD_CHARS:
        raise UploadError("That file is too large. A leads file should be well under 1 MB.")
    try:
        parse_leads(content, wanted)
    except ValueError as exc:
        raise UploadError(str(exc)) from exc

    folder = settings.DATA_DIR
    folder.mkdir(parents=True, exist_ok=True)
    stem, version = wanted[: -len(".csv")], 1
    while True:
        path = folder / (f"{stem}.csv" if version == 1 else f"{stem}-{version}.csv")
        try:
            # Mode "x" fails if the file exists, so an earlier leads file is never replaced.
            handle = path.open("x", encoding="utf-8", newline="")
        except FileExistsError:
            version += 1
            continue
        try:
            with handle:
                handle.write(content)
        except BaseException as exc:
            # Safe to remove: mode "x" guarantees this call created the file.
            with contextlib.suppress(OSError):
                path.unlink()
            if isinstance(exc, UnicodeError):
                raise UploadError("That file has text that cannot be saved as UTF-8.") from exc
            raise
        return _describe(path)


def safe_name(name: str) -> str:
    """A plain ``.csv`` file name made from whatever the browser sent."""
    base = Path(name.replace("\\", "/")).name.strip()
    if not base.lower().endswith(".csv"):
        raise UploadError("Choose a .csv file.")
    stem = _UNSAFE.sub("-", base[: -len(".csv")]).strip(" .-")
    return f"{(stem or 'leads')[:60]}.csv"


def _describe(path: Path, with_leads: bool = False) -> dict[str, Any]:
    leads: tuple[Lead, ...] = ()
    error = None
    try:
        leads = load_leads(path)
    except (OSError, ValueError) as exc:
        error = str(exc)
    described: dict[str, Any] = {
        "name": path.name,
        "count": len(leads),
        "blank_notes": sum(not lead.notes for lead in leads),
        "error": error,
        "default": path == settings.LEADS_FILE,
        "example": path.name == EXAMPLE_NAME,
    }
    if with_leads:
        described["leads"] = [
            {
                "name": lead.name,
                "company": lead.company,
                "role": lead.role,
                "source": lead.source,
                "notes": lead.notes,
            }
            for lead in leads
        ]
    return described
