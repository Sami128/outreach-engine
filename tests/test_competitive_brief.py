"""Tests for the agent entry point. Nothing here touches the real .env, outputs/ or the API."""

import contextlib
import dataclasses
import datetime as dt
import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from src import competitive_brief as cb
from src import context, report
from src import settings as settings_module
from src.llm import Citation, LLMError, LLMRequest, LLMResponse, ToolError, Usage
from src.settings import LLMSettings, Settings

DAY = dt.date(2026, 12, 8)
BRIEF = """# Competitive Brief - Week of December 8, 2026

## Executive Summary
Siege Media published a 143-site study.

## Competitor 1 - Animalz
**Threat Level:** Low

---
_Checked: news search_"""
EARLY_DRAFT = "Let me check one thing.\n\n## Executive Summary\nAn early draft of the summary."


def make_response(**overrides):
    values = {
        "text": BRIEF,
        "model": "claude-sonnet-5-5",
        "usage": Usage(input_tokens=206_104, output_tokens=8_541, web_searches=17),
        "stop_reason": "end_turn",
    }
    values.update(overrides)
    return LLMResponse(**values)


def competitor_yaml(name, slug):
    return (
        f"  - name: {name}\n"
        f"    website: https://{slug}.example\n"
        f"    positioning: Agency\n"
        f"    linkedin: https://l.example/{slug}\n"
    )


class RenderBriefTests(unittest.TestCase):
    def test_a_complete_brief_gets_one_footer_below_a_rule(self):
        body = cb.render_brief(make_response(), DAY, 20)
        self.assertTrue(body.startswith("# Competitive Brief - Week of December 8, 2026\n"))
        self.assertIn("_Checked: news search_\n\n---\n\n*Generated 2026-12-08", body)
        self.assertEqual(body.count("*Generated"), 1)
        self.assertIn("206,104 input / 8,541 output tokens, 17 of 20 web searches.*", body)
        self.assertNotIn("Sources cited", body)
        self.assertNotIn("ncomplete", body)
        self.assertTrue(body.endswith(".*\n"))

    def test_api_citations_are_listed_in_the_footer(self):
        citations = (Citation("https://a.example/post", "A [draft]\n page"),)
        body = cb.render_brief(make_response(citations=citations), DAY, 20)
        self.assertIn("- [A \\[draft\\] page](https://a.example/post)", body)
        self.assertLess(body.index("_Checked:"), body.index("Sources cited by the model"))
        self.assertLess(body.index("Sources cited by the model"), body.index("*Generated"))

    def test_citation_titles_and_urls_cannot_break_or_redirect_the_link(self):
        self.assertEqual(cb._link_text("back\\slash end\\", "u"), "back\\\\slash end\\\\")
        hostile = cb._link_text("Report](https://evil.example) [x", "u")
        self.assertEqual(hostile, "Report\\](https://evil.example) \\[x")
        self.assertEqual(cb._link_text("<https://evil.example>", "u"), "\\<https://evil.example\\>")
        self.assertEqual(cb._link_text(" \n\t ", "https://a.example"), "https://a.example")
        self.assertEqual(cb._link_target("https://a.example/x"), "https://a.example/x")
        self.assertEqual(cb._link_target("https://a.example/a (b)"), "<https://a.example/a(b)>")

    def test_an_unfinished_brief_is_marked_in_the_file(self):
        body = cb.render_brief(make_response(stop_reason="max_tokens"), DAY, 20)
        self.assertIn("**Incomplete: the model stopped early (max_tokens).**", body)

    def test_a_brief_cut_off_inside_a_code_block_cannot_swallow_the_footer(self):
        cut = make_response(text='# T\n\n## Data\n```json\n{"a": 1,', stop_reason="max_tokens")
        body = cb.render_brief(cut, DAY, 20)
        self.assertIn('{"a": 1,\n```\n\n---\n\n**Incomplete', body)
        self.assertEqual(report.open_fence(body), "")

    def test_a_dropped_draft_is_flagged_and_points_at_the_notes_file(self):
        response = make_response(interim_text=EARLY_DRAFT)
        body = cb.render_brief(response, DAY, 20, "competitive-brief-notes-2026-12-08.md")
        self.assertIn("**Possibly incomplete: the model wrote text with headings", body)
        self.assertIn("It was kept in `competitive-brief-notes-2026-12-08.md`.**", body)

    def test_page_fetches_are_counted_in_the_provenance_line_when_fetch_is_on(self):
        usage = Usage(1000, 100, 17, web_fetches=6)
        body = cb.render_brief(make_response(usage=usage), DAY, 20, fetch_cap=10)
        self.assertIn("17 of 20 web searches, 6 of 10 page fetches.*", body)

    def test_the_apps_own_footer_is_stripped_from_a_previous_brief(self):
        new_style = cb.render_brief(make_response(), DAY, 20)
        self.assertEqual(cb.strip_app_footer(new_style), BRIEF)
        first_run_style = BRIEF + "\n\n---\n*Generated 2026-12-08 by Marketing Engine with x.*\n"
        self.assertEqual(cb.strip_app_footer(first_run_style), BRIEF)
        # A brief with no app footer keeps its own closing rule and Checked line.
        self.assertEqual(cb.strip_app_footer(BRIEF), BRIEF)

    def test_cached_tokens_are_shown_in_the_provenance_line(self):
        usage = Usage(1000, 100, 17, cache_write_tokens=30_000, cache_read_tokens=170_000)
        body = cb.render_brief(make_response(usage=usage), DAY, 20)
        expected = "1,000 input / 100 output tokens, 200,000 cached input tokens, 17 of 20"
        self.assertIn(expected, body)


