"""The private file's application: one route, its checks in order, its answers."""

import json
import threading
from contextlib import nullcontext
from importlib import metadata

import pytest
from conftest import programs
from starlette.testclient import TestClient

from typantic import _names
from typantic.server.ai_calls import Calls
from typantic.server.http import (
    BROWSER,
    LIMIT,
    application,
    cookie_name,
    private_application,
)
from typantic.server.jobs import Jobs
from typantic.server.store import Store
from typantic.server.tools import Tool, Tools

VERSION = metadata.version(_names.PACKAGE)
TOKEN = "vQ3kT9xLr2mWb7nY0sPq4Hc8"
SECRET = bytes(range(32))
"""The secret of the start the application is made for."""
UNKNOWN = (
    "{} is not an AI program this server knows: it was removed or never added. "
    "Tell the person."
)


@pytest.fixture(scope="module")
def tools():
    """The tools installed beside the tests, described once for the module."""
    return Tools()


@pytest.fixture
def store(tmp_path, monkeypatch):
    """A store with the default project and holiday, and the AI program helper."""
    monkeypatch.setenv("HOME", "/home/ana")
    made = Store(tmp_path / "store")
    made.projects.mkdir(parents=True)
    made.jobs.mkdir()
    made.write_default()
    (made.projects / "holiday.json").write_text(
        json.dumps(
            {
                "roots": ["/home/ana/photos"],
                "locations": {
                    "here": {"kind": "local"},
                    "gpu": {
                        "kind": "slurm",
                        "partition": "gpu",
                        "cpus": None,
                        "setup": ["module load cuda"],
                    },
                },
                "defaults": {
                    "imgtool resize": {"width": 1024},
                    "formtool export": {"quality": 80},
                },
            }
        ),
        encoding="utf-8",
    )
    (made.projects / "broken.json").write_text("{", encoding="utf-8")
    programs(made, "helper")
    return made


@pytest.fixture
def jobs(store, tools):
    return Jobs(store, tools, every=None)


def client_of(tools, store, jobs):
    calls = Calls(tools, store, jobs, port=8800)
    return TestClient(private_application(calls, jobs, closing=threading.Event()))


@pytest.fixture
def client(tools, store, jobs):
    with client_of(tools, store, jobs) as made:
        yield made


def call(client, tool, arguments=None, *, caller="helper", **more):
    document = {
        "version": VERSION,
        "caller": caller,
        "tool": tool,
        "arguments": {} if arguments is None else arguments,
        **more,
    }
    return client.post("/call", json=document)


def said(answer, status, message):
    assert (answer.status_code, answer.json()) == (
        status,
        {"error": message, "text": message},
    )
    assert answer.headers["content-type"] == "application/json"


def data(answer):
    assert answer.status_code == 200, answer.text
    found = answer.json()
    assert set(found) == {"data", "text"}
    assert found["text"] == json.dumps(
        found["data"], separators=(",", ":"), ensure_ascii=False
    )
    return found["data"]


@pytest.mark.parametrize("header", ["origin", "sec-fetch-site"])
def test_a_request_a_browser_sends_is_refused_before_its_body_is_read(client, header):
    answer = client.post(
        "/call", content=b"not read", headers={header: "http://127.0.0.1:8800"}
    )

    said(answer, 403, BROWSER)
    assert BROWSER == "the private file takes no request a browser sends"


def test_a_request_a_browser_sends_elsewhere_is_refused_too(client):
    said(client.get("/api/jobs", headers={"origin": "null"}), 403, BROWSER)


def test_once_the_stop_has_begun_every_request_is_refused(client, jobs):
    jobs.halt()

    said(client.post("/call", content=b"not read"), 503, "the server is stopping")
    said(client.get("/login"), 503, "the server is stopping")


@pytest.mark.parametrize("header", ["origin", "sec-fetch-site"])
def test_a_request_a_browser_sends_is_refused_as_such_once_the_stop_has_begun(
    client, jobs, header
):
    jobs.halt()

    answer = client.post(
        "/call", content=b"not read", headers={header: "http://127.0.0.1:8800"}
    )

    said(answer, 403, BROWSER)


