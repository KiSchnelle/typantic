"""MCP at an AI program's address on the page's port: its checks, its forms, its calls.

Each test speaks to the page's application in this process, through starlette's
test client at ``http://127.0.0.1:8800`` (its own name, ``testserver``, is no
name the address takes), or by an ASGI call of its own where the client cannot
send what is asked: a request without ``Host``, or a connection that ends.
"""

import asyncio
import io
import json
import threading
import time
from contextlib import nullcontext
from datetime import date
from importlib import metadata

import anyio
import pytest
from conftest import Clock, Fake, programs, tag_of
from starlette.testclient import TestClient

from typantic import _names
from typantic.server import ai, http, mcp_messages
from typantic.server.ai_calls import Calls
from typantic.server.closed import at_start
from typantic.server.http import application, private_application
from typantic.server.jobs import Jobs, Launch
from typantic.server.mcp_line import Line, Started
from typantic.server.states import Listed
from typantic.server.store import Store
from typantic.server.tools import Refusal, Tools

VERSION = metadata.version(_names.PACKAGE)
TOKEN = "vQ3kT9xLr2mWb7nY0sPq4Hc8"
COOKIE = f"{_names.PACKAGE}_3f1c9a0b5e27"
SECRET = bytes(range(32))
"""The secret of the start the application is made for."""
BASE = "http://127.0.0.1:8800"
DEADLINE = 30.0
PROMPTLY = 2.0
"""The seconds within which a wait ends once what ends it has come."""
JSON = {"content-type": "application/json"}
META = {
    "io.modelcontextprotocol/protocolVersion": "2026-07-28",
    "io.modelcontextprotocol/clientCapabilities": {},
}
MODERN = {"mcp-protocol-version": "2026-07-28"}
"""The version's header of the newer form, which every newer request sends."""
STAMP = {
    "io.modelcontextprotocol/serverInfo": {"name": _names.PACKAGE, "version": VERSION}
}
NOT_VALID = (
    "This AI program's address is not valid: the server started again since it was "
    "copied, or the AI program was removed or never added. Tell the person, who "
    "opens the page anew from the server's Open: line and copies the address again "
    "from Tools."
)
BY_POST = (
    "This is an AI program's address: give it to the AI program as its MCP server; "
    "a browser cannot use it."
)
FOREIGN = "a request from another origin changes nothing"
STOPPING = "the server is stopping"
LONE = "the request body holds a lone surrogate, which is no character"
UNKNOWN = (
    "helper is not an AI program this server knows: it was removed or never "
    "added. Tell the person."
)


@pytest.fixture(scope="module")
def tools():
    """The tools installed beside the tests, described once for the module."""
    return Tools()


@pytest.fixture
def store(tmp_path, monkeypatch):
    """A store with the default project and holiday, and the AI program helper.

    holiday's folder holds one file, and its location is ``here``.
    """
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    photos = tmp_path / "photos"
    photos.mkdir()
    (photos / "p1.png").write_bytes(b"png")
    made = Store(tmp_path / "store")
    made.projects.mkdir(parents=True)
    made.jobs.mkdir()
    made.write_default()
    (made.projects / "holiday.json").write_text(
        json.dumps({"roots": [str(photos)], "locations": {"here": {"kind": "local"}}}),
        encoding="utf-8",
    )
    programs(made, "helper")
    return made


@pytest.fixture
def fake(store):
    return Fake(store.jobs)


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def jobs(store, tools, fake, clock):
    return Jobs(
        store, tools, kinds={"local": fake}, clock=clock, every=None, delete_wait=0
    )


@pytest.fixture
def calls(tools, store, jobs):
    return Calls(tools, store, jobs, port=8800)


@pytest.fixture
def app(tools, store, jobs, calls):
    return application(
        tools,
        store,
        jobs,
        calls=calls,
        secret=SECRET,
        token=TOKEN,
        cookie=COOKIE,
        machine="login1",
    )


@pytest.fixture
def client(app):
    with TestClient(app, base_url=BASE) as made:
        yield made


def key_of(name="helper", secret=SECRET, tag=None):
    """The key of an AI program ``programs`` added, at a start of this secret."""
    return ai.key(secret, name, tag_of(name) if tag is None else tag)


def address(name="helper", key=None):
    return f"/mcp/{name}/{key_of(name) if key is None else key}"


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


def posted(client, message, *, headers=None, path=None):
    """A message posted to the address, as JSON.

    A request in the newer form's envelope carries that form's version header,
    as every newer request does; any other message carries none.
    """
    content = message if isinstance(message, bytes) else json.dumps(message).encode()
    params = message.get("params") if isinstance(message, dict) else None
    newer = isinstance(params, dict) and "_meta" in params
    sent = {**JSON, **(MODERN if newer else {}), **(headers or {})}
    return client.post(path or address(), content=content, headers=sent)


def error(rid, code, message, *data):
    told = {"code": code, "message": message}
    if data:
        told["data"] = data[0]
    return {"jsonrpc": "2.0", "id": rid, "error": told}


def refused(sentence):
    """One of the address's own refusals, as it is written."""
    return error(None, -31000, sentence)


def result(rid, found, *, modern=True):
    if modern:
        found = {**found, "resultType": "complete", "_meta": STAMP}
    return {"jsonrpc": "2.0", "id": rid, "result": found}


def whole(answer, status, message, *, allow=None):
    """An answer compared whole: status, headers and body as dumps writes it."""
    assert answer.status_code == status, answer.content
    assert answer.headers["cache-control"] == "no-store"
    assert answer.headers.get("allow") == allow
    if message is None:
        assert answer.content == b""
        assert "content-type" not in answer.headers
        return
    assert answer.headers["content-type"] == "application/json"
    assert answer.content == mcp_messages.dumps(message)


def told(answer, *, modern=True):
    """A call's result at the address: its text, and its data or None for a refusal."""
    assert answer.status_code == 200, answer.content
    found = answer.json()["result"]
    if modern:
        assert (found.pop("resultType"), found.pop("_meta")) == ("complete", STAMP)
    assert "resultType" not in found
    assert "_meta" not in found
    (content,) = found["content"]
    assert found["isError"] is (found.get("structuredContent") is None)
    return content["text"], found.get("structuredContent")


# -- 4.1: the address's own refusals, in their order --------------------------


@pytest.mark.parametrize(
    "headers",
    [
        {"origin": "http://other.example"},
        {"origin": "null"},
        {"sec-fetch-site": "cross-site"},
        {"host": "evil.example:8800"},
        {"host": "[::2]:8800"},
        {"host": "127.0.0.1.evil.example"},
        {"host": "localhost:"},
    ],
)
def test_a_page_of_another_site_or_another_host_s_name_is_refused_first(
    client, headers
):
    whole(posted(client, request(1, "ping"), headers=headers), 403, refused(FOREIGN))


@pytest.mark.parametrize("method", ["GET", "POST", "DELETE", "OPTIONS"])
def test_another_site_is_refused_by_any_method_also_at_a_path_that_does_not_fit(
    client, method
):
    for path in (address(), "/mcp", "/.well-known/oauth-authorization-server"):
        answer = client.request(
            method, path, headers={"origin": "http://other.example"}
        )
        whole(answer, 403, refused(FOREIGN))


@pytest.mark.parametrize(
    "host",
    [
        "127.0.0.1:8800",
        "LOCALHOST:9000",
        "localhost",
        "127.0.0.1",
        "[::1]",
        "[::1]:8800",
    ],
)
def test_a_host_that_names_127_0_0_1_or_localhost_at_any_port_is_let_in(client, host):
    answer = posted(client, request(1, "ping"), headers={"host": host})

    whole(answer, 200, result(1, {}))


def test_an_origin_of_the_host_s_own_and_a_same_origin_fetch_are_let_in(client):
    answer = posted(
        client,
        request(1, "ping"),
        headers={"origin": BASE, "sec-fetch-site": "same-origin"},
    )

    whole(answer, 200, result(1, {}))


