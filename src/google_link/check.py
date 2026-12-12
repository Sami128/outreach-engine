"""A one-off live check of the Google link, before anything is built on it.

It signs you in, reads the top of one spreadsheet, and creates one test draft in
Gmail. It sends nothing, stores nothing, and prints no cell contents, no token
and nothing from the sign-in file, so its output is safe to copy and share.
Run from the project root::

    python -m src.google_link.check --sheet "https://docs.google.com/spreadsheets/d/..."
    python -m src.google_link.check --offline        # only the step that needs no sign-in
    python -m src.google_link.check --sheet "..." --no-draft

Exit codes: 0 when every step that ran passed, 1 otherwise.
"""

from __future__ import annotations

import argparse
import sys
from typing import Any

from ..leads import COLUMNS
from . import auth, connector

DEFAULT_RANGE = "A1:Z200"
DRAFT_SUBJECT = "Marketing Engine connection test"
DRAFT_BODY = (
    "This draft was created by the Marketing Engine connection check.\n\n"
    "It has no recipient and was not sent. It is safe to delete."
)
_ACCESS_HINTS = (
    "Google refused. The usual causes, in order:",
    "  - the Sheets or Gmail connector service is not switched on in your Google project",
    "  - the sign-in client was created without 'Use this client for an AI-powered agent'",
    "  - the permission was not ticked on Google's sign-in page",
    "  - a school or work administrator blocks the app for this account",
)


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m src.google_link.check",
        description="Check the Google link once: sign in, read one sheet, create one draft.",
    )
    parser.add_argument("--sheet", help="the link to a Google Sheet you own, in quotes")
    parser.add_argument("--tab", help="the tab to read (default: the first tab)")
    parser.add_argument("--no-draft", action="store_true", help="do not create the test draft")
    parser.add_argument("--offline", action="store_true", help="only check Google is reachable")
    parser.add_argument(
        "--show-link",
        action="store_true",
        help="print the sign-in address, for when no browser opens. It names your Google "
        "project, so leave it out of anything you share",
    )
    return parser.parse_args(argv)


def sheet_range(tab: str | None) -> str:
    """The cells to read. A tab name is quoted, as Google asks, so it is never misread."""
    if not tab:
        return DEFAULT_RANGE
    return "'" + tab.replace("'", "''") + "'!" + DEFAULT_RANGE


class Report:
    """Prints each step as it finishes and remembers whether any failed."""

    def __init__(self) -> None:
        self.failed = False
        self.notes: list[str] = []
        self._step = 0

    def start(self, title: str) -> None:
        self._step += 1
        print(f"\n{self._step}. {title}")

    def ok(self, line: str) -> None:
        print(f"   OK       {line}")

    def skip(self, line: str) -> None:
        print(f"   SKIPPED  {line}")

    def fail(self, line: str, hints: tuple[str, ...] = ()) -> None:
        self.failed = True
        print(f"   FAILED   {line}")
        for hint in hints:
            print(f"            {hint}")


def check_reachable(report: Report) -> bool:
    report.start("Reach Google's connector service (no sign-in needed)")
    wanted = (
        (connector.SHEETS_URL, connector.READ_VALUES),
        (connector.GMAIL_URL, connector.CREATE_DRAFT),
    )
    found_all = True
    for url, tool in wanted:
        try:
            names = {item.get("name") for item in connector.list_tools(url)}
        except connector.ConnectorError as exc:
            report.fail(f"{url}: {exc}")
            found_all = False
            continue
        if tool in names:
            report.ok(f"{tool} is offered ({len(names)} tools on that server)")
        else:
            report.fail(f"{url} does not offer the tool {tool}")
            found_all = False
    return found_all


def check_sheet(report: Report, token: str, sheet: str, tab: str | None) -> None:
    report.start("Read the top of your spreadsheet")
    try:
        arguments = {"spreadsheetId": connector.spreadsheet_id(sheet), "range": sheet_range(tab)}
        answer = connector.call_tool_raw(
            connector.SHEETS_URL, connector.READ_VALUES, arguments, token
        )
    except ValueError as exc:
        report.fail(str(exc))
        return
    except connector.ConnectorError as exc:
        report.fail(str(exc), _ACCESS_HINTS if exc.status in (401, 403) else ())
        return
    value_range = connector.payload(answer)
    found = connector.rows(value_range)
    report.notes.append(f"sheets: {_shape(answer, value_range)}")
    if not found:
        report.fail("The sheet was read, but that tab has no cells in A1 to Z200.")
        return
    # Only names from this fixed list are ever printed. Row 1 may not be a header at all,
    # and then its cells are someone's details.
    known = {name.casefold(): name for name in (*COLUMNS, "Email")}
    seen = [known[cell.strip().casefold()] for cell in found[0] if cell.strip().casefold() in known]
    others = len(found[0]) - len(seen)
    missing = [column for column in COLUMNS if column not in seen]
    if missing:
        report.fail(f"row 1 of that tab is not the leads header. Missing: {', '.join(missing)}")
        print(f"            recognised in row 1: {', '.join(seen) or 'none'}; {others} other cells")
        print('            If your leads are on another tab, add --tab "Tab name".')
        return
    report.ok(f"all five leads columns are in row 1 ({others} other columns, names not shown)")
    report.ok(f"{len(found) - 1} rows below it, in the first 200 rows that were read")
    print("            optional Email column: " + ("present" if "Email" in seen else "not present"))


