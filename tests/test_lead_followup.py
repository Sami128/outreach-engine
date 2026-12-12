"""Tests for the lead follow-up agent. Nothing here touches the real .env, outputs/ or the API."""

import contextlib
import datetime as dt
import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from src import lead_followup as lf
from src import settings as settings_module
from src.leads import Lead
from src.llm import LLMError, LLMResponse, ToolError, Usage
from src.settings import LeadSettings, LLMSettings, Settings

DAY = dt.date(2026, 12, 8)
PRIYA = Lead("Priya Patel", "Acme", "Head of Growth", "Webinar", "Asked about pricing")
SAM = Lead("Sam Lee", "Globex", "CEO", "Referral", "")
BUDGET = LeadSettings(5, 3)


def draft_text(icp="Yes", subject="Quick question about your homepage", words=40):
    body = " ".join(["word"] * words)
    return (
        f"**ICP Match:** {icp} - one sentence on why\n\n"
        "**What I found:**\n- A finding with a [source](https://a.example)\n\n"
        "**Recommended offer:** Marketing Strategy Sprint\n\n"
        f"**Subject:** {subject}\n\n"
        f"**Email:**\n\n<email>\n{body}\n</email>"
    )


def make_response(text=None, **overrides):
    values = {
        "text": text if text is not None else draft_text(),
        "model": "claude-sonnet-5-5",
        "usage": Usage(input_tokens=40, output_tokens=900, web_searches=4, web_fetches=2),
        "stop_reason": "end_turn",
    }
    values.update(overrides)
    return LLMResponse(**values)


class ParseDraftTests(unittest.TestCase):
    def test_reads_the_three_things_the_app_needs(self):
        draft = lf.parse_draft(draft_text(icp="Partial", subject='"Positioning before your raise"'))
        self.assertEqual(draft.icp_match, "Partial")
        self.assertEqual(draft.subject, "Positioning before your raise")
        self.assertEqual(lf.word_count(draft.body), 40)
        self.assertTrue(draft.body_marked)

    def test_plain_labels_work_as_well_as_bold_ones(self):
        plain = "ICP Match: no\nSubject Line: Hello there\n<email>\nHi Sam.\n</email>"
        draft = lf.parse_draft(plain)
        self.assertEqual(draft.icp_match, "No")
        self.assertEqual((draft.subject, draft.body), ("Hello there", "Hi Sam."))

    def test_an_answer_that_is_not_yes_partial_or_no_is_unclear(self):
        self.assertEqual(lf.parse_draft("**ICP Match:** Not sure yet").icp_match, lf.UNCLEAR)
        self.assertEqual(lf.parse_draft("No labels at all.").icp_match, lf.UNCLEAR)

    def test_without_email_tags_the_body_is_what_follows_the_subject(self):
        draft = lf.parse_draft("**ICP Match:** Yes\n**Subject:** Hi\n\nHi Priya, a short note.")
        self.assertEqual(draft.body, "Hi Priya, a short note.")
        self.assertFalse(draft.body_marked)


class AgentFileLayoutTests(unittest.TestCase):
    """The layout asked for by the user's own agent file: a heading per lead, the subject
    on a plain line under a "Draft Email" label, and a closing rule."""

    TEXT = (
        "### Priya Patel - Acme\n"
        "**ICP Match:** Partial - Series A, but already has a marketer\n"
        "**Research Summary:**\n- Raised a round in May ([source](https://a.example))\n"
        "**Angle:** Their homepage lists features, not the result\n"
        "**Offer Match:** Marketing Strategy Sprint\n"
        "**Draft Email:**\n"
        "Subject: Your homepage after the raise\n\n"
        "Hi Priya - I saw the round you closed in May.\n\n"
        "Worth a 15-minute call?\n\n"
        "_Word count: 14_\n\n"
        "---\n"
    )

    def test_the_checks_read_it_without_email_tags(self):
        draft = lf.parse_draft(self.TEXT)
        self.assertEqual(draft.icp_match, "Partial")
        self.assertEqual(draft.subject, "Your homepage after the raise")
        self.assertEqual(
            draft.body, "Hi Priya - I saw the round you closed in May.\n\nWorth a 15-minute call?"
        )
        self.assertFalse(draft.body_marked)

    def test_the_file_has_one_heading_per_lead_and_no_doubled_rule(self):
        result = lf.evaluate(PRIYA, make_response(self.TEXT), BUDGET, DAY)
        body = lf.render_file([result], 1, DAY, "data/leads.csv", "claude-sonnet-5-5")
        self.assertIn("## 1. Priya Patel, Acme (Head of Growth)\n\n**ICP Match:** Partial", body)
        self.assertNotIn("### Priya Patel - Acme", body)
        self.assertNotIn("---\n\n---", body)
        self.assertIn("Worth a 15-minute call?", body)