def asgi(app, path, *, method="POST", headers=(), body=b"", end=False):
    """An ASGI call of its own; what was sent, and how long it took.

    ``headers`` are given as they are, ``Host`` among them only where given.
    ``body`` is bytes, or a list of the pieces it arrives in. Once the body is
    read, a next read ends the connection where ``end`` is True, and waits for
    ever otherwise.
    """
    pieces = body if isinstance(body, list) else [body]
    given = [
        {"type": "http.request", "body": piece, "more_body": True} for piece in pieces
    ]
    given[-1]["more_body"] = False
    sent = []

    async def receive():
        if given:
            return given.pop(0)
        if end:
            return {"type": "http.disconnect"}
        await asyncio.Event().wait()
        return {}  # pragma: no cover - the wait above never ends

    async def send(message):
        sent.append(message)

    began = time.monotonic()
    asyncio.run(app(scope_of(path, headers, method=method), receive, send))
    return sent, time.monotonic() - began


def scope_of(path, headers, *, method="POST"):
    """An ASGI request's scope, its headers as they are given."""
    return {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "root_path": "",
        "headers": [(name.encode(), value.encode()) for name, value in headers],
        "client": ("127.0.0.1", 50000),
        "server": ("127.0.0.1", 8800),
    }


NEWER = [
    ("host", "127.0.0.1:8800"),
    ("content-type", "application/json"),
    ("mcp-protocol-version", "2026-07-28"),
]
"""The headers of a request in the newer form, as an ASGI call gives them."""


def sent_whole(sent):
    """The status and body an ASGI call was sent."""
    start, *bodies = sent
    return start["status"], b"".join(part.get("body", b"") for part in bodies)


def test_a_request_without_host_is_refused_as_another_site_s(app):
    sent, _ = asgi(
        app,
        address(),
        headers=[("content-type", "application/json")],
        body=json.dumps(request(1, "ping", modern=False)).encode(),
    )

    assert sent_whole(sent) == (403, mcp_messages.dumps(refused(FOREIGN)))


def test_once_the_stop_has_begun_every_request_is_refused_after_another_site_s(
    client, jobs
):
    jobs.halt()

    whole(posted(client, request(1, "ping")), 503, refused(STOPPING))
    whole(client.get("/mcp/helper/" + "A" * 24), 503, refused(STOPPING))
    whole(client.get("/.well-known/oauth-protected-resource"), 503, refused(STOPPING))
    whole(
        posted(client, request(1, "ping"), headers={"host": "evil.example"}),
        403,
        refused(FOREIGN),
    )


@pytest.mark.parametrize(
    "path",
    [
        "/mcp",
        "/mcp/",
        "/mcp/helper",
        "/mcp/helper/",
        "/mcp/helper/{key}/",
        "/mcp/helper/{key}/more",
        "/mcp/helper/key%20hidden",
        "/mcp/helper/{short}",
        "/mcp/helper/{long}",
        "/mcp/helper/{odd}",
        "/mcp/other/{key}",
        "/mcp/-helper/{key}",
        "/mcp/a.b/{key}",
        "/mcp/{too_long}/{key}",
        "/mcp//{key}",
        "/.well-known/oauth-protected-resource",
        "/.well-known/oauth-protected-resource/mcp/helper/{key}",
        "/.well-known/oauth-authorization-server",
        "/.well-known/",
    ],
)
@pytest.mark.parametrize("method", ["POST", "GET"])
def test_every_path_that_is_no_address_added_and_its_key_is_404(client, path, method):
    key = key_of()
    shaped = path.format(
        key=key,
        short=key[:23],
        long=f"{key}A",
        odd=f"{key[:23]}.",
        too_long="a" * 65,
    )

    answer = client.request(method, shaped, headers=JSON, content=b"{}")

    whole(answer, 404, refused(NOT_VALID))


@pytest.mark.parametrize(
    "key",
    [
        pytest.param(key_of(secret=bytes(32)), id="of a past start"),
        pytest.param(key_of(tag="0" * 16), id="of a name added before"),
        pytest.param("A" * 24, id="wrong"),
    ],
)
def test_a_key_that_does_not_fit_is_404_whatever_the_method(client, key):
    for method in ("POST", "GET", "DELETE"):
        answer = client.request(method, address(key=key), headers=JSON, content=b"{}")
        whole(answer, 404, refused(NOT_VALID))


def test_a_name_not_added_is_404_with_its_key_worked_out_all_the_same(
    client, monkeypatch
):
    worked = []
    key = ai.key
    path = address("other")

    def working(*arguments):
        worked.append(arguments[1:])
        return key(*arguments)

    monkeypatch.setattr(ai, "key", working)

    whole(
        posted(client, request(1, "ping"), path=path),
        404,
        refused(NOT_VALID),
    )
    assert worked == [("other", "")]


def test_the_key_is_compared_by_the_comparison_that_takes_the_same_time(
    client, monkeypatch
):
    compared = []
    same = http._same

    def comparing(given, token):
        compared.append((given, token))
        return same(given, token)

    monkeypatch.setattr(http, "_same", comparing)

    whole(posted(client, request(1, "ping")), 200, result(1, {}))
    whole(
        posted(client, request(2, "ping"), path=address(key="A" * 24)),
        404,
        refused(NOT_VALID),
    )
    assert compared == [(key_of(), key_of())] * 2 + [("A" * 24, key_of())]


def test_a_key_of_another_shape_is_refused_before_ai_json_is_read(client, monkeypatch):
    read = []
    monkeypatch.setattr(ai, "known", lambda store: read.append(store) or {})

    for path in ("/mcp/helper/" + "A" * 23, "/mcp/a.b/" + "A" * 24, "/mcp"):
        whole(client.post(path, headers=JSON, content=b"{}"), 404, refused(NOT_VALID))
    assert read == []


@pytest.mark.parametrize("method", ["GET", "DELETE", "PUT", "OPTIONS", "PATCH"])
def test_a_fitting_address_takes_post_alone(client, method):
    answer = client.request(method, address(), headers=JSON, content=b"{}")

    whole(answer, 405, refused(BY_POST), allow="POST")


def test_a_get_with_an_old_key_is_404_and_with_its_key_405(client):
    old = client.get(address(key=key_of(secret=bytes(32))))
    fitting = client.get(address())

    whole(old, 404, refused(NOT_VALID))
    whole(fitting, 405, refused(BY_POST), allow="POST")


def test_a_head_gets_its_status_and_headers_and_no_body(client, app):
    foreign = client.head(address(), headers={"origin": "http://other.example"})
    missing = client.head("/mcp/helper")
    fitting = client.head(address())
    sent, _ = asgi(app, address(), method="HEAD", headers=[("host", "127.0.0.1")])

    for answer, status, sentence in (
        (foreign, 403, FOREIGN),
        (missing, 404, NOT_VALID),
        (fitting, 405, BY_POST),
    ):
        assert answer.status_code == status
        assert answer.content == b""
        assert answer.headers["content-type"] == "application/json"
        assert answer.headers["cache-control"] == "no-store"
        assert answer.headers["content-length"] == str(
            len(mcp_messages.dumps(refused(sentence)))
        )
    assert fitting.headers["allow"] == "POST"
    assert sent_whole(sent) == (405, b"")


@pytest.mark.parametrize(
    "kind", [None, "text/plain", "application/jsonx", "multipart/form-data"]
)
def test_a_body_not_sent_as_json_is_415(client, kind):
    headers = {} if kind is None else {"content-type": kind}

    answer = client.post(address(), headers=headers, content=b"{}")

    whole(answer, 415, refused("a request body is read only as application/json"))


def test_a_json_type_with_its_parameters_is_read(client):
    answer = posted(
        client,
        request(1, "ping"),
        headers={"content-type": "Application/JSON ; charset=utf-8"},
    )

    whole(answer, 200, result(1, {}))


def test_a_body_over_1_mib_is_413_and_one_not_sent_as_json_415_first(client):
    big = b" " * (1024 * 1024) + b"{}"

    over = client.post(address(), headers=JSON, content=big)
    other = client.post(address(), headers={"content-type": "text/plain"}, content=big)
    within = posted(
        client,
        b" " * (1024 * 1024 - 1000) + json.dumps(request(1, "ping")).encode(),
        headers=MODERN,
    )

    whole(over, 413, refused("a request body is at most 1 MiB"))
    whole(other, 415, refused("a request body is read only as application/json"))
    whole(within, 200, result(1, {}))


