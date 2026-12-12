"""Tests for the Anthropic client. No API calls: the SDK client is replaced by a fake."""

import copy
import unittest
from types import SimpleNamespace as NS
from unittest import mock

import anthropic

from src import report
from src.llm import LLMError, LLMRequest, ToolError, Usage
from src.llm import anthropic_client as client_module
from src.llm.anthropic_client import (
    FALLBACK_BETA,
    MAX_PAUSE_RESUMES,
    AnthropicClient,
    _describe_status_error,
    _usage_of,
    _with_spend,
    collect_citations,
    collect_tool_errors,
    count_indirect_calls,
    describe_failure,
    join_notes,
    join_text,
    split_answer,
)

try:  # the SDK's HTTP library, used only to build real SDK exceptions
    import httpx2
except ImportError:  # pragma: no cover
    httpx2 = None

LEAKED_NOTE = "Results come back as JSON strings. Let me parse them."
TITLE = "# Competitive Brief - Week of December 8, 2026"


def text(body, citations=None):
    return NS(type="text", text=body, citations=citations)


def cite(url, title="Page"):
    return NS(type="web_search_result_location", url=url, title=title)


def search(query):
    return NS(type="server_tool_use", name="web_search", input={"query": query})


def results():
    return NS(type="web_search_tool_result", content=[NS(url="https://x.example", title="X")])


def refused(code="max_uses_exceeded"):
    error = NS(type="web_search_tool_result_error", error_code=code)
    return NS(type="web_search_tool_result", content=error)


def thinking():
    return NS(type="thinking", thinking="")


def code_run():
    return [
        NS(type="server_tool_use", name="code_execution", input={"code": "print(1)"}),
        NS(type="code_execution_tool_result", content=NS(return_code=0, stdout="1")),
    ]


def message(content, stop_reason="end_turn", searches=0, container=None, **extra):
    usage = NS(
        input_tokens=100,
        output_tokens=10,
        server_tool_use=NS(
            web_search_requests=searches, web_fetch_requests=extra.get("fetches", 0)
        ),
        cache_creation_input_tokens=extra.get("cache_write"),
        cache_read_input_tokens=extra.get("cache_read"),
        iterations=extra.get("iterations"),
    )
    return NS(
        content=content,
        stop_reason=stop_reason,
        model=extra.get("model", "claude-sonnet-5-5"),
        stop_details=extra.get("stop_details"),
        container=container,
        usage=usage,
    )


class Broken:
    """A turn whose stream fails with ``error`` after ``after`` content blocks."""

    def __init__(self, final_message, error, after):
        self.message = final_message
        self.error = error
        self.after = after


class FakeStream:
    """Stands in for the SDK's stream helper: message_start, then one stop event per block."""

    def __init__(self, final_message, error=None, after=0):
        self._message = final_message
        self._error = error
        self._after = after

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False

    def __iter__(self):
        started = NS(usage=NS(input_tokens=self._message.usage.input_tokens))
        yield NS(type="message_start", message=started)
        for index in range(len(self._message.content)):
            if self._error is not None and index == self._after:
                raise self._error
            yield NS(type="content_block_stop", index=index)
        if self._error is not None:
            raise self._error

    @property
    def current_message_snapshot(self):
        return self._message

    def get_final_message(self):
        return self._message


class FakeSDK:
    """Each positional argument is one turn: a message, a ``Broken`` turn, or an exception
    to raise when the request is made."""

    api_key = "test-key"
    auth_token = None
    credentials = None

    def __init__(self, *turns):
        self._turns = list(turns)
        self.calls = []
        self.beta = NS(messages=NS(stream=self._stream))

    def _stream(self, **params):
        # The client reuses and extends its message list, so keep a snapshot per call.
        self.calls.append(copy.deepcopy(params))
        turn = self._turns.pop(0)
        if isinstance(turn, BaseException):
            raise turn
        if isinstance(turn, Broken):
            return FakeStream(turn.message, turn.error, turn.after)
        return FakeStream(turn)


def make_client(sdk, progress=None, max_uses=20, effort="high"):
    return AnthropicClient(
        "claude-sonnet-5-5", 16000, effort, max_uses, on_progress=progress, sdk_client=sdk
    )


def failure(sdk):
    """Run a request that must fail and return the LLMError."""
    try:
        make_client(sdk).complete(REQUEST)
    except LLMError as error:
        return error
    raise AssertionError("expected an LLMError")


REQUEST = LLMRequest(system="sys", user="user", web_search=True)


