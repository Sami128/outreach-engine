"""Reads the leads file: one row per person, with the columns the agent needs."""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from pathlib import Path

from .settings import display_path

COLUMNS = ("Name", "Company", "Role", "Source", "Notes")
EMAIL_COLUMN = "Email"
"""Optional. Used only to address a draft; never shown to the model."""


@dataclass(frozen=True)
class Lead:
    name: str
    company: str
    role: str
    source: str
    notes: str

    @property
    def label(self) -> str:
        """"Priya Patel, Acme" for progress lines and headings."""
        return f"{self.name}, {self.company}" if self.company else self.name


def load_leads(path: Path) -> tuple[Lead, ...]:
    """Parse a CSV with the columns Name, Company, Role, Source and Notes.

    Column names are matched ignoring case and surrounding spaces, and a
    byte-order mark from a spreadsheet export is ignored. Blank rows are
    skipped. Only Name is required on a row: a lead with empty Notes is still
    returned, and the caller decides whether to warn about it. A problem with
    the file raises ``ValueError`` naming the file and the row.
    """
    where = display_path(path)
    if not path.is_file():
        raise FileNotFoundError(
            f"Leads file not found: {where}. Copy data/leads.example.csv to data/leads.csv, "
            "or pass --leads with the path to your file."
        )
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError(f"{where} is not UTF-8 text; save it as CSV UTF-8 ({exc})") from exc
    return parse_leads(text, where)


def parse_leads(text: str, where: str) -> tuple[Lead, ...]:
    """Parse the text of a leads CSV. ``where`` names the file in any error message."""
    return tuple(lead for lead, _ in parse_contacts(text, where))


def load_contacts(path: Path) -> tuple[tuple[Lead, str], ...]:
    """Each lead with the address from the file's optional Email column, ``""`` if none.

    The address is only ever used as the "To" line of a draft. It is not part of
    ``Lead``, so it can never be rendered into a prompt.
    """
    where = display_path(path)
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError(f"{where} is not UTF-8 text; save it as CSV UTF-8 ({exc})") from exc
    return parse_contacts(text, where)


def parse_contacts(text: str, where: str) -> tuple[tuple[Lead, str], ...]:
    try:
        return _parse(text.removeprefix("\ufeff"), where)
    except csv.Error as exc:
        raise ValueError(f"{where} could not be read as a CSV file ({exc})") from exc


def _parse(text: str, where: str) -> tuple[tuple[Lead, str], ...]:
    # newline="" hands the line endings to the csv module, which reads LF, CRLF and CR alike.
    reader = csv.DictReader(io.StringIO(text, newline=""))
    found = {(name or "").strip().casefold(): name for name in reader.fieldnames or []}
    missing = [column for column in COLUMNS if column.casefold() not in found]
    if missing:
        raise ValueError(
            f"{where} needs the columns {', '.join(COLUMNS)}; missing: {', '.join(missing)}"
        )
    email_column = found.get(EMAIL_COLUMN.casefold())

    contacts = []
    for row_number, row in enumerate(reader, start=2):  # row 1 is the header
        values = {
            column: (row.get(found[column.casefold()]) or "").strip() for column in COLUMNS
        }
        if not any(values.values()):
            continue
        if not values["Name"]:
            raise ValueError(f"{where}: row {row_number} has no Name")
        lead = Lead(
            name=values["Name"],
            company=values["Company"],
            role=values["Role"],
            source=values["Source"],
            notes=values["Notes"],
        )
        email = (row.get(email_column) or "").strip() if email_column else ""
        contacts.append((lead, email))
    if not contacts:
        raise ValueError(f"{where} has no leads in it")
    return tuple(contacts)


def render_lead(lead: Lead) -> str:
    """The lead as the model sees it. An empty field is stated, not left out."""

    def value(text: str) -> str:
        return text or "(not provided)"

    return (
        "<lead>\n"
        f"- Name: {lead.name}\n"
        f"- Company: {value(lead.company)}\n"
        f"- Role: {value(lead.role)}\n"
        f"- Source: {value(lead.source)}\n"
        f"- Notes: {value(lead.notes)}\n"
        "</lead>"
    )
