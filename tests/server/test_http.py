"""The server's application: the cookie, /login, the tools, check, the body."""

import asyncio
import json
import threading
from datetime import date
from pathlib import Path

import pytest
from starlette.requests import Request
from starlette.testclient import TestClient

from typantic import _names
from typantic.server import ai
from typantic.server.ai_calls import Calls
from typantic.server.http import (
    BEYOND,
    EXPIRED,
    FOREIGN,
    JSON_ONLY,
    LIMIT,
    LONE,
    TWICE,
    _events,
    _listen,
    _until,
    _Waiting,
    application,
    cookie_name,
    private_application,
)
from typantic.server.jobs import Jobs
from typantic.server.store import Store
from typantic.server.tools import Tools

TOKEN = "vQ3kT9xLr2mWb7nY0sPq4Hc8"
SECRET = bytes(range(32))
"""The secret of the start the application is made for."""
HOST = "login1.cluster.example"
BASE = "http://127.0.0.1:8800"
STORE = Path("/home/ana/.store")
COOKIE = cookie_name(HOST, STORE)


@pytest.fixture(scope="module")
def tools():
    """The tools installed beside the tests, described once for the module."""
    return Tools()


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    made = Store(tmp_path / "store")
    made.projects.mkdir(parents=True)
    made.jobs.mkdir()
    return made


@pytest.fixture
def client(tools, store):
    jobs = Jobs(store, tools, every=None)
    with TestClient(
        application(
            tools,
            store,
            jobs,
            calls=Calls(tools, store, jobs, port=8800),
            secret=SECRET,
            token=TOKEN,
            cookie=COOKIE,
            machine="login1",
        ),
        base_url=BASE,
    ) as made:
        yield made


def held(token=TOKEN, name=COOKIE):
    return {"cookie": f"{name}={token}"}


def refused(answer, status, message):
    assert (answer.status_code, answer.json()) == (status, {"error": message})
    assert answer.headers["content-type"] == "application/json"


def test_the_cookie_is_named_after_the_machine_and_the_store_not_the_port():
    named = {
        cookie_name("gpu-ws.example", STORE),
        cookie_name(HOST, Path("/home/ana/.other")),
        cookie_name(HOST, Path("/home/ana/\udcff")),
        COOKIE,
    }

    assert cookie_name(HOST, STORE) == f"{_names.PACKAGE}_56084831c3b3"
    assert cookie_name(HOST, STORE) == COOKIE
    assert len(named) == 4
    assert all(len(name) == len(COOKIE) for name in named)


def test_two_servers_behind_one_browser_keep_their_own_cookies(tools, tmp_path):
    clients = []
    for host, token in [(HOST, TOKEN), ("gpu-ws.example", "aNotherServersT0ken")]:
        store = Store(tmp_path / host / ".store")
        store.jobs.mkdir(parents=True)
        jobs = Jobs(store, tools, every=None)
        made = application(
            tools,
            store,
            jobs,
            calls=Calls(tools, store, jobs, port=8800),
            secret=SECRET,
            token=token,
            cookie=cookie_name(host, STORE),
            machine=host,
        )
        clients.append(TestClient(made, base_url=BASE, cookies={}))
    first, second = clients
    first.get("/login", params={"token": TOKEN})
    second.get("/login", params={"token": "aNotherServersT0ken"})
    both = "; ".join(
        f"{name}={value}"
        for client in clients
        for name, value in client.cookies.items()
    )

    answers = [client.get("/api/tools", headers={"cookie": both}) for client in clients]

    assert [answer.status_code for answer in answers] == [200, 200]


def test_login_with_the_token_sets_the_cookie_and_answers_303_to_the_root(client):
    answer = client.get("/login", params={"token": TOKEN}, follow_redirects=False)

    assert answer.status_code == 303
    assert answer.headers["location"] == "/"
    assert answer.headers.get_list("set-cookie") == [
        f"{COOKIE}={TOKEN}; HttpOnly; Path=/; SameSite=Strict"
    ]


