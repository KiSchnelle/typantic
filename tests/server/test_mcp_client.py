"""Both ways in held to both forms of MCP by MCP's own client, against a real server.

The client is the official SDK's. Over its stdio transport it starts the
console script itself, ``mcp NAME``, once in its mode ``auto``
(``server/discover``, then MCP's form of 2026-07-28) and once in its mode
``legacy`` (the handshake). Over an address it speaks to the server's port at
the AI program's address the start-up lines print, in those two modes and
pinned to 2026-07-28, on an HTTP client that asks no proxy the environment
names. The server is the real one, a process of its own on a store of the
test's, its private folder under the test's own root.
"""

import ast
import contextlib
import http.client
import json
import logging
import os
import select
import signal
import socket
import subprocess
import sys
import time
from importlib import metadata
from pathlib import Path

import anyio
import httpx2
import pytest
from conftest import programs
from mcp import Client, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.exceptions import MCPError

import typantic
from typantic import _names
from typantic.server import ai, private
from typantic.server.ai_tools import TOOLS
from typantic.server.store import Store

DEADLINE = 60.0
VERSION = metadata.version(_names.PACKAGE)
MODES = ["auto", "legacy"]
VERSIONS = {"auto": "2026-07-28", "legacy": "2025-11-25"}
SCRIPT = Path(sys.executable).parent / _names.SCRIPT
ENDED = b"valid until this server stops.\n"
"""How the start-up lines' last line ends, whichever addresses they print."""
AT = {"auto": "2026-07-28", "legacy": "2025-11-25", "2026-07-28": "2026-07-28"}
"""The client's modes at an address, each with the form of MCP it speaks there."""
NOT_VALID = (
    "This AI program's address is not valid: the server started again since it was "
    "copied, or the AI program was removed or never added. Tell the person, who "
    "opens the page anew from the server's Open: line and copies the address again "
    "from Tools."
)
NO_SERVER = (
    "No server is running for this store. Tell the person, who starts it in a "
    "terminal of their own."
)


