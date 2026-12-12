"""Saved lead batches, read back for the Lead Follow-ups page: the history list, and one
batch as a card per lead.

The files in ``outputs/`` are the source of truth, so a batch still reads when the
run log has never heard of it. Where the log does know a batch it adds what the
file cannot say exactly: each email body as the model marked it, and the cost.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import re
from collections import Counter
from pathlib import Path
from typing import Any

from src import lead_followup, report, runlog

from . import dashboard, gmail_drafts, reviewed

_NUMBERED = re.compile(r"^(\d+)\.\s+(.*)$")
_ROLE = re.compile(r"^(.*\S)\s+\(([^()]*)\)$")
_FACT = re.compile(r"^- \*\*([^*:\n]+):\*\*[ \t]*(.*)$", re.M)
_CHECK = re.compile(r"^>[ \t]*\*\*Check:\*\*[ \t]*(.*)$", re.M)
_FAILED = re.compile(r"\A>[ \t]*\*\*Failed:\*\*[ \t]*(.*)\Z", re.S)
_OF = re.compile(r"(\d+)\s+of\s+(\d+)")
_UNTAGGED = "not marked with <email> tags"
_CLOSING_RULES = re.compile(r"(?:\n[ \t]*-{3,}[ \t]*)+\s*\Z")

_ICP_ORDER = (*lead_followup.ICP_VALUES, lead_followup.UNCLEAR)

LIMITS = {
    "subject_words": lead_followup.MAX_SUBJECT_WORDS,
    "body_words": lead_followup.MAX_BODY_WORDS,
}


def history(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Every saved batch, newest first, with its counts and how many drafts are reviewed."""
    logged, ticks = _logged(entries), reviewed.load()
    items = []
    for path, day, version in report.saved_reports(lead_followup.OUTPUT_STEM):
        entry = logged.get(path.name)
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            text = ""
        mine = ticks.get(tick_key(path.name, text), [])
        items.append(_item(path, day, version, entry, parse(text, entry), mine))
    return items


def read(name: str, entries: list[dict[str, Any]]) -> dict[str, Any] | None:
    """One saved batch with a card per lead, or ``None`` if there is no such batch.

    ``name`` is looked up among the saved batches and never joined to a path.
    Raises ``OSError`` or ``UnicodeDecodeError`` if the file cannot be read.
    """
    for path, day, version in report.saved_reports(lead_followup.OUTPUT_STEM):
        if path.name == name:
            text = path.read_text(encoding="utf-8")
            entry = _logged(entries).get(name)
            parsed = parse(text, entry)
            key = tick_key(name, text)
            ticks = reviewed.load().get(key, [])
            item = _item(path, day, version, entry, parsed, ticks)
            return {
                **item,
                **parsed,
                "markdown": text,
                "reviewed": _valid(ticks, parsed),
                "gmail": gmail_drafts.for_batch(key),
            }
    return None


def tickable(name: str) -> tuple[str, set[int]] | None:
    """A saved batch's key for its ticks and the lead numbers that have a draft.

    ``None`` if there is no such batch.
    """
    for path, _, _ in report.saved_reports(lead_followup.OUTPUT_STEM):
        if path.name == name:
            text = path.read_text(encoding="utf-8")
            return tick_key(name, text), _drafted(parse(text))
    return None


def tick_key(name: str, text: str) -> str:
    """What a batch's ticks are filed under: its file name and a mark of its content.

    A deleted batch frees its file name for the next one, and that one must not
    inherit ticks for drafts nobody has read.
    """
    return f"{name}#{hashlib.sha256(text.encode('utf-8')).hexdigest()[:12]}"


def parse(text: str, entry: dict[str, Any] | None = None) -> dict[str, Any]:
    """Split a saved batch into its title, header facts, one card per lead, and footer.

    ``entry`` is the batch's run log entry, when there is one.
    """
    body, footer = report.split_app_footer(text)
    title, rest = report.split_title(body)
    facts = {label.strip(): value.strip() for label, value in _FACT.findall(report.lead_in(rest))}

    # The app numbers its lead headings 1, 2, 3. Any other second-level heading was written
    # by the model inside a lead's text, so it stays with that lead.
    sections: list[tuple[str, str]] = []
    for heading, part in report.sections(rest):
        numbered = _NUMBERED.match(heading)
        if numbered and int(numbered.group(1)) == len(sections) + 1:
            sections.append((numbered.group(2).strip(), part))
        elif sections:
            label, so_far = sections[-1]
            sections[-1] = (label, f"{so_far}\n\n## {heading}\n\n{part}")

    logged = ((entry or {}).get("details") or {}).get("leads") or []
    if len(logged) != len(sections):
        logged = []  # the log and the file disagree, so trust the file alone
    leads = [
        _card(number, label, raw, logged[number - 1] if logged else None)
        for number, (label, raw) in enumerate(sections, start=1)
    ]
    return {"title": title, "facts": facts, "leads": leads, "footer": footer}


