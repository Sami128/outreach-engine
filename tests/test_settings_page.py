"""Tests for the Settings page's server side: safe saving with backups and undo, and the
checks on everything the page can save. Every test works in a temporary folder."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from server import editing, safefile
from server.app import CLIENT_HEADER, create_app
from src import context, runlog
from src import settings as settings_module
from src.settings import load_settings

# A fixed copy, not the project's own settings.yaml: that file is what the page edits.
SETTINGS = """# Settings for the tests. Secrets never go here.

llm:
  provider: anthropic        # Only "anthropic" is implemented.
  model: claude-sonnet-5-5   # The one place to change the model.
  max_tokens: 16000          # Output cap per model call.
  effort: high
  # Search budget for a run.
  web_search_max_uses: 20
  web_fetch_max_uses: 10
  web_fetch_max_content_tokens: 5000
  prompt_caching: true
  direct_tool_calls: true

lead_followup:
  # Research budget for ONE lead.
  web_search_max_uses: 5
  web_fetch_max_uses: 3

brand_brain:
  files:
    - voice-guide.md
    - offers.md
    - ideal-client-profile.md
    - content-examples.md
"""
COMPETITORS = """# Who the brief watches.
# A second comment line.

competitors:
  - name: Acme Content
    website: https://acme.example
    positioning: Content for SaaS
    linkedin: https://www.linkedin.com/company/acme
"""
OURS = {CLIENT_HEADER: "1"}


class Sandbox(unittest.TestCase):
    """A throwaway project folder with the paths the page edits pointed into it."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for folder in ("brand-brain", "agents", "config", "outputs"):
            (self.root / folder).mkdir()
        (self.root / "config" / "settings.yaml").write_text(SETTINGS)
        (self.root / "config" / "competitors.yaml").write_text(COMPETITORS)
        for name in editing._AGENT_FILES:
            agent_text = "# Agent\n\nDo it.\n\n## Refinements Log\n- one\n"
            (self.root / "agents" / name).write_text(agent_text)
        (self.root / "brand-brain" / "voice-guide.md").write_text("Plain and direct.\n")
        paths = {
            "BRAND_BRAIN_DIR": self.root / "brand-brain",
            "AGENTS_DIR": self.root / "agents",
            "OUTPUTS_DIR": self.root / "outputs",
            "SETTINGS_FILE": self.root / "config" / "settings.yaml",
            "COMPETITORS_FILE": self.root / "config" / "competitors.yaml",
            "ENV_FILE": self.root / ".env",
            "BACKUPS_DIR": self.root / "backups",
        }
        for name, path in paths.items():
            patcher = mock.patch.object(settings_module, name, path)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.voice = self.root / "brand-brain" / "voice-guide.md"
        self.settings = paths["SETTINGS_FILE"]

    def backups(self, area):
        folder = self.root / "backups" / area
        return sorted(path.name for path in folder.iterdir()) if folder.is_dir() else []