class CheckDraftTests(unittest.TestCase):
    def problems(self, **kwargs):
        return lf.check_draft(lf.parse_draft(draft_text(**kwargs)))

    def test_a_draft_inside_both_limits_passes(self):
        self.assertEqual(self.problems(words=149, subject="One two three four five six"), [])

    def test_the_body_must_be_under_150_words(self):
        self.assertEqual(
            self.problems(words=150), ["the email body is 150 words (it should be under 150)"]
        )

    def test_the_subject_may_have_at_most_six_words(self):
        self.assertEqual(
            self.problems(subject="One two three four five six seven"),
            ["the subject line is 7 words (the limit is 6)"],
        )

    def test_missing_parts_are_each_reported(self):
        self.assertEqual(
            lf.check_draft(lf.parse_draft("Some text with no structure.")),
            [
                "no ICP Match of Yes, Partial or No was found",
                "no subject line was found",
                "no email body was found",
            ],
        )

    def test_an_unmarked_body_is_checked_but_flagged_as_approximate(self):
        (problem,) = lf.check_draft(lf.parse_draft("**ICP Match:** Yes\n**Subject:** Hi\n\nHello."))
        self.assertIn("not marked with <email> tags", problem)


class BuildRequestTests(unittest.TestCase):
    def test_the_shared_part_is_identical_for_every_lead_and_the_lead_is_in_the_message(self):
        system = "# Agent\n\n# Brand brain\n..."
        first = lf.build_request(system, PRIYA, BUDGET, DAY)
        second = lf.build_request(system, SAM, BUDGET, DAY)
        # Byte-identical system prompts are what lets the second request read it from cache.
        self.assertEqual(first.system, second.system)
        self.assertNotEqual(first.user, second.user)
        self.assertIn("- Name: Priya Patel\n- Company: Acme", first.user)
        self.assertNotIn("Priya", second.user)
        self.assertIn("- Notes: (not provided)", second.user)

    def test_each_lead_gets_its_own_small_budget_and_the_format_note(self):
        request = lf.build_request("sys", PRIYA, BUDGET, DAY)
        budget = "at most 5 web searches for this lead and at most 3 page fetches."
        self.assertIn(budget, request.user)
        self.assertIn("Do not spend a fetch on LinkedIn", request.user)
        self.assertIn("between a line containing only `<email>`", request.user)
        self.assertTrue(request.web_search)
        self.assertTrue(request.web_fetch)

    def test_a_fetch_budget_of_zero_turns_fetch_off_for_leads(self):
        request = lf.build_request("sys", PRIYA, LeadSettings(5, 0), DAY)
        self.assertFalse(request.web_fetch)
        self.assertNotIn("page fetch", request.user)


