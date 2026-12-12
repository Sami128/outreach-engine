import datetime as dt
import tempfile
import time
import unittest
from pathlib import Path

from src import report

DAY = dt.date(2026, 12, 8)
BRIEF = """# Competitive Brief - Week of December 8, 2026

## Executive Summary
Siege Media published a 143-site study.

## Competitor 1 - Animalz
**Recent Activity:**
- No notable changes found this week.

### A deeper note
Details here.

## Recommended Actions
1. Write a LinkedIn post.

---
_Checked: news search_
"""


class ReportFilenameTests(unittest.TestCase):
    def test_first_version_has_no_suffix(self):
        self.assertEqual(
            report.report_filename("competitive-brief", DAY), "competitive-brief-2026-12-08.md"
        )

    def test_later_versions_get_a_v_suffix(self):
        second = report.report_filename("competitive-brief", DAY, 2)
        tenth = report.report_filename("competitive-brief", DAY, 10)
        self.assertEqual(second, "competitive-brief-2026-12-08-v2.md")
        self.assertEqual(tenth, "competitive-brief-2026-12-08-v10.md")


class SaveReportTests(unittest.TestCase):
    def test_never_overwrites_an_existing_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            first = report.save_report("first", "brief", DAY, directory)
            second = report.save_report("second", "brief", DAY, directory)
            third = report.save_report("third", "brief", DAY, directory)

            self.assertEqual(first.name, "brief-2026-12-08.md")
            self.assertEqual(second.name, "brief-2026-12-08-v2.md")
            self.assertEqual(third.name, "brief-2026-12-08-v3.md")
            self.assertEqual(first.read_text(), "first")
            self.assertEqual(second.read_text(), "second")

    def test_creates_the_output_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp) / "nested" / "outputs"
            path = report.save_report("body", "brief", DAY, directory)
            self.assertTrue(path.is_file())

    def test_a_failed_write_leaves_no_partial_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            not_text = b"bytes cannot be written to a text file"
            with self.assertRaises(TypeError):
                report.save_report(not_text, "brief", DAY, directory)
            self.assertEqual(list(directory.iterdir()), [])

    def test_a_character_utf8_cannot_encode_is_escaped_not_fatal(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = report.save_report("half an emoji: \ud83d end", "brief", DAY, Path(tmp))
            self.assertEqual(path.read_text(encoding="utf-8"), "half an emoji: \\ud83d end")

    def test_an_unwritable_directory_raises_os_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            blocker = Path(tmp) / "outputs"
            blocker.write_text("a file where the folder should be")
            with self.assertRaises(OSError):
                report.save_report("body", "brief", DAY, blocker)


class LatestReportTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def touch(self, *names):
        for name in names:
            (self.dir / name).write_text("x")

    def test_newest_goes_by_date_then_version_not_by_name_order(self):
        self.touch(
            "brief-2026-11-24.md",
            "brief-2026-12-01.md",
            "brief-2026-12-01-v2.md",
            "brief-2026-12-01-v10.md",
        )
        path, day = report.latest_report("brief", self.dir)
        self.assertEqual(path.name, "brief-2026-12-01-v10.md")
        self.assertEqual(day, dt.date(2026, 12, 1))

    def test_only_exact_report_names_count(self):
        self.touch(
            "brief-2026-11-24.md",
            "brief-notes-2026-12-07.md",
            "brief-2026-12-07.md.bak",
            "brief-2026-13-45.md",
            "other-2026-12-07.md",
        )
        path, _ = report.latest_report("brief", self.dir)
        self.assertEqual(path.name, "brief-2026-11-24.md")

    def test_no_reports_or_no_folder_gives_none(self):
        self.assertIsNone(report.latest_report("brief", self.dir))
        self.assertIsNone(report.latest_report("brief", self.dir / "missing"))


class MarkdownTests(unittest.TestCase):
    def test_headings_up_to_level_two(self):
        self.assertEqual(
            report.headings(BRIEF),
            [
                "Competitive Brief - Week of December 8, 2026",
                "Executive Summary",
                "Competitor 1 - Animalz",
                "Recommended Actions",
            ],
        )

    def test_headings_can_go_deeper(self):
        self.assertIn("A deeper note", report.headings(BRIEF, max_level=3))

    def test_hash_lines_inside_code_fences_are_not_headings(self):
        markdown = "\n".join(
            [
                "## Real",
                "```bash",
                "# a comment, not a heading",
                "```",
                "~~~",
                "## also code",
                "~~~",
                "## Also real",
            ]
        )
        self.assertEqual(report.headings(markdown), ["Real", "Also real"])

    def test_a_trailing_hash_that_belongs_to_the_title_is_kept(self):
        markdown = "## Hiring for C#\n## Closed ##\n## ###"
        self.assertEqual(report.headings(markdown), ["Hiring for C#", "Closed", ""])

    def test_fences_follow_the_commonmark_closing_rules(self):
        cases = {
            "a longer fence is not closed by a shorter one": (
                "## A\n````\n```\n# code\n```\n## inside\n````\n## B"
            ),
            "tildes do not close backticks": "## A\n```\n~~~\n## code\n```\n## B",
            "a line with an info string cannot close": (
                "## A\n```\n```python\n## code\n```\n## B"
            ),
            "an inline code span is not a fence": "## A\n```not a fence``` text\n## B",
            "four spaces of indent is not a fence": "## A\n    ```\n## B",
        }
        for name, markdown in cases.items():
            with self.subTest(name):
                self.assertEqual(report.headings(markdown), ["A", "B"])

    def test_open_fence_reports_a_code_block_left_open(self):
        self.assertEqual(report.open_fence('## Data\n```json\n{"a": 1,'), "```")
        self.assertEqual(report.open_fence("~~~~\ncode"), "~~~~")
        self.assertEqual(report.open_fence("```\ncode\n```\ntext"), "")
        self.assertEqual(report.open_fence("no code here"), "")

    def test_a_heading_with_a_huge_run_of_whitespace_is_still_fast(self):
        started = time.perf_counter()
        report.headings("## a" + " \t" * 50_000 + "b")
        self.assertLess(time.perf_counter() - started, 1.0)

    def test_a_title_glued_to_other_text_is_not_a_heading(self):
        # The shape of the first real run's leak: narration, then the title, on one line.
        self.assertEqual(report.headings("Let me parse them.# Competitive Brief"), [])

    def test_section_returns_the_body_until_the_next_heading_of_same_level(self):
        self.assertEqual(
            report.section(BRIEF, "executive summary"), "Siege Media published a 143-site study."
        )

    def test_section_keeps_subsections(self):
        self.assertIn("### A deeper note", report.section(BRIEF, "animalz"))

    def test_section_can_require_a_heading_level(self):
        markdown = (
            "# Summary of the week\n\nIntro.\n\n"
            "## Executive Summary\nThe point.\n\n## Next\nMore."
        )
        self.assertEqual(report.section(markdown, "summary", level=2), "The point.")
        self.assertTrue(report.section(markdown, "summary").startswith("Intro."))

    def test_section_missing_is_empty(self):
        self.assertEqual(report.section(BRIEF, "pricing"), "")


if __name__ == "__main__":
    unittest.main()
