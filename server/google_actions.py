"""The two things the pages ask Google for.

Importing a sheet saves it as a leads file in ``data/``, so a run always reads a
local file that can be checked first. Putting a draft in Gmail is allowed only
for a draft the user has ticked as reviewed, and it is only ever a draft: there
is no code here, or anywhere in the app, that sends.
"""

from __future__ import annotations

import contextlib
import csv
import datetime as dt
import io
import re
import threading
from pathlib import Path
from typing import Any

from src import lead_followup, report
from src import settings as settings_module
from src.google_link.connector import ConnectorError
from src.google_link.service import MAX_ROWS, NotConnected
from src.leads import load_contacts

from . import batches, gmail_drafts, leadfiles

IMPORT_PREFIX = "google-sheet-"
DEMO_IMPORT_PREFIX = "demo-google-sheet-"
"""Demo mode's made-up sheet is filed under its own name. A demo can then never be
taken for a sheet that was really imported, and disconnecting it never removes one."""
_DRAFT_LOCK = threading.Lock()
"""One draft at a time. Two quick clicks on the same card must not both find that
nothing is in Gmail yet and each create a draft."""
_ADDRESS = re.compile(r"[^@\s<>,;:\"']+@[^@\s<>,;:\"']+\.[^@\s<>,;:\"']+")


class ActionError(RuntimeError):
    """A request could not be carried out. ``status`` is the HTTP status to answer with."""

    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


# ------------------------------------------------------------------ sheets to leads


def import_sheet(google: Any, link: str, tab: str | None) -> dict[str, Any]:
    """Read one tab of a Google Sheet and save it as a new leads file. Returns that file."""
    try:
        rows = google.read_sheet(link, tab)
    except ValueError as exc:
        raise ActionError(str(exc)) from exc
    except NotConnected as exc:
        raise ActionError(str(exc), 409) from exc
    except ConnectorError as exc:
        raise ActionError(f"Google would not give the sheet: {exc}", 502) from exc

    prefix = import_prefix(bool(getattr(google, "demo", False)))
    name = f"{prefix}{dt.date.today().isoformat()}.csv"
    try:
        saved = leadfiles.save_upload(name, rows_to_csv(rows))
    except leadfiles.UploadError as exc:
        # The checks name the file; the user knows it as the tab they asked for.
        raise ActionError(str(exc).replace(name, "That tab")) from exc
    saved["cut_off"] = len(rows) >= MAX_ROWS
    return saved


def import_prefix(demo: bool) -> str:
    """What an imported sheet's file name starts with: one name for real sheets, one for demo."""
    return DEMO_IMPORT_PREFIX if demo else IMPORT_PREFIX


def rows_to_csv(rows: list[list[str]]) -> str:
    """Rows of cells as CSV text. Blank rows are dropped and short rows are padded."""
    kept = [row for row in rows if any(cell.strip() for cell in row)]
    if not kept:
        raise leadfiles.UploadError("That tab is empty.")
    width = max(len(row) for row in kept)
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    for row in kept:
        writer.writerow([*row, *[""] * (width - len(row))])
    return buffer.getvalue()


def delete_imports(demo: bool = False) -> list[str]:
    """Remove the leads files that came from Google Sheets. Returns their names.

    In demo mode only the demo's made-up imports go; real imports are left alone.
    """
    folder = settings_module.DATA_DIR
    removed = []
    for path in sorted(folder.glob(f"{import_prefix(demo)}*.csv")) if folder.is_dir() else ():
        if path.is_file():
            with contextlib.suppress(OSError):
                path.unlink()
                removed.append(path.name)
    return removed


# ------------------------------------------------------------------ drafts to Gmail


def save_draft(
    google: Any, name: str, number: int, entries: list[dict[str, Any]]
) -> dict[str, Any]:
    """Put one reviewed draft of a batch in Gmail's Drafts folder. It is never sent.

    Doing it twice gives the first draft back, not a second one.
    """
    saved = report.saved_reports(lead_followup.OUTPUT_STEM)
    path = next((path for path, _, _ in saved if path.name == name), None)
    if path is None:
        raise ActionError("There is no saved batch with that name.", 404)
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ActionError(f"That batch could not be read: {exc}", 500) from exc
    batch = batches.read(name, entries)
    leads = (batch or {}).get("leads", [])
    lead = next((item for item in leads if item["number"] == number), None)
    if batch is None or lead is None or lead["status"] != "ok":
        raise ActionError("That batch has no draft with that number.")
    if number not in batch["reviewed"]:
        raise ActionError("Tick Reviewed on this draft first. Only reviewed drafts go to Gmail.")
    if not lead["subject"].strip() or not lead["body"].strip():
        raise ActionError("This draft has no subject or no body, so there is nothing to save.")

    key = batches.tick_key(name, text)
    # Held from the "is it there already?" question until the answer is written down, so a
    # second request for the same draft waits and then gets the first one back.
    with _DRAFT_LOCK:
        already = gmail_drafts.for_batch(key).get(str(number))
        if already:
            return {**already, "already": True}

        to = recipient(str(batch.get("source") or ""), number, lead["name"])
        try:
            draft = google.create_draft(lead["subject"], lead["body"], to)
        except NotConnected as exc:
            raise ActionError(str(exc), 409) from exc
        except ConnectorError as exc:
            raise ActionError(f"Gmail would not take the draft: {exc}", 502) from exc

        record = {
            "id": draft["id"],
            "url": draft.get("url"),
            "saved_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
            "has_recipient": bool(to),
        }
        try:
            gmail_drafts.remember(key, number, record)
        except OSError as exc:
            # The draft exists in Gmail. Say so, or a second click would make a second one.
            raise ActionError(
                f"The draft is in Gmail, but that could not be noted here ({exc}). "
                "Do not save it again.",
                500,
            ) from exc
    return {**record, "already": False}


def recipient(source: str, number: int, name: str) -> str:
    """The address for a lead, from the Email column of the file the batch was run on.

    Empty when the file is gone, has no such column, or no longer has that lead
    in that place: a draft with no recipient is better than one to the wrong person.
    """
    file_name = Path(source).name
    if not file_name.lower().endswith(".csv"):
        return ""
    path = settings_module.DATA_DIR / file_name
    try:
        contacts = load_contacts(path) if path.is_file() else ()
    except (OSError, ValueError):
        return ""
    if not 1 <= number <= len(contacts):
        return ""
    lead, email = contacts[number - 1]
    if lead.name != name or not _ADDRESS.fullmatch(email):
        return ""
    return email
