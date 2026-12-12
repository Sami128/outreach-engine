"""Tests for the hosted web edition (server/hosted.py) through its real HTTP routes.

No network port is opened and no API is called: the Anthropic SDK is replaced by a
fake that records which key it was built with, and each model call replays the demo
provider's scripted answer. What is checked is what the public demo promises: shared
data that no visitor can change for others, private copies, the owner's daily cap and
small runs, a visitor's own key that is used and never returned, and Google kept off.
"""

import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import anthropic
from fastapi.testclient import TestClient

from server.app import CLIENT_HEADER, SESSION_HEADER, create_app
from server.hosted import HostedConfig
from src import settings as settings_module
from src.llm import LLMError, create_client, credentials
from src.llm.anthropic_client import AnthropicClient
from src.llm.demo_client import DemoClient
from src.settings import LLMSettings

PROJECT = settings_module._ORIGINAL_ROOT
SEED = PROJECT / "demo-data"  # what the hosted server starts from (see server/__main__.py)
OWNER_KEY = "sk-ant-owner-" + "o" * 40
VISITOR_KEY = "sk-ant-visitor-" + "v" * 40


class FakeSDK:
    """Stands in for anthropic.Anthropic and remembers the key it was given."""

    built: list[str | None] = []

    def __init__(self, api_key=None, **_kwargs):
        self.api_key = api_key
        FakeSDK.built.append(api_key)


