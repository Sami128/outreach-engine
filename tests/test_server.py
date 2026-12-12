"""Tests for the web app's own logic: the run log, the dashboard figures, the run manager,
the HTTP safeguards and the demo provider. No network port is opened and no API is called."""

import datetime as dt
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from server import batches, briefs, dashboard, jobs, leadfiles, reviewed
from server.app import CLIENT_HEADER, api_key_status, create_app
from server.runs import Busy, JobError, RunManager
from src import competitive_brief as brief
from src import lead_followup, report, runlog
from src import settings as settings_module
from src.leads import parse_leads
from src.llm import LLMRequest, Usage
from src.llm.demo_client import DemoClient

TODAY = dt.date(2026, 12, 9)  # a Wednesday


def entry(agent, day, cost, **details):
    finished = dt.datetime.combine(day, dt.time(10, 0)).astimezone()
    return {
        "id": f"{day}-{agent}",
        "agent": agent,
        "finished_at": finished.isoformat(),
        "file": "x.md",
        "status": "complete",
        "cost": cost,
        "details": details,
    }


class RunLogTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name) / "outputs"

    def test_entries_are_recorded_with_cost_and_read_back_newest_first(self):
        usage = Usage(1_000_000, 0, 10)
        first = runlog.record(
            runlog.BRIEF, file="a.md", model="claude-sonnet-5-5", usage=usage,
            status=runlog.COMPLETE, directory=self.dir,
        )
        second = runlog.record(
            runlog.LEADS, file="b.md", model="some-future-model", usage=usage,
            status=runlog.INCOMPLETE, directory=self.dir,
        )
        self.assertAlmostEqual(first["cost"], 2.10)
        self.assertIsNone(second["cost"])
        loaded = runlog.load(self.dir)
        self.assertEqual({e["file"] for e in loaded}, {"a.md", "b.md"})
        self.assertGreaterEqual(loaded[0]["finished_at"], loaded[1]["finished_at"])

    def test_a_damaged_line_is_skipped_and_a_missing_log_is_empty(self):
        self.assertEqual(runlog.load(self.dir), [])
        runlog.append(entry(runlog.BRIEF, TODAY, 1.0), self.dir)
        with runlog.log_path(self.dir).open("a") as handle:
            handle.write("{not json\n\n[1, 2]\n")
        self.assertEqual(len(runlog.load(self.dir)), 1)

    def test_a_log_that_cannot_be_written_does_not_fail_the_run(self):
        blocker = Path(self.dir.parent) / "blocked"
        blocker.write_text("a file where the folder should be")
        result = runlog.record(
            runlog.BRIEF, file="a.md", model="claude-sonnet-5-5", usage=Usage(),
            status=runlog.COMPLETE, directory=blocker,
        )
        self.assertEqual(result["file"], "a.md")


class DashboardTests(unittest.TestCase):
    def entries(self):
        monday = TODAY - dt.timedelta(days=2)
        return [
            entry(runlog.LEADS, TODAY, 0.50, processed=5, planned=5, icp={"Partial": 5}),
            entry(runlog.BRIEF, monday, 0.40, executive_summary="Latest.", threat_levels=[]),
            entry(runlog.BRIEF, monday - dt.timedelta(days=1), 1.60),  # Sunday: last week
            entry(runlog.LEADS, dt.date(2026, 11, 30), 9.00, processed=3),  # last month
        ]

    def test_costs_are_split_by_calendar_week_and_month(self):
        board = dashboard.summarize(self.entries(), TODAY)
        self.assertAlmostEqual(board["cost_week"], 0.90)
        self.assertAlmostEqual(board["cost_month"], 2.50)
        self.assertEqual((board["runs_week"], board["runs_month"]), (2, 3))
        self.assertEqual((board["briefs_month"], board["leads_month"]), (2, 5))

    def test_the_daily_series_covers_two_weeks_ending_today(self):
        days = dashboard.summarize(self.entries(), TODAY)["by_day"]
        self.assertEqual(len(days), 14)
        self.assertEqual(days[-1], {"date": "2026-12-09", "cost": 0.50, "runs": 1})
        self.assertEqual(days[0]["date"], "2026-11-26")

    def test_the_latest_run_of_each_agent_and_what_a_run_usually_costs(self):
        board = dashboard.summarize(self.entries(), TODAY)
        self.assertEqual(board["last_brief"]["executive_summary"], "Latest.")
        self.assertEqual(board["last_batch"]["processed"], 5)
        self.assertAlmostEqual(board["typical_cost"]["brief"], 0.40)
        self.assertAlmostEqual(board["typical_cost"]["per_lead"], 0.10)

    def test_an_empty_log_gives_zeros_and_no_cards(self):
        board = dashboard.summarize([], TODAY)
        self.assertEqual((board["cost_week"], board["cost_month"]), (0, 0))
        self.assertIsNone(board["last_brief"])
        self.assertEqual(board["typical_cost"], {"brief": None, "per_lead": None})