def test_the_cookie_login_sets_lets_the_routes_under_api_in(client):
    client.get("/login", params={"token": TOKEN}, follow_redirects=False)

    assert client.get("/api/tools").status_code == 200


@pytest.mark.parametrize(
    "params",
    [
        pytest.param({"token": "vQ3kT9xLr2mWb7nY0sPq4Hc9"}, id="a wrong token"),
        pytest.param({}, id="no token"),
        pytest.param({"token": ""}, id="an empty token"),
        pytest.param({"token": "vQ3kT9xLr2mWb7nY0sPq4Hcä"}, id="not ascii"),
    ],
)
def test_login_without_the_token_answers_401_and_sets_no_cookie(client, params):
    answer = client.get("/login", params=params, follow_redirects=False)

    refused(answer, 401, EXPIRED)
    assert "set-cookie" not in answer.headers


@pytest.mark.parametrize(
    "headers",
    [
        pytest.param({}, id="no cookie"),
        pytest.param(held(token="aNotherStartsT0ken"), id="another start's token"),
        pytest.param(held(token=f"{TOKEN}x"), id="the token and more"),
        pytest.param(held(token=TOKEN[:-1]), id="the token cut short"),
        pytest.param(
            held(name=cookie_name("gpu-ws.example", STORE)),
            id="another server's cookie",
        ),
        pytest.param({"cookie": "other=1"}, id="another cookie"),
        pytest.param({"cookie": f"{COOKIE}=".encode() + b"\xe4"}, id="not ascii"),
    ],
)
@pytest.mark.parametrize(
    ("method", "route"),
    [
        ("GET", "/api/tools"),
        ("POST", "/api/check"),
        ("GET", "/api/events"),
        ("GET", "/api/projects"),
        ("PUT", "/api/projects/lab"),
        ("DELETE", "/api/projects/default"),
        ("GET", "/no/such/route"),
        ("DELETE", "/api/tools"),
        ("GET", "/api/jobs"),
        ("POST", "/api/jobs"),
        ("GET", "/api/jobs/j1"),
        ("DELETE", "/api/jobs/j1"),
        ("GET", "/api/jobs/j1/log"),
        ("POST", "/api/jobs/j1/stop"),
        ("POST", "/api/jobs/j1/restart"),
        ("GET", "/api/files"),
        ("GET", "/api/file"),
        ("POST", "/api/folders"),
        ("GET", "/api/browse"),
        ("GET", "/api/ai"),
        ("PUT", "/api/ai/helper"),
        ("DELETE", "/api/ai/helper"),
    ],
)
def test_every_route_but_login_and_the_page_answers_401_without_the_cookie(
    tools, store, headers, method, route
):
    jobs = Jobs(store, tools, every=None)
    # A server that has begun to stop answers 503 to a request the cookie lets
    # in, so such a request ends at once, the stream of changes too.
    jobs.halt()
    made = application(
        tools,
        store,
        jobs,
        calls=Calls(tools, store, jobs, port=8800),
        secret=SECRET,
        token=TOKEN,
        cookie=COOKIE,
        machine="login1",
    )

    with TestClient(made, base_url=BASE) as stopping:
        answer = stopping.request(method, route, headers=headers, content=b"not read")

    refused(answer, 401, EXPIRED)


API = [
    ("GET", "/api/tools"),
    ("POST", "/api/check"),
    ("GET", "/api/projects"),
    ("PUT", "/api/projects/lab"),
    ("DELETE", "/api/projects/default"),
    ("DELETE", "/api/tools"),
    ("GET", "/api/no/such/route"),
    ("GET", "/api/jobs"),
    ("POST", "/api/jobs"),
    ("GET", "/api/jobs/j1"),
    ("DELETE", "/api/jobs/j1"),
    ("GET", "/api/jobs/j1/log"),
    ("POST", "/api/jobs/j1/stop"),
    ("POST", "/api/jobs/j1/restart"),
    ("GET", "/api/files"),
    ("GET", "/api/file"),
    ("POST", "/api/folders"),
    ("GET", "/api/browse"),
    ("GET", "/api/ai"),
    ("PUT", "/api/ai/helper"),
    ("DELETE", "/api/ai/helper"),
]
"""Every route under /api/ but the stream, whose answer its own test reads."""