class SafeFileTests(Sandbox):
    def test_a_save_keeps_the_version_before_and_undo_puts_it_back(self):
        first = safefile.revision(safefile.read(self.voice))
        self.assertTrue(safefile.save(self.voice, "Second version", "brand-brain", first))
        self.assertEqual(self.voice.read_text(), "Second version\n")
        self.assertEqual(len(self.backups("brand-brain")), 1)
        self.assertTrue(safefile.save(self.voice, "Third version\r\n\r\n", "brand-brain"))
        self.assertEqual(self.voice.read_text(), "Third version\n")

        self.assertEqual(safefile.undo(self.voice, "brand-brain"), "Second version\n")
        self.assertEqual(safefile.undo(self.voice, "brand-brain"), "Plain and direct.\n")
        self.assertEqual(self.voice.read_text(), "Plain and direct.\n")
        self.assertFalse(safefile.can_undo(self.voice, "brand-brain"))
        with self.assertRaises(safefile.NothingToUndo):
            safefile.undo(self.voice, "brand-brain")
        # What each undo replaced is kept too, so an undo by mistake loses nothing.
        undone = [name for name in self.backups("brand-brain") if name.endswith(".undone")]
        self.assertEqual(len(undone), 2)

    def test_nothing_is_written_when_the_text_is_unchanged_or_the_file_has_moved_on(self):
        self.assertFalse(safefile.save(self.voice, "Plain and direct.", "brand-brain"))
        self.assertEqual(self.backups("brand-brain"), [])
        opened = safefile.revision(safefile.read(self.voice))
        self.voice.write_text("Edited in another program.\n")
        with self.assertRaises(safefile.Stale):
            safefile.save(self.voice, "Mine", "brand-brain", opened)
        self.assertEqual(self.voice.read_text(), "Edited in another program.\n")
        self.assertEqual(self.backups("brand-brain"), [])

    def test_undo_is_only_offered_while_the_file_is_as_the_last_save_left_it(self):
        safefile.save(self.voice, "Saved from the page", "brand-brain")
        self.assertTrue(safefile.can_undo(self.voice, "brand-brain"))
        self.voice.write_text("Saved from the page\nplus a line added in another program\n")
        self.assertFalse(safefile.can_undo(self.voice, "brand-brain"))
        with self.assertRaisesRegex(safefile.NothingToUndo, "changed after your last save"):
            safefile.undo(self.voice, "brand-brain")
        self.assertIn("another program", self.voice.read_text())
        self.assertEqual(len(self.backups("brand-brain")), 1)  # the earlier version is kept

    def test_one_file_s_backups_are_never_taken_for_another_s(self):
        short = self.root / "brand-brain" / "offers.md"
        long = self.root / "brand-brain" / "offers.md.extra.md"
        for path, label in ((short, "SHORT"), (long, "LONG")):
            path.write_text(f"{label} v1\n")
        safefile.save(short, "SHORT v2", "brand-brain")
        safefile.save(long, "LONG v2", "brand-brain")
        self.assertEqual(safefile.undo(short, "brand-brain"), "SHORT v1\n")
        self.assertEqual(long.read_text(), "LONG v2\n")
        self.assertTrue(safefile.can_undo(long, "brand-brain"))

    def test_a_new_file_has_nothing_to_undo_and_old_backups_are_pruned(self):
        fresh = self.root / "brand-brain" / "offers.md"
        self.assertTrue(safefile.save(fresh, "Offers", "brand-brain", safefile.revision(None)))
        self.assertFalse(safefile.can_undo(fresh, "brand-brain"))
        for number in range(safefile.KEEP + 5):
            safefile.save(fresh, f"Version {number}", "brand-brain")
        kept = [name for name in self.backups("brand-brain") if name.startswith("offers.md.")]
        self.assertEqual(len(kept), safefile.KEEP)
        self.assertEqual(self.backups("brand-brain"), kept)  # another file's are untouched


class FileEditingTests(Sandbox):
    def test_the_page_is_offered_the_expected_files_and_any_others_in_the_folder(self):
        (self.root / "brand-brain" / "README.md").write_text("About this folder")
        (self.root / "brand-brain" / "extra-notes.md").write_text("More")
        (self.root / "brand-brain" / ".hidden.md").write_text("no")
        listed = {doc["name"]: doc for doc in editing.overview([])["brand_brain"]}
        expected = ["voice-guide.md", "offers.md", "ideal-client-profile.md", "content-examples.md"]
        self.assertEqual(list(listed), [*expected, "extra-notes.md"])
        exists = (listed["voice-guide.md"]["exists"], listed["offers.md"]["exists"])
        self.assertEqual(exists, (True, False))
        self.assertEqual(listed["voice-guide.md"]["text"], "Plain and direct.\n")
        agents = editing.overview([])["agents"]
        self.assertEqual([doc["has_refinements_log"] for doc in agents], [True, True])

    def test_a_file_is_checked_saved_and_undone_and_only_offered_names_are_accepted(self):
        opened = editing.overview([])["brand_brain"][0]
        saved = editing.save_file("brand-brain", "voice-guide.md", "New voice.", opened["revision"])
        self.assertEqual((saved["text"], saved["can_undo"]), ("New voice.\n", True))
        created = editing.save_file("brand-brain", "offers.md", "Sprint: $4,500", "")
        self.assertEqual((created["exists"], created["can_undo"]), (True, False))
        back = editing.undo_file("brand-brain", "voice-guide.md")
        self.assertEqual((back["text"], back["can_undo"]), ("Plain and direct.\n", False))

        for text in ("", "   \n\n", "x" * (editing.MAX_FILE_CHARS + 1), "nul\x00byte"):
            with self.subTest(size=len(text)), self.assertRaises(editing.Invalid):
                editing.save_file("brand-brain", "voice-guide.md", text, back["revision"])
        refused = (("brand-brain", "../config/settings.yaml"), ("brand-brain", "README.md"),
                   ("brand-brain", "new-file.md"), ("agents", "voice-guide.md"),
                   ("config", "settings.yaml"), ("agents", "../.env"))
        for area, name in refused:
            with self.subTest(area=area, name=name), self.assertRaises(LookupError):
                editing.save_file(area, name, "text", "")
        self.assertEqual(self.voice.read_text(), "Plain and direct.\n")


