"""What the Settings page reads and saves: the brand brain, the agent instructions,
the competitor list, and the model and its budgets.

Everything is checked before it is written, with the same loaders the agents use,
so the page can never save a file an agent would then refuse to read. Every save
goes through ``safefile``, which keeps the version before it.
"""

from __future__ import annotations

import dataclasses
import re
import tempfile
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import yaml

from src import competitive_brief as brief
from src import context, lead_followup, runlog
from src import settings as settings_module
from src.llm import Usage, estimate_cost
from src.llm.pricing import PRICE_NOTES, PRICES
from src.settings import LeadSettings, LLMSettings, load_settings

from . import safefile

MAX_COMPETITORS = 3
MAX_FILE_CHARS = 200_000

BRAND_BRAIN, AGENTS, CONFIG = "brand-brain", "agents", "config"

_BRAND_BRAIN_NOTES = {
    "voice-guide.md": "How you write: tone, vocabulary, writing rules, examples.",
    "offers.md": "Your services, their prices and who each one is for.",
    "ideal-client-profile.md": "Who you want to work with, their pains and buying signals.",
    "content-examples.md": "Samples of your past posts and emails.",
}
_AGENT_FILES = {
    brief.AGENT_FILE: (
        "Competitive brief agent",
        "What the weekly brief looks for and how it reports.",
    ),
    lead_followup.AGENT_FILE: (
        "Lead follow-up agent",
        "How each lead is researched and the email drafted.",
    ),
}
_REFINEMENTS = re.compile(r"^#{1,6}[ \t]+Refinements Log\b", re.I | re.M)

# The form's fields, where each lives in settings.yaml, and the range the page accepts.
# The upper ends are a guard against a typo that would multiply a run's cost.
_FIELDS: dict[str, tuple[str, str, int, int]] = {
    "brief_searches": ("llm", "web_search_max_uses", 1, 100),
    "brief_fetches": ("llm", "web_fetch_max_uses", 0, 50),
    "page_tokens": ("llm", "web_fetch_max_content_tokens", 500, 100_000),
    "lead_searches": ("lead_followup", "web_search_max_uses", 1, 25),
    "lead_fetches": ("lead_followup", "web_fetch_max_uses", 0, 15),
}
_SWITCHES = {
    "prompt_caching": ("llm", "prompt_caching"),
    "direct_tool_calls": ("llm", "direct_tool_calls"),
}
_MODEL_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,99}")
_COMPETITOR_LIMITS = {"name": 80, "website": 300, "positioning": 400, "linkedin": 300}
_COMPETITOR_LABELS = {
    "name": "Name",
    "website": "Website",
    "positioning": "Positioning",
    "linkedin": "LinkedIn page",
}
_DEFAULT_COMPETITORS_HEADER = (
    "# Competitors tracked by the competitive brief agent.\n"
    "# Each entry: name, website, one-line positioning, LinkedIn page.\n"
)


class Invalid(ValueError):
    """What the user asked to save cannot be saved, with a message written for them."""


# ------------------------------------------------------------------------- the overview


def overview(entries: list[dict[str, Any]]) -> dict[str, Any]:
    """Everything the Settings page shows, read fresh from disk."""
    return {
        "project_folder": str(settings_module.PROJECT_ROOT),
        "backups_folder": settings_module.display_path(settings_module.BACKUPS_DIR),
        "brand_brain": [_document(BRAND_BRAIN, name) for name in _names(BRAND_BRAIN)],
        "agents": [_document(AGENTS, name) for name in _names(AGENTS)],
        "competitors": competitors(),
        "model": model(entries),
    }


# ---------------------------------------------------------------------- files as text