@pytest.mark.parametrize(
    "headers",
    [
        pytest.param(held(), id="the cookie"),
        pytest.param({}, id="no cookie"),
        pytest.param({**held(), "origin": "http://evil.example"}, id="another origin"),
    ],
)
@pytest.mark.parametrize(("method", "route"), API)
def test_no_answer_under_api_is_kept_by_the_browser(client, headers, method, route):
    sent = {**headers, "content-type": "application/json"}

    answer = client.request(method, route, headers=sent, content=b"{}")

    assert answer.headers.get_list("cache-control") == ["no-store"]


@pytest.mark.parametrize(("method", "route"), API)
def test_the_refusal_of_a_server_that_stops_is_not_kept_either(
    tools, store, method, route
):
    jobs = Jobs(store, tools, every=None)
    jobs.halt()
    made = application(
        tools,
        store,
        jobs,
        calls=Calls(tools, store, jobs, port=8800),
        secret=SECRET,
        token=TOKEN,
        cookie=COOKIE,
        machine="login1",
    )

    with TestClient(made, base_url=BASE) as stopping:
        answer = stopping.request(method, route, headers=held())

    assert answer.status_code == 503
    assert answer.headers.get_list("cache-control") == ["no-store"]


@pytest.mark.parametrize(
    ("route", "headers"),
    [
        pytest.param("/login", {}, id="login"),
        pytest.param("/no/such/route", held(), id="outside /api/"),
    ],
)
def test_an_answer_outside_api_says_nothing_of_keeping(client, route, headers):
    answer = client.get(route, headers=headers, follow_redirects=False)

    assert "cache-control" not in answer.headers


def test_the_tools_are_listed_field_by_field(client):
    answer = client.get("/api/tools", headers=held())

    assert answer.status_code == 200
    [found] = [tool for tool in answer.json()["tools"] if tool["name"] == "imgtool"]
    assert list(found) == [
        "name",
        "distribution",
        "program",
        "version",
        "error",
        "commands",
    ]
    assert (found["version"], found["error"]) == ("1.2", None)
    assert [row["words"] for row in found["commands"]] == [
        ["resize"],
        ["wait"],
        ["fail"],
        ["upload"],
    ]


def post_check(client, body, **keywords):
    headers = {**held(), "content-type": "application/json"}
    return client.post("/api/check", headers=headers, content=body, **keywords)


def asked(given, app="imgtool", words=("resize",)):
    return json.dumps({"app": app, "words": list(words), "given": given})


def test_check_answers_the_tool_s_answer_as_it_is(client, tmp_path):
    passed = post_check(client, asked({"folder": str(tmp_path)}))
    problems = post_check(client, asked({"folder": str(tmp_path), "width": 50}))

    assert (passed.status_code, passed.json()) == (200, {"ok": True, "notices": []})
    assert problems.status_code == 200
    assert problems.json()["ok"] is False
    assert [problem["path"] for problem in problems.json()["problems"]] == [["width"]]


def test_check_accepts_a_required_secret_the_job_reads_from_its_variable_unset(
    client, tmp_path
):
    answer = post_check(client, asked({"folder": str(tmp_path)}, words=["upload"]))

    assert (answer.status_code, answer.json()) == (200, {"ok": True, "notices": []})


def test_check_keeps_the_tool_s_other_problems_beside_a_required_secret_unset(client):
    answer = post_check(client, asked({}, words=["upload"]))

    assert (answer.status_code, answer.json()) == (
        200,
        {
            "ok": False,
            "problems": [
                {"path": ["folder"], "kind": "missing", "message": "Field required"}
            ],
        },
    )