def test_a_body_is_read_in_its_pieces_and_refused_as_soon_as_it_passes_1_mib(app):
    headers = [
        ("host", "127.0.0.1:8800"),
        ("content-type", "application/json"),
        ("mcp-protocol-version", "2026-07-28"),
    ]
    whole_ping = json.dumps(request(1, "ping")).encode()

    pieces, _ = asgi(
        app, address(), headers=headers, body=[whole_ping[:9], whole_ping[9:]]
    )
    over, _ = asgi(
        app, address(), headers=headers, body=[b" " * (1024 * 1024), b"{}", b"x"]
    )

    assert sent_whole(pieces) == (200, mcp_messages.dumps(result(1, {})))
    assert sent_whole(over) == (
        413,
        mcp_messages.dumps(refused("a request body is at most 1 MiB")),
    )


def read_in_pieces(app, path, pieces):
    """An ASGI call whose body comes in pieces: its status, and its reads."""
    given = [
        {"type": "http.request", "body": piece, "more_body": True} for piece in pieces
    ]
    given[-1]["more_body"] = False
    reads = []
    sent = []

    async def receive():
        reads.append(len(reads))
        return given.pop(0)

    async def send(message):
        sent.append(message)

    asyncio.run(app(scope_of(path, NEWER), receive, send))
    return sent[0]["status"], len(reads)


def test_a_request_without_its_key_has_nothing_of_its_body_read(app):
    body = json.dumps(request(1, "ping")).encode() + b" " * 2_000_000

    assert read_in_pieces(app, address(key="A" * 24), [body]) == (404, 0)


def test_a_body_past_1_mib_is_refused_before_its_next_piece_is_read(app):
    pieces = [b" " * (1024 * 1024), b"{}", b"x"]

    assert read_in_pieces(app, address(), pieces) == (413, 2)


def test_a_connection_that_ends_before_its_body_is_answered_nothing(app):
    async def run():
        sent = []

        async def receive():
            return {"type": "http.disconnect"}

        async def send(message):
            sent.append(message)

        scope = {
            "type": "http",
            "method": "POST",
            "path": address(),
            "headers": [
                (b"host", b"127.0.0.1"),
                (b"content-type", b"application/json"),
            ],
            "query_string": b"",
        }
        await app(scope, receive, send)
        return sent

    assert asyncio.run(run()) == []


def test_the_page_s_routes_keep_their_gate_beside_the_address(client):
    with_key = client.get(f"/api/jobs?key={key_of()}")
    client.get("/login", params={"token": TOKEN})
    wrong = posted(client, request(1, "ping"), path=address(key="A" * 24))
    call = client.post("/call", json={})

    assert with_key.status_code == 401
    whole(wrong, 404, refused(NOT_VALID))
    assert (call.status_code, call.json()) == (404, {"error": "Not Found"})


@pytest.mark.parametrize("path", ["/mcpx", "/m", "/.well-knownx", "/mcpx/helper/x"])
@pytest.mark.parametrize(
    "method", ["GET", "HEAD", "POST", "PUT", "DELETE", "PATCH", "OPTIONS"]
)
def test_a_path_that_only_begins_as_the_address_s_is_the_page_s_401(
    client, path, method
):
    answer = client.request(method, path)

    refusal = json.dumps({"error": http.EXPIRED}, separators=(",", ":")).encode()
    assert answer.status_code == 401
    assert answer.content == (b"" if method == "HEAD" else refusal)


# -- 4.2: what the body is ------------------------------------------------------


@pytest.mark.parametrize(
    "body",
    [
        b"\xff\xfe{}",
        b"{",
        b"not json",
        b'{"a": NaN}',
        b"-Infinity",
        b'{"jsonrpc": "2.0", "id": 1e400, "method": "ping"}',
        b"[" * 100_000,
        b"",
    ],
    ids=["no UTF-8", "cut", "words", "NaN", "infinity", "beyond", "too deep", "empty"],
)
def test_a_body_that_is_no_json_is_a_parse_error_at_400(client, body):
    whole(posted(client, body), 400, error(None, -32700, "Parse error"))


def test_a_batch_is_an_invalid_request_without_an_id(client):
    whole(
        posted(client, [request(1, "ping")]),
        400,
        error(None, -32600, "Invalid Request"),
    )


@pytest.mark.parametrize(
    ("message", "rid"),
    [
        (5, None),
        ("ping", None),
        ({"id": 7, "method": "ping"}, 7),
        ({"jsonrpc": "1.0", "id": "a", "method": "ping"}, "a"),
        ({"jsonrpc": "2.0", "id": 3, "method": 5}, 3),
        ({"jsonrpc": "2.0", "id": None, "method": "ping"}, None),
        ({"jsonrpc": "2.0", "id": [1], "method": "ping"}, None),
    ],
)
def test_a_message_that_is_no_request_is_invalid_at_400_with_its_id(
    client, message, rid
):
    whole(posted(client, message), 400, error(rid, -32600, "Invalid Request"))


@pytest.mark.parametrize(
    "message",
    [
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {
            "jsonrpc": "2.0",
            "method": "notifications/cancelled",
            "params": {"requestId": 1},
        },
        {"jsonrpc": "2.0", "method": "anything"},
        {"jsonrpc": "2.0", "id": 5, "result": {}},
        {"jsonrpc": "2.0", "id": 6, "error": {"code": -1, "message": "no"}},
    ],
    ids=["initialized", "cancelled", "another", "a result", "an error"],
)
def test_a_notification_or_an_answer_is_202_without_a_body_whatever_its_headers(
    client, message
):
    headers = {"mcp-protocol-version": "1999-01-01", "mcp-method": "nothing"}

    whole(posted(client, message, headers=headers), 202, None)


# -- 4.3: a request, in its form ----------------------------------------------


def test_the_newer_form_answers_discover_list_and_ping_as_the_command_does(
    client, store
):
    names = sorted(
        {entry.name for entry in metadata.entry_points(group=_names.APPS_GROUP)}
    )
    introduction = mcp_messages.introduction(names, "helper")

    discover = posted(
        client, request(1, "server/discover"), headers={"mcp-method": "server/discover"}
    )
    listed = posted(client, request(2, "tools/list"))
    ping = posted(client, request(3, "ping"))

    whole(
        discover,
        200,
        result(
            1,
            {
                "supportedVersions": ["2026-07-28"],
                "capabilities": {"tools": {}},
                "instructions": introduction,
                "ttlMs": 0,
                "cacheScope": "private",
            },
        ),
    )
    assert "installed here (formtool, imgtool) as jobs" in introduction
    assert introduction.endswith("launched by helper; you stop only those.")
    whole(
        listed,
        200,
        result(
            2,
            {
                "tools": mcp_messages.described(),
                "ttlMs": 60_000,
                "cacheScope": "private",
            },
        ),
    )
    whole(ping, 200, result(3, {}))


def test_the_newer_form_s_envelope_needs_both_keys_before_its_headers(client):
    message = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "ping",
        "params": {"_meta": {"io.modelcontextprotocol/protocolVersion": "x"}},
    }

    whole(
        posted(client, message, headers={"mcp-protocol-version": "y"}),
        400,
        error(
            1,
            -32602,
            "params._meta must carry io.modelcontextprotocol/protocolVersion and "
            "io.modelcontextprotocol/clientCapabilities",
        ),
    )


VERSION_HEADER = (
    "the MCP-Protocol-Version header does not match params._meta's "
    "io.modelcontextprotocol/protocolVersion"
)
METHOD_HEADER = "the Mcp-Method header does not match the request's method"
NAME_HEADER = "the Mcp-Name header does not match params.name"


def without_version(client, message, headers=None):
    """A message posted without the newer form's version header."""
    content = json.dumps(message).encode()
    return client.post(address(), content=content, headers={**JSON, **(headers or {})})


