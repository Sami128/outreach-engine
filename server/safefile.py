"""Saving a file the user edited in the browser, without losing the version before it.

Every save first copies the current file into ``backups/<area>/``, then replaces
the file in one step. "Undo last save" puts the newest backup back. Nothing here
decides what a valid file is: the caller checks the text before asking to save it.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import hashlib
import os
import re
import tempfile
import threading
from pathlib import Path

from src import settings

KEEP = 20
"""How many earlier versions of one file are kept."""


class Stale(RuntimeError):
    """The file on disk is not the version the user was editing."""


class NothingToUndo(RuntimeError):
    """There is no earlier version of this file to go back to."""


def read(path: Path) -> str | None:
    """The file's text, or ``None`` if there is no such file.

    Raises ``ValueError`` if the file is not UTF-8 text.
    """
    if not path.is_file():
        return None
    try:
        # "utf-8-sig" also reads plain UTF-8 and drops the byte-order mark some editors add.
        return path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError(f"{settings.display_path(path)} is not UTF-8 text: {exc}") from exc


def revision(text: str | None) -> str:
    """A short mark of a file's content, so a save can tell whether the file has moved on."""
    return "" if text is None else hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def tidy(text: str) -> str:
    """Text as it is written to disk: Unix line endings and exactly one final newline."""
    return text.replace("\r\n", "\n").replace("\r", "\n").rstrip() + "\n"


def save(path: Path, text: str, area: str, expected: str | None = None) -> bool:
    """Back up the current file, then replace it with ``text``. False if nothing changed.

    ``expected`` is the revision the user started from. If the file on disk has a
    different one, ``Stale`` is raised and nothing is written. Raises ``OSError``
    if the backup or the file cannot be written.
    """
    with _LOCK:
        current = read(path)
        if expected is not None and revision(current) != expected:
            raise Stale(f"{path.name} changed on disk after it was opened.")
        text = tidy(text)
        if current == text:
            return False
        if current is not None:
            # The backup's name records what this save wrote, so undo can tell later
            # whether the file is still as this save left it.
            _keep(path, area, current, f".{revision(text)}.bak")
        _write(path, text)
        return True


def can_undo(path: Path, area: str) -> bool:
    return _undoable(path, area) is not None


def undo(path: Path, area: str) -> str:
    """Put back the version from before the last save and return it.

    Only the last save made here can be undone, and only while the file is still
    as that save left it: a change made since, in another program, is never
    reverted along with it. The version being replaced is kept beside the backups
    as ``.undone``. Raises ``NothingToUndo`` when there is no save to undo.
    """
    with _LOCK:
        newest = _undoable(path, area)
        if newest is None:
            if _kept(path, area, _BACKUP):
                raise NothingToUndo(
                    f"{path.name} was changed after your last save here, so there is no save "
                    "to undo. Its earlier versions are still in the backups folder."
                )
            raise NothingToUndo(f"There is no earlier version of {path.name} to go back to.")
        earlier = newest.read_text(encoding="utf-8")
        current = read(path)
        if current is not None:
            _keep(path, area, current, ".undone")
        _write(path, earlier)
        with contextlib.suppress(OSError):
            newest.unlink()
        return earlier


_LOCK = threading.RLock()
"""One save or undo at a time, so two requests for a file can never interleave."""

_STAMP = r"\.\d{8}-\d{6}-\d{6}"
_BACKUP = _STAMP + r"\.([0-9a-f]{12})\.bak"
_UNDONE = _STAMP + r"\.undone"


def _folder(area: str) -> Path:
    return settings.BACKUPS_DIR / area


def _undoable(path: Path, area: str) -> Path | None:
    """The backup an undo would restore, if the file is still as the last save left it."""
    backups = _kept(path, area, _BACKUP)
    if not backups:
        return None
    try:
        now = revision(read(path))
    except ValueError:
        return None
    newest = backups[-1]
    wrote = re.fullmatch(re.escape(path.name) + _BACKUP, newest.name)
    return newest if wrote and wrote.group(1) == now else None


def _kept(path: Path, area: str, pattern: str) -> list[Path]:
    """Earlier versions of exactly this file, oldest first. The time stamp sorts them."""
    folder = _folder(area)
    if not folder.is_dir():
        return []
    # Matched in full, never globbed, so "offers.md" cannot pick up "offers.md.old.md".
    name = re.compile(re.escape(path.name) + pattern)
    return sorted(found for found in folder.iterdir() if name.fullmatch(found.name))


def _keep(path: Path, area: str, text: str, ending: str) -> None:
    folder = _folder(area)
    folder.mkdir(parents=True, exist_ok=True)
    while True:
        stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        target = folder / f"{path.name}.{stamp}{ending}"
        try:
            # Mode "x" never replaces a file, so two saves in one instant cannot collide.
            with target.open("x", encoding="utf-8", newline="") as handle:
                handle.write(text)
            break
        except FileExistsError:
            continue
    pattern = _UNDONE if ending == ".undone" else _BACKUP
    for old in _kept(path, area, pattern)[:-KEEP]:
        with contextlib.suppress(OSError):
            old.unlink()


def _write(path: Path, text: str) -> None:
    """Replace ``path`` in one step, so a crash never leaves half a file behind."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile(
        "w",
        dir=path.parent,
        prefix=f".{path.name}.",
        suffix=".saving",
        delete=False,
        encoding="utf-8",
        newline="",
    )
    scratch = Path(handle.name)
    try:
        with handle:
            handle.write(text)
        os.replace(scratch, path)
    except BaseException:
        with contextlib.suppress(OSError):
            scratch.unlink()
        raise
