"""Signing in to Google from this computer.

The owner creates their own Google Cloud project and downloads its sign-in file
(Google calls it the client secret file). Sign-in opens Google's page in the
browser and comes back to a one-off address on 127.0.0.1. Neither the file's
content nor the token it yields is ever printed or logged.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from .. import settings

SHEETS_READ = "https://www.googleapis.com/auth/spreadsheets.readonly"
GMAIL_DRAFTS_ONLY = "https://www.googleapis.com/auth/gmail.drafts.create"
"""Create a draft, and nothing else. Google's send tool does not accept it.

It is the only Gmail permission this app ever asks for. The ones that can also
send are deliberately absent from the code, and a test keeps them out.
"""
SCOPES = [SHEETS_READ, GMAIL_DRAFTS_ONLY]

PERMISSION_NAMES = {
    SHEETS_READ: "read your spreadsheets",
    GMAIL_DRAFTS_ONLY: "create Gmail drafts (cannot send)",
}
REVOKE_URL = "https://oauth2.googleapis.com/revoke"

_LINK_MESSAGE = "            If your browser did not open, paste this address into it:\n{url}"
BACK_TO_TERMINAL = (
    "Google has sent you back. Close this tab and look at the terminal: "
    "it says whether sign-in worked."
)
CLIENT_FILE_NAME = "google-client.json"
_DOWNLOADED = "client_secret*.json"


class SignInError(RuntimeError):
    """Sign-in could not start or finish, with a message written for the owner."""


class SignInExpired(SignInError):
    """The kept sign-in no longer works and the owner has to connect again."""


def find_client_file(folder: Path | None = None) -> Path:
    """The sign-in file in the project folder.

    Either ``google-client.json``, or the file as Google names it on download
    (``client_secret_....json``) when there is exactly one.
    """
    folder = folder or settings.PROJECT_ROOT
    named = folder / CLIENT_FILE_NAME
    if named.is_file():
        return named
    downloaded = sorted(path for path in folder.glob(_DOWNLOADED) if path.is_file())
    if len(downloaded) == 1:
        return downloaded[0]
    if downloaded:
        raise SignInError(
            f"There are {len(downloaded)} client_secret files in the project folder. "
            f"Keep one, or rename the right one to {CLIENT_FILE_NAME}."
        )
    raise SignInError(
        "No Google sign-in file was found. Download it from your Google Cloud project and "
        f"put it in the project folder as {CLIENT_FILE_NAME}."
    )


def check_client_file(path: Path) -> None:
    """Refuse a file that is not a Desktop-app sign-in file, before the browser opens."""
    try:
        config = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SignInError(f"{path.name} could not be read as a sign-in file.") from exc
    if not isinstance(config, dict) or "installed" not in config:
        web = isinstance(config, dict) and "web" in config
        kind = "a Web application" if web else "another kind of"
        raise SignInError(
            f"{path.name} is for {kind} client. Create a client of type Desktop app and "
            "download its file."
        )


def sign_in(
    client_file: Path,
    scopes: list[str],
    timeout: int = 300,
    show_link: bool = False,
    done_message: str = BACK_TO_TERMINAL,
) -> Any:
    """Open Google's sign-in page and wait for the owner to approve. Returns the credentials.

    The credentials live in memory only. Raises ``SignInError`` if the owner does
    not come back in time or Google refuses the request. ``show_link`` also prints
    the sign-in address, for when the browser does not open by itself; the address
    names the owner's Google project, so it is off unless asked for.

    ``done_message`` is what the browser tab shows once Google has sent the owner
    back. It says where to look next: the terminal for the command-line check, the
    Settings page for the app.
    """
    from google_auth_oauthlib.flow import InstalledAppFlow, WSGITimeoutError

    check_client_file(client_file)
    # The owner may approve only some of what is asked. That must not raise: the caller
    # reads what was granted and says which feature is off.
    os.environ.setdefault("OAUTHLIB_RELAX_TOKEN_SCOPE", "1")
    try:
        flow = InstalledAppFlow.from_client_secrets_file(str(client_file), scopes=scopes)
        return flow.run_local_server(
            host="127.0.0.1",
            port=0,
            open_browser=True,
            timeout_seconds=timeout,
            authorization_prompt_message=_LINK_MESSAGE if show_link else "",
            # The library shows this page for every return from Google, a refusal included,
            # so it must not claim success.
            success_message=done_message,
            prompt="consent",
        )
    except WSGITimeoutError as exc:
        raise SignInError(
            "Google did not send you back within the time allowed. If its page showed an "
            "error, note the words in it (for example invalid_scope or access_denied)."
        ) from exc
    except Exception as exc:  # the library raises many types; none may echo a secret
        raise SignInError(f"Sign-in did not finish ({type(exc).__name__}).") from exc


def granted(credentials: Any) -> set[str]:
    """The permissions Google actually gave, which can be fewer than were asked for.

    Only when Google did not say (``None``) is the list that was asked for used:
    an empty answer means nothing was granted, not everything.
    """
    scopes = getattr(credentials, "granted_scopes", None)
    if scopes is None:
        scopes = getattr(credentials, "scopes", None)
    if isinstance(scopes, str):
        scopes = scopes.split()
    return set(scopes or ())


def lasting_credentials(refresh_token: str, client_file: Path, scopes: list[str]) -> Any:
    """Credentials rebuilt from a kept refresh token and the sign-in file.

    They hold no access token yet: call ``fresh_token`` to get one.
    """
    from google.oauth2.credentials import Credentials

    check_client_file(client_file)
    client = json.loads(client_file.read_text(encoding="utf-8"))["installed"]
    info = {
        "refresh_token": refresh_token,
        "client_id": client.get("client_id"),
        "client_secret": client.get("client_secret"),
        "token_uri": client.get("token_uri") or "https://oauth2.googleapis.com/token",
    }
    try:
        return Credentials.from_authorized_user_info(info, scopes=scopes)
    except ValueError as exc:
        raise SignInError(f"{client_file.name} is missing what a sign-in file must hold.") from exc


def fresh_token(credentials: Any) -> str:
    """A working access token, renewing it with Google when the last one has run out.

    Raises ``SignInExpired`` when Google no longer honours the kept sign-in: the
    owner removed access, changed their password, or left it unused too long.
    """
    from google.auth.exceptions import RefreshError, TransportError
    from google.auth.transport.requests import Request

    if not credentials.valid:
        try:
            credentials.refresh(Request())
        except RefreshError:
            # The library's message can hold the server's reply, so it is not passed on.
            raise SignInExpired(
                "Google no longer accepts the saved sign-in. Connect again in Settings."
            ) from None
        except TransportError:
            raise SignInError("Google could not be reached to renew the sign-in.") from None
    return str(credentials.token)


def revoke(token: str, timeout: int = 20) -> bool:
    """Tell Google to cancel the access this app was given. True if Google confirmed.

    This cancels every permission the owner gave this Google project, not one of them.
    """
    import requests

    try:
        response = requests.post(
            REVOKE_URL,
            data={"token": token},
            headers={"content-type": "application/x-www-form-urlencoded"},
            timeout=timeout,
        )
    except requests.RequestException:
        return False
    return response.status_code == 200

