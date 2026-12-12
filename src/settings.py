"""Project configuration.

Two sources, one object:

* ``config/settings.yaml`` holds everything tunable: the model, token caps and
  which brand-brain files to expect.
* ``.env`` holds secrets and is loaded into the environment with python-dotenv,
  where the provider SDK reads them. A key never goes in YAML.

Call :func:`load_settings` once at startup and pass the result around. No other
module reads ``settings.yaml`` or ``.env`` directly. Every problem with a config
file is raised as ``ValueError`` (or ``OSError`` for a missing file) with a
message that names the file, so the CLI can print one readable line.
"""

from __future__ import annotations

from contextvars import ContextVar, Token
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = PROJECT_ROOT / "config"
BRAND_BRAIN_DIR = PROJECT_ROOT / "brand-brain"
AGENTS_DIR = PROJECT_ROOT / "agents"
OUTPUTS_DIR = PROJECT_ROOT / "outputs"
DATA_DIR = PROJECT_ROOT / "data"
LEADS_FILE = DATA_DIR / "leads.csv"
SETTINGS_FILE = CONFIG_DIR / "settings.yaml"
COMPETITORS_FILE = CONFIG_DIR / "competitors.yaml"
ENV_FILE = PROJECT_ROOT / ".env"
BACKUPS_DIR = PROJECT_ROOT / "backups"

# ---------------------------------------------------------------- workspaces (hosted mode)
# The constants above are the paths of the one local project. The hosted web edition
# (server/hosted.py) serves many visitors from one process, so it turns them into
# per-request values: enable_workspaces() removes them from this module, and the
# module-level __getattr__ below answers for them instead, from the workspace that the
# current request (or the run it started) is using. Every other module already reads
# them as ``settings.OUTPUTS_DIR`` at call time, so nothing else has to change, and a
# local run never calls enable_workspaces(), so it keeps the plain constants.
_ORIGINAL_ROOT = PROJECT_ROOT
_PATHS: dict[str, tuple[str, ...]] = {
    "PROJECT_ROOT": (),
    "CONFIG_DIR": ("config",),
    "BRAND_BRAIN_DIR": ("brand-brain",),
    "AGENTS_DIR": ("agents",),
    "OUTPUTS_DIR": ("outputs",),
    "DATA_DIR": ("data",),
    "LEADS_FILE": ("data", "leads.csv"),
    "SETTINGS_FILE": ("config", "settings.yaml"),
    "COMPETITORS_FILE": ("config", "competitors.yaml"),
    "ENV_FILE": (".env",),
    "BACKUPS_DIR": ("backups",),
}
_WORKSPACE: ContextVar[Path | None] = ContextVar("workspace_root", default=None)
_dynamic_base: Path | None = None


def enable_workspaces(base: Path) -> None:
    """Resolve every project path from the current workspace, falling back to ``base``."""
    global _dynamic_base
    _dynamic_base = Path(base)
    for name in _PATHS:
        globals().pop(name, None)


def disable_workspaces() -> None:
    """Back to the plain constants of the local project (used by tests)."""
    global _dynamic_base
    _dynamic_base = None
    for name, parts in _PATHS.items():
        globals()[name] = _ORIGINAL_ROOT.joinpath(*parts)


def workspaces_enabled() -> bool:
    return _dynamic_base is not None


def use_workspace(root: Path | None) -> Token:
    """Make ``root`` the project folder for this context. Pass the token to reset_workspace."""
    return _WORKSPACE.set(Path(root) if root is not None else None)


def reset_workspace(token: Token) -> None:
    _WORKSPACE.reset(token)


def current_root() -> Path:
    """The project folder paths resolve from right now."""
    if _dynamic_base is None:
        return globals().get("PROJECT_ROOT", _ORIGINAL_ROOT)
    return _WORKSPACE.get() or _dynamic_base


def __getattr__(name: str) -> Path:
    if name in _PATHS and _dynamic_base is not None:
        return current_root().joinpath(*_PATHS[name])
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def _require_count(name: str, value: Any, minimum: int) -> None:
    """``value`` must be a whole number of at least ``minimum`` (and not a YAML true/false)."""
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        wanted = "a positive whole number" if minimum == 1 else "a whole number, 0 or more"
        raise ValueError(f"{name} must be {wanted}; got {value!r}")


@dataclass(frozen=True)
class LLMSettings:
    """Model configuration shared by every agent. Mirrors the ``llm`` block in settings.yaml."""

    provider: str = "anthropic"
    model: str = "claude-sonnet-5-5"
    max_tokens: int = 16000
    effort: str = "high"
    web_search_max_uses: int = 20
    web_fetch_max_uses: int = 10
    """How many pages the model may open per run. 0 turns web fetch off."""
    web_fetch_max_content_tokens: int = 5000
    """Roughly how much of each fetched page is read, which bounds what a fetch can cost."""
    prompt_caching: bool = True
    """Bill the model's re-reads of earlier search results and pages at the cached rate."""
    direct_tool_calls: bool = True
    """Have the model call search and fetch itself, not from inside a code sandbox, so the
    app sees every refused or failed call."""

    def __post_init__(self) -> None:
        # Type checks only. Which values a provider accepts is that provider's business.
        for name in ("provider", "model", "effort"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"llm.{name} must be a non-empty string; got {value!r}")
        for name in ("max_tokens", "web_search_max_uses", "web_fetch_max_content_tokens"):
            _require_count(f"llm.{name}", getattr(self, name), minimum=1)
        for name in ("prompt_caching", "direct_tool_calls"):
            value = getattr(self, name)
            if not isinstance(value, bool):
                raise ValueError(f"llm.{name} must be true or false; got {value!r}")
        _require_count("llm.web_fetch_max_uses", self.web_fetch_max_uses, minimum=0)