class AnswerExtractionTests(unittest.TestCase):
    def test_notes_before_the_last_tool_call_are_not_the_answer(self):
        # The block order of the first real run, which glued the note onto the title.
        content = [
            search("animalz news"),
            results(),
            text(LEAKED_NOTE),
            search("siege media news"),
            results(),
            thinking(),
            text("# Competitive Brief"),
            text(" - Week of December 8, 2026"),
        ]
        notes, answer = split_answer(content)
        self.assertEqual(join_text(answer), TITLE)
        self.assertEqual(join_text(notes), LEAKED_NOTE)

    def test_without_tools_all_text_is_the_answer(self):
        notes, answer = split_answer([text("Hello "), text("world")])
        self.assertEqual(join_text(answer), "Hello world")
        self.assertEqual(notes, [])

    def test_ending_on_a_tool_block_leaves_no_answer(self):
        _, answer = split_answer([text("Let me search."), search("x"), results()])
        self.assertEqual(join_text(answer), "")

    def test_thinking_and_fallback_blocks_are_not_boundaries(self):
        content = [search("x"), results(), text("A"), NS(type="fallback"), thinking(), text("B")]
        _, answer = split_answer(content)
        self.assertEqual(join_text(answer), "AB")

    def test_every_kind_of_tool_result_is_a_boundary(self):
        for kind in (
            "code_execution_tool_result",
            "bash_code_execution_tool_result",
            "web_fetch_tool_result",
            "mcp_tool_result",
        ):
            with self.subTest(kind=kind):
                _, answer = split_answer([text("note"), NS(type=kind, content=[]), text("answer")])
                self.assertEqual(join_text(answer), "answer")


class NotesTests(unittest.TestCase):
    def test_notes_are_one_paragraph_per_run_between_tool_calls(self):
        content = [
            text("Note one."),
            search("a"),
            results(),
            text("## Executive"),
            text(" Summary\nBody."),
            search("b"),
            results(),
        ]
        self.assertEqual(join_notes(content), "Note one.\n\n## Executive Summary\nBody.")

    def test_thinking_does_not_split_a_run_and_blank_runs_are_dropped(self):
        content = [text("A"), thinking(), text("B"), search("x"), results(), text("  \n")]
        self.assertEqual(join_notes(content), "AB")

    def test_no_text_gives_empty_notes(self):
        self.assertEqual(join_notes([search("x"), results()]), "")


class CitationTests(unittest.TestCase):
    def test_citations_are_unique_and_ordered(self):
        content = [
            text("a", [cite("https://one.example", "One")]),
            text(
                "b", [cite("https://two.example", "Two"), cite("https://one.example", "One again")]
            ),
            text("c", None),
            text("d", [NS(type="char_location", url="ignored", title="x")]),
        ]
        citations = collect_citations(content)
        self.assertEqual([c.url for c in citations], ["https://one.example", "https://two.example"])
        self.assertEqual(citations[0].title, "One")

    def test_a_missing_or_blank_title_falls_back_to_the_url(self):
        blank = [cite("https://x.example", None), cite("https://y.example", " \n\t ")]
        citations = collect_citations([text("a", blank)])
        self.assertEqual([c.title for c in citations], ["https://x.example", "https://y.example"])


class ToolErrorTests(unittest.TestCase):
    def test_refused_and_failed_calls_are_counted_by_tool_and_code(self):
        timeout = NS(type="code_execution_tool_result_error", error_code="execution_time_exceeded")
        content = [
            results(),
            refused(),
            refused(),
            refused("too_many_requests"),
            NS(type="code_execution_tool_result", content=timeout),
            NS(type="code_execution_tool_result", content=NS(return_code=1, stdout="")),
            NS(type="mcp_tool_result", content="plain text result"),
            text("answer"),
        ]
        self.assertEqual(
            collect_tool_errors(content),
            (
                ToolError("web_search", "max_uses_exceeded", 2),
                ToolError("web_search", "too_many_requests", 1),
                ToolError("code_execution", "execution_time_exceeded", 1),
            ),
        )

    def test_a_clean_run_has_no_tool_errors(self):
        self.assertEqual(collect_tool_errors([search("x"), results(), text("answer")]), ())