def _card(number: int, label: str, raw: str, logged: dict[str, Any] | None) -> dict[str, Any]:
    """One lead of a batch: who it is, what the agent concluded, and the email."""
    logged = logged if isinstance(logged, dict) and logged.get("name") else None
    if logged and not label.startswith(str(logged["name"])):
        logged = None
    if logged:
        name, company, role = (str(logged.get(key) or "") for key in ("name", "company", "role"))
    else:
        with_role = _ROLE.match(label)
        who, role = (with_role.group(1), with_role.group(2)) if with_role else (label, "")
        name, _, company = who.partition(", ")
    card: dict[str, Any] = {"number": number, "name": name, "company": company, "role": role}

    raw = _CLOSING_RULES.sub("", raw).strip()
    failed = _FAILED.match(raw)
    if failed:
        return {**card, "status": "failed", "error": failed.group(1).strip()}

    checks = [note.strip().removesuffix(".") for note in _CHECK.findall(raw)]
    text = _CHECK.sub("", raw).strip()
    draft = lead_followup.parse_draft(text)
    exact = logged if logged and logged.get("status") == "ok" else {}
    subject = str(exact.get("subject") or draft.subject)

    logged_body = str(exact.get("body") or "")
    untagged = any(_UNTAGGED in str(problem) for problem in exact.get("problems") or [])
    if logged_body and not untagged and logged_body in text:
        # The model marked the email, so the log holds it exactly. It is taken out of the
        # text before the labels are read, so no line inside the email is taken for one.
        body = logged_body
        parts = lead_followup.draft_parts(text.replace(logged_body, "", 1))
        if parts["email"]:
            parts["notes"].append({"label": "", "text": parts["email"]})
    else:
        # No exact body: the labels show where the email ends and the agent's notes begin.
        parts = lead_followup.draft_parts(text)
        body = parts["email"] or logged_body
    return {
        **card,
        "status": "ok",
        "error": "",
        "icp": str(exact.get("icp") or draft.icp_match),
        "icp_reason": parts["icp_reason"],
        "source": parts["source"] or str((logged or {}).get("source") or ""),
        "angle": parts["angle"],
        "offer": parts["offer"],
        "research": parts["research"],
        "notes": parts["notes"],
        "subject": subject,
        "body": body,
        "subject_words": lead_followup.word_count(subject),
        "word_count": lead_followup.word_count(body),
        "checks": checks,
        "text": text,
        "cost": exact.get("cost"),
    }


def _logged(entries: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """The newest log entry for each batch file. ``entries`` are newest first."""
    by_file: dict[str, dict[str, Any]] = {}
    for entry in entries:
        if entry.get("agent") == runlog.LEADS and entry.get("file"):
            by_file.setdefault(str(entry["file"]), entry)
    return by_file


def _item(
    path: Path,
    day: dt.date,
    version: int,
    entry: dict[str, Any] | None,
    parsed: dict[str, Any],
    ticks: list[int],
) -> dict[str, Any]:
    card = dashboard.batch_card(entry) if entry else _card_from_file(path, parsed)
    return {
        **card,
        "file": path.name,
        "date": day.isoformat(),
        "version": version,
        "logged": entry is not None,
        "reviewed_count": len(_valid(ticks, parsed)),
    }


def _card_from_file(path: Path, parsed: dict[str, Any]) -> dict[str, Any]:
    """The summary of a batch the run log does not know, worked out from the file itself."""
    leads, facts = parsed["leads"], parsed["facts"]
    drafted = [lead for lead in leads if lead["status"] == "ok"]
    counted = _OF.search(facts.get("Leads processed", ""))
    planned = int(counted.group(2)) if counted else len(leads)
    tally = Counter(lead["icp"] for lead in drafted)
    whole = len(drafted) == planned and "Not reached" not in facts
    return {
        "id": path.name,
        "finished_at": None,
        "status": runlog.COMPLETE if whole else runlog.INCOMPLETE,
        "cost": None,
        "model": None,
        "usage": {},
        "planned": planned,
        "processed": len(drafted),
        "icp": {value: tally[value] for value in _ICP_ORDER},
        "to_check": sum(bool(lead["checks"]) for lead in drafted),
        "source": facts.get("Leads file", ""),
    }


def _drafted(parsed: dict[str, Any]) -> set[int]:
    return {lead["number"] for lead in parsed["leads"] if lead["status"] == "ok"}


def _valid(ticks: list[int], parsed: dict[str, Any]) -> list[int]:
    """The ticks that point at a real draft of this batch."""
    drafted = _drafted(parsed)
    return [number for number in ticks if number in drafted]