class CompetitorTests(Sandbox):
    def item(self, name="Acme Content", **changes):
        base = {"name": name, "website": "https://acme.example", "positioning": "Content for SaaS",
                "linkedin": "https://www.linkedin.com/company/acme"}
        return {**base, **changes}

    def test_a_saved_list_reads_back_exactly_and_keeps_the_files_own_comments(self):
        awkward = self.item(
            "Yes: #1 \"Content\" & Co - été",
            positioning="- leads with: colons, #hashes, 'quotes' and {braces}",
        )
        items = [self.item(), awkward, self.item("  Third   One  ")]
        opened = editing.competitors()
        saved = editing.save_competitors(items, opened["revision"])
        names = [item["name"] for item in saved["items"]]
        self.assertEqual(names, ["Acme Content", awkward["name"], "Third One"])
        loaded = context.load_competitors(settings_module.COMPETITORS_FILE)
        self.assertEqual(loaded[1].positioning, awkward["positioning"])
        text = settings_module.COMPETITORS_FILE.read_text()
        self.assertTrue(text.startswith("# Who the brief watches.\n# A second comment line.\n"))
        self.assertEqual((saved["can_undo"], saved["max"]), (True, 3))
        self.assertEqual(len(editing.undo_competitors()["items"]), 1)

    def test_a_list_that_breaks_a_rule_is_refused_with_the_reason(self):
        four = [self.item(f"Company {n}") for n in range(4)]
        cases = {
            "at most 3": four,
            "at least one": [],
            "LinkedIn page is needed": [self.item(linkedin="  ")],
            "Website must be a web address": [self.item(website="acme.example")],
            "must be a web address": [self.item(linkedin="javascript:alert(1)")],
            "same name": [self.item(), self.item("ACME content")],
            "Positioning is too long": [self.item(positioning="x" * 401)],
            "not filled in": ["Acme"],
        }
        before = settings_module.COMPETITORS_FILE.read_text()
        for reason, items in cases.items():
            with self.subTest(reason=reason), self.assertRaisesRegex(editing.Invalid, reason):
                editing.save_competitors(items, editing.competitors()["revision"])
        self.assertEqual(settings_module.COMPETITORS_FILE.read_text(), before)
        self.assertEqual(self.backups("config"), [])


class ModelTests(Sandbox):
    def test_only_the_changed_lines_of_the_settings_file_change(self):
        opened = editing.model([])
        self.assertEqual(opened["values"], opened["defaults"])
        before = self.settings.read_text().splitlines()
        wanted = {**opened["values"], "model": "claude-opus-5-5", "brief_searches": 12,
                  "lead_fetches": 0, "prompt_caching": False}
        saved = editing.save_model(wanted, opened["revision"])
        self.assertEqual(saved["values"], wanted)
        after = self.settings.read_text().splitlines()
        changed = [(old, new) for old, new in zip(before, after, strict=True) if old != new]
        self.assertEqual(len(changed), 4)
        self.assertIn(("  prompt_caching: true", "  prompt_caching: false"), changed)
        self.assertIn("# The one place to change the model.", "\n".join(after))
        self.assertEqual(load_settings(self.settings, self.root / ".env").llm.max_tokens, 16000)
        self.assertEqual(editing.undo_model()["values"], opened["values"])

    def test_values_outside_the_form_s_ranges_are_refused(self):
        good = editing.model([])["values"]
        bad = ({"brief_searches": 0}, {"brief_searches": 101}, {"brief_fetches": -1},
               {"lead_searches": True}, {"lead_fetches": 2.5}, {"page_tokens": 100},
               {"prompt_caching": "yes"}, {"model": ""}, {"model": "claude sonnet; rm"},
               {"direct_tool_calls": None})
        for change in bad:
            with self.subTest(change=change), self.assertRaises(editing.Invalid):
                editing.save_model({**good, **change}, editing.model([])["revision"])
        with self.assertRaises(editing.Invalid):
            editing.save_model("not a form", "")
        self.assertEqual(self.backups("config"), [])

    def test_missing_keys_and_sections_are_added_and_a_broken_file_is_reported(self):
        text = "llm:\n  model: claude-sonnet-5-5  # keep me\n  nested:\n    model: untouched\n"
        changes = {("llm", "model"): "claude-opus-5-5", ("llm", "web_fetch_max_uses"): 4,
                   ("lead_followup", "web_search_max_uses"): 2}
        self.assertEqual(
            editing.set_scalars(text, changes),
            "llm:\n  model: claude-opus-5-5  # keep me\n  nested:\n    model: untouched\n"
            "  web_fetch_max_uses: 4\n\nlead_followup:\n  web_search_max_uses: 2\n",
        )
        self.settings.write_text("llm:\n  modle: a-misspelled-key\n")
        broken = editing.model([])
        self.assertIsNone(broken["values"])
        with self.assertRaisesRegex(editing.Invalid, "cannot fix"):
            editing.save_model(broken["defaults"], broken["revision"])

    def test_each_model_gets_a_rough_cost_from_what_the_last_runs_used(self):
        usage = {"input_tokens": 1_000_000, "output_tokens": 0, "web_searches": 10}
        entries = [
            {"agent": runlog.LEADS, "usage": usage, "details": {"processed": 4}},
            {"agent": runlog.BRIEF, "usage": usage},
        ]
        basis, options = editing._options(entries, "my-own-model")
        by_id = {option["id"]: option for option in options}
        self.assertAlmostEqual(by_id["claude-sonnet-5-5"]["brief_cost"], 2.10)
        self.assertAlmostEqual(by_id["claude-sonnet-5-5"]["lead_cost"], 2.10 / 4)
        self.assertTrue(by_id["claude-sonnet-5-5"]["default"])
        mine = by_id["my-own-model"]
        self.assertEqual((mine["known"], mine["brief_cost"]), (False, None))
        self.assertEqual(basis, {"brief": True, "brief_searches": 10, "leads": 4})
        self.assertIsNone(editing._options([], None)[1][0]["brief_cost"])