SAVED_BRIEF = """# Competitive Brief - Week of December 8, 2026

Opening line.

## Executive Summary
Quiet week.

## Competitor 1 - Animalz
**Recent Activity:**
- Nothing new.

**Threat Level:** Low. A different job.

## Recommended Actions
1. Keep going.

---
_Checked: the Animalz blog._

---

**Incomplete: the model stopped early (max_tokens).**

*Generated 2026-12-08 by Marketing Engine with claude-sonnet-5-5. 1 input / 2 output tokens.*
"""


class SavedBriefTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        patcher = mock.patch.object(settings_module, "OUTPUTS_DIR", self.dir)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_saved_reports_are_listed_newest_first_by_date_then_version(self):
        names = (
            "competitive-brief-2026-12-01.md",
            "competitive-brief-2026-12-08-v2.md",
            "competitive-brief-2026-12-08-v10.md",
            "competitive-brief-notes-2026-12-08.md",
            "competitive-brief-2026-13-45.md",
            "lead-followups-2026-12-08.md",
        )
        for name in names:
            (self.dir / name).write_text("x")
        found = report.saved_reports(brief.OUTPUT_STEM)
        self.assertEqual([(path.name, version) for path, _, version in found], [
            ("competitive-brief-2026-12-08-v10.md", 10),
            ("competitive-brief-2026-12-08-v2.md", 2),
            ("competitive-brief-2026-12-01.md", 1),
        ])
        self.assertEqual(report.latest_report(brief.OUTPUT_STEM)[0].name, found[0][0].name)
        self.assertEqual(report.saved_reports("no-such-report"), [])

    def test_a_brief_is_split_into_its_parts_without_losing_any(self):
        parts = briefs.parse(SAVED_BRIEF)
        self.assertEqual(parts["title"], "Competitive Brief - Week of December 8, 2026")
        self.assertEqual(parts["intro"], "Opening line.")
        shape = [(s["kind"], s["title"], s["threat"]) for s in parts["sections"]]
        self.assertEqual(shape, [
            ("summary", "Executive Summary", None),
            ("competitor", "Animalz", {"level": "Low", "reason": "A different job."}),
            ("section", "Recommended Actions", None),
        ])
        self.assertIn("**Threat Level:** Low.", parts["sections"][1]["body"])
        self.assertEqual(parts["sections"][2]["body"], "1. Keep going.")
        self.assertEqual(parts["checked"], "_Checked: the Animalz blog._")
        self.assertTrue(parts["footer"].startswith("**Incomplete:"))
        self.assertTrue(parts["footer"].endswith("output tokens.*"))

    def test_a_brief_with_an_unexpected_shape_is_shown_whole(self):
        parts = briefs.parse("# One\n\nText.\n\n## A\nBody.\n\n# Two\n\nMore.\n\n## B\nEnd.")
        self.assertEqual((parts["title"], parts["sections"]), ("One", []))
        for kept in ("Text.", "## A", "# Two", "More.", "## B", "End."):
            self.assertIn(kept, parts["intro"])
        plain = briefs.parse("No headings at all.\n\n---\nNot the notes.")
        self.assertEqual(plain["intro"], "No headings at all.\n\n---\nNot the notes.")
        self.assertEqual((plain["title"], plain["checked"], plain["footer"]), ("", "", ""))

    def test_history_joins_the_run_log_and_still_lists_a_brief_it_does_not_know(self):
        (self.dir / "competitive-brief-2026-12-08.md").write_text(SAVED_BRIEF)
        later = "competitive-brief-2026-12-09.md"
        (self.dir / later).write_text("# Later\n\n## Summary\nFine.")
        logged = entry(runlog.BRIEF, TODAY, 0.44, threat_levels=[], executive_summary="Logged.")
        logged["file"] = later
        other = {**entry(runlog.LEADS, TODAY, 9.0), "file": "competitive-brief-2026-12-08.md"}
        newest, older = briefs.history([logged, other])
        self.assertEqual((newest["file"], newest["logged"]), (later, True))
        self.assertEqual(newest["cost"], 0.44)
        self.assertEqual(newest["executive_summary"], "Logged.")
        self.assertEqual((older["logged"], older["cost"]), (False, None))
        self.assertIsNone(older["finished_at"])
        self.assertEqual(older["status"], runlog.INCOMPLETE)
        self.assertEqual(older["warnings"], ["Incomplete: the model stopped early (max_tokens)."])
        self.assertEqual(older["threat_levels"][0]["competitor"], "Animalz")
        self.assertEqual(older["executive_summary"], "Quiet week.")

    def test_only_a_saved_brief_can_be_read_by_name(self):
        (self.dir / "competitive-brief-2026-12-08.md").write_text(SAVED_BRIEF)
        (self.dir / "runs.jsonl").write_text("{}")
        (self.dir / "competitive-brief-notes-2026-12-08.md").write_text("notes")
        found = briefs.read("competitive-brief-2026-12-08.md", [])
        self.assertEqual((found["date"], found["version"]), ("2026-12-08", 1))
        self.assertEqual(found["markdown"], SAVED_BRIEF)
        refused = ("runs.jsonl", "competitive-brief-notes-2026-12-08.md", "../.env", "", "x.md")
        for name in refused:
            with self.subTest(name=name):
                self.assertIsNone(briefs.read(name, []))


