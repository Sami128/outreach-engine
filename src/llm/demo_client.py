"""A stand-in provider that replays a scripted run without calling any API.

Selected with ``llm.provider: demo`` (the web app's ``--demo`` flag sets it). It
emits the same progress lines as a real run, with short pauses, and returns
canned text in the format each agent expects. It exists so the interface can
be developed, demonstrated and tested without spending credit; nothing it
writes is research.
"""

from __future__ import annotations

import os
import re
import time

from .base import OPENING, SEARCHING, LLMRequest, LLMResponse, ProgressCallback, Usage

_NAME = re.compile(r"^- Name: (.+)$", re.M)
_COMPANY = re.compile(r"^- Company: (.+)$", re.M)
_COMPETITOR = re.compile(r"^- \*\*(.+?)\*\*$", re.M)

_THREATS = ("Low", "Medium", "High")


class DemoClient:
    def __init__(self, model: str, on_progress: ProgressCallback | None = None) -> None:
        self.model = model
        self._on_progress = on_progress or (lambda _line: None)
        self._delay = float(os.environ.get("MARKETING_ENGINE_DEMO_DELAY", "0.5"))

    def complete(self, request: LLMRequest) -> LLMResponse:
        if "<lead>" in request.user:
            return self._lead(request)
        return self._brief(request)

    def _step(self, line: str) -> None:
        self._on_progress(line)
        time.sleep(self._delay)

    def _brief(self, request: LLMRequest) -> LLMResponse:
        competitors = _COMPETITOR.findall(request.user) or ["Competitor"]
        for name in competitors:
            self._step(f"{SEARCHING}: {name} news this week")
            self._step(f"{SEARCHING}: {name} blog new post")
            self._step(f"{OPENING}: https://example.com/{name.lower().replace(' ', '-')}")
        sections = []
        for number, name in enumerate(competitors, start=1):
            level = _THREATS[(number - 1) % len(_THREATS)]
            sections.append(
                f"## Competitor {number} - {name}\n"
                "**Recent Activity:**\n"
                f"- Demo data: no real research was done for {name}.\n\n"
                "**Positioning Changes:** None in this demo.\n\n"
                "**Content Themes:** Sample themes.\n\n"
                "**Compared to Us:** Sample comparison.\n\n"
                f"**Threat Level:** {level}. This is sample text from the demo provider."
            )
        text = (
            "# Competitive Brief - Demo\n\n"
            "## Executive Summary\n"
            "This brief was produced by the demo provider. No API call was made and nothing "
            "in it is research. It shows how a finished brief looks in the app.\n\n"
            + "\n\n".join(sections)
            + "\n\n## Opportunities for Us\n- A sample opportunity.\n\n"
            "## Steal-Worthy Ideas\n- A sample idea.\n\n"
            "## Recommended Actions\n1. Run the agent for real to replace this demo.\n\n"
            "---\n_Checked: nothing; this is demo data._"
        )
        searches = 2 * len(competitors)
        usage = Usage(36, 9_000, searches, 40_000, 380_000, len(competitors))
        return LLMResponse(text=text, model=self.model, usage=usage, stop_reason="end_turn")

    def _lead(self, request: LLMRequest) -> LLMResponse:
        name = (_NAME.search(request.user) or ["", "there"])[1].strip()
        company = (_COMPANY.search(request.user) or ["", "your company"])[1].strip()
        first = name.split()[0]
        self._step(f"{SEARCHING}: {company} company news")
        self._step(f"{SEARCHING}: {name} {company} LinkedIn")
        self._step(f"{OPENING}: https://example.com/{company.lower().replace(' ', '-')}")
        verdict = ("Yes", "Partial", "No")[len(name) % 3]
        text = (
            f"**Source:** Demo data\n\n"
            f"**ICP Match:** {verdict} - sample verdict from the demo provider.\n\n"
            "**Research Summary:**\n- Demo data: no real research was done.\n\n"
            f"**Angle:** A sample angle for {company}.\n\n"
            "**Offer Match:** Marketing Strategy Sprint (sample).\n\n"
            "**Draft Email:**\n"
            f"Subject: A quick idea for {company.split()[0]}\n\n"
            "<email>\n"
            f"Hi {first} - this is a sample email from the demo provider, not a real draft.\n\n"
            "It shows where the subject, the body and the word count appear in the app.\n\n"
            "Worth a 15-minute call?\n"
            "</email>"
        )
        usage = Usage(12, 2_400, 2, 7_500, 52_000, 1)
        return LLMResponse(text=text, model=self.model, usage=usage, stop_reason="end_turn")
