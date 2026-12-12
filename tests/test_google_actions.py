"""Tests for what the pages ask Google for: importing a sheet as a leads file, and
putting a reviewed draft in Gmail. Google is a stand-in throughout."""

import datetime as dt
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from server import batches, gmail_drafts, google_actions, reviewed
from server.app import CLIENT_HEADER, create_app
from src import settings as settings_module
from src.google_link.connector import ConnectorError
from src.google_link.service import DemoGoogleLink, NotConnected
from src.leads import Lead, load_contacts, render_lead

SHEET = "https://docs.google.com/spreadsheets/d/1AbCdEfGhIjKlMnOpQrStUvWxYz012345/edit"
OURS = {CLIENT_HEADER: "1"}
LEADS = (
    "Name,Company,Role,Source,Notes,Email\n"
    "Marcus Webb,Fieldstone,Head of Growth,LinkedIn DM,Asked about the homepage,"
    "marcus@fieldstone.example\n"
    "Lena Fischer,Coastline HR,Founder,Pitch night,,not an address\n"
)
BATCH = """# Lead Follow-Ups - 2026-12-08

- **Leads processed:** 2 of 2
- **Leads file:** data/leads.csv
- **Status:** drafts for review. Nothing was sent.

---

## 1. Marcus Webb, Fieldstone (Head of Growth)

ICP Match: Partial. A reason.

Subject: Your homepage question

Hi Marcus - thanks for your message.

---

## 2. Lena Fischer, Coastline HR (Founder)

ICP Match: Yes. A reason.

Subject: After the raise

Hi Lena - congratulations.

---

*Generated 2026-12-08 by Marketing Engine with claude-sonnet-5-5. 2 leads. Drafts only.*
"""
NAME = "lead-followups-2026-12-08.md"


class FakeGoogle:
    """Records what it is asked to do and answers like Gmail would.

    With ``hold`` set, each call waits inside Gmail until the test lets it go.
    """

    def __init__(self, fails=None, hold=None):
        self.drafts = []
        self.fails = fails
        self.hold = hold
        self.inside = threading.Event()

    def create_draft(self, subject, body, to=""):
        if self.fails:
            raise self.fails
        self.drafts.append({"subject": subject, "body": body, "to": to})
        number = len(self.drafts)
        self.inside.set()
        if self.hold:
            self.hold.wait(5)
        return {"id": f"r-{number}", "url": f"https://mail.google.com/mail/u/0/#drafts/{number}"}


class LiveSheets(DemoGoogleLink):
    """The made-up sheet, read the way the live link reads a real one."""

    demo = False


class Sandbox(unittest.TestCase):
    Refused = google_actions.ActionError

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.data, self.outputs = self.root / "data", self.root / "outputs"
        self.data.mkdir()
        self.outputs.mkdir()
        (self.data / "leads.csv").write_text(LEADS)
        (self.outputs / NAME).write_text(BATCH)
        paths = {"DATA_DIR": self.data, "LEADS_FILE": self.data / "leads.csv",
                 "OUTPUTS_DIR": self.outputs, "ENV_FILE": self.root / ".env"}
        for name, path in paths.items():
            patcher = mock.patch.object(settings_module, name, path)
            patcher.start()
            self.addCleanup(patcher.stop)

    def tick(self, number):
        key, _ = batches.tickable(NAME)
        reviewed.mark(key, number, True)
        return key