LEAD_TEXT = """ICP Match: Partial. He runs growth, so there is a marketing lead already.

**Source:** LinkedIn DM. He messaged first.

**Research Summary:**
- **Nothing found publicly.** The name matches many firms.
- Companies that came up:
  - [One](https://one.example)

**Angle:** He asked about the homepage.

**Offer Match:** Offer 1, the Sprint.

**Draft Email:**
Subject: Your homepage question

Hi Marcus - thanks for your message.

Want me to send over what I'd focus on?

_Word count: 16_

**Before sending:** Confirm which Fieldstone he works for."""

SAVED_BATCH = f"""# Lead Follow-Ups - 2026-12-08

- **Leads processed:** 1 of 3
- **ICP Match:** Yes 0 | Partial 1 | No 0
- **Failed:** Lena Fischer, Coastline HR
- **Not reached:** 1 (the run was interrupted)
- **Leads file:** data/leads.csv
- **Status:** drafts for review. Nothing was sent.

---

## 1. Marcus Webb, Fieldstone (Head of Growth)

{LEAD_TEXT}

## A heading the model wrote

More of the same lead.

> **Check:** the subject line is 9 words (the limit is 6).

---

## 2. Lena Fischer, Coastline HR

> **Failed:** The API refused the request.

---

*Generated 2026-12-08 by Marketing Engine with claude-sonnet-5-5. 1 lead. Drafts only.*
"""