class HostedTestCase(unittest.TestCase):
    runs_per_day = 5

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name)
        FakeSDK.built = []
        self.calls: list[dict] = []
        self.gate: threading.Event | None = None

        def fake_complete(client, request):
            self.calls.append(
                {
                    "model": client.model,
                    "effort": client.effort,
                    "searches": client.web_search_max_uses,
                    "fetches": client.web_fetch_max_uses,
                    "key": client._client.api_key,
                    "user": request.user,
                }
            )
            if self.gate is not None:
                self.gate.wait(5)
            return DemoClient(client.model).complete(request)

        patches = [
            mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": OWNER_KEY, "MARKETING_ENGINE_DEMO_DELAY": "0"}),
            mock.patch.object(anthropic, "Anthropic", FakeSDK),
            mock.patch.object(AnthropicClient, "complete", fake_complete),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(settings_module.disable_workspaces)
        self.addCleanup(credentials.require_explicit_key, False)

        self.config = HostedConfig(
            seed_root=SEED, state_dir=self.state, owner_runs_per_day=self.runs_per_day
        )
        self.app = create_app(hosted=self.config)
        self.http = TestClient(self.app)

    # helpers

    def headers(self, sid="a" * 32):
        found = {CLIENT_HEADER: "1"}
        if sid:
            found[SESSION_HEADER] = sid
        return found

    def get(self, path, sid="a" * 32):
        return self.http.get(path, headers=self.headers(sid))

    def send(self, method, path, body=None, sid="a" * 32):
        return self.http.request(method, path, json=body, headers=self.headers(sid))

    def finish(self, run_id, sid="a" * 32):
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            answer = self.get(f"/api/runs/{run_id}", sid).json()
            if answer["status"] != "running":
                return answer
            time.sleep(0.02)
        self.fail("the run did not finish")

    def brand_file(self, sid="a" * 32):
        files = self.get("/api/settings", sid).json()["brand_brain"]
        return next(f for f in files if f["name"] == "voice-guide.md")


class SharedDataTests(HostedTestCase):
    def test_everyone_starts_on_the_owners_data(self):
        status = self.get("/api/status").json()
        self.assertEqual(status["hosted"]["workspace"], "shared")
        self.assertEqual(status["hosted"]["owner_runs"]["left"], 5)
        self.assertEqual(status["api_key"], "configured")
        dashboard = self.get("/api/dashboard").json()
        self.assertEqual(dashboard["leads_file"]["count"], 5)
        self.assertTrue(self.get("/api/briefs").json()["briefs"])

    def test_a_change_makes_a_private_copy_that_no_one_else_sees(self):
        original = self.brand_file()
        saved = self.send(
            "PUT", "/api/settings/files/brand-brain/voice-guide.md",
            {"text": "# My own voice\n- Avoid: jargon\n", "revision": original["revision"]},
        )
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertEqual(self.get("/api/status").json()["hosted"]["workspace"], "private")
        self.assertIn("My own voice", self.brand_file()["text"])
        # Another visitor, and the shared folder itself, still have the original.
        self.assertEqual(self.brand_file("b" * 32)["text"], original["text"])
        shared = self.state / "shared" / "brand-brain" / "voice-guide.md"
        self.assertEqual(shared.read_text(), original["text"])

    def test_going_back_to_the_original_data_deletes_the_copy(self):
        original = self.brand_file()
        self.send(
            "PUT", "/api/settings/files/brand-brain/voice-guide.md",
            {"text": "changed\n", "revision": original["revision"]},
        )
        answer = self.send("POST", "/api/session/reset").json()
        self.assertEqual(answer["workspace"], "shared")
        self.assertEqual(self.brand_file()["text"], original["text"])
        self.assertFalse((self.state / "workspaces" / ("a" * 32)).exists())

    def test_a_change_without_a_session_is_refused(self):
        answer = self.send("POST", "/api/leads/files", {"name": "x.csv", "content": "a"}, sid=None)
        self.assertEqual(answer.status_code, 400)
        self.assertEqual(list((self.state / "workspaces").iterdir()), [])

    def test_a_malformed_session_id_never_names_a_folder(self):
        answer = self.send("POST", "/api/leads/files", {"name": "x.csv", "content": "a"}, sid="../../etc")
        self.assertEqual(answer.status_code, 400)

    def test_changes_still_need_the_apps_own_header(self):
        answer = self.http.post("/api/session/reset", headers={SESSION_HEADER: "a" * 32})
        self.assertEqual(answer.status_code, 403)

    def test_any_host_is_answered_unless_public_hosts_are_named(self):
        self.assertEqual(self.http.get("/api/status", headers={"host": "demo.example"}).status_code, 200)
        settings_module.disable_workspaces()
        named = create_app(hosted=HostedConfig(
            seed_root=SEED, state_dir=self.state / "two", public_hosts=("demo.example",)
        ))
        client = TestClient(named)
        self.assertEqual(client.get("/api/status", headers={"host": "demo.example"}).status_code, 200)
        self.assertEqual(client.get("/api/status", headers={"host": "evil.example"}).status_code, 403)


class OwnerKeyTests(HostedTestCase):
    def test_a_run_on_the_owners_key_is_small_and_counted(self):
        started = self.send("POST", "/api/runs", {"agent": "competitive_brief", "competitor": "Siege Media"})
        self.assertEqual(started.status_code, 200, started.text)
        result = self.finish(started.json()["id"])
        self.assertEqual(result["status"], "complete", result)
        call = self.calls[0]
        self.assertEqual(call["key"], OWNER_KEY)
        self.assertEqual(call["model"], "claude-haiku-5-5")
        self.assertEqual(call["effort"], "low")
        self.assertEqual(call["searches"], 3)
        self.assertIn("Siege Media", call["user"])
        self.assertNotIn("Animalz", call["user"])
        self.assertNotIn("<previous_brief>", call["user"])
        self.assertEqual(self.get("/api/status").json()["hosted"]["owner_runs"]["left"], 4)

    def test_a_lead_run_on_the_owners_key_drafts_one_lead(self):
        started = self.send("POST", "/api/runs", {"agent": "lead_followup"})
        self.assertEqual(started.status_code, 200, started.text)
        self.assertEqual(self.finish(started.json()["id"])["status"], "complete")
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.calls[0]["searches"], 2)

    def test_an_unknown_competitor_is_refused_before_a_run_is_counted(self):
        answer = self.send("POST", "/api/runs", {"agent": "competitive_brief", "competitor": "Nobody"})
        self.assertEqual(answer.status_code, 400)
        self.assertEqual(self.get("/api/status").json()["hosted"]["owner_runs"]["left"], 5)

    def test_only_one_owner_run_is_in_flight_across_visitors(self):
        self.gate = threading.Event()
        first = self.send("POST", "/api/runs", {"agent": "lead_followup"}, sid="a" * 32)
        self.assertEqual(first.status_code, 200)
        second = self.send("POST", "/api/runs", {"agent": "lead_followup"}, sid="b" * 32)
        self.assertEqual(second.status_code, 409)
        self.gate.set()
        self.finish(first.json()["id"], "a" * 32)

    def test_the_owners_key_is_not_in_the_environment_and_never_sent_to_the_page(self):
        self.assertNotIn("ANTHROPIC_API_KEY", os.environ)
        for path in ("/api/status", "/api/settings", "/api/dashboard", "/api/google"):
            self.assertNotIn("sk-ant", self.get(path).text, path)

    def test_a_client_cannot_be_built_without_an_explicit_key(self):
        with self.assertRaises(LLMError):
            create_client(LLMSettings())