class UsageTests(unittest.TestCase):
    def test_usage_with_and_without_server_tools(self):
        with_search = NS(
            usage=NS(input_tokens=10, output_tokens=5, server_tool_use=NS(web_search_requests=3))
        )
        without = NS(usage=NS(input_tokens=1, output_tokens=2, server_tool_use=None))
        self.assertEqual(_usage_of(with_search).web_searches, 3)
        self.assertEqual(_usage_of(without).web_searches, 0)
        self.assertEqual((_usage_of(with_search) + _usage_of(without)).input_tokens, 11)

    def test_cached_tokens_are_kept_apart_from_input_tokens(self):
        cached = NS(
            usage=NS(
                input_tokens=900,
                output_tokens=50,
                server_tool_use=None,
                cache_creation_input_tokens=300,
                cache_read_input_tokens=4000,
            )
        )
        usage = _usage_of(cached)
        self.assertEqual(usage.input_tokens, 900)
        self.assertEqual((usage.cache_write_tokens, usage.cache_read_tokens), (300, 4000))
        self.assertEqual(usage.cached_tokens, 4300)


class CompleteTests(unittest.TestCase):
    def test_returns_only_the_final_answer_and_reports_what_happened(self):
        sdk = FakeSDK(
            message(
                [
                    search("animalz news"),
                    results(),
                    text(LEAKED_NOTE),
                    search("siege"),
                    refused(),
                    text(TITLE),
                ],
                searches=2,
            )
        )
        progress = []
        response = make_client(sdk, progress.append).complete(REQUEST)

        self.assertEqual(response.text, TITLE)
        self.assertEqual(response.interim_text, LEAKED_NOTE)
        self.assertTrue(response.complete)
        self.assertEqual(response.usage.web_searches, 2)
        self.assertEqual(response.tool_errors, (ToolError("web_search", "max_uses_exceeded", 1),))
        self.assertEqual(
            progress,
            ["searching: animalz news", "searching: siege", "search not run: max_uses_exceeded"],
        )

    def test_every_request_carries_the_configured_options(self):
        sdk = FakeSDK(message([text("answer")]))
        make_client(sdk).complete(REQUEST)
        call = sdk.calls[0]
        self.assertEqual(call["model"], "claude-sonnet-5-5")
        self.assertEqual(call["max_tokens"], 16000)
        self.assertEqual(call["system"], "sys")
        self.assertEqual(call["messages"], [{"role": "user", "content": "user"}])
        self.assertEqual(call["output_config"], {"effort": "high"})
        self.assertEqual(call["betas"], [FALLBACK_BETA])
        self.assertEqual(call["fallbacks"], "default")
        self.assertEqual(
            call["tools"], [{"type": "web_search_20260209", "name": "web_search", "max_uses": 20}]
        )
        self.assertNotIn("container", call)

    def test_prompt_caching_is_requested_only_when_switched_on(self):
        on, off = FakeSDK(message([text("answer")])), FakeSDK(message([text("answer")]))
        AnthropicClient(
            "claude-sonnet-5-5", 16000, "high", 20, sdk_client=on, prompt_caching=True
        ).complete(REQUEST)
        make_client(off).complete(REQUEST)
        cache_point = {"type": "ephemeral"}
        self.assertEqual(on.calls[0]["cache_control"], cache_point)
        self.assertNotIn("cache_control", off.calls[0])
        # The system prompt is the part shared between requests, so it gets its own cache
        # point: the next request (the next lead) can then read it instead of paying again.
        shared = [{"type": "text", "text": "sys", "cache_control": cache_point}]
        self.assertEqual(on.calls[0]["system"], shared)
        self.assertEqual(off.calls[0]["system"], "sys")

    def test_reuse_of_the_shared_prompt_is_reported_from_the_first_model_step(self):
        steps = [NS(type="message", cache_read_input_tokens=2480), NS(type="message")]
        reused = FakeSDK(message([text("answer")], iterations=steps))
        unknown = FakeSDK(message([text("answer")]))
        self.assertEqual(make_client(reused).complete(REQUEST).opening_cache_read, 2480)
        self.assertIsNone(make_client(unknown).complete(REQUEST).opening_cache_read)

    def test_no_tool_is_declared_when_web_search_is_off(self):
        sdk = FakeSDK(message([text("plain answer")]))
        response = make_client(sdk).complete(LLMRequest(system="s", user="u"))
        self.assertEqual(response.text, "plain answer")
        self.assertNotIn("tools", sdk.calls[0])

    def test_the_model_that_answered_is_reported(self):
        sdk = FakeSDK(message([text("answer")], model="claude-opus-5-5"))
        self.assertEqual(make_client(sdk).complete(REQUEST).model, "claude-opus-5-5")

    def test_a_paused_turn_resumes_in_its_container_with_the_remaining_budget(self):
        paused = message(
            [search("a"), results()],
            stop_reason="pause_turn",
            searches=15,
            container=NS(id="cont_1"),
        )
        finished = message([search("b"), results(), text(TITLE)], searches=3)
        sdk = FakeSDK(paused, finished)
        progress = []
        response = make_client(sdk, progress.append).complete(REQUEST)

        self.assertEqual(len(sdk.calls), 2)
        resumed = sdk.calls[1]
        self.assertEqual(resumed["container"], "cont_1")
        self.assertEqual(resumed["tools"][0]["max_uses"], 5)
        self.assertEqual([m["role"] for m in resumed["messages"]], ["user", "assistant"])
        self.assertEqual(resumed["messages"][1]["content"], paused.content)
        self.assertEqual(response.text, TITLE)
        self.assertEqual(response.usage.web_searches, 18)
        self.assertEqual(response.usage.input_tokens, 200)
        self.assertIn("research loop paused by the server, resuming", progress)

    def test_the_search_budget_never_drops_below_one_on_resume(self):
        paused = message([search("a"), results()], stop_reason="pause_turn", searches=20)
        sdk = FakeSDK(paused, message([text(TITLE)]))
        make_client(sdk).complete(REQUEST)
        self.assertEqual(sdk.calls[1]["tools"][0]["max_uses"], 1)

    def test_gives_up_after_the_resume_limit_and_says_what_was_spent(self):
        turns = [
            message([search("a"), results()], stop_reason="pause_turn", searches=1)
            for _ in range(MAX_PAUSE_RESUMES + 1)
        ]
        sdk = FakeSDK(*turns)
        progress = []
        with self.assertRaises(LLMError) as raised:
            make_client(sdk, progress.append).complete(REQUEST)

        self.assertIn("no final answer (stop reason: pause_turn)", str(raised.exception))
        spent = "Already used: 600 input / 60 output tokens, 6 web searches"
        self.assertIn(spent, str(raised.exception))
        self.assertEqual(len(sdk.calls), MAX_PAUSE_RESUMES + 1)
        self.assertEqual(sum("resuming" in line for line in progress), MAX_PAUSE_RESUMES)

    def test_a_draft_dropped_before_the_last_tool_call_stays_recognisable(self):
        # The model writes a note, starts the brief, searches again, then finishes. The
        # first part is not in the answer, so it must be visible as headings in the notes.
        sdk = FakeSDK(
            message(
                [
                    text(LEAKED_NOTE),
                    search("a"),
                    results(),
                    text("## Executive Summary\n\nAnimalz repositioned."),
                    search("b"),
                    results(),
                    text("\n\n## Recommended Actions\n\n1. Post."),
                ]
            )
        )
        response = make_client(sdk).complete(REQUEST)
        self.assertEqual(report.headings(response.text), ["Recommended Actions"])
        self.assertEqual(report.headings(response.interim_text), ["Executive Summary"])
        self.assertTrue(response.interim_text.startswith(LEAKED_NOTE + "\n\n## Executive Summary"))

    def test_citations_in_notes_are_not_attributed_to_the_answer(self):
        sdk = FakeSDK(
            message(
                [
                    text("note", [cite("https://note.example")]),
                    search("a"),
                    results(),
                    text("answer", [cite("https://answer.example")]),
                ]
            )
        )
        citations = make_client(sdk).complete(REQUEST).citations
        self.assertEqual([c.url for c in citations], ["https://answer.example"])

    def test_ending_on_a_tool_call_fails_but_keeps_the_text_written(self):
        sdk = FakeSDK(message([search("a"), results(), text("# Brief\n\nBody."), *code_run()]))
        error = failure(sdk)
        self.assertIn("no final answer (stop reason: end_turn)", str(error))
        self.assertIn("It wrote 14 characters before its last tool call.", str(error))
        self.assertEqual(error.partial_text, "# Brief\n\nBody.")

    def test_a_refusal_raises_with_its_category_the_spend_and_the_text(self):
        declined = message(
            [text("Partly written.")], stop_reason="refusal", stop_details=NS(category="cyber")
        )
        error = failure(FakeSDK(declined))
        self.assertIn("declined this request (category: cyber)", str(error))
        self.assertIn("Already used: 100 input / 10 output tokens, 0 web searches.", str(error))
        self.assertEqual(error.partial_text, "Partly written.")

    def test_a_stream_cut_short_is_a_mid_request_failure_that_keeps_the_text(self):
        # The body ends without its closing events. The SDK returns the partial message
        # without complaint, and its usage figures are the opening ones, not totals.
        cut = message([search("a"), results(), text("# Brief so far")], stop_reason=None)
        error = failure(FakeSDK(cut))
        self.assertIn("ended before the message was complete", str(error))
        self.assertIn(
            "The request that failed had used at least 100 input tokens and 1 web searches.",
            str(error),
        )
        self.assertNotIn("Already used", str(error))
        self.assertEqual(error.partial_text, "# Brief so far")

    def test_a_cut_off_answer_is_returned_but_not_complete(self):
        sdk = FakeSDK(message([text("# Brief that stops mid")], stop_reason="max_tokens"))
        response = make_client(sdk).complete(REQUEST)
        self.assertFalse(response.complete)
        self.assertTrue(response.truncated)

    def test_a_fallback_is_flagged_from_the_usage_entry_or_the_block(self):
        by_usage = message([text("answer")], iterations=[NS(type="fallback_message")])
        by_block = message([NS(type="fallback"), text("answer")])
        plain = message([text("answer")], iterations=[NS(type="message")])
        self.assertTrue(make_client(FakeSDK(by_usage)).complete(REQUEST).fell_back)
        self.assertTrue(make_client(FakeSDK(by_block)).complete(REQUEST).fell_back)
        self.assertFalse(make_client(FakeSDK(plain)).complete(REQUEST).fell_back)

    def test_a_fallback_in_an_earlier_turn_stays_flagged(self):
        paused = message(
            [NS(type="fallback"), search("a"), results()], stop_reason="pause_turn", searches=1
        )
        sdk = FakeSDK(paused, message([text("answer")]))
        self.assertTrue(make_client(sdk).complete(REQUEST).fell_back)

    def test_a_progress_callback_that_fails_cannot_end_the_run(self):
        calls = []

        def broken(line):
            calls.append(line)
            raise UnicodeEncodeError("charmap", line, 0, 1, "cannot encode")

        sdk = FakeSDK(message([search("café"), results(), search("b"), results(), text("answer")]))
        response = make_client(sdk, broken).complete(REQUEST)
        self.assertEqual(response.text, "answer")
        self.assertEqual(calls, ["searching: café"])  # switched off after the first failure


