"""The hosted web edition: one public server, many visitors.

The local app is built for one person on one Mac. Putting it online changes who can
reach it, so these rules apply when the server starts with ``--hosted``:

* **Everyone starts on the owner's data.** At startup the project's brand brain,
  agent instructions, competitors, leads and saved outputs are copied into a shared
  folder. Visitors see the same dashboard, briefs and drafts the owner sees locally.
* **Changes are private.** The first change a visitor makes (a Settings save, a
  leads upload, a Reviewed tick) copies the shared folder into a workspace that only
  their browser session can see, and every later request of theirs uses it. Nobody
  can change what other visitors see. Idle workspaces are deleted after a day.
* **The owner's key is capped.** Runs paid for with the owner's key are limited to a
  fixed number per day in total (5 by default), one at a time, and each one is small:
  one competitor or one lead, a cheaper model, a few searches.
* **A visitor can bring their own key.** It is held in this server's memory for their
  session only: never written to disk, never logged, never sent back to the page,
  and forgotten after two idle hours. Runs on it are full-size and uncapped.
* **Google is off.** No sign-in, no Sheets import, no Gmail drafts, so nobody's
  Google account can be reached from a public page.

The owner's key comes from the ANTHROPIC_API_KEY environment variable (a host
secret). It is taken out of the environment at startup, so nothing can pick it up
implicitly: every run is given its key explicitly (see src/llm/credentials.py).
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import json
import os
import re
import shutil
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from src import settings as settings_module
from src.llm import credentials
from src.settings import Settings

from .runs import Busy, Job, Run, RunManager

SEEDED_FOLDERS = ("agents", "brand-brain", "config", "data", "outputs")
SID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{20,64}$")
KEY_PATTERN = re.compile(r"^sk-ant-[A-Za-z0-9_-]{20,300}$")

# Requests that change files. In the shared folder they first fork a private workspace.
_WRITE_PREFIXES = ("/api/settings/", "/api/leads/files")
_REVIEWED = re.compile(r"^/api/batches/[^/]+/reviewed/\d+$")


class QuotaExhausted(RuntimeError):
    """The owner's runs for today are used up."""


class WorkspaceLimit(RuntimeError):
    """Too many private workspaces exist right now."""


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


@dataclasses.dataclass(frozen=True)
class HostedConfig:
    seed_root: Path
    state_dir: Path = Path("/tmp/outreach-engine")
    owner_runs_per_day: int = 5
    timezone: str = "America/Los_Angeles"
    # The small run paid for with the owner's key.
    demo_model: str = "claude-haiku-5-5"
    demo_effort: str = "low"
    demo_max_tokens: int = 8000
    demo_brief_searches: int = 3
    demo_brief_fetches: int = 1
    demo_lead_searches: int = 2
    demo_lead_fetches: int = 1
    demo_page_tokens: int = 3000
    # On a visitor's own copy, the brand brain and agent files they send with an
    # owner-key run are capped, because every character is paid input.
    owner_run_max_context_chars: int = 40_000
    max_workspaces: int = 200
    workspace_ttl_hours: int = 24
    key_ttl_minutes: int = 120
    max_concurrent_runs: int = 2
    public_hosts: tuple[str, ...] = ()

    @classmethod
    def from_env(cls, seed_root: Path) -> HostedConfig:
        hosts = tuple(
            host.strip().lower()
            for host in os.environ.get("OE_PUBLIC_HOSTS", "").split(",")
            if host.strip()
        )
        return cls(
            seed_root=seed_root,
            state_dir=Path(os.environ.get("OE_STATE_DIR", "/tmp/outreach-engine")),
            owner_runs_per_day=_env_int("OE_OWNER_RUNS_PER_DAY", 5),
            timezone=os.environ.get("OE_TIMEZONE", "America/Los_Angeles"),
            demo_model=os.environ.get("OE_DEMO_MODEL", "claude-haiku-5-5"),
            demo_effort=os.environ.get("OE_DEMO_EFFORT", "low"),
            public_hosts=hosts,
        )


