"""The Google link as the rest of the app sees it: connect, disconnect, read a
sheet, create a draft.

``GoogleLink`` talks to Google. ``DemoGoogleLink`` has the same methods and
talks to nobody, for demo mode and for trying the pages without an account.
"""

from __future__ import annotations

import datetime as dt
import threading
from typing import Any
from urllib.parse import urlsplit

from . import auth, connector, keychain

MAX_ROWS = 2000
_READ_RANGE = f"A1:Z{MAX_ROWS}"
_GMAIL_HOST = "mail.google.com"
_NOT_CONNECTED = "Google is not connected. Connect it in Settings, under Integrations."
BACK_TO_APP = (
    "Google has sent you back. Close this tab and return to Marketing Engine: "
    "its Settings page says whether the connection worked."
)


def _opens_gmail(link: Any) -> bool:
    """Whether a link from Google's answer really leads to Gmail, and nowhere else."""
    if not isinstance(link, str):
        return False
    try:
        parts = urlsplit(link)
    except ValueError:
        return False
    return parts.scheme == "https" and parts.hostname == _GMAIL_HOST


def _now() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


class NotConnected(RuntimeError):
    """The app is not signed in to Google, or lacks the permission this needs."""


def sheet_range(tab: str | None) -> str:
    """The cells to read. A tab name is quoted, as Google asks, so it is never misread."""
    if not tab or not tab.strip():
        return _READ_RANGE
    return "'" + tab.strip().replace("'", "''") + "'!" + _READ_RANGE


class GoogleLink:
    """The live link. One sign-in at a time; the sign-in is kept in the Keychain."""

    demo = False

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._connecting = False
        self._error: str | None = None
        self._credentials: Any = None

    # ------------------------------------------------------------------ state

    def status(self) -> dict[str, Any]:
        setup, setup_message = "ready", None
        try:
            auth.check_client_file(auth.find_client_file())
        except auth.SignInError as exc:
            setup, setup_message = "missing", str(exc)
        record, keychain_error = None, None
        try:
            record = keychain.load()
        except keychain.KeychainError as exc:
            keychain_error = str(exc)
        granted = set(record.get("granted") or ()) if record else set()
        with self._lock:
            connecting, error = self._connecting, self._error
        state = "connecting" if connecting else "connected" if record else "disconnected"
        return {
            "demo": False,
            "setup": setup,
            "setup_message": setup_message,
            "state": state,
            "error": keychain_error or error,
            "sheets": auth.SHEETS_READ in granted,
            "drafts": auth.GMAIL_DRAFTS_ONLY in granted,
            "connected_at": record.get("connected_at") if record else None,
        }

    def connect(self) -> None:
        """Open Google's sign-in page and wait for the owner in the background.

        Raises ``SignInError`` at once if the sign-in file is missing or wrong.
        """
        client_file = auth.find_client_file()
        auth.check_client_file(client_file)
        with self._lock:
            if self._connecting:
                return
            self._connecting, self._error = True, None
        threading.Thread(target=self._sign_in, args=(client_file,), daemon=True).start()

    def _sign_in(self, client_file: Any) -> None:
        error = None
        try:
            credentials = auth.sign_in(client_file, auth.SCOPES, done_message=BACK_TO_APP)
            granted = sorted(auth.granted(credentials) & set(auth.SCOPES))
            if not credentials.refresh_token:
                error = "Google did not give a lasting sign-in. Try Connect again."
            elif not granted:
                error = "No permission was ticked on Google's page, so nothing was connected."
            else:
                keychain.save(
                    {
                        "refresh_token": credentials.refresh_token,
                        "granted": granted,
                        "connected_at": _now(),
                    }
                )
        except (auth.SignInError, keychain.KeychainError) as exc:
            error = str(exc)
        except Exception as exc:  # the thread must always release "connecting"
            error = f"Sign-in did not finish ({type(exc).__name__})."
        with self._lock:
            self._credentials = None
            self._connecting, self._error = False, error

    def disconnect(self) -> bool:
        """Cancel the access with Google and forget the sign-in. True if Google confirmed.

        The sign-in is removed from this computer either way.
        """
        record = keychain.load()
        confirmed = bool(record) and auth.revoke(record["refresh_token"])
        keychain.clear()
        with self._lock:
            self._credentials, self._error = None, None
        return confirmed

    # ------------------------------------------------------------- the two actions

    def read_sheet(self, link: str, tab: str | None = None) -> list[list[str]]:
        """The cells of one tab, as rows of text. ``ValueError`` for a link that is not a sheet."""
        arguments = {"spreadsheetId": connector.spreadsheet_id(link), "range": sheet_range(tab)}
        token = self._token(auth.SHEETS_READ, "read spreadsheets")
        answer = connector.call_tool(connector.SHEETS_URL, connector.READ_VALUES, arguments, token)
        return connector.rows(answer)

    def create_draft(self, subject: str, body: str, to: str = "") -> dict[str, Any]:
        """Create one Gmail draft. Returns its id and, when Google gives one, a link to open it."""
        arguments: dict[str, Any] = {"subject": subject, "body": body}
        if to:
            arguments["to"] = [to]
        token = self._token(auth.GMAIL_DRAFTS_ONLY, "create Gmail drafts")
        draft = connector.call_tool(connector.GMAIL_URL, connector.CREATE_DRAFT, arguments, token)
        if not isinstance(draft, dict) or not draft.get("id"):
            raise connector.ConnectorError("Google answered, but no draft came back.")
        link = draft.get("viewUrl")
        return {"id": str(draft["id"]), "url": link if _opens_gmail(link) else None}

    def _token(self, scope: str, what: str) -> str:
        record = keychain.load()
        if not record:
            raise NotConnected(_NOT_CONNECTED)
        if scope not in (record.get("granted") or ()):
            raise NotConnected(
                f"The permission to {what} was not given. Disconnect and connect again in "
                "Settings, and tick it on Google's page."
            )
        with self._lock:
            credentials = self._credentials
        if credentials is None:
            credentials = auth.lasting_credentials(
                record["refresh_token"], auth.find_client_file(), list(record["granted"])
            )
        try:
            token = auth.fresh_token(credentials)
        except auth.SignInExpired as exc:
            keychain.clear()
            with self._lock:
                self._credentials = None
            raise NotConnected(str(exc)) from None
        with self._lock:
            self._credentials = credentials
        return token