def fetch(url):
    return NS(type="server_tool_use", name="web_fetch", input={"url": url})


def page():
    return NS(type="web_fetch_tool_result", content=NS(type="web_fetch_result", url="u"))


def not_opened(code="url_not_accessible"):
    error = NS(type="web_fetch_tool_result_error", error_code=code)
    return NS(type="web_fetch_tool_result", content=error)


class WebFetchTests(unittest.TestCase):
    FETCH = LLMRequest(system="sys", user="user", web_search=True, web_fetch=True)

    def client(self, sdk, progress=None, fetches=10):
        return AnthropicClient(
            "claude-sonnet-5-5",
            16000,
            "high",
            20,
            on_progress=progress,
            sdk_client=sdk,
            web_fetch_max_uses=fetches,
            web_fetch_max_content_tokens=5000,
        )

    def test_the_fetch_tool_is_declared_with_its_caps(self):
        sdk = FakeSDK(message([text("answer")]))
        self.client(sdk).complete(self.FETCH)
        self.assertEqual(
            sdk.calls[0]["tools"],
            [
                {"type": "web_search_20260209", "name": "web_search", "max_uses": 20},
                {
                    "type": "web_fetch_20260209",
                    "name": "web_fetch",
                    "max_uses": 10,
                    "max_content_tokens": 5000,
                },
            ],
        )

    def test_fetch_is_left_out_when_not_asked_for_or_capped_at_zero(self):
        asked_but_off = FakeSDK(message([text("answer")]))
        self.client(asked_but_off, fetches=0).complete(self.FETCH)
        not_asked = FakeSDK(message([text("answer")]))
        self.client(not_asked).complete(REQUEST)
        for sdk in (asked_but_off, not_asked):
            self.assertEqual([tool["name"] for tool in sdk.calls[0]["tools"]], ["web_search"])

    def test_fetches_are_counted_reported_and_their_failures_collected(self):
        url = "https://www.siegemedia.com/"
        sdk = FakeSDK(
            message(
                [fetch(url), page(), fetch("https://www.linkedin.com/x"), not_opened(), text("ok")],
                fetches=1,
            )
        )
        progress = []
        response = self.client(sdk, progress.append).complete(self.FETCH)
        self.assertEqual(response.usage.web_fetches, 1)
        self.assertEqual(
            progress,
            [
                f"opening: {url}",
                "opening: https://www.linkedin.com/x",
                "page not opened: url_not_accessible",
            ],
        )
        self.assertEqual(response.tool_errors, (ToolError("web_fetch", "url_not_accessible", 1),))

    def test_a_resumed_turn_gets_the_remaining_fetch_budget(self):
        paused = message([fetch("u"), page()], stop_reason="pause_turn", searches=4, fetches=7)
        sdk = FakeSDK(paused, message([text("answer")]))
        self.client(sdk).complete(self.FETCH)
        resumed = {tool["name"]: tool["max_uses"] for tool in sdk.calls[1]["tools"]}
        self.assertEqual(resumed, {"web_search": 16, "web_fetch": 3})