class SettingsHttpTests(Sandbox):
    SECRET = "sk-ant-test-not-a-real-key"

    def client(self):
        env = mock.patch.dict("os.environ", {"ANTHROPIC_API_KEY": self.SECRET})
        env.start()
        self.addCleanup(env.stop)
        (self.root / ".env").write_text(f"ANTHROPIC_API_KEY={self.SECRET}\n")
        return TestClient(create_app(), base_url="http://127.0.0.1:8000")

    def test_the_page_s_data_never_holds_the_key_and_changes_need_the_app_s_header(self):
        client = self.client()
        shown = client.get("/api/settings")
        self.assertEqual(shown.status_code, 200)
        self.assertNotIn(self.SECRET, shown.text)
        voice = shown.json()["brand_brain"][0]
        url = "/api/settings/files/brand-brain/voice-guide.md"
        body = {"text": "Changed", "revision": voice["revision"]}
        self.assertEqual(client.put(url, json=body).status_code, 403)
        self.assertEqual(client.post(f"{url}/undo").status_code, 403)
        self.assertEqual(self.voice.read_text(), "Plain and direct.\n")

        self.assertEqual(client.put(url, json=body, headers=OURS).json()["text"], "Changed\n")
        again = {"text": "Again", "revision": voice["revision"]}
        stale = client.put(url, json=again, headers=OURS)
        self.assertEqual(stale.status_code, 409)
        self.assertIn("changed on disk", stale.json()["detail"])
        empty = client.put(url, json={"text": " ", "revision": ""}, headers=OURS)
        self.assertEqual(empty.status_code, 400)
        undone = client.post(f"{url}/undo", headers=OURS)
        self.assertEqual(undone.json()["text"], "Plain and direct.\n")
        self.assertEqual(client.post(f"{url}/undo", headers=OURS).status_code, 409)
        files = "/api/settings/files"
        for path in (f"{files}/brand-brain/nope.md", f"{files}/config/settings.yaml",
                     f"{files}/agents/..%2F.env"):
            with self.subTest(path=path):
                response = client.put(path, json={"text": "x", "revision": ""}, headers=OURS)
                self.assertEqual(response.status_code, 404)

    def test_competitors_and_model_are_saved_through_the_same_checks(self):
        client = self.client()
        shown = client.get("/api/settings").json()
        four = [{**shown["competitors"]["items"][0], "name": f"Co {n}"} for n in range(4)]
        body = {"competitors": four, "revision": shown["competitors"]["revision"]}
        refused = client.put("/api/settings/competitors", json=body, headers=OURS)
        self.assertEqual(refused.status_code, 400)
        self.assertIn("at most 3", refused.json()["detail"])
        body["competitors"] = four[:2]
        kept = client.put("/api/settings/competitors", json=body, headers=OURS)
        self.assertEqual(len(kept.json()["items"]), 2)

        values = {**shown["model"]["values"], "brief_searches": 500}
        body = {"values": values, "revision": shown["model"]["revision"]}
        refused = client.put("/api/settings/model", json=body, headers=OURS)
        self.assertEqual(refused.status_code, 400)
        self.assertIn("from 1 to 100", refused.json()["detail"])
        body["values"]["brief_searches"] = 15
        saved = client.put("/api/settings/model", json=body, headers=OURS).json()
        self.assertEqual(saved["values"]["brief_searches"], 15)
        self.assertEqual(client.get("/api/status").json()["model"], "claude-sonnet-5-5")
        self.assertEqual(client.post("/api/settings/model/undo", headers=OURS).json()["values"],
                         shown["model"]["values"])


if __name__ == "__main__":
    unittest.main()
