import tempfile
import unittest
from pathlib import Path

from src import settings


class SettingsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.env_file = self.dir / ".env"  # never the real one

    def load(self, yaml_text):
        path = self.dir / "settings.yaml"
        path.write_text(yaml_text, encoding="utf-8")
        return settings.load_settings(path, self.env_file)

    def test_reads_every_key(self):
        loaded = self.load(
            "llm:\n  provider: anthropic\n  model: claude-opus-5-5\n  max_tokens: 8000\n"
            "  effort: low\n  web_search_max_uses: 7\n"
            "brand_brain:\n  files:\n    - voice-guide.md\n    - offers.md\n"
        )
        self.assertEqual(loaded.llm.model, "claude-opus-5-5")
        self.assertEqual(loaded.llm.max_tokens, 8000)
        self.assertEqual(loaded.llm.effort, "low")
        self.assertEqual(loaded.llm.web_search_max_uses, 7)
        self.assertEqual(loaded.brand_brain_files, ("voice-guide.md", "offers.md"))

    def test_defaults_fill_in_for_missing_keys(self):
        loaded = self.load("llm:\n  model: claude-opus-5-5\n")
        self.assertEqual(loaded.llm.provider, "anthropic")
        self.assertEqual(loaded.llm.web_search_max_uses, 20)
        self.assertEqual(loaded.brand_brain_files, ())

    def test_an_empty_file_gives_the_defaults(self):
        self.assertEqual(self.load("").llm, settings.LLMSettings())

    def test_the_shipped_file_is_valid(self):
        loaded = settings.load_settings(env_file=self.env_file)
        self.assertTrue(loaded.llm.model)
        self.assertGreater(loaded.llm.max_tokens, 0)

    def test_an_unknown_llm_key_is_rejected_by_name(self):
        with self.assertRaises(ValueError) as raised:
            self.load("llm:\n  modle: typo\n")
        self.assertIn("unknown key under llm: modle", str(raised.exception))

    def test_wrong_types_are_rejected_by_name(self):
        cases = {
            "llm:\n  max_tokens: '16000'\n": "llm.max_tokens",
            "llm:\n  max_tokens: true\n": "llm.max_tokens",
            "llm:\n  web_search_max_uses: 0\n": "llm.web_search_max_uses",
            "llm:\n  model: ''\n": "llm.model",
            "llm:\n  effort: 3\n": "llm.effort",
        }
        for yaml_text, key in cases.items():
            with self.subTest(yaml=yaml_text):
                with self.assertRaises(ValueError) as raised:
                    self.load(yaml_text)
                self.assertIn(key, str(raised.exception))

    def test_web_fetch_defaults_on_and_zero_turns_it_off(self):
        self.assertEqual(self.load("").llm.web_fetch_max_uses, 10)
        self.assertEqual(self.load("llm:\n  web_fetch_max_uses: 0\n").llm.web_fetch_max_uses, 0)
        with self.assertRaises(ValueError) as raised:
            self.load("llm:\n  web_fetch_max_uses: -1\n")
        expected = "llm.web_fetch_max_uses must be a whole number, 0 or more"
        self.assertIn(expected, str(raised.exception))

    def test_prompt_caching_is_on_by_default_and_must_be_a_switch(self):
        self.assertTrue(self.load("").llm.prompt_caching)
        self.assertFalse(self.load("llm:\n  prompt_caching: false\n").llm.prompt_caching)
        with self.assertRaises(ValueError) as raised:
            self.load("llm:\n  prompt_caching: 5\n")
        self.assertIn("llm.prompt_caching must be true or false", str(raised.exception))

    def test_direct_tool_calls_are_on_by_default_and_must_be_a_switch(self):
        self.assertTrue(self.load("").llm.direct_tool_calls)
        self.assertFalse(self.load("llm:\n  direct_tool_calls: false\n").llm.direct_tool_calls)
        with self.assertRaises(ValueError) as raised:
            self.load("llm:\n  direct_tool_calls: sometimes\n")
        self.assertIn("llm.direct_tool_calls must be true or false", str(raised.exception))

    def test_the_lead_budget_is_per_lead_and_validated(self):
        self.assertEqual(self.load("").lead_followup, settings.LeadSettings(5, 3))
        custom = self.load("lead_followup:\n  web_search_max_uses: 2\n  web_fetch_max_uses: 0\n")
        self.assertEqual(custom.lead_followup, settings.LeadSettings(2, 0))
        cases = {
            "lead_followup:\n  web_search_max_uses: 0\n": "lead_followup.web_search_max_uses",
            "lead_followup:\n  web_fetch_max_uses: -1\n": "lead_followup.web_fetch_max_uses",
            "lead_followup:\n  searches: 5\n": "unknown key under lead_followup: searches",
        }
        for yaml_text, expected in cases.items():
            with self.subTest(yaml=yaml_text):
                with self.assertRaises(ValueError) as raised:
                    self.load(yaml_text)
                self.assertIn(expected, str(raised.exception))

    def test_files_must_be_a_list(self):
        for value in ("voice-guide.md", "0", "false", "''", "{}"):
            with self.subTest(value=value):
                with self.assertRaises(ValueError) as raised:
                    self.load(f"brand_brain:\n  files: {value}\n")
                self.assertIn("brand_brain.files must be a list", str(raised.exception))

    def test_a_file_listed_twice_is_expected_once(self):
        loaded = self.load("brand_brain:\n  files: [offers.md, voice-guide.md, offers.md]\n")
        self.assertEqual(loaded.brand_brain_files, ("offers.md", "voice-guide.md"))

    def test_a_misspelled_block_is_rejected_instead_of_falling_back_to_defaults(self):
        # Silently using the default model and search budget would change what a run costs.
        cases = {
            "lmm:\n  model: claude-haiku-5-5\n": "unknown key at the top level: lmm",
            "LLM:\n  web_search_max_uses: 5\n": "unknown key at the top level: LLM",
            "model: claude-haiku-5-5\n": "unknown key at the top level: model",
            "brand_brian:\n  files: []\n": "unknown key at the top level: brand_brian",
            "brand_brain:\n  fles: []\n": "unknown key under brand_brain: fles",
        }
        for yaml_text, expected in cases.items():
            with self.subTest(yaml=yaml_text):
                with self.assertRaises(ValueError) as raised:
                    self.load(yaml_text)
                self.assertIn(expected, str(raised.exception))

    def test_a_key_given_twice_is_rejected(self):
        with self.assertRaises(ValueError) as raised:
            self.load("llm:\n  model: claude-haiku-5-5\nllm:\n  effort: low\n")
        self.assertIn("duplicate key 'llm'", str(raised.exception))

    def test_a_value_yaml_cannot_parse_names_the_file(self):
        # PyYAML raises a plain ValueError for an impossible date, not a YAMLError.
        with self.assertRaises(ValueError) as raised:
            self.load("llm:\n  model: 2026-13-45\n")
        self.assertIn("settings.yaml is not valid YAML", str(raised.exception))

    def test_a_non_utf8_env_file_is_named_without_echoing_its_contents(self):
        self.env_file.write_bytes("ANTHROPIC_API_KEY=sécret".encode("utf-16"))
        with self.assertRaises(ValueError) as raised:
            self.load("")
        self.assertIn(".env is not UTF-8 text", str(raised.exception))
        # The decoder's own message (a byte value and its offset) must not be passed on.
        self.assertNotIn("codec", str(raised.exception))
        self.assertNotIn("0x", str(raised.exception))
        self.assertTrue(raised.exception.__suppress_context__)

    def test_merge_keys_that_override_a_template_are_not_called_duplicates(self):
        # Valid YAML: "siege" merges "agency" and overrides one of its keys.
        path = self.dir / "merge.yaml"
        path.write_text(
            "templates:\n"
            "  agency: &agency\n"
            "    positioning: Content agency\n"
            "seo:\n"
            "  siege: &siege\n"
            "    <<: *agency\n"
            "    positioning: SEO-first agency\n"
            "competitors:\n"
            "  - <<: *siege\n"
            "    name: Siege Media\n"
        )
        loaded = settings.read_yaml(path)
        self.assertEqual(
            loaded["competitors"], [{"positioning": "SEO-first agency", "name": "Siege Media"}]
        )

    def test_a_real_duplicate_is_still_caught_inside_a_merged_mapping(self):
        path = self.dir / "dup.yaml"
        path.write_text("base: &base\n  a: 1\n  a: 2\nuse:\n  <<: *base\n")
        with self.assertRaises(ValueError) as raised:
            settings.read_yaml(path)
        self.assertIn("duplicate key 'a'", str(raised.exception))

    def test_a_block_that_is_not_a_mapping_is_rejected(self):
        with self.assertRaises(ValueError) as raised:
            self.load("llm: claude-sonnet-5-5\n")
        self.assertIn("'llm' must be a mapping", str(raised.exception))

    def test_broken_yaml_names_the_file(self):
        with self.assertRaises(ValueError) as raised:
            self.load("llm:\n  model: [unclosed\n")
        self.assertIn("settings.yaml is not valid YAML", str(raised.exception))

    def test_a_missing_file_is_an_os_error(self):
        with self.assertRaises(OSError):
            settings.load_settings(self.dir / "absent.yaml", self.env_file)


if __name__ == "__main__":
    unittest.main()
