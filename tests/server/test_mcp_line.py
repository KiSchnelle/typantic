"""mcp NAME in this process: its loop on pipes, both forms of MCP, its sentences."""

import contextlib
import fcntl
import http.server
import io
import json
import os
import select
import socket
import socketserver
import subprocess
import sys
import threading
import time
from importlib import metadata
from pathlib import Path

import pytest
import uvicorn
from conftest import (
    CLOSED,
    REPLACEABLE,
    Fake,
    closed,
    programs,
    replaceable,
    tag_of,
)
from starlette.testclient import TestClient

from typantic import _names
from typantic.app import registry
from typantic.console import invoke
from typantic.server import Mcp, ai, app, mcp_line, mcp_messages, private
from typantic.server.ai_calls import Calls
from typantic.server.ai_tools import TOOLS
from typantic.server.http import LIMIT, application, private_application
from typantic.server.jobs import Jobs
from typantic.server.mcp_line import Line, Started
from typantic.server.mcp_messages import Handling, described, introduction
from typantic.server.store import Store
from typantic.server.tools import Tools

DEADLINE = 30.0
PROMPTLY = 2.0
"""The seconds within which an end of input ends what it ends."""
VERSION = metadata.version(_names.PACKAGE)
HOST = "gpu-ws.example"
HERE = private.Host(HOST, answered=True)
META = {
    "io.modelcontextprotocol/protocolVersion": "2026-07-28",
    "io.modelcontextprotocol/clientCapabilities": {},
}
INFO = {"name": _names.PACKAGE, "version": VERSION}
STAMP = {"io.modelcontextprotocol/serverInfo": INFO}
INTRODUCTION = (
    "Runs the command-line tools installed here (formtool, imgtool) as jobs on this "
    "person's own job server, and reads their state, logs, results and files. These "
    "are not CI jobs. Start with list_commands, then describe_command. launch_job "
    "answers at once; follow the job with get_job and wait_seconds 30. Give each "
    "launch its own key; repeat one that got no answer with the same key. Your "
    "launches are listed as launched by helper; you stop only those."
)
NO_SERVER = (
    "No server is running for this store. Tell the person, who starts it in a "
    "terminal of their own."
)
ELSEWHERE = (
    "This store's server was started last on login1.cluster.example; this command "
    "reaches it only there, and only while it runs. Tell the person."
)
GONE = "The server runs, but its private file is gone. Tell the person."
ENDED = (
    "The server ended before it answered this call, which may have been carried "
    "out. Tell the person; once it runs again, call again (launch_job with the "
    "same key starts nothing new)."
)
SILENT = "The server did not answer this call within 300 s. Tell the person."


def started(store, *, version=VERSION, names=("formtool", "imgtool"), caller="helper"):
    return Started(version=version, names=list(names), caller=caller, store=store)


class Speaking:
    """The loop on pipes, in a thread: lines in, answers out."""

    def __init__(self, start):
        reading, self.sent = os.pipe()
        self.answered, writing = os.pipe()
        self.input = os.fdopen(self.sent, "wb")
        self.output = os.fdopen(writing, "wb")
        self.line = Line(os.fdopen(reading, "rb"), self.output, start)
        self.thread = threading.Thread(target=self.line.read, daemon=True)
        self.thread.start()
        self.buffer = b""

    def send(self, *messages):
        for message in messages:
            if isinstance(message, bytes):
                self.input.write(message)
            else:
                self.input.write(json.dumps(message).encode() + b"\n")
        self.input.flush()

    def raw(self, seconds=DEADLINE):
        """The next line written, as it was written, within some seconds."""
        deadline = time.monotonic() + seconds
        while b"\n" not in self.buffer:
            left = deadline - time.monotonic()
            ready, _, _ = select.select([self.answered], [], [], max(left, 0))
            if not ready:
                pytest.fail(f"no answer within {seconds} s")
            chunk = os.read(self.answered, 65536)
            if not chunk:
                pytest.fail("the output ended")
            self.buffer += chunk
        line, _, self.buffer = self.buffer.partition(b"\n")
        return line

    def answer(self, seconds=DEADLINE):
        return json.loads(self.raw(seconds))

    def quiet(self, seconds=0.3):
        """Whether nothing is written for some seconds."""
        ready, _, _ = select.select([self.answered], [], [], seconds)
        return not ready and not self.buffer

    def end(self, seconds=DEADLINE):
        """End the input; whether the loop ended within some seconds."""
        if not self.input.closed:
            self.input.close()
        self.thread.join(seconds)
        return not self.thread.is_alive()

    def close(self):
        self.end()
        self.line.reading.close()
        with contextlib.suppress(OSError):
            self.output.close()
        if self.answered is not None:
            os.close(self.answered)


@pytest.fixture
def store(tmp_path):
    made = tmp_path / "store"
    made.mkdir()
    return made


@pytest.fixture
def speaking(store, monkeypatch):
    monkeypatch.setattr(private, "host", lambda: HERE)
    made = Speaking(started(store))
    yield made
    made.close()


def request(rid, method, params=None, *, modern=True):
    given = dict(params or {})
    if modern:
        given["_meta"] = {**META, **given.get("_meta", {})}
    message = {"jsonrpc": "2.0", "id": rid, "method": method}
    if given:
        message["params"] = given
    return message


def called(rid, tool, arguments=None, *, modern=True):
    params = {"name": tool}
    if arguments is not None:
        params["arguments"] = arguments
    return request(rid, "tools/call", params, modern=modern)


def error(rid, code, message, *data):
    told = {"code": code, "message": message}
    if data:
        told["data"] = data[0]
    return {"jsonrpc": "2.0", "id": rid, "error": told}


def result(rid, found, *, modern=True):
    if modern:
        found = {**found, "resultType": "complete", "_meta": STAMP}
    return {"jsonrpc": "2.0", "id": rid, "result": found}


def told(rid, text, data=None, *, modern=True):
    content = [{"type": "text", "text": text}]
    if data is None:
        return result(rid, {"content": content, "isError": True}, modern=modern)
    found = {"content": content, "structuredContent": data, "isError": False}
    return result(rid, found, modern=modern)


PING = request(99, "ping")
PONG = result(99, {})


def test_empty_lines_are_passed_over(speaking):
    speaking.send(b"\n", b"  \t\r\n", PING)

    assert speaking.answer() == PONG


@pytest.mark.parametrize(
    "line",
    [
        b"\xff\xfe{}\n",
        b"{\n",
        b"not json\n",
        b'{"a": NaN}\n',
        b"-Infinity\n",
        b"[" * 100_000 + b"\n",
        b'{"jsonrpc": "2.0", "id": 1e400, "method": "ping"}\n',
        b'{"jsonrpc": "2.0", "id": -1E+309, "method": "ping"}\n',
    ],
    ids=[
        "no UTF-8",
        "a cut object",
        "words",
        "NaN",
        "an infinity",
        "too deep",
        "an id beyond a float's range",
        "one below it",
    ],
)
def test_a_line_that_is_no_utf_8_or_no_json_is_a_parse_error(speaking, line):
    speaking.send(line, PING)

    assert speaking.raw() == (
        b'{"jsonrpc":"2.0","id":null,"error":{"code":-32700,"message":"Parse error"}}'
    )
    assert speaking.answer() == PONG


def test_a_document_the_parser_gives_up_on_is_no_json(monkeypatch):
    # How deep the parser goes before it gives up depends on the interpreter
    # and on the stack it runs on, so here it is made to give up.
    def gives_up(*_arguments, **_keywords):
        raise RecursionError

    monkeypatch.setattr(json, "loads", gives_up)

    with pytest.raises(ValueError, match="the document is nested too deep"):
        mcp_messages.loads(b"[]")


def test_a_number_beyond_a_float_s_range_in_a_call_is_no_json_and_is_not_sent(
    speaking, door
):
    speaking.send(
        b'{"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": '
        b'"list_jobs", "arguments": {"limit": 1e400}}}\n',
        PING,
    )

    assert speaking.answer() == error(None, -32700, "Parse error")
    assert speaking.answer() == PONG
    assert door.asked == []


@pytest.mark.parametrize("message", [[PING], [], 5, "ping", None])
def test_a_line_that_is_no_object_is_an_invalid_request_without_an_id(
    speaking, message
):
    speaking.send(message, PING)

    assert speaking.answer() == error(None, -32600, "Invalid Request")
    assert speaking.answer() == PONG