@pytest.mark.parametrize(
    ("headers", "content", "status", "message"),
    [
        (
            {"content-type": "text/plain"},
            b"{}",
            415,
            "a request body is read only as application/json",
        ),
        (
            {"content-type": "application/json"},
            b" " * (LIMIT + 1),
            413,
            "a request body is at most 1 MiB",
        ),
        (
            {"content-type": "application/json"},
            b"{",
            400,
            "the request body is no JSON document",
        ),
        (
            {"content-type": "application/json"},
            b'{"version": "a", "version": "b"}',
            400,
            "the request body holds a key twice in one object",
        ),
    ],
)
def test_the_body_is_read_as_the_page_s_are(client, headers, content, status, message):
    said(client.post("/call", content=content, headers=headers), status, message)


def test_a_command_of_another_version_is_told_so_whatever_else_its_call_holds(
    client,
):
    answer = client.post("/call", json={"version": "0.8.0", "colour": "red"})

    said(
        answer,
        409,
        f"The AI program's command is version 0.8.0 and the server {VERSION}. Tell "
        "the person, who starts the server again where it is the older, or "
        "else reconnects the AI program to its MCP server.",
    )


def test_a_private_file_made_again_keeps_the_version_the_server_started_with(
    tools, store, jobs, monkeypatch
):
    # An upgrade in place: the version installed changes once the server runs,
    # and the keeper makes the private file's application again.
    installed = metadata.version

    def upgraded(name):
        return "99.0.0" if name == _names.PACKAGE else installed(name)

    monkeypatch.setattr(metadata, "version", upgraded)
    with client_of(tools, store, jobs) as made:
        newer = call(made, "list_projects", version="99.0.0")
        started = call(made, "list_projects")

    said(
        newer,
        409,
        f"The AI program's command is version 99.0.0 and the server {VERSION}. "
        "Tell the person, who starts the server again where it is the older, or "
        "else reconnects the AI program to its MCP server.",
    )
    assert started.status_code == 200
    assert metadata.version(_names.PACKAGE) == "99.0.0"


@pytest.mark.parametrize(
    ("document", "message"),
    [
        ({"version": VERSION, "tool": "x", "arguments": {}}, "caller: Field required"),
        (
            {"version": 9, "caller": "helper", "tool": "x", "arguments": {}},
            "version: Input should be a valid string",
        ),
        (
            {
                "version": VERSION,
                "caller": "helper",
                "tool": "x",
                "arguments": [],
                "colour": "red",
            },
            (
                "arguments: Input should be a valid dictionary; colour: Extra "
                "inputs are not permitted"
            ),
        ),
        (["a call"], "Input should be a valid dictionary or instance of Call"),
    ],
)
def test_a_call_of_another_shape_is_refused_with_pydantic_s_errors(
    client, document, message
):
    said(client.post("/call", json=document), 400, message)


def test_a_caller_the_server_does_not_know_is_refused_before_the_tool(client, jobs):
    answer = call(client, "no_such_tool", {"x": 1}, caller="ana")

    said(answer, 403, UNKNOWN.format("ana"))


def test_a_tool_that_does_not_exist_is_refused_by_its_name(client):
    said(call(client, "delete_job"), 404, "there is no tool named 'delete_job'")


@pytest.mark.parametrize("tool", ["delete_job", "restart_job"])
def test_a_tool_without_a_handler_is_refused_as_one_that_does_not_exist(client, tool):
    said(call(client, tool, {"x": 1}), 404, f"there is no tool named {tool!r}")


def test_arguments_a_tool_refuses_are_named(client):
    said(
        call(client, "list_projects", {"project": "holiday"}),
        400,
        "list_projects takes no argument project",
    )


def test_a_counted_call_that_would_begin_once_the_stop_has_begun_is_refused(
    client, jobs, monkeypatch
):
    monkeypatch.setattr(jobs, "operation", lambda: nullcontext(enter_result=False))

    said(call(client, "check_settings"), 503, "the server is stopping")


@pytest.mark.parametrize(
    "path",
    [
        "/api/jobs",
        "/login",
        "/",
        "/api/tools",
        "/api/ai",
        "/call/",
        f"/mcp/helper/{'A' * 24}",
    ],
)
def test_no_route_of_the_page_exists_on_the_private_file(client, path):
    said(client.get(path), 404, "Not Found")