class LeadDraftTests(unittest.TestCase):
    def test_a_leads_text_is_split_into_its_labelled_parts(self):
        parts = lead_followup.draft_parts(LEAD_TEXT)
        self.assertEqual(parts["source"], "LinkedIn DM. He messaged first.")
        self.assertTrue(parts["icp_reason"].startswith("He runs growth"))
        self.assertIn("[One](https://one.example)", parts["research"])
        self.assertEqual(parts["angle"], "He asked about the homepage.")
        self.assertEqual(parts["offer"], "Offer 1, the Sprint.")
        self.assertTrue(parts["email"].startswith("Hi Marcus"))
        self.assertTrue(parts["email"].endswith("what I'd focus on?"))
        note = {"label": "Before sending", "text": "Confirm which Fieldstone he works for."}
        self.assertEqual(parts["notes"], [note])

    def test_an_indented_line_is_never_taken_for_a_label(self):
        text = "**Research Summary:**\n- A finding\n  Source: https://a.example\n\n**Angle:** Hi."
        parts = lead_followup.draft_parts(text)
        self.assertIn("Source: https://a.example", parts["research"])
        self.assertEqual((parts["source"], parts["angle"]), ("", "Hi."))

    def test_a_subject_line_written_inside_the_email_tags_is_not_part_of_the_body(self):
        text = "ICP Match: Yes\n<email>\nSubject: Quick idea\n\nHi Ann, a thought.\n</email>"
        draft = lead_followup.parse_draft(text)
        self.assertEqual((draft.subject, draft.body), ("Quick idea", "Hi Ann, a thought."))
        self.assertTrue(draft.body_marked)

    def test_text_without_labels_is_kept_as_a_note_not_dropped(self):
        parts = lead_followup.draft_parts("Just a paragraph.\n\nSubject: Hello\n\nHi there.")
        self.assertEqual(parts["notes"], [{"label": "", "text": "Just a paragraph."}])
        self.assertEqual((parts["email"], parts["source"]), ("Hi there.", ""))


class SavedBatchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        patcher = mock.patch.object(settings_module, "OUTPUTS_DIR", self.dir)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.name = "lead-followups-2026-12-08.md"
        (self.dir / self.name).write_text(SAVED_BATCH)

    def test_a_batch_file_alone_gives_one_card_per_lead(self):
        parsed = batches.parse(SAVED_BATCH)
        first, second = parsed["leads"]
        who = (first["name"], first["company"], first["role"])
        self.assertEqual(who, ("Marcus Webb", "Fieldstone", "Head of Growth"))
        self.assertEqual((first["status"], first["icp"]), ("ok", "Partial"))
        self.assertEqual((first["subject"], first["subject_words"]), ("Your homepage question", 3))
        self.assertEqual(first["word_count"], 16)
        self.assertEqual(first["checks"], ["the subject line is 9 words (the limit is 6)"])
        self.assertIn("## A heading the model wrote", first["text"])
        self.assertNotIn("Check:", first["text"])
        failed = (second["name"], second["company"], second["status"], second["error"])
        expected = ("Lena Fischer", "Coastline HR", "failed", "The API refused the request.")
        self.assertEqual(failed, expected)
        self.assertEqual(parsed["facts"]["Leads file"], "data/leads.csv")

    def test_the_log_supplies_the_exact_email_only_when_the_model_marked_it(self):
        lead = {"name": "Marcus Webb", "company": "Fieldstone", "role": "Head", "status": "ok",
                "icp": "Partial", "subject": "Your homepage question", "cost": 0.1}
        email = "Hi Marcus - thanks for your message.\n\nWant me to send over what I'd focus on?"
        unmarked = {**lead, "body": email + "\n\n\n**Before sending:** Confirm which."}
        failed = {"name": "Lena Fischer", "status": "failed", "error": "x"}
        for logged in ({**lead, "body": email}, unmarked):
            card = batches.parse(SAVED_BATCH, {"details": {"leads": [logged, failed]}})["leads"][0]
            self.assertEqual((card["body"], card["word_count"], card["cost"]), (email, 16, 0.1))
            self.assertEqual([note["label"] for note in card["notes"]], ["Before sending"])
        # A log that disagrees with the file about how many leads there are is ignored.
        card = batches.parse(SAVED_BATCH, {"details": {"leads": [unmarked]}})["leads"][0]
        self.assertEqual((card["word_count"], card["cost"]), (16, None))

    def test_a_line_inside_a_marked_email_that_looks_like_a_label_stays_in_the_email(self):
        email = "Hi Ann,\n\nBody here.\n\n**P.S.:** one more thing.\n\nSam"
        opening = "ICP Match: Yes\n\n**Angle:** A hook.\n\nSubject: Hello"
        text = f"{opening}\n\n{email}\n\nA closing remark."
        saved = f"# Lead Follow-Ups - 2026-12-08\n\n---\n\n## 1. Ann Lee, Acme\n\n{text}\n"
        logged = {"name": "Ann Lee", "company": "Acme", "role": "", "status": "ok", "icp": "Yes",
                  "subject": "Hello", "body": email, "problems": []}
        card = batches.parse(saved, {"details": {"leads": [logged]}})["leads"][0]
        self.assertEqual((card["body"], card["word_count"], card["angle"]), (email, 9, "A hook."))
        self.assertEqual(card["notes"], [{"label": "", "text": "A closing remark."}])
        # The same text with no log: the labels are all there is to go by.
        cut = batches.parse(saved)["leads"][0]
        self.assertEqual(cut["body"], "Hi Ann,\n\nBody here.")
        # A logged body the app itself flagged as unmarked is not trusted as exact.
        flagged = {**logged, "problems": ["the email was not marked with <email> tags, so"]}
        card = batches.parse(saved, {"details": {"leads": [flagged]}})["leads"][0]
        self.assertEqual(card["body"], "Hi Ann,\n\nBody here.")

    def test_history_counts_come_from_the_file_when_the_log_does_not_know_the_batch(self):
        key, drafted = batches.tickable(self.name)
        self.assertEqual(drafted, {1})
        reviewed.mark(key, 1, True)
        reviewed.mark(key, 2, True)  # a failed lead: not a draft, so it is not counted
        (item,) = batches.history([])
        self.assertEqual((item["planned"], item["processed"]), (3, 1))
        self.assertEqual((item["status"], item["logged"]), (runlog.INCOMPLETE, False))
        self.assertEqual(item["icp"], {"Yes": 0, "Partial": 1, "No": 0, "Unclear": 0})
        self.assertEqual((item["to_check"], item["reviewed_count"]), (1, 1))
        self.assertEqual(batches.read(self.name, [])["reviewed"], [1])
        self.assertIsNone(batches.read("competitive-brief-2026-12-08.md", []))
        self.assertIsNone(batches.tickable("nope.md"))

    def test_a_new_batch_that_reuses_a_deleted_batchs_name_does_not_inherit_its_ticks(self):
        key, _ = batches.tickable(self.name)
        reviewed.mark(key, 1, True)
        (self.dir / self.name).write_text(SAVED_BATCH.replace("Marcus Webb", "Someone Else"))
        self.assertEqual(batches.read(self.name, [])["reviewed"], [])
        self.assertEqual(batches.history([])[0]["reviewed_count"], 0)

    def test_reviewed_ticks_are_kept_per_batch_and_survive_a_damaged_file(self):
        self.assertEqual(reviewed.mark("a.md", 2, True), [2])
        self.assertEqual(reviewed.mark("a.md", 1, True), [1, 2])
        self.assertEqual(reviewed.mark("b.md", 5, True), [5])
        self.assertEqual(reviewed.mark("a.md", 2, False), [1])
        self.assertEqual(reviewed.load(), {"a.md": [1], "b.md": [5]})
        self.assertEqual(reviewed.mark("b.md", 5, False), [])
        self.assertEqual(reviewed.load(), {"a.md": [1]})
        (self.dir / reviewed.FILE_NAME).write_text("{not json")
        self.assertEqual(reviewed.load(), {})
        self.assertEqual(reviewed.mark("a.md", 3, True), [3])