@pytest.mark.parametrize(
    ("headers", "sentence"),
    [
        ({}, VERSION_HEADER),
        ({"mcp-protocol-version": "2025-11-25"}, VERSION_HEADER),
        ({**MODERN, "mcp-method": "tools/list"}, METHOD_HEADER),
        ({**MODERN, "mcp-method": "tools/call", "mcp-name": "list_jobs"}, NAME_HEADER),
        ({**MODERN, "mcp-name": "=?base64?bGlzdF9qb2Jz?="}, NAME_HEADER),
        ({**MODERN, "mcp-name": "=?base64?not base64!?="}, NAME_HEADER),
        ({**MODERN, "mcp-method": "=?base64?/w==?="}, METHOD_HEADER),
    ],
    ids=[
        "no version",
        "another version",
        "another method",
        "another name",
        "another name in base64",
        "a name that does not decode",
        "a method that is no UTF-8",
    ],
)
def test_a_newer_request_whose_headers_do_not_match_it_is_400_minus_32020(
    client, headers, sentence
):
    answer = without_version(client, called(4, "list_projects"), headers)

    whole(answer, 400, error(4, -32020, sentence))


@pytest.mark.parametrize(
    "headers",
    [
        {**MODERN, "mcp-method": "tools/call", "mcp-name": "list_projects"},
        {**MODERN, "mcp-method": "=?base64?dG9vbHMvY2FsbA==?="},
        {**MODERN, "mcp-name": "=?base64?bGlzdF9wcm9qZWN0cw==?="},
        MODERN,
    ],
    ids=["as sent", "a method in base64", "a name in base64", "neither"],
)
def test_a_newer_request_whose_headers_match_it_is_answered(client, headers):
    answer = without_version(client, called(4, "list_projects"), headers)

    text, data = told(answer)
    assert data["projects"][0]["project"] == "default"
    assert text.startswith('{"projects":[{"project":"default"')


def test_a_name_s_header_is_held_to_a_call_alone(client):
    answer = posted(client, request(1, "ping"), headers={"mcp-name": "other"})

    whole(answer, 200, result(1, {}))


def test_a_newer_version_the_server_does_not_speak_is_400_minus_32022(client):
    meta = {**META, "io.modelcontextprotocol/protocolVersion": "2027-03-30"}
    message = request(2, "server/discover", {"_meta": meta})

    answer = posted(client, message, headers={"mcp-protocol-version": "2027-03-30"})

    whole(
        answer,
        400,
        error(
            2,
            -32022,
            "Unsupported protocol version",
            {"supported": ["2026-07-28"], "requested": "2027-03-30"},
        ),
    )


@pytest.mark.parametrize(
    ("params", "said"),
    [
        ({"name": "delete_job"}, "Unknown tool: delete_job"),
        ({"name": None}, "Unknown tool: null"),
        ({"name": "list_projects", "arguments": [1]}, "arguments must be an object"),
    ],
)
@pytest.mark.parametrize(("modern", "status"), [(True, 400), (False, 200)])
def test_an_unknown_tool_or_arguments_no_object_are_minus_32602(
    client, params, said, modern, status
):
    answer = posted(client, request(5, "tools/call", params, modern=modern))

    whole(answer, status, error(5, -32602, said))


@pytest.mark.parametrize(
    ("modern", "status", "methods"),
    [
        (True, 404, ["subscriptions/listen", "resources/list", "initialize"]),
        (False, 200, ["subscriptions/listen", "resources/list", "server/discover"]),
    ],
    ids=["newer", "older"],
)
def test_a_method_not_answered_is_minus_32601_at_its_form_s_status(
    client, modern, status, methods
):
    for method in methods:
        answer = posted(client, request(6, method, modern=modern))
        whole(answer, status, error(6, -32601, "Method not found", method))


def test_the_older_form_answers_initialize_ping_and_list_as_the_command_does(client):
    names = sorted(
        {entry.name for entry in metadata.entry_points(group=_names.APPS_GROUP)}
    )
    asked = {"protocolVersion": "2025-03-26", "capabilities": {}}

    opened = without_version(client, request(1, "initialize", asked, modern=False))
    initialized = without_version(
        client,
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"mcp-protocol-version": "2025-03-26"},
    )
    listed = without_version(
        client,
        request(2, "tools/list", modern=False),
        {"mcp-protocol-version": "2025-03-26", "mcp-method": "tools/list"},
    )
    ping = without_version(client, request(3, "ping", modern=False))

    whole(
        opened,
        200,
        result(
            1,
            {
                "protocolVersion": "2025-03-26",
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": _names.PACKAGE, "version": VERSION},
                "instructions": mcp_messages.introduction(names, "helper"),
            },
            modern=False,
        ),
    )
    whole(initialized, 202, None)
    whole(listed, 200, result(2, {"tools": mcp_messages.described()}, modern=False))
    whole(ping, 200, result(3, {}, modern=False))


@pytest.mark.parametrize(
    ("headers", "answer"),
    [
        (MODERN, error(1, -32020, VERSION_HEADER)),
        (
            {"mcp-protocol-version": "2024-01-01"},
            error(
                1,
                -32022,
                "Unsupported protocol version",
                {
                    "supported": [
                        "2024-11-05",
                        "2025-03-26",
                        "2025-06-18",
                        "2025-11-25",
                    ],
                    "requested": "2024-01-01",
                },
            ),
        ),
        ({"mcp-method": "ping"}, error(1, -32020, METHOD_HEADER)),
        (
            {"mcp-method": "tools/call", "mcp-name": "list_jobs"},
            error(1, -32020, NAME_HEADER),
        ),
    ],
    ids=["the newer version", "another version", "another method", "another name"],
)
def test_an_older_request_whose_headers_do_not_match_it_is_400(client, headers, answer):
    whole(
        without_version(client, called(1, "list_projects", modern=False), headers),
        400,
        answer,
    )


@pytest.mark.parametrize("version", ["2024-11-05", "2025-06-18", "2025-11-25"])
def test_an_older_request_with_a_handshake_version_is_answered(client, version):
    answer = without_version(
        client,
        called(1, "list_projects", modern=False),
        {"mcp-protocol-version": version, "mcp-name": "list_projects"},
    )

    _, data = told(answer, modern=False)
    assert data["projects"][0]["project"] == "default"


def test_an_older_call_s_answer_is_its_result_whole_without_the_newer_form_s_parts(
    client, private
):
    text, data = private_told(private, "list_projects", {})
    refusal, _ = private_told(private, "describe_command", {"command": "imgtool nope"})

    answer = without_version(client, called(1, "list_projects", modern=False))
    refusing = without_version(
        client, called(2, "describe_command", {"command": "imgtool nope"}, modern=False)
    )

    whole(
        answer,
        200,
        result(
            1,
            {
                "content": [{"type": "text", "text": text}],
                "structuredContent": data,
                "isError": False,
            },
            modern=False,
        ),
    )
    whole(
        refusing,
        200,
        result(
            2,
            {"content": [{"type": "text", "text": refusal}], "isError": True},
            modern=False,
        ),
    )


def line_of(message):
    """What ``mcp NAME`` writes for a message, as its own line, without its break."""
    names = sorted(
        {entry.name for entry in metadata.entry_points(group=_names.APPS_GROUP)}
    )
    writing = io.BytesIO()
    line = Line(io.BytesIO(), writing, Started(VERSION, names, "helper", None))
    line.take(json.dumps(message).encode() + b"\n")
    return writing.getvalue().removesuffix(b"\n")


@pytest.mark.parametrize(
    "message",
    [
        pytest.param(request("\ud800", "ping"), id="an id"),
        pytest.param(request(1, "\ud800"), id="a method"),
        pytest.param(called(1, "\ud800"), id="a tool's name"),
        pytest.param(request("é\ud800", "nope", modern=False), id="older"),
    ],
)
def test_a_lone_surrogate_comes_back_as_the_command_writes_it(client, message):
    answer = posted(client, message)

    assert answer.content == line_of(message)
    assert b"\\ud800" in answer.content


def test_a_session_and_an_event_s_id_are_passed_over(client):
    answer = posted(
        client,
        request(1, "ping"),
        headers={"mcp-session-id": "s1", "last-event-id": "e1", "accept": "text/html"},
    )

    whole(answer, 200, result(1, {}))
    assert "mcp-session-id" not in answer.headers


