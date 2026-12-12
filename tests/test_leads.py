import tempfile
import unittest
from pathlib import Path

from src import leads
from src.settings import DATA_DIR

HEADER = "Name,Company,Role,Source,Notes\n"


class LoadLeadsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def load(self, text, encoding="utf-8"):
        path = self.dir / "leads.csv"
        path.write_bytes(text.encode(encoding))
        return leads.load_leads(path)

    def test_reads_each_row_into_a_lead(self):
        loaded = self.load(
            HEADER
            + 'Priya Patel,Acme,Head of Growth,Webinar,"Asked about pricing, twice"\n'
            + "Sam Lee,Globex,CEO,Referral,Met at a conference\n"
        )
        self.assertEqual([lead.name for lead in loaded], ["Priya Patel", "Sam Lee"])
        self.assertEqual(loaded[0].notes, "Asked about pricing, twice")
        self.assertEqual(loaded[0].label, "Priya Patel, Acme")

    def test_headers_match_ignoring_case_spaces_and_a_spreadsheet_byte_order_mark(self):
        text = " name , COMPANY,Role,source,Notes\nPriya,Acme,CEO,Web,Hello\n"
        (lead,) = self.load(text, encoding="utf-8-sig")
        self.assertEqual((lead.name, lead.company, lead.source), ("Priya", "Acme", "Web"))

    def test_blank_rows_are_skipped_and_blank_notes_are_allowed(self):
        loaded = self.load(HEADER + "Priya,Acme,CEO,Web,\n,,,,\n\nSam,Globex,CTO,Ref,Note\n")
        self.assertEqual([lead.name for lead in loaded], ["Priya", "Sam"])
        self.assertEqual(loaded[0].notes, "")

    def test_a_missing_column_is_named(self):
        with self.assertRaises(ValueError) as raised:
            self.load("Name,Company,Role\nPriya,Acme,CEO\n")
        self.assertIn("missing: Source, Notes", str(raised.exception))

    def test_a_row_without_a_name_is_reported_with_its_row_number(self):
        with self.assertRaises(ValueError) as raised:
            self.load(HEADER + "Priya,Acme,CEO,Web,Hi\n,Globex,CTO,Ref,Note\n")
        self.assertIn("row 3 has no Name", str(raised.exception))

    def test_a_file_with_no_leads_or_no_file_is_an_error(self):
        with self.assertRaises(ValueError):
            self.load(HEADER)
        with self.assertRaises(FileNotFoundError) as raised:
            leads.load_leads(self.dir / "absent.csv")
        self.assertIn("--leads", str(raised.exception))

    def test_an_empty_field_is_stated_to_the_model_not_left_out(self):
        rendered = leads.render_lead(leads.Lead("Priya", "Acme", "", "Web", ""))
        self.assertIn("- Notes: (not provided)", rendered)
        self.assertIn("- Role: (not provided)", rendered)
        self.assertTrue(rendered.startswith("<lead>\n- Name: Priya\n"))

    def test_the_shipped_example_file_loads(self):
        self.assertGreaterEqual(len(leads.load_leads(DATA_DIR / "leads.example.csv")), 1)


if __name__ == "__main__":
    unittest.main()
