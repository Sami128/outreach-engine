"""Tests for the Google link. Nothing here signs in or reaches Google: the sign-in
and the network call are replaced with stand-ins."""

import contextlib
import io
import json
import re
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import requests

from src.google_link import auth, check, connector

SHEET = "https://docs.google.com/spreadsheets/d/1AbCdEfGhIjKlMnOpQrStUvWxYz012345/edit?gid=0#gid=0"
SHEET_ID = "1AbCdEfGhIjKlMnOpQrStUvWxYz012345"
TOKEN = "ya29.a-secret-access-token"


class FakeResponse:
    def __init__(self, body, status=200, content_type="application/json; charset=UTF-8"):
        self.text = body if isinstance(body, str) else json.dumps(body)
        self.status_code = status
        self.headers = {"content-type": content_type}


def answer(result):
    return FakeResponse({"jsonrpc": "2.0", "id": 1, "result": result})


class ConnectorTests(unittest.TestCase):
    def test_a_sheet_s_id_comes_from_its_link_or_is_taken_as_given(self):
        self.assertEqual(connector.spreadsheet_id(SHEET), SHEET_ID)
        self.assertEqual(connector.spreadsheet_id(f"  {SHEET_ID} "), SHEET_ID)
        second_account = f"https://docs.google.com/spreadsheets/u/1/d/{SHEET_ID}/edit#gid=0"
        self.assertEqual(connector.spreadsheet_id(second_account), SHEET_ID)
        for bad in ("", "https://example.com/doc", "my leads", "https://docs.google.com/"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                connector.spreadsheet_id(bad)

    def test_only_the_two_allowed_tools_are_ever_sent(self):
        self.assertEqual(
            connector.ALLOWED_TOOLS,
            {connector.SHEETS_URL: {"get_values"}, connector.GMAIL_URL: {"create_draft"}},
        )
        refused = (
            (connector.GMAIL_URL, "send_message"), (connector.GMAIL_URL, "reply"),
            (connector.GMAIL_URL, "forward"), (connector.GMAIL_URL, "update_draft"),
            (connector.GMAIL_URL, "get_values"), (connector.SHEETS_URL, "update_values"),
            (connector.SHEETS_URL, "create_draft"),
            ("https://elsewhere.example/mcp", "create_draft"),
        )
        with mock.patch.object(connector.requests, "post") as post:
            for url, tool in refused:
                with self.subTest(tool=tool), self.assertRaises(ValueError):
                    connector.call_tool(url, tool, {}, TOKEN)
            post.assert_not_called()

    def test_a_call_carries_the_token_and_returns_the_tools_output(self):
        draft = {"id": "r-1", "viewUrl": "https://mail.google.com/mail/#drafts?compose=1"}
        with mock.patch.object(connector.requests, "post") as post:
            post.return_value = answer({"structuredContent": draft, "content": []})
            got = connector.call_tool(connector.GMAIL_URL, "create_draft", {"subject": "Hi"}, TOKEN)
        self.assertEqual(got, draft)
        sent = post.call_args
        self.assertEqual(sent.args[0], connector.GMAIL_URL)
        self.assertEqual(sent.kwargs["headers"]["authorization"], f"Bearer {TOKEN}")
        params = sent.kwargs["json"]["params"]
        self.assertEqual(params, {"name": "create_draft", "arguments": {"subject": "Hi"}})
        self.assertEqual(sent.kwargs["json"]["method"], "tools/call")

    def test_an_answer_is_read_as_json_or_as_an_event_stream_and_from_either_place(self):
        message = {"jsonrpc": "2.0", "id": 1, "result": {"ok": True}}
        self.assertEqual(connector.parse_body(json.dumps(message), "application/json"), message)
        stream = f"event: message\ndata: {json.dumps(message)}\n\n"
        self.assertEqual(connector.parse_body(stream, "text/event-stream"), message)
        self.assertIsNone(connector.parse_body("<html>", "text/html"))
        packed = {"content": [{"type": "text", "text": json.dumps({"id": "r-1"})}]}
        self.assertEqual(connector.payload(packed), {"id": "r-1"})
        words = {"content": [{"type": "text", "text": "plain"}]}
        self.assertEqual(connector.payload(words), "plain")

    def test_rows_are_read_whatever_form_google_gives_them(self):
        plain = {"range": "A1:C3", "values": [["Name", "Company"], ["Ada", "Engines", 7], []]}
        self.assertEqual(connector.rows(plain), [["Name", "Company"], ["Ada", "Engines", "7"], []])
        typed = {"values": [
            {"values": [{"stringValue": "Name"}, {"stringValue": "Notes"}]},
            {"values": [{"stringValue": "Ada"}, {"nullValue": None}, {"numberValue": 2.0},
                        {"boolValue": True}]},
        ]}
        self.assertEqual(connector.rows(typed), [["Name", "Notes"], ["Ada", "", "2", "TRUE"]])
        for empty in ({}, {"range": "A1:Z200"}, {"values": None}, "not a range", None):
            with self.subTest(empty=empty):
                self.assertEqual(connector.rows(empty), [])

    def test_a_refusal_keeps_googles_words_and_a_network_failure_keeps_nothing_secret(self):
        refused = {"content": [{"type": "text", "text": "The caller does not have permission"}],
                   "isError": True}
        with mock.patch.object(connector.requests, "post") as post:
            post.return_value = FakeResponse({"id": 1, "jsonrpc": "2.0", "result": refused}, 403)
            with self.assertRaises(connector.ConnectorError) as caught:
                connector.call_tool(connector.SHEETS_URL, "get_values", {}, TOKEN)
            self.assertEqual(caught.exception.status, 403)
            self.assertIn("does not have permission", str(caught.exception))

            post.return_value = answer({"content": [{"type": "text", "text": "Not found"}],
                                        "isError": True})
            with self.assertRaisesRegex(connector.ConnectorError, "Not found"):
                connector.call_tool(connector.SHEETS_URL, "get_values", {}, TOKEN)

            post.side_effect = requests.ConnectionError(f"failed with Bearer {TOKEN}")
            with self.assertRaises(connector.ConnectorError) as caught:
                connector.call_tool(connector.SHEETS_URL, "get_values", {}, TOKEN)
            self.assertNotIn(TOKEN, str(caught.exception))
            self.assertIsNone(caught.exception.__cause__)


class SignInFileTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def write(self, name, kind="installed"):
        path = self.dir / name
        path.write_text(json.dumps({kind: {"client_id": "x", "client_secret": "GOCSPX-secret"}}))
        return path

    def test_the_sign_in_file_is_found_under_either_name(self):
        with self.assertRaisesRegex(auth.SignInError, "No Google sign-in file"):
            auth.find_client_file(self.dir)
        downloaded = self.write("client_secret_123.apps.googleusercontent.com.json")
        self.assertEqual(auth.find_client_file(self.dir), downloaded)
        self.write("client_secret_456.apps.googleusercontent.com.json")
        with self.assertRaisesRegex(auth.SignInError, "2 client_secret files"):
            auth.find_client_file(self.dir)
        named = self.write("google-client.json")
        self.assertEqual(auth.find_client_file(self.dir), named)

    def test_a_file_for_the_wrong_kind_of_client_is_refused_without_echoing_it(self):
        auth.check_client_file(self.write("google-client.json"))
        web = self.write("web.json", kind="web")
        with self.assertRaisesRegex(auth.SignInError, "Desktop app") as caught:
            auth.check_client_file(web)
        self.assertNotIn("GOCSPX", str(caught.exception))
        broken = self.dir / "broken.json"
        broken.write_text("{not json GOCSPX-secret")
        with self.assertRaises(auth.SignInError) as caught:
            auth.check_client_file(broken)
        self.assertNotIn("GOCSPX", str(caught.exception))

    def test_the_tab_google_sends_you_back_to_says_where_to_look_next(self):
        client_file = self.write("google-client.json")
        flow = mock.Mock()
        with (
            mock.patch(
                "google_auth_oauthlib.flow.InstalledAppFlow.from_client_secrets_file",
                return_value=flow,
            ),
            mock.patch.dict("os.environ"),
        ):
            auth.sign_in(client_file, [auth.SHEETS_READ])
            auth.sign_in(client_file, [auth.SHEETS_READ], done_message="Back to the app.")
        shown = [call.kwargs["success_message"] for call in flow.run_local_server.call_args_list]
        self.assertIn("look at the terminal", shown[0])
        self.assertEqual(shown[1], "Back to the app.")

    def test_what_was_granted_can_be_less_than_what_was_asked(self):
        partial = mock.Mock(granted_scopes=[auth.SHEETS_READ], scopes=[auth.SHEETS_READ, "x"])
        self.assertEqual(auth.granted(partial), {auth.SHEETS_READ})
        older = mock.Mock(granted_scopes=None, scopes=[auth.GMAIL_DRAFTS_ONLY])
        self.assertEqual(auth.granted(older), {auth.GMAIL_DRAFTS_ONLY})
        nothing = mock.Mock(granted_scopes=[], scopes=[auth.SHEETS_READ])
        self.assertEqual(auth.granted(nothing), set())  # empty means none, not "all asked"
        spaced = mock.Mock(granted_scopes=f"{auth.SHEETS_READ} openid")
        self.assertEqual(auth.granted(spaced), {auth.SHEETS_READ, "openid"})


class CheckRunTests(unittest.TestCase):
    """The whole check, start to finish, against a stand-in for Google."""

    VALUES = {"range": "A1:Z200", "values": [
        ["Name", "Company", "Role", "Source", "Notes"],
        ["Priya Private", "Secret Co", "CEO", "Meetup", "A confidential note"],
    ]}

    def run_check(self, argv, granted, replies):
        credentials = mock.Mock(granted_scopes=list(granted), token=TOKEN)
        tools = [{"name": "get_values"}, {"name": "create_draft"}, {"name": "send_message"}]

        def post(url, json=None, headers=None, timeout=None):
            if json["method"] == "tools/list":
                return answer({"tools": tools})
            return replies[json["params"]["name"]]

        out = io.StringIO()
        with (
            mock.patch.object(connector.requests, "post", side_effect=post) as posted,
            mock.patch.object(auth, "find_client_file", return_value=Path("google-client.json")),
            mock.patch.object(auth, "sign_in", return_value=credentials) as sign_in,
            contextlib.redirect_stdout(out),
        ):
            code = check.main(argv)
        return code, out.getvalue(), posted, sign_in

    def test_a_full_pass_reports_shapes_but_no_cell_contents_and_no_token(self):
        draft = {"id": "r-9", "threadId": "t-9", "viewUrl": "https://mail.google.com/mail/#d/9"}
        replies = {"get_values": answer({"structuredContent": self.VALUES}),
                   "create_draft": answer({"structuredContent": draft})}
        granted = (auth.SHEETS_READ, auth.GMAIL_DRAFTS_ONLY)
        code, text, posted, sign_in = self.run_check(["--sheet", SHEET], granted, replies)
        self.assertEqual(code, 0, text)
        for expected in ("all five leads columns are in row 1 (0 other columns",
                         "1 rows below it", "optional Email column: not present",
                         "created with no recipient", "https://mail.google.com/mail/#d/9",
                         "payload in structuredContent", "row type list"):
            self.assertIn(expected, text)
        for private in ("Priya", "Secret Co", "confidential", TOKEN, SHEET_ID):
            self.assertNotIn(private, text)
        self.assertEqual(sign_in.call_args.args[1], [auth.SHEETS_READ, auth.GMAIL_DRAFTS_ONLY])
        calls = [call.kwargs["json"]["params"] for call in posted.call_args_list
                 if call.kwargs["json"]["method"] == "tools/call"]
        self.assertEqual([call["name"] for call in calls], ["get_values", "create_draft"])
        self.assertEqual(calls[0]["arguments"], {"spreadsheetId": SHEET_ID, "range": "A1:Z200"})
        self.assertNotIn("to", calls[1]["arguments"])

    def test_a_first_row_that_is_not_a_header_is_never_echoed(self):
        no_header = {"values": [
            ["Zed Example", "Madeup Co", "CEO", "zed@madeup.example", "made-up budget note"],
        ]}
        extra = {"values": [
            ["name", " Company ", "Role", "Source", "Notes", "EMAIL", "Deal with Madeup Co 40k"],
        ]}
        for values, code_wanted, said in (
            (no_header, 1, "row 1 of that tab is not the leads header"),
            (extra, 0, "all five leads columns are in row 1 (1 other columns"),
        ):
            replies = {"get_values": answer({"structuredContent": values})}
            argv = ["--sheet", SHEET, "--no-draft"]
            code, text, _, _ = self.run_check(argv, (auth.SHEETS_READ,), replies)
            self.assertEqual(code, code_wanted, text)
            self.assertIn(said, text)
            for private in ("Zed", "Madeup", "budget", "40k", "zed@"):
                self.assertNotIn(private, text)
        self.assertIn("optional Email column: present", text)

    def test_a_bad_link_or_ctrl_c_ends_the_check_cleanly(self):
        code, text, _, sign_in = self.run_check(["--sheet", "my leads sheet"], (), {})
        self.assertEqual(code, 1)
        self.assertIn("does not look like a Google Sheets link", text)
        sign_in.assert_not_called()

        out = io.StringIO()
        with (
            mock.patch.object(connector.requests, "post", return_value=answer(
                {"tools": [{"name": "get_values"}, {"name": "create_draft"}]})),
            mock.patch.object(auth, "find_client_file", return_value=Path("google-client.json")),
            mock.patch.object(auth, "sign_in", side_effect=KeyboardInterrupt),
            contextlib.redirect_stdout(out),
        ):
            code = check.main(["--sheet", SHEET])
        self.assertEqual(code, 1)
        self.assertIn("Stopped before Google sent you back", out.getvalue())
        self.assertIn("Some steps FAILED", out.getvalue())

    def test_a_missing_permission_skips_that_step_and_the_check_fails(self):
        replies = {"get_values": answer({"structuredContent": self.VALUES})}
        code, text, posted, _ = self.run_check(["--sheet", SHEET], (auth.SHEETS_READ,), replies)
        self.assertEqual(code, 1)
        self.assertIn("not allowed: create Gmail drafts (cannot send)", text)
        self.assertIn("SKIPPED  the Gmail permission was not given", text)
        names = [call.kwargs["json"]["params"].get("name") for call in posted.call_args_list]
        self.assertNotIn("create_draft", names)

    def test_the_permission_that_can_send_is_nowhere_in_the_code(self):
        _, _, _, sign_in = self.run_check(["--no-draft", "--sheet", SHEET], (), {})
        self.assertEqual(sign_in.call_args.args[1], [auth.SHEETS_READ])
        self.assertEqual(auth.SCOPES, [auth.SHEETS_READ, auth.GMAIL_DRAFTS_ONLY])
        self.assertTrue(auth.GMAIL_DRAFTS_ONLY.endswith("/gmail.drafts.create"))
        package = Path(auth.__file__).parent
        code = "".join(path.read_text() for path in package.glob("*.py"))
        permissions = set(re.findall(r"https://www\.googleapis\.com/auth/[\w.]+", code))
        self.assertEqual(permissions, set(auth.SCOPES))
        found = [word for word in ("https://mail.google.com/", "send_message", "gmail.send",
                                   "gmail.compose", "gmail.modify") if word in code]
        self.assertEqual(found, [])
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            check.parse_args(["--broader-gmail"])

    def test_a_tab_name_is_quoted_and_a_refusal_explains_the_usual_causes(self):
        self.assertEqual(check.sheet_range(None), "A1:Z200")
        self.assertEqual(check.sheet_range("Q4 'new' leads"), "'Q4 ''new'' leads'!A1:Z200")
        refused = {"content": [{"type": "text", "text": "The caller does not have permission"}],
                   "isError": True}
        replies = {"get_values": FakeResponse({"id": 1, "result": refused}, 403)}
        code, text, _, _ = self.run_check(
            ["--sheet", SHEET, "--no-draft"], (auth.SHEETS_READ,), replies
        )
        self.assertEqual(code, 1)
        self.assertIn("Use this client for an AI-powered agent", text)


class FakeKeychain:
    """Stands in for the macOS Keychain: one record, held in memory."""

    def __init__(self, record=None):
        self.record = record

    def patch(self, case):
        from src.google_link import keychain

        for name, stand_in in (("load", lambda: self.record), ("save", self._save),
                               ("clear", self._clear)):
            patcher = mock.patch.object(keychain, name, stand_in)
            patcher.start()
            case.addCleanup(patcher.stop)

    def _save(self, record):
        self.record = record

    def _clear(self):
        self.record = None


class LinkTests(unittest.TestCase):
    """The connection itself, with the Keychain, the sign-in and Google all stood in for."""

    def setUp(self):
        from src.google_link import service

        self.service = service
        self.keychain = FakeKeychain()
        self.keychain.patch(self)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.client_file = Path(tmp.name) / "google-client.json"
        self.client_file.write_text(json.dumps({"installed": {
            "client_id": "id.apps.googleusercontent.com", "client_secret": "GOCSPX-secret",
            "token_uri": "https://oauth2.googleapis.com/token"}}))
        patcher = mock.patch.object(auth, "find_client_file", return_value=self.client_file)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.link = service.GoogleLink()

    def connect(self, granted, refresh_token="1//refresh"):
        credentials = mock.Mock(granted_scopes=list(granted), refresh_token=refresh_token)
        with mock.patch.object(auth, "sign_in", return_value=credentials) as sign_in:
            self.link.connect()
            for _ in range(200):
                if self.link.status()["state"] != "connecting":
                    break
                threading.Event().wait(0.01)
        return sign_in

    def test_connecting_keeps_only_the_refresh_token_and_what_was_granted(self):
        self.assertEqual(self.link.status()["state"], "disconnected")
        sign_in = self.connect([auth.SHEETS_READ, auth.GMAIL_DRAFTS_ONLY, "openid"])
        self.assertEqual(sign_in.call_args.args[1], auth.SCOPES)
        # The app has no terminal to look at: the tab must send the owner back to Settings.
        shown = sign_in.call_args.kwargs["done_message"]
        self.assertIn("Settings page", shown)
        self.assertNotIn("terminal", shown)
        status = self.link.status()
        self.assertEqual((status["state"], status["sheets"], status["drafts"]),
                         ("connected", True, True))
        self.assertEqual(self.keychain.record["refresh_token"], "1//refresh")
        self.assertEqual(self.keychain.record["granted"], sorted(auth.SCOPES))
        self.assertNotIn("1//refresh", json.dumps(status))
        self.assertNotIn("GOCSPX", json.dumps(status))

    def test_a_partial_or_failed_sign_in_is_reported_and_nothing_false_is_kept(self):
        self.connect([auth.SHEETS_READ])
        status = self.link.status()
        self.assertEqual((status["sheets"], status["drafts"]), (True, False))
        with self.assertRaisesRegex(self.service.NotConnected, "create Gmail drafts"):
            self.link.create_draft("Hi", "Body")

        self.keychain.record = None
        self.connect([])
        self.assertIn("No permission was ticked", self.link.status()["error"])
        self.assertIsNone(self.keychain.record)
        self.connect([auth.SHEETS_READ], refresh_token=None)
        self.assertIn("lasting sign-in", self.link.status()["error"])

        cancelled = auth.SignInError("You pressed Cancel.")
        with mock.patch.object(auth, "sign_in", side_effect=cancelled):
            self.link.connect()
            for _ in range(200):
                if self.link.status()["state"] != "connecting":
                    break
                threading.Event().wait(0.01)
        status = self.link.status()
        self.assertEqual(status["state"], "disconnected")
        self.assertEqual(status["error"], "You pressed Cancel.")

    def test_a_missing_sign_in_file_is_said_up_front(self):
        with mock.patch.object(auth, "find_client_file", side_effect=auth.SignInError("No file.")):
            status = self.link.status()
            self.assertEqual((status["setup"], status["setup_message"]), ("missing", "No file."))
            with self.assertRaises(auth.SignInError):
                self.link.connect()

    def test_reading_and_drafting_use_a_renewed_token_and_only_the_two_tools(self):
        self.keychain.record = {"refresh_token": "1//refresh", "granted": sorted(auth.SCOPES)}
        values = {"values": [["Name", "Notes"], ["Ada", "Hello"]]}
        draft = {"id": "r-1", "viewUrl": "https://mail.google.com/mail/u/0/#drafts?compose=r-1"}
        replies = {"get_values": answer({"structuredContent": values}),
                   "create_draft": answer({"structuredContent": draft})}

        def post(url, json=None, headers=None, timeout=None):
            return replies[json["params"]["name"]]

        with (
            mock.patch.object(auth, "fresh_token", return_value=TOKEN) as renew,
            mock.patch.object(connector.requests, "post", side_effect=post) as posted,
        ):
            rows = self.link.read_sheet(SHEET, "Q4 leads")
            made = self.link.create_draft("Subject", "Body", "ada@engines.example")
            bare = self.link.create_draft("Subject", "Body")
        self.assertEqual(rows, [["Name", "Notes"], ["Ada", "Hello"]])
        self.assertEqual(made, {"id": "r-1", "url": draft["viewUrl"]})
        self.assertEqual(renew.call_count, 3)
        sent = [call.kwargs["json"]["params"] for call in posted.call_args_list]
        self.assertEqual(sent[0], {"name": "get_values", "arguments": {
            "spreadsheetId": SHEET_ID, "range": "'Q4 leads'!A1:Z2000"}})
        self.assertEqual(sent[1]["arguments"], {"subject": "Subject", "body": "Body",
                                                "to": ["ada@engines.example"]})
        self.assertNotIn("to", sent[2]["arguments"])
        self.assertEqual(bare["id"], "r-1")

    def test_a_link_that_does_not_point_at_gmail_is_not_passed_on(self):
        self.keychain.record = {"refresh_token": "1//refresh", "granted": sorted(auth.SCOPES)}
        odd = {"id": "r-2", "viewUrl": "https://mail.google.com.evil.example/mail/u/0/"}
        with (
            mock.patch.object(auth, "fresh_token", return_value=TOKEN),
            mock.patch.object(connector.requests, "post",
                              return_value=answer({"structuredContent": odd})),
        ):
            self.assertEqual(self.link.create_draft("S", "B"), {"id": "r-2", "url": None})

    def test_an_expired_sign_in_is_forgotten_and_disconnect_tells_google(self):
        self.keychain.record = {"refresh_token": "1//refresh", "granted": sorted(auth.SCOPES)}
        expired = auth.SignInExpired("Google no longer accepts the saved sign-in.")
        with mock.patch.object(auth, "fresh_token", side_effect=expired):
            with self.assertRaisesRegex(self.service.NotConnected, "no longer accepts"):
                self.link.read_sheet(SHEET)
        self.assertIsNone(self.keychain.record)
        self.assertEqual(self.link.status()["state"], "disconnected")

        self.keychain.record = {"refresh_token": "1//refresh", "granted": sorted(auth.SCOPES)}
        with mock.patch.object(auth, "revoke", return_value=True) as revoke:
            self.assertTrue(self.link.disconnect())
        revoke.assert_called_once_with("1//refresh")
        self.assertIsNone(self.keychain.record)
        with mock.patch.object(auth, "revoke") as revoke:
            self.assertFalse(self.link.disconnect())  # nothing to cancel
            revoke.assert_not_called()

    def test_revoking_posts_the_token_as_a_form_and_reports_what_google_said(self):
        with mock.patch("requests.post", return_value=mock.Mock(status_code=200)) as post:
            self.assertTrue(auth.revoke("1//refresh"))
        self.assertEqual(post.call_args.args[0], "https://oauth2.googleapis.com/revoke")
        self.assertEqual(post.call_args.kwargs["data"], {"token": "1//refresh"})
        with mock.patch("requests.post", return_value=mock.Mock(status_code=400)):
            self.assertFalse(auth.revoke("1//refresh"))
        with mock.patch("requests.post", side_effect=requests.ConnectionError("down")):
            self.assertFalse(auth.revoke("1//refresh"))

    def test_the_demo_link_behaves_the_same_and_contacts_nobody(self):
        demo = self.service.DemoGoogleLink()
        with mock.patch.object(connector.requests, "post") as post:
            with self.assertRaises(self.service.NotConnected):
                demo.read_sheet(SHEET)
            demo.connect()
            self.assertEqual(demo.status()["state"], "connected")
            rows = demo.read_sheet(SHEET)
            self.assertEqual(rows[0][:5], ["Name", "Company", "Role", "Source", "Notes"])
            self.assertEqual(demo.create_draft("S", "B")["url"], None)
            with self.assertRaises(ValueError):
                demo.read_sheet("not a sheet")
            self.assertTrue(demo.disconnect())
            post.assert_not_called()


if __name__ == "__main__":
    unittest.main()