def small_run(config: HostedConfig) -> Callable[[Settings], Settings]:
    """Shrink a run paid for with the owner's key, whatever the settings file says."""

    def adjust(settings: Settings) -> Settings:
        llm = dataclasses.replace(
            settings.llm,
            model=config.demo_model,
            effort=config.demo_effort,
            max_tokens=config.demo_max_tokens,
            web_search_max_uses=config.demo_brief_searches,
            web_fetch_max_uses=config.demo_brief_fetches,
            web_fetch_max_content_tokens=config.demo_page_tokens,
        )
        leads = dataclasses.replace(
            settings.lead_followup,
            web_search_max_uses=config.demo_lead_searches,
            web_fetch_max_uses=config.demo_lead_fetches,
        )
        return dataclasses.replace(settings, llm=llm, lead_followup=leads)

    return adjust


class OwnerQuota:
    """Runs on the owner's key: a fixed number per day in total, one at a time.

    The count is kept in a small file so a restart within the day keeps it, as long as
    the host keeps its disk. A host that wipes its disk on restart resets the count, so
    the spend limit on the key in the Anthropic console is the hard backstop.
    """

    def __init__(self, path: Path, per_day: int, timezone: str) -> None:
        self._path = path
        self._per_day = per_day
        self._zone = ZoneInfo(timezone)
        self._lock = threading.Lock()
        self._in_flight = False

    def _today(self) -> str:
        return dt.datetime.now(self._zone).date().isoformat()

    def _load(self) -> dict[str, Any]:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            if data.get("day") == self._today():
                return {"day": data["day"], "used": int(data.get("used", 0))}
        except (OSError, ValueError, TypeError):
            pass
        return {"day": self._today(), "used": 0}

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            used = self._load()["used"]
            return {
                "per_day": self._per_day,
                "used": min(used, self._per_day),
                "left": max(self._per_day - used, 0),
                "busy": self._in_flight,
            }

    def reserve(self) -> None:
        """Take one of today's runs, or raise. A run counts from the moment it starts."""
        with self._lock:
            if self._in_flight:
                raise Busy(
                    "Another visitor's run on the owner's key is in progress. "
                    "Try again in a minute, or add your own API key in Settings."
                )
            state = self._load()
            if state["used"] >= self._per_day:
                raise QuotaExhausted(
                    f"Today's {self._per_day} runs on the owner's key are used up. They reset "
                    "at midnight Pacific time. To run now, add your own API key in Settings."
                )
            state["used"] += 1
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._path.write_text(json.dumps(state), encoding="utf-8")
            self._in_flight = True

    def release(self) -> None:
        with self._lock:
            self._in_flight = False


@dataclasses.dataclass
class Session:
    sid: str
    manager: RunManager = dataclasses.field(default_factory=RunManager)
    key: str | None = None
    key_used: float = 0.0
    seen: float = dataclasses.field(default_factory=time.monotonic)