class RenderFileTests(unittest.TestCase):
    def results(self):
        over = lf.evaluate(SAM, make_response(draft_text(icp="No", words=160)), BUDGET, DAY)
        return [
            lf.evaluate(PRIYA, make_response(draft_text(icp="Partial")), BUDGET, DAY),
            over,
            lf.LeadResult(Lead("Ana Diaz", "Initech", "", "", ""), error="Rate limited."),
        ]

    def test_the_header_counts_leads_and_icp_matches(self):
        body = lf.render_file(self.results(), 3, DAY, "data/leads.csv", "claude-sonnet-5-5")
        self.assertTrue(body.startswith("# Lead Follow-Ups - 2026-12-08\n"))
        self.assertIn("- **Leads processed:** 2 of 3", body)
        self.assertIn("- **ICP Match:** Yes 0 | Partial 1 | No 1", body)
        self.assertIn("- **Failed:** Ana Diaz, Initech", body)
        self.assertIn('- **Drafts to check:** 1 (marked "Check" below)', body)
        self.assertIn("Nothing was sent.", body)

    def test_each_lead_gets_a_section_with_its_draft_and_any_checks(self):
        body = lf.render_file(self.results(), 3, DAY, "data/leads.csv", "claude-sonnet-5-5")
        self.assertIn("## 1. Priya Patel, Acme (Head of Growth)", body)
        self.assertIn("## 2. Sam Lee, Globex (CEO)", body)
        self.assertIn("> **Check:** the email body is 160 words (it should be under 150).", body)
        self.assertIn("## 3. Ana Diaz, Initech\n\n> **Failed:** Rate limited.", body)
        self.assertNotIn("<email>", body)
        self.assertNotIn("</email>", body)
        totals = "2 leads, 80 input / 1,800 output tokens, 8 web searches, 4 page fetches."
        self.assertIn(totals, body)

    def test_an_unclear_icp_match_is_counted_separately(self):
        no_verdict = make_response("**Subject:** Hi\n<email>\nHi.\n</email>")
        unclear = [lf.evaluate(PRIYA, no_verdict, BUDGET, DAY)]
        self.assertEqual(lf.icp_counts(unclear), "Yes 0 | Partial 0 | No 0 | Unclear 1")


class FakeClient:
    """Returns one queued outcome per lead, recording each request."""

    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.requests = []

    def complete(self, request):
        self.requests.append(request)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome


class MainTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "brand-brain").mkdir()
        (root / "agents").mkdir()
        (root / "brand-brain" / "offers.md").write_text("Sprint: $4,500")
        (root / "agents" / lf.AGENT_FILE).write_text("# Lead agent\nDraft a follow-up.")
        self.leads_file = root / "leads.csv"
        self.leads_file.write_text(
            "Name,Company,Role,Source,Notes\n"
            "Priya Patel,Acme,Head of Growth,Webinar,Asked about pricing\n"
            "Sam Lee,Globex,CEO,Referral,\n"
        )
        self.outputs = root / "outputs"
        for name, value in (
            ("BRAND_BRAIN_DIR", root / "brand-brain"),
            ("AGENTS_DIR", root / "agents"),
            ("OUTPUTS_DIR", self.outputs),
            ("LEADS_FILE", root / "no-default-leads.csv"),
        ):
            patcher = mock.patch.object(settings_module, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.settings = Settings(LLMSettings(), ("offers.md",))

    def run_main(self, outcomes, argv=None):
        self.client = FakeClient(outcomes)
        self.factory = mock.Mock(return_value=self.client)
        stdout, stderr = io.StringIO(), io.StringIO()
        replacements = [
            mock.patch.object(lf, "load_settings", lambda: self.settings),
            mock.patch.object(lf, "create_client", self.factory),
            contextlib.redirect_stdout(stdout),
            contextlib.redirect_stderr(stderr),
        ]
        with contextlib.ExitStack() as stack:
            for replacement in replacements:
                stack.enter_context(replacement)
            code = lf.main(argv if argv is not None else ["--leads", str(self.leads_file)])
        return code, stdout.getvalue(), stderr.getvalue()

    def saved(self):
        if not self.outputs.exists():
            return []
        return sorted(p for p in self.outputs.iterdir() if p.name.startswith(lf.OUTPUT_STEM + "-2"))

    def test_leads_are_processed_one_request_at_a_time_and_saved_in_one_file(self):
        outcomes = [make_response(draft_text(icp="Yes")), make_response(draft_text(icp="Partial"))]
        code, out, err = self.run_main(outcomes)
        self.assertEqual((code, err), (lf.EXIT_OK, ""))

        first, second = self.client.requests
        self.assertEqual(first.system, second.system)
        self.assertTrue(first.system.startswith("# Lead agent\nDraft a follow-up."))
        self.assertIn("Sprint: $4,500", first.system)
        self.assertIn("Priya Patel", first.user)
        self.assertNotIn("Priya", second.user)

        (saved,) = self.saved()
        body = saved.read_text()
        self.assertIn("- **Leads processed:** 2 of 2", body)
        self.assertIn("- **ICP Match:** Yes 1 | Partial 1 | No 0", body)
        self.assertIn("Leads processed: 2 of 2", out)
        self.assertIn("ICP Match: Yes 1 | Partial 1 | No 0", out)
        self.assertIn("web searches: 8; page fetches: 4", out)

    def test_the_client_is_built_once_with_the_per_lead_budget(self):
        self.run_main([make_response(), make_response()])
        self.factory.assert_called_once()
        llm = self.factory.call_args.args[0]
        self.assertEqual((llm.web_search_max_uses, llm.web_fetch_max_uses), (5, 3))

    def test_a_lead_with_blank_notes_is_processed_with_a_warning(self):
        code, out, _ = self.run_main([make_response(), make_response()])
        self.assertEqual(code, lf.EXIT_OK)
        self.assertIn("warning: Sam Lee, Globex has no Notes", out)
        self.assertEqual(len(self.client.requests), 2)

    def test_a_draft_over_the_limits_is_saved_with_a_warning(self):
        long_one = draft_text(words=170, subject="One two three four five six seven eight")
        code, out, _ = self.run_main([make_response(long_one), make_response()])
        self.assertEqual(code, lf.EXIT_OK)
        self.assertIn("warning: the email body is 170 words (it should be under 150)", out)
        self.assertIn("warning: the subject line is 8 words (the limit is 6)", out)
        self.assertIn("Drafts to check: 1", out)
        check = "> **Check:** the subject line is 8 words (the limit is 6)."
        self.assertIn(check, self.saved()[0].read_text())

    def test_one_failed_lead_does_not_stop_the_others(self):
        code, out, err = self.run_main([LLMError("Rate limited."), make_response()])
        self.assertEqual(code, lf.EXIT_INCOMPLETE)
        self.assertIn("error: Rate limited.", err)
        body = self.saved()[0].read_text()
        self.assertIn("- **Leads processed:** 1 of 2", body)
        self.assertIn("- **Failed:** Priya Patel, Acme", body)
        self.assertIn("## 2. Sam Lee, Globex (CEO)", body)

    def test_when_every_lead_fails_nothing_is_saved(self):
        code, _, err = self.run_main([LLMError("No credentials."), LLMError("No credentials.")])
        self.assertEqual(code, lf.EXIT_ERROR)
        self.assertIn("No draft was produced", err)
        self.assertEqual(self.saved(), [])

    def test_ctrl_c_keeps_the_drafts_already_finished(self):
        code, _, err = self.run_main([make_response(), KeyboardInterrupt()])
        self.assertEqual(code, lf.EXIT_INTERRUPTED)
        self.assertIn("saving the drafts finished so far", err)
        body = self.saved()[0].read_text()
        self.assertIn("- **Leads processed:** 1 of 2", body)
        self.assertIn("- **Not reached:** 1 (the run was interrupted)", body)

    def test_a_refused_search_is_shown_for_that_lead_and_marks_the_draft(self):
        refused = make_response(tool_errors=(ToolError("web_search", "max_uses_exceeded", 1),))
        code, out, _ = self.run_main([refused, make_response()])
        self.assertEqual(code, lf.EXIT_OK)
        self.assertIn("warning: 1 web search call did not run: max_uses_exceeded", out)

    def test_limit_processes_only_the_first_leads(self):
        argv = ["--leads", str(self.leads_file), "--limit", "1"]
        code, out, _ = self.run_main([make_response()], argv)
        self.assertEqual(code, lf.EXIT_OK)
        self.assertIn("leads: 1 from", out)
        self.assertIn("(first 1 of 2)", out)
        self.assertEqual(len(self.client.requests), 1)

    def test_dry_run_prints_the_prompt_and_never_builds_a_client(self):
        code, out, _ = self.run_main([], ["--leads", str(self.leads_file), "--dry-run"])
        self.assertEqual(code, lf.EXIT_OK)
        self.assertIn("Dry run: no API call was made.", out)
        self.factory.assert_not_called()
        self.assertFalse(self.outputs.exists())

    def test_a_missing_leads_file_is_one_readable_line(self):
        code, _, err = self.run_main([], [])
        self.assertEqual(code, lf.EXIT_ERROR)
        self.assertIn("error: Leads file not found", err)
        self.factory.assert_not_called()

    def test_a_second_run_on_the_same_day_does_not_overwrite_the_first(self):
        self.run_main([make_response(), make_response()])
        self.run_main([make_response(), make_response()])
        self.assertEqual(len(self.saved()), 2)


if __name__ == "__main__":
    unittest.main()
