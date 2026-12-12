"""Loads the files an agent needs and renders them for a prompt.

Three kinds of input live on disk so they can be edited without touching code:
brand-brain documents (who the consultant is), agent instructions (what the
agent does) and the competitor list (what it looks at). A file that cannot be
used raises ``ValueError`` or ``OSError`` with a message naming the file.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any

from . import settings
from .settings import display_path, read_yaml, reject_unknown


@dataclass(frozen=True)
class Document:
    name: str
    text: str


@dataclass(frozen=True)
class BrandBrain:
    documents: tuple[Document, ...]
    """Files that were found and have content, expected ones first."""
    missing: tuple[str, ...] = ()
    """Expected files that were not found. The run continues, with a warning."""
    empty: tuple[str, ...] = ()
    """Files that exist but have no content. They are left out of the prompt."""


@dataclass(frozen=True)
class Competitor:
    name: str
    website: str
    positioning: str
    linkedin: str


_COMPETITOR_KEYS = tuple(field.name for field in fields(Competitor))


def load_brand_brain(expected: Sequence[str], directory: Path | None = None) -> BrandBrain:
    """Load every visible ``.md`` file in ``directory`` except a README.

    Expected files come first, in the order listed in settings.yaml, so the
    prompt reads voice guide, offers, ideal client, examples. Any other
    markdown file follows alphabetically. Hidden files (editor locks, macOS
    ``._`` companions) are skipped.
    """
    directory = directory or settings.BRAND_BRAIN_DIR
    available = {
        path.name: path
        for path in directory.glob("*.md")
        if path.is_file() and not path.name.startswith(".") and path.name.lower() != "readme.md"
    }
    # An expected name matches a file exactly, or failing that ignoring case, so
    # "Offers.md" saved by an editor is not reported as a missing "offers.md".
    by_folded_name = {_fold(name): name for name in available}
    found = {}
    for name in dict.fromkeys(expected):
        found[name] = name if name in available else by_folded_name.get(_fold(name))

    ordered = [actual for actual in found.values() if actual is not None]
    ordered += sorted(name for name in available if name not in ordered)

    texts = {name: _read_text(available[name]) for name in dict.fromkeys(ordered)}
    return BrandBrain(
        documents=tuple(Document(name, text) for name, text in texts.items() if text),
        missing=tuple(name for name, actual in found.items() if actual is None),
        empty=tuple(name for name, text in texts.items() if not text),
    )


def load_agent_instructions(filename: str, directory: Path | None = None) -> str:
    path = (directory or settings.AGENTS_DIR) / filename
    if not path.is_file():
        raise FileNotFoundError(f"Agent instructions not found: {display_path(path)}")
    text = _read_text(path)
    if not text:
        raise ValueError(f"{display_path(path)} is empty; the agent needs its instructions")
    return text


def load_competitors(path: Path | None = None) -> tuple[Competitor, ...]:
    path = path or settings.COMPETITORS_FILE
    where = display_path(path)
    raw = read_yaml(path)
    reject_unknown(raw, {"competitors"}, where, "at the top level")
    entries = raw.get("competitors")
    if not isinstance(entries, list) or not entries:
        raise ValueError(f"{where}: 'competitors' must be a non-empty list")
    return tuple(_competitor(entry, number, where) for number, entry in enumerate(entries, 1))


def render_documents(documents: Iterable[Document]) -> str:
    """Wrap each document in a labeled block so the model can tell them apart."""
    return "\n\n".join(f'<document name="{d.name}">\n{d.text}\n</document>' for d in documents)


def render_competitors(competitors: Iterable[Competitor]) -> str:
    return "\n".join(
        f"- **{c.name}**\n"
        f"  - Website: {c.website}\n"
        f"  - LinkedIn: {c.linkedin}\n"
        f"  - Positioning: {c.positioning}"
        for c in competitors
    )


def _fold(name: str) -> str:
    return unicodedata.normalize("NFC", name).casefold()


def _read_text(path: Path) -> str:
    try:
        # "utf-8-sig" also accepts plain UTF-8 and drops the byte-order mark some editors add.
        return path.read_text(encoding="utf-8-sig").strip()
    except (OSError, UnicodeDecodeError) as exc:
        raise ValueError(f"Could not read {display_path(path)}: {exc}") from exc


def _competitor(entry: Any, number: int, where: str) -> Competitor:
    keys = ", ".join(_COMPETITOR_KEYS)
    if not isinstance(entry, dict):
        raise ValueError(f"{where}: competitor #{number} must be a mapping with the keys {keys}")
    name = entry.get("name")
    label = f"competitor #{number}" + (f" ({name})" if isinstance(name, str) and name else "")

    problems = []
    missing = [
        key for key in _COMPETITOR_KEYS
        if entry.get(key) is None or (isinstance(entry[key], str) and not entry[key].strip())
    ]
    if missing:
        problems.append(f"missing or empty: {', '.join(missing)}")
    not_text = [
        f"{key} (got {entry[key]!r}; put it in quotes)"
        for key in _COMPETITOR_KEYS
        if entry.get(key) is not None and not isinstance(entry[key], str)
    ]
    if not_text:
        problems.append(f"must be text: {', '.join(not_text)}")
    unknown = sorted(str(key) for key in set(entry) - set(_COMPETITOR_KEYS))
    if unknown:
        problems.append(f"unknown: {', '.join(unknown)}")
    if problems:
        raise ValueError(f"{where}: {label} has {'; '.join(problems)}. Each entry needs {keys}.")
    return Competitor(**{key: entry[key].strip() for key in _COMPETITOR_KEYS})