@pytest.mark.parametrize(
    ("method", "body"),
    [
        pytest.param("PUT", {"per_minute": 99, "at_once": 99}, id="change"),
        pytest.param("DELETE", None, id="removal"),
    ],
)
def test_the_private_file_neither_changes_nor_removes_an_ai_program(
    client, store, method, body
):
    before = (store.root / "ai.json").read_bytes()

    said(client.request(method, "/api/ai/helper", json=body), 404, "Not Found")
    assert (store.root / "ai.json").read_bytes() == before


def test_the_route_takes_post_alone(client):
    answer = client.get("/call")

    said(answer, 405, "Method Not Allowed")
    assert answer.headers["allow"] == "POST"


def test_on_the_page_s_port_the_route_does_not_exist(tools, store, jobs):
    cookie = cookie_name("login1", store.root)
    page = application(
        tools,
        store,
        jobs,
        calls=Calls(tools, store, jobs, port=8800),
        secret=SECRET,
        token=TOKEN,
        cookie=cookie,
        machine="l1",
    )
    document = {"version": VERSION, "caller": "helper", "tool": "list_projects"}

    with TestClient(page, base_url="http://127.0.0.1:8800") as client:
        refused = client.post("/call", json={**document, "arguments": {}})
        client.get("/login", params={"token": TOKEN})
        missing = client.post("/call", json={**document, "arguments": {}})

    assert refused.status_code == 401
    assert (missing.status_code, missing.json()) == (404, {"error": "Not Found"})


def test_list_commands_lists_every_command_in_its_tool_s_order(client):
    found = data(call(client, "list_commands"))

    assert found["tools_not_described"] == []
    assert [command["command"] for command in found["commands"]] == [
        "formtool train",
        "formtool clear out",
        "formtool report",
        "formtool fill",
        "formtool export",
        "formtool pack",
        "formtool draw",
        "formtool connect",
        "formtool send",
        "formtool fetch",
        "formtool order",
        "formtool tune",
        "formtool total",
        "imgtool resize",
        "imgtool wait",
        "imgtool fail",
        "imgtool upload",
    ]
    by_name = {command.pop("command"): command for command in found["commands"]}
    assert by_name["formtool clear out"] == {
        "about": (
            "Delete the files in a folder: every one, or those older than some days."
        ),
        "destructive": True,
        "runs_until_stopped": False,
    }
    assert by_name["imgtool wait"] == {
        "about": "Wait until the time is up, printing a line every second.",
        "destructive": False,
        "runs_until_stopped": True,
    }
    assert by_name["imgtool resize"] == {
        "about": "Resize every image in a folder.",
        "destructive": False,
        "runs_until_stopped": False,
    }


class Installed:
    """Tools stood in for: what ``read`` answers."""

    def __init__(self, *tools):
        self.tools = list(tools)

    def read(self):
        return self.tools


DESCRIBED = {
    "version": 1,
    "root": False,
    "schema": {
        "type": "object",
        "properties": {
            "token": {"type": "string", "writeOnly": True},
            "depth": {"type": "integer", "default": 2},
        },
    },
    "settings": {
        "token": {
            "keys": ["token"],
            "required": False,
            "secret": True,
            "settable": True,
            "why": None,
            "applies_when": None,
            "output": False,
            "hint": {
                "positional": False,
                "short": None,
                "flag": None,
                "envvar": "SECRETTOOL_TOKEN",
                "group": None,
            },
            "group": None,
            "settings": None,
            "whole": None,
        },
        "depth": {
            "keys": ["depth"],
            "required": False,
            "secret": False,
            "settable": True,
            "why": None,
            "applies_when": None,
            "output": False,
            "hint": None,
            "group": None,
            "settings": None,
            "whole": None,
        },
    },
}
"""A command's description with a secret its job reads from a variable."""


def stood_in(store, jobs, *tools):
    return client_of(Installed(*tools), store, jobs)