@pytest.mark.parametrize(
    ("message", "rid"),
    [
        ({"id": 7, "method": "ping"}, 7),
        ({"jsonrpc": "1.0", "id": "a", "method": "ping"}, "a"),
        ({"jsonrpc": 2.0, "id": 1.5, "method": "ping"}, 1.5),
        ({"jsonrpc": "2.0", "id": 3, "method": 5}, 3),
        ({"jsonrpc": "2.0", "id": 3, "method": None}, 3),
        ({"jsonrpc": "2.0", "id": True, "method": 5}, None),
        ({"jsonrpc": "2.0", "id": {"n": 1}, "method": ["ping"]}, None),
        ({"jsonrpc": "2.0", "method": 5}, None),
        ({"jsonrpc": "2.0", "id": None, "method": "ping"}, None),
        ({"jsonrpc": "2.0", "id": False, "method": "ping"}, None),
        ({"jsonrpc": "2.0", "id": [1], "method": "ping"}, None),
    ],
)
def test_an_object_that_is_no_request_is_invalid_with_its_id_where_it_has_one(
    speaking, message, rid
):
    speaking.send(message, PING)

    assert speaking.answer() == error(rid, -32600, "Invalid Request")
    assert speaking.answer() == PONG


@pytest.mark.parametrize(
    "message",
    [
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "method": "tools/list", "params": {"_meta": META}},
        {"jsonrpc": "2.0", "id": 5, "result": {}},
        {"jsonrpc": "2.0", "id": 6, "error": {"code": -1, "message": "no"}},
    ],
    ids=["a notification", "a request without id", "a result", "an error"],
)
def test_notifications_and_answers_from_the_ai_program_get_no_answer(speaking, message):
    speaking.send(message, PING)

    assert speaking.answer() == PONG
    assert speaking.quiet()


def test_a_fault_while_a_request_is_handled_is_an_internal_error_and_the_next_is_read(
    speaking, monkeypatch, capsys
):
    def broken(*arguments):
        raise RuntimeError("a fault of its own")

    older = Handling._older
    monkeypatch.setattr(Handling, "_older", broken)
    speaking.send(request(4, "tools/list", modern=False))

    assert speaking.answer() == error(4, -32603, "Internal error")
    monkeypatch.setattr(Handling, "_older", older)
    speaking.send(PING)
    assert speaking.answer() == PONG
    printed = capsys.readouterr().err
    assert "Traceback (most recent call last)" in printed
    assert "RuntimeError: a fault of its own" in printed


def test_a_fault_while_a_notification_is_handled_is_told_and_the_next_is_read(
    speaking, monkeypatch, capsys
):
    def broken(*arguments):
        raise RuntimeError("a fault of its own")

    monkeypatch.setattr(Line, "_notified", broken)
    speaking.send({"jsonrpc": "2.0", "method": "notifications/cancelled"}, PING)

    assert speaking.answer() == PONG
    assert speaking.quiet()
    printed = capsys.readouterr().err
    assert "Traceback (most recent call last)" in printed
    assert "RuntimeError: a fault of its own" in printed


def unwritable(rid):
    """``dumps`` as the command has it, failing on the answers under one id.

    ``Internal error`` is written.
    """
    real = mcp_line.dumps

    def dumps(message):
        error = message.get("error")
        internal = isinstance(error, dict) and error["code"] == -32603
        if message.get("id") == rid and not internal:
            msg = "maximum recursion depth exceeded while encoding a JSON object"
            raise RecursionError(msg)
        return real(message)

    return dumps


@pytest.mark.parametrize(
    ("line", "rid"),
    [
        (request(5, "ping", {"_meta": {mcp_messages.PROTOCOL: {"a": 1}}}), 5),
        ({"jsonrpc": "2.0", "id": [5], "method": "ping"}, None),
    ],
    ids=["its id", "an id that is no text or number"],
)
def test_an_answer_that_cannot_be_written_is_an_internal_error_and_the_next_is_read(
    speaking, monkeypatch, capsys, line, rid
):
    monkeypatch.setattr(mcp_line, "dumps", unwritable(rid))
    speaking.send(line, PING)

    assert speaking.answer() == error(rid, -32603, "Internal error")
    assert speaking.answer() == PONG
    printed = capsys.readouterr().err
    assert "Traceback (most recent call last)" in printed
    assert "RecursionError: maximum recursion depth exceeded" in printed


def test_a_call_s_answer_that_cannot_be_written_is_an_internal_error(
    speaking, door, monkeypatch, capsys
):
    monkeypatch.setattr(mcp_line, "dumps", unwritable(6))
    speaking.send(called(6, "list_projects"))

    assert speaking.answer() == error(6, -32603, "Internal error")
    speaking.send(PING)
    assert speaking.answer() == PONG
    assert "RecursionError" in capsys.readouterr().err


def test_a_cancel_whose_request_id_is_no_text_or_number_ends_nothing(speaking, capsys):
    depth = 38_500
    deep = b'{"a":' * depth + b"1" + b"}" * depth
    speaking.send(
        b'{"jsonrpc":"2.0","method":"notifications/cancelled","params":{"requestId":'
        + deep
        + b"}}\n",
        PING,
    )

    answer = speaking.answer()
    if answer != PONG:
        # A reader whose limit lies below this depth finds the line no JSON.
        assert answer == error(None, -32700, "Parse error")
        answer = speaking.answer()
    assert answer == PONG
    assert speaking.quiet()
    assert capsys.readouterr().err == ""


def test_each_answer_is_one_line_of_compact_json(speaking):
    speaking.send(request("a b", "ping"))

    assert speaking.raw() == (
        b'{"jsonrpc":"2.0","id":"a b","result":{"resultType":"complete","_meta":'
        b'{"io.modelcontextprotocol/serverInfo":{"name":"'
        + _names.PACKAGE.encode()
        + b'","version":"'
        + VERSION.encode()
        + b'"}}}}'
    )


class Trickling:
    """An output that takes each write in pieces, letting other threads in between."""

    def __init__(self):
        self.taken = bytearray()

    def write(self, data):
        for start in range(0, len(data), 4096):
            self.taken += data[start : start + 4096]
            time.sleep(0.001)
        return len(data)

    def flush(self):
        time.sleep(0.001)


def test_two_long_answers_at_once_are_each_written_whole(store):
    writing = Trickling()
    line = Line(io.BytesIO(), writing, started(store))
    answers = {rid: result(rid, {"text": f"{rid}" * 100_000}) for rid in (1, 2)}
    both = threading.Barrier(2)

    def write(rid):
        both.wait()
        line.write(answers[rid])

    threads = [threading.Thread(target=write, args=(rid,)) for rid in answers]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(DEADLINE)

    *lines, rest = bytes(writing.taken).split(b"\n")
    found = sorted((json.loads(written) for written in lines), key=lambda a: a["id"])
    assert rest == b""
    assert found == [answers[1], answers[2]]


def test_text_beyond_ascii_is_written_escaped(speaking):
    speaking.send(request("é\ud800", "nope"))

    assert speaking.raw() == (
        b'{"jsonrpc":"2.0","id":"\\u00e9\\ud800","error":{"code":-32601,'
        b'"message":"Method not found","data":"nope"}}'
    )


def test_the_new_form_s_envelope_needs_both_keys(speaking):
    speaking.send(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "server/discover",
            "params": {"_meta": {"io.modelcontextprotocol/protocolVersion": "x"}},
        }
    )

    assert speaking.answer() == error(
        1,
        -32602,
        "params._meta must carry io.modelcontextprotocol/protocolVersion and "
        "io.modelcontextprotocol/clientCapabilities",
    )


@pytest.mark.parametrize("version", ["2025-11-25", "2027-03-30", 7])
def test_another_version_of_the_new_form_is_refused_with_the_one_supported(
    speaking, version
):
    meta = {"io.modelcontextprotocol/protocolVersion": version}
    speaking.send(request(2, "server/discover", {"_meta": meta}))

    assert speaking.answer() == error(
        2,
        -32022,
        "Unsupported protocol version",
        {"supported": ["2026-07-28"], "requested": version},
    )