class DirectCallTests(unittest.TestCase):
    """A search the model runs inside its code sandbox can fail without the app seeing it."""

    def client(self, sdk, direct):
        return AnthropicClient(
            "claude-sonnet-5-5",
            16000,
            "high",
            20,
            sdk_client=sdk,
            web_fetch_max_uses=10,
            direct_tool_calls=direct,
        )

    def test_both_tools_ask_for_direct_calls_when_switched_on(self):
        request = LLMRequest(system="s", user="u", web_search=True, web_fetch=True)
        on, off = FakeSDK(message([text("answer")])), FakeSDK(message([text("answer")]))
        self.client(on, direct=True).complete(request)
        self.client(off, direct=False).complete(request)
        self.assertEqual(
            [tool.get("allowed_callers") for tool in on.calls[0]["tools"]],
            [["direct"], ["direct"]],
        )
        self.assertTrue(all("allowed_callers" not in tool for tool in off.calls[0]["tools"]))

    def test_calls_made_from_the_sandbox_are_counted(self):
        def call(name, caller):
            return NS(type="server_tool_use", name=name, input={}, caller=caller)

        content = [
            call("web_search", NS(type="direct")),
            call("web_search", NS(type="code_execution_20260120", tool_id="srvtoolu_1")),
            call("web_fetch", NS(type="code_execution_20250825", tool_id="srvtoolu_1")),
            call("code_execution", NS(type="direct")),
            search("no caller recorded"),
            text("answer"),
        ]
        self.assertEqual(count_indirect_calls(content), 2)
        response = make_client(FakeSDK(message(content))).complete(REQUEST)
        self.assertEqual(response.indirect_tool_calls, 2)

    def test_a_run_of_direct_calls_reports_none(self):
        response = make_client(FakeSDK(message([search("a"), results(), text("ok")]))).complete(
            REQUEST
        )
        self.assertEqual(response.indirect_tool_calls, 0)