def save_file(area: str, name: str, text: str, revision: str) -> dict[str, Any]:
    """Check and save one brand-brain or agent file, keeping the version before it."""
    path = _path(area, name)
    if "\x00" in text:
        raise Invalid("That text has characters a text file cannot hold.")
    if not text.strip():
        why = (
            "an agent cannot run without its instructions"
            if area == AGENTS
            else "an empty brand-brain file is left out of every prompt"
        )
        raise Invalid(f"{name} would be empty, and {why}. Write something, or discard.")
    if len(text) > MAX_FILE_CHARS:
        raise Invalid(
            f"{name} would be {len(text):,} characters. The limit is {MAX_FILE_CHARS:,}, "
            "and a file this long is sent in full with every request."
        )
    safefile.save(path, text, area, revision)
    return _document(area, name)


def undo_file(area: str, name: str) -> dict[str, Any]:
    safefile.undo(_path(area, name), area)
    return _document(area, name)


def _names(area: str) -> list[str]:
    """The files of an area that can be edited: the expected ones, then any others present."""
    if area == AGENTS:
        return list(_AGENT_FILES)
    if area != BRAND_BRAIN:
        return []
    try:
        loaded = load_settings(settings_module.SETTINGS_FILE, settings_module.ENV_FILE)
        expected = [name for name in loaded.brand_brain_files if _plain_markdown(name)]
    except (OSError, ValueError):
        expected = list(_BRAND_BRAIN_NOTES)
    folder = settings_module.BRAND_BRAIN_DIR
    present = sorted(
        path.name
        for path in (folder.glob("*.md") if folder.is_dir() else ())
        if path.is_file() and _plain_markdown(path.name) and path.name.lower() != "readme.md"
    )
    # An expected name stands for the file on disk that matches it ignoring case, as it
    # does when the agents load the folder.
    folded = {name.casefold(): name for name in present}
    names = [folded.get(name.casefold(), name) for name in expected]
    return list(dict.fromkeys([*names, *present]))


def _plain_markdown(name: str) -> bool:
    return Path(name).name == name and name.lower().endswith(".md") and not name.startswith(".")


def _path(area: str, name: str) -> Path:
    """The file called ``name`` in ``area``. Only a name the page was offered is accepted."""
    if name not in _names(area):
        raise LookupError(f"There is no editable file called {name}.")
    folder = settings_module.AGENTS_DIR if area == AGENTS else settings_module.BRAND_BRAIN_DIR
    return folder / name


def _document(area: str, name: str) -> dict[str, Any]:
    path = _path(area, name)
    error = None
    try:
        text = safefile.read(path)
    except ValueError as exc:
        text, error = None, str(exc)
    if area == AGENTS:
        title, note = _AGENT_FILES[name]
    else:
        title = name
        note = _BRAND_BRAIN_NOTES.get(name.lower(), "Also sent with every request.")
    return {
        "area": area,
        "name": name,
        "title": title,
        "note": note,
        "exists": text is not None or error is not None,
        "text": text or "",
        "revision": safefile.revision(text),
        "can_undo": safefile.can_undo(path, area),
        "error": error,
        "has_refinements_log": bool(text and _REFINEMENTS.search(text)),
    }


# ------------------------------------------------------------------------- competitors


def competitors() -> dict[str, Any]:
    path = settings_module.COMPETITORS_FILE
    items: list[dict[str, str]] = []
    error = None
    try:
        items = [dataclasses.asdict(item) for item in context.load_competitors(path)]
    except (OSError, ValueError) as exc:
        error = str(exc)
    budget = LLMSettings()
    try:
        budget = load_settings(settings_module.SETTINGS_FILE, settings_module.ENV_FILE).llm
    except (OSError, ValueError):
        pass
    return {
        "items": items,
        "max": MAX_COMPETITORS,
        "error": error,
        "revision": _revision(path),
        "can_undo": safefile.can_undo(path, CONFIG),
        "searches": budget.web_search_max_uses,
        "fetches": budget.web_fetch_max_uses,
    }