def test_server_discover_answers_the_version_the_tools_and_the_introduction(speaking):
    speaking.send(request(1, "server/discover"))

    assert speaking.answer() == result(
        1,
        {
            "supportedVersions": ["2026-07-28"],
            "capabilities": {"tools": {}},
            "instructions": INTRODUCTION,
            "ttlMs": 0,
            "cacheScope": "private",
        },
    )


@pytest.mark.parametrize("params", [{}, {"cursor": "next"}])
def test_tools_list_in_the_new_form_answers_the_tools_kept_a_minute(speaking, params):
    speaking.send(request(2, "tools/list", params))

    assert speaking.answer() == result(
        2, {"tools": described(), "ttlMs": 60_000, "cacheScope": "private"}
    )


def test_ping_in_the_new_form_answers_nothing_but_who_answers(speaking):
    speaking.send(request(3, "ping"))

    assert speaking.answer() == result(3, {})


@pytest.mark.parametrize(
    "method", ["initialize", "resources/list", "tasks/get", "subscriptions/listen"]
)
def test_any_other_method_of_the_new_form_is_not_found(speaking, method):
    speaking.send(request(4, method))

    assert speaking.answer() == error(4, -32601, "Method not found", method)


@pytest.mark.parametrize(
    ("asked", "answered"),
    [
        ("2024-11-05", "2024-11-05"),
        ("2025-03-26", "2025-03-26"),
        ("2025-06-18", "2025-06-18"),
        ("2025-11-25", "2025-11-25"),
        ("2026-07-28", "2025-11-25"),
        ("2023-01-01", "2025-11-25"),
        (None, "2025-11-25"),
        (["2024-11-05"], "2025-11-25"),
    ],
)
def test_initialize_answers_the_version_asked_where_it_is_one_of_the_older_form(
    speaking, asked, answered
):
    params = {"capabilities": {}, "clientInfo": {"name": "helper", "version": "1"}}
    if asked is not None:
        params["protocolVersion"] = asked
    speaking.send(request(1, "initialize", params, modern=False))

    assert speaking.answer() == result(
        1,
        {
            "protocolVersion": answered,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": INFO,
            "instructions": INTRODUCTION,
        },
        modern=False,
    )


@pytest.mark.parametrize("params", [None, {}, {"cursor": "x"}])
def test_the_older_form_lists_the_tools_and_answers_a_ping(speaking, params):
    listed = {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}
    pinged = {"jsonrpc": "2.0", "id": 3, "method": "ping"}
    if params is not None:
        listed["params"] = pinged["params"] = params
    speaking.send(listed, pinged)

    assert speaking.answer() == result(2, {"tools": described()}, modern=False)
    assert speaking.answer() == result(3, {}, modern=False)


@pytest.mark.parametrize("meta", [None, {"progressToken": 1}, "x"])
def test_a_request_without_the_new_form_s_version_is_of_the_older_form(speaking, meta):
    params = {} if meta is None else {"_meta": meta}
    speaking.send({"jsonrpc": "2.0", "id": 5, "method": "server/discover", **params})
    speaking.send({"jsonrpc": "2.0", "id": 6, "method": "ping", "params": params})

    assert speaking.answer() == error(5, -32601, "Method not found", "server/discover")
    assert speaking.answer() == result(6, {}, modern=False)


def test_the_tools_are_listed_with_their_schemas_and_hints_and_no_output_schema():
    listed = described()

    assert [tool["name"] for tool in listed] == [tool.name for tool in TOOLS]
    for tool, definition in zip(listed, TOOLS, strict=True):
        assert tool == {
            "name": definition.name,
            "title": definition.title,
            "description": definition.description,
            "inputSchema": definition.arguments.model_json_schema(),
            "annotations": dict(definition.hints),
        }
        assert tool["inputSchema"]["type"] == "object"
        assert tool["inputSchema"]["additionalProperties"] is False


def test_the_introduction_names_the_tools_and_the_caller():
    assert introduction(["formtool", "imgtool"], "helper") == INTRODUCTION
    assert introduction([], "helper") == INTRODUCTION.replace(
        "formtool, imgtool", "none is installed now"
    )


def test_the_introduction_lists_names_while_it_stays_within_512_characters():
    names = [f"tool{number}" for number in range(1, 14)]
    base = len(INTRODUCTION.replace("formtool, imgtool", ""))

    cut = introduction(names, "helper")
    eleven = INTRODUCTION.replace(
        "formtool, imgtool", f"{', '.join(names[:11])} and 2 more"
    )

    assert base == 431
    assert cut == INTRODUCTION.replace(
        "formtool, imgtool", f"{', '.join(names[:10])} and 3 more"
    )
    assert len(cut) == 511
    assert len(eleven) == 519
    assert introduction(names[:3], "helper") == INTRODUCTION.replace(
        "formtool, imgtool", "tool1, tool2, tool3"
    )


def test_the_introduction_counts_the_tools_where_not_even_one_name_fits():
    long = "t" * 82

    assert introduction([long], "helper") == INTRODUCTION.replace(
        "formtool, imgtool", "1 is installed now"
    )
    assert introduction([long, "imgtool"], "helper") == INTRODUCTION.replace(
        "formtool, imgtool", "2 are installed now"
    )


def brackets(tools, caller="helper"):
    """The introduction with these words in its brackets."""
    return mcp_messages.INTRODUCTION.format(tools=tools, caller=caller)


def test_the_introduction_is_cut_at_512_characters_to_the_character():
    fits, over, other = "a" * 70, "a" * 71, "b" * 9

    assert len(brackets(f"{fits}, {other}")) == 512
    assert introduction([fits, other], "helper") == brackets(f"{fits}, {other}")
    assert len(brackets(f"{over}, {other}")) == 513
    assert len(brackets(f"{over} and 1 more")) == 513
    assert introduction([over, other], "helper") == brackets("2 are installed now")
    assert len(brackets(f"{fits} and 2 more")) == 512
    assert introduction([fits, other, "c"], "helper") == brackets(f"{fits} and 2 more")
    assert len(brackets(f"{over} and 2 more")) == 513
    assert introduction([over, other, "c"], "helper") == brackets("3 are installed now")


@pytest.mark.parametrize("count", [0, 1, 2, 13, 100])
def test_the_introduction_stays_within_512_characters_for_every_name(count):
    names = [f"tool{number}" for number in range(1, count + 1)]

    found = {length: introduction(names, "h" * length) for length in range(1, 65)}

    assert max(len(text) for text in found.values()) <= 512
    for length, text in found.items():
        assert text.endswith(f"launched by {'h' * length}; you stop only those.")


def test_with_a_name_of_64_characters_and_the_tools_counted_it_is_511_characters():
    assert len(brackets("9999 are installed now", "h" * 64)) == 511
    assert len(brackets("", "helper")) == 512 - 81


class Accepting(socketserver.ThreadingUnixStreamServer):
    """A server of a socket file that takes 64 connections waiting, as a real one."""

    daemon_threads = True
    request_queue_size = 64


