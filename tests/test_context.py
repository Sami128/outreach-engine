import dataclasses
import tempfile
import unittest
from pathlib import Path

from src import context

EXPECTED = ["voice-guide.md", "offers.md", "ideal-client-profile.md", "content-examples.md"]
ENTRY = """
  - name: Animalz
    website: https://www.animalz.co
    positioning: Content agency for B2B SaaS.
    linkedin: https://www.linkedin.com/company/animalz
"""


class TempDirTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def write(self, name, text):
        path = self.dir / name
        path.write_text(text, encoding="utf-8")
        return path


class BrandBrainTests(TempDirTest):
    def test_expected_order_then_extras_and_missing(self):
        self.write("offers.md", "offers")
        self.write("voice-guide.md", "voice")
        self.write("aaa-extra.md", "extra")
        self.write("README.md", "ignored")
        self.write("notes.txt", "ignored")

        brain = context.load_brand_brain(EXPECTED, self.dir)

        self.assertEqual(
            [d.name for d in brain.documents], ["voice-guide.md", "offers.md", "aaa-extra.md"]
        )
        self.assertEqual(brain.missing, ("ideal-client-profile.md", "content-examples.md"))
        self.assertEqual(brain.empty, ())

    def test_empty_directory(self):
        brain = context.load_brand_brain(EXPECTED, self.dir)
        self.assertEqual(brain.documents, ())
        self.assertEqual(brain.missing, tuple(EXPECTED))

    def test_a_folder_that_does_not_exist_is_just_empty(self):
        brain = context.load_brand_brain(EXPECTED, self.dir / "nope")
        self.assertEqual(brain.documents, ())

    def test_empty_files_are_reported_and_left_out(self):
        self.write("voice-guide.md", "voice")
        self.write("offers.md", "   \n")
        brain = context.load_brand_brain(EXPECTED, self.dir)
        self.assertEqual([d.name for d in brain.documents], ["voice-guide.md"])
        self.assertEqual(brain.empty, ("offers.md",))
        self.assertNotIn("offers.md", brain.missing)

    def test_hidden_files_and_folders_are_skipped(self):
        self.write("offers.md", "offers")
        self.write(".scratch.md", "private notes")
        (self.dir / "._offers.md").write_bytes(b"\x00\x05\x16\x07\xff\xfe binary companion")
        (self.dir / "folder.md").mkdir()
        brain = context.load_brand_brain(EXPECTED, self.dir)
        self.assertEqual([d.name for d in brain.documents], ["offers.md"])

    def test_an_unreadable_file_is_named_in_the_error(self):
        (self.dir / "voice-guide.md").write_bytes("résumé".encode("utf-16"))
        with self.assertRaises(ValueError) as raised:
            context.load_brand_brain(EXPECTED, self.dir)
        self.assertIn("voice-guide.md", str(raised.exception))

    def test_an_expected_name_matches_a_file_ignoring_case(self):
        self.write("Offers.md", "offers")
        self.write("Voice-Guide.md", "voice")
        brain = context.load_brand_brain(EXPECTED, self.dir)
        self.assertEqual([d.name for d in brain.documents], ["Voice-Guide.md", "Offers.md"])
        self.assertEqual(brain.missing, ("ideal-client-profile.md", "content-examples.md"))

    def test_an_expected_name_listed_twice_is_loaded_and_reported_once(self):
        self.write("offers.md", "offers")
        brain = context.load_brand_brain(["offers.md", "offers.md", "gone.md", "gone.md"], self.dir)
        self.assertEqual([d.name for d in brain.documents], ["offers.md"])
        self.assertEqual(brain.missing, ("gone.md",))

    def test_a_byte_order_mark_is_not_passed_to_the_model(self):
        (self.dir / "offers.md").write_bytes(b"\xef\xbb\xbf# My Offers")
        brain = context.load_brand_brain(EXPECTED, self.dir)
        self.assertEqual(brain.documents[0].text, "# My Offers")

    def test_render_documents_labels_each_file(self):
        rendered = context.render_documents([context.Document("offers.md", "Offer A")])
        self.assertEqual(rendered, '<document name="offers.md">\nOffer A\n</document>')


