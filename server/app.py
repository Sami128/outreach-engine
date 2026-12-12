"""The HTTP surface of the web app. Every route is local, and none of them ever
returns the API key: the page only learns whether one is configured.

With ``hosted`` set, the same app serves the public demo instead: see server/hosted.py
for what changes (shared data, private copies, a daily cap on the owner's key)."""

from __future__ import annotations

import datetime as dt
import json
import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any, Literal

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from src import context, runlog
from src import settings as settings_module
from src.leads import load_leads
from src.runlog import BRIEF
from src.google_link import auth as google_auth
from src.google_link import keychain as google_keychain
from src.google_link.service import DemoGoogleLink, GoogleLink

from . import (
    batches,
    briefs,
    dashboard,
    editing,
    google_actions,
    jobs,
    leadfiles,
    reviewed,
    safefile,
)
from .hosted import Hosted, HostedConfig, HostedGoogleLink, QuotaExhausted, WorkspaceLimit
from .runs import Busy, JobError, RunManager

# Requests must come from the app's own page on this machine. The custom header cannot be
# sent by another website's form or script without a CORS preflight, which this server
# never grants, and the Host check stops a hostile domain that resolves to localhost.
CLIENT_HEADER = "x-marketing-engine"
SESSION_HEADER = "x-session"  # hosted only: which visitor's browser this is
LOCAL_HOSTS = {"127.0.0.1", "localhost", "[::1]"}
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


class StartRun(BaseModel):
    agent: Literal["competitive_brief", "lead_followup"]
    use_baseline: bool = True
    leads_file: str | None = None
    limit: int | None = Field(default=None, ge=1)
    # Hosted demo: which competitor a small run on the owner's key researches.
    competitor: str | None = Field(default=None, max_length=200)


class VisitorKey(BaseModel):
    key: str = Field(max_length=400)


class Upload(BaseModel):
    name: str = Field(max_length=200)
    content: str


class Reviewed(BaseModel):
    reviewed: bool


class Disconnect(BaseModel):
    delete_imports: bool = True


class SheetImport(BaseModel):
    link: str = Field(max_length=500)
    tab: str | None = Field(default=None, max_length=120)


class FileSave(BaseModel):
    text: str
    revision: str = Field(max_length=64)


class CompetitorsSave(BaseModel):
    competitors: list[dict[str, Any]]
    revision: str = Field(max_length=64)


class ModelSave(BaseModel):
    values: dict[str, Any]
    revision: str = Field(max_length=64)


def api_key_status(demo: bool) -> str:
    """``configured`` or ``missing``. The value itself is never read into a response."""
    if demo:
        return "demo"
    names = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")
    return "configured" if any(os.environ.get(name, "").strip() for name in names) else "missing"