ODD = Tool(
    "oddtool",
    "oddtool",
    "/v/bin/oddtool",
    "0.3",
    None,
    (
        {
            "words": ["seen"],
            "help": "Seen.\n\nMore.",
            "marks": [],
            "description": DESCRIBED,
        },
        {
            "words": ["kept"],
            "help": "",
            "marks": ["hidden"],
            "description": DESCRIBED,
        },
        {"words": ["strict"], "help": "", "marks": [], "error": "ModelError: no"},
        {
            "words": ["filed"],
            "help": "Read from a file.",
            "marks": ["file_only"],
            "description": DESCRIBED,
        },
        {
            "words": ["read"],
            "help": "Read from a variable.",
            "marks": [],
            "description": DESCRIBED,
        },
    ),
)
BROKEN = "describe ended with status 1: ModuleNotFoundError: No module named 'torch'"
TWICE = "twin is registered by two distributions: a, b"


def test_list_commands_leaves_hidden_ones_out_and_says_what_cannot_be_used(store, jobs):
    tools = [
        ODD,
        Tool("tiletool", "tiletool", "/v/bin/tiletool", None, BROKEN),
        Tool("twin", "a", "/v/bin/twin", None, TWICE),
        Tool("twin", "b", "/v/bin/twin", None, TWICE),
    ]

    with stood_in(store, jobs, *tools) as client:
        found = data(call(client, "list_commands"))

    assert found == {
        "commands": [
            {
                "command": "oddtool seen",
                "about": "Seen.",
                "destructive": False,
                "runs_until_stopped": False,
            },
            {"command": "oddtool strict", "cannot_be_used": "ModelError: no"},
            {
                "command": "oddtool filed",
                "about": "Read from a file.",
                "destructive": False,
                "runs_until_stopped": False,
            },
            {
                "command": "oddtool read",
                "about": "Read from a variable.",
                "destructive": False,
                "runs_until_stopped": False,
            },
        ],
        "tools_not_described": [
            {"tool": "tiletool", "reason": BROKEN},
            {"tool": "twin", "reason": TWICE},
        ],
    }


def test_describe_command_gives_a_command_whole_with_its_project_s_usual_values(
    client,
):
    found = data(
        call(
            client,
            "describe_command",
            {"command": "imgtool resize", "project": "holiday"},
        )
    )

    assert found == {
        "command": "imgtool resize",
        "tool_version": "1.2",
        "what_it_does": "Resize every image in a folder.",
        "destructive": False,
        "runs_until_stopped": False,
        "settings_are_one_value": False,
        "settings": {
            "description": "Resize every image in a folder.",
            "properties": {
                "folder": {
                    "description": "Folder with the images.",
                    "format": "path",
                    "title": "Folder",
                    "type": "string",
                },
                "width": {
                    "description": "Default: 800.",
                    "minimum": 100,
                    "title": "Width",
                    "type": "integer",
                },
                "out": {
                    "description": 'Where the resized images go. Default: "resized".',
                    "format": "path",
                    "title": "Out",
                    "type": "string",
                },
            },
            "required": ["folder"],
            "title": "Resize",
            "type": "object",
        },
        "required": ["folder"],
        "rules": [],
        "secrets": [],
        "cannot_be_set": [],
        "project": "holiday",
        "usual_values": {"width": 1024},
    }


def test_describe_command_says_the_rules_and_every_usual_value_whether_it_counts(
    client,
):
    found = data(
        call(
            client,
            "describe_command",
            {"command": "formtool export", "project": "holiday"},
        )
    )

    assert found["rules"] == [
        'compress counts only when format is "png" or "jpeg"',
        "level counts only when compress is true",
        'quality counts only when format is "jpeg"',
        'strip counts only when format is "svg", or when compress is true',
        'effort counts only when format is "png" and compress is true',
    ]
    assert found["usual_values"] == {"quality": 80}
    assert found["settings"]["properties"]["format"] == {
        "description": 'Default: "png".',
        "enum": ["png", "jpeg", "svg"],
        "title": "Format",
        "type": "string",
    }


