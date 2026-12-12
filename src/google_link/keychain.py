"""Where the Google sign-in is kept between runs: the macOS Keychain.

One entry, holding the refresh token and which permissions were granted. It is
never written to a file in the project folder, so it cannot be zipped, copied
or committed along with the code.
"""

from __future__ import annotations

import json
from typing import Any

SERVICE = "Marketing Engine"
ACCOUNT = "google-sign-in"


class KeychainError(RuntimeError):
    """The Keychain could not be read or changed, with a message written for the owner."""


def load() -> dict[str, Any] | None:
    """The kept sign-in, or ``None`` when there is none (or it cannot be understood)."""
    import keyring
    import keyring.errors

    try:
        raw = keyring.get_password(SERVICE, ACCOUNT)
    except keyring.errors.KeyringError as exc:
        raise KeychainError(f"The Keychain could not be read ({type(exc).__name__}).") from None
    if not raw:
        return None
    try:
        record = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(record, dict) or not isinstance(record.get("refresh_token"), str):
        return None
    return record


def save(record: dict[str, Any]) -> None:
    import keyring
    import keyring.errors

    try:
        keyring.set_password(SERVICE, ACCOUNT, json.dumps(record))
    except keyring.errors.KeyringError as exc:
        raise KeychainError(
            f"The sign-in could not be saved to the Keychain ({type(exc).__name__})."
        ) from None


def clear() -> None:
    """Remove the kept sign-in. Removing one that is not there is not an error."""
    import keyring
    import keyring.errors

    try:
        keyring.delete_password(SERVICE, ACCOUNT)
    except keyring.errors.PasswordDeleteError:
        pass
    except keyring.errors.KeyringError as exc:
        raise KeychainError(
            f"The sign-in could not be removed from the Keychain ({type(exc).__name__})."
        ) from None