class SheetImportTests(Sandbox):
    def test_a_sheet_becomes_a_new_leads_file_that_passes_the_usual_checks(self):
        google = LiveSheets()
        google.connect()
        today = dt.date.today().isoformat()
        first = google_actions.import_sheet(google, SHEET, None)
        second = google_actions.import_sheet(google, SHEET, "Leads")
        self.assertEqual(first["name"], f"google-sheet-{today}.csv")
        self.assertEqual(second["name"], f"google-sheet-{today}-2.csv")
        self.assertEqual((first["count"], first["blank_notes"], first["cut_off"]), (3, 1, False))
        contacts = load_contacts(self.data / first["name"])
        self.assertEqual(contacts[0][1], "dana@northwind.example")
        self.assertEqual(contacts[1][0].company, "Lumen Ledger")

    def test_rows_are_written_as_csv_with_blanks_dropped_and_short_rows_padded(self):
        rows = [["Name", "Notes", "Extra"], ["", " ", ""], ["Ada", 'said "hi", twice'], []]
        self.assertEqual(
            google_actions.rows_to_csv(rows),
            'Name,Notes,Extra\nAda,"said ""hi"", twice",\n',
        )

    def test_a_sheet_that_cannot_be_used_is_refused_with_the_reason(self):
        google = DemoGoogleLink()
        cases = (
            (SHEET, 409, "not connected"),  # before connecting
            ("my leads", 400, "does not look like a Google Sheets link"),
        )
        for link, status, said in cases:
            with self.subTest(link=link), self.assertRaises(google_actions.ActionError) as caught:
                google_actions.import_sheet(google, link, None)
            self.assertEqual(caught.exception.status, status)
            self.assertIn(said, str(caught.exception))

        google.connect()
        bad_shapes = (
            ([["Name", "Company"], ["Ada", "Engines"]], "That tab needs the columns"),
            ([], "That tab is empty"),
            ([["Name", "Company", "Role", "Source", "Notes"]], "That tab has no leads in it"),
        )
        for rows, said in bad_shapes:
            with mock.patch.object(google, "read_sheet", return_value=rows):
                with self.subTest(said=said), self.assertRaisesRegex(self.Refused, said):
                    google_actions.import_sheet(google, SHEET, None)
        refused = ConnectorError("The caller does not have permission", 403)
        with mock.patch.object(google, "read_sheet", side_effect=refused):
            with self.assertRaises(google_actions.ActionError) as caught:
                google_actions.import_sheet(google, SHEET, None)
        self.assertEqual(caught.exception.status, 502)
        self.assertEqual(sorted(path.name for path in self.data.iterdir()), ["leads.csv"])

    def test_a_demo_import_is_filed_apart_from_real_ones(self):
        google = DemoGoogleLink()
        google.connect()
        saved = google_actions.import_sheet(google, SHEET, None)
        self.assertEqual(saved["name"], f"demo-google-sheet-{dt.date.today().isoformat()}.csv")
        self.assertEqual(saved["count"], 3)

    def test_only_files_that_came_from_google_are_removed_on_disconnect(self):
        real = ["google-sheet-2026-12-09-2.csv", "google-sheet-2026-12-09.csv"]
        for name in (*real, "demo-google-sheet-2026-12-09.csv", "mine.csv"):
            (self.data / name).write_text(LEADS)
        # Disconnecting the demo stand-in removes the demo's files and no real import.
        self.assertEqual(
            google_actions.delete_imports(demo=True), ["demo-google-sheet-2026-12-09.csv"]
        )
        left = sorted(path.name for path in self.data.iterdir())
        self.assertEqual(left, [*real, "leads.csv", "mine.csv"])
        self.assertEqual(google_actions.delete_imports(), real)
        left = sorted(path.name for path in self.data.iterdir())
        self.assertEqual(left, ["leads.csv", "mine.csv"])


class EmailColumnTests(Sandbox):
    def test_the_email_column_is_read_but_never_reaches_the_model(self):
        contacts = load_contacts(self.data / "leads.csv")
        self.assertEqual([email for _, email in contacts],
                         ["marcus@fieldstone.example", "not an address"])
        self.assertIsInstance(contacts[0][0], Lead)
        self.assertNotIn("fieldstone.example", render_lead(contacts[0][0]))
        self.assertNotIn("email", [field.lower() for field in Lead.__dataclass_fields__])
        (self.data / "plain.csv").write_text("Name,Company,Role,Source,Notes\nAda,E,CTO,Meetup,\n")
        self.assertEqual(load_contacts(self.data / "plain.csv")[0][1], "")

    def test_a_recipient_is_only_used_when_it_is_surely_the_right_person(self):
        find = google_actions.recipient
        self.assertEqual(find("data/leads.csv", 1, "Marcus Webb"), "marcus@fieldstone.example")
        self.assertEqual(find("data/leads.csv", 2, "Lena Fischer"), "")  # not an address
        self.assertEqual(find("data/leads.csv", 1, "Someone Else"), "")  # the file has changed
        self.assertEqual(find("data/leads.csv", 9, "Marcus Webb"), "")
        self.assertEqual(find("data/gone.csv", 1, "Marcus Webb"), "")
        self.assertEqual(find("../outside/leads.txt", 1, "Marcus Webb"), "")
        self.assertEqual(find("", 1, "Marcus Webb"), "")