class LeadFileTests(unittest.TestCase):
    CSV = "Name,Company,Role,Source,Notes\nAda Lovelace,Engines,CTO,Meetup,\nBo Li,Acme,CEO,DM,Hi\n"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name) / "data"
        patches = (
            mock.patch.object(settings_module, "DATA_DIR", self.dir),
            mock.patch.object(settings_module, "LEADS_FILE", self.dir / "leads.csv"),
        )
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_an_upload_is_checked_then_saved_without_replacing_a_file(self):
        self.assertEqual(leadfiles.listing(), [])
        first = leadfiles.save_upload("C:\\Users\\me\\leads.csv", self.CSV)
        second = leadfiles.save_upload("leads.csv", self.CSV.replace("Bo Li", "Cy Wu"))
        self.assertEqual((first["name"], second["name"]), ("leads.csv", "leads-2.csv"))
        self.assertEqual((first["count"], first["blank_notes"], first["default"]), (2, 1, True))
        self.assertIn("Bo Li", (self.dir / "leads.csv").read_text())
        self.assertEqual([item["name"] for item in leadfiles.listing()][0], "leads.csv")
        shown = leadfiles.preview("leads-2.csv")
        self.assertEqual([lead["name"] for lead in shown["leads"]], ["Ada Lovelace", "Cy Wu"])
        self.assertEqual(shown["leads"][0]["notes"], "")

    def test_a_bad_upload_is_refused_and_nothing_is_written(self):
        too_big = self.CSV + "x" * leadfiles.MAX_UPLOAD_CHARS
        bad = (("notes.txt", self.CSV), ("leads.csv", "Name,Company\nA,B\n"),
               ("leads.csv", "Name,Company,Role,Source,Notes\n"), ("leads.csv", too_big))
        for name, content in bad:
            with self.subTest(name=name, size=len(content)), self.assertRaises(ValueError):
                leadfiles.save_upload(name, content)
        self.assertFalse(self.dir.exists())

    def test_upload_names_are_made_plain_and_only_listed_files_can_be_previewed(self):
        plain = leadfiles.safe_name("../../etc/Q4 leads (final).CSV")
        self.assertEqual(plain, "Q4 leads (final).csv")
        self.assertEqual(leadfiles.safe_name("..csv"), "leads.csv")
        self.assertEqual(leadfiles.safe_name("a/b\\c<>|:.csv"), "c.csv")
        leadfiles.save_upload("leads.csv", self.CSV)
        (self.dir / "secret.txt").write_text("no")
        for name in ("secret.txt", "../.env", "missing.csv", ""):
            with self.subTest(name=name):
                self.assertIsNone(leadfiles.preview(name))

    def test_csv_text_is_parsed_with_or_without_a_byte_order_mark(self):
        for ending in ("\r\n", "\r", "\n"):  # Windows, Excel for Mac, everything else
            with self.subTest(ending=ending):
                leads = parse_leads("\ufeff" + self.CSV.replace("\n", ending), "upload.csv")
                self.assertEqual([lead.name for lead in leads], ["Ada Lovelace", "Bo Li"])
                self.assertEqual(leads[1].notes, "Hi")
        with self.assertRaisesRegex(ValueError, "upload.csv"):
            parse_leads("Name,Company,Role,Source,Notes\n,Acme,,,\n", "upload.csv")


class JobHelperTests(unittest.TestCase):
    def test_status_lines_become_typed_events(self):
        refused = {"type": "tool_error", "tool": "web search", "code": "max_uses_exceeded"}
        blocked = {"type": "tool_error", "tool": "web fetch", "code": "url_not_allowed"}
        cases = {
            "searching: animalz news": {"type": "search", "query": "animalz news"},
            "opening: https://a.example": {"type": "fetch", "url": "https://a.example"},
            "search not run: max_uses_exceeded": refused,
            "page not opened: url_not_allowed": blocked,
            "research loop paused": {"type": "note", "message": "research loop paused"},
        }
        for line, expected in cases.items():
            with self.subTest(line=line):
                self.assertEqual(jobs.progress_event(line), expected)

    def test_a_leads_file_can_only_be_a_csv_inside_the_data_folder(self):
        self.assertEqual(jobs.leads_file(None), settings_module.LEADS_FILE)
        self.assertEqual(jobs.leads_file("batch.csv"), settings_module.DATA_DIR / "batch.csv")
        for name in ("../.env", "/etc/passwd", "sub/leads.csv", "leads.txt", ".env"):
            with self.subTest(name=name), self.assertRaises(JobError):
                jobs.leads_file(name)

    def test_the_key_status_never_carries_the_key(self):
        with mock.patch.dict("os.environ", {"ANTHROPIC_API_KEY": "sk-ant-secret"}, clear=True):
            self.assertEqual(api_key_status(False), "configured")
        with mock.patch.dict("os.environ", {"ANTHROPIC_API_KEY": "   "}, clear=True):
            self.assertEqual(api_key_status(False), "missing")
        self.assertEqual(api_key_status(True), "demo")