@dataclass(frozen=True)
class LeadSettings:
    """Research budget for ONE lead. Mirrors the ``lead_followup`` block in settings.yaml."""

    web_search_max_uses: int = 5
    web_fetch_max_uses: int = 3

    def __post_init__(self) -> None:
        _require_count("lead_followup.web_search_max_uses", self.web_search_max_uses, minimum=1)
        _require_count("lead_followup.web_fetch_max_uses", self.web_fetch_max_uses, minimum=0)


@dataclass(frozen=True)
class Settings:
    llm: LLMSettings
    brand_brain_files: tuple[str, ...]
    lead_followup: LeadSettings = LeadSettings()


def display_path(path: Path) -> str:
    """``path`` relative to the project root when it is inside it, for readable messages."""
    try:
        return str(path.resolve().relative_to(current_root().resolve()))
    except ValueError:
        return str(path)


class _UniqueKeyLoader(yaml.SafeLoader):
    """A safe loader that rejects a repeated key instead of silently keeping the last one."""

    def __init__(self, stream: Any) -> None:
        super().__init__(stream)
        self._checked: set[int] = set()

    def flatten_mapping(self, node: Any) -> None:
        # Check each mapping once, as written, before PyYAML merges ``<<`` keys into it.
        # After merging, a key that overrides a merged one legitimately appears twice.
        if id(node) not in self._checked:
            self._checked.add(id(node))
            self._reject_repeats(node)
        super().flatten_mapping(node)

    def _reject_repeats(self, node: Any) -> None:
        seen = set()
        for key_node, _ in node.value:
            if key_node.tag == "tag:yaml.org,2002:merge":
                continue
            key = self.construct_object(key_node, deep=True)
            try:
                duplicate = key in seen
            except TypeError:  # an unhashable key; the parent class reports it
                continue
            if duplicate:
                raise yaml.constructor.ConstructorError(
                    None, None, f"duplicate key {key!r}", key_node.start_mark
                )
            seen.add(key)


def read_yaml(path: Path) -> dict[str, Any]:
    """Parse a YAML file whose top level must be a mapping. An empty file gives ``{}``."""
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError(f"{display_path(path)} is not UTF-8 text: {exc}") from exc
    try:
        raw = yaml.load(text, Loader=_UniqueKeyLoader)  # noqa: S506 (a SafeLoader subclass)
    except (yaml.YAMLError, ValueError, RecursionError) as exc:
        # PyYAML raises a plain ValueError for an impossible date such as 2026-02-30.
        raise ValueError(f"{display_path(path)} is not valid YAML: {exc}") from exc
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ValueError(f"{display_path(path)}: the top level must be a mapping of keys")
    return raw


def _block(raw: dict[str, Any], key: str, path: Path) -> dict[str, Any]:
    value = raw.get(key)
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError(f"{display_path(path)}: '{key}' must be a mapping of keys")
    return value


def reject_unknown(found: dict[str, Any], known: set[str], where: str, place: str) -> None:
    """A misspelled key must stop the run, not fall back to a default that changes spend."""
    unknown = sorted(str(key) for key in set(found) - known)
    if unknown:
        raise ValueError(f"{where}: unknown key {place}: {', '.join(unknown)}")


def load_settings(settings_file: Path = SETTINGS_FILE, env_file: Path = ENV_FILE) -> Settings:
    """Read ``settings.yaml`` and load ``.env`` into the environment.

    An unknown key at any level is an error, so a typo is caught at startup
    instead of being silently replaced by a default.
    """
    try:
        load_dotenv(env_file)  # No-op when the file is missing; never overrides the shell.
    except UnicodeDecodeError:
        # Do not echo the decoder's message: this is the secrets file.
        raise ValueError(f"{display_path(env_file)} is not UTF-8 text; save it as UTF-8") from None
    raw = read_yaml(settings_file)
    where = display_path(settings_file)
    reject_unknown(raw, {"llm", "brand_brain", "lead_followup"}, where, "at the top level")

    llm_raw = _block(raw, "llm", settings_file)
    reject_unknown(llm_raw, {field.name for field in fields(LLMSettings)}, where, "under llm")
    try:
        llm = LLMSettings(**llm_raw)
    except ValueError as exc:
        raise ValueError(f"{where}: {exc}") from exc

    brand_brain = _block(raw, "brand_brain", settings_file)
    reject_unknown(brand_brain, {"files"}, where, "under brand_brain")
    files = brand_brain.get("files")
    if files is None:
        files = []
    if not isinstance(files, list) or not all(isinstance(name, str) for name in files):
        raise ValueError(f"{where}: brand_brain.files must be a list of file names")
    lead_raw = _block(raw, "lead_followup", settings_file)
    reject_unknown(
        lead_raw, {field.name for field in fields(LeadSettings)}, where, "under lead_followup"
    )
    try:
        lead_followup = LeadSettings(**lead_raw)
    except ValueError as exc:
        raise ValueError(f"{where}: {exc}") from exc

    return Settings(
        llm=llm, brand_brain_files=tuple(dict.fromkeys(files)), lead_followup=lead_followup
    )