def save_competitors(items: Any, revision: str) -> dict[str, Any]:
    """Check the list, write ``competitors.yaml`` and prove the agent can read it back."""
    cleaned = _clean_competitors(items)
    path = settings_module.COMPETITORS_FILE
    try:
        current = safefile.read(path)
    except ValueError:
        current = None
    text = _competitors_yaml(cleaned, current)

    wanted = tuple(context.Competitor(**item) for item in cleaned)
    if _try(text, context.load_competitors) != wanted:
        raise Invalid("The competitor list could not be written safely. Nothing was saved.")
    safefile.save(path, text, CONFIG, revision)
    return competitors()


def undo_competitors() -> dict[str, Any]:
    safefile.undo(settings_module.COMPETITORS_FILE, CONFIG)
    return competitors()


def _clean_competitors(items: Any) -> list[dict[str, str]]:
    if not isinstance(items, list) or not items:
        raise Invalid(
            "Keep at least one competitor. The brief has nothing to research without one."
        )
    if len(items) > MAX_COMPETITORS:
        raise Invalid(
            f"Track at most {MAX_COMPETITORS} competitors. They share one search budget, "
            "so each extra one gets thinner research and makes the run cost more."
        )
    cleaned = []
    for number, item in enumerate(items, start=1):
        if not isinstance(item, dict):
            raise Invalid(f"Competitor {number} is not filled in.")
        entry = {}
        for key, label in _COMPETITOR_LABELS.items():
            value = item.get(key)
            value = " ".join(value.split()) if isinstance(value, str) else ""
            who = f"Competitor {number}" + (f" ({entry['name']})" if entry.get("name") else "")
            if not value:
                raise Invalid(f"{who}: {label} is needed.")
            if len(value) > _COMPETITOR_LIMITS[key]:
                raise Invalid(
                    f"{who}: {label} is too long ({len(value)} characters; "
                    f"the limit is {_COMPETITOR_LIMITS[key]})."
                )
            if key in ("website", "linkedin") and not _web_address(value):
                raise Invalid(
                    f"{who}: {label} must be a web address starting with https:// or http://."
                )
            entry[key] = value
        cleaned.append(entry)
    names = [entry["name"].casefold() for entry in cleaned]
    if len(set(names)) != len(names):
        raise Invalid("Two competitors have the same name. Give each one its own.")
    return cleaned


def _web_address(value: str) -> bool:
    try:
        parts = urlsplit(value)
    except ValueError:
        return False
    return parts.scheme in ("http", "https") and "." in parts.netloc and " " not in value


def _competitors_yaml(items: list[dict[str, str]], current: str | None) -> str:
    """The file's text: its own opening comments, then one block per competitor."""
    header = []
    for line in (current or _DEFAULT_COMPETITORS_HEADER).splitlines():
        if line.strip() and not line.lstrip().startswith("#"):
            break
        header.append(line)
    blocks = []
    for item in items:
        # PyYAML chooses the quoting each value needs; width keeps a value on one line.
        dumped = yaml.safe_dump(item, sort_keys=False, allow_unicode=True, width=10_000)
        lines = dumped.strip().splitlines()
        marked = (("  - " if first else "    ") + line for first, line in _first(lines))
        blocks.append("\n".join(marked))
    opening = "\n".join(header).rstrip()
    return (opening + "\n\n" if opening else "") + "competitors:\n" + "\n\n".join(blocks) + "\n"


# ------------------------------------------------------------------- model and budgets


def model(entries: list[dict[str, Any]]) -> dict[str, Any]:
    path = settings_module.SETTINGS_FILE
    values = error = None
    try:
        values = _values(load_settings(path, settings_module.ENV_FILE))
    except (OSError, ValueError) as exc:
        error = str(exc)
    basis, options = _options(entries, values["model"] if values else None)
    return {
        "values": values,
        "defaults": _values(None),
        "ranges": {name: {"min": low, "max": high} for name, (_, _, low, high) in _FIELDS.items()},
        "options": options,
        "basis": basis,
        "error": error,
        "revision": _revision(path),
        "can_undo": safefile.can_undo(path, CONFIG),
    }