class HttpGuardTests(unittest.TestCase):
    """The safeguards on the HTTP surface, checked in-process. No run is ever started."""

    SECRET = "sk-ant-test-not-a-real-key"

    def client(self, key):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patches = (
            mock.patch.object(settings_module, "OUTPUTS_DIR", Path(tmp.name) / "outputs"),
            mock.patch.object(settings_module, "ENV_FILE", Path(tmp.name) / ".env"),
            mock.patch.dict("os.environ", {"ANTHROPIC_API_KEY": key, "ANTHROPIC_AUTH_TOKEN": ""}),
        )
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)
        return TestClient(create_app(), base_url="http://127.0.0.1:8000")

    def test_status_says_a_key_is_configured_without_revealing_it(self):
        response = self.client(self.SECRET).get("/api/status")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["api_key"], "configured")
        self.assertNotIn(self.SECRET, response.text)

    def test_a_change_without_the_apps_header_is_refused(self):
        response = self.client(self.SECRET).post("/api/runs", json={"agent": "competitive_brief"})
        self.assertEqual(response.status_code, 403)

    def test_a_request_addressed_to_another_host_is_refused(self):
        response = self.client(self.SECRET).get("/api/status", headers={"host": "evil.example"})
        self.assertEqual(response.status_code, 403)

    def test_no_run_starts_without_a_key_or_with_a_file_outside_the_data_folder(self):
        ours = {CLIENT_HEADER: "1"}
        body = {"agent": "competitive_brief"}
        response = self.client("").post("/api/runs", json=body, headers=ours)
        self.assertEqual(response.status_code, 400)
        self.assertIn("No API key", response.json()["detail"])
        body = {"agent": "lead_followup", "leads_file": "../.env"}
        response = self.client(self.SECRET).post("/api/runs", json=body, headers=ours)
        self.assertEqual(response.status_code, 400)

    def test_lead_uploads_and_reviewed_ticks_go_through_the_same_safeguards(self):
        client = self.client(self.SECRET)
        outputs = settings_module.OUTPUTS_DIR
        outputs.mkdir(parents=True)
        (outputs / "lead-followups-2026-12-08.md").write_text(SAVED_BATCH)
        ours = {CLIENT_HEADER: "1"}
        csv_text = "Name,Company,Role,Source,Notes\nAda,Engines,CTO,Meetup,\n"
        data = mock.patch.object(settings_module, "DATA_DIR", outputs.parent / "data")
        data.start()
        self.addCleanup(data.stop)

        upload = {"name": "new.csv", "content": csv_text}
        self.assertEqual(client.post("/api/leads/files", json=upload).status_code, 403)
        saved = client.post("/api/leads/files", json=upload, headers=ours)
        self.assertEqual(saved.status_code, 201)
        wrong = {"name": "new.csv", "content": "not,a,leads,file\n"}
        refused = client.post("/api/leads/files", json=wrong, headers=ours)
        self.assertEqual(refused.status_code, 400)
        self.assertIn("needs the columns", refused.json()["detail"])
        self.assertEqual(client.get("/api/leads/files/new.csv").json()["blank_notes"], 1)
        self.assertEqual(client.get("/api/leads/files/nope.csv").status_code, 404)

        tick = "/api/batches/lead-followups-2026-12-08.md/reviewed"
        self.assertEqual(client.put(f"{tick}/1", json={"reviewed": True}).status_code, 403)
        done = client.put(f"{tick}/1", json={"reviewed": True}, headers=ours)
        self.assertEqual(done.json(), {"reviewed": [1]})
        for path, status in ((f"{tick}/2", 400), (f"{tick}/9", 400),
                             ("/api/batches/nope.md/reviewed/1", 404)):
            with self.subTest(path=path):
                response = client.put(path, json={"reviewed": True}, headers=ours)
                self.assertEqual(response.status_code, status)
        listed = client.get("/api/batches").json()
        self.assertEqual(listed["batches"][0]["reviewed_count"], 1)
        self.assertEqual(listed["limits"], {"subject_words": 6, "body_words": 150})
        shown = client.get("/api/batches/lead-followups-2026-12-08.md").json()
        self.assertEqual((shown["reviewed"], len(shown["leads"])), ([1], 2))

    def test_the_brief_pages_data_is_served_and_an_unknown_brief_is_not_found(self):
        client = self.client(self.SECRET)
        outputs = settings_module.OUTPUTS_DIR
        outputs.mkdir(parents=True)
        (outputs / "competitive-brief-2026-12-08.md").write_text(SAVED_BRIEF)
        (outputs / "runs.jsonl").write_text("")
        listed = client.get("/api/briefs").json()
        files = [item["file"] for item in listed["briefs"]]
        self.assertEqual(files, ["competitive-brief-2026-12-08.md"])
        self.assertEqual(listed["typical_cost"], {"brief": None, "per_lead": None})
        shown = client.get("/api/briefs/competitive-brief-2026-12-08.md")
        self.assertEqual(shown.json()["sections"][1]["threat"]["level"], "Low")
        for name in ("runs.jsonl", "nope.md", "..%2F.env"):
            with self.subTest(name=name):
                self.assertEqual(client.get(f"/api/briefs/{name}").status_code, 404)