class Hosted:
    """Everything the hosted edition adds to one server process."""

    MAX_SESSIONS = 5000

    def __init__(self, config: HostedConfig) -> None:
        self.config = config
        self.shared_root = config.state_dir / "shared"
        self.workspaces_dir = config.state_dir / "workspaces"
        self.quota = OwnerQuota(
            config.state_dir / "owner-quota.json", config.owner_runs_per_day, config.timezone
        )
        self._sessions: dict[str, Session] = {}
        self._runs: dict[str, tuple[Run, RunManager]] = {}
        self._lock = threading.Lock()
        # Taken out of the environment so no code path can use it without being told to.
        self._owner_key = (os.environ.pop("ANTHROPIC_API_KEY", "") or "").strip() or None
        os.environ.pop("ANTHROPIC_AUTH_TOKEN", None)
        credentials.require_explicit_key(True)
        self._seed()
        settings_module.enable_workspaces(self.shared_root)

    # ------------------------------------------------------------------ folders

    def _seed(self) -> None:
        """A fresh shared folder from the project's own files, on every start."""
        if self.shared_root.exists():
            shutil.rmtree(self.shared_root)
        self.shared_root.mkdir(parents=True)
        for name in SEEDED_FOLDERS:
            source = self.config.seed_root / name
            if source.is_dir():
                shutil.copytree(
                    source, self.shared_root / name, ignore=shutil.ignore_patterns("demo", ".*")
                )
        self.workspaces_dir.mkdir(parents=True, exist_ok=True)

    def workspace(self, sid: str | None) -> Path | None:
        """The visitor's private copy, if they have made one."""
        if not sid or not SID_PATTERN.match(sid):
            return None
        path = self.workspaces_dir / sid
        return path if path.is_dir() else None

    def root_for(self, sid: str | None) -> Path:
        found = self.workspace(sid)
        if found is not None:
            os.utime(found)  # marks it in use, for the idle clean-up
            return found
        return self.shared_root

    def fork(self, sid: str) -> Path:
        """Copy the shared folder into a private workspace for ``sid``."""
        existing = self.workspace(sid)
        if existing is not None:
            return existing
        with self._lock:
            count = sum(1 for _ in self.workspaces_dir.iterdir())
            if count >= self.config.max_workspaces:
                self.clean_up()
                if sum(1 for _ in self.workspaces_dir.iterdir()) >= self.config.max_workspaces:
                    raise WorkspaceLimit(
                        "Too many visitors are editing right now. Try again later."
                    )
            target = self.workspaces_dir / sid
            partial = self.workspaces_dir / f".{sid}.partial"
            shutil.rmtree(partial, ignore_errors=True)
            shutil.copytree(self.shared_root, partial, ignore=shutil.ignore_patterns("backups"))
            partial.rename(target)
        return target

    def reset(self, sid: str) -> None:
        """Delete the visitor's private copy; they are back on the shared data."""
        found = self.workspace(sid)
        if found is not None:
            session = self._sessions.get(sid)
            if session is not None and self._running(session):
                raise Busy("Wait for your run to finish before going back to the original data.")
            shutil.rmtree(found)

    def needs_fork(self, method: str, path: str) -> bool:
        if method not in {"POST", "PUT", "DELETE", "PATCH"}:
            return False
        return path.startswith(_WRITE_PREFIXES) or bool(_REVIEWED.match(path))

    def clean_up(self) -> None:
        """Delete idle workspaces and forget idle sessions and keys."""
        cutoff = time.time() - self.config.workspace_ttl_hours * 3600
        for path in list(self.workspaces_dir.iterdir()):
            try:
                if path.stat().st_mtime < cutoff or path.name.endswith(".partial"):
                    shutil.rmtree(path, ignore_errors=True)
            except OSError:
                pass
        now = time.monotonic()
        with self._lock:
            for sid, session in list(self._sessions.items()):
                if session.key and now - session.key_used > self.config.key_ttl_minutes * 60:
                    session.key = None
                if now - session.seen > self.config.workspace_ttl_hours * 3600 and not self._running(
                    session
                ):
                    del self._sessions[sid]
            latest = {s.manager.latest().id for s in self._sessions.values() if s.manager.latest()}
            for run_id, (run, _) in list(self._runs.items()):
                if run.finished and run_id not in latest:
                    del self._runs[run_id]

    # ------------------------------------------------------------------ sessions

    def session(self, sid: str | None) -> Session | None:
        if not sid or not SID_PATTERN.match(sid):
            return None
        with self._lock:
            found = self._sessions.get(sid)
            if found is None:
                if len(self._sessions) >= self.MAX_SESSIONS:
                    self._evict_oldest()
                found = self._sessions[sid] = Session(sid)
            found.seen = time.monotonic()
            if found.key and found.seen - found.key_used > self.config.key_ttl_minutes * 60:
                found.key = None
            return found

    def _evict_oldest(self) -> None:
        idle = [s for s in self._sessions.values() if not self._running(s)]
        for session in sorted(idle, key=lambda s: s.seen)[: max(len(idle) // 10, 1)]:
            del self._sessions[session.sid]

    @staticmethod
    def _running(session: Session) -> bool:
        latest = session.manager.latest()
        return latest is not None and not latest.finished

    def set_key(self, session: Session, key: str) -> None:
        key = key.strip()
        if not KEY_PATTERN.match(key):
            raise ValueError("That doesn't look like an Anthropic API key. It starts with sk-ant-.")
        session.key = key
        session.key_used = time.monotonic()

    def clear_key(self, session: Session) -> None:
        session.key = None

    # ------------------------------------------------------------------ runs

    @property
    def owner_key_configured(self) -> bool:
        return self._owner_key is not None

    def start(
        self,
        session: Session,
        agent: str,
        build: Callable[[Callable[[Settings], Settings] | None], Job],
    ) -> Run:
        """Start a run for ``session``: on their key if they gave one, else a small owner run."""
        with self._lock:
            running = sum(1 for s in self._sessions.values() if self._running(s))
        if self._running(session):
            raise Busy("Your run is still in progress.")
        if running >= self.config.max_concurrent_runs:
            raise Busy("The server is busy with other visitors' runs. Try again in a minute.")

        if session.key:
            session.key_used = time.monotonic()
            token = credentials.use_key(session.key)
            try:
                run = session.manager.start(agent, build(None))
            finally:
                credentials.reset_key(token)
        else:
            if not self.owner_key_configured:
                raise QuotaExhausted(
                    "The owner's key isn't set up on this server. Add your own API key in Settings."
                )
            self._check_context_size()
            self.quota.reserve()
            job = build(small_run(self.config))

            def owner_job(emit: Any) -> dict[str, Any]:
                try:
                    return job(emit)
                finally:
                    self.quota.release()

            token = credentials.use_key(self._owner_key)
            try:
                run = session.manager.start(agent, owner_job)
            except BaseException:
                self.quota.release()
                raise
            finally:
                credentials.reset_key(token)
        with self._lock:
            self._runs[run.id] = (run, session.manager)
        return run

    def _check_context_size(self) -> None:
        """On a visitor's own copy, keep what an owner-key run sends within a fixed size."""
        if settings_module.current_root() == self.shared_root:
            return
        total = 0
        for folder in (settings_module.BRAND_BRAIN_DIR, settings_module.AGENTS_DIR):
            for path in folder.glob("*.md") if folder.is_dir() else ():
                try:
                    total += path.stat().st_size
                except OSError:
                    pass
        if total > self.config.owner_run_max_context_chars:
            raise QuotaExhausted(
                f"Your brand brain and agent files add up to about {total:,} characters. "
                f"Runs on the owner's key allow {self.config.owner_run_max_context_chars:,}. "
                "Shorten them, or add your own API key in Settings."
            )

    def find_run(self, run_id: str) -> Run | None:
        with self._lock:
            found = self._runs.get(run_id)
        return found[0] if found else None

    def follow(self, run: Run, after: int = 0) -> Any:
        """Follow a run's events through the manager that owns it."""
        with self._lock:
            found = self._runs.get(run.id)
        if found is None:
            return iter(())
        return found[1].follow(run, after)

    # ------------------------------------------------------------------ status

    def status(self, session: Session | None) -> dict[str, Any]:
        private = bool(session and self.workspace(session.sid))
        config = self.config
        return {
            "owner_runs": {**self.quota.snapshot(), "configured": self.owner_key_configured},
            "visitor_key": bool(session and session.key),
            "workspace": "private" if private else "shared",
            "small_run": {
                "model": config.demo_model,
                "brief_searches": config.demo_brief_searches,
                "lead_searches": config.demo_lead_searches,
            },
            "key_ttl_minutes": config.key_ttl_minutes,
            "workspace_ttl_hours": config.workspace_ttl_hours,
        }


class HostedGoogleLink:
    """Google is off in the hosted edition. Same methods as the real link; none of them reach Google."""

    demo = False
    MESSAGE = (
        "Google sign-in is turned off in the online demo, so no Google account can be "
        "reached from this page. It works in the app when you run it on your own computer."
    )

    def status(self) -> dict[str, Any]:
        return {
            "demo": False,
            "hosted": True,
            "setup": "missing",
            "setup_message": self.MESSAGE,
            "state": "disconnected",
            "error": None,
            "sheets": False,
            "drafts": False,
            "connected_at": None,
        }

    def connect(self) -> None:
        from src.google_link.auth import SignInError

        raise SignInError(self.MESSAGE)

    def disconnect(self) -> bool:
        return True