def test_a_fault_while_a_request_is_handled_is_minus_32603_at_200(
    client, monkeypatch, capsys
):
    def broken(*arguments):
        message = "a fault of its own"
        raise RuntimeError(message)

    monkeypatch.setattr(mcp_messages.Handling, "_modern", broken)

    whole(posted(client, request(7, "ping")), 200, error(7, -32603, "Internal error"))
    assert "RuntimeError: a fault of its own" in capsys.readouterr().err


# -- 4.4: a call ----------------------------------------------------------------


def private_told(private, tool, arguments):
    """A call through the private file: its text, and its data or None."""
    answer = private.post(
        "/call",
        json={
            "version": VERSION,
            "caller": "helper",
            "tool": tool,
            "arguments": arguments,
        },
    )
    found = answer.json()
    return found["text"], found.get("data")


def launched(jobs, clock, *, by="helper", words=("wait",)):
    clock.advance(1)
    request = Launch(
        key=f"k-{clock.now:%H%M%S}",
        project="default",
        location="here",
        app="imgtool",
        words=list(words),
        version="1.2",
        given={} if words == ("wait",) else {"folder": "/f"},
    )
    return jobs.launch(request, by=by).job["id"]


@pytest.fixture
def private(calls, jobs):
    made = private_application(calls, jobs, closing=threading.Event())
    with TestClient(made) as opened:
        yield opened


def test_each_tool_answers_through_the_address_as_through_the_private_file(
    client, private, jobs, fake, clock
):
    store = jobs.store
    job_id = launched(jobs, clock)
    (store.jobs / job_id / "job.log").write_text("one\ntwo\n", encoding="utf-8")
    (store.jobs / job_id / "job.status").write_text(
        "started 1 2026-11-17T14:07:51Z node12 30211\n", encoding="utf-8"
    )
    fake.present[job_id] = Listed(30211, "node12", None)
    jobs.follow()
    photos = str(store.root.parent / "photos")
    asked = [
        ("list_commands", {}),
        ("describe_command", {"command": "imgtool resize", "project": "holiday"}),
        ("check_settings", {"command": "imgtool resize", "settings": {"folder": "/f"}}),
        ("list_jobs", {}),
        ("get_job", {"job_id": job_id}),
        ("get_job", {"job_id": job_id, "wait_seconds": 1}),
        ("read_job_log", {"job_id": job_id}),
        ("list_job_files", {"job_id": job_id}),
        ("read_job_file", {"job_id": job_id, "folder": "job", "path": "job.log"}),
        ("list_files", {"path": photos}),
        ("read_file", {"path": f"{photos}/p1.png"}),
        ("list_projects", {}),
        ("list_projects", {"project": "holiday"}),
        ("describe_command", {"command": "imgtool nope"}),
        ("get_job", {"job_id": "nope"}),
        ("check_settings", {"command": "imgtool resize", "settings": {"width": "x"}}),
        (
            "launch_job",
            {"command": "imgtool resize", "key": "bad", "settings": {"width": "x"}},
        ),
        ("stop_job", {"job_id": "nope"}),
        ("rename_job", {"job_id": "nope", "name": "beach"}),
        ("rename_job", {"job_id": job_id, "name": "x" * 201}),
        ("run_job_again", {"job_id": "nope", "key": "again"}),
        ("run_job_again", {"job_id": job_id, "key": "again"}),
    ]

    for number, (tool, arguments) in enumerate(asked):
        through = told(posted(client, called(number, tool, arguments)))
        assert through == private_told(private, tool, arguments), tool

    launch = {"command": "imgtool wait", "key": "w-1", "settings": {"seconds": 5}}
    private_told(private, "launch_job", launch)
    assert told(posted(client, called(90, "launch_job", launch))) == private_told(
        private, "launch_job", launch
    )
    first = private_told(private, "stop_job", {"job_id": job_id})
    assert told(posted(client, called(91, "stop_job", {"job_id": job_id}))) == (
        private_told(private, "stop_job", {"job_id": job_id})
    )
    assert first[1]["asked"] == "now"


def test_a_launch_refused_with_problems_reads_its_sentence_and_a_line_each(client):
    arguments = {"command": "imgtool resize", "key": "k", "settings": {"width": "x"}}

    text, data = told(posted(client, called(1, "launch_job", arguments)))

    assert data is None
    assert text.startswith("the tool refuses these settings\n  ")


def test_a_launch_named_in_two_lines_is_refused_in_one_sentence(client, jobs):
    arguments = {"command": "imgtool resize", "key": "k", "name": "beach\nphotos"}

    answer = told(posted(client, called(1, "launch_job", arguments)))

    assert answer == (
        (
            "name: a job's name is one line, without a line break, a tab, another "
            "control character or a character that reorders text"
        ),
        None,
    )
    assert jobs.summaries() == []


def test_two_ai_programs_are_each_answered_under_their_own_address_s_name(
    client, store, jobs
):
    programs(store, "other", at_once=1)
    other = address("other")
    launch = {"command": "imgtool wait", "key": "o-1", "settings": {"seconds": 5}}

    first = told(posted(client, called(1, "launch_job", launch), path=other))
    second = told(
        posted(client, called(2, "launch_job", {**launch, "key": "o-2"}), path=other)
    )
    helpers = told(posted(client, called(3, "launch_job", {**launch, "key": "h-1"})))
    discover = posted(client, request(4, "server/discover"), path=other)
    crossed = [
        posted(client, request(5, "ping"), path=address("other", key_of("helper"))),
        posted(client, request(6, "ping"), path=address("helper", key_of("other"))),
    ]

    assert first[1]["job"]["launched_by"] == "other"
    assert second[1] is None
    assert second[0].startswith(
        "other has 1 job that has not ended, its limit: "
        f"{first[1]['job']['job_id']} (runs until stopped);"
    )
    assert helpers[1]["job"]["launched_by"] == "helper"
    assert sorted(summary["by"] for summary in jobs.summaries()) == ["helper", "other"]
    assert discover.json()["result"]["instructions"].endswith(
        "Your launches are listed as launched by other; you stop only those."
    )
    for answer in crossed:
        whole(answer, 404, refused(NOT_VALID))


def test_arguments_that_hold_a_lone_surrogate_are_the_call_s_refusal(client, jobs):
    for arguments in ({"command": "imgtool \ud800"}, {"\ud800": 1}):
        answer = posted(client, called(1, "describe_command", arguments))
        assert told(answer) == (LONE, None)
    assert jobs.summaries() == []


def test_a_caller_removed_between_its_key_and_its_call_is_told_by_the_name(
    client, jobs, monkeypatch
):
    def known(by):
        raise Refusal(
            403,
            f"{by} is not an AI program this server knows: it was removed or "
            "never added. Tell the person.",
        )

    monkeypatch.setattr(jobs, "known", known)

    assert told(posted(client, called(1, "list_projects"))) == (UNKNOWN, None)


def test_a_counted_call_that_would_begin_once_the_stop_has_begun_is_refused(
    client, jobs, monkeypatch
):
    monkeypatch.setattr(jobs, "operation", lambda: nullcontext(enter_result=False))

    for tool in (
        "check_settings",
        "launch_job",
        "run_job_again",
        "stop_job",
        "rename_job",
    ):
        assert told(posted(client, called(1, tool, {}))) == (STOPPING, None)
    assert told(posted(client, called(2, "list_projects")))[1] is not None


def test_the_tools_name_the_server_s_port_whatever_port_the_call_came_by(
    client, jobs, clock
):
    job_id = launched(jobs, clock)

    _, data = told(
        posted(
            client,
            called(1, "get_job", {"job_id": job_id}),
            headers={"host": "127.0.0.1:9000"},
        )
    )

    assert data["page"] == f"http://127.0.0.1:8800/#/job/{job_id}"