class FailureTests(unittest.TestCase):
    """Whatever goes wrong becomes one LLMError line; nothing escapes as a traceback."""

    def test_any_sdk_error_becomes_a_readable_llm_error(self):
        error = failure(FakeSDK(anthropic.AnthropicError("something odd")))
        self.assertEqual(str(error), "Anthropic SDK error: something odd")

    def test_errors_that_are_not_from_the_sdk_are_translated_too(self):
        # The stream parser raises plain ValueError and AssertionError on malformed streams.
        error = failure(FakeSDK(ValueError("Unable to parse tool parameter JSON\n{'q': tru!!")))
        self.assertEqual(
            str(error),
            "The response from the Anthropic API could not be read "
            "(ValueError: Unable to parse tool parameter JSON).",
        )
        self.assertIn("(AssertionError).", str(failure(FakeSDK(AssertionError()))))

    def test_a_failure_mid_stream_says_what_that_request_had_used(self):
        turn = message([search("a"), results(), search("b"), results()], searches=2)
        sdk = FakeSDK(Broken(turn, ValueError("stream broke"), after=4))
        error = failure(sdk)
        self.assertIn(
            "The request that failed had used at least 100 input tokens and 2 web searches.",
            str(error),
        )
        self.assertNotIn("Already used", str(error))

    def test_a_failed_resume_reports_only_the_finished_turns(self):
        # The request that failed never started streaming, so nothing is attributed to it.
        paused = message([search("a"), results()], stop_reason="pause_turn", searches=15)
        error = failure(FakeSDK(paused, ValueError("boom")))
        self.assertIn("Already used: 100 input / 10 output tokens, 15 web searches.", str(error))
        self.assertNotIn("The request that failed", str(error))

    def test_only_searches_that_ran_count_towards_the_failed_request(self):
        turn = message([search("a"), results(), search("b"), refused(), search("c"), refused()])
        error = failure(FakeSDK(Broken(turn, ValueError("x"), after=6)))
        self.assertIn("at least 100 input tokens and 1 web searches", str(error))

    def test_a_failure_before_any_block_still_reports_the_opening_tokens(self):
        error = failure(FakeSDK(Broken(message([text("never sent")]), ValueError("x"), after=0)))
        self.assertIn("at least 100 input tokens and 0 web searches", str(error))

    def test_text_streamed_before_a_failure_is_carried_on_the_error(self):
        turn = message([search("a"), results(), text("# Brief\n\nPartly written")])
        error = failure(FakeSDK(Broken(turn, ValueError("stream broke"), after=3)))
        self.assertEqual(error.partial_text, "# Brief\n\nPartly written")

    def test_text_from_finished_turns_is_carried_when_a_resume_fails(self):
        paused = message([text("An early note."), search("a"), results()], stop_reason="pause_turn")
        error = failure(FakeSDK(paused, ValueError("boom")))
        self.assertEqual(error.partial_text, "An early note.")

    def test_cached_tokens_are_part_of_the_spend_line(self):
        paused = message(
            [search("a"), results()], stop_reason="pause_turn", searches=1, cache_read=4000
        )
        error = failure(FakeSDK(paused, ValueError("boom")))
        self.assertIn("100 input / 10 output tokens, 4,000 cached input tokens, 1 web", str(error))
        cached_only = _with_spend("Failed.", Usage(cache_read_tokens=5))
        self.assertIn("Already used: 0 input / 0 output tokens, 5 cached input tokens", cached_only)

    def test_wording_an_error_can_never_lose_the_spend_line(self):
        paused = message([search("a"), results()], stop_reason="pause_turn", searches=15)
        with mock.patch.object(client_module, "describe_failure", side_effect=TypeError("bug")):
            error = failure(FakeSDK(paused, ValueError("boom")))
        self.assertIn("The request failed (ValueError).", str(error))
        self.assertIn("Already used: 100 input / 10 output tokens, 15 web searches.", str(error))

    def test_keyboard_interrupt_is_not_swallowed(self):
        with self.assertRaises(KeyboardInterrupt):
            make_client(FakeSDK(KeyboardInterrupt())).complete(REQUEST)

    def test_keyboard_interrupt_during_a_progress_print_is_not_swallowed(self):
        def interrupted(_line):
            raise KeyboardInterrupt

        sdk = FakeSDK(message([search("a"), results(), text("answer")]))
        with self.assertRaises(KeyboardInterrupt):
            make_client(sdk, interrupted).complete(REQUEST)