def until(condition):
    """Wait until a condition holds, within the deadline."""
    deadline = time.monotonic() + DEADLINE
    while not condition():
        assert time.monotonic() < deadline, "the condition did not come to hold"
        time.sleep(0.01)


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class Served:
    """The real server, started on a store in a process of its own."""

    def __init__(self, store, port, before=""):
        """Start it; ``before`` is code run in it before its command line."""
        code = (
            "import pathlib; "
            f"from {_names.PACKAGE}.server import private; "
            f"private.ROOT = pathlib.Path({str(private.ROOT)!r}); "
            f"{before}"
            f"from {_names.PACKAGE}.server import app; app.main()"
        )
        self.store = store
        self.port = port
        self.process = subprocess.Popen(  # noqa: S603 - the interpreter running these tests
            [
                sys.executable,
                "-c",
                code,
                "serve",
                "--store",
                str(store),
                "--port",
                str(port),
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self.banner = self._banner()
        try:
            self.cookie = self._login()
        except BaseException:
            self.close()
            raise

    def _login(self):
        """The cookie the banner's token gets at ``/login``."""
        token = self.banner.split("token=")[1].split()[0]
        connection = http.client.HTTPConnection(
            "127.0.0.1", self.port, timeout=DEADLINE
        )
        try:
            connection.request("GET", f"/login?token={token}")
            return connection.getresponse().getheader("set-cookie").split(";")[0]
        finally:
            connection.close()

    def _banner(self):
        printed = b""
        deadline = time.monotonic() + DEADLINE
        while not printed.endswith(ENDED):
            left = deadline - time.monotonic()
            ready, _, _ = select.select([self.process.stdout], [], [], max(left, 0))
            chunk = os.read(self.process.stdout.fileno(), 4096) if ready else b""
            if not chunk:
                self.process.kill()
                _, stderr = self.process.communicate(timeout=DEADLINE)
                pytest.fail(f"no banner: {printed!r}, {stderr!r}")
            printed += chunk
        return printed.decode()

    def address(self, name="helper"):
        """An AI program's address, as the start-up lines print it."""
        start = f"  AI program {name}: "
        (line,) = [line for line in self.banner.splitlines() if line.startswith(start)]
        return line.removeprefix(start)

    def socket(self):
        served = json.loads((self.store / "server.json").read_text(encoding="utf-8"))
        return Path(served["socket"])

    def launch(self, key, words, given, project="default"):
        """A launch from the page, as the person; the job's id."""
        document = {
            "key": key,
            "project": project,
            "location": "here",
            "app": "imgtool",
            "words": words,
            "version": "1.2",
            "given": given,
        }
        connection = http.client.HTTPConnection(
            "127.0.0.1", self.port, timeout=DEADLINE
        )
        try:
            connection.request(
                "POST",
                "/api/jobs",
                body=json.dumps(document),
                headers={"cookie": self.cookie, "content-type": "application/json"},
            )
            answer = connection.getresponse()
            found = json.loads(answer.read())
        finally:
            connection.close()
        assert answer.status == 201, found
        return found["job"]["id"]

    def stop(self, sent=signal.SIGINT):
        """Stop it with a signal; its exit status."""
        if self.process.poll() is None:
            self.process.send_signal(sent)
        self.process.communicate(timeout=DEADLINE)
        return self.process.returncode

    def close(self):
        if self.process.poll() is None:
            self.process.kill()
        self.process.communicate(timeout=DEADLINE)


def test_a_server_whose_login_fails_is_stopped(store, monkeypatch):
    started = []
    real = subprocess.Popen

    def popen(*arguments, **named):
        started.append(real(*arguments, **named))
        return started[-1]

    monkeypatch.setattr(subprocess, "Popen", popen)
    monkeypatch.setattr(
        http.client.HTTPResponse, "getheader", lambda self, name, default=None: None
    )

    try:
        with pytest.raises(AttributeError):
            Served(store, free_port())
        ended = [process.poll() is not None for process in started]
    finally:
        for process in started:
            if process.poll() is None:
                process.kill()
                process.communicate(timeout=DEADLINE)

    assert ended == [True]


def png():
    """A PNG of one white pixel."""
    import struct  # noqa: PLC0415
    import zlib  # noqa: PLC0415

    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    header = struct.pack(">IIBBBBB", 1, 1, 8, 0, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(b"\x00\xff"))
        + chunk(b"IEND", b"")
    )


@pytest.fixture
def store(tmp_path):
    """A store with the project holiday and the AI program helper added.

    holiday's folder holds three pictures; its location is ``here`` and its
    usual value for ``imgtool resize`` is ``width`` 320.
    """
    photos = tmp_path / "photos"
    photos.mkdir()
    for number in range(1, 4):
        (photos / f"p{number}.png").write_bytes(png())
    made = Store(tmp_path / "store")
    made.projects.mkdir(parents=True)
    made.jobs.mkdir()
    (made.projects / "holiday.json").write_text(
        json.dumps(
            {
                "roots": [str(photos)],
                "locations": {"here": {"kind": "local"}},
                "defaults": {"imgtool resize": {"width": 320}},
            }
        ),
        encoding="utf-8",
    )
    programs(made, "helper")
    return made.root


@pytest.fixture
def served(store):
    """The real server on the store, stopped at the test's end."""
    started = []

    def start():
        started.append(Served(store, free_port()))
        return started[-1]

    yield start
    for server in started:
        server.close()
    for job in (store / "jobs").iterdir():
        status = job / "job.status"
        found = status.read_text(encoding="utf-8") if status.exists() else ""
        if "ended " in found:
            continue
        for line in found.splitlines():
            if line.startswith("started "):
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(int(line.split()[4]), signal.SIGKILL)


def connected(store, mode, errors):
    """MCP's own client, which starts ``mcp helper`` on the store over stdio."""
    line = StdioServerParameters(
        command=str(SCRIPT), args=["mcp", "helper", "--store", str(store)]
    )
    return Client(stdio_client(line, errlog=errors), mode=mode)


def session(store, mode, errors_file, body):
    """Run ``body(client)`` in a session of the client, bounded; what it returns."""

    async def main():
        with anyio.fail_after(DEADLINE * 3):
            async with connected(store, mode, errors_file) as client:
                return await body(client)

    return anyio.run(main)


def text(answer):
    (content,) = answer.content
    return content.text


def data(answer):
    assert answer.is_error is False, text(answer)
    return answer.structured_content


def refused(answer):
    assert answer.is_error is True
    assert answer.structured_content is None
    return text(answer)


@pytest.fixture
def errors(tmp_path):
    """The command's standard error, a file the test reads."""
    with (tmp_path / "command.err").open("w+", encoding="utf-8") as file:
        yield file


@pytest.mark.parametrize("mode", MODES)
def test_the_list_is_the_tools_in_order_with_titles_hints_and_strict_schemas(
    store, errors, mode
):
    async def body(client):
        listed = await client.list_tools()
        return client.protocol_version, client.server_info, client.instructions, listed

    version, info, instructions, listed = session(store, mode, errors, body)

    assert version == VERSIONS[mode]
    assert (info.name, info.version) == (_names.PACKAGE, VERSION)
    assert [tool.name for tool in listed.tools] == [tool.name for tool in TOOLS]
    for tool, definition in zip(listed.tools, TOOLS, strict=True):
        assert tool.title == definition.title
        assert tool.description == definition.description
        hints = tool.annotations.model_dump(by_alias=True, exclude_none=True)
        assert hints == dict(definition.hints)
        assert tool.input_schema == definition.arguments.model_json_schema()
        assert tool.input_schema["additionalProperties"] is False
        assert tool.output_schema is None
    assert "installed here (formtool, imgtool) as jobs" in instructions
    assert instructions.endswith(
        "Your launches are listed as launched by helper; you stop only those."
    )
    errors.seek(0)
    assert errors.read() == ""


FINAL = {"done", "stopped", "failed"}


async def follow(client, job_id, states=frozenset(FINAL)):
    """A job as get_job answers it, once its state is one of these, asked with waits."""
    while True:
        answer = await client.call_tool(
            "get_job", {"job_id": job_id, "wait_seconds": 30}
        )
        found = data(answer)
        if found["state"] in states:
            return found


async def projects(client):
    return await client.call_tool("list_projects", {})


@pytest.mark.parametrize("mode", MODES)
def test_a_whole_run_describes_checks_launches_follows_reads_and_stops(
    store, served, errors, tmp_path, mode
):
    server = served()
    page_job = server.launch("from-the-page", ["wait"], {"seconds": 3600})
    photos = str(tmp_path / "photos")
    resize = {
        "command": "imgtool resize",
        "project": "holiday",
        "key": "trip-1",
        "settings": {"folder": photos},
    }

    async def body(client):
        said = {
            "described": await client.call_tool(
                "describe_command", {"command": "imgtool resize", "project": "holiday"}
            ),
            "checked": await client.call_tool(
                "check_settings",
                {
                    "command": "imgtool resize",
                    "project": "holiday",
                    "settings": {"folder": photos},
                },
            ),
            "launched": await client.call_tool("launch_job", resize),
            "again": await client.call_tool("launch_job", resize),
        }
        job_id = data(said["launched"])["job"]["job_id"]
        said["ended"] = await follow(client, job_id)
        said["log"] = await client.call_tool("read_job_log", {"job_id": job_id})
        said["files"] = await client.call_tool(
            "list_job_files", {"job_id": job_id, "folder": "output:out"}
        )
        said["file"] = await client.call_tool(
            "read_job_file",
            {"job_id": job_id, "folder": "output:out", "path": "p1.png.txt"},
        )
        said["photos"] = await client.call_tool("list_files", {"path": photos})
        waiting = await client.call_tool(
            "launch_job",
            {
                "command": "imgtool wait",
                "project": "holiday",
                "key": "wait-1",
                "settings": {"seconds": 3600},
            },
        )
        wait_id = data(waiting)["job"]["job_id"]
        said["running"] = await follow(client, wait_id, {"running", *FINAL})
        said["stop"] = await client.call_tool("stop_job", {"job_id": wait_id})
        said["stopped"] = await follow(client, wait_id)
        said["not_ours"] = await client.call_tool("stop_job", {"job_id": page_job})
        return job_id, wait_id, said

    job_id, wait_id, said = session(store, mode, errors, body)

    launched_as_described(said, photos, job_id)
    assert [job.name for job in (store / "jobs").iterdir()].count(job_id) == 1
    assert len(list((store / "jobs").iterdir())) == 3
    read_as_written(said)
    stopped_as_asked(said, wait_id, page_job)
    errors.seek(0)
    assert errors.read() == ""


def launched_as_described(said, photos, job_id):
    """The command described, checked and launched twice with one key: one job."""
    described = data(said["described"])
    assert (described["command"], described["project"]) == ("imgtool resize", "holiday")
    assert described["usual_values"] == {"width": 320}
    checked = data(said["checked"])
    assert checked["ok"] is True
    assert checked["settings"] == {"folder": photos, "width": 320}
    assert checked["from_usual_values"] == ["width"]
    launched, again = data(said["launched"]), data(said["again"])
    assert launched["existing"] is False
    assert launched["settings"] == {"folder": photos, "width": 320}
    assert again["existing"] is True
    assert again["job"]["job_id"] == job_id
    assert again["said"].endswith("; nothing new was started")
    assert said["ended"]["state"] == "done"
    assert said["ended"]["result"] == {"images": 3}
    assert said["ended"]["launched_by"] == "helper"


def read_as_written(said):
    """The job's log, its output folder and one file, and the project's folder."""
    log = data(said["log"])
    assert log["text"].splitlines() == [
        "p1.png: 320 px wide",
        "p2.png: 320 px wide",
        "p3.png: 320 px wide",
    ]
    assert text(said["log"]).endswith("\n" + log["text"])
    files = data(said["files"])
    assert [entry["name"] for entry in files["entries"]] == [
        "p1.png.txt",
        "p2.png.txt",
        "p3.png.txt",
    ]
    assert data(said["file"])["text"] == "p1.png: 320 px wide\n"
    listed = data(said["photos"])
    assert [entry["name"] for entry in listed["entries"]] == [
        "p1.png",
        "p2.png",
        "p3.png",
    ]


def stopped_as_asked(said, wait_id, page_job):
    """A service it launched stopped; the page's job not its to stop."""
    assert said["running"]["state"] == "running"
    stopping = data(said["stop"])
    assert (stopping["job"]["job_id"], stopping["asked"]) == (wait_id, "now")
    assert said["stopped"]["state"] == "stopped"
    assert refused(said["not_ours"]) == (
        f"helper did not launch job {page_job}; an AI program stops only its own jobs"
    )


AS_OBJECT = (
    "settings: give the settings as a JSON object under the names describe_command "
    'gives, such as {"width": 320}'
)
ONE_VALUE = 'formtool total\'s settings are one value: give it as {"value": …}'
NO_OBJECTS = ["folder=/f", '["/f"]', ["/f"], 5, None]
"""Settings that are no object: a text that is no JSON, a text that spells a list,
a list, a number and null."""


@pytest.mark.parametrize("mode", MODES)
def test_settings_are_an_object_a_text_that_spells_one_or_refused_whole(
    store, served, errors, tmp_path, mode
):
    served()
    photos = str(tmp_path / "photos")
    given = {"folder": photos}
    resize = {"command": "imgtool resize", "project": "holiday"}

    async def body(client):
        said = {"listed": await client.list_tools()}
        for form, settings in (("object", given), ("text", json.dumps(given))):
            asked = {**resize, "settings": settings}
            said[f"checked {form}"] = await client.call_tool("check_settings", asked)
            said[f"launched {form}"] = await client.call_tool(
                "launch_job", {**asked, "key": f"by-{form}"}
            )
        for number, settings in enumerate(NO_OBJECTS):
            asked = {**resize, "settings": settings}
            said[f"no check {number}"] = await client.call_tool("check_settings", asked)
            said[f"no launch {number}"] = await client.call_tool(
                "launch_job", {**asked, "key": f"no-{number}"}
            )
        total = {"command": "formtool total", "settings": {"value": [1, 2]}}
        said["total checked"] = await client.call_tool("check_settings", total)
        said["total"] = await client.call_tool("launch_job", {**total, "key": "sum"})
        for name, settings in (("bare", [1, 2]), ("two", {"value": [1], "x": 2})):
            said[name] = await client.call_tool(
                "launch_job",
                {"command": "formtool total", "key": name, "settings": settings},
            )
        said["unknown"] = await client.call_tool(
            "check_settings", {"command": "formtool totals", "settings": {"x": 2}}
        )
        return said

    said = session(store, mode, errors, body)

    declared(said["listed"])
    checked, again = data(said["checked object"]), data(said["checked text"])
    assert again == checked
    assert checked["settings"] == {"folder": photos, "width": 320}
    launched = [data(said[f"launched {form}"]) for form in ("object", "text")]
    assert [found["settings"] for found in launched] == [checked["settings"]] * 2
    for number in range(len(NO_OBJECTS)):
        assert refused(said[f"no check {number}"]) == AS_OBJECT
        assert refused(said[f"no launch {number}"]) == AS_OBJECT
    assert data(said["total checked"])["settings"] == [1, 2]
    job_id = data(said["total"])["job"]["job_id"]
    held = store / "jobs" / job_id / "job.settings.json"
    assert json.loads(held.read_text(encoding="utf-8")) == [1, 2]
    assert (refused(said["bare"]), refused(said["two"])) == (AS_OBJECT, ONE_VALUE)
    assert refused(said["unknown"]).startswith("formtool has no command 'totals'; ")
    assert len(list((store / "jobs").iterdir())) == 3


def declared(listed):
    """The list's schemas: settings declared as an object, no definition anywhere."""
    schemas = {tool.name: tool.input_schema for tool in listed.tools}
    for name in ("check_settings", "launch_job"):
        settings = dict(schemas[name]["properties"]["settings"])
        assert settings.pop("description").startswith("The settings you set, as a JSON")
        assert settings == {
            "type": "object",
            "additionalProperties": True,
            "default": {},
            "title": "Settings",
        }
    assert "$defs" not in json.dumps(schemas)
    assert "$ref" not in json.dumps(schemas)


@pytest.mark.parametrize("mode", MODES)
def test_each_sentence_reads_as_the_ai_reads_it(store, served, errors, mode):
    file = store / "server.json"

    async def body(client):
        said = {"none": await projects(client)}
        server = await anyio.to_thread.run_sync(served)
        said["works"] = await projects(client)
        kept = file.read_text(encoding="utf-8")
        edited = {**json.loads(kept), "host": "login1.cluster.example"}
        file.write_text(json.dumps(edited), encoding="utf-8")
        said["elsewhere"] = await projects(client)
        file.write_text(kept, encoding="utf-8")
        door = server.socket()
        door.unlink()
        await anyio.to_thread.run_sync(until, door.exists)
        door.unlink()
        said["gone"] = await projects(client)
        await anyio.to_thread.run_sync(until, door.exists)
        said["back"] = await projects(client)
        said["location"] = await client.call_tool(
            "launch_job",
            {
                "command": "imgtool resize",
                "key": "k",
                "location_changes": {"cpus": 2},
            },
        )
        removed = await anyio.to_thread.run_sync(
            lambda: subprocess.run(  # noqa: S603 - the console script beside the tests
                [str(SCRIPT), "ai", "remove", "helper", "--store", str(store)],
                capture_output=True,
                text=True,
                check=False,
                timeout=DEADLINE,
            )
        )
        said["removed"] = await projects(client)
        return removed, said

    removed, said = session(store, mode, errors, body)

    assert refused(said["none"]) == NO_SERVER
    assert data(said["works"])["projects"][0]["project"] == "default"
    assert refused(said["elsewhere"]) == (
        "This store's server was started last on login1.cluster.example; this "
        "command reaches it only there, and only while it runs. Tell the person."
    )
    assert refused(said["gone"]) == (
        "The server runs, but its private file is gone. Tell the person."
    )
    assert data(said["back"])["projects"][0]["project"] == "default"
    assert refused(said["location"]) == (
        "location here: an AI program changes only partition, cpus, gpus, mem and "
        "time_minutes, of a slurm or pbs location, for one job; a location's command "
        "lines are the person's"
    )
    assert (removed.returncode, removed.stdout) == (
        0,
        "Removed the AI program helper.\n",
    )
    assert refused(said["removed"]) == (
        "helper is not an AI program this server knows: it was removed or never "
        "added. Tell the person."
    )


@pytest.mark.parametrize("mode", MODES)
def test_one_session_from_before_the_server_through_its_restart(
    store, served, errors, mode
):
    async def body(client):
        said = {"listed": await client.list_tools(), "before": await projects(client)}
        first = await anyio.to_thread.run_sync(served)
        said["started"] = await projects(client)
        said["status"] = await anyio.to_thread.run_sync(first.stop)
        said["down"] = await projects(client)
        await anyio.to_thread.run_sync(served)
        said["again"] = await projects(client)
        return said

    said = session(store, mode, errors, body)

    assert len(said["listed"].tools) == len(TOOLS)
    assert refused(said["before"]) == NO_SERVER
    assert data(said["started"])["projects"][0]["project"] == "default"
    assert said["status"] == 130
    assert refused(said["down"]) == NO_SERVER
    assert data(said["again"])["projects"][0]["project"] == "default"


@pytest.mark.parametrize("mode", MODES)
def test_twenty_calls_side_by_side_are_answered_together(store, served, errors, mode):
    served()

    async def body(client):
        waiting = await client.call_tool(
            "launch_job",
            {"command": "imgtool wait", "key": "w", "settings": {"seconds": 3600}},
        )
        job_id = data(waiting)["job"]["job_id"]
        await follow(client, job_id, {"running", *FINAL})
        answers = []

        async def one():
            answers.append(
                await client.call_tool("get_job", {"job_id": job_id, "wait_seconds": 3})
            )

        began = time.monotonic()
        async with anyio.create_task_group() as group:
            for _ in range(20):
                group.start_soon(one)
        return answers, time.monotonic() - began

    answers, took = session(store, mode, errors, body)

    assert [data(answer)["state"] for answer in answers] == ["running"] * 20
    assert took < 6


def at_address(address, mode, body, sent=None, asked=None):
    """Run ``body(client)`` in a session of the client at an address; its result.

    ``sent`` gathers the method of each request the HTTP client sends, and
    ``asked`` the method of each MCP message it posts. The client asks no
    proxy the environment names, and its logger stays above DEBUG, at which it
    would write the whole address.
    """
    assert logging.getLogger("mcp.client.streamable_http").getEffectiveLevel() > (
        logging.DEBUG
    )

    async def record(request):
        if sent is not None:
            sent.append(request.method)
        if asked is not None and request.content:
            asked.append(json.loads(request.content).get("method"))

    async def main():
        with anyio.fail_after(DEADLINE * 3):
            async with httpx2.AsyncClient(
                trust_env=False,
                timeout=httpx2.Timeout(DEADLINE * 2),
                event_hooks={"request": [record]},
            ) as http:
                server = streamable_http_client(address, http_client=http)
                async with Client(server, mode=mode) as client:
                    return await body(client)

    return anyio.run(main)


@pytest.mark.parametrize("mode", list(AT))
def test_at_an_address_the_list_is_the_tools_with_the_introduction(store, served, mode):
    server = served()
    asked = []

    async def body(client):
        listed = await client.list_tools()
        return client.protocol_version, client.instructions, listed

    version, instructions, listed = at_address(
        server.address(), mode, body, asked=asked
    )

    assert version == AT[mode]
    assert ("initialize" in asked) is (mode == "legacy")
    assert ("server/discover" in asked) is (mode == "auto")
    assert [tool.name for tool in listed.tools] == [tool.name for tool in TOOLS]
    for tool, definition in zip(listed.tools, TOOLS, strict=True):
        assert tool.title == definition.title
        hints = tool.annotations.model_dump(by_alias=True, exclude_none=True)
        assert hints == dict(definition.hints)
        assert tool.input_schema == definition.arguments.model_json_schema()
    if mode == "2026-07-28":
        assert instructions is None
    else:
        assert "installed here (formtool, imgtool) as jobs" in instructions
        assert instructions.endswith(
            "Your launches are listed as launched by helper; you stop only those."
        )


@pytest.mark.parametrize("mode", list(AT))
def test_at_an_address_a_whole_run_describes_checks_launches_follows_reads_and_stops(
    store, served, tmp_path, mode
):
    server = served()
    page_job = server.launch("from-the-page", ["wait"], {"seconds": 3600})
    photos = str(tmp_path / "photos")
    resize = {
        "command": "imgtool resize",
        "project": "holiday",
        "key": "trip-1",
        "settings": {"folder": photos},
    }

    async def body(client):
        said = {
            "described": await client.call_tool(
                "describe_command", {"command": "imgtool resize", "project": "holiday"}
            ),
            "checked": await client.call_tool(
                "check_settings",
                {
                    "command": "imgtool resize",
                    "project": "holiday",
                    "settings": {"folder": photos},
                },
            ),
            "launched": await client.call_tool("launch_job", resize),
            "again": await client.call_tool("launch_job", resize),
        }
        job_id = data(said["launched"])["job"]["job_id"]
        said["ended"] = await follow(client, job_id)
        said["log"] = await client.call_tool("read_job_log", {"job_id": job_id})
        said["files"] = await client.call_tool(
            "list_job_files", {"job_id": job_id, "folder": "output:out"}
        )
        said["file"] = await client.call_tool(
            "read_job_file",
            {"job_id": job_id, "folder": "output:out", "path": "p1.png.txt"},
        )
        said["photos"] = await client.call_tool("list_files", {"path": photos})
        waiting = await client.call_tool(
            "launch_job",
            {
                "command": "imgtool wait",
                "project": "holiday",
                "key": "wait-1",
                "settings": {"seconds": 3600},
            },
        )
        wait_id = data(waiting)["job"]["job_id"]
        said["running"] = await follow(client, wait_id, {"running", *FINAL})
        said["stop"] = await client.call_tool("stop_job", {"job_id": wait_id})
        said["stopped"] = await follow(client, wait_id)
        said["not_ours"] = await client.call_tool("stop_job", {"job_id": page_job})
        return job_id, wait_id, said

    job_id, wait_id, said = at_address(server.address(), mode, body)

    launched_as_described(said, photos, job_id)
    assert len(list((store / "jobs").iterdir())) == 3
    read_as_written(said)
    stopped_as_asked(said, wait_id, page_job)


@pytest.mark.parametrize("mode", list(AT))
def test_an_old_address_after_a_restart_is_refused_with_its_sentence(
    store, served, mode
):
    first = served()
    old = first.address()
    first.stop()
    again = Served(store, first.port)
    sent = []

    async def body(client):
        return await client.list_tools()

    try:
        with pytest.raises(BaseException) as raised:  # noqa: PT011 - a group, read below
            at_address(old, mode, body, sent)
        new = again.address()
    finally:
        again.close()

    found = []
    waiting = [raised.value]
    while waiting:
        each = waiting.pop()
        waiting += getattr(each, "exceptions", [])
        found += [each] if isinstance(each, MCPError) else []
    assert [(error.code, error.message) for error in found] == [(-31000, NOT_VALID)]
    assert new != old
    if mode == "auto":
        assert sent == ["POST", "POST"]


def test_at_an_address_a_wait_given_up_ends_and_the_session_goes_on(store, served):
    server = served()

    async def body(client):
        waiting = await client.call_tool(
            "launch_job",
            {"command": "imgtool wait", "key": "w", "settings": {"seconds": 3600}},
        )
        job_id = data(waiting)["job"]["job_id"]
        await follow(client, job_id, {"running", *FINAL})
        with anyio.move_on_after(1):
            await client.call_tool("get_job", {"job_id": job_id, "wait_seconds": 30})
        began = time.monotonic()
        listed = await client.call_tool("list_jobs", {})
        return data(listed), time.monotonic() - began

    listed, took = at_address(server.address(), "2026-07-28", body)

    assert [row["state"] for row in listed["jobs"]] == ["running"]
    assert took < 2


def posted_at(address, message, *, method="POST"):
    """A request at an address by http.client: its status and body."""
    target = address.removeprefix("http://")
    host, _, path = target.partition("/")
    connection = http.client.HTTPConnection(*host.split(":"), timeout=DEADLINE)
    try:
        connection.request(
            method,
            f"/{path}",
            body=json.dumps(message),
            headers={"content-type": "application/json"},
        )
        answer = connection.getresponse()
        return answer.status, answer.read()
    finally:
        connection.close()


def test_no_key_or_address_is_written_but_in_the_start_up_lines(store):
    programs(Store(store), "other")
    fault = (
        f"from {_names.PACKAGE}.server import ai_calls; "
        "ai_calls.Calls.list_commands = lambda self, arguments, by: (_ for _ in ())"
        ".throw(RuntimeError('a fault of the handler s own')); "
    )
    server = Served(store, free_port(), before=fault)
    try:
        address, other = server.address(), server.address("other")
        key = address.rsplit("/", 1)[1]
        asked = [
            posted_at(address, {"jsonrpc": "2.0", "id": 1, "method": "ping"}),
            posted_at(address, call_of("list_projects", {})),
            posted_at(address, call_of("stop_job", {"job_id": "nope"})),
            posted_at(address, call_of("list_commands", {})),
            posted_at(another(address), call_of("list_projects", {})),
            posted_at(address, {}, method="GET"),
        ]
        ai.remove(Store(store), "other")
        asked.append(posted_at(other, call_of("list_projects", {})))
        server.process.send_signal(signal.SIGINT)
        out, err = server.process.communicate(timeout=DEADLINE)
    finally:
        server.close()

    assert [status for status, _ in asked] == [200, 200, 200, 200, 404, 405, 404]
    assert json.loads(asked[3][1])["error"]["code"] == -32603
    assert "RuntimeError: a fault of the handler s own" in err.decode()
    secrets = [key, other.rsplit("/", 1)[1], "/mcp/"]
    written = [out.decode(), err.decode()]
    for root in (store, private.ROOT):
        written += [
            path.read_bytes().decode(errors="replace")
            for path in root.rglob("*")
            if path.is_file()
        ]
    assert [
        secret for secret in secrets if any(secret in text for text in written)
    ] == []
    assert sum(secret in server.banner for secret in secrets) == 3


def another(address):
    """The address with its key's last character changed: certainly another key."""
    return address[:-1] + ("B" if address.endswith("A") else "A")


def call_of(tool, arguments):
    return {
        "jsonrpc": "2.0",
        "id": 2,
        "method": "tools/call",
        "params": {"name": tool, "arguments": arguments},
    }


LATE = call_of(
    "launch_job", {"command": "imgtool wait", "key": "late", "settings": {"seconds": 1}}
)
"""A launch whose body is sent once the request has waited."""


@contextlib.contextmanager
def held_open(server, message):
    """A request at helper's address, its body held back; a way to send it.

    Its headers ask to be told before the body is sent (``Expect:
    100-continue``): the server's ``100 Continue`` comes once it asks for the
    body, which it does only once the key has passed. Sending the body gives
    the answer's status and body.
    """
    body = json.dumps(message).encode()
    path = server.address().removeprefix(f"http://127.0.0.1:{server.port}")
    with socket.create_connection(("127.0.0.1", server.port), DEADLINE) as held:
        held.sendall(
            f"POST {path} HTTP/1.1\r\nHost: 127.0.0.1:{server.port}\r\n"
            f"Content-Type: application/json\r\nContent-Length: {len(body)}\r\n"
            "Expect: 100-continue\r\n\r\n".encode()
        )
        told = b""
        while not told.endswith(b"\r\n\r\n"):
            read = held.recv(1)
            assert read, f"the headers were answered: {told!r}"
            told += read
        assert told == b"HTTP/1.1 100 Continue\r\n\r\n"

        def send():
            held.sendall(body)
            answer = http.client.HTTPResponse(held)
            answer.begin()
            return answer.status, answer.read()

        yield send


def test_a_request_held_open_across_a_removal_and_an_add_is_refused_at_its_body(
    store, served
):
    server = served()

    with held_open(server, LATE) as send:
        for words in (["remove", "helper"], ["add", "helper"]):
            subprocess.run(  # noqa: S603 - the console script beside the tests
                [str(SCRIPT), "ai", *words, "--store", str(store)],
                capture_output=True,
                check=True,
                timeout=DEADLINE,
            )
        status, body = send()

    assert (status, json.loads(body)) == (
        404,
        {"jsonrpc": "2.0", "id": None, "error": {"code": -31000, "message": NOT_VALID}},
    )
    assert list((store / "jobs").iterdir()) == []


def test_a_request_held_open_across_a_change_of_the_limits_is_carried_out(
    store, served
):
    server = served()

    with held_open(server, LATE) as send:
        ai.limit(Store(store), "helper", per_minute=1, at_once=1)
        status, body = send()

    assert (status, json.loads(body)["result"]["isError"]) == (200, False)
    assert len(list((store / "jobs").iterdir())) == 1


def test_no_module_of_the_package_imports_mcp():
    package = Path(typantic.__file__).parent
    files = sorted(package.rglob("*.py"))
    found = []
    for file in files:
        for node in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                names = [node.module or ""]
            else:
                continue
            found += [
                f"{file.relative_to(package)}: {name}"
                for name in names
                if name.split(".")[0] in {"mcp", "mcp_types"}
            ]

    assert package / "server" / "mcp_line.py" in files
    assert len(files) > 30
    assert found == []