class RunWarningsTests(unittest.TestCase):
    def test_a_clean_run_has_no_warnings(self):
        self.assertEqual(cb.run_warnings(make_response(interim_text="Let me search."), 20), [])

    def test_refused_searches_are_reported_with_their_code(self):
        errors = (
            ToolError("web_search", "max_uses_exceeded", 3),
            ToolError("web_search", "unavailable", 1),
        )
        warnings = cb.run_warnings(make_response(tool_errors=errors), 20)
        self.assertEqual(
            warnings,
            [
                "3 web search calls did not run: max_uses_exceeded",
                "1 web search call did not run: unavailable",
            ],
        )

    def test_calls_the_app_could_not_watch_are_reported(self):
        hidden = make_response(indirect_tool_calls=3)
        (warning,) = cb.run_warnings(hidden, 20)
        self.assertIn("3 search or fetch calls ran inside the model's code sandbox", warning)
        self.assertIn("not visible to the app", warning)

    def test_going_over_the_search_cap_is_reported(self):
        over = make_response(usage=Usage(10, 10, 23))
        self.assertIn("23 web searches ran, over the cap of 20", cb.run_warnings(over, 20)[0])

    def test_a_brief_written_without_any_search_is_reported(self):
        unresearched = make_response(usage=Usage(5000, 3000, 0))
        self.assertEqual(
            cb.run_warnings(unresearched, 20),
            ["no web search ran; this brief was written without research"],
        )

    def test_each_early_stop_gets_specific_advice(self):
        def first_warning(stop_reason):
            return cb.run_warnings(make_response(stop_reason=stop_reason), 20)[0]

        self.assertIn("raise llm.max_tokens", first_warning("max_tokens"))
        window = first_warning("model_context_window_exceeded")
        self.assertIn("lower the web search and fetch budgets", window)
        self.assertNotIn("max_tokens", window)
        self.assertIn("stopped early (stop_sequence)", first_warning("stop_sequence"))

    def test_a_dropped_draft_is_reported_with_where_it_was_kept(self):
        response = make_response(interim_text=EARLY_DRAFT)
        notes = Path("/tmp/somewhere/competitive-brief-notes-2026-12-08.md")
        (warning,) = cb.run_warnings(response, 20, notes)
        self.assertIn("including headings, before its last tool call", warning)
        self.assertIn("marked possibly incomplete", warning)
        self.assertTrue(warning.endswith(f"It was kept in {notes}"))
        self.assertFalse(cb.is_complete(response))

    def test_bulky_notes_are_kept_but_do_not_make_the_brief_incomplete(self):
        bulky = make_response(text="Short brief.", interim_text="x" * 500)
        (warning,) = cb.run_warnings(bulky, 20)
        self.assertIn("working notes (500 characters) are longer than the brief", warning)
        self.assertTrue(warning.endswith("they were not saved"))
        self.assertTrue(cb.is_complete(bulky))


class BuildInputsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "brand-brain").mkdir()
        (root / "agents").mkdir()
        (root / "brand-brain" / "voice-guide.md").write_text("Plain and practical.")
        (root / "brand-brain" / "offers.md").write_text("")
        (root / "agents" / cb.AGENT_FILE).write_text("# Agent\nYou are an analyst.")
        (root / "competitors.yaml").write_text(
            "competitors:\n" + competitor_yaml("Animalz", "a") + competitor_yaml("Siege Media", "s")
        )
        self.outputs = root / "outputs"
        for name, value in (
            ("BRAND_BRAIN_DIR", root / "brand-brain"),
            ("AGENTS_DIR", root / "agents"),
            ("COMPETITORS_FILE", root / "competitors.yaml"),
            ("OUTPUTS_DIR", self.outputs),
        ):
            patcher = mock.patch.object(settings_module, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.expected = ("voice-guide.md", "offers.md", "ideal-client-profile.md")
        self.settings = Settings(LLMSettings(web_search_max_uses=12), self.expected)

    def test_the_user_message_carries_the_date_competitors_and_run_notes(self):
        user = cb.build_inputs(self.settings, DAY).request.user
        self.assertIn("Today is Tuesday, 08 December 2026.", user)
        self.assertIn("**Animalz**", user)
        self.assertIn("**Siege Media**", user)
        self.assertIn("at most 12 web searches for this run, about 6 per competitor", user)

    def test_web_fetch_is_offered_with_its_budget_when_enabled(self):
        inputs = cb.build_inputs(self.settings, DAY)
        self.assertTrue(inputs.request.web_fetch)
        self.assertIn("Tools: web search and web fetch.", inputs.request.user)
        # A refused LinkedIn fetch still counts against the budget (seen in a live run).
        self.assertIn("Do not spend a fetch on LinkedIn", inputs.request.user)
        self.assertIn("about 6 per competitor, and at most 10 page fetches.", inputs.request.user)

    def test_a_fetch_budget_of_zero_turns_web_fetch_off(self):
        llm = LLMSettings(web_search_max_uses=12, web_fetch_max_uses=0)
        no_fetch = Settings(llm, self.expected)
        inputs = cb.build_inputs(no_fetch, DAY)
        self.assertFalse(inputs.request.web_fetch)
        self.assertIn("Nothing can open a URL directly", inputs.request.user)
        self.assertNotIn("page fetch", inputs.request.user)

    def test_the_first_run_has_no_baseline(self):
        inputs = cb.build_inputs(self.settings, DAY)
        self.assertIsNone(inputs.baseline)
        self.assertNotIn("Previous brief", inputs.request.user)

    def write_previous(self, name, body):
        self.outputs.mkdir(exist_ok=True)
        (self.outputs / name).write_text(body)

    def test_the_most_recent_brief_is_given_as_the_baseline_without_its_footer(self):
        footer = "\n\n---\n\n*Generated 2026-12-01 by Marketing Engine with a-model.*\n"
        last_week = "# Last week\n\nSiege did X."
        self.write_previous("competitive-brief-2026-11-24.md", "# Older brief" + footer)
        self.write_previous("competitive-brief-2026-12-01.md", last_week + footer)
        self.write_previous("competitive-brief-notes-2026-12-07.md", "working notes, not a brief")

        inputs = cb.build_inputs(self.settings, DAY)

        self.assertEqual(inputs.baseline.name, "competitive-brief-2026-12-01.md")
        user = inputs.request.user
        when = "saved as competitive-brief-2026-12-01.md (01 December 2026, 7 days ago)"
        self.assertIn(when, user)
        self.assertIn("<previous_brief>\n# Last week\n\nSiege did X.\n</previous_brief>", user)
        self.assertIn("Report what has changed since it.", user)
        self.assertIn("It was not verified.", user)
        self.assertNotIn("Generated 2026-12-01", user)
        self.assertNotIn("working notes", user)
        self.assertLess(user.index("## Previous brief"), user.index("## Run notes from the app"))

    def test_the_baseline_can_be_switched_off(self):
        self.write_previous("competitive-brief-2026-12-01.md", "# Last week")
        inputs = cb.build_inputs(self.settings, DAY, use_baseline=False)
        self.assertIsNone(inputs.baseline)
        self.assertNotIn("Previous brief", inputs.request.user)

    def test_the_output_rule_told_to_the_model_matches_what_the_client_does(self):
        # The client keeps the text after the last tool call of ANY kind, not the last search.
        user = cb.build_inputs(self.settings, DAY).request.user
        self.assertIn("after your last tool call of any kind is saved", user)
        self.assertIn("do not call a tool once you have started it", user)
        self.assertNotIn("after your last search", user)

    def test_the_system_prompt_is_the_agent_file_then_the_brand_brain(self):
        inputs = cb.build_inputs(self.settings, DAY)
        system = inputs.request.system
        self.assertTrue(system.startswith("# Agent\nYou are an analyst."))
        self.assertIn('<document name="voice-guide.md">\nPlain and practical.\n</document>', system)
        self.assertTrue(inputs.request.web_search)

    def test_missing_and_empty_files_are_disclosed_to_the_model(self):
        inputs = cb.build_inputs(self.settings, DAY)
        self.assertIn(
            "Not provided: ideal-client-profile.md (missing), offers.md (empty). Do not guess",
            inputs.request.system,
        )
        self.assertNotIn('name="offers.md"', inputs.request.system)
        self.assertEqual(inputs.brand_brain.empty, ("offers.md",))


class RunNotesTests(unittest.TestCase):
    def test_a_budget_smaller_than_the_competitor_list_is_stated_honestly(self):
        notes = cb._run_notes(2, 5)
        self.assertIn("at most 2 web searches for this run, fewer than one per competitor", notes)
        self.assertIn("(5 tracked)", notes)
        self.assertNotIn("about", notes.split("Budget:")[1].split(".")[0])

    def test_a_budget_of_one_is_singular(self):
        self.assertIn("at most 1 web search for this run", cb._run_notes(1, 1))


class FakeClient:
    def __init__(self, outcome):
        self.outcome = outcome
        self.requests = []

    def complete(self, request):
        self.requests.append(request)
        if isinstance(self.outcome, BaseException):
            raise self.outcome
        return self.outcome


class MainTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.outputs = Path(tmp.name) / "outputs"
        self.settings = Settings(LLMSettings(), ("offers.md",))
        animalz = context.Competitor("Animalz", "https://a.example", "Agency", "https://l.example")
        self.inputs = cb.BriefInputs(
            request=LLMRequest("sys", "user", web_search=True),
            brand_brain=context.BrandBrain(documents=(context.Document("offers.md", "Offer"),)),
            competitors=(animalz,),
        )

    def run_main(self, argv, outcome=None, inputs=None, load_settings=None):
        """Run main with config, client and output folder replaced."""
        factory = mock.Mock(return_value=FakeClient(outcome))
        stdout, stderr = io.StringIO(), io.StringIO()
        replacements = [
            mock.patch.object(cb, "load_settings", load_settings or (lambda: self.settings)),
            mock.patch.object(cb, "build_inputs", lambda *_, **__: inputs or self.inputs),
            mock.patch.object(cb, "create_client", factory),
            mock.patch.object(settings_module, "OUTPUTS_DIR", self.outputs),
            contextlib.redirect_stdout(stdout),
            contextlib.redirect_stderr(stderr),
        ]
        with contextlib.ExitStack() as stack:
            for replacement in replacements:
                stack.enter_context(replacement)
            code = cb.main(argv)
        return code, stdout.getvalue(), stderr.getvalue(), factory

    def saved(self, stem):
        if not self.outputs.exists():
            return []
        return sorted(p for p in self.outputs.iterdir() if p.name.startswith(stem + "-2"))

    def test_dry_run_prints_the_prompt_and_never_builds_a_client(self):
        code, out, _, factory = self.run_main(["--dry-run"])
        self.assertEqual(code, cb.EXIT_OK)
        self.assertIn("Dry run: no API call was made.", out)
        factory.assert_not_called()
        self.assertFalse(self.outputs.exists())

    def test_a_complete_run_saves_the_brief_and_reports_usage(self):
        code, out, err, _ = self.run_main([], make_response())
        self.assertEqual(code, cb.EXIT_OK)
        self.assertEqual(err, "")
        (saved,) = self.saved(cb.OUTPUT_STEM)
        self.assertTrue(saved.read_text().startswith("# Competitive Brief"))
        self.assertEqual(self.saved(cb.NOTES_STEM), [])
        self.assertIn("Summary:\n  Siege Media published a 143-site study.", out)
        self.assertIn("web searches: 17 of 20", out)
        self.assertIn("Estimated cost: $0.6676 (list prices).", out)
        self.assertNotIn("warning:", out)

    def test_the_summary_counts_page_fetches(self):
        fetched = make_response(usage=Usage(206_104, 8_541, 17, web_fetches=6))
        _, out, _, _ = self.run_main([], fetched)
        self.assertIn("web searches: 17 of 20; page fetches: 6 of 10", out)

    def test_a_model_override_reaches_the_client_factory(self):
        _, _, _, factory = self.run_main(["--model", "claude-opus-5-5"], make_response())
        self.assertEqual(factory.call_args.args[0].model, "claude-opus-5-5")

    def test_an_early_stop_is_saved_marked_and_exits_incomplete(self):
        code, out, _, _ = self.run_main([], make_response(stop_reason="max_tokens"))
        self.assertEqual(code, cb.EXIT_INCOMPLETE)
        (saved,) = self.saved(cb.OUTPUT_STEM)
        self.assertIn("**Incomplete: the model stopped early (max_tokens).**", saved.read_text())
        self.assertIn("warning: the output hit max_tokens", out)

    def test_incomplete_does_not_share_an_exit_code_with_a_bad_command_line(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as usage:
            cb.parse_args(["--no-such-flag"])
        self.assertNotEqual(usage.exception.code, cb.EXIT_INCOMPLETE)

    def test_a_dropped_draft_is_kept_flagged_and_exits_incomplete(self):
        # The model started the brief, used a tool, and finished: the first part is not
        # in the brief. It must not be lost, and the run must not look like a success.
        code, out, _, _ = self.run_main([], make_response(interim_text=EARLY_DRAFT))
        self.assertEqual(code, cb.EXIT_INCOMPLETE)
        (notes,) = self.saved(cb.NOTES_STEM)
        self.assertEqual(notes.read_text(), EARLY_DRAFT + "\n")
        (brief,) = self.saved(cb.OUTPUT_STEM)
        self.assertIn(f"It was kept in `{notes.name}`.**", brief.read_text())
        self.assertNotIn("An early draft", brief.read_text())
        self.assertIn(f"It was kept in {notes}", out)

    def test_ordinary_working_notes_are_not_saved_or_mentioned(self):
        code, out, _, _ = self.run_main([], make_response(interim_text="Let me parse them."))
        self.assertEqual(code, cb.EXIT_OK)
        self.assertEqual(self.saved(cb.NOTES_STEM), [])
        self.assertNotIn("warning:", out)

    def test_refused_searches_and_caveats_show_in_the_summary(self):
        response = make_response(
            tool_errors=(ToolError("web_search", "max_uses_exceeded", 3),),
            usage=Usage(1000, 100, 17, cache_read_tokens=4000),
            fell_back=True,
        )
        _, out, _, _ = self.run_main([], response)
        self.assertIn("warning: 3 web search calls did not run: max_uses_exceeded", out)
        self.assertIn("Cached input tokens: 0 written, 4,000 read", out)
        self.assertIn("(list prices; approximate, a fallback model", out)

    def test_a_provider_failure_prints_one_line_and_saves_nothing(self):
        code, _, err, _ = self.run_main([], LLMError("No Anthropic credentials found."))
        self.assertEqual(code, cb.EXIT_ERROR)
        self.assertEqual(err, "error: No Anthropic credentials found.\n")
        self.assertFalse(self.outputs.exists())

    def test_text_written_before_a_failure_is_kept_as_notes_not_as_a_brief(self):
        failed = LLMError("The model returned no final answer.", partial_text="# Brief\n\nBody.")
        code, _, err, _ = self.run_main([], failed)
        self.assertEqual(code, cb.EXIT_ERROR)
        (notes,) = self.saved(cb.NOTES_STEM)
        self.assertEqual(notes.read_text(), "# Brief\n\nBody.\n")
        self.assertEqual(self.saved(cb.OUTPUT_STEM), [])
        self.assertIn(f"the text the model had written was kept in {notes}", err)

    def test_no_brand_brain_files_stops_before_any_spend(self):
        no_files = context.BrandBrain(documents=(), missing=("offers.md",))
        empty = dataclasses.replace(self.inputs, brand_brain=no_files)
        code, _, err, factory = self.run_main([], make_response(), inputs=empty)
        self.assertEqual(code, cb.EXIT_ERROR)
        self.assertIn("brand-brain/ has no usable .md files", err)
        factory.assert_not_called()

    def test_a_config_mistake_is_one_readable_line(self):
        def broken():
            raise ValueError("config/settings.yaml: unknown key under llm: modle")

        code, out, err, factory = self.run_main([], make_response(), load_settings=broken)
        self.assertEqual(code, cb.EXIT_ERROR)
        self.assertEqual(err, "error: config/settings.yaml: unknown key under llm: modle\n")
        self.assertEqual(out, "")
        factory.assert_not_called()

    def test_a_failed_save_prints_the_brief_and_still_reports_the_run(self):
        response = make_response(tool_errors=(ToolError("web_search", "max_uses_exceeded", 3),))
        with mock.patch.object(report, "save_report", side_effect=OSError("disk full")):
            code, out, err, _ = self.run_main([], response)
        self.assertEqual(code, cb.EXIT_ERROR)
        self.assertIn("could not save the brief (disk full)", err)
        self.assertIn("warning: 3 web search calls did not run: max_uses_exceeded", err)
        self.assertIn("Estimated cost: $0.6676", err)
        self.assertIn("# Competitive Brief - Week of December 8, 2026", out)
        self.assertIn("*Generated", out)
        self.assertNotIn("warning:", out)

    def test_ctrl_c_during_the_request_exits_130_without_a_traceback(self):
        code, _, err, _ = self.run_main([], KeyboardInterrupt())
        self.assertEqual(code, cb.EXIT_INTERRUPTED)
        self.assertIn("interrupted; nothing was saved", err)

    def test_ctrl_c_while_loading_config_exits_130_without_a_traceback(self):
        def interrupted():
            raise KeyboardInterrupt

        code, _, err, _ = self.run_main([], make_response(), load_settings=interrupted)
        self.assertEqual(code, cb.EXIT_INTERRUPTED)
        self.assertIn("interrupted", err)

    def save_failing_for(self, stem, error):
        """Replace report.save_report with one that raises ``error`` for one kind of file."""
        real = report.save_report

        def save(body, file_stem, *args, **kwargs):
            if file_stem == stem:
                raise error
            return real(body, file_stem, *args, **kwargs)

        return mock.patch.object(report, "save_report", side_effect=save)

    def test_notes_that_cannot_be_saved_are_printed_not_dropped(self):
        with self.save_failing_for(cb.NOTES_STEM, OSError("read-only")):
            code, out, err, _ = self.run_main([], make_response(interim_text=EARLY_DRAFT))
        self.assertEqual(code, cb.EXIT_INCOMPLETE)
        self.assertEqual(len(self.saved(cb.OUTPUT_STEM)), 1)
        self.assertIn("An early draft of the summary.", out)
        self.assertIn("could not be saved; it follows on stdout", err)

    def test_when_nothing_can_be_saved_the_brief_and_the_draft_are_both_printed(self):
        with mock.patch.object(report, "save_report", side_effect=OSError("disk full")):
            code, out, _, _ = self.run_main([], make_response(interim_text=EARLY_DRAFT))
        self.assertEqual(code, cb.EXIT_ERROR)
        self.assertIn("# Competitive Brief - Week of December 8, 2026", out)
        self.assertIn("An early draft of the summary.", out)

    def test_ctrl_c_while_saving_the_notes_still_prints_everything(self):
        with self.save_failing_for(cb.NOTES_STEM, KeyboardInterrupt()):
            code, out, err, _ = self.run_main([], make_response(interim_text=EARLY_DRAFT))
        self.assertEqual(code, cb.EXIT_INTERRUPTED)
        self.assertIn("# Competitive Brief - Week of December 8, 2026", out)
        self.assertIn("An early draft of the summary.", out)
        self.assertIn("could not save the brief (interrupted)", err)

    def test_an_unexpected_error_while_saving_does_not_lose_the_brief(self):
        unexpected = UnicodeEncodeError("utf-8", "x", 0, 1, "bad")
        with mock.patch.object(report, "save_report", side_effect=unexpected):
            code, out, _, _ = self.run_main([], make_response())
        self.assertEqual(code, cb.EXIT_ERROR)
        self.assertIn("# Competitive Brief - Week of December 8, 2026", out)

    def test_ctrl_c_during_the_save_prints_the_brief_instead_of_losing_it(self):
        with mock.patch.object(report, "save_report", side_effect=KeyboardInterrupt):
            code, out, err, _ = self.run_main([], make_response())
        self.assertEqual(code, cb.EXIT_INTERRUPTED)
        self.assertIn("could not save the brief (interrupted)", err)
        self.assertIn("# Competitive Brief - Week of December 8, 2026", out)


if __name__ == "__main__":
    unittest.main()