def test_a_fault_in_a_handler_is_minus_32603_and_its_traceback_holds_no_key(
    client, calls, monkeypatch, capsys
):
    def broken(*arguments):
        message = "a fault of the handler's own"
        raise RuntimeError(message)

    monkeypatch.setitem(calls.handlers, "list_projects", broken)

    whole(
        posted(client, called(3, "list_projects")),
        200,
        error(3, -32603, "Internal error"),
    )
    printed = capsys.readouterr().err
    assert "RuntimeError: a fault of the handler's own" in printed
    assert key_of() not in printed
    assert "/mcp/" not in printed


# -- the bounds on calls under way ----------------------------------------------

BUSY = (
    "This AI program has 32 calls under way at its address, the most it may have "
    "at once: send fewer at once, and call again once one is answered."
)


class Holding:
    """A stand-in for a tool that holds each call in its worker until let go."""

    def __init__(self):
        self.entered = 0
        self.counted = threading.Lock()
        self.go = threading.Event()

    def __call__(self, _read, by):
        with self.counted:
            self.entered += 1
        assert self.go.wait(DEADLINE)
        return {"by": by}


def sent_apart(client, answers, number, path):
    """A call of list_projects at an address, in a thread of its own."""

    def send():
        answers.append(posted(client, called(number, "list_projects"), path=path))

    thread = threading.Thread(target=send, daemon=True)
    thread.start()
    return thread


def test_an_ai_program_at_its_bound_is_refused_at_once_and_the_page_still_answers(
    client, store, calls, monkeypatch
):
    programs(store, "other")
    holding = Holding()
    monkeypatch.setitem(calls.handlers, "list_projects", holding)
    client.get("/login", params={"token": TOKEN})
    answers = []
    paths = [address()] * 32 + [address("other")] * 8
    page = []
    try:
        threads = [
            sent_apart(client, answers, number, path)
            for number, path in enumerate(paths)
        ]
        until(lambda: holding.entered == len(paths))
        began = time.monotonic()
        refused_now = told(posted(client, called(50, "list_projects")))
        took = time.monotonic() - began
        asked = threading.Thread(
            target=lambda: page.append(client.get("/api/jobs")), daemon=True
        )
        asked.start()
        asked.join(DEADLINE)
    finally:
        holding.go.set()
    for thread in threads:
        thread.join(DEADLINE)
    again = told(posted(client, called(51, "list_projects")))

    assert refused_now == (BUSY, None)
    assert took < PROMPTLY
    [listed] = page
    assert (listed.status_code, listed.json()) == (200, {"jobs": []})
    assert sorted(told(answer)[1]["by"] for answer in answers) == sorted(
        ["helper"] * 32 + ["other"] * 8
    )
    assert again == ('{"by":"helper"}', {"by": "helper"})
    assert holding.entered == len(paths) + 1


@pytest.mark.parametrize(
    "fault",
    [RuntimeError("a fault of the tool's own"), Refusal(409, "refused")],
    ids=["fault", "refusal"],
)
def test_a_call_that_fails_lets_its_place_go(client, calls, monkeypatch, fault):
    failing = True

    def tool(_read, by):
        if failing:
            raise fault
        return {"by": by}

    monkeypatch.setitem(calls.handlers, "list_projects", tool)

    failed = [posted(client, called(number, "list_projects")) for number in range(33)]
    failing = False
    after = told(posted(client, called(40, "list_projects")))

    assert all(answer.status_code == 200 for answer in failed)
    assert all(BUSY not in answer.text for answer in failed)
    assert after == ('{"by":"helper"}', {"by": "helper"})


# -- removals, adds and limits ------------------------------------------------


def test_a_removal_holds_at_the_next_request_and_an_add_has_a_new_address(
    client, store
):
    old = address()
    whole(posted(client, request(1, "ping"), path=old), 200, result(1, {}))
    ai.remove(store, "helper")
    removed = posted(client, request(2, "ping"), path=old)
    ai.add(
        store,
        "helper",
        per_minute=6,
        at_once=4,
        today=date(2026, 11, 22),
        tag="0123456789abcdef",
    )
    again = posted(client, request(3, "ping"), path=old)
    new = posted(
        client, request(4, "ping"), path=address(key=key_of(tag="0123456789abcdef"))
    )

    whole(removed, 404, refused(NOT_VALID))
    whole(again, 404, refused(NOT_VALID))
    whole(new, 200, result(4, {}))


def test_a_limit_changed_leaves_the_key_as_it_was(client, store):
    ai.limit(store, "helper", per_minute=1, at_once=1)

    whole(posted(client, request(1, "ping")), 200, result(1, {}))


def test_every_address_is_404_while_ai_json_cannot_be_read(client, store):
    (store.root / "ai.json").write_text("{", encoding="utf-8")

    whole(posted(client, request(1, "ping")), 404, refused(NOT_VALID))


PAST = {"command": "imgtool wait", "key": "past", "settings": {"seconds": 5}}
"""A launch past helper's limits, sent by both ways."""

HELD = {
    4: (
        "helper has 4 jobs that have not ended, its limit: {}; stop one with "
        "stop_job or wait for one with get_job"
    ),
    5: (
        "helper has 5 jobs that have not ended, over its limit of 4: {}; stop 2 with "
        "stop_job or wait for them with get_job"
    ),
    7: (
        "helper has 7 jobs that have not ended, over its limit of 4: {}, …; stop 4 "
        "with stop_job or wait for them with get_job"
    ),
}
"""The sentence of helper's ``at_once`` of 4 by the jobs it holds, five named."""

LAUNCHED = {
    2: "helper has launched 2 jobs in the last minute, its limit; try again in 59 s",
    3: (
        "helper has launched 3 jobs in the last minute, over its limit of 2; try "
        "again in 59 s"
    ),
    5: (
        "helper has launched 5 jobs in the last minute, over its limit of 2; try "
        "again in 59 s"
    ),
}
"""The sentence of helper's ``per_minute`` of 2 by its launches, a second apart."""


@pytest.mark.parametrize(
    "held", [4, 5, 7], ids=["at the limit", "one above", "several above"]
)
def test_the_sentence_of_at_once_names_the_limit_in_force_by_both_ways(
    client, private, jobs, clock, held
):
    ids = [launched(jobs, clock) for _ in range(held)]
    ai.limit(jobs.store, "helper", per_minute=100, at_once=4)
    named = ", ".join(f"{job_id} (runs until stopped)" for job_id in ids[:5])

    through = private_told(private, "launch_job", PAST)
    at_the_address = told(posted(client, called(1, "launch_job", PAST)))

    assert through == at_the_address == (HELD[held].format(named), None)
    assert len(jobs.summaries()) == held


@pytest.mark.parametrize(
    "launches", [2, 3, 5], ids=["at the limit", "one above", "several above"]
)
def test_the_sentence_of_the_minute_names_the_limit_in_force_by_both_ways(
    client, private, jobs, clock, launches
):
    # A launch each second: the minute's launches are below the limit once the
    # second newest leaves it, 59 s from now.
    for _ in range(launches):
        launched(jobs, clock)
    ai.limit(jobs.store, "helper", per_minute=2, at_once=100)

    through = private_told(private, "launch_job", PAST)
    at_the_address = told(posted(client, called(1, "launch_job", PAST)))

    assert through == at_the_address == (LAUNCHED[launches], None)
    assert len(jobs.summaries()) == launches


# -- a request held open, and a call queued, across a removal -------------------

LATE = {"command": "imgtool wait", "key": "late", "settings": {"seconds": 1}}
"""A launch's arguments, sent after a removal."""


def added_again(store):
    """The AI program helper removed, then added again: another tag and key."""
    ai.remove(store, "helper")
    ai.add(
        store,
        "helper",
        per_minute=6,
        at_once=4,
        today=date(2026, 11, 22),
        tag="0123456789abcdef",
    )


async def settled(condition):
    """Wait in the event loop until a condition holds, within the deadline."""
    for _ in range(int(DEADLINE * 100)):
        if condition():
            return
        await asyncio.sleep(0.01)
    pytest.fail("the condition did not come to hold")