def check_draft(report: Report, token: str) -> None:
    report.start("Create one test draft in Gmail (no recipient, nothing is sent)")
    arguments = {"subject": DRAFT_SUBJECT, "body": DRAFT_BODY}
    try:
        answer = connector.call_tool_raw(
            connector.GMAIL_URL, connector.CREATE_DRAFT, arguments, token
        )
    except connector.ConnectorError as exc:
        report.fail(str(exc), _ACCESS_HINTS if exc.status in (401, 403) else ())
        return
    draft = connector.payload(answer)
    report.notes.append(f"gmail: {_shape(answer, draft)}")
    if not isinstance(draft, dict) or not draft.get("id"):
        report.fail("Google answered, but no draft id came back. Look in your Drafts folder.")
        return
    report.ok("the draft was created with no recipient")
    link = draft.get("viewUrl")
    if isinstance(link, str) and link.startswith("https://"):
        report.ok(f"open it: {link}")
    else:
        report.ok("no link came back. It is in your Gmail Drafts folder.")
    print("            You can delete that draft whenever you like.")


def _shape(answer: dict[str, Any], value: Any) -> str:
    """How Google packed an answer: names and types only, never the data itself."""
    where = "structuredContent" if answer.get("structuredContent") is not None else "content text"
    parts = [f"payload in {where}", f"type {type(value).__name__}"]
    if isinstance(value, dict):
        parts.append("keys " + ",".join(sorted(str(key) for key in value)))
        values = value.get("values")
        if isinstance(values, list) and values:
            row = values[0]
            parts.append(f"row type {type(row).__name__}")
            cells = row.get("values") if isinstance(row, dict) else row
            if isinstance(cells, list) and cells:
                parts.append(f"cell type {type(cells[0]).__name__}")
    return "; ".join(parts)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    report = Report()
    print("Marketing Engine: Google link check. Nothing is sent and nothing is stored.")

    reachable = check_reachable(report)
    if args.offline or not reachable:
        return _finish(report)
    if args.sheet:
        try:
            connector.spreadsheet_id(args.sheet)  # a mistyped link must not cost a sign-in
        except ValueError as exc:
            report.start("Read the top of your spreadsheet")
            report.fail(str(exc))
            return _finish(report)

    gmail_scope = auth.GMAIL_DRAFTS_ONLY
    scopes = ([auth.SHEETS_READ] if args.sheet else []) + ([] if args.no_draft else [gmail_scope])
    if not scopes:
        report.start("Sign in to Google")
        report.skip("nothing to check: give --sheet, or leave out --no-draft")
        return _finish(report)

    report.start("Sign in to Google (your browser opens; approve, then come back here)")
    for scope in scopes:
        print(f"            asking to: {auth.PERMISSION_NAMES[scope]}")
    print("            Waiting up to 5 minutes. If Google shows an error page, note its words")
    print("            and press Ctrl-C here. If no browser opens, run again with --show-link.")
    try:
        credentials = auth.sign_in(auth.find_client_file(), scopes, show_link=args.show_link)
    except auth.SignInError as exc:
        report.fail(str(exc))
        return _finish(report)
    except KeyboardInterrupt:
        report.fail(
            "Stopped before Google sent you back. If its page showed an error, note the "
            "words in it (for example invalid_scope or access_denied)."
        )
        return _finish(report)
    given = auth.granted(credentials)
    for scope in scopes:
        if scope in given:
            report.ok(f"allowed: {auth.PERMISSION_NAMES[scope]}")
        else:
            report.fail(f"not allowed: {auth.PERMISSION_NAMES[scope]}")
    report.notes.append("granted: " + ",".join(sorted(scope.rsplit("/", 1)[-1] for scope in given)))
    token = credentials.token

    if args.sheet and auth.SHEETS_READ in given:
        check_sheet(report, token, args.sheet, args.tab)
    elif args.sheet:
        report.start("Read the top of your spreadsheet")
        report.skip("the permission to read spreadsheets was not given")
    else:
        report.start("Read the top of your spreadsheet")
        report.skip("no --sheet link was given")

    if args.no_draft:
        report.start("Create one test draft in Gmail")
        report.skip("--no-draft was given")
    elif gmail_scope in given:
        check_draft(report, token)
    else:
        report.start("Create one test draft in Gmail")
        report.skip("the Gmail permission was not given")
    return _finish(report)


def _finish(report: Report) -> int:
    print("\nSome steps FAILED. See above." if report.failed else "\nEvery step that ran passed.")
    if report.notes:
        print("\nFor the build (no personal data in these lines):")
        for note in report.notes:
            print(f"  {note}")
    return 1 if report.failed else 0


if __name__ == "__main__":
    sys.exit(main())