class RunManagerTests(unittest.TestCase):
    def events(self, manager, run):
        return [event for event in manager.follow(run, keepalive=0.2) if event is not None]

    def test_a_run_streams_its_events_in_order_and_ends_with_the_outcome(self):
        def job(emit):
            emit({"type": "started"})
            emit({"type": "search", "query": "a"})
            return {"id": "e1", "status": "complete"}

        manager = RunManager()
        run = manager.start("competitive_brief", job)
        events = self.events(manager, run)
        self.assertEqual([e["type"] for e in events], ["started", "search", "finished"])
        self.assertEqual([e["seq"] for e in events], [0, 1, 2])
        self.assertEqual(events[-1]["entry"], {"id": "e1", "status": "complete"})
        self.assertEqual(run.status, "complete")
        self.assertEqual([e["type"] for e in manager.follow(run, after=2)], ["finished"])

    def test_only_one_run_at_a_time(self):
        release = threading.Event()
        manager = RunManager()
        first = manager.start(
            "competitive_brief", lambda emit: release.wait(5) and {"status": "complete"}
        )
        with self.assertRaises(Busy):
            manager.start("lead_followup", lambda emit: {})
        release.set()
        self.events(manager, first)
        manager.start("lead_followup", lambda emit: {"status": "complete"})

    def test_a_failed_job_ends_the_run_with_a_readable_error(self):
        def known(emit):
            raise JobError("No API key is configured.")

        def bug(emit):
            raise KeyError("oops")

        manager = RunManager()
        run = manager.start("competitive_brief", known)
        last = self.events(manager, run)[-1]
        self.assertEqual((last["status"], last["error"]), ("failed", "No API key is configured."))
        run = manager.start("competitive_brief", bug)
        self.assertEqual(self.events(manager, run)[-1]["error"], "KeyError: 'oops'")


class DemoProviderTests(unittest.TestCase):
    """The replay provider must produce text both agents can read, or the demo is useless."""

    def setUp(self):
        patcher = mock.patch.dict("os.environ", {"MARKETING_ENGINE_DEMO_DELAY": "0"})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_demo_brief_has_a_summary_and_a_threat_level_per_competitor(self):
        lines = []
        user = "- **Animalz**\n  - Website: x\n- **Siege Media**\n  - Website: y"
        response = DemoClient("claude-sonnet-5-5", lines.append).complete(LLMRequest("s", user))
        levels = brief.threat_levels(response.text)
        self.assertEqual([t["competitor"] for t in levels], ["Animalz", "Siege Media"])
        self.assertEqual([t["level"] for t in levels], ["Low", "Medium"])
        self.assertIn("demo provider", brief.brief_details(response, 20, 10)["executive_summary"])
        self.assertEqual(sum(line.startswith("searching: ") for line in lines), 4)

    def test_a_demo_draft_passes_the_apps_own_checks(self):
        user = "<lead>\n- Name: Priya Raman\n- Company: Northlight Ops\n</lead>"
        response = DemoClient("claude-sonnet-5-5").complete(LLMRequest("s", user))
        draft = lead_followup.parse_draft(response.text)
        self.assertIn(draft.icp_match, lead_followup.ICP_VALUES)
        self.assertTrue(draft.body.startswith("Hi Priya"))
        self.assertEqual(lead_followup.check_draft(draft), [])


if __name__ == "__main__":
    unittest.main()