def test_check_leaves_a_null_at_a_required_secret_to_the_tool(client, tmp_path):
    given = {"folder": str(tmp_path), "token": None}

    answer = post_check(client, asked(given, words=["upload"]))

    assert answer.status_code == 200
    assert answer.json()["ok"] is False
    assert [problem["path"] for problem in answer.json()["problems"]] == [["token"]]


@pytest.mark.parametrize(
    ("body", "status", "message"),
    [
        pytest.param(
            asked({}, app="imgtol"), 404, "no tool is named 'imgtol'", id="no tool"
        ),
        pytest.param(
            asked({}, words=["resize", "big"]),
            404,
            "imgtool has no command 'resize big'",
            id="no command",
        ),
        pytest.param(
            asked({"token": "t0k3n"}, words=["upload"]),
            400,
            "token: a secret does not pass through the server; the job reads it "
            "from IMGTOOL_TOKEN where it runs",
            id="a required secret",
        ),
    ],
)
def test_check_refuses_what_the_tools_refuse(client, body, status, message):
    refused(post_check(client, body), status, message)


NO_JSON = "the request body is no JSON document"


@pytest.mark.parametrize(
    ("body", "message"),
    [
        pytest.param(b"", NO_JSON, id="empty"),
        pytest.param(b'{"app": ', NO_JSON, id="cut"),
        pytest.param(b'{"given": NaN}', NO_JSON, id="NaN"),
        pytest.param(b'{"given": Infinity}', NO_JSON, id="Infinity"),
        pytest.param(b'{"given": -Infinity}', NO_JSON, id="-Infinity"),
        pytest.param('{"app": "ä"}'.encode("latin-1"), NO_JSON, id="not UTF-8"),
        pytest.param('{"app": "x"}'.encode("utf-16"), NO_JSON, id="UTF-16"),
        pytest.param(b'{"given": 1e999}', BEYOND, id="beyond a float"),
        pytest.param(b'{"given": [-1.8e308]}', BEYOND, id="beyond a float, below"),
        pytest.param(b'{"given": "\\ud800"}', LONE, id="a lone surrogate"),
        pytest.param(b'{"given": ["a\\udc00"]}', LONE, id="a lone low surrogate"),
        pytest.param(b'{"given": {"\\udce9": 1}}', LONE, id="a lone surrogate key"),
        pytest.param(b'{"app": "a", "app": "b"}', TWICE, id="a key twice"),
        pytest.param(
            b'{"given": {"a": 1, "\\u0061": 2}}', TWICE, id="a key twice, escaped"
        ),
        pytest.param(
            b"[]",
            "Input should be a valid dictionary or instance of CheckRequest",
            id="no object",
        ),
        pytest.param(
            b'{"app": 1, "words": ["resize", 2], "given": {}}',
            "app: Input should be a valid string; words.1: Input should be a valid "
            "string",
            id="wrong types",
        ),
        pytest.param(
            b'{"nmae": "imgtool", "words": [], "given": {}}',
            "app: Field required; nmae: Extra inputs are not permitted",
            id="a misspelt key",
        ),
    ],
)
def test_a_body_of_the_wrong_shape_is_refused_with_400(client, body, message):
    refused(post_check(client, body), 400, message)


def test_a_body_the_parser_gives_up_on_is_refused_with_400(client, monkeypatch):
    # How deep the parser goes before it gives up depends on the interpreter
    # and on the stack it runs on, so here it is made to give up.
    def gives_up(*_arguments, **_keywords):
        raise RecursionError

    with monkeypatch.context() as patched:
        patched.setattr(json, "loads", gives_up)
        answer = post_check(client, b"[]")

    refused(answer, 400, NO_JSON)