@unittest.skipIf(httpx2 is None, "needs the SDK's HTTP library to build real SDK exceptions")
class RealExceptionTests(unittest.TestCase):
    """describe_failure against exceptions built from the SDK's own classes."""

    @staticmethod
    def api_error(cls, status, kind, text):
        request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
        body = {"type": "error", "error": {"type": kind, "message": text}}
        response = httpx2.Response(status, request=request, json=body)
        return cls(f"{status} {text}", response=response, body=body)

    def describe(self, error, mid_run=False):
        return describe_failure(error, "claude-sonnet-5-5", mid_run)

    def test_each_api_error_gets_specific_advice(self):
        unauthorized = (anthropic.AuthenticationError, 401, "authentication_error", "bad key")
        bad_request = (anthropic.BadRequestError, 400, "invalid_request_error", "bad field")
        cases = [
            (
                self.api_error(*unauthorized),
                "Authentication failed. Check ANTHROPIC_API_KEY in .env.",
            ),
            (
                self.api_error(anthropic.RateLimitError, 429, "rate_limit_error", "slow down"),
                "Rate limited by the Anthropic API (slow down). Wait a minute and retry.",
            ),
            (
                self.api_error(anthropic.NotFoundError, 404, "not_found_error", "model: nope"),
                "The API answered 404 not found (model: nope). If that names the model, check "
                "llm.model in config/settings.yaml (now 'claude-sonnet-5-5').",
            ),
            (self.api_error(*bad_request), "Anthropic API error 400: bad field"),
        ]
        for error, expected in cases:
            with self.subTest(error=type(error).__name__):
                self.assertEqual(self.describe(error), expected)

    def test_a_spend_limit_is_not_reported_as_a_rate_limit(self):
        for cls in (
            anthropic.EnforcedSpendLimitReachedError,
            anthropic.ContractSpendLimitReachedError,
        ):
            with self.subTest(cls=cls.__name__):
                described = self.describe(
                    self.api_error(cls, 429, "rate_limit_error", "monthly limit")
                )
                self.assertIn("reached its spend limit (monthly limit)", described)
                self.assertIn("Waiting will not help", described)
                self.assertNotIn("Wait a minute", described)

    def connection_error(self):
        request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
        return anthropic.APIConnectionError(request=request)

    def test_a_connection_error_is_worded_by_when_it_happened(self):
        error = self.connection_error()
        self.assertTrue(self.describe(error).startswith("Could not reach the Anthropic API"))
        self.assertTrue(self.describe(error, mid_run=True).startswith("The connection to the"))

    def test_a_connection_lost_while_streaming_reads_as_dropped_mid_run(self):
        turn = message([search("a"), results()])
        error = failure(FakeSDK(Broken(turn, self.connection_error(), after=2)))
        self.assertTrue(str(error).startswith("The connection to the Anthropic API dropped"))
        self.assertIn("at least 100 input tokens and 1 web searches", str(error))

    def test_a_resume_that_cannot_connect_is_not_described_as_mid_run(self):
        # The earlier turn finished cleanly, so its counters must not leak into this failure.
        paused = message([search("a"), results()], stop_reason="pause_turn", searches=15)
        error = failure(FakeSDK(paused, self.connection_error()))
        self.assertTrue(str(error).startswith("Could not reach the Anthropic API"))
        self.assertIn("Already used: 100 input / 10 output tokens, 15 web searches.", str(error))
        self.assertNotIn("The request that failed", str(error))

    def test_an_error_body_with_a_structured_message_cannot_crash_the_error_path(self):
        # A proxy in front of the API can put anything in the error body.
        request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
        body = {"error": {"type": {"odd": 1}, "message": {"detail": "nested"}}}
        response = httpx2.Response(400, request=request, json=body, headers={"request-id": "req_1"})
        error = anthropic.BadRequestError("400", response=response, body=body)
        self.assertEqual(
            str(failure(FakeSDK(error))),
            "Anthropic API error 400: the response was not an API error body; request id req_1",
        )

    def test_real_errors_raised_by_a_request_end_as_one_llm_error(self):
        error = self.api_error(anthropic.RateLimitError, 429, "rate_limit_error", "slow down")
        self.assertIn("Rate limited by the Anthropic API (slow down)", str(failure(FakeSDK(error))))