def held(app, message, between):
    """A request at helper's address whose body comes once ``between`` has run.

    The application asks for the body only once the key passed at the headers;
    ``between`` runs then, and the body comes after it. What was sent: its
    status and its body.
    """

    async def run():
        sent = []
        asked = asyncio.Event()
        given = asyncio.Event()
        pieces = [
            {
                "type": "http.request",
                "body": json.dumps(message).encode(),
                "more_body": False,
            }
        ]

        async def receive():
            asked.set()
            await given.wait()
            return pieces.pop()

        async def send(part):
            sent.append(part)

        answering = asyncio.create_task(app(scope_of(address(), NEWER), receive, send))
        await asked.wait()
        between()
        given.set()
        await answering
        return sent

    return sent_whole(asyncio.run(run()))


@pytest.mark.parametrize(
    "message",
    [
        pytest.param(called(1, "launch_job", LATE), id="a launch"),
        pytest.param(request(2, "tools/list"), id="the list"),
        pytest.param(request(3, "ping"), id="a ping"),
        pytest.param(
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            id="a notification",
        ),
    ],
)
def test_a_body_that_comes_after_a_removal_and_an_add_is_404_whatever_it_is(
    app, store, jobs, message
):
    answer = held(app, message, lambda: added_again(store))

    assert answer == (404, mcp_messages.dumps(refused(NOT_VALID)))
    assert jobs.summaries() == []


def test_a_stop_whose_body_comes_after_a_removal_and_an_add_stops_nothing(
    app, store, jobs, clock
):
    job_id = launched(jobs, clock)

    answer = held(
        app, called(4, "stop_job", {"job_id": job_id}), lambda: added_again(store)
    )

    assert answer == (404, mcp_messages.dumps(refused(NOT_VALID)))
    assert jobs.job(job_id)["job"]["stop_asked"] is False


def test_a_body_that_comes_after_a_removal_alone_is_404(app, store, jobs):
    answer = held(
        app, called(5, "launch_job", LATE), lambda: ai.remove(store, "helper")
    )

    assert answer == (404, mcp_messages.dumps(refused(NOT_VALID)))
    assert jobs.summaries() == []


def test_a_body_that_comes_after_a_change_of_the_limits_is_carried_out(
    app, store, jobs
):
    status, body = held(
        app,
        called(6, "launch_job", LATE),
        lambda: ai.limit(store, "helper", per_minute=1, at_once=1),
    )

    found = json.loads(body)["result"]
    assert (status, found["isError"]) == (200, False)
    assert [summary["by"] for summary in jobs.summaries()] == ["helper"]


def workers_of(app):
    """The workers of the calls at the addresses of an application."""
    [gate] = app.user_middleware
    return gate.kwargs["address"].workers


def test_a_call_queued_behind_a_held_worker_across_a_removal_and_an_add_is_refused(
    app, store, jobs
):
    free = threading.Event()
    body = json.dumps(called(7, "launch_job", LATE)).encode()
    sent = []

    async def receive():
        return {"type": "http.request", "body": body, "more_body": False}

    async def send(part):
        sent.append(part)

    async def run():
        limiter = workers_of(app)
        limiter.total_tokens = 1
        # The one worker, held until the removal and the add are written.
        holding = asyncio.create_task(
            anyio.to_thread.run_sync(free.wait, DEADLINE, limiter=limiter)
        )
        try:
            await settled(lambda: limiter.borrowed_tokens == 1)
            answering = asyncio.create_task(
                app(scope_of(address(), NEWER), receive, send)
            )
            await settled(lambda: limiter.statistics().tasks_waiting == 1)
            added_again(store)
        finally:
            free.set()
        await asyncio.gather(holding, answering)

    asyncio.run(run())

    status, written = sent_whole(sent)
    found = json.loads(written)["result"]
    assert (status, found["isError"]) == (200, True)
    assert found["content"] == [{"type": "text", "text": NOT_VALID}]
    assert jobs.summaries() == []


def queued_get_job(app, arguments, *, held_from, between):
    """A get_job at helper's address, whose next step waits for a worker.

    One of the address's two workers is held from the start.
    ``held_from(cut)`` is handed ``cut``, which takes the one left away once it
    is called, and arranges that it is called just before the step of interest
    goes to a worker; once that step waits, ``between`` runs, and the held
    worker is freed. What was sent: its status and its result.
    """
    free = threading.Event()
    body = json.dumps(called(8, "get_job", arguments)).encode()
    sent = []
    limiter = workers_of(app)

    def cut():
        limiter.total_tokens = 1

    async def receive():
        return {"type": "http.request", "body": body, "more_body": False}

    async def send(part):
        sent.append(part)

    async def run():
        limiter.total_tokens = 2
        holding = asyncio.create_task(
            anyio.to_thread.run_sync(free.wait, DEADLINE, limiter=limiter)
        )
        try:
            await settled(lambda: limiter.borrowed_tokens == 1)
            waits = held_from(cut)
            answering = asyncio.create_task(
                app(scope_of(address(), NEWER), receive, send)
            )
            await waits()
            await settled(lambda: limiter.statistics().tasks_waiting == 1)
            between()
        finally:
            free.set()
        await asyncio.gather(holding, answering)

    asyncio.run(run())
    status, written = sent_whole(sent)
    return status, json.loads(written)["result"]


REFUSED_CALL = {
    "content": [{"type": "text", "text": NOT_VALID}],
    "isError": True,
    "resultType": "complete",
    "_meta": STAMP,
}
"""A call's result refused with the 404's sentence: nothing of a job."""


def before(monkeypatch, owner, name):
    """``cut`` called each time ``owner.name`` is, just before it runs."""

    def held_from(cut):
        real = getattr(owner, name)

        def hooked(*arguments, **keywords):
            cut()
            return real(*arguments, **keywords)

        monkeypatch.setattr(owner, name, hooked)

        async def waits():
            return None

        return waits

    return held_from


def test_a_get_job_whose_preparing_step_waits_across_a_removal_is_refused_by_its_key(
    app, store, jobs, clock, monkeypatch
):
    # The removal alone: the caller's own check would refuse with the unknown
    # name's sentence, so the 404's sentence shows the key's check refused it.
    job_id = launched(jobs, clock)

    status, found = queued_get_job(
        app,
        {"job_id": job_id},
        held_from=before(monkeypatch, http, "_lone"),
        between=lambda: ai.remove(store, "helper"),
    )

    assert status == 200
    assert found == REFUSED_CALL
    assert jobs._listeners == []


def moved(jobs, fake, job_id, *, ended=False):
    """A job's run started, and ended where asked; the jobs follow it once."""
    lines = "started 1 2026-11-17T14:07:51Z node12 30211\n"
    if ended:
        lines += "ended 1 2026-11-17T14:21:38Z 0\n"
    (jobs.store.jobs / job_id / "job.status").write_text(lines, encoding="utf-8")
    fake.present[job_id] = Listed(30211, "node12", None)
    jobs.follow()


@pytest.mark.parametrize(
    ("wait_seconds", "ended"),
    [(0, False), (30, True)],
    ids=["a read at once", "a wait for a job that has ended"],
)
def test_a_get_job_whose_first_read_waits_across_a_removal_and_an_add_is_refused(  # noqa: PLR0917
    app, jobs, fake, clock, monkeypatch, wait_seconds, ended
):
    job_id = launched(jobs, clock)
    if ended:
        moved(jobs, fake, job_id, ended=True)

    status, found = queued_get_job(
        app,
        {"job_id": job_id, "wait_seconds": wait_seconds},
        held_from=before(monkeypatch, jobs, "listen"),
        between=lambda: added_again(jobs.store),
    )

    assert status == 200
    assert found == REFUSED_CALL
    assert jobs._listeners == []


def test_a_read_after_a_change_that_waits_across_a_removal_and_an_add_is_refused(
    app, jobs, fake, clock, monkeypatch
):
    job_id = launched(jobs, clock)
    read = Calls.job
    first = threading.Event()

    def job(calls, asked):
        found = read(calls, asked)
        first.set()
        return found

    monkeypatch.setattr(Calls, "job", job)

    def held_from(cut):
        async def waits():
            await settled(first.is_set)
            cut()
            moved(jobs, fake, job_id)

        return waits

    status, found = queued_get_job(
        app,
        {"job_id": job_id, "wait_seconds": 30},
        held_from=held_from,
        between=lambda: added_again(jobs.store),
    )

    assert status == 200
    assert found == REFUSED_CALL
    assert jobs._listeners == []
    assert jobs.job(job_id)["job"]["state"] == "running"