class Door:
    """A stand-in of the server's private file: it answers what a test sets.

    Each request is kept with its headers and its body, read and as it came;
    ``reply`` gives a status,
    a content type and the bytes to answer, or ``None`` to close the connection
    without an answer. While ``held`` is cleared, each request waits for it.
    """

    def __init__(self, file):
        self.file = file
        self.asked = []
        self.waiting = 0
        self.answered = 0
        self.held = threading.Event()
        self.held.set()
        self.lock = threading.Lock()
        self.reply = lambda asked: (
            200,
            "application/json",
            json.dumps({"data": {"projects": []}, "text": '{"projects":[]}'}).encode(),
        )
        door = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                body = self.rfile.read(int(self.headers["content-length"]))
                asked = {
                    "path": self.path,
                    "headers": dict(self.headers.items()),
                    "body": json.loads(body),
                    "raw": body,
                }
                with door.lock:
                    door.asked.append(asked)
                    door.waiting += 1
                door.held.wait(DEADLINE)
                with door.lock:
                    door.waiting -= 1
                replied = door.reply(asked)
                if replied is not None:
                    status, kind, content = replied
                    self.send_response(status)
                    self.send_header("content-type", kind)
                    self.send_header("content-length", str(len(content)))
                    self.end_headers()
                    self.wfile.write(content)
                with door.lock:
                    door.answered += 1

            def log_message(self, *arguments):
                pass

        self.server = Accepting(os.fspath(file), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def close(self):
        self.held.set()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(DEADLINE)


def until(condition, seconds=DEADLINE):
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, "the condition did not come to hold"
        time.sleep(0.01)


def serve_json(store, **fields):
    record = {"format": 1, "port": 8800, "host": HOST, "pid": os.getpid(), **fields}
    (store / "server.json").write_text(json.dumps(record), encoding="utf-8")


@pytest.fixture
def door(store):
    folder = private.folder()
    assert private.refused_folder(folder) is None
    made = Door(folder / "c76d2c514b79.sock")
    serve_json(store, socket=str(made.file))
    yield made
    made.close()


def test_a_call_is_one_post_with_its_version_caller_tool_and_arguments(speaking, door):
    speaking.send(called(1, "get_job", {"job_id": "j1", "wait_seconds": 3}))

    assert speaking.answer() == told(1, '{"projects":[]}', {"projects": []})
    (asked,) = door.asked
    assert asked["path"] == "/call"
    assert asked["body"] == {
        "version": VERSION,
        "caller": "helper",
        "tool": "get_job",
        "arguments": {"job_id": "j1", "wait_seconds": 3},
    }
    headers = {key.lower(): value for key, value in asked["headers"].items()}
    assert headers["host"] == "localhost"
    assert headers["content-type"] == "application/json"
    assert "origin" not in headers
    assert "sec-fetch-site" not in headers


def test_text_beyond_ascii_is_sent_on_as_utf_8_and_a_lone_surrogate_as_its_escape(
    speaking, door
):
    speaking.send(called(25, "check_settings", {"settings": {"message": "é😀"}}))
    speaking.answer()
    speaking.send(
        b'{"jsonrpc": "2.0", "id": 26, "method": "tools/call", "params": {"name": '
        b'"check_settings", "arguments": {"settings": {"\\ud800": "a\\\\\\udfff"}}}}\n'
    )
    speaking.answer()

    first, second = door.asked
    assert '"message":"é😀"'.encode() in first["raw"]
    assert len(first["raw"]) == int(first["headers"]["Content-Length"])
    assert b'{"\\ud800":"a\\\\\\udfff"}' in second["raw"]
    assert second["body"]["arguments"] == {"settings": {"\ud800": "a\\\udfff"}}


def test_a_call_without_arguments_sends_an_empty_object_in_the_older_form(
    speaking, door
):
    speaking.send(called(2, "list_projects", modern=False))

    assert speaking.answer() == told(
        2, '{"projects":[]}', {"projects": []}, modern=False
    )
    assert door.asked[0]["body"]["arguments"] == {}


@pytest.mark.parametrize(
    ("params", "message"),
    [
        ({"name": "delete_job"}, "Unknown tool: delete_job"),
        ({}, "Unknown tool: null"),
        ({"name": 5}, "Unknown tool: 5"),
        ({"name": "get_job", "arguments": []}, "arguments must be an object"),
        ({"name": "get_job", "arguments": None}, "arguments must be an object"),
        ({"name": "get_job", "arguments": "j1"}, "arguments must be an object"),
    ],
)
@pytest.mark.parametrize("modern", [True, False])
def test_a_call_of_no_tool_or_without_an_object_is_refused_before_it_is_sent(
    speaking, door, params, message, modern
):
    speaking.send(request(3, "tools/call", params, modern=modern))

    assert speaking.answer() == error(3, -32602, message)
    assert door.asked == []


def test_a_refusal_s_text_is_what_the_ai_reads(speaking, door):
    refusal = "helper did not launch job j1; an AI program stops only its own jobs"
    door.reply = lambda asked: (
        403,
        "application/json",
        json.dumps({"error": refusal, "text": refusal}).encode(),
    )
    speaking.send(called(4, "stop_job", {"job_id": "j1"}))

    assert speaking.answer() == told(4, refusal)


@pytest.mark.parametrize(
    ("status", "kind", "content"),
    [
        (500, "text/plain", b"Internal Server Error"),
        (502, "application/json", b'{"error": "no text"}'),
        (200, "application/json", b'{"text": "no data"}'),
        (200, "application/json", b'{"data": {}, "text": 5}'),
        (200, "application/json", b"[1]"),
        (200, "application/json", b'{"data": NaN, "text": "x"}'),
        (200, "application/json", b"\xff"),
    ],
)
def test_an_answer_without_a_text_to_read_is_said_with_its_status(
    speaking, door, status, kind, content
):
    door.reply = lambda asked: (status, kind, content)
    speaking.send(called(5, "list_projects"))

    assert speaking.answer() == told(
        5,
        f"The server answered this call in a way this command cannot read (status "
        f"{status}). Tell the person.",
    )


def test_no_server_json_is_no_server(speaking):
    speaking.send(called(6, "list_projects"))

    assert speaking.answer() == told(6, NO_SERVER)


@pytest.mark.parametrize("text", ["{", '{"format": 1, "port": 8800}', "[]"])
def test_a_server_json_that_cannot_be_read_is_no_server(speaking, store, text):
    (store / "server.json").write_text(text, encoding="utf-8")
    speaking.send(called(7, "list_projects"))

    assert speaking.answer() == told(7, NO_SERVER)


def test_a_server_of_another_host_is_named_with_its_host(speaking, door, store):
    serve_json(store, host="login1.cluster.example", socket=str(door.file))
    speaking.send(called(8, "list_projects"))

    assert speaking.answer() == told(8, ELSEWHERE)
    assert door.asked == []


def test_the_host_is_asked_for_at_the_first_call_and_kept(store, door, monkeypatch):
    asked = []

    def host():
        asked.append(1)
        return private.Host(HOST, answered=True)

    monkeypatch.setattr(private, "host", host)
    made = Speaking(started(store))
    try:
        made.send(request(1, "server/discover"), PING)
        made.answer()
        made.answer()
        before = list(asked)
        made.send(called(2, "list_projects"), called(3, "list_projects"))
        answers = [made.answer(), made.answer()]
    finally:
        made.close()

    assert before == []
    assert sorted(answer["id"] for answer in answers) == [2, 3]
    assert asked == [1]


def test_a_name_taken_because_the_lookup_did_not_answer_is_asked_again(
    store, door, monkeypatch
):
    answers = iter(
        [
            subprocess.TimeoutExpired(["hostname", "-f"], 2),
            subprocess.CompletedProcess([], 0, f"{HOST}\n", ""),
        ]
    )
    asked = []

    def run_tool(argv, *, timeout):
        asked.append((argv, timeout))
        answer = next(answers)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(socket, "getfqdn", lambda: "localhost")
    monkeypatch.setattr(socket, "gethostname", lambda: "gpu-ws")
    monkeypatch.setattr(private, "run_tool", run_tool)
    made = Speaking(started(store))
    try:
        said = []
        for number in range(1, 4):
            made.send(called(number, "list_projects"))
            said.append(made.answer())
    finally:
        made.close()

    assert said == [
        told(
            1,
            "This store's server was started last on gpu-ws.example; this command "
            "reaches it only there, and only while it runs. Tell the person.",
        ),
        told(2, '{"projects":[]}', {"projects": []}),
        told(3, '{"projects":[]}', {"projects": []}),
    ]
    assert asked == [(["hostname", "-f"], 2)] * 2
    assert len(door.asked) == 2


def ended_pid():
    """The pid of a process that has ended and was reaped."""
    child = subprocess.Popen(["true"])  # noqa: S607 - the system's true
    child.wait(DEADLINE)
    return child.pid


def refusing_file():
    file = private.folder() / "c76d2c514b79.sock"
    private.refused_folder(file.parent)
    listening = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listening.bind(os.fspath(file))
    listening.close()
    return file


def open_folder():
    folder = private.folder()
    private.refused_folder(folder)
    folder.chmod(0o755)
    return folder


@pytest.mark.parametrize(
    "where",
    ["no socket", "file missing", "file refusing", "folder open", "folder no folder"],
)
@pytest.mark.parametrize("pid", ["ended", "another account's", "zero"])
def test_a_server_whose_process_has_ended_is_no_server_whatever_fails(
    speaking, store, monkeypatch, where, pid
):
    file = private.folder() / "c76d2c514b79.sock"
    if where == "file refusing":
        file = refusing_file()
    elif where == "folder open":
        open_folder()
    elif where == "folder no folder":
        private.folder().write_text("", encoding="utf-8")
    fields = {} if where == "no socket" else {"socket": str(file)}
    number = {"ended": ended_pid(), "another account's": 1, "zero": 0}[pid]
    if pid == "another account's":
        real = os.kill

        def kill(asked, signal):
            if asked == 1:
                raise PermissionError(1, "Operation not permitted")
            return real(asked, signal)

        monkeypatch.setattr(os, "kill", kill)
    serve_json(store, pid=number, **fields)
    speaking.send(called(9, "list_projects"))

    assert speaking.answer() == told(9, NO_SERVER)


@pytest.mark.parametrize("where", ["no socket", "file missing", "file refusing"])
def test_a_server_that_runs_without_its_file_says_the_file_is_gone(
    speaking, store, where
):
    file = private.folder() / "c76d2c514b79.sock"
    private.refused_folder(file.parent)
    if where == "file refusing":
        file = refusing_file()
    fields = {} if where == "no socket" else {"socket": str(file)}
    serve_json(store, **fields)
    speaking.send(called(10, "list_projects"))

    assert speaking.answer() == told(10, GONE)


def test_a_folder_that_may_not_be_used_is_said_with_its_reason(speaking, store):
    folder = open_folder()
    serve_json(store, socket=str(folder / "c76d2c514b79.sock"))
    speaking.send(called(11, "list_projects"))

    assert speaking.answer() == told(
        11,
        f"This command cannot reach the server: {folder} is open to other accounts "
        "(mode 0755). Tell the person.",
    )


def test_a_folder_that_may_not_be_used_is_refused_before_anything_is_sent(
    speaking, door
):
    door.file.parent.chmod(0o755)
    speaking.send(called(11, "list_projects"))

    assert speaking.answer() == told(
        11,
        f"This command cannot reach the server: {door.file.parent} is open to "
        "other accounts (mode 0755). Tell the person.",
    )
    assert door.asked == []


@pytest.mark.parametrize("why", REPLACEABLE)
def test_a_store_another_account_can_replace_is_said_before_server_json_is_read(
    speaking, store, door, monkeypatch, why
):
    reason = replaceable(monkeypatch, store, why)
    read = []
    real = private.read_served
    monkeypatch.setattr(
        private, "read_served", lambda file: (read.append(file), real(file))[1]
    )
    speaking.send(called(22, "list_projects"))

    assert speaking.answer() == told(
        22, f"This command cannot reach the server: {reason}. Tell the person."
    )
    assert read == []
    assert door.asked == []


@pytest.mark.parametrize("kept", CLOSED)
def test_a_store_closed_to_other_accounts_writes_reaches_the_server(
    speaking, store, door, monkeypatch, kept
):
    closed(monkeypatch, store, kept)
    speaking.send(called(23, "list_projects"))

    assert speaking.answer() == told(23, '{"projects":[]}', {"projects": []})
    assert len(door.asked) == 1


def test_a_store_reached_through_a_link_reaches_the_server(
    store, door, tmp_path, monkeypatch
):
    monkeypatch.setattr(private, "host", lambda: HERE)
    linked = tmp_path / "linked"
    linked.symlink_to(store)
    made = Speaking(started(linked))
    try:
        made.send(called(24, "list_projects"))
        answer = made.answer()
    finally:
        made.close()

    assert answer == told(24, '{"projects":[]}', {"projects": []})
    assert len(door.asked) == 1


def test_a_link_at_server_json_is_not_followed_and_is_no_server(
    speaking, store, door, tmp_path
):
    elsewhere = tmp_path / "elsewhere.json"
    (store / "server.json").rename(elsewhere)
    (store / "server.json").symlink_to(elsewhere)
    before = elsewhere.read_bytes()
    speaking.send(called(25, "list_projects"))

    assert speaking.answer() == told(25, NO_SERVER)
    assert door.asked == []
    assert elsewhere.read_bytes() == before


def test_a_call_takes_no_lock_while_a_server_holds_the_store_s(
    speaking, door, store, monkeypatch
):
    held = os.open(store / "server.json", os.O_RDWR)
    taken = []
    flock, lockf = fcntl.flock, fcntl.lockf
    monkeypatch.setattr(
        fcntl, "flock", lambda *asked: (taken.append(asked), flock(*asked))[1]
    )
    monkeypatch.setattr(
        fcntl, "lockf", lambda *asked: (taken.append(asked), lockf(*asked))[1]
    )
    try:
        flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        speaking.send(called(12, "list_projects"))
        answer = speaking.answer()
    finally:
        os.close(held)

    assert answer == told(12, '{"projects":[]}', {"projects": []})
    assert taken == []
    assert len(door.asked) == 1


def test_a_connection_that_breaks_once_the_call_is_sent_may_have_been_carried_out(
    speaking, door
):
    door.reply = lambda asked: None
    speaking.send(called(12, "launch_job", {"command": "imgtool resize", "key": "k"}))

    assert speaking.answer() == told(12, ENDED)
    assert len(door.asked) == 1


def test_a_call_not_answered_in_time_says_so(speaking, door, monkeypatch):
    monkeypatch.setattr(mcp_line, "CALL_TIMEOUT", 0.3)
    door.held.clear()
    speaking.send(called(13, "list_projects"))

    assert speaking.answer() == told(13, SILENT)
    assert SILENT == mcp_line.SILENT


def test_a_fault_while_a_call_is_passed_on_is_an_internal_error(
    speaking, monkeypatch, capsys
):
    def broken(*arguments):
        raise RuntimeError("a fault of its own")

    monkeypatch.setattr(Line, "passed", broken)
    speaking.send(called(14, "list_projects"))

    assert speaking.answer() == error(14, -32603, "Internal error")
    assert "RuntimeError: a fault of its own" in capsys.readouterr().err


def test_a_call_whose_thread_cannot_start_is_an_internal_error_and_the_next_is_read(
    speaking, monkeypatch, capsys
):
    def start(thread):
        message = "can't start new thread"
        raise RuntimeError(message)

    monkeypatch.setattr(threading.Thread, "start", start)
    speaking.send(called(21, "list_projects"), PING)

    assert speaking.answer() == error(21, -32603, "Internal error")
    assert speaking.answer() == PONG
    assert "RuntimeError: can't start new thread" in capsys.readouterr().err
    assert speaking.line._workers == 0
    assert speaking.line._under_way == {}


def test_a_failed_worker_spawn_does_not_leak_workers_or_run_the_failed_call(
    speaking, door, monkeypatch, capsys
):
    real_start = threading.Thread.start
    door.held.clear()
    speaking.send(called(1, "list_projects"))
    until(lambda: door.waiting == 1)

    def fail_start(thread):
        message = "can't start new thread"
        raise RuntimeError(message)

    monkeypatch.setattr(threading.Thread, "start", fail_start)
    speaking.send(called(2, "list_projects"), PING)
    assert speaking.answer() == error(2, -32603, "Internal error")
    assert speaking.answer() == PONG
    assert speaking.line._workers == 1
    assert "2" not in speaking.line._under_way
    assert "RuntimeError: can't start new thread" in capsys.readouterr().err

    monkeypatch.setattr(threading.Thread, "start", real_start)
    door.held.set()
    assert speaking.answer()["id"] == 1
    speaking.send(called(3, "list_projects"))
    assert speaking.answer()["id"] == 3
    until(lambda: not speaking.line._under_way)
    assert len(door.asked) == 2


def test_answers_are_written_in_the_order_they_are_ready(speaking, door):
    door.held.clear()
    speaking.send(called(15, "list_projects"))
    until(lambda: door.waiting == 1)
    speaking.send(PING, request(16, "tools/list", modern=False))

    first = speaking.answer()
    second = speaking.answer()
    door.held.set()

    assert (first, second["id"]) == (PONG, 16)
    assert speaking.answer()["id"] == 15


def test_a_cancelled_call_s_answer_is_not_written_and_the_server_s_work_goes_on(
    speaking, door
):
    door.held.clear()
    speaking.send(called(17, "list_projects"), called("18", "list_projects"))
    until(lambda: door.waiting == 2)
    speaking.send(
        {"jsonrpc": "2.0", "method": "notifications/cancelled"},
        {"jsonrpc": "2.0", "method": "notifications/cancelled", "params": [17]},
        {"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {}},
        {
            "jsonrpc": "2.0",
            "method": "notifications/other",
            "params": {"requestId": 17},
        },
        {
            "jsonrpc": "2.0",
            "method": "notifications/cancelled",
            "params": {"requestId": 99},
        },
        {
            "jsonrpc": "2.0",
            "method": "notifications/cancelled",
            "params": {"requestId": 18},
        },
        {
            "jsonrpc": "2.0",
            "method": "notifications/cancelled",
            "params": {"requestId": 17, "reason": "the person stopped"},
        },
        PING,
    )
    assert speaking.answer() == PONG
    door.held.set()
    until(lambda: door.answered == 2)
    until(lambda: not speaking.line._under_way)
    speaking.send(request(19, "ping"))

    assert speaking.answer()["id"] == "18"
    assert speaking.answer() == result(19, {})
    assert speaking.quiet()
    assert len(door.asked) == 2


def test_at_most_32_calls_are_passed_on_at_once_and_the_33rd_waits(speaking, door):
    door.held.clear()
    speaking.send(*(called(number, "list_projects") for number in range(33)))
    until(lambda: door.waiting == 32)
    speaking.send(PING)

    assert speaking.answer() == PONG
    assert speaking.quiet(0.5)
    assert (door.waiting, len(door.asked)) == (32, 32)
    door.held.set()
    answers = [speaking.answer() for _ in range(33)]
    assert sorted(answer["id"] for answer in answers) == list(range(33))
    assert len(door.asked) == 33


def test_queued_calls_use_bounded_workers_and_skip_cancelled_ones(speaking, door):
    door.held.clear()
    before_threads = threading.active_count()
    speaking.send(*(called(number, "list_projects") for number in range(32)))
    until(lambda: door.waiting == 32)
    speaking.send(
        *(called(number, "list_projects") for number in range(32, 82)),
        {
            "jsonrpc": "2.0",
            "method": "notifications/cancelled",
            "params": {"requestId": 0},
        },
        called(0, "list_projects"),
        {
            "jsonrpc": "2.0",
            "method": "notifications/cancelled",
            "params": {"requestId": 32},
        },
        called(32, "list_projects"),
        {
            "jsonrpc": "2.0",
            "method": "notifications/cancelled",
            "params": {"requestId": 33},
        },
        PING,
    )
    assert speaking.answer() == PONG
    peak_extra = threading.active_count() - before_threads
    assert speaking.line._workers == 32

    door.held.set()
    answers = [speaking.answer() for _ in range(81)]
    until(lambda: not speaking.line._under_way)

    # 32 worker threads + 32 fake server handler threads, never 84 client threads.
    assert peak_extra <= 70
    assert sorted(answer["id"] for answer in answers) == [
        number for number in range(82) if number != 33
    ]
    assert len(door.asked) == 82


def test_the_end_of_input_ends_the_loop_at_once_and_nothing_more_is_written(
    speaking, door
):
    door.held.clear()
    speaking.send(called(20, "list_projects"))
    until(lambda: door.waiting == 1)

    assert speaking.end(PROMPTLY)
    assert speaking.line.ended is True
    assert door.waiting == 1
    door.held.set()
    until(lambda: door.answered == 1)
    until(lambda: not speaking.line._under_way)
    speaking.output.close()
    assert os.read(speaking.answered, 65536) == b""


@pytest.fixture
def exits(monkeypatch):
    """``os._exit`` stood in for: each status it was called with, and the thread."""
    called_with = []

    def exit_(status):
        called_with.append((status, threading.current_thread()))

    monkeypatch.setattr(os, "_exit", exit_)
    return called_with


def test_an_answer_whose_output_is_closed_ends_the_process_from_its_thread(
    speaking, door, exits
):
    door.held.clear()
    speaking.send(called(21, "list_projects"))
    until(lambda: door.waiting == 1)
    os.close(speaking.answered)
    speaking.answered = None
    speaking.send(PING)
    until(lambda: len(exits) == 1)
    door.held.set()
    until(lambda: len(exits) == 2)
    with contextlib.suppress(OSError):
        speaking.output.close()
    speaking.line.write(PONG)

    assert [status for status, _ in exits] == [0, 0, 0]
    assert exits[0][1] is speaking.thread
    assert exits[1][1] not in {speaking.thread, threading.main_thread()}
    assert exits[2][1] is threading.main_thread()


class Real:
    """The server's own application of the private file, in this process."""

    def __init__(self, store, tools, kinds=None):
        self.store = Store(store)
        self.store.projects.mkdir(parents=True)
        self.store.jobs.mkdir()
        self.store.write_default()
        programs(self.store, "helper")
        self.jobs = jobs = Jobs(self.store, tools, kinds=kinds, every=None)
        self.calls = calls = Calls(tools, self.store, jobs, port=8800)
        door = private.path(HOST, self.store.root)
        bound = private.make(door)
        serve_json(store, socket=str(door))
        self.server = uvicorn.Server(
            uvicorn.Config(
                private_application(calls, jobs, closing=threading.Event()),
                lifespan="off",
                log_level="warning",
                access_log=False,
            )
        )
        self.thread = threading.Thread(
            target=self.server.run, kwargs={"sockets": [bound.socket]}, daemon=True
        )
        self.thread.start()
        until(lambda: self.server.started)

    def close(self):
        self.server.should_exit = True
        self.thread.join(DEADLINE)


@pytest.fixture(scope="module")
def tools():
    return Tools()


@pytest.fixture
def real(store, tools):
    made = Real(store, tools)
    yield made
    made.close()


def test_a_command_of_another_version_is_told_so_by_the_server(
    real, store, monkeypatch
):
    monkeypatch.setattr(private, "host", lambda: HERE)
    made = Speaking(started(store, version="0.8.0"))
    try:
        made.send(called(1, "list_projects"))
        answer = made.answer()
    finally:
        made.close()

    text = (
        f"The AI program's command is version 0.8.0 and the server {VERSION}. Tell "
        "the person, who starts the server again where it is the older, or "
        "else reconnects the AI program to its MCP server."
    )
    stamp = {"io.modelcontextprotocol/serverInfo": {**INFO, "version": "0.8.0"}}
    assert answer == {
        "jsonrpc": "2.0",
        "id": 1,
        "result": {
            "content": [{"type": "text", "text": text}],
            "isError": True,
            "resultType": "complete",
            "_meta": stamp,
        },
    }


def test_a_name_the_server_does_not_know_is_told_so_by_the_server(
    real, store, monkeypatch
):
    monkeypatch.setattr(private, "host", lambda: HERE)
    made = Speaking(started(store, caller="other"))
    try:
        made.send(called(1, "list_projects", modern=False))
        answer = made.answer()
    finally:
        made.close()

    assert answer == told(
        1,
        "other is not an AI program this server knows: it was removed or never "
        "added. Tell the person.",
        modern=False,
    )


def test_a_call_the_server_answers_gives_its_data_and_its_text(real, speaking):
    speaking.send(called(2, "list_projects"))

    answer = speaking.answer()
    data = answer["result"]["structuredContent"]
    assert [project["project"] for project in data["projects"]] == ["default"]
    assert answer == told(
        2, json.dumps(data, separators=(",", ":"), ensure_ascii=False), data
    )


SECRET = bytes(range(32))
"""The secret of the start the page's application is made for."""


def test_long_text_beyond_ascii_is_launched_through_the_command_as_at_an_address(
    store, tools, monkeypatch
):
    # 200,000 letters are 400,000 bytes of UTF-8 as an AI program sends them,
    # and 1,200,000 escaped as ASCII, past the private file's 1 MiB.
    monkeypatch.setattr(private, "host", lambda: HERE)
    made = Real(store, tools, kinds={"local": Fake(store / "jobs")})
    page = application(
        tools,
        made.store,
        made.jobs,
        calls=made.calls,
        secret=SECRET,
        token="vQ3kT9xLr2mWb7nY0sPq4Hc8",
        cookie="c",
        machine="login1",
    )
    line = Speaking(started(store))
    message = "é" * 200_000
    launch = {"command": "imgtool fail", "settings": {"message": message}}
    sent = called(28, "launch_job", {**launch, "key": "at the address"}, modern=False)
    try:
        line.send(called(27, "launch_job", {**launch, "key": "through the line"}))
        through = line.answer()["result"]
        with TestClient(page, base_url="http://127.0.0.1:8800") as client:
            answer = client.post(
                f"/mcp/helper/{ai.key(SECRET, 'helper', tag_of('helper'))}",
                content=json.dumps(sent, ensure_ascii=False).encode(),
                headers={"content-type": "application/json"},
            )
    finally:
        line.close()
        made.close()

    at_the_address = answer.json()["result"]
    for found in (through, at_the_address):
        assert found["isError"] is False
        assert found["structuredContent"]["settings"] == {"message": message}
    assert [summary["by"] for summary in made.jobs.summaries()] == ["helper"] * 2


def compact(message):
    """A message as MCP's clients write it: compact JSON, as one line."""
    return json.dumps(message, separators=(",", ":")).encode() + b"\n"


def test_a_compact_call_of_short_items_is_carried_out_by_the_command_as_at_an_address(
    store, tools, monkeypatch
):
    # 400,000 numbers are about 800 KB as MCP's clients send them, and 1.2 MB
    # with a space after each comma, past the private file's 1 MiB.
    monkeypatch.setattr(private, "host", lambda: HERE)
    made = Real(store, tools)
    page = application(
        tools,
        made.store,
        made.jobs,
        calls=made.calls,
        secret=SECRET,
        token="vQ3kT9xLr2mWb7nY0sPq4Hc8",
        cookie="c",
        machine="login1",
    )
    line = Speaking(started(store))
    numbers = [0] * 400_000
    check = {"command": "formtool total", "settings": {"value": numbers}}
    sent = compact(called(31, "check_settings", check, modern=False))
    try:
        line.send(sent)
        through = line.answer()
        with TestClient(page, base_url="http://127.0.0.1:8800") as client:
            answer = client.post(
                f"/mcp/helper/{ai.key(SECRET, 'helper', tag_of('helper'))}",
                content=sent,
                headers={"content-type": "application/json"},
            )
    finally:
        line.close()
        made.close()

    assert 780_000 < len(sent) < LIMIT
    assert through == answer.json()
    assert through["result"]["isError"] is False
    assert through["result"]["structuredContent"]["settings"] == numbers


def test_a_lone_surrogate_through_the_command_is_refused_by_the_server(real, speaking):
    speaking.send(
        b'{"jsonrpc": "2.0", "id": 28, "method": "tools/call", "params": {"name": '
        b'"check_settings", "arguments": {"command": "imgtool fail", "settings": '
        b'{"message": "\\ud800"}}}}\n'
    )

    assert speaking.answer() == told(
        28,
        "the request body holds a lone surrogate, which is no character",
        modern=False,
    )


def test_run_reads_its_start_and_answers_with_standard_output_on_standard_error(
    tmp_path, monkeypatch
):
    seen = {}
    taken = Line.read

    def read(self):
        seen["stdout"] = sys.stdout
        seen["started"] = self.started
        print("printed while it runs")  # noqa: T201 - where print goes is the test
        taken(self)

    given = io.TextIOWrapper(io.BytesIO(json.dumps(PING).encode() + b"\n"))
    shown = io.TextIOWrapper(io.BytesIO())
    errors = io.StringIO()
    monkeypatch.setattr(Line, "read", read)
    monkeypatch.setattr(sys, "stdin", given)
    monkeypatch.setattr(sys, "stdout", shown)
    monkeypatch.setattr(sys, "stderr", errors)
    monkeypatch.setenv("HOME", str(tmp_path))

    mcp_line.run(Mcp(name="helper", store=Path("~/a/../.store")))

    assert seen["stdout"] is errors
    assert sys.stdout is shown
    assert seen["started"] == Started(
        version=VERSION,
        names=["formtool", "imgtool"],
        caller="helper",
        store=tmp_path / ".store",
    )
    assert (
        shown.buffer.getvalue()
        == json.dumps(PONG, separators=(",", ":")).encode() + b"\n"
    )
    assert errors.getvalue() == "printed while it runs\n"


def test_run_names_each_installed_tool_once_sorted_from_its_entry_point_alone(
    monkeypatch, tmp_path
):
    class Entry:
        def __init__(self, name):
            self.name = name

        def load(self):
            raise AssertionError("no tool is loaded")

    def entry_points(*, group):
        assert group == _names.APPS_GROUP
        return [Entry("imgtool"), Entry("b"), Entry("imgtool")]

    seen = {}
    monkeypatch.setattr(metadata, "entry_points", entry_points)
    monkeypatch.setattr(
        Line, "read", lambda self: seen.update(names=self.started.names)
    )
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO()))
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(io.BytesIO()))

    mcp_line.run(Mcp(name="helper", store=tmp_path))

    assert seen["names"] == ["b", "imgtool"]