def test_a_body_nested_past_any_use_is_refused_with_400(client):
    # By the parser where it gives up, by the body's shape where it does not.
    answer = post_check(client, b"[" * 100_000 + b"]" * 100_000)

    assert answer.status_code == 400


def test_a_body_of_one_mebibyte_is_read(client):
    body = b" " * (LIMIT - 2) + b"{}"

    answer = post_check(client, body)

    assert answer.status_code == 400
    assert answer.json()["error"].startswith("app: Field required")


def test_a_body_over_one_mebibyte_is_refused_with_413(client):
    refused(
        post_check(client, b" " * (LIMIT + 1)), 413, "a request body is at most 1 MiB"
    )


def test_a_body_is_refused_past_one_mebibyte_whatever_its_length_says(client):
    def chunks():
        for _ in range(3):
            yield b" " * (LIMIT // 2)

    answer = client.post(
        "/api/check",
        headers={**held(), "content-type": "application/json", "content-length": "2"},
        content=chunks(),
    )

    refused(answer, 413, "a request body is at most 1 MiB")


@pytest.mark.parametrize(
    ("method", "route", "status", "message"),
    [
        ("GET", "/no/such/route", 404, "Not Found"),
        ("GET", "/api/jobs/j1/nothing", 404, "Not Found"),
        ("PUT", "/api/jobs", 405, "Method Not Allowed"),
        ("GET", "/api/jobs/j1/stop", 405, "Method Not Allowed"),
        ("POST", "/api/events", 405, "Method Not Allowed"),
        ("POST", "/api/tools", 405, "Method Not Allowed"),
        ("GET", "/api/check", 405, "Method Not Allowed"),
        ("POST", "/api/projects", 405, "Method Not Allowed"),
        ("GET", "/api/projects/default", 405, "Method Not Allowed"),
    ],
)
def test_a_route_or_a_method_the_server_lacks_is_refused_after_the_cookie(
    client, method, route, status, message
):
    refused(client.request(method, route, headers=held()), status, message)


def test_a_method_a_route_does_not_take_names_the_ones_it_takes(client):
    answer = client.post("/api/tools", headers=held())

    assert sorted(answer.headers["allow"].split(", ")) == ["GET", "HEAD"]


def test_a_cookie_of_another_start_is_refused_by_the_new_one(tools, store):
    jobs = Jobs(store, tools, every=None)
    old = TestClient(
        application(
            tools,
            store,
            jobs,
            calls=Calls(tools, store, jobs, port=8800),
            secret=SECRET,
            token=TOKEN,
            cookie=COOKIE,
            machine="login1",
        ),
        base_url=BASE,
    )
    renewed = "aNewT0kenAfterARestart"
    new = TestClient(
        application(
            tools,
            store,
            jobs,
            calls=Calls(tools, store, jobs, port=8800),
            secret=SECRET,
            token=renewed,
            cookie=COOKIE,
            machine="login1",
        ),
        base_url=BASE,
    )

    assert old.get("/api/tools", headers=held()).status_code == 200
    refused(new.get("/api/tools", headers=held()), 401, EXPIRED)


LAUNCH = {
    "key": "k1",
    "project": "default",
    "location": "here",
    "app": "imgtool",
    "words": ["wait"],
    "version": "1.2",
    "given": {"seconds": 0},
}

CHANGES = [
    ("POST", "/api/jobs", LAUNCH),
    ("POST", "/api/check", {"app": "imgtool", "words": ["wait"], "given": {}}),
    ("POST", "/api/jobs/j1/stop", None),
    ("POST", "/api/jobs/j1/restart", {"key": "k2", "version": "1.2"}),
    ("DELETE", "/api/jobs/j1", None),
    ("PUT", "/api/projects/lab", {"locations": {"here": {"kind": "local"}}}),
    ("DELETE", "/api/projects/default", None),
    ("PUT", "/api/ai/helper", {"per_minute": 20, "at_once": 20}),
    ("DELETE", "/api/ai/helper", None),
    ("POST", "/api/folders", {"path": "/no/such/folder", "name": "new"}),
]
"""A request of every route that changes something."""


@pytest.mark.parametrize(
    "sent",
    [
        pytest.param({"origin": "http://127.0.0.1:9999"}, id="another port"),
        pytest.param({"origin": "http://localhost"}, id="another host"),
        pytest.param({"origin": "null"}, id="no origin of its own"),
        pytest.param({"sec-fetch-site": "same-site"}, id="the same site"),
        pytest.param({"sec-fetch-site": "cross-site"}, id="another site"),
        pytest.param(
            {"origin": BASE, "sec-fetch-site": "same-site"},
            id="its origin, from another page",
        ),
    ],
)
@pytest.mark.parametrize("change", CHANGES)
def test_a_change_a_page_of_another_origin_sends_is_refused_with_403(
    client, store, sent, change
):
    method, route, body = change
    headers = {**held(), **sent, "content-type": "application/json"}
    ai.add(
        store,
        "helper",
        per_minute=6,
        at_once=4,
        today=date(2026, 11, 22),
        tag="3f9c2a7d1e5b8046",
    )
    programs = (store.root / ai.FILE).read_bytes()

    answer = client.request(
        method,
        route,
        headers=headers,
        content=None if body is None else json.dumps(body),
    )

    refused(answer, 403, FOREIGN)
    assert list(store.jobs.iterdir()) == []
    assert list(store.projects.iterdir()) == []
    assert (store.root / ai.FILE).read_bytes() == programs


@pytest.mark.parametrize(
    "sent",
    [
        pytest.param({}, id="a program, without either header"),
        pytest.param({"origin": BASE}, id="its own origin"),
        pytest.param({"sec-fetch-site": "same-origin"}, id="its own page"),
        pytest.param({"sec-fetch-site": "none"}, id="the person"),
        pytest.param(
            {"origin": BASE, "sec-fetch-site": "same-origin"},
            id="both",
        ),
    ],
)
def test_a_change_of_the_server_s_own_page_or_a_program_is_taken(client, store, sent):
    headers = {**held(), **sent, "content-type": "application/json"}

    answer = client.put(
        "/api/projects/lab",
        headers=headers,
        content=json.dumps({"locations": {"here": {"kind": "local"}}}),
    )

    assert answer.status_code == 200
    assert (store.projects / "lab.json").exists()


def test_a_page_of_another_origin_reads_as_any_request_does(client):
    sent = {"origin": "http://127.0.0.1:9999", "sec-fetch-site": "same-site"}

    answer = client.get("/api/tools", headers={**held(), **sent})

    assert answer.status_code == 200


@pytest.mark.parametrize(
    "kind",
    [
        pytest.param(None, id="none"),
        pytest.param("text/plain", id="text"),
        pytest.param("application/x-www-form-urlencoded", id="a form"),
        pytest.param("multipart/form-data; boundary=x", id="a multipart form"),
        pytest.param("application/jsonx", id="almost"),
    ],
)
@pytest.mark.parametrize("change", [change for change in CHANGES if change[2]])
def test_a_body_of_another_content_type_is_refused_with_415(
    client, store, kind, change
):
    method, route, body = change
    headers = held() if kind is None else {**held(), "content-type": kind}

    answer = client.request(method, route, headers=headers, content=json.dumps(body))

    refused(answer, 415, JSON_ONLY)
    assert list(store.jobs.iterdir()) == []
    assert list(store.projects.iterdir()) == []


@pytest.mark.parametrize(
    "kind", ["application/json; charset=utf-8", "Application/JSON", " application/json"]
)
def test_a_body_sent_as_application_json_with_parameters_or_capitals_is_read(
    client, kind
):
    answer = client.post(
        "/api/check", headers={**held(), "content-type": kind}, content=b"[]"
    )

    assert answer.status_code == 400


@pytest.mark.parametrize(
    "value",
    [
        pytest.param("1e999", id="beyond a float"),
        pytest.param('"/tmp/caf\\udce9"', id="a lone surrogate"),
        pytest.param('{"x": 1, "x": 2}', id="a key twice"),
    ],
)
@pytest.mark.parametrize("change", [change for change in CHANGES if change[2]])
def test_a_body_json_has_no_value_for_is_refused_before_anything_is_done(
    client, store, value, change, monkeypatch
):
    asked = []
    monkeypatch.setattr(
        "typantic.server.tools.run_tool", lambda *a, **k: asked.append(a)
    )
    method, route, body = change
    text = json.dumps({**body, "given": None}).replace("null", value)
    if route.startswith("/api/projects"):
        text = json.dumps({**body, "defaults": None}).replace("null", value)

    answer = client.request(
        method,
        route,
        headers={**held(), "content-type": "application/json"},
        content=text,
    )

    assert answer.status_code == 400
    assert answer.json()["error"] in {BEYOND, LONE, TWICE}
    assert asked == []
    assert list(store.jobs.iterdir()) == []
    assert list(store.projects.iterdir()) == []


def test_a_pair_of_surrogates_escaped_is_its_character(client, store):
    pair = (
        '{"locations": {"here": {"kind": "local"}}, "roots": ["/tmp/\\ud83d\\ude00"]}'
    )

    answer = client.put(
        "/api/projects/lab",
        headers={**held(), "content-type": "application/json"},
        content=pair,
    )

    assert answer.status_code == 200
    assert answer.json()["project"]["roots"] == ["/tmp/\U0001f600"]


@pytest.mark.parametrize(
    ("method", "route"),
    [
        ("GET", "/api/jobs/"),
        ("GET", "/api/tools/"),
        ("DELETE", "/api/projects/default/"),
        ("POST", "/api/check/"),
    ],
)
def test_a_route_with_a_trailing_slash_answers_404_and_redirects_nowhere(
    client, store, method, route
):
    store.write_default()
    headers = {**held(), "host": "localhost:8800"}

    answer = client.request(method, route, headers=headers, follow_redirects=False)

    refused(answer, 404, "Not Found")
    assert "location" not in answer.headers
    assert store.default.exists()


def test_a_closed_event_loop_drops_its_listener_and_a_failed_stream_cleans_up(
    store, tools
):
    jobs = Jobs(store, tools, kinds={}, every=None)

    async def broken_stream():
        request = Request({"type": "http", "method": "GET", "headers": []})
        response = await _events(jobs, ping=60)(request)
        assert len(jobs._listeners) == 1

        async def receive():
            await asyncio.Future()
            return {"type": "http.disconnect"}

        async def send(message):
            raise OSError("client gone")

        with pytest.raises(OSError, match="client gone"):
            await response({"type": "http"}, receive, send)

    asyncio.run(broken_stream())
    assert jobs._listeners == []

    loop = asyncio.new_event_loop()
    queue: asyncio.Queue[object] = asyncio.Queue()
    _listen(jobs, loop, queue)  # type: ignore[arg-type]
    assert len(jobs._listeners) == 1
    loop.close()
    jobs.halt()
    assert jobs._listeners == []


@pytest.mark.parametrize("route", ["/", "/login", "/api/tools"])
@pytest.mark.parametrize(
    "host",
    ["evil.example", "evil.example:8800", "127.0.0.1.evil.example", "localhost:"],
)
def test_gate_refuses_non_local_host_on_all_page_and_api_routes(client, route, host):
    answer = client.get(route, headers={**held(), "host": host}, follow_redirects=False)

    refused(answer, 403, FOREIGN)
    if route.startswith("/api/"):
        assert answer.headers.get_list("cache-control") == ["no-store"]


@pytest.mark.parametrize(
    "host", ["127.0.0.1:8800", "localhost:8800", "[::1]:8800", "[::1]"]
)
def test_gate_allows_ipv4_localhost_and_ipv6_loopback_hosts(client, host):
    answer = client.get("/api/tools", headers={**held(), "host": host})

    assert answer.status_code == 200


def test_client_disconnect_mid_body_returns_400_without_500_or_traceback(
    tools, store, capsys
):
    jobs = Jobs(store, tools, every=None)
    calls = Calls(tools, store, jobs, port=8800)
    page_app = application(
        tools,
        store,
        jobs,
        calls=calls,
        secret=SECRET,
        token=TOKEN,
        cookie=COOKIE,
        machine="login1",
    )
    door_app = private_application(calls, jobs, closing=threading.Event())

    async def send_cut(asgi_app, path, headers):
        messages = iter(
            [
                {"type": "http.request", "body": b'{"app":', "more_body": True},
                {"type": "http.disconnect"},
            ]
        )
        sent = []

        async def receive():
            return next(messages)

        async def send(message):
            sent.append(message)

        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": path,
            "raw_path": path.encode(),
            "query_string": b"",
            "headers": headers,
            "client": ("127.0.0.1", 50000),
            "server": ("127.0.0.1", 8800),
        }
        await asgi_app(scope, receive, send)
        return sent

    page_sent = asyncio.run(
        send_cut(
            page_app,
            "/api/check",
            [
                (b"host", b"127.0.0.1:8800"),
                (b"cookie", f"{COOKIE}={TOKEN}".encode()),
                (b"content-type", b"application/json"),
            ],
        )
    )
    door_sent = asyncio.run(
        send_cut(
            door_app,
            "/call",
            [(b"host", b"localhost"), (b"content-type", b"application/json")],
        )
    )

    assert page_sent[0]["status"] == 400
    assert door_sent[0]["status"] == 400
    assert "Traceback" not in capsys.readouterr().err