class CompetitorTests(TempDirTest):
    def load(self, yaml_text):
        return context.load_competitors(self.write("competitors.yaml", yaml_text))

    def test_loads_entries_in_order(self):
        competitors = self.load("competitors:" + ENTRY + ENTRY.replace("Animalz", "Siege Media"))
        self.assertEqual([c.name for c in competitors], ["Animalz", "Siege Media"])
        self.assertEqual(competitors[0].website, "https://www.animalz.co")

    def test_the_shipped_list_loads(self):
        # Only what the loader itself guarantees, so editing the list never breaks the suite.
        competitors = context.load_competitors()
        self.assertGreaterEqual(len(competitors), 1)
        for competitor in competitors:
            self.assertTrue(all(dataclasses.astuple(competitor)))

    def test_a_value_that_is_not_text_says_to_quote_it(self):
        with self.assertRaises(ValueError) as raised:
            self.load("competitors:" + ENTRY.replace("name: Animalz", "name: 1910"))
        message = str(raised.exception)
        self.assertIn("must be text: name (got 1910; put it in quotes)", message)
        self.assertNotIn("missing or empty", message)

    def test_empty_list_is_an_error(self):
        with self.assertRaises(ValueError):
            self.load("competitors: []\n")

    def test_a_missing_key_names_the_entry_and_the_key(self):
        without_linkedin = "\n".join(
            line for line in ENTRY.splitlines() if "linkedin" not in line
        )
        with self.assertRaises(ValueError) as raised:
            self.load("competitors:" + without_linkedin + "\n")
        message = str(raised.exception)
        self.assertIn("competitor #1 (Animalz)", message)
        self.assertIn("missing or empty: linkedin", message)

    def test_an_unknown_key_is_reported(self):
        with self.assertRaises(ValueError) as raised:
            self.load("competitors:" + ENTRY + "    twitter: https://x.example\n")
        self.assertIn("unknown: twitter", str(raised.exception))

    def test_an_entry_that_is_not_a_mapping_is_reported(self):
        with self.assertRaises(ValueError) as raised:
            self.load("competitors:\n  - Animalz\n")
        self.assertIn("competitor #1 must be a mapping", str(raised.exception))

    def test_broken_yaml_is_a_value_error_that_names_the_file(self):
        with self.assertRaises(ValueError) as raised:
            self.load("competitors:\n  - name: A\n    positioning: SEO agency: design and links\n")
        self.assertIn("competitors.yaml is not valid YAML", str(raised.exception))

    def test_an_unknown_top_level_key_is_rejected(self):
        # A second list under a misspelled key would otherwise be silently ignored.
        with self.assertRaises(ValueError) as raised:
            self.load("competitors:" + ENTRY + "competitor:" + ENTRY)
        self.assertIn("unknown key at the top level: competitor", str(raised.exception))

    def test_a_top_level_list_is_rejected(self):
        with self.assertRaises(ValueError) as raised:
            self.load("- name: Animalz\n")
        self.assertIn("top level must be a mapping", str(raised.exception))

    def test_render_competitors(self):
        rendered = context.render_competitors(
            [
                context.Competitor(
                    "Animalz", "https://a.example", "Content agency", "https://li.example"
                )
            ]
        )
        self.assertIn("- **Animalz**", rendered)
        self.assertIn("Website: https://a.example", rendered)


class AgentInstructionTests(TempDirTest):
    def test_missing_file_is_a_clear_error(self):
        with self.assertRaises(FileNotFoundError):
            context.load_agent_instructions("nope.md", self.dir)

    def test_an_empty_file_is_an_error(self):
        self.write("agent.md", "\n\n")
        with self.assertRaises(ValueError):
            context.load_agent_instructions("agent.md", self.dir)

    def test_shipped_agent_file_loads(self):
        # The file is the user's to rewrite, so only check that it loads with content.
        self.assertTrue(context.load_agent_instructions("competitive-intel-agent.md"))


if __name__ == "__main__":
    unittest.main()