RULE = "\u2500"


def test_the_app_s_page_lists_mcp_beside_serve_and_the_ai_group():
    page = invoke(registry(app), ["--help"])

    assert page.exit_code == 0
    assert page.stdout == (
        "Serve the installed tools and their jobs.\n"
        "\n"
        f"USAGE {RULE * 74}\n"
        f"  {_names.SCRIPT} [OPTIONS] COMMAND\n"
        "\n"
        f"COMMANDS {RULE * 71}\n"
        "  serve                       Serve the installed tools and their jobs to a\n"
        "                              browser and to AI programs.\n"
        "  ai                          Add, list and remove the AI programs that may "
        "use\n"
        "                              the server.\n"
        "  mcp                         What an AI program starts to reach the running\n"
        "                              server.\n"
        "\n"
        f"OPTIONS {RULE * 72}\n"
        "  --version                   Show the version.\n"
        "  --completion <shell>        Print a completion script for bash, zsh or "
        "fish.\n"
        "\n"
        f"HELP {RULE * 75}\n"
        "  -h, --help                  Show this page.\n"
    )


def test_the_command_is_mcp_with_its_name_and_its_store():
    helped = invoke(registry(app), ["mcp", "--help"])

    assert helped.exit_code == 0
    assert helped.stdout.splitlines()[0] == (
        "What an AI program starts to reach the running server."
    )
    assert (
        "  NAME <text>                 The AI program's name, as ai add was given it.\n"
        in helped.stdout
    )
    assert "  --store <path>              The folder of the server's projects and" in (
        helped.stdout
    )
    assert Mcp.model_fields["store"].default == Path(f"~/{_names.STORE}")