def save_model(values: Any, revision: str) -> dict[str, Any]:
    """Check the form, change only those lines of ``settings.yaml`` and prove it still loads."""
    cleaned = _clean_model(values)
    path = settings_module.SETTINGS_FILE
    try:
        current = safefile.read(path) or ""
    except ValueError as exc:
        raise Invalid(str(exc)) from exc

    changes: dict[tuple[str, str], Any] = {("llm", "model"): cleaned["model"]}
    for name, (section, key, _, _) in _FIELDS.items():
        changes[(section, key)] = cleaned[name]
    for name, (section, key) in _SWITCHES.items():
        changes[(section, key)] = cleaned[name]
    text = set_scalars(current, changes)

    try:
        loaded = _try(text, lambda scratch: load_settings(scratch, scratch.with_name("no.env")))
    except (OSError, ValueError) as exc:
        raise Invalid(
            f"settings.yaml has a problem this form cannot fix: {_without_scratch(exc)} "
            "Fix it in a text editor, or undo the last save."
        ) from exc
    if _values(loaded) != cleaned:
        raise Invalid("The settings could not be written safely. Nothing was saved.")
    safefile.save(path, text, CONFIG, revision)
    return model(runlog.load())


def undo_model() -> dict[str, Any]:
    safefile.undo(settings_module.SETTINGS_FILE, CONFIG)
    return model(runlog.load())


def set_scalars(text: str, changes: dict[tuple[str, str], Any]) -> str:
    """Set ``section.key`` values in YAML text, leaving every other line and comment as it is.

    Only plain two-level settings are handled: a top-level ``section:`` and the
    keys directly under it. A key that is not there yet is added to its section,
    and a section that is not there yet is added at the end.
    """
    lines = text.splitlines()
    pending = dict(changes)
    section: str | None = None
    indent: dict[str, str] = {}
    last: dict[str, int] = {}
    for index, line in enumerate(lines):
        if line[:1] not in ("", " ", "\t", "#"):
            top = re.fullmatch(r"([A-Za-z_]\w*):\s*(#.*)?", line)
            section = top.group(1) if top else None
            if section:
                last[section] = index
            continue
        if section is None or not line.strip() or line.lstrip().startswith("#"):
            continue
        last[section] = index
        found = re.fullmatch(r"(\s+)([A-Za-z_]\w*):(?:\s+(.*?))?(\s+#.*)?", line)
        if found is None:
            continue
        indent.setdefault(section, found.group(1))
        if found.group(1) != indent[section] or (section, found.group(2)) not in pending:
            continue
        value = _scalar(pending.pop((section, found.group(2))))
        lines[index] = f"{found.group(1)}{found.group(2)}: {value}{found.group(4) or ''}"

    # Add what was not found, bottom section first so earlier line numbers stay right.
    for name in sorted({name for name, _ in pending}, key=lambda name: -last.get(name, -1)):
        added = [
            f"{indent.get(name, '  ')}{key}: {_scalar(value)}"
            for (owner, key), value in pending.items()
            if owner == name
        ]
        if name in last:
            lines[last[name] + 1 : last[name] + 1] = added
        else:
            lines += ["", f"{name}:", *added]
    return "\n".join(lines) + "\n"