# -- a wait ---------------------------------------------------------------------


def until(condition, seconds=DEADLINE):
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, "the condition did not come to hold"
        time.sleep(0.01)


def waiting(client, job_id, answers):
    """A get_job that waits 30 s, in a thread of its own."""

    def wait():
        answers.append(
            posted(client, called(9, "get_job", {"job_id": job_id, "wait_seconds": 30}))
        )

    thread = threading.Thread(target=wait, daemon=True)
    thread.start()
    return thread


@pytest.mark.parametrize("added_again", [False, True], ids=["removed", "added again"])
def test_a_wait_whose_key_stops_fitting_ends_within_its_second_with_the_404_s_sentence(
    client, store, jobs, clock, added_again
):
    job_id = launched(jobs, clock)
    answers = []
    thread = waiting(client, job_id, answers)
    until(lambda: len(jobs._listeners) == 1)
    began = time.monotonic()
    ai.remove(store, "helper")
    if added_again:
        ai.add(
            store,
            "helper",
            per_minute=6,
            at_once=4,
            today=date(2026, 11, 22),
            tag="0123456789abcdef",
        )
    thread.join(DEADLINE)

    assert time.monotonic() - began < PROMPTLY
    [answer] = answers
    assert told(answer) == (NOT_VALID, None)


def test_a_wait_whose_connection_ends_ends_within_2_s_and_answers_into_it(
    app, jobs, clock
):
    job_id = launched(jobs, clock)
    body = json.dumps(called(9, "get_job", {"job_id": job_id, "wait_seconds": 30}))

    sent, took = asgi(
        app,
        address(),
        headers=[
            ("host", "127.0.0.1:8800"),
            ("content-type", "application/json"),
            ("mcp-protocol-version", "2026-07-28"),
        ],
        body=body.encode(),
        end=True,
    )

    assert took < PROMPTLY
    status, written = sent_whole(sent)
    assert status == 200
    assert json.loads(written)["result"]["structuredContent"]["job_id"] == job_id
    assert jobs._listeners == []


def test_a_wait_through_the_private_file_whose_connection_ends_ends_within_2_s(
    calls, jobs, clock
):
    job_id = launched(jobs, clock)
    made = private_application(calls, jobs, closing=threading.Event())
    body = {
        "version": VERSION,
        "caller": "helper",
        "tool": "get_job",
        "arguments": {"job_id": job_id, "wait_seconds": 30},
    }

    sent, took = asgi(
        made,
        "/call",
        headers=[("host", "localhost"), ("content-type", "application/json")],
        body=json.dumps(body).encode(),
        end=True,
    )

    assert took < PROMPTLY
    status, written = sent_whole(sent)
    assert status == 200
    assert json.loads(written)["data"]["job_id"] == job_id
    assert jobs._listeners == []


def test_a_wait_whose_connection_lives_runs_on(app, jobs, clock):
    job_id = launched(jobs, clock)
    body = json.dumps(called(9, "get_job", {"job_id": job_id, "wait_seconds": 2}))

    sent, took = asgi(
        app,
        address(),
        headers=[
            ("host", "127.0.0.1:8800"),
            ("content-type", "application/json"),
            ("mcp-protocol-version", "2026-07-28"),
        ],
        body=body.encode(),
    )

    assert took >= 1.9
    assert sent_whole(sent)[0] == 200


def test_a_launch_that_would_replace_what_exists_follows_the_project_s_switch(
    client, store, jobs, tmp_path
):
    out = tmp_path / "photos"
    arguments = {
        "command": "imgtool resize",
        "key": "r1",
        "project": "holiday",
        "settings": {"folder": str(out), "out": str(out)},
    }
    what = (
        f"the launch would replace what is there: out: the folder {out} and what "
        "it holds"
    )

    off = told(posted(client, called(1, "launch_job", arguments)))
    off_with = told(
        posted(client, called(2, "launch_job", {**arguments, "overwrite": True}))
    )
    holiday = store.projects / "holiday.json"
    saved = json.loads(holiday.read_bytes())
    holiday.write_text(json.dumps({**saved, "ai_destructive": True}), "utf-8")
    on = told(posted(client, called(3, "launch_job", arguments)))
    before = jobs.summaries()
    on_with = told(
        posted(client, called(4, "launch_job", {**arguments, "overwrite": True}))
    )

    switch = (
        f"{what}; AI programs may not replace what exists in project holiday until "
        "a person allows it in the project's settings"
    )
    assert off == off_with == (switch, None)
    assert on == (f"{what}; launch_job with overwrite: true replaces it", None)
    assert before == []
    assert on_with[1]["job"]["launched_by"] == "helper"


@pytest.mark.parametrize(
    "raw",
    [
        b'{"jsonrpc":"2.0","id":1,"method":"ping","id":2}',
        b'{"jsonrpc":"2.0","id":1,"method":"ping","\\u0069d":2}',
    ],
    ids=["duplicate key", "escaped duplicate key"],
)
def test_address_rejects_duplicate_json_keys(client, raw):
    whole(posted(client, raw), 400, error(None, -32700, "Parse error"))


@pytest.mark.parametrize(
    ("message", "rid"),
    [
        ({"jsonrpc": "2.0"}, None),
        ({"jsonrpc": "2.0", "id": 7}, 7),
    ],
    ids=["no method no id", "no method with id"],
)
def test_address_rejects_missing_method_as_invalid_request(client, message, rid):
    whole(posted(client, message), 400, error(rid, -32600, "Invalid Request"))


@pytest.mark.parametrize("bad_params", [[], [1, 2], "x", 1, 5])
def test_address_rejects_non_object_params(client, bad_params):
    whole(
        posted(
            client, {"jsonrpc": "2.0", "id": 3, "method": "ping", "params": bad_params}
        ),
        400,
        error(3, -32602, "params must be an object"),
    )


def test_a_request_whose_params_are_null_is_answered_at_the_address(client):
    listed = posted(
        client, {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": None}
    )
    ping = posted(client, {"jsonrpc": "2.0", "id": 3, "method": "ping", "params": None})

    whole(listed, 200, result(2, {"tools": mcp_messages.described()}, modern=False))
    whole(ping, 200, result(3, {}, modern=False))


@pytest.mark.parametrize(
    "params",
    [
        {"_meta": META},
        {"_meta": META, "name": None},
    ],
    ids=["missing name", "null name"],
)
def test_invalid_base64_mcp_name_returns_header_mismatch_even_when_name_missing_or_null(
    client, params
):
    message = {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": params}
    answer = posted(
        client,
        message,
        headers={**MODERN, "mcp-name": "=?base64?not base64!?="},
    )

    whole(answer, 400, error(4, -32020, NAME_HEADER))


def test_an_ai_program_reads_a_job_s_files_through_a_linked_jobs_folder(
    client, jobs, clock, tmp_path
):
    # A person may keep the job folders on another disk by a link of their
    # own at the store's jobs entry: the store itself is closed to an AI
    # program, and the job's folder behind the link is open to it all the same.
    # The store and the closed places are taken as a server takes them at its
    # start, with the link there.
    store = jobs.store
    elsewhere = tmp_path / "disk" / "jobs"
    elsewhere.mkdir(parents=True, mode=0o700)
    store.jobs.rmdir()
    store.jobs.symlink_to(elsewhere)
    store.jobs = Store(store.root).jobs
    jobs.closed = at_start(store.root, streams=())
    job_id = launched(jobs, clock)
    (elsewhere / job_id / "job.log").write_text("one\ntwo\n", encoding="utf-8")

    listed = told(posted(client, called(1, "list_job_files", {"job_id": job_id})))
    read = told(
        posted(
            client,
            called(
                2,
                "read_job_file",
                {"job_id": job_id, "folder": "job", "path": "job.log"},
            ),
        )
    )

    assert listed[1] is not None, listed[0]
    assert listed[1]["full_path"] == str(elsewhere / job_id)
    assert read[1] is not None, read[0]
    assert read[1]["text"] == "one\ntwo\n"