def program(store, *arguments, host=None):
    """The real command on a store, its private root the test's; its host given."""
    named = ""
    if host is not None:
        named = f"private.host = lambda: private.Host({host!r}, answered=True); "
    code = (
        "import pathlib, sys; "
        f"from {_names.PACKAGE}.server import private; "
        f"private.ROOT = pathlib.Path({str(private.ROOT)!r}); "
        f"{named}"
        f"from {_names.PACKAGE}.server import app; app.main()"
    )
    return [
        sys.executable,
        "-c",
        code,
        "mcp",
        "helper",
        "--store",
        str(store),
        *arguments,
    ]


def test_the_real_command_prints_nothing_waits_and_ends_with_its_input(store):
    process = subprocess.Popen(  # noqa: S603 - the interpreter running these tests
        program(store),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        ready, _, _ = select.select([process.stdout, process.stderr], [], [], 1.0)
        waiting = process.poll() is None
        out, err = process.communicate(timeout=DEADLINE)
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate(timeout=DEADLINE)

    assert ready == []
    assert waiting is True
    assert (process.returncode, out, err) == (0, b"", b"")


def test_the_real_command_ends_at_once_with_its_input_while_a_call_is_under_way(
    store, door
):
    door.held.clear()
    process = subprocess.Popen(  # noqa: S603 - the interpreter running these tests
        program(store, host=HOST),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        process.stdin.write(json.dumps(called(1, "list_projects")).encode() + b"\n")
        process.stdin.flush()
        until(lambda: door.waiting == 1)
        began = time.monotonic()
        process.stdin.close()
        status = process.wait(timeout=DEADLINE)
        took = time.monotonic() - began
        out, err = process.stdout.read(), process.stderr.read()
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=DEADLINE)
        process.stdout.close()
        process.stderr.close()

    assert (status, out, err) == (0, b"", b"")
    assert took < PROMPTLY
    assert door.waiting == 1


MARGIN = 200
"""The levels a line is read beyond those its answer is written, so that the
command, in a process of its own, reads it too."""


def nested(depth):
    """A JSON object nested as deep as asked, as bytes."""
    return b'{"a":' * depth + b"1" + b"}" * depth


def deepest(fits, highest=200_000):
    """The greatest depth up to ``highest`` at which ``fits`` holds; 0 for none."""
    low, high = 0, highest + 1
    while low + 1 < high:
        middle = (low + high) // 2
        if fits(middle):
            low = middle
        else:
            high = middle
    return low


def versioned(depth):
    """A ping whose protocol version is an object nested as deep as asked."""
    return (
        b'{"jsonrpc":"2.0","id":5,"method":"ping","params":{"_meta":{'
        b'"io.modelcontextprotocol/protocolVersion":'
        + nested(depth)
        + b',"io.modelcontextprotocol/clientCapabilities":{}}}}'
    )


def read_at(depth):
    """Whether a ping whose version is nested so deep is read."""
    try:
        mcp_messages.loads(versioned(depth))
    except ValueError:
        return False
    return True


def written_at(depth):
    """Whether the answer that echoes a version nested so deep is written."""
    value = 1
    for _ in range(depth):
        value = {"a": value}
    try:
        mcp_messages.dumps({"error": {"data": {"requested": value}}})
    except RecursionError:
        return False
    return True


def test_a_version_nested_deeper_than_its_answer_is_written_ends_not_the_command(
    store,
):
    # The answer echoes the version as deep as it came, so only where JSON is
    # read deeper than it is written is there such a line.
    reads, writes = deepest(read_at), deepest(written_at)
    if reads - writes < MARGIN:
        pytest.skip("this Python writes JSON as deep as it reads it")
    depth = (reads + writes) // 2

    done = subprocess.run(  # noqa: S603 - the interpreter running these tests
        program(store),
        input=versioned(depth) + b"\n" + json.dumps(PING).encode() + b"\n",
        capture_output=True,
        timeout=DEADLINE,
        check=False,
    )

    assert done.returncode == 0
    assert [json.loads(line) for line in done.stdout.splitlines()] == [
        error(5, -32603, "Internal error"),
        PONG,
    ]
    assert b"RecursionError" in done.stderr


def test_the_handling_of_messages_loads_nothing_of_the_http_stack_nor_of_the_server():
    code = (
        "import json, sys\n"
        f"import {_names.PACKAGE}.server.mcp_messages\n"
        "print(json.dumps(sorted(sys.modules)))\n"
    )

    done = subprocess.run(  # noqa: S603 - the interpreter running these tests
        [sys.executable, "-I", "-c", code],
        capture_output=True,
        text=True,
        check=False,
    )

    assert done.returncode == 0, done.stderr
    loaded = json.loads(done.stdout)
    server = f"{_names.PACKAGE}.server"
    assert not [name for name in loaded if name.startswith(("starlette", "uvicorn"))]
    assert not [
        name
        for name in loaded
        if name
        in {
            f"{server}.{module}"
            for module in ("http", "jobs", "files", "ai_calls", "serve", "mcp_line")
        }
    ]
    assert f"{server}.mcp_messages" in loaded


def test_a_fresh_command_loads_nothing_of_the_http_stack_nor_of_the_rest_of_the_server(
    store, tmp_path
):
    listed = tmp_path / "modules.json"
    code = (
        "import json, pathlib, sys\n"
        f"from {_names.PACKAGE}.server import private, mcp_line\n"
        f"private.ROOT = pathlib.Path({str(private.ROOT)!r})\n"
        "written = mcp_line.Line.write\n"
        "def write(self, message):\n"
        f"    pathlib.Path({str(listed)!r}).write_text(\n"
        "        json.dumps(sorted(sys.modules))\n"
        "    )\n"
        "    written(self, message)\n"
        "mcp_line.Line.write = write\n"
        f"from {_names.PACKAGE}.server import app\n"
        "app.main()\n"
    )
    process = subprocess.Popen(  # noqa: S603 - the interpreter running these tests
        [sys.executable, "-I", "-c", code, "mcp", "helper", "--store", str(store)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        process.stdin.write(json.dumps(request(1, "server/discover")).encode() + b"\n")
        process.stdin.flush()
        ready, _, _ = select.select([process.stdout], [], [], DEADLINE)
        first = process.stdout.readline() if ready else b""
    finally:
        process.kill()
        process.communicate(timeout=DEADLINE)

    loaded = json.loads(listed.read_text(encoding="utf-8"))
    server = f"{_names.PACKAGE}.server"
    assert json.loads(first)["id"] == 1
    assert not [name for name in loaded if name.startswith(("starlette", "uvicorn"))]
    assert not [
        name
        for name in loaded
        if name
        in {
            f"{server}.{module}"
            for module in ("http", "jobs", "files", "ai_calls", "serve")
        }
    ]
    assert f"{server}.mcp_line" in loaded


def test_read_only_call_does_not_create_missing_private_folder(speaking, store):
    folder = private.folder()
    assert not folder.exists()
    serve_json(store, pid=ended_pid(), socket=str(folder / "c76d2c514b79.sock"))

    speaking.send(called(12, "list_projects"))
    assert speaking.answer() == told(12, NO_SERVER)
    assert not folder.exists()

    serve_json(store, pid=os.getpid(), socket=str(folder / "c76d2c514b79.sock"))
    speaking.send(called(13, "list_projects"))
    assert speaking.answer() == told(
        13,
        f"This command cannot reach the server: {folder} is not there. "
        "Tell the person.",
    )
    assert not folder.exists()


@pytest.mark.parametrize(
    ("message", "rid"),
    [
        ({"jsonrpc": "2.0"}, None),
        ({"jsonrpc": "2.0", "id": 7}, 7),
        (
            {
                "jsonrpc": "2.0",
                "id": 8,
                "result": {},
                "error": {"code": -1, "message": "x"},
            },
            8,
        ),
    ],
    ids=[
        "missing method without id",
        "missing method with id",
        "both result and error",
    ],
)
def test_object_missing_method_and_no_response_is_invalid_request(
    speaking, message, rid
):
    speaking.send(message, PING)

    assert speaking.answer() == error(rid, -32600, "Invalid Request")
    assert speaking.answer() == PONG


@pytest.mark.parametrize("bad_params", [[], [1, 2], "x", 1, 5, True])
def test_non_object_params_is_refused_with_invalid_params(speaking, bad_params):
    speaking.send(
        {"jsonrpc": "2.0", "id": 9, "method": "ping", "params": bad_params}, PING
    )

    assert speaking.answer() == error(9, -32602, "params must be an object")
    assert speaking.answer() == PONG


def test_a_request_whose_params_are_null_is_answered_as_one_without(speaking):
    speaking.send(
        {"jsonrpc": "2.0", "method": "notifications/cancelled", "params": None},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": None},
        {"jsonrpc": "2.0", "id": 3, "method": "ping", "params": None},
    )

    assert speaking.answer() == result(2, {"tools": described()}, modern=False)
    assert speaking.answer() == result(3, {}, modern=False)


@pytest.mark.parametrize(
    "raw",
    [
        b'{"jsonrpc":"2.0","id":1,"method":"ping","id":2}',
        b'{"jsonrpc":"2.0","id":1,"method":"ping","\\u0069d":2}',
        b'{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"list_projects","name":"list_jobs"}}',
    ],
    ids=["duplicate top key", "escaped duplicate key", "duplicate nested key"],
)
def test_duplicate_json_keys_return_parse_error(speaking, raw):
    speaking.send(raw + b"\n", PING)

    assert speaking.answer() == error(None, -32700, "Parse error")
    assert speaking.answer() == PONG


def test_connect_timeout_answers_silent_instead_of_gone(speaking, store, monkeypatch):
    folder = private.folder()
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    serve_json(store, pid=os.getpid(), socket=str(folder / "c76d2c514b79.sock"))

    def slow_connect(self):
        raise TimeoutError("timed out")

    monkeypatch.setattr(mcp_line._Privately, "connect", slow_connect)
    speaking.send(called(14, "list_projects"))

    assert speaking.answer() == told(14, SILENT)