class DailyCapTests(HostedTestCase):
    runs_per_day = 2

    def test_runs_stop_when_todays_are_used_up(self):
        for _ in range(2):
            started = self.send("POST", "/api/runs", {"agent": "lead_followup"})
            self.assertEqual(started.status_code, 200)
            self.finish(started.json()["id"])
        refused = self.send("POST", "/api/runs", {"agent": "lead_followup"}, sid="c" * 32)
        self.assertEqual(refused.status_code, 429)
        self.assertIn("used up", refused.json()["detail"])
        self.assertEqual(self.get("/api/status").json()["hosted"]["owner_runs"]["left"], 0)

    def test_the_count_survives_a_restart_on_the_same_day(self):
        started = self.send("POST", "/api/runs", {"agent": "lead_followup"})
        self.finish(started.json()["id"])
        settings_module.disable_workspaces()
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": OWNER_KEY}):
            again = TestClient(create_app(hosted=self.config))
        status = again.get("/api/status", headers=self.headers()).json()
        self.assertEqual(status["hosted"]["owner_runs"]["left"], 1)


class VisitorKeyTests(HostedTestCase):
    def test_a_visitors_key_pays_for_full_runs_and_is_never_returned(self):
        stored = self.send("PUT", "/api/session/key", {"key": VISITOR_KEY})
        self.assertEqual(stored.status_code, 200)
        self.assertTrue(stored.json()["visitor_key"])
        self.assertNotIn(VISITOR_KEY, stored.text)

        started = self.send("POST", "/api/runs", {"agent": "competitive_brief"})
        self.finish(started.json()["id"])
        call = self.calls[0]
        self.assertEqual(call["key"], VISITOR_KEY)
        self.assertEqual(call["model"], "claude-sonnet-5-5")  # the settings file's own model
        for name in ("Animalz", "Siege Media", "Grow and Convert"):
            self.assertIn(name, call["user"])
        self.assertEqual(self.get("/api/status").json()["hosted"]["owner_runs"]["left"], 5)
        for path in ("/api/status", "/api/settings", f"/api/runs/{started.json()['id']}"):
            self.assertNotIn(VISITOR_KEY, self.get(path).text, path)

    def test_a_key_belongs_to_one_session_only(self):
        self.send("PUT", "/api/session/key", {"key": VISITOR_KEY})
        other = self.get("/api/status", sid="b" * 32).json()
        self.assertFalse(other["hosted"]["visitor_key"])
        started = self.send("POST", "/api/runs", {"agent": "lead_followup"}, sid="b" * 32)
        self.finish(started.json()["id"], "b" * 32)
        self.assertEqual(self.calls[0]["key"], OWNER_KEY)

    def test_a_key_can_be_removed(self):
        self.send("PUT", "/api/session/key", {"key": VISITOR_KEY})
        self.assertFalse(self.send("DELETE", "/api/session/key").json()["visitor_key"])

    def test_something_that_is_not_a_key_is_refused(self):
        answer = self.send("PUT", "/api/session/key", {"key": "hello"})
        self.assertEqual(answer.status_code, 400)


class GoogleOffTests(HostedTestCase):
    def test_google_is_off_and_says_why(self):
        status = self.get("/api/google").json()
        self.assertEqual(status["setup"], "missing")
        self.assertTrue(status["hosted"])
        self.assertEqual(self.send("POST", "/api/google/connect").status_code, 400)
        self.assertEqual(
            self.send("POST", "/api/google/sheets/import", {"link": "https://docs.google.com/x"}).status_code,
            403,
        )
        self.assertEqual(self.send("POST", "/api/batches/x.md/gmail/1").status_code, 403)


class EventStreamTests(HostedTestCase):
    def test_a_hosted_run_can_be_followed_as_a_stream(self):
        started = self.send("POST", "/api/runs", {"agent": "lead_followup"})
        run_id = started.json()["id"]
        self.finish(run_id)
        with self.http.stream("GET", f"/api/runs/{run_id}/events") as stream:
            events = [json.loads(line[6:]) for line in stream.iter_lines() if line.startswith("data: ")]
        self.assertEqual(events[0]["type"], "started")
        self.assertEqual(events[-1]["type"], "finished")


if __name__ == "__main__":
    unittest.main()
