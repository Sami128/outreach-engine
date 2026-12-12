"""Calls to Google's connector service for Workspace (its MCP servers).

Two tools are used and no others: ``get_values`` on the Sheets server and
``create_draft`` on the Gmail server. The Gmail server also offers tools that
send mail. This module will not call them, whatever it is asked: the allow-list
below is the only way to reach the service.
"""

from __future__ import annotations

import json
import re
from typing import Any

import requests

SHEETS_URL = "https://sheetsmcp.googleapis.com/mcp/v1"
GMAIL_URL = "https://gmailmcp.googleapis.com/mcp/v1"

READ_VALUES = "get_values"
CREATE_DRAFT = "create_draft"
ALLOWED_TOOLS = {SHEETS_URL: frozenset({READ_VALUES}), GMAIL_URL: frozenset({CREATE_DRAFT})}

_HEADERS = {"content-type": "application/json", "accept": "application/json, text/event-stream"}
# Also the form Google uses when several accounts are signed in: /spreadsheets/u/1/d/<id>.
_SHEET_LINK = re.compile(r"/spreadsheets/(?:u/\d+/)?d/([A-Za-z0-9_-]{20,})")
_SHEET_ID = re.compile(r"[A-Za-z0-9_-]{20,}")


class ConnectorError(RuntimeError):
    """Google's service refused or failed a request. ``status`` is the HTTP status, if any."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


def list_tools(url: str, timeout: int = 30) -> list[dict[str, Any]]:
    """The tools a server offers. Google answers this without a sign-in."""
    result = _post(url, "tools/list", {}, None, timeout)
    tools = result.get("tools")
    return tools if isinstance(tools, list) else []


def call_tool(url: str, name: str, arguments: dict[str, Any], token: str, timeout: int = 60) -> Any:
    """Call one allowed tool and return what it produced.

    Raises ``ValueError`` for any tool outside the allow-list, before anything is
    sent, and ``ConnectorError`` when Google refuses or the tool reports an error.
    """
    return payload(call_tool_raw(url, name, arguments, token, timeout))


def call_tool_raw(
    url: str, name: str, arguments: dict[str, Any], token: str, timeout: int = 60
) -> dict[str, Any]:
    """Like ``call_tool``, but returns Google's whole answer, for checking its shape."""
    if name not in ALLOWED_TOOLS.get(url, frozenset()):
        raise ValueError(f"This app does not call the tool {name!r}.")
    result = _post(url, "tools/call", {"name": name, "arguments": arguments}, token, timeout)
    if result.get("isError"):
        raise ConnectorError(_text(result) or "Google reported an error.")
    return result


def payload(result: dict[str, Any]) -> Any:
    """A tool's output: its structured form when given, else the JSON in its text."""
    structured = result.get("structuredContent")
    if structured is not None:
        return structured
    text = _text(result)
    try:
        return json.loads(text)
    except ValueError:
        return text


def spreadsheet_id(link_or_id: str) -> str:
    """The spreadsheet's ID, from a link to the sheet or from the ID itself."""
    text = link_or_id.strip()
    link = _SHEET_LINK.search(text)
    if link:
        return link.group(1)
    if _SHEET_ID.fullmatch(text):
        return text
    raise ValueError(
        "That does not look like a Google Sheets link. Copy the whole address from the "
        "browser while the sheet is open."
    )


def rows(value_range: Any) -> list[list[str]]:
    """The cells of a ``get_values`` answer as rows of text, whatever form the rows took.

    A missing ``values`` means an empty range. Google leaves out empty trailing
    cells, so rows can differ in length.
    """
    values = value_range.get("values") if isinstance(value_range, dict) else None
    if not isinstance(values, list):
        return []
    return [[_cell(cell) for cell in _row(row)] for row in values]


def _row(row: Any) -> list[Any]:
    if isinstance(row, dict):
        row = row.get("values")
    return row if isinstance(row, list) else []


def _cell(cell: Any) -> str:
    """One cell as text. A typed cell ({"stringValue": "x"}) gives its value."""
    if isinstance(cell, dict):
        for key in ("stringValue", "numberValue", "boolValue"):
            if key in cell:
                cell = cell[key]
                break
        else:
            return ""
    if cell is None:
        return ""
    if isinstance(cell, bool):
        return "TRUE" if cell else "FALSE"
    if isinstance(cell, float) and cell.is_integer():
        return str(int(cell))
    return str(cell)


def _text(result: dict[str, Any]) -> str:
    content = result.get("content")
    if not isinstance(content, list):
        return ""
    parts = [item.get("text", "") for item in content if isinstance(item, dict)]
    return "\n".join(part for part in parts if isinstance(part, str)).strip()


def _post(
    url: str, method: str, params: dict[str, Any], token: str | None, timeout: int
) -> dict[str, Any]:
    headers = dict(_HEADERS)
    if token:
        headers["authorization"] = f"Bearer {token}"
    body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
    try:
        response = requests.post(url, json=body, headers=headers, timeout=timeout)
    except requests.RequestException as exc:
        # The exception's text can hold the request, so only its type is passed on.
        raise ConnectorError(f"Google could not be reached ({type(exc).__name__}).") from None
    message = parse_body(response.text, response.headers.get("content-type", ""))
    result = message.get("result") if isinstance(message, dict) else None
    error = message.get("error") if isinstance(message, dict) else None
    if response.status_code >= 400 or error or not isinstance(result, dict):
        said = ""
        if isinstance(result, dict):
            said = _text(result)
        elif isinstance(error, dict):
            said = str(error.get("message") or "")
        raise ConnectorError(
            said or f"Google answered with HTTP {response.status_code}.", response.status_code
        )
    return result


def parse_body(text: str, content_type: str) -> Any:
    """The JSON-RPC message in a response, sent either as JSON or as an event stream."""
    if "text/event-stream" in content_type:
        found = None
        for line in text.splitlines():
            if line.startswith("data:"):
                try:
                    found = json.loads(line[len("data:") :].strip())
                except ValueError:
                    continue
        return found
    try:
        return json.loads(text)
    except ValueError:
        return None