def test_describe_command_moves_every_default_into_its_description_at_any_depth(
    client,
):
    found = data(call(client, "describe_command", {"command": "formtool connect"}))
    schema = found["settings"]

    assert found["project"] == "default"
    assert found["secrets"] == [
        {"setting": "login.password", "variable": "FORMTOOL_PASSWORD"}
    ]
    assert found["required"] == ["login"]
    assert schema["properties"]["login"] == {
        "$ref": "#/$defs/Login",
        "writeOnly": True,
    }
    assert schema["properties"]["retry"] == {
        "$ref": "#/$defs/Retry",
        "description": 'Default: {"times": 3, "wait": 1.0}.',
    }
    assert schema["properties"]["mirror"]["description"] == (
        'Tried where the server does not answer. Default: {"host": "127.0.0.1", '
        '"port": 8000}.'
    )
    assert schema["$defs"]["Proxy"]["properties"]["port"] == {
        "description": "Default: 3128.",
        "title": "Port",
        "type": "integer",
    }
    assert "default" not in json.dumps(schema).replace('"Default: ', "")


def test_describe_command_names_the_secrets_and_the_settings_that_cannot_be_set(
    client,
):
    sent = data(call(client, "describe_command", {"command": "formtool send"}))
    ordered = data(call(client, "describe_command", {"command": "formtool order"}))
    total = data(call(client, "describe_command", {"command": "formtool total"}))

    assert sent["secrets"] == [
        {"setting": "token", "variable": "FORMTOOL_TOKEN"},
        {"setting": "key", "variable": None},
    ]
    assert sent["required"] == ["file", "token"]
    assert ordered["cannot_be_set"] == [
        {"setting": "first", "why": "it is read only through an alias path"},
        {
            "setting": "rule",
            "why": "pydantic cannot describe its type: core_schema.CallableSchema",
        },
    ]
    assert ordered["settings"]["properties"]["rule"] == {
        "title": "Rule",
        "x-not-settable": "core_schema.CallableSchema",
    }
    assert (total["settings_are_one_value"], total["required"]) == (True, [])
    assert total["settings"] == {
        "description": "Add up the numbers given.",
        "items": {"type": "integer"},
        "title": "Total",
        "type": "array",
    }


def test_a_file_only_command_s_secret_reads_no_variable(store, jobs):
    with stood_in(store, jobs, ODD) as client:
        filed = data(call(client, "describe_command", {"command": "oddtool filed"}))
        read = data(call(client, "describe_command", {"command": "oddtool read"}))

    assert filed["secrets"] == [{"setting": "token", "variable": None}]
    assert read["secrets"] == [{"setting": "token", "variable": "SECRETTOOL_TOKEN"}]
    assert read["settings"]["properties"]["depth"] == {
        "type": "integer",
        "description": "Default: 2.",
    }


@pytest.mark.parametrize(
    ("command", "status", "message"),
    [
        (
            "",
            400,
            "command: give a tool's name, then its command's words (imgtool resize)",
        ),
        (
            " resize",
            400,
            "command: give a tool's name, then its command's words (imgtool resize)",
        ),
        ("imgtol", 404, "no tool is named 'imgtol'; the tools are formtool, imgtool"),
        (
            "imgtool clean-up",
            404,
            (
                "imgtool has no command 'clean-up'; its commands: resize, wait, fail, "
                "upload"
            ),
        ),
        (
            "imgtool",
            404,
            "imgtool has no command ''; its commands: resize, wait, fail, upload",
        ),
    ],
)
def test_a_command_is_named_by_its_tool_and_its_words(client, command, status, message):
    said(call(client, "describe_command", {"command": command}), status, message)


def solo(*marks):
    """A tool named solo whose one command is its root command, with marks."""
    row = {"words": [], "help": "", "marks": list(marks), "description": DESCRIBED}
    return Tool("solo", "solo", "/v/bin/solo", "0.1", None, (row,))


@pytest.mark.parametrize(
    ("marks", "message"),
    [
        ((), "solo has no command 'nope'; its commands: solo"),
        (("hidden",), "solo has no command 'nope'"),
    ],
)
def test_a_command_that_is_not_there_names_a_root_command_by_its_tool_s_name(
    store, jobs, marks, message
):
    with stood_in(store, jobs, solo(*marks)) as client:
        answer = call(client, "describe_command", {"command": "solo nope"})

    said(answer, 404, message)