class ConstructionTests(unittest.TestCase):
    def test_missing_credentials_fail_before_any_request(self):
        no_key = NS(api_key=None, auth_token=None, credentials=None)
        with self.assertRaises(LLMError) as raised:
            make_client(no_key)
        self.assertIn("ANTHROPIC_API_KEY", str(raised.exception))

    def test_an_unknown_effort_level_is_rejected(self):
        with self.assertRaises(LLMError) as raised:
            make_client(FakeSDK(), effort="extreme")
        expected = "llm.effort must be one of low, medium, high, xhigh, max"
        self.assertIn(expected, str(raised.exception))


class StatusErrorTests(unittest.TestCase):
    def test_overload_inside_an_open_stream_reads_as_retryable(self):
        error = NS(status_code=200, type="overloaded_error", api_message="Overloaded", message="x")
        self.assertIn("rate limited or overloaded mid-run", _describe_status_error(error))

    def test_other_errors_inside_an_open_stream_name_their_type(self):
        error = NS(status_code=200, type="api_error", api_message="boom", message="boom (type)")
        self.assertEqual(
            _describe_status_error(error),
            "The Anthropic API ended the stream early (api_error): boom",
        )

    def test_http_errors_keep_their_status_code_and_request_id(self):
        error = NS(status_code=400, type="invalid", api_message="bad", request_id="req_1")
        self.assertEqual(
            _describe_status_error(error), "Anthropic API error 400: bad; request id req_1"
        )

    def test_a_body_that_is_not_an_api_error_is_not_dumped(self):
        error = NS(status_code=502, type=None, api_message=None, message="<html>long page</html>")
        self.assertEqual(
            _describe_status_error(error),
            "Anthropic API error 502: the response was not an API error body",
        )


if __name__ == "__main__":
    unittest.main()