class DemoGoogleLink:
    """A stand-in with the same methods. It never contacts Google and keeps nothing."""

    demo = True
    ROWS = (
        ("Name", "Company", "Role", "Source", "Notes", "Email"),
        ("Dana Whitfield", "Northwind Analytics", "CEO", "Webinar signup",
         "Asked how to position before a Series A raise.", "dana@northwind.example"),
        ("Marcus Oyelaran", "Lumen Ledger", "CTO", "LinkedIn comment",
         "Commented on the one-sentence positioning post.", ""),
        ("Priya Raman", "Harborline HR", "Head of Growth", "Referral from a past client", "", ""),
    )

    def __init__(self) -> None:
        self._connected_at: str | None = None
        self._drafts = 0

    def status(self) -> dict[str, Any]:
        connected = self._connected_at is not None
        return {
            "demo": True,
            "setup": "ready",
            "setup_message": None,
            "state": "connected" if connected else "disconnected",
            "error": None,
            "sheets": connected,
            "drafts": connected,
            "connected_at": self._connected_at,
        }

    def connect(self) -> None:
        self._connected_at = _now()

    def disconnect(self) -> bool:
        self._connected_at = None
        return True

    def read_sheet(self, link: str, tab: str | None = None) -> list[list[str]]:
        connector.spreadsheet_id(link)
        self._require()
        return [list(row) for row in self.ROWS]

    def create_draft(self, subject: str, body: str, to: str = "") -> dict[str, Any]:
        self._require()
        self._drafts += 1
        return {"id": f"demo-draft-{self._drafts}", "url": None}

    def _require(self) -> None:
        if self._connected_at is None:
            raise NotConnected(_NOT_CONNECTED)
