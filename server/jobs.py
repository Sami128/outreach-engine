"""What each kind of run does, written with the agents' own steps.

The command line calls the same functions in the same order; the only
difference here is that progress goes to the browser as events instead of to
the terminal as text.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
from collections.abc import Callable
from pathlib import Path
from typing import Any

from src import common, context, lead_followup, runlog
from src import competitive_brief as brief
from src import settings as settings_module
from src.leads import load_leads
from src.llm import LLMError, create_client
from src.llm.base import OPENING, PAGE_NOT_OPENED, SEARCH_NOT_RUN, SEARCHING
from src.settings import Settings, display_path, load_settings

from .runs import Emit, Job, JobError

_NO_BRAND_BRAIN = (
    "The brand-brain folder has no usable files, so the result would not be grounded in "
    "anything. Add your files in Settings, then run again."
)


Adjust = Callable[[Settings], Settings]


def current_settings(demo: bool = False, adjust: Adjust | None = None) -> Settings:
    """The settings on disk right now. In demo mode the provider is swapped for the replay one.

    ``adjust`` lets the hosted demo shrink a run paid for with the owner's key.
    """
    settings = load_settings(settings_module.SETTINGS_FILE, settings_module.ENV_FILE)
    if adjust is not None:
        settings = adjust(settings)
    if demo:
        settings = dataclasses.replace(
            settings, llm=dataclasses.replace(settings.llm, provider="demo")
        )
    return settings


def progress_event(line: str) -> dict[str, Any]:
    """Turn one of the client's status lines into a typed event for the browser."""
    kind, _, detail = line.partition(": ")
    if kind == SEARCHING:
        return {"type": "search", "query": detail}
    if kind == OPENING and detail:
        return {"type": "fetch", "url": detail}
    if kind == SEARCH_NOT_RUN:
        return {"type": "tool_error", "tool": "web search", "code": detail}
    if kind == PAGE_NOT_OPENED:
        return {"type": "tool_error", "tool": "web fetch", "code": detail}
    return {"type": "note", "message": line}


def leads_file(name: str | None) -> Path:
    """The leads file called ``name`` inside the data folder; the default file when no name.

    Only a plain ``.csv`` file name is accepted, so a request can never reach
    outside the data folder.
    """
    if not name:
        return settings_module.LEADS_FILE
    if Path(name).name != name or not name.lower().endswith(".csv"):
        raise JobError("Choose a .csv file from the data folder.")
    return settings_module.DATA_DIR / name


def brief_job(
    demo: bool = False,
    use_baseline: bool = True,
    adjust: Adjust | None = None,
    competitor: str | None = None,
) -> Job:
    def job(emit: Emit) -> dict[str, Any]:
        today, started_at = dt.date.today(), runlog.now()
        try:
            settings = current_settings(demo, adjust)
            inputs = brief.build_inputs(
                settings, today, use_baseline=use_baseline, only=competitor
            )
        except (OSError, ValueError) as exc:
            raise JobError(str(exc)) from exc
        if not inputs.brand_brain.documents:
            raise JobError(_NO_BRAND_BRAIN)

        llm = settings.llm
        emit(
            {
                "type": "started",
                "agent": runlog.BRIEF,
                "model": llm.model,
                "competitors": [competitor.name for competitor in inputs.competitors],
                "baseline": inputs.baseline.name if inputs.baseline else None,
                "search_cap": llm.web_search_max_uses,
                "fetch_cap": llm.web_fetch_max_uses,
            }
        )
        try:
            response = brief.research(
                settings, inputs, on_progress=lambda line: emit(progress_event(line))
            )
        except LLMError as exc:
            common.keep_partial_text(exc.partial_text, brief.NOTES_STEM, today)
            raise JobError(str(exc)) from exc

        emit({"type": "saving"})
        run = brief.save(response, settings, today, started_at)
        if run.path is None or run.entry is None:
            # The request is paid for: hand the text to the page rather than lose it.
            emit({"type": "unsaved", "body": run.body})
            raise JobError(f"The brief could not be saved ({run.save_error}).")
        return run.entry

    return job


def leads_job(
    demo: bool = False,
    file_name: str | None = None,
    limit: int | None = None,
    adjust: Adjust | None = None,
) -> Job:
    def job(emit: Emit) -> dict[str, Any]:
        today, started_at = dt.date.today(), runlog.now()
        path = leads_file(file_name)
        try:
            settings = current_settings(demo, adjust)
            brand_brain = context.load_brand_brain(settings.brand_brain_files)
            instructions = context.load_agent_instructions(lead_followup.AGENT_FILE)
            leads = load_leads(path)
        except (OSError, ValueError) as exc:
            raise JobError(str(exc)) from exc
        if not brand_brain.documents:
            raise JobError(_NO_BRAND_BRAIN)
        if limit:
            leads = leads[:limit]

        budget = settings.lead_followup
        system = common.system_prompt(instructions, brand_brain, "draft")
        emit(
            {
                "type": "started",
                "agent": runlog.LEADS,
                "model": settings.llm.model,
                "total": len(leads),
                "leads": [{"name": lead.name, "company": lead.company} for lead in leads],
                "search_cap": budget.web_search_max_uses,
                "fetch_cap": budget.web_fetch_max_uses,
            }
        )
        try:
            client = create_client(
                lead_followup.lead_llm(settings),
                on_progress=lambda line: emit(progress_event(line)),
            )
        except LLMError as exc:
            raise JobError(str(exc)) from exc

        def on_event(event: dict[str, Any]) -> None:
            kind = event["type"]
            if kind == "interrupted":
                emit({"type": "note", "message": "interrupted"})
                return
            lead = event["lead"]
            shown: dict[str, Any] = {
                "type": kind,
                "number": event["number"],
                "name": lead.name,
                "company": lead.company,
            }
            if kind == "lead_started":
                shown["total"] = event["total"]
            elif kind == "lead_failed":
                shown["error"] = event["error"]
            elif kind == "lead_finished":
                shown["lead"] = lead_followup.lead_details(event["result"])
            emit(shown)

        results, interrupted = lead_followup.draft_leads(
            client, system, leads, budget, today, on_event
        )
        emit({"type": "saving"})
        run = lead_followup.save_batch(
            results, len(leads), today, display_path(path), interrupted, started_at
        )
        if run is None:
            errors = "; ".join(sorted({result.error for result in results if result.error}))
            raise JobError(f"No draft was produced, so nothing was saved. {errors}".strip())
        if run.path is None or run.entry is None:
            emit({"type": "unsaved", "body": run.body})
            raise JobError(f"The drafts could not be saved ({run.save_error}).")
        return run.entry

    return job