def test_a_command_named_in_the_tools_ways_is_refused_as_the_page_refuses_it(
    store, jobs
):
    tools = [ODD, Tool("tiletool", "tiletool", "/v/bin/tiletool", None, BROKEN)]

    with stood_in(store, jobs, *tools) as client:
        hidden = data(call(client, "describe_command", {"command": "oddtool kept"}))
        unusable = call(client, "describe_command", {"command": "oddtool strict"})
        undescribed = call(client, "describe_command", {"command": "tiletool tile"})
        missing = call(client, "describe_command", {"command": "oddtool gone"})
    with stood_in(store, jobs) as client:
        nothing = call(client, "describe_command", {"command": "imgtool resize"})

    assert hidden["command"] == "oddtool kept"
    said(unusable, 409, "oddtool strict cannot be used: ModelError: no")
    said(undescribed, 409, f"tiletool cannot be described: {BROKEN}")
    said(
        missing,
        404,
        "oddtool has no command 'gone'; its commands: seen, strict, filed, read",
    )
    said(nothing, 404, "no tool is named 'imgtool'; no tool is installed")


def test_describe_command_refuses_a_project_that_is_not_there_or_not_read(client):
    said(
        call(client, "describe_command", {"command": "imgtool resize", "project": "x"}),
        404,
        "no project is named 'x'",
    )
    said(
        call(
            client,
            "describe_command",
            {"command": "imgtool resize", "project": "broken"},
        ),
        409,
        "project broken cannot be read: no JSON document",
    )


def test_list_projects_gives_each_one_s_folders_locations_and_switch(client, store):
    found = data(call(client, "list_projects"))

    assert found == {
        "projects": [
            {
                "project": "default",
                "folders": ["/home/ana"],
                "locations": [
                    {"location": "here", "kind": "local", "saved": {"setup": []}}
                ],
                "destructive_allowed": False,
            },
            {
                "project": "holiday",
                "folders": ["/home/ana/photos"],
                "locations": [
                    {"location": "here", "kind": "local", "saved": {"setup": []}},
                    {
                        "location": "gpu",
                        "kind": "slurm",
                        "saved": {
                            "partition": "gpu",
                            "extra": [],
                            "setup": ["module load cuda"],
                        },
                    },
                ],
                "destructive_allowed": False,
            },
        ],
        "cannot_be_read": [{"project": "broken", "reason": "no JSON document"}],
    }


def test_a_call_s_answer_says_its_data_as_compact_text(client):
    answer = call(client, "list_projects")

    assert answer.json()["text"].startswith('{"projects":[{"project":"default",')


def test_a_caller_removed_after_its_add_is_refused(client, store):
    (store.root / "ai.json").unlink()

    said(call(client, "list_projects"), 403, UNKNOWN.format("helper"))


def test_describe_command_ignores_non_schema_payloads_in_examples_and_defaults(
    store, jobs
):
    tricky = {
        "version": 1,
        "root": False,
        "schema": {
            "type": "object",
            "properties": {
                "payload": {
                    "type": "object",
                    "description": "Free-form.",
                    "default": {"properties": "not-a-dict"},
                    "examples": [
                        {"properties": "not-a-dict"},
                        {"properties": {"inner": {"default": 7}}},
                    ],
                },
                "fixed": {
                    "const": {"properties": [1, 2]},
                    "enum": [{"properties": 1}],
                },
                "flag_schema": True,
            },
            "anyOf": [True, {"type": "object"}],
        },
        "settings": {
            "payload": {
                "keys": ["payload"],
                "required": False,
                "secret": False,
                "settable": True,
                "why": None,
                "applies_when": None,
                "output": False,
                "hint": None,
                "group": None,
                "settings": None,
                "whole": None,
            },
        },
    }
    tool = Tool(
        "examp",
        "examp",
        "/v/bin/examp",
        "1.0",
        None,
        ({"words": ["run"], "help": "Run.", "marks": [], "description": tricky},),
    )

    described = data(
        call(stood_in(store, jobs, tool), "describe_command", {"command": "examp run"})
    )

    props = described["settings"]["properties"]
    assert props["payload"]["description"] == (
        'Free-form. Default: {"properties": "not-a-dict"}.'
    )
    assert "default" not in props["payload"]
    assert props["payload"]["examples"] == [
        {"properties": "not-a-dict"},
        {"properties": {"inner": {"default": 7}}},
    ]
    assert props["fixed"] == {
        "const": {"properties": [1, 2]},
        "enum": [{"properties": 1}],
    }
    assert props["flag_schema"] is True
