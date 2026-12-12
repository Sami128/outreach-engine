"""Runs one agent at a time in a background thread and lets the browser follow it.

A run costs money, so only one may be in flight. Each run keeps an ordered list
of events; the browser reads them as server-sent events and can reconnect from
any position without missing one.
"""

from __future__ import annotations

import contextvars
import datetime as dt
import threading
import uuid
from collections.abc import Callable, Iterator
from typing import Any

RUNNING = "running"
FAILED = "failed"

Emit = Callable[[dict[str, Any]], None]
Job = Callable[[Emit], dict[str, Any]]


class Busy(RuntimeError):
    """Another run is still in progress."""


class JobError(RuntimeError):
    """A run could not start or finish, with a message written for the user."""


class Run:
    def __init__(self, agent: str) -> None:
        self.id = uuid.uuid4().hex[:12]
        self.agent = agent
        self.status = RUNNING
        self.started_at = dt.datetime.now().astimezone().isoformat(timespec="seconds")
        self.events: list[dict[str, Any]] = []
        self.entry: dict[str, Any] | None = None
        self.error: str | None = None

    @property
    def finished(self) -> bool:
        return self.status != RUNNING

    def summary(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "agent": self.agent,
            "status": self.status,
            "started_at": self.started_at,
            "events": len(self.events),
            "error": self.error,
            "entry_id": self.entry["id"] if self.entry else None,
        }


class RunManager:
    def __init__(self) -> None:
        self._changed = threading.Condition()
        self._runs: dict[str, Run] = {}
        self._latest: Run | None = None

    def start(self, agent: str, job: Job) -> Run:
        """Start ``job`` in the background. Raises ``Busy`` if a run is already going."""
        with self._changed:
            if self._latest is not None and not self._latest.finished:
                raise Busy("A run is already in progress.")
            run = Run(agent)
            self._runs[run.id] = run
            self._latest = run
        # The job runs with this request's context, so a hosted run keeps the visitor's
        # workspace and API key (both context variables) after the request has returned.
        context = contextvars.copy_context()
        threading.Thread(
            target=context.run, args=(self._work, run, job), daemon=True
        ).start()
        return run

    def _work(self, run: Run, job: Job) -> None:
        def emit(event: dict[str, Any]) -> None:
            with self._changed:
                run.events.append({**event, "seq": len(run.events)})
                self._changed.notify_all()

        try:
            entry = job(emit)
        except JobError as exc:
            self._finish(run, emit, FAILED, error=str(exc))
        except Exception as exc:  # a bug must still end the run cleanly for the browser
            self._finish(run, emit, FAILED, error=f"{type(exc).__name__}: {exc}")
        else:
            self._finish(run, emit, str(entry.get("status") or "complete"), entry=entry)

    def _finish(
        self,
        run: Run,
        emit: Emit,
        status: str,
        entry: dict[str, Any] | None = None,
        error: str | None = None,
    ) -> None:
        with self._changed:
            run.entry, run.error = entry, error
        # The closing event carries the outcome, so a page that only follows the stream
        # needs no second request. Status flips last: readers stop only after seeing it.
        emit({"type": "finished", "status": status, "error": error, "entry": entry})
        with self._changed:
            run.status = status
            self._changed.notify_all()

    def get(self, run_id: str) -> Run | None:
        with self._changed:
            return self._runs.get(run_id)

    def latest(self) -> Run | None:
        with self._changed:
            return self._latest

    def follow(self, run: Run, after: int = 0, keepalive: float = 15.0) -> Iterator[dict | None]:
        """Yield the run's events from position ``after``, waiting for new ones.

        Yields ``None`` when nothing happened for ``keepalive`` seconds, so the
        caller can send a comment and notice a browser that has gone away. Ends
        once the run has finished and every event has been delivered.
        """
        position = max(after, 0)
        while True:
            with self._changed:
                if position >= len(run.events) and not run.finished:
                    self._changed.wait(timeout=keepalive)
                batch = run.events[position:]
                done = run.finished
            if batch:
                yield from batch
                position += len(batch)
            elif done:
                return
            else:
                yield None