def _scalar(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    return str(value) if _MODEL_ID.fullmatch(str(value)) else yaml.safe_dump(str(value)).strip()


def _values(loaded: Any) -> dict[str, Any]:
    """The form's view of the settings. ``None`` gives the built-in defaults."""
    llm = loaded.llm if loaded else LLMSettings()
    lead = loaded.lead_followup if loaded else LeadSettings()
    blocks = {"llm": llm, "lead_followup": lead}
    values: dict[str, Any] = {"model": llm.model}
    for name, (section, key, _, _) in _FIELDS.items():
        values[name] = getattr(blocks[section], key)
    for name, (section, key) in _SWITCHES.items():
        values[name] = getattr(blocks[section], key)
    return values


def _clean_model(values: Any) -> dict[str, Any]:
    if not isinstance(values, dict):
        raise Invalid("The settings form was not filled in.")
    chosen = values.get("model")
    if not isinstance(chosen, str) or not _MODEL_ID.fullmatch(chosen.strip()):
        raise Invalid("Choose a model. A model name has letters, numbers, dots and dashes only.")
    cleaned: dict[str, Any] = {"model": chosen.strip()}
    labels = {
        "brief_searches": "Searches per brief",
        "brief_fetches": "Pages opened per brief",
        "page_tokens": "Most text read from one page",
        "lead_searches": "Searches per lead",
        "lead_fetches": "Pages opened per lead",
    }
    for name, (_, _, low, high) in _FIELDS.items():
        value = values.get(name)
        if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
            raise Invalid(f"{labels[name]} must be a whole number from {low:,} to {high:,}.")
        cleaned[name] = value
    for name in _SWITCHES:
        if not isinstance(values.get(name), bool):
            raise Invalid("Prompt caching and direct tool calls must each be on or off.")
        cleaned[name] = values[name]
    return cleaned


def _options(
    entries: list[dict[str, Any]], current: str | None
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Each model with a rough cost per run, worked out from what the last runs used."""
    last_brief = next(
        (e for e in entries if e.get("agent") == runlog.BRIEF and e.get("usage")), None
    )
    last_batch = next(
        (
            e
            for e in entries
            if e.get("agent") == runlog.LEADS
            and e.get("usage")
            and int((e.get("details") or {}).get("processed") or 0) > 0
        ),
        None,
    )
    brief_usage = _usage(last_brief)
    batch_usage = _usage(last_batch)
    leads = int((last_batch.get("details") or {}).get("processed") or 0) if last_batch else 0

    names = list(PRICES)
    if current and current not in names:
        names.append(current)
    options = []
    for name in names:
        price = PRICES.get(name)
        per_brief = estimate_cost(name, brief_usage) if brief_usage else None
        per_batch = estimate_cost(name, batch_usage) if batch_usage else None
        options.append(
            {
                "id": name,
                "known": price is not None,
                "default": name == LLMSettings().model,
                "brief_cost": per_brief,
                "lead_cost": per_batch / leads if per_batch is not None and leads else None,
                "input_per_mtok": price.input_per_mtok if price else None,
                "output_per_mtok": price.output_per_mtok if price else None,
                "note": PRICE_NOTES.get(name, ""),
            }
        )
    basis = {
        "brief": bool(brief_usage),
        "brief_searches": brief_usage.web_searches if brief_usage else 0,
        "leads": leads,
    }
    return basis, options


def _usage(entry: dict[str, Any] | None) -> Usage | None:
    if not entry:
        return None
    known = {field.name for field in dataclasses.fields(Usage)}
    try:
        return Usage(**{k: int(v) for k, v in (entry.get("usage") or {}).items() if k in known})
    except (TypeError, ValueError):
        return None


# ----------------------------------------------------------------------------- helpers


def _first(lines: list[str]) -> list[tuple[bool, str]]:
    return [(index == 0, line) for index, line in enumerate(lines)]


def _revision(path: Path) -> str:
    try:
        return safefile.revision(safefile.read(path))
    except ValueError:
        return "unreadable"


def _try(text: str, load: Any) -> Any:
    """Load ``text`` from a scratch file with one of the agents' own loaders."""
    with tempfile.TemporaryDirectory() as folder:
        scratch = Path(folder) / "check.yaml"
        scratch.write_text(text, encoding="utf-8")
        return load(scratch)


def _without_scratch(exc: BaseException) -> str:
    """An error from a scratch-file check, without the scratch file's own path in it."""
    message = re.sub(r"\S*check\.yaml:?\s*", "", str(exc)).strip()
    return message if message.endswith(".") else message + "."