def _settings_change(action: Any) -> dict[str, Any]:
    """Run one save or undo from the Settings page and turn its failures into answers."""
    try:
        return action()
    except editing.Invalid as exc:
        raise HTTPException(400, str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except safefile.Stale as exc:
        raise HTTPException(
            409,
            f"{exc} Your text is still here. Save again to replace the newer version, which "
            "will be backed up, or discard your changes to see it.",
        ) from exc
    except safefile.NothingToUndo as exc:
        raise HTTPException(409, str(exc)) from exc
    except (OSError, ValueError) as exc:
        raise HTTPException(500, f"That could not be saved: {exc}") from exc


def create_app(
    *, demo: bool = False, static_dir: Path | None = None, hosted: HostedConfig | None = None
) -> FastAPI:
    app = FastAPI(title="Marketing Engine", docs_url=None, redoc_url=None, openapi_url=None)
    manager = RunManager()
    # Read .env once at startup, so the key's status is right before any settings are loaded.
    # Like the command line, this never overrides a key already set in the shell.
    try:
        load_dotenv(settings_module.ENV_FILE)
    except UnicodeDecodeError:
        pass  # Reported on the page as a settings problem; the secrets file is never echoed.
    hosted_state = Hosted(hosted) if hosted is not None else None
    allowed_hosts = LOCAL_HOSTS | set(hosted.public_hosts) if hosted is not None else LOCAL_HOSTS
    if hosted_state is not None:
        google: Any = HostedGoogleLink()
    else:
        google = DemoGoogleLink() if demo else GoogleLink()
    if demo and hosted is None and settings_module.OUTPUTS_DIR.name != "demo":
        # Demo runs are not research, so they are kept apart from real briefs and drafts.
        # Built from wherever outputs go now, so a test's temporary folder stays the root.
        settings_module.OUTPUTS_DIR = settings_module.OUTPUTS_DIR / "demo"

    @app.middleware("http")
    async def local_only(request: Request, call_next: Any) -> Any:
        host = request.headers.get("host", "").rsplit(":", 1)[0].lower()
        # Hosted: any host unless OE_PUBLIC_HOSTS names the ones to answer on.
        if (hosted is None or hosted.public_hosts) and host not in allowed_hosts:
            return JSONResponse({"detail": "This app only answers on localhost."}, status_code=403)
        is_api = request.url.path.startswith("/api/")
        if is_api and request.method not in SAFE_METHODS:
            if request.headers.get(CLIENT_HEADER) != "1":
                return JSONResponse({"detail": "Request not allowed."}, status_code=403)
        if hosted_state is None:
            return await call_next(request)

        # Hosted: each request runs in its visitor's folder: the shared one, or their
        # private copy, which their first change creates.
        session = hosted_state.session(request.headers.get(SESSION_HEADER))
        request.state.session = session
        root = hosted_state.root_for(session.sid if session else None)
        if is_api and hosted_state.needs_fork(request.method, request.url.path):
            if session is None:
                return JSONResponse(
                    {"detail": "Reload the page, then try again."}, status_code=400
                )
            if root == hosted_state.shared_root:
                try:
                    root = hosted_state.fork(session.sid)
                except WorkspaceLimit as exc:
                    return JSONResponse({"detail": str(exc)}, status_code=503)
        token = settings_module.use_workspace(root)
        try:
            return await call_next(request)
        finally:
            settings_module.reset_workspace(token)

    def session_of(request: Request) -> Any:
        session = getattr(request.state, "session", None)
        if session is None:
            raise HTTPException(400, "Reload the page to start a session, then try again.")
        return session

    def latest_run(request: Request) -> Any:
        if hosted_state is None:
            return manager.latest()
        session = getattr(request.state, "session", None)
        return session.manager.latest() if session else None

    def find_run(run_id: str) -> Any:
        return hosted_state.find_run(run_id) if hosted_state else manager.get(run_id)

    @app.get("/api/status")
    def status(request: Request) -> dict[str, Any]:
        config_error = None
        model = provider = None
        try:
            settings = jobs.current_settings(demo)
            model, provider = settings.llm.model, settings.llm.provider
        except (OSError, ValueError) as exc:
            config_error = str(exc)
        latest = latest_run(request)
        answer: dict[str, Any] = {
            "api_key": api_key_status(demo),
            "model": model,
            "provider": provider,
            "demo": demo,
            "config_error": config_error,
            "run": latest.summary() if latest else None,
        }
        if hosted_state is not None:
            details = hosted_state.status(getattr(request.state, "session", None))
            usable = details["visitor_key"] or details["owner_runs"]["configured"]
            answer["api_key"] = "configured" if usable else "missing"
            answer["hosted"] = details
        return answer

    @app.get("/api/dashboard")
    def dashboard_data() -> dict[str, Any]:
        summary = dashboard.summarize(runlog.load(), dt.date.today())
        try:
            summary["leads_file"] = {
                "name": settings_module.LEADS_FILE.name,
                "count": len(load_leads(settings_module.LEADS_FILE)),
                "error": None,
            }
        except (OSError, ValueError) as exc:
            summary["leads_file"] = {
                "name": settings_module.LEADS_FILE.name,
                "count": 0,
                "error": str(exc),
            }
        return summary

    @app.get("/api/briefs")
    def brief_history() -> dict[str, Any]:
        entries = runlog.load()
        competitors: list[str] = []
        competitors_error = None
        try:
            competitors = [competitor.name for competitor in context.load_competitors()]
        except (OSError, ValueError) as exc:
            competitors_error = str(exc)
        return {
            "briefs": briefs.history(entries),
            "competitors": competitors,
            "competitors_error": competitors_error,
            "typical_cost": dashboard.typical_costs(entries),
        }

    @app.get("/api/briefs/{name}")
    def brief_detail(name: str) -> dict[str, Any]:
        try:
            found = briefs.read(name, runlog.load())
        except (OSError, UnicodeDecodeError) as exc:
            raise HTTPException(500, f"That brief could not be read: {exc}") from exc
        if found is None:
            raise HTTPException(404, "There is no saved brief with that name.")
        return found

    @app.get("/api/leads/files")
    def lead_files() -> dict[str, Any]:
        return {"files": leadfiles.listing()}

    @app.get("/api/leads/files/{name}")
    def lead_file(name: str) -> dict[str, Any]:
        found = leadfiles.preview(name)
        if found is None:
            raise HTTPException(404, "There is no leads file with that name in the data folder.")
        return found

    @app.post("/api/leads/files", status_code=201)
    def upload_leads(body: Upload) -> dict[str, Any]:
        try:
            return leadfiles.save_upload(body.name, body.content)
        except leadfiles.UploadError as exc:
            raise HTTPException(400, str(exc)) from exc
        except OSError as exc:
            raise HTTPException(500, f"The file could not be saved: {exc}") from exc

    @app.get("/api/batches")
    def batch_history() -> dict[str, Any]:
        entries = runlog.load()
        return {
            "batches": batches.history(entries),
            "typical_cost": dashboard.typical_costs(entries),
            "limits": batches.LIMITS,
        }

    @app.get("/api/batches/{name}")
    def batch_detail(name: str) -> dict[str, Any]:
        try:
            found = batches.read(name, runlog.load())
        except (OSError, UnicodeDecodeError) as exc:
            raise HTTPException(500, f"That batch could not be read: {exc}") from exc
        if found is None:
            raise HTTPException(404, "There is no saved batch with that name.")
        return found

    @app.put("/api/batches/{name}/reviewed/{number}")
    def mark_reviewed(name: str, number: int, body: Reviewed) -> dict[str, Any]:
        try:
            found = batches.tickable(name)
            if found is None:
                raise HTTPException(404, "There is no saved batch with that name.")
            key, drafted = found
            if number not in drafted:
                raise HTTPException(400, "That batch has no draft with that number.")
            return {"reviewed": reviewed.mark(key, number, body.reviewed)}
        except (OSError, UnicodeDecodeError) as exc:
            raise HTTPException(500, f"The tick could not be saved: {exc}") from exc

    @app.get("/api/settings")
    def settings_overview() -> dict[str, Any]:
        return editing.overview(runlog.load())

    @app.put("/api/settings/files/{area}/{name}")
    def save_settings_file(area: str, name: str, body: FileSave) -> dict[str, Any]:
        return _settings_change(lambda: editing.save_file(area, name, body.text, body.revision))

    @app.post("/api/settings/files/{area}/{name}/undo")
    def undo_settings_file(area: str, name: str) -> dict[str, Any]:
        return _settings_change(lambda: editing.undo_file(area, name))

    @app.put("/api/settings/competitors")
    def save_competitors(body: CompetitorsSave) -> dict[str, Any]:
        return _settings_change(
            lambda: editing.save_competitors(body.competitors, body.revision)
        )

    @app.post("/api/settings/competitors/undo")
    def undo_competitors() -> dict[str, Any]:
        return _settings_change(editing.undo_competitors)

    @app.put("/api/settings/model")
    def save_model(body: ModelSave) -> dict[str, Any]:
        return _settings_change(lambda: editing.save_model(body.values, body.revision))

    @app.post("/api/settings/model/undo")
    def undo_model() -> dict[str, Any]:
        return _settings_change(editing.undo_model)

    @app.get("/api/google")
    def google_status() -> dict[str, Any]:
        return google.status()

    @app.post("/api/google/connect")
    def google_connect() -> dict[str, Any]:
        try:
            google.connect()
        except google_auth.SignInError as exc:
            raise HTTPException(400, str(exc)) from exc
        return google.status()

    @app.post("/api/google/disconnect")
    def google_disconnect(body: Disconnect) -> dict[str, Any]:
        try:
            confirmed = google.disconnect()
        except google_keychain.KeychainError as exc:
            raise HTTPException(500, str(exc)) from exc
        removed = google_actions.delete_imports(demo) if body.delete_imports else []
        return {"status": google.status(), "confirmed": confirmed, "removed": removed}

    @app.post("/api/google/sheets/import", status_code=201)
    def google_import(body: SheetImport) -> dict[str, Any]:
        if hosted_state is not None:
            raise HTTPException(403, HostedGoogleLink.MESSAGE)
        try:
            return google_actions.import_sheet(google, body.link, body.tab)
        except google_actions.ActionError as exc:
            raise HTTPException(exc.status, str(exc)) from exc
        except (OSError, google_keychain.KeychainError, google_auth.SignInError) as exc:
            raise HTTPException(500, f"The sheet could not be imported: {exc}") from exc

    @app.post("/api/batches/{name}/gmail/{number}")
    def save_gmail_draft(name: str, number: int) -> dict[str, Any]:
        if hosted_state is not None:
            raise HTTPException(403, HostedGoogleLink.MESSAGE)
        try:
            return google_actions.save_draft(google, name, number, runlog.load())
        except google_actions.ActionError as exc:
            raise HTTPException(exc.status, str(exc)) from exc
        except (google_keychain.KeychainError, google_auth.SignInError) as exc:
            raise HTTPException(500, f"The draft could not be saved: {exc}") from exc

    @app.post("/api/runs")
    def start_run(body: StartRun, request: Request) -> dict[str, Any]:
        if hosted_state is not None:
            return start_hosted_run(body, session_of(request))
        if api_key_status(demo) == "missing":
            raise HTTPException(400, "No API key is configured. Add ANTHROPIC_API_KEY to .env.")
        try:
            if body.agent == runlog.BRIEF:
                job = jobs.brief_job(demo, use_baseline=body.use_baseline)
            else:
                jobs.leads_file(body.leads_file)
                job = jobs.leads_job(demo, file_name=body.leads_file, limit=body.limit)
            return manager.start(body.agent, job).summary()
        except Busy as exc:
            raise HTTPException(409, str(exc)) from exc
        except JobError as exc:
            raise HTTPException(400, str(exc)) from exc

    def start_hosted_run(body: StartRun, session: Any) -> dict[str, Any]:
        assert hosted_state is not None
        try:
            if body.agent == BRIEF:
                names = [competitor.name for competitor in context.load_competitors()]
                chosen = body.competitor or (names[0] if names else None)
                if chosen is not None and chosen.casefold() not in {n.casefold() for n in names}:
                    raise JobError(f"No tracked competitor is called {chosen!r}.")

                def build(adjust: Any) -> Any:
                    if adjust is None:  # the visitor's own key: a full brief, as configured
                        return jobs.brief_job(demo, use_baseline=body.use_baseline)
                    # The owner's key: one competitor, and no baseline to send along.
                    return jobs.brief_job(
                        demo, use_baseline=False, adjust=adjust, competitor=chosen
                    )
            else:
                jobs.leads_file(body.leads_file)

                def build(adjust: Any) -> Any:
                    limit = 1 if adjust is not None else body.limit
                    return jobs.leads_job(
                        demo, file_name=body.leads_file, limit=limit, adjust=adjust
                    )

            return hosted_state.start(session, body.agent, build).summary()
        except (OSError, ValueError) as exc:
            raise HTTPException(400, str(exc)) from exc
        except Busy as exc:
            raise HTTPException(409, str(exc)) from exc
        except QuotaExhausted as exc:
            raise HTTPException(429, str(exc)) from exc
        except JobError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.put("/api/session/key")
    def set_visitor_key(body: VisitorKey, request: Request) -> dict[str, Any]:
        if hosted_state is None:
            raise HTTPException(404, "No such endpoint.")
        session = session_of(request)
        try:
            hosted_state.set_key(session, body.key)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return hosted_state.status(session)

    @app.delete("/api/session/key")
    def clear_visitor_key(request: Request) -> dict[str, Any]:
        if hosted_state is None:
            raise HTTPException(404, "No such endpoint.")
        session = session_of(request)
        hosted_state.clear_key(session)
        return hosted_state.status(session)

    @app.post("/api/session/reset")
    def reset_workspace(request: Request) -> dict[str, Any]:
        if hosted_state is None:
            raise HTTPException(404, "No such endpoint.")
        session = session_of(request)
        try:
            hosted_state.reset(session.sid)
        except Busy as exc:
            raise HTTPException(409, str(exc)) from exc
        return hosted_state.status(session)

    @app.get("/api/runs/{run_id}")
    def get_run(run_id: str) -> dict[str, Any]:
        run = find_run(run_id)
        if run is None:
            raise HTTPException(404, "That run is not known to this server session.")
        return {**run.summary(), "entry": run.entry}

    @app.get("/api/runs/{run_id}/events")
    def run_events(run_id: str, after: int = 0) -> StreamingResponse:
        run = find_run(run_id)
        if run is None:
            raise HTTPException(404, "That run is not known to this server session.")

        follow = (hosted_state.follow if hosted_state else manager.follow)

        def stream() -> Iterator[str]:
            for event in follow(run, after):
                if event is None:
                    yield ": waiting\n\n"
                else:
                    yield f"id: {event['seq']}\ndata: {json.dumps(event)}\n\n"

        headers = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
        return StreamingResponse(stream(), media_type="text/event-stream", headers=headers)

    @app.api_route("/api/{rest:path}", methods=["GET", "POST", "PUT", "DELETE", "PATCH"])
    def unknown_api(rest: str) -> None:
        raise HTTPException(404, "No such endpoint.")

    if static_dir is not None and (static_dir / "index.html").is_file():
        app.mount("/assets", StaticFiles(directory=static_dir / "assets"), name="assets")

        # HEAD too, so link checkers and uptime monitors get 200 instead of 405.
        @app.api_route("/{path:path}", methods=["GET", "HEAD"])
        def page(path: str) -> FileResponse:
            # A real file (favicon) is served as itself; any other path is a client-side
            # route, which the single page handles.
            candidate = (static_dir / path).resolve()
            if path and candidate.is_file() and static_dir.resolve() in candidate.parents:
                return FileResponse(candidate)
            return FileResponse(static_dir / "index.html")

    else:

        @app.get("/")
        def not_built() -> dict[str, str]:
            return {"detail": "The interface has not been built yet. Run ./start.sh."}

    return app