class GmailDraftTests(Sandbox):
    def test_only_a_reviewed_draft_goes_to_gmail_and_only_once(self):
        google = FakeGoogle()
        with self.assertRaisesRegex(google_actions.ActionError, "Tick Reviewed"):
            google_actions.save_draft(google, NAME, 1, [])
        self.assertEqual(google.drafts, [])

        key = self.tick(1)
        saved = google_actions.save_draft(google, NAME, 1, [])
        self.assertEqual(google.drafts, [{
            "subject": "Your homepage question",
            "body": "Hi Marcus - thanks for your message.",
            "to": "marcus@fieldstone.example",
        }])
        self.assertEqual((saved["already"], saved["has_recipient"]), (False, True))
        self.assertEqual(saved["url"], "https://mail.google.com/mail/u/0/#drafts/1")

        again = google_actions.save_draft(google, NAME, 1, [])
        self.assertEqual((again["already"], again["id"]), (True, saved["id"]))
        self.assertEqual(len(google.drafts), 1)
        self.assertNotIn("fieldstone.example", (self.outputs / gmail_drafts.FILE_NAME).read_text())
        self.assertEqual(batches.read(NAME, [])["gmail"], gmail_drafts.for_batch(key))

    def test_two_clicks_at_once_still_make_one_draft(self):
        self.tick(1)
        google = FakeGoogle(hold=threading.Event())
        results = []
        clicks = [
            threading.Thread(
                target=lambda: results.append(google_actions.save_draft(google, NAME, 1, []))
            )
            for _ in range(2)
        ]
        # Even if a check below fails, both clicks must finish before this test's temporary
        # folders are put away, or a late one would write into the real outputs folder.
        self.addCleanup(lambda: [click.join(5) for click in clicks if click.ident])
        self.addCleanup(google.hold.set)
        clicks[0].start()
        self.assertTrue(google.inside.wait(5))  # the first click is now waiting on Gmail
        clicks[1].start()
        clicks[1].join(0.2)  # time for the second to reach Gmail too, if nothing stopped it
        self.assertEqual(len(google.drafts), 1)
        google.hold.set()
        for click in clicks:
            click.join(5)
        self.assertEqual(len(google.drafts), 1)
        self.assertEqual(sorted(result["already"] for result in results), [False, True])
        self.assertEqual({result["id"] for result in results}, {"r-1"})

    def test_a_lead_without_a_usable_address_gets_a_draft_with_no_recipient(self):
        google = FakeGoogle()
        self.tick(2)
        saved = google_actions.save_draft(google, NAME, 2, [])
        self.assertEqual((google.drafts[0]["to"], saved["has_recipient"]), ("", False))

    def test_refusals_carry_the_right_status_and_nothing_is_recorded(self):
        self.tick(1)
        cases = (
            (FakeGoogle(), "nope.md", 1, 404),
            (FakeGoogle(), NAME, 7, 400),
            (FakeGoogle(NotConnected("Google is not connected.")), NAME, 1, 409),
            (FakeGoogle(ConnectorError("Insufficient permission", 403)), NAME, 1, 502),
        )
        for google, name, number, status in cases:
            with self.subTest(status=status), self.assertRaises(self.Refused) as caught:
                google_actions.save_draft(google, name, number, [])
            self.assertEqual(caught.exception.status, status)
        self.assertFalse((self.outputs / gmail_drafts.FILE_NAME).exists())


class GoogleRouteTests(Sandbox):
    def client(self):
        return TestClient(create_app(demo=True), base_url="http://127.0.0.1:8000")

    def test_the_demo_link_can_be_driven_end_to_end_through_the_routes(self):
        client = self.client()
        # Demo mode keeps its outputs in a "demo" folder under wherever outputs go. That
        # must be inside this test's temporary folder before anything is written there.
        demo_outputs = settings_module.OUTPUTS_DIR
        self.assertEqual(demo_outputs, self.outputs / "demo")
        demo_outputs.mkdir(parents=True, exist_ok=True)
        (demo_outputs / NAME).write_text(BATCH)

        self.assertEqual(client.get("/api/google").json()["state"], "disconnected")
        self.assertEqual(client.post("/api/google/connect").status_code, 403)
        connected = client.post("/api/google/connect", headers=OURS).json()
        self.assertEqual((connected["state"], connected["demo"]), ("connected", True))

        body = {"link": SHEET, "tab": None}
        self.assertEqual(client.post("/api/google/sheets/import", json=body).status_code, 403)
        imported = client.post("/api/google/sheets/import", json=body, headers=OURS)
        self.assertEqual(imported.status_code, 201)
        name = imported.json()["name"]
        self.assertTrue(name.startswith("demo-google-sheet-"))
        (self.data / "google-sheet-2026-12-01.csv").write_text(LEADS)  # a real, earlier import
        self.assertEqual(client.get(f"/api/leads/files/{name}").json()["count"], 3)
        bad = client.post("/api/google/sheets/import", json={"link": "x"}, headers=OURS)
        self.assertEqual(bad.status_code, 400)

        gmail = f"/api/batches/{NAME}/gmail/1"
        self.assertEqual(client.post(gmail).status_code, 403)
        refused = client.post(gmail, headers=OURS)
        self.assertEqual(refused.status_code, 400)
        self.assertIn("Tick Reviewed", refused.json()["detail"])
        tick = f"/api/batches/{NAME}/reviewed/1"
        client.put(tick, json={"reviewed": True}, headers=OURS)
        saved = client.post(gmail, headers=OURS)
        self.assertEqual((saved.status_code, saved.json()["already"]), (200, False))
        self.assertIn("1", client.get(f"/api/batches/{NAME}").json()["gmail"])

        gone = client.post("/api/google/disconnect", json={"delete_imports": True}, headers=OURS)
        self.assertEqual(gone.json()["removed"], [name])
        self.assertTrue((self.data / "google-sheet-2026-12-01.csv").is_file())
        self.assertEqual(gone.json()["status"]["state"], "disconnected")
        self.assertEqual(client.post(f"/api/batches/{NAME}/gmail/2", headers=OURS).status_code, 400)


if __name__ == "__main__":
    unittest.main()
