"""Turns the run log into the figures the dashboard shows."""

from __future__ import annotations

import datetime as dt
from typing import Any

from src import runlog

CHART_DAYS = 14


def _finished(entry: dict[str, Any]) -> dt.datetime:
    return dt.datetime.fromisoformat(str(entry["finished_at"]))


def _cost(entry: dict[str, Any]) -> float:
    return float(entry.get("cost") or 0.0)


def brief_card(entry: dict[str, Any]) -> dict[str, Any]:
    """The parts of a brief's log entry that a summary card needs."""
    details = entry.get("details") or {}
    return {
        "id": entry["id"],
        "file": entry.get("file"),
        "finished_at": entry["finished_at"],
        "status": entry.get("status"),
        "cost": entry.get("cost"),
        "model": entry.get("model"),
        "usage": entry.get("usage") or {},
        "executive_summary": details.get("executive_summary") or "",
        "threat_levels": details.get("threat_levels") or [],
        "warnings": details.get("warnings") or [],
        "search_cap": details.get("search_cap"),
        "fetch_cap": details.get("fetch_cap"),
    }


def batch_card(entry: dict[str, Any]) -> dict[str, Any]:
    """The parts of a lead batch's log entry that a summary card needs."""
    details = entry.get("details") or {}
    return {
        "id": entry["id"],
        "file": entry.get("file"),
        "finished_at": entry["finished_at"],
        "status": entry.get("status"),
        "cost": entry.get("cost"),
        "model": entry.get("model"),
        "usage": entry.get("usage") or {},
        "planned": details.get("planned", 0),
        "processed": details.get("processed", 0),
        "icp": details.get("icp") or {},
        "to_check": details.get("to_check", 0),
        "source": details.get("source") or "",
    }


def summarize(entries: list[dict[str, Any]], today: dt.date) -> dict[str, Any]:
    """Costs for this week and month, a daily series, and the latest run of each agent.

    A week starts on Monday. ``entries`` must be newest first, as ``runlog.load`` returns them.
    """
    week_start = today - dt.timedelta(days=today.weekday())
    month_start = today.replace(day=1)
    dated = [(entry, _finished(entry).date()) for entry in entries]

    this_week = [entry for entry, day in dated if day >= week_start]
    this_month = [entry for entry, day in dated if day >= month_start]

    first_day = today - dt.timedelta(days=CHART_DAYS - 1)
    by_day = []
    for offset in range(CHART_DAYS):
        day = first_day + dt.timedelta(days=offset)
        runs = [entry for entry, when in dated if when == day]
        by_day.append(
            {"date": day.isoformat(), "cost": sum(map(_cost, runs)), "runs": len(runs)}
        )

    briefs = [entry for entry in entries if entry["agent"] == runlog.BRIEF]
    batches = [entry for entry in entries if entry["agent"] == runlog.LEADS]
    leads_this_month = sum(
        int((entry.get("details") or {}).get("processed", 0))
        for entry in this_month
        if entry["agent"] == runlog.LEADS
    )
    return {
        "today": today.isoformat(),
        "cost_week": sum(map(_cost, this_week)),
        "cost_month": sum(map(_cost, this_month)),
        "runs_week": len(this_week),
        "runs_month": len(this_month),
        "briefs_month": sum(entry["agent"] == runlog.BRIEF for entry in this_month),
        "leads_month": leads_this_month,
        "by_day": by_day,
        "last_brief": brief_card(briefs[0]) if briefs else None,
        "last_batch": batch_card(batches[0]) if batches else None,
        "typical_cost": typical_costs(entries),
    }


def typical_costs(entries: list[dict[str, Any]]) -> dict[str, float | None]:
    """What a run has cost lately, to show before the user confirms a new one.

    ``entries`` must be newest first, as ``runlog.load`` returns them.
    """
    brief = per_lead = None
    for entry in entries:
        if not entry.get("cost"):
            continue
        if entry["agent"] == runlog.BRIEF and brief is None:
            brief = _cost(entry)
        processed = int((entry.get("details") or {}).get("processed", 0))
        if entry["agent"] == runlog.LEADS and per_lead is None and processed:
            per_lead = _cost(entry) / processed
    return {"brief": brief, "per_lead": per_lead}