def test_login_303_carries_cache_control_no_store(client):
    answer = client.get("/login", params={"token": TOKEN}, follow_redirects=False)

    assert answer.status_code == 303
    assert answer.headers.get_list("cache-control") == ["no-store"]


def test_head_events_returns_immediately_without_streaming_or_leaking_listener(
    tools, store
):
    jobs = Jobs(store, tools, every=None)
    made = application(
        tools,
        store,
        jobs,
        calls=Calls(tools, store, jobs, port=8800),
        secret=SECRET,
        token=TOKEN,
        cookie=COOKIE,
        machine="login1",
    )

    with TestClient(made, base_url=BASE) as opened:
        answer = opened.head("/api/events", headers=held())

    assert answer.status_code == 200
    assert answer.headers["content-type"].startswith("text/event-stream")
    assert answer.headers.get_list("cache-control") == ["no-store"]
    assert answer.content == b""
    assert jobs._listeners == []


def test_until_avoids_catch_up_burst_after_a_stall(monkeypatch):
    now = [100.0]
    admitted_at = []

    class FakeRequest:
        async def is_disconnected(self):
            return False

    def admitted(_by):
        admitted_at.append(now[0])
        # Simulate a 5-second stall during the first check.
        if len(admitted_at) == 1:
            now[0] += 5.0

    async def fake_wait_for(coro, limit):
        coro.close()
        if limit > 0:
            now[0] += limit
        raise TimeoutError

    async def run():
        loop = asyncio.get_running_loop()
        monkeypatch.setattr(loop, "time", lambda: now[0])
        monkeypatch.setattr(asyncio, "wait_for", fake_wait_for)
        waiting = _Waiting(FakeRequest(), admitted, None, None)
        seen = {"id": "j1", "state": "running", "run": 1}
        await _until(asyncio.Queue(), seen, 108.0, "helper", waiting)

    asyncio.run(run())

    # Checks at 101.0 (stalls to 106.0), then 107.0, 108.0 — NOT a burst at 106.0.
    assert admitted_at == [101.0, 107.0, 108.0]
