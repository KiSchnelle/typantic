"""serve: the folders, the lock, the port, the private file, the stop."""

import contextlib
import errno
import fcntl
import getpass
import http.client
import json
import os
import select
import signal
import socket
import stat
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
    LEFT,
    NAMELESS,
    OPENED,
    REPLACEABLE,
    closed,
    fresh_id,
    gone,
    nameless,
    programs,
    refuse_sockets,
    replaceable,
    taken_away,
)
from starlette.testclient import TestClient

from typantic import _names
from typantic.app import registry
from typantic.console import invoke
from typantic.server import Serve, app, private
from typantic.server import http as routes
from typantic.server import serve as serving
from typantic.server.http import EXPIRED
from typantic.server.page import NOT_BUILT, PAGE, SLOT
from typantic.server.serve import banner, serve
from typantic.server.store import Store
from typantic.server.tools import Tool

TOKEN = "vQ3kT9xLr2mWb7nY0sPq4Hc8"
HOST = "login1.cluster.example"
DEADLINE = 30.0
ROW = {"words": ["resize"], "help": "", "marks": [], "description": {}}
BROKEN = {"words": ["strict"], "help": "", "marks": [], "error": "ModelError: no"}
LAST_LINES = (
    "  The address lets anyone who has it act as you; keep it private.\n"
    "  The address is valid until this server stops.\n"
)
SEVERAL = (
    "  These addresses let anyone who has one act as you or as that AI program; "
    "keep them private.\n"
    "  They are valid until this server stops.\n"
)
ENDED = b"valid until this server stops.\n"
"""How the banner's last line ends, whichever addresses it prints."""
HELPER_KEY = "Hq3vR8mWbT2nYx0sPq4Lc7Ja"
OTHER_KEY = "p0WdK5zNe9gUi3oLh6Vb1Ms_"


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def tool(name, version="1.2", commands=1, error=None, distribution=None):
    rows = () if error else (ROW,) * commands
    return Tool(name, distribution or name, f"/v/bin/{name}", version, error, rows)


@pytest.fixture(autouse=True)
def locks(monkeypatch):
    """The descriptors that lock a store in this process, closed after the test.

    A start never closes its own: the lock lasts as long as its process.
    """
    taken = []
    lock = serving._lock

    def recorded(file):
        taken.append(lock(file))
        return taken[-1]

    monkeypatch.setattr(serving, "_lock", recorded)
    yield taken
    for descriptor in taken:
        os.close(descriptor)


def until(condition):
    deadline = time.monotonic() + DEADLINE
    while not condition():
        assert time.monotonic() < deadline, "the condition did not come to hold"
        time.sleep(0.01)


@pytest.fixture
def served(monkeypatch):
    """The servers stood in for: what serve hands uvicorn, and a call as they serve.

    The page's server serves in the thread serve gives it; ``seen["instance"]``
    is it, whose ``should_exit`` serve sets once it has stopped the jobs. A
    server of the private file (its config has ``lifespan="off"``) joins
    ``seen["private"]``, runs ``seen["privately"]`` in its thread, then waits
    there until it is told to exit and closes its socket, as uvicorn does.
    """
    seen = {"during": lambda seen: None, "private": [], "privately": lambda one: None}

    def config(application, **keywords):
        if keywords.get("lifespan") == "off":
            return {"application": application, **keywords}
        seen["application"] = application
        seen["config"] = keywords
        return keywords

    class Server:
        def __init__(self, config):
            self.config = config
            self.should_exit = False
            if config.get("lifespan") == "off":
                seen["private"].append(self)
            else:
                seen["server"] = config
                seen["instance"] = self

        def run(self, sockets):
            if self in seen["private"]:
                self.sockets = sockets
                self.thread = threading.current_thread().name
                seen["privately"](self)
                until(lambda: self.should_exit)
                for listening in sockets:
                    listening.close()
                return
            seen["sockets"] = sockets
            seen["address"] = sockets[0].getsockname()
            seen["thread"] = threading.current_thread().name
            seen["during"](seen)

    monkeypatch.setattr(uvicorn, "Config", config)
    monkeypatch.setattr(uvicorn, "Server", Server)
    monkeypatch.setattr(serving, "host_name", lambda: HOST)
    monkeypatch.setattr(getpass, "getuser", lambda: "ana")
    return seen


def refusal(capsys, settings):
    with pytest.raises(SystemExit) as exited:
        serve(settings)
    printed = capsys.readouterr()
    assert (exited.value.code, printed.out) == (1, "")
    return printed.err


def locked(file):
    """Whether another descriptor holds the lock on a file."""
    with file.open("rb") as other:
        try:
            fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        fcntl.flock(other, fcntl.LOCK_UN)
        return False


def test_the_server_is_an_app_whose_commands_are_serve_the_ai_group_and_mcp():
    alone = invoke(registry(app), [])
    helped = invoke(registry(app), ["serve", "--help"])
    refused = invoke(registry(app), ["serve", "--port", "65536"])

    assert alone.exit_code == 2
    assert [command.words for command in registry(app).commands] == [
        ("serve",),
        ("ai", "add"),
        ("ai", "list"),
        ("ai", "remove"),
        ("mcp",),
    ]
    assert "\n  serve " in alone.stderr
    assert "\n  ai " in alone.stderr
    assert "Serve the installed tools and their jobs." in alone.stderr
    assert helped.exit_code == 0
    assert "--store" in helped.stdout
    assert f"~/{_names.STORE}" in helped.stdout
    assert "--port" in helped.stdout
    assert refused.exit_code == 2


def test_the_server_s_command_line_loads_neither_starlette_nor_uvicorn():
    code = (
        "import sys\n"
        f"import {_names.PACKAGE}.server.serve\n"
        f"from {_names.PACKAGE}.server import app\n"
        "try:\n"
        "    app.main(['serve', '--help'])\n"
        "finally:\n"
        "    print(sorted(n for n in sys.modules if n.startswith(('starlette', "
        "'uvicorn'))))\n"
    )

    done = subprocess.run(  # noqa: S603 - the interpreter running these tests
        [sys.executable, "-I", "-c", code],
        capture_output=True,
        check=False,
        text=True,
    )

    assert done.returncode == 0, done.stderr
    assert "--store" in done.stdout
    assert done.stdout.splitlines()[-1] == "[]"


def test_a_start_locks_the_store_records_itself_prints_the_banner_and_serves(
    tmp_path, served, capsys
):
    store = tmp_path / "home" / "ana" / ".store"
    file = store / "server.json"
    port = free_port()

    def during(seen):
        printed = capsys.readouterr().out
        token = printed.split("token=")[1].split()[0]
        client = TestClient(seen["application"], base_url="http://127.0.0.1:8800")
        seen["locked"] = locked(file)
        seen["printed"] = printed
        seen["token"] = token
        seen["login"] = client.get(
            "/login", params={"token": token}, follow_redirects=False
        )
        seen["tools"] = client.get("/api/tools")
        seen["page"] = client.get("/", headers={"cookie": "x=1"})
        seen["old"] = client.get("/api/tools", headers={"cookie": "x=1"})
        seen["file"] = door.lstat()

    served["during"] = during
    door = private.path(HOST, store)

    serve(Serve(store=store, port=port))

    token = served["token"]
    assert len(token) == 24
    assert served["printed"] == (
        f"{_names.SCRIPT} serves {store} on {HOST}\n"
        "  Tools: formtool 0.1 (13 commands), imgtool 1.2 (4 commands)\n"
        "  Jobs: 0; 0 running, 0 queued\n"
        f"  Open: http://127.0.0.1:{port}/login?token={token}\n"
        "  From another machine, first: ssh -N -o ExitOnForwardFailure=yes "
        "-o ServerAliveInterval=30 "
        f"-L {port}:127.0.0.1:{port} ana@{HOST}\n"
        f"{LAST_LINES}"
    )
    assert json.loads(file.read_text(encoding="utf-8")) == {
        "format": 1,
        "port": port,
        "host": HOST,
        "pid": os.getpid(),
        "socket": str(door),
    }
    assert served["locked"] is True
    assert served["login"].status_code == 303
    assert [found["name"] for found in served["tools"].json()["tools"]] == [
        "formtool",
        "imgtool",
    ]
    page = served["page"]
    if (PAGE / "index.html").is_file():
        assert (page.status_code, f'"machine": "{HOST}"' in page.text) == (200, True)
    else:
        assert (page.status_code, page.text) == (404, NOT_BUILT)
    assert served["old"].json() == {"error": EXPIRED}
    assert served["config"] == {
        "log_level": "warning",
        "access_log": False,
        "timeout_graceful_shutdown": 2,
    }
    [listening] = served["sockets"]
    assert served["address"] == ("127.0.0.1", port)
    assert served["thread"] == "server"
    assert served["instance"].should_exit is True
    assert listening.fileno() == -1
    assert locked(file)
    [privately] = served["private"]
    assert stat.S_ISSOCK(served["file"].st_mode)
    assert stat.S_IMODE(served["file"].st_mode) == 0o600
    assert stat.S_IMODE(door.parent.lstat().st_mode) == 0o700
    assert {**privately.config, "application": None} == {
        "application": None,
        "lifespan": "off",
        "log_level": "warning",
        "access_log": False,
        "timeout_graceful_shutdown": 2,
    }
    assert privately.config["application"] is not served["application"]
    assert privately.thread == "private"
    assert privately.should_exit is True
    [bound] = privately.sockets
    assert bound.fileno() == -1
    assert not door.exists()


@pytest.mark.parametrize("raised", NAMELESS, ids=["3.13 and newer", "3.12"])
def test_an_account_without_a_name_is_served_and_its_tunnel_line_says_user(
    tmp_path, capsys, served, monkeypatch, raised
):
    nameless(monkeypatch, raised)
    port = free_port()

    serve(Serve(store=tmp_path / "store", port=port))

    printed = capsys.readouterr()
    assert printed.err == ""
    assert printed.out.splitlines()[-3] == (
        "  From another machine, first: ssh -N -o ExitOnForwardFailure=yes "
        f"-o ServerAliveInterval=30 -L {port}:127.0.0.1:{port} USER@{HOST}"
    )
    assert printed.out.endswith(LAST_LINES)
    assert "thread" in served


def test_the_store_and_its_missing_parents_are_made_0700(tmp_path, served):
    store = tmp_path / "home" / "ana" / ".store"

    serve(Serve(store=store, port=free_port()))

    made = [
        tmp_path / "home",
        tmp_path / "home" / "ana",
        store,
        store / "projects",
        store / "jobs",
    ]
    assert [stat.S_IMODE(folder.stat().st_mode) for folder in made] == [0o700] * 5
    assert stat.S_IMODE((store / "server.json").stat().st_mode) == 0o600


def test_the_store_is_expanded_made_absolute_and_normalised_but_not_resolved(
    tmp_path, served, capsys, monkeypatch
):
    (tmp_path / "real").mkdir()
    (tmp_path / "link").symlink_to(tmp_path / "real")
    monkeypatch.setenv("HOME", str(tmp_path / "link"))
    monkeypatch.chdir(tmp_path)

    serve(Serve(store=Path("~/a/../.store"), port=free_port()))
    serve(Serve(store=Path("relative/./.store"), port=free_port()))

    printed = capsys.readouterr().out.splitlines()
    assert printed[0].endswith(f" serves {tmp_path / 'link' / '.store'} on {HOST}")
    assert f" serves {tmp_path / 'relative' / '.store'} on " in "\n".join(printed)
    assert (tmp_path / "real" / ".store" / "jobs").is_dir()


def test_a_store_another_start_makes_meanwhile_is_taken_as_made(
    tmp_path, served, monkeypatch
):
    store = Store(tmp_path / "store")
    real = Path.mkdir
    meanwhile = []

    def mkdir(path, *arguments, **keywords):
        if path in {store.root, store.projects, store.jobs} - set(meanwhile):
            meanwhile.append(path)
            real(path, mode=0o700)
        real(path, *arguments, **keywords)

    with monkeypatch.context() as patched:
        patched.setattr(Path, "mkdir", mkdir)
        serve(Serve(store=store.root, port=free_port()))

    assert meanwhile == [store.root, store.projects, store.jobs]
    assert "thread" in served
    assert all(stat.S_IMODE(folder.stat().st_mode) == 0o700 for folder in meanwhile)


@pytest.mark.parametrize("why", OPENED)
def test_a_store_another_account_makes_after_the_check_is_refused_and_left_empty(  # noqa: PLR0917
    tmp_path, capsys, private_root, monkeypatch, served, why
):
    # The store is not there at the first check; the folder another account
    # makes at its name stands there once the start's own make finds it.
    store = tmp_path / "store"
    real = Path.mkdir
    said = []

    def mkdir(path, *arguments, **keywords):
        if path == store and not said:
            real(path, mode=0o700)
            said.append(replaceable(monkeypatch, path, why))
        real(path, *arguments, **keywords)

    with monkeypatch.context() as patched:
        patched.setattr(Path, "mkdir", mkdir)
        printed = refusal(capsys, Serve(store=store, port=free_port()))

    assert printed == f"error: {said[0]}\n"
    assert list(store.iterdir()) == []
    assert list(private_root.iterdir()) == []
    assert "thread" not in served


@pytest.mark.parametrize("left", LEFT)
def test_a_store_gone_once_made_is_refused_and_nothing_is_made_at_its_name(  # noqa: PLR0917
    tmp_path, capsys, private_root, monkeypatch, served, left
):
    # The folder the start makes at the store's name is removed at that
    # moment, and something else, or nothing, stands there in its place.
    store = tmp_path / "store"
    real = Path.mkdir

    def mkdir(path, *arguments, **keywords):
        real(path, *arguments, **keywords)
        if path == store:
            taken_away(path, left)

    with monkeypatch.context() as patched:
        patched.setattr(Path, "mkdir", mkdir)
        printed = refusal(capsys, Serve(store=store, port=free_port()))

    assert printed == f"error: {gone(store)}\n"
    assert sorted(path.name for path in tmp_path.iterdir()) == (
        [] if left == "nothing" else ["store"]
    )
    assert left != "a file" or store.read_bytes() == b""
    assert not store.with_name("store-gone").exists()
    assert list(private_root.iterdir()) == []
    assert "thread" not in served


def test_a_folder_that_cannot_be_made_is_named(tmp_path, capsys):
    (tmp_path / "file").write_text("", encoding="utf-8")

    printed = refusal(capsys, Serve(store=tmp_path / "file" / "store"))

    assert printed == f"error: {tmp_path / 'file'} cannot be made: File exists\n"


def seen(folder):
    """What a folder holds, by path: each one's mode, and each file's bytes."""
    return {
        path: (path.lstat().st_mode, path.read_bytes() if path.is_file() else None)
        for path in sorted([folder, *folder.rglob("*")])
    }


@pytest.mark.parametrize("why", REPLACEABLE)
def test_a_store_another_account_can_replace_is_refused_and_nothing_is_written(  # noqa: PLR0917
    tmp_path, capsys, private_root, monkeypatch, served, why
):
    store = tmp_path / "store"
    (store / "projects").mkdir(parents=True, mode=0o700)
    (store / "ai.json").write_text("{}", encoding="utf-8")
    said = replaceable(monkeypatch, store, why)
    before = seen(store)

    printed = refusal(capsys, Serve(store=store, port=free_port()))

    assert printed == f"error: {said}\n"
    assert seen(store) == before
    assert list(private_root.iterdir()) == []
    assert "thread" not in served


@pytest.mark.parametrize("kept", CLOSED)
def test_a_store_closed_to_other_accounts_writes_is_served(
    tmp_path, served, monkeypatch, kept
):
    store = tmp_path / "store"
    store.mkdir(mode=0o700)
    closed(monkeypatch, store, kept)

    serve(Serve(store=store, port=free_port()))

    assert "thread" in served
    assert (store / "jobs").is_dir()
    assert stat.S_IMODE(store.stat().st_mode) == kept


def test_a_store_reached_through_a_link_is_served_by_the_link_s_path(
    tmp_path, served, capsys
):
    real = tmp_path / "real"
    real.mkdir(mode=0o700)
    linked = tmp_path / "linked"
    linked.symlink_to(real)

    serve(Serve(store=linked, port=free_port()))

    first = capsys.readouterr().out.splitlines()[0]
    assert first.endswith(f" serves {linked} on {HOST}")
    assert (real / "server.json").is_file()
    assert linked.is_symlink()


@pytest.mark.parametrize("points", ["a file", "nothing"])
def test_a_link_at_server_json_is_replaced_and_what_it_points_to_is_left(
    tmp_path, served, points
):
    store = tmp_path / "store"
    store.mkdir(mode=0o700)
    kept = tmp_path / "kept.txt"
    if points == "a file":
        kept.write_text("a file of the person's own\n", encoding="utf-8")
    file = store / "server.json"
    file.symlink_to(kept)
    port = free_port()

    serve(Serve(store=store, port=port))

    if points == "a file":
        assert kept.read_text(encoding="utf-8") == "a file of the person's own\n"
    else:
        assert not kept.exists()
    assert not file.is_symlink()
    assert stat.S_IMODE(file.lstat().st_mode) == 0o600
    assert json.loads(file.read_text(encoding="utf-8"))["port"] == port


def test_a_second_start_on_a_served_store_names_the_server(
    tmp_path, capsys, private_root
):
    store = tmp_path / "store"
    (store / "jobs").mkdir(parents=True)
    (store / "projects").mkdir()
    file = store / "server.json"
    file.write_text(
        '{"format": 1, "port": 61000, "host": "login1.cluster.example", '
        '"pid": 41207}\n',
        encoding="utf-8",
    )

    with file.open("rb") as first:
        fcntl.flock(first, fcntl.LOCK_EX | fcntl.LOCK_NB)
        printed = refusal(capsys, Serve(store=store, port=free_port()))

    assert printed == (
        f"error: {store} is already served by pid 41207 on login1.cluster.example "
        "at http://127.0.0.1:61000\n"
    )
    assert "41207" in file.read_text(encoding="utf-8")
    assert list(private_root.iterdir()) == []


@pytest.mark.parametrize(
    "text",
    [
        "",
        "not json",
        '{"format": 2, "port": 61000, "host": "h", "pid": 1}',
        '{"format": 1, "port": 0, "host": "h", "pid": 1}',
        '{"format": 1, "port": "61000", "host": "h", "pid": 1}',
        '{"format": 1, "port": 61000, "pid": 1}',
    ],
)
def test_a_served_store_whose_server_json_cannot_be_read_says_so(
    tmp_path, capsys, text
):
    store = tmp_path / "store"
    store.mkdir()
    file = store / "server.json"
    file.write_text(text, encoding="utf-8")

    with file.open("rb") as first:
        fcntl.flock(first, fcntl.LOCK_EX | fcntl.LOCK_NB)
        printed = refusal(capsys, Serve(store=store, port=free_port()))

    assert printed == (
        f"error: {store} is already served (its server.json cannot be read)\n"
    )


def test_a_server_json_that_cannot_be_opened_is_named(tmp_path, capsys):
    store = tmp_path / "store"
    (store / "server.json").mkdir(parents=True)

    printed = refusal(capsys, Serve(store=store, port=free_port()))

    assert (
        printed == f"error: {store / 'server.json'} cannot be opened: Is a directory\n"
    )


def test_a_server_json_that_cannot_be_locked_is_named(tmp_path, capsys, monkeypatch):
    def flock(descriptor, operation):
        raise OSError(errno.ENOLCK, os.strerror(errno.ENOLCK))

    monkeypatch.setattr(fcntl, "flock", flock)

    printed = refusal(capsys, Serve(store=tmp_path, port=free_port()))

    assert printed == (
        f"error: {tmp_path / 'server.json'} cannot be locked: No locks available\n"
    )


def test_a_server_json_that_cannot_be_written_is_named(
    tmp_path, capsys, monkeypatch, served
):
    def pwrite(descriptor, data, offset):
        raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))

    monkeypatch.setattr(os, "pwrite", pwrite)

    printed = refusal(capsys, Serve(store=tmp_path, port=free_port()))

    assert printed == (
        f"error: {tmp_path / 'server.json'} cannot be written: No space left on "
        "device\n"
    )
    assert "sockets" not in served
    assert served["private"] == []
    assert list(private.folder().iterdir()) == []


def test_server_json_is_rewritten_in_place_and_keeps_its_port(tmp_path, served):
    file = tmp_path / "server.json"
    port = free_port()
    file.write_text(
        json.dumps({"format": 1, "port": port, "host": "h", "pid": 1, "x": "y" * 99}),
        encoding="utf-8",
    )
    before = file.stat().st_ino

    serve(Serve(store=tmp_path))

    assert served["address"] == ("127.0.0.1", port)
    assert file.stat().st_ino == before
    assert file.read_text(encoding="utf-8") == (
        f'{{"format": 1, "port": {port}, "host": "{HOST}", "pid": {os.getpid()}, '
        f'"socket": "{private.path(HOST, tmp_path)}"}}\n'
    )


def test_a_port_asked_for_that_is_taken_is_refused(tmp_path, capsys):
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        port = taken.getsockname()[1]

        printed = refusal(capsys, Serve(store=tmp_path, port=port))

    assert printed == (
        f"error: port {port} on 127.0.0.1 is taken: Address already in use\n"
    )
    assert locked(tmp_path / "server.json")


def test_a_port_is_bound_on_127_0_0_1_reusable_and_listening():
    port = free_port()

    with serving._bound(port) as listening:
        assert listening.getsockname() == ("127.0.0.1", port)
        assert listening.getsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR)
        assert listening.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN)


@pytest.fixture
def binding(monkeypatch):
    """Ports stood in for: the ones tried, in order, and the ones that bind."""
    tried = []
    free = set()

    def bound(port):
        tried.append(port)
        if port not in free:
            raise OSError(errno.EADDRINUSE, os.strerror(errno.EADDRINUSE))
        return f"socket {port}"

    monkeypatch.setattr(serving, "_bound", bound)
    return tried, free


def test_without_a_port_the_kept_one_is_tried_then_the_users_stretch(
    binding, monkeypatch
):
    tried, free = binding
    free.update({61009, 9100})
    monkeypatch.setattr(serving.os, "getuid", lambda: 4536 * 3 + 7)

    assert serving._listen(None, 9100) == "socket 9100"
    assert serving._listen(None, 9101) == "socket 61009"
    assert serving._listen(None, None) == "socket 61009"
    assert tried == [9100, 9101, 61007, 61008, 61009, 61007, 61008, 61009]


def test_the_stretch_starts_at_the_users_id_and_wraps_around_once():
    assert serving._stretch(0) == list(range(61000, 65536))
    assert serving._stretch(1000) == [*range(62000, 65536), *range(61000, 62000)]
    assert serving._stretch(4535) == [65535, *range(61000, 65535)]
    assert serving._stretch(4536 + 1000) == serving._stretch(1000)


def test_a_kept_port_in_the_stretch_is_tried_once(binding, monkeypatch):
    tried, _ = binding
    monkeypatch.setattr(serving.os, "getuid", lambda: 1000)

    with pytest.raises(serving._Refused) as refused:
        serving._listen(None, 61500)

    assert tried == [
        61500,
        *range(62000, 65536),
        *range(61000, 61500),
        *range(61501, 62000),
    ]
    assert str(refused.value) == (
        "no port from 61000 to 65535 is free on 127.0.0.1; give one with --port"
    )


def test_a_port_asked_for_is_the_only_one_tried(binding):
    tried, free = binding
    free.add(61000)

    with pytest.raises(serving._Refused) as refused:
        serving._listen(9000, 61000)

    assert tried == [9000]
    assert str(refused.value) == (
        "port 9000 on 127.0.0.1 is taken: Address already in use"
    )


def everything(**names):
    """Banner arguments, with the store, host, port, token and user of the examples."""
    return {
        "store": Path("/home/ana/.store"),
        "host": HOST,
        "not_jobs": (),
        "copies": (),
        "states": [],
        "port": 61000,
        "token": TOKEN,
        "user": "ana",
        **names,
    }


def test_the_banner_lists_the_tools_and_names_those_not_described():
    torch = "describe ended with status 1: ModuleNotFoundError: No module named 'torch'"
    twice = "twin is registered by two distributions: a, b"
    tools = [
        tool("imgtool"),
        tool("nameless", version=None, commands=2),
        tool("tiletool", version=None, error=torch),
        tool("twin", version=None, error=twice, distribution="a"),
        tool("twin", version=None, error=twice, distribution="b"),
        tool("untagged", version="", commands=0),
        tool("vidtool", version="0.4.0", commands=3),
        Tool("oddtool", "oddtool", "/v/bin/oddtool", "0.1", None, (ROW, BROKEN)),
        Tool("oddest", "oddest", "/v/bin/oddest", "0.2", None, (BROKEN, BROKEN)),
    ]

    printed = banner(tools=tools, **everything())

    assert printed == (
        f"{_names.SCRIPT} serves /home/ana/.store on {HOST}\n"
        "  Tools: imgtool 1.2 (1 command), nameless (no version) (2 commands), "
        "untagged (no version) (0 commands), vidtool 0.4.0 (3 commands), "
        "oddtool 0.1 (1 command; 1 cannot be used), "
        "oddest 0.2 (0 commands; 2 cannot be used)\n"
        f"  Not described: tiletool: {torch}\n"
        f"  Not described: twin: {twice}\n"
        "  Jobs: 0; 0 running, 0 queued\n"
        f"  Open: http://127.0.0.1:61000/login?token={TOKEN}\n"
        "  From another machine, first: ssh -N -o ExitOnForwardFailure=yes "
        "-o ServerAliveInterval=30 "
        f"-L 61000:127.0.0.1:61000 ana@{HOST}\n"
        f"{LAST_LINES}"
    )


def test_the_banner_says_after_the_tools_why_a_brand_is_not_used():
    torch = "describe ended with status 1: ModuleNotFoundError: No module named 'torch'"
    brands = [
        "Brand acme not used: no package is named acme",
        "Brand zeta not used: brand beta comes first by name",
    ]
    tools = [tool("imgtool"), tool("tiletool", version=None, error=torch)]

    printed = banner(tools=tools, brands=brands, **everything())

    assert printed.splitlines()[1:5] == [
        "  Tools: imgtool 1.2 (1 command)",
        f"  Not described: tiletool: {torch}",
        "  Brand acme not used: no package is named acme",
        "  Brand zeta not used: brand beta comes first by name",
    ]


def test_a_start_with_a_broken_and_a_good_brand_says_why_and_shows_the_good_one(
    tmp_path, served, capsys, monkeypatch
):
    brands = tmp_path / "brands"
    for name, document in [
        ("acme", {"name": "Acme", "accent": "blue"}),
        ("zeta", {"name": "Zeta"}),
    ]:
        (brands / name).mkdir(parents=True)
        (brands / name / "__init__.py").write_text("", encoding="utf-8")
        (brands / name / "brand.json").write_text(json.dumps(document), "utf-8")
    monkeypatch.syspath_prepend(str(brands))
    registered = [
        metadata.EntryPoint(name=name, value=name, group=_names.BRAND_GROUP)
        for name in ("zeta", "acme")
    ]
    installed = metadata.entry_points

    def entries(*, group):
        return registered if group == _names.BRAND_GROUP else installed(group=group)

    monkeypatch.setattr(metadata, "entry_points", entries)
    page = tmp_path / "page"
    page.mkdir()
    (page / "index.html").write_text(f"<head>{SLOT}</head>", encoding="utf-8")
    made = routes.application

    def application(*args, **keywords):
        return made(*args, **keywords, page=page)

    monkeypatch.setattr(routes, "application", application)

    def during(seen):
        seen["printed"] = capsys.readouterr().out
        seen["page"] = (
            TestClient(seen["application"], base_url="http://127.0.0.1:8800")
            .get("/")
            .text
        )

    served["during"] = during

    serve(Serve(store=tmp_path / "store", port=free_port()))

    accent = "accent: String should match pattern '^#[0-9a-fA-F]{6}$'"
    assert served["printed"].splitlines()[2] == (
        f"  Brand acme not used: brand.json: {accent}"
    )
    assert f"<title>Zeta · {HOST}</title>" in served["page"]
    assert '"brand": {"name": "Zeta", "accent": null}' in served["page"]


def test_the_banner_says_after_the_jobs_why_ai_programs_cannot_reach_the_server():
    reason = "/tmp/X-1001 belongs to bob"

    printed = banner(tools=[tool("imgtool")], **everything(unreachable=reason))

    assert printed.splitlines()[2:5] == [
        "  Jobs: 0; 0 running, 0 queued",
        "  AI programs reach this server only by address: /tmp/X-1001 belongs to bob",
        f"  Open: http://127.0.0.1:61000/login?token={TOKEN}",
    ]


def test_the_banner_prints_each_ai_program_s_address_after_the_jobs():
    addresses = [("helper", HELPER_KEY), ("other", OTHER_KEY)]

    printed = banner(tools=[tool("imgtool")], **everything(addresses=addresses))

    assert printed == (
        f"{_names.SCRIPT} serves /home/ana/.store on {HOST}\n"
        "  Tools: imgtool 1.2 (1 command)\n"
        "  Jobs: 0; 0 running, 0 queued\n"
        f"  AI program helper: http://127.0.0.1:61000/mcp/helper/{HELPER_KEY}\n"
        f"  AI program other: http://127.0.0.1:61000/mcp/other/{OTHER_KEY}\n"
        f"  Open: http://127.0.0.1:61000/login?token={TOKEN}\n"
        "  From another machine, first: ssh -N -o ExitOnForwardFailure=yes "
        "-o ServerAliveInterval=30 "
        f"-L 61000:127.0.0.1:61000 ana@{HOST}\n"
        f"{SEVERAL}"
    )


@pytest.mark.parametrize("unread", [None, "no JSON document"])
def test_the_banner_prints_no_address_where_none_is_added_or_ai_json_is_not_read(
    unread,
):
    printed = banner(tools=[tool("imgtool")], **everything(unread=unread))

    assert printed.splitlines()[-5:-3] == [
        "  Jobs: 0; 0 running, 0 queued",
        f"  Open: http://127.0.0.1:61000/login?token={TOKEN}",
    ]
    assert printed.endswith(LAST_LINES)
    assert "/mcp/" not in printed


def test_the_banner_prints_the_addresses_before_the_private_folder_s_line():
    reason = "/tmp/X-1001 belongs to bob"

    printed = banner(
        tools=[tool("imgtool")],
        **everything(addresses=[("helper", HELPER_KEY)], unreachable=reason),
    )

    assert printed.splitlines()[2:6] == [
        "  Jobs: 0; 0 running, 0 queued",
        f"  AI program helper: http://127.0.0.1:61000/mcp/helper/{HELPER_KEY}",
        "  AI programs reach this server only by address: /tmp/X-1001 belongs to bob",
        f"  Open: http://127.0.0.1:61000/login?token={TOKEN}",
    ]
    assert printed.endswith(SEVERAL)


def test_a_start_prints_the_address_of_each_ai_program_ai_json_holds_by_name(
    tmp_path, served, capsys
):
    store = tmp_path / "store"
    programs(Store(store), "helper", "other")
    file = store / "ai.json"
    held = json.loads(file.read_text(encoding="utf-8"))
    held["programs"] = dict(reversed(held["programs"].items()))
    file.write_text(json.dumps(held), encoding="utf-8")

    def during(seen):
        printed = capsys.readouterr().out
        token = printed.split("token=")[1].split()[0]
        client = TestClient(seen["application"], base_url="http://127.0.0.1:8800")
        client.get("/login", params={"token": token})
        seen["printed"] = printed
        seen["listed"] = client.get("/api/ai").json()["programs"]

    served["during"] = during

    serve(Serve(store=store, port=free_port()))

    assert list(json.loads(file.read_text(encoding="utf-8"))["programs"]) == [
        "other",
        "helper",
    ]
    port = served["address"][1]
    keys = {program["name"]: program["key"] for program in served["listed"]}
    assert served["printed"].splitlines()[2:5] == [
        "  Jobs: 0; 0 running, 0 queued",
        f"  AI program helper: http://127.0.0.1:{port}/mcp/helper/{keys['helper']}",
        f"  AI program other: http://127.0.0.1:{port}/mcp/other/{keys['other']}",
    ]
    assert [len(key) for key in keys.values()] == [24, 24]
    assert served["printed"].endswith(SEVERAL)


def test_a_start_whose_ai_json_holds_an_entry_without_its_tag_says_why_it_is_not_read(
    tmp_path, served, capsys
):
    store = tmp_path / "store"
    store.mkdir()
    (store / "ai.json").write_text(
        '{"format": 1, "programs": {"helper": {"per_minute": 6, "at_once": 4, '
        '"added": "2026-11-22"}}}',
        encoding="utf-8",
    )

    def during(seen):
        seen["printed"] = capsys.readouterr().out

    served["during"] = during

    serve(Serve(store=store, port=free_port()))

    assert served["printed"].splitlines()[2:4] == [
        (
            f"  Not read: {store}/ai.json: programs.helper.tag: Field required; no "
            "AI program is known until it is repaired"
        ),
        "  Jobs: 0; 0 running, 0 queued",
    ]


def test_a_start_whose_private_folder_is_open_says_so_and_serves_the_page(
    tmp_path, served, capsys
):
    store = tmp_path / "store"
    folder = private.folder()
    folder.mkdir(mode=0o700)
    folder.chmod(0o755)
    (folder / "kept").write_text("", encoding="utf-8")

    def during(seen):
        printed = capsys.readouterr().out
        token = printed.split("token=")[1].split()[0]
        client = TestClient(seen["application"], base_url="http://127.0.0.1:8800")
        client.get("/login", params={"token": token})
        seen["printed"] = printed
        seen["tools"] = client.get("/api/tools")

    served["during"] = during

    serve(Serve(store=store, port=free_port()))

    assert served["printed"].splitlines()[2:4] == [
        "  Jobs: 0; 0 running, 0 queued",
        (
            f"  AI programs reach this server only by address: {folder} is open to "
            "other accounts (mode 0755)"
        ),
    ]
    assert served["tools"].status_code == 200
    assert served["private"] == []
    served_json = json.loads((store / "server.json").read_text(encoding="utf-8"))
    assert served_json["socket"] == str(private.path(HOST, store))
    assert stat.S_IMODE(folder.lstat().st_mode) == 0o755
    assert [entry.name for entry in folder.iterdir()] == ["kept"]


def test_a_start_whose_socket_the_system_refuses_says_so_and_serves_the_page(
    tmp_path, served, capsys, monkeypatch
):
    store = tmp_path / "store"
    refuse_sockets(monkeypatch, errno.EMFILE)

    def during(seen):
        printed = capsys.readouterr().out
        token = printed.split("token=")[1].split()[0]
        client = TestClient(seen["application"], base_url="http://127.0.0.1:8800")
        client.get("/login", params={"token": token})
        seen["printed"] = printed
        seen["tools"] = client.get("/api/tools")

    served["during"] = during

    serve(Serve(store=store, port=free_port()))

    door = private.path(HOST, store)
    assert served["printed"].splitlines()[2:4] == [
        "  Jobs: 0; 0 running, 0 queued",
        (
            f"  AI programs reach this server only by address: {door} cannot be "
            "made: Too many open files"
        ),
    ]
    assert served["tools"].status_code == 200
    assert served["private"] == []


@pytest.mark.parametrize("refused", ["private", "keeper"])
def test_a_thread_that_cannot_start_stops_the_page_s_server_and_ends_the_start(
    tmp_path, served, monkeypatch, refused
):
    store = tmp_path / "store"
    begin = threading.Thread.start

    def start(thread):
        if thread.name == refused:
            message = "can't start new thread"
            raise RuntimeError(message)
        begin(thread)

    monkeypatch.setattr(threading.Thread, "start", start)
    served["during"] = lambda seen: until(lambda: seen["instance"].should_exit)

    with pytest.raises(RuntimeError) as raised:
        serve(Serve(store=store, port=free_port()))

    names = {thread.name for thread in threading.enumerate()}
    assert str(raised.value) == "can't start new thread"
    assert served["instance"].should_exit is True
    assert names.isdisjoint({"server", "private", "keeper"})
    assert not private.path(HOST, store).exists()


def test_a_store_whose_path_is_200_bytes_long_gets_its_private_file(tmp_path, served):
    store = tmp_path / "s"
    while len(os.fsencode(store)) < 200:
        store /= "d" * min(9, 199 - len(os.fsencode(store)))

    def during(seen):
        seen["file"] = private.path(HOST, store).lstat()

    served["during"] = during

    serve(Serve(store=store, port=free_port()))

    assert len(os.fsencode(store)) == 200
    assert stat.S_ISSOCK(served["file"].st_mode)
    assert len(served["private"]) == 1


def test_what_ends_the_private_server_s_thread_is_told_with_its_traceback(
    tmp_path, served, capsys
):
    def privately(one):
        raise RuntimeError("the private server broke")

    served["privately"] = privately

    serve(Serve(store=tmp_path / "store", port=free_port()))

    err = capsys.readouterr().err
    assert "Traceback (most recent call last):" in err
    assert err.endswith("RuntimeError: the private server broke\n")


def test_a_file_put_at_the_private_file_s_path_is_left_at_the_stop(tmp_path, served):
    store = tmp_path / "store"
    door = private.path(HOST, store)

    def during(seen):
        door.unlink()
        door.write_text("a person's", encoding="utf-8")

    served["during"] = during

    serve(Serve(store=store, port=free_port()))

    assert door.read_text(encoding="utf-8") == "a person's"


class Standing:
    """A server of the private file stood in for: its thread runs until it exits."""

    def __init__(self, bound):
        self.bound = bound
        self.should_exit = False


def starts(started):
    """What starts a server of the private file, the servers recorded in order."""

    def start(bound):
        server = Standing(bound)
        thread = threading.Thread(target=lambda: until(lambda: server.should_exit))
        thread.start()
        serving_ = serving._Serving(server, thread, threading.Event())
        started.append(serving_)
        return serving_

    return start


@pytest.fixture
def kept(private_root):
    """The private file of a store, bound, with a server stood in serving it."""
    door = private.path(HOST, Path("/home/ana/.store"))
    made = serving._Private(door, private.make(door))
    started = []
    made.serve(starts(started))
    yield made, starts(started), started
    made.stop()


def test_the_keeper_leaves_the_socket_it_bound_alone(kept, capsys):
    made, start, started = kept
    [first] = started

    made.keep(start)

    assert started == [first]
    assert made.serving is first
    assert first.thread.is_alive()
    assert capsys.readouterr().err == ""


def test_the_keeper_makes_a_removed_file_again_and_says_so_once(kept, capsys):
    made, start, started = kept
    [first] = started
    old = made.bound
    made.file.unlink()

    made.keep(start)
    made.keep(start)

    [_, second] = started
    assert first.closing.is_set()
    assert first.server.should_exit is True
    assert not first.thread.is_alive()
    assert old.socket.fileno() == -1
    assert private.holds(made.file, made.bound)
    assert second.server.bound is made.bound.socket
    assert made.serving is second
    assert made.said is None
    assert capsys.readouterr().err == (f"The private file {made.file} is made again.\n")


def test_the_keeper_starts_a_server_whose_thread_ended_again(kept, capsys):
    made, start, started = kept
    [first] = started
    first.server.should_exit = True
    first.thread.join()

    made.keep(start)

    assert len(started) == 2
    assert started[1].thread.is_alive()
    assert capsys.readouterr().err == (f"The private file {made.file} is made again.\n")


def test_the_keeper_leaves_another_file_alone_says_why_once_and_comes_back(
    kept, capsys
):
    made, start, started = kept
    made.file.unlink()
    made.file.write_text("a person's", encoding="utf-8")

    made.keep(start)
    made.keep(start)
    said = capsys.readouterr().err
    made.file.unlink()
    made.keep(start)

    assert said == (
        f"AI programs reach this server only by address: {made.file} is there and "
        "is not a socket file\n"
    )
    assert capsys.readouterr().err == (f"The private file {made.file} is made again.\n")
    assert len(started) == 2


def test_the_keeper_says_each_new_reason_and_uses_a_folder_put_right(
    private_root, capsys
):
    folder = private.folder()
    folder.mkdir(mode=0o700)
    folder.chmod(0o750)
    door = private.path(HOST, Path("/home/ana/.store"))
    made = serving._Private(door, private.make(door))
    started = []
    start = starts(started)
    made.serve(start)
    try:
        made.keep(start)
        unchanged = capsys.readouterr().err
        folder.chmod(0o700)
        door.write_text("", encoding="utf-8")
        made.keep(start)
        changed = capsys.readouterr().err
        door.unlink()
        made.keep(start)
        back = capsys.readouterr().err
    finally:
        made.stop()

    assert unchanged == ""
    assert changed == (
        f"AI programs reach this server only by address: {door} is there and is not a "
        "socket file\n"
    )
    assert back == f"The private file {door} is made again.\n"
    assert len(started) == 1
    assert not door.exists()


def test_the_keeper_says_once_why_a_socket_the_system_refuses_is_not_made(
    kept, capsys, monkeypatch
):
    made, start, started = kept
    made.file.unlink()

    with monkeypatch.context() as patched:
        refuse_sockets(patched, errno.EMFILE)
        made.keep(start)
        made.keep(start)
    said = capsys.readouterr().err
    made.keep(start)

    assert said == (
        f"AI programs reach this server only by address: {made.file} cannot be "
        "made: Too many open files\n"
    )
    assert capsys.readouterr().err == f"The private file {made.file} is made again.\n"
    assert len(started) == 2


def test_the_stop_removes_the_file_only_where_it_holds_the_socket_bound(kept):
    made, _, _ = kept
    made.file.unlink()
    made.file.write_text("", encoding="utf-8")

    made.stop()
    made.stop()

    assert made.file.exists()


def test_the_keeper_checks_until_stopped_and_a_check_that_fails_is_told(
    monkeypatch, capsys
):
    checks = []

    class Checked:
        def keep(self, start):
            checks.append(start)
            if len(checks) == 1:
                raise OSError(errno.EMFILE, os.strerror(errno.EMFILE))

    monkeypatch.setattr(serving, "KEEP", 0.001)
    stopped = threading.Event()
    keeper = threading.Thread(
        target=serving._keeping, args=(Checked(), "start", stopped)
    )
    keeper.start()
    until(lambda: len(checks) >= 2)
    stopped.set()
    keeper.join(DEADLINE)

    assert not keeper.is_alive()
    assert set(checks) == {"start"}
    assert "OSError: [Errno 24] Too many open files" in capsys.readouterr().err


def test_a_banner_without_a_described_tool_says_none():
    printed = banner(tools=[tool("tiletool", error="it broke")], **everything())

    assert printed.splitlines()[1:3] == [
        "  Tools: none",
        "  Not described: tiletool: it broke",
    ]


def test_the_banner_names_the_folders_that_are_not_jobs_and_counts_the_jobs():
    printed = banner(
        tools=[tool("imgtool")],
        **everything(
            not_jobs=["20261117-170000-a1b2", "notes"],
            copies=["20261117-180000-0004"],
            states=["running", "queued", "queued", *["done"] * 211],
        ),
    )

    assert printed.splitlines()[1:6] == [
        "  Tools: imgtool 1.2 (1 command)",
        "  Not jobs: 20261117-170000-a1b2, notes (no readable job.json)",
        "  Not jobs: 20261117-180000-0004 (its key is another job's)",
        "  Jobs: 214; 1 running, 2 queued",
        f"  Open: http://127.0.0.1:61000/login?token={TOKEN}",
    ]


@pytest.mark.parametrize(
    ("count", "named"),
    [
        (1, "a"),
        (5, "a, b, c, d, e"),
        (6, "a, b, c, d, e and 1 more"),
        (8, "a, b, c, d, e and 3 more"),
    ],
)
@pytest.mark.parametrize(
    ("given", "why"),
    [("not_jobs", "no readable job.json"), ("copies", "its key is another job's")],
)
def test_the_banner_names_five_folders_that_are_not_jobs_and_counts_the_rest(
    count, named, given, why
):
    folders = list("abcdefgh"[:count])

    printed = banner(tools=[], **everything(**{given: folders}))

    assert printed.splitlines()[2] == f"  Not jobs: {named} ({why})"


def test_the_banner_says_why_ai_json_is_not_read_after_the_folders_not_jobs():
    printed = banner(
        tools=[tool("imgtool")],
        **everything(not_jobs=["notes"], unread="no JSON document"),
    )

    assert printed.splitlines()[1:5] == [
        "  Tools: imgtool 1.2 (1 command)",
        "  Not jobs: notes (no readable job.json)",
        (
            "  Not read: /home/ana/.store/ai.json: no JSON document; no AI program is "
            "known until it is repaired"
        ),
        "  Jobs: 0; 0 running, 0 queued",
    ]


def test_a_start_whose_ai_json_cannot_be_read_says_so_and_serves(
    tmp_path, served, capsys
):
    store = tmp_path / "store"
    store.mkdir()
    (store / "ai.json").write_text('{"format": 1}', encoding="utf-8")

    def during(seen):
        seen["printed"] = capsys.readouterr().out
        seen["tools"] = TestClient(
            seen["application"], base_url="http://127.0.0.1:8800"
        ).get("/api/tools")

    served["during"] = during

    serve(Serve(store=store, port=free_port()))

    assert served["printed"].splitlines()[2:4] == [
        (
            f"  Not read: {store / 'ai.json'}: programs: Field required; no AI "
            "program is known until it is repaired"
        ),
        "  Jobs: 0; 0 running, 0 queued",
    ]
    assert "  AI program " not in served["printed"]
    assert served["printed"].endswith(LAST_LINES)
    assert served["tools"].status_code == 401


def test_a_start_writes_the_default_project_and_reads_the_job_folders(
    tmp_path, served, capsys, monkeypatch, job
):
    monkeypatch.setenv("HOME", "/home/ana")
    store = Store(tmp_path / "store")
    here = {
        "location": {"name": "here", "kind": "local"},
        "scheduler_id": None,
        "project": "default",
    }
    job(store.jobs, "20261117-140509-3fa2")
    job(store.jobs, "20261117-150000-0001", state=None, project="default")
    elsewhere = job(store.jobs, fresh_id(), state=None, **here)
    (elsewhere / "job.status").write_text(
        "started 1 2026-11-17T16:00:01Z node12 30211\n", encoding="utf-8"
    )
    left = job(store.jobs, fresh_id(), state=None, **here)
    gone = job(store.jobs, fresh_id(), state=None, **here)
    (gone / "job.status").write_text(
        f"started 1 2026-11-17T18:00:01Z {os.uname().nodename} 30212\n",
        encoding="utf-8",
    )
    (store.jobs / "notes").mkdir()
    job(store.jobs, "20261117-190000-0005", key="key-20261117-140509-3fa2")
    store.projects.mkdir()
    (store.projects / "lab.json").write_text(
        '{"locations": {"here": {"kind": "local"}}}', encoding="utf-8"
    )

    def during(seen):
        printed = capsys.readouterr().out
        token = printed.split("token=")[1].split()[0]
        client = TestClient(seen["application"], base_url="http://127.0.0.1:8800")
        client.get("/login", params={"token": token})
        seen["printed"] = printed
        seen["deleted"] = client.delete("/api/projects/lab")

    served["during"] = during

    serve(Serve(store=store.root, port=free_port()))

    default = json.loads(store.default.read_text(encoding="utf-8"))
    assert default == {
        "format": 1,
        "roots": ["/home/ana"],
        "locations": {"here": {"kind": "local", "setup": []}},
        "defaults": {},
        "ai_destructive": False,
    }
    assert served["printed"].splitlines()[1:5] == [
        "  Tools: formtool 0.1 (13 commands), imgtool 1.2 (4 commands)",
        "  Not jobs: notes (no readable job.json)",
        "  Not jobs: 20261117-190000-0005 (its key is another job's)",
        "  Jobs: 5; 2 running, 1 queued",
    ]
    record = json.loads((left / "job.json").read_text(encoding="utf-8"))
    assert record["state"]["message"] == (
        "not started; the server stopped during the launch"
    )
    assert (left / "job.stop").exists()
    assert served["deleted"].status_code == 409
    assert served["deleted"].json() == {
        "error": "project lab has 1 job; delete them first"
    }


def test_a_default_project_that_cannot_be_written_refuses_the_start(
    tmp_path, capsys, monkeypatch, served
):
    def write_default(self):
        raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))

    monkeypatch.setattr(Store, "write_default", write_default)

    printed = refusal(capsys, Serve(store=tmp_path, port=free_port()))

    assert printed == (
        f"error: {tmp_path / 'projects' / 'default.json'} cannot be written: No "
        "space left on device\n"
    )
    assert "sockets" not in served


def test_server_json_is_read_only_as_its_document(tmp_path):
    file = tmp_path / "server.json"

    assert serving._kept_port(file) is None
    file.write_text('{"format": 1, "port": 8801, "host": "h", "pid": 7}', "utf-8")
    assert serving._kept_port(file) == 8801


def signalled(capsys, number):
    """A stand-in for uvicorn's serving: log in, send a signal, see what follows.

    It waits until serve asks the server to stop, then asks for the tools.
    """

    def during(seen):
        token = capsys.readouterr().out.split("token=")[1].split()[0]
        client = TestClient(seen["application"], base_url="http://127.0.0.1:8800")
        client.get("/login", params={"token": token})
        os.kill(os.getpid(), number)
        until(lambda: seen["instance"].should_exit)
        seen["after"] = client.get("/api/tools")

    return during


def test_sigint_halts_the_jobs_stops_uvicorn_and_ends_as_an_interrupt(
    tmp_path, served, capsys
):
    served["during"] = signalled(capsys, signal.SIGINT)
    before = signal.getsignal(signal.SIGINT)

    with pytest.raises(KeyboardInterrupt):
        serve(Serve(store=tmp_path, port=free_port()))

    assert served["after"].status_code == 503
    assert served["after"].json() == {"error": "the server is stopping"}
    assert signal.getsignal(signal.SIGINT) is before
    assert signal.set_wakeup_fd(-1) == -1


def test_sigterm_ends_the_process_by_sigterm(tmp_path, served, capsys, monkeypatch):
    raised = []
    monkeypatch.setattr(signal, "raise_signal", raised.append)
    served["during"] = signalled(capsys, signal.SIGTERM)

    serve(Serve(store=tmp_path, port=free_port()))

    assert served["after"].status_code == 503
    assert raised == [signal.SIGTERM]
    assert signal.getsignal(signal.SIGTERM) == signal.SIG_DFL


def test_sigint_stops_a_server_started_with_sigint_ignored(tmp_path, served, capsys):
    before = signal.signal(signal.SIGINT, signal.SIG_IGN)
    served["during"] = signalled(capsys, signal.SIGINT)
    try:
        with pytest.raises(KeyboardInterrupt):
            serve(Serve(store=tmp_path, port=free_port()))
        after = signal.getsignal(signal.SIGINT)
    finally:
        signal.signal(signal.SIGINT, before)

    assert served["after"].status_code == 503
    assert after == signal.SIG_IGN


def test_a_signal_while_the_banner_is_printed_stops_the_server(
    tmp_path, served, monkeypatch
):
    printed = serving.banner

    def banner(*arguments, **keywords):
        os.kill(os.getpid(), signal.SIGINT)
        return printed(*arguments, **keywords)

    monkeypatch.setattr(serving, "banner", banner)

    with pytest.raises(KeyboardInterrupt):
        serve(Serve(store=tmp_path, port=free_port()))

    assert served["instance"].should_exit is True


def test_the_first_signal_decides_and_later_ones_change_nothing():
    stop = serving._Stop()
    try:
        stop.handle(signal.SIGTERM, None)
        stop.handle(signal.SIGINT, None)
    finally:
        stop.close()

    assert stop.signal == signal.SIGTERM


def test_what_ends_uvicorn_s_thread_is_raised_again(tmp_path, served):
    def during(seen):
        raise SystemExit(3)

    served["during"] = during

    with pytest.raises(SystemExit) as exited:
        serve(Serve(store=tmp_path, port=free_port()))

    assert exited.value.code == 3
    assert served["instance"].should_exit is True


class Started:
    """A real start of the server in a process of its own.

    It takes SIGINT as a start at a terminal does, with Python's own handler,
    also where the test run was started with SIGINT ignored; or, where asked,
    with SIGINT ignored, as a background job of a shell that is not interactive.
    Its private folder is under the test's own root.
    """

    def __init__(self, store, *arguments, env=None, ignored=False):
        handler = "SIG_IGN" if ignored else "default_int_handler"
        code = (
            f"import signal; signal.signal(signal.SIGINT, signal.{handler}); "
            "import pathlib; "
            f"from {_names.PACKAGE}.server import private; "
            f"private.ROOT = pathlib.Path({str(private.ROOT)!r}); "
            f"from {_names.PACKAGE}.server import app; app.main()"
        )
        self.process = subprocess.Popen(  # noqa: S603 - the interpreter running these tests
            [sys.executable, "-c", code, "serve", "--store", str(store), *arguments],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
        )

    def banner(self):
        """What it printed once its banner is complete."""
        printed = b""
        deadline = time.monotonic() + 30
        while not printed.endswith(ENDED):
            left = deadline - time.monotonic()
            ready, _, _ = select.select([self.process.stdout], [], [], max(left, 0))
            if not ready:
                self.process.kill()
            chunk = os.read(self.process.stdout.fileno(), 4096) if ready else b""
            if not chunk:
                _, stderr = self.process.communicate(timeout=30)
                pytest.fail(f"no banner: {printed!r}, {stderr!r}")
            printed += chunk
        return printed.decode()

    def stop(self, sent):
        self.process.send_signal(sent)
        return self.ended()

    def ended(self):
        """Its exit status and standard error, once it has ended."""
        _, stderr = self.process.communicate(timeout=DEADLINE)
        return self.process.returncode, stderr.decode()

    def close(self):
        if self.process.poll() is None:
            self.process.kill()
        self.process.communicate(timeout=30)


def ask(port, route, cookie=None):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    try:
        connection.request("GET", route, headers={"cookie": cookie} if cookie else {})
        answer = connection.getresponse()
        return answer.status, answer.getheader("set-cookie"), answer.read()
    finally:
        connection.close()


def test_a_real_start_serves_until_it_is_stopped_and_a_new_start_needs_a_new_login(
    tmp_path,
):
    store = tmp_path / "store"
    port = free_port()
    first = Started(store, "--port", str(port))
    try:
        printed = first.banner()
        token = printed.split("token=")[1].split()[0]
        status, cookie, _ = ask(port, f"/login?token={token}")
        listed, _, body = ask(port, "/api/tools", cookie.split(";")[0])
        second = subprocess.run(  # noqa: S603 - the interpreter running these tests
            [*first.process.args[:3], "serve", "--store", str(store)],
            capture_output=True,
            check=False,
            text=True,
        )
        stopped = first.stop(signal.SIGINT)
    finally:
        first.close()
    again = Started(store)
    try:
        reprinted = again.banner()
        old, _, refused = ask(port, "/api/tools", cookie.split(";")[0])
        ended = again.stop(signal.SIGTERM)
    finally:
        again.close()

    served = json.loads((store / "server.json").read_text(encoding="utf-8"))
    assert (status, listed) == (303, 200)
    assert "imgtool" in [found["name"] for found in json.loads(body)["tools"]]
    assert (second.returncode, second.stdout) == (1, "")
    assert second.stderr == (
        f"error: {store} is already served by pid {first.process.pid} on "
        f"{served['host']} at http://127.0.0.1:{port}\n"
    )
    assert stopped == (130, "")
    assert f"Open: http://127.0.0.1:{port}/login?token=" in reprinted
    assert token not in reprinted
    assert (old, json.loads(refused)) == (401, {"error": EXPIRED})
    assert ended == (-signal.SIGTERM, "")
    assert served["pid"] == again.process.pid


HOLD = "IMGTOOL_HOLD"
"""The variable that holds a check of the tool's ``wait`` while a file exists."""

LAUNCH = {
    "key": "k-launch",
    "project": "default",
    "location": "here",
    "app": "imgtool",
    "words": ["wait"],
    "version": "1.2",
    "given": {"seconds": 0},
}
RESTART = {"key": "k-restart", "version": "1.2", "overwrite": True}


def login(port, printed):
    """Log in with the token a banner printed; the cookie to send."""
    token = printed.split("token=")[1].split()[0]
    _, cookie, _ = ask(port, f"/login?token={token}")
    return cookie.split(";")[0]


def send(port, method, route, cookie, document=None):
    """A request with the cookie, and a JSON body where one is given."""
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=DEADLINE)
    headers = {"cookie": cookie}
    body = None
    if document is not None:
        body = json.dumps(document)
        headers["content-type"] = "application/json"
    try:
        connection.request(method, route, body=body, headers=headers)
        answer = connection.getresponse()
        return answer.status, json.loads(answer.read())
    finally:
        connection.close()


def in_thread(answers, *request):
    """Send a request in a thread of its own; its answer joins the answers."""
    thread = threading.Thread(target=lambda: answers.append(send(*request)))
    thread.start()
    return thread


def stopped_holding(started, store, port, cookie, hold):
    """Stop a server while a check is held, then let the check go on.

    A second start on the store, tried at once, is refused while the first
    finishes; a request sent meanwhile is refused with 503.

    Returns:
        The second start, the answer to the request sent meanwhile, and the
        first one's exit status and standard error.
    """
    until(hold.exists)
    started.process.send_signal(signal.SIGINT)
    until(lambda: send(port, "GET", "/api/jobs", cookie)[0] == 503)
    meanwhile = send(port, "GET", "/api/tools", cookie)
    second = subprocess.run(  # noqa: S603 - the interpreter running these tests
        [*started.process.args[:3], "serve", "--store", str(store)],
        capture_output=True,
        check=False,
        text=True,
        timeout=DEADLINE,
    )
    hold.unlink()
    return second, meanwhile, started.ended()


def lines(store, job_id):
    """The lines of a job's ``job.status``."""
    try:
        text = (store / "jobs" / job_id / "job.status").read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    return text.splitlines()


def test_a_launch_under_way_at_the_stop_is_made_and_answered_before_the_lock_goes(
    tmp_path,
):
    store = tmp_path / "store"
    hold = tmp_path / "hold"
    port = free_port()
    first = Started(store, "--port", str(port), env={**os.environ, HOLD: str(hold)})
    answers = []
    try:
        cookie = login(port, first.banner())
        sending = in_thread(answers, port, "POST", "/api/jobs", cookie, LAUNCH)
        second, meanwhile, stopped = stopped_holding(first, store, port, cookie, hold)
        sending.join(DEADLINE)
    finally:
        hold.unlink(missing_ok=True)
        first.close()
    then = Started(store, "--port", str(port))
    try:
        cookie = login(port, then.banner())
        again = send(port, "POST", "/api/jobs", cookie, LAUNCH)
        job_id = again[1]["job"]["id"]
        until(lambda: any(line.startswith("ended 1 ") for line in lines(store, job_id)))
        listed = send(port, "GET", "/api/jobs", cookie)
        ended = then.stop(signal.SIGTERM)
    finally:
        then.close()

    [(status, answer)] = answers
    assert (status, answer["existing"], answer["job"]["id"]) == (201, False, job_id)
    assert (second.returncode, second.stdout) == (1, "")
    assert second.stderr.startswith(
        f"error: {store} is already served by pid {first.process.pid} on "
    )
    assert meanwhile == (503, {"error": "the server is stopping"})
    assert stopped == (130, "")
    assert (again[0], again[1]["existing"]) == (200, True)
    assert [job["id"] for job in listed[1]["jobs"]] == [job_id]
    assert [folder.name for folder in (store / "jobs").iterdir()] == [job_id]
    assert [line.split()[:2] for line in lines(store, job_id)] == [
        ["started", "1"],
        ["ended", "1"],
    ]
    assert ended == (-signal.SIGTERM, "")


def test_a_restart_under_way_at_the_stop_runs_its_run_once(tmp_path):
    store = tmp_path / "store"
    hold = tmp_path / "hold"
    port = free_port()
    first = Started(store, "--port", str(port), env={**os.environ, HOLD: str(hold)})
    answers = []
    try:
        cookie = login(port, first.banner())
        launching = in_thread(answers, port, "POST", "/api/jobs", cookie, LAUNCH)
        until(hold.exists)
        hold.unlink()
        launching.join(DEADLINE)
        job_id = answers[0][1]["job"]["id"]
        route = f"/api/jobs/{job_id}"
        until(lambda: send(port, "GET", route, cookie)[1]["job"]["state"] == "done")
        restarting = in_thread(
            answers, port, "POST", f"{route}/restart", cookie, RESTART
        )
        second, meanwhile, stopped = stopped_holding(first, store, port, cookie, hold)
        restarting.join(DEADLINE)
    finally:
        hold.unlink(missing_ok=True)
        first.close()
    then = Started(store, "--port", str(port))
    try:
        cookie = login(port, then.banner())
        again = send(port, "POST", f"{route}/restart", cookie, RESTART)
        until(lambda: send(port, "GET", route, cookie)[1]["job"]["state"] == "done")
        ended = then.stop(signal.SIGTERM)
    finally:
        then.close()

    folder = store / "jobs" / job_id
    record = json.loads((folder / "job.json").read_text(encoding="utf-8"))
    [_, (status, answer)] = answers
    assert (status, answer["existing"], answer["job"]["run"]) == (200, False, 2)
    assert second.returncode == 1
    assert "is already served by pid" in second.stderr
    assert meanwhile == (503, {"error": "the server is stopping"})
    assert stopped == (130, "")
    assert (again[0], again[1]["existing"], again[1]["job"]["run"]) == (200, True, 2)
    assert (folder / "job.run").read_text(encoding="utf-8").strip() == "2"
    assert [line.split()[:2] for line in lines(store, job_id)] == [
        ["started", "2"],
        ["ended", "2"],
    ]
    assert (record["run"], record["key"], record["state"]["name"]) == (
        2,
        RESTART["key"],
        "done",
    )
    assert ended == (-signal.SIGTERM, "")


def test_a_stop_with_a_stream_open_ends_the_stream_at_once_and_prints_nothing(
    tmp_path,
):
    port = free_port()
    first = Started(tmp_path / "store", "--port", str(port))
    try:
        cookie = login(port, first.banner())
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=DEADLINE)
        connection.request("GET", "/api/events", headers={"cookie": cookie})
        answer = connection.getresponse()
        began = time.monotonic()
        stopped = first.stop(signal.SIGINT)
        took = time.monotonic() - began
        rest = answer.read()
        connection.close()
    finally:
        first.close()

    assert answer.status == 200
    assert stopped == (130, "")
    assert took < 1
    assert rest == b""


def test_sigint_right_after_the_banner_stops_a_start_that_ignored_sigint(tmp_path):
    first = Started(tmp_path / "store", "--port", str(free_port()), ignored=True)
    try:
        first.banner()
        stopped = first.stop(signal.SIGINT)
    finally:
        first.close()

    assert stopped == (130, "")


VERSION = metadata.version(_names.PACKAGE)
"""The package's version, which a call through the private file sends."""


class Privately(http.client.HTTPConnection):
    """A connection through a private file, which gives up after its seconds."""

    def __init__(self, file, seconds=DEADLINE):
        super().__init__("localhost", timeout=seconds)
        self.file = file

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(os.fspath(self.file))


def through(file, method, route, document=None, seconds=DEADLINE):
    """A request through a private file; its status and its JSON answer."""
    connection = Privately(file, seconds)
    body = None if document is None else json.dumps(document)
    headers = {} if document is None else {"content-type": "application/json"}
    try:
        connection.request(method, route, body=body, headers=headers)
        answer = connection.getresponse()
        return answer.status, json.loads(answer.read())
    finally:
        connection.close()


def called(file, tool, arguments=None, seconds=DEADLINE):
    """A call of a tool through a private file, as helper."""
    document = {
        "version": VERSION,
        "caller": "helper",
        "tool": tool,
        "arguments": arguments or {},
    }
    return through(file, "POST", "/call", document, seconds)


def sent(file, tool, arguments):
    """A call of a tool through a private file, sent; the connection to answer it."""
    connection = Privately(file)
    document = {
        "version": VERSION,
        "caller": "helper",
        "tool": tool,
        "arguments": arguments,
    }
    connection.request(
        "POST",
        "/call",
        body=json.dumps(document),
        headers={"content-type": "application/json"},
    )
    return connection


def reply(connection):
    """The status and the JSON answer of a call sent, once it comes."""
    try:
        answer = connection.getresponse()
        return answer.status, json.loads(answer.read())
    finally:
        connection.close()


def test_a_real_start_keeps_its_private_file_and_answers_calls_only_there(
    tmp_path,
):
    store = tmp_path / "store"
    programs(Store(store), "helper")
    port = free_port()
    first = Started(store, "--port", str(port))
    try:
        printed = first.banner()
        served = json.loads((store / "server.json").read_text(encoding="utf-8"))
        door = Path(served["socket"])
        folder, file = door.parent.lstat(), door.lstat()
        listed = called(door, "list_projects")
        pages = [through(door, "GET", route) for route in ("/api/jobs", "/login", "/")]
        bare = send(port, "POST", "/call", "", {"version": VERSION})
        cookie = login(port, printed)
        missing = send(port, "POST", "/call", cookie, {"version": VERSION})
        door.unlink()
        until(door.exists)
        again = called(door, "list_projects")
        stopped = first.stop(signal.SIGINT)
    finally:
        first.close()

    assert "AI programs reach this server only by address" not in printed
    assert door == private.path(served["host"], store)
    assert (stat.S_ISDIR(folder.st_mode), stat.S_IMODE(folder.st_mode)) == (
        True,
        0o700,
    )
    assert (stat.S_ISSOCK(file.st_mode), stat.S_IMODE(file.st_mode)) == (True, 0o600)
    assert (folder.st_uid, file.st_uid) == (os.getuid(), os.getuid())
    assert listed[0] == 200
    assert [project["project"] for project in listed[1]["data"]["projects"]] == [
        "default"
    ]
    assert pages == [(404, {"error": "Not Found", "text": "Not Found"})] * 3
    assert bare == (401, {"error": EXPIRED})
    assert missing == (404, {"error": "Not Found"})
    assert again[0] == 200
    assert stopped == (130, f"The private file {door} is made again.\n")
    assert not door.exists()


def test_a_killed_server_leaves_its_private_file_and_the_next_start_replaces_it(
    tmp_path,
):
    store = tmp_path / "store"
    programs(Store(store), "helper")
    first = Started(store, "--port", str(free_port()))
    try:
        first.banner()
        door = Path(
            json.loads((store / "server.json").read_text(encoding="utf-8"))["socket"]
        )
        first.process.kill()
        killed = first.ended()
    finally:
        first.close()
    left = door.exists()
    then = Started(store, "--port", str(free_port()))
    try:
        reprinted = then.banner()
        answered = called(door, "list_projects")
        ended = then.stop(signal.SIGTERM)
    finally:
        then.close()

    assert killed == (-signal.SIGKILL, "")
    assert left is True
    assert "AI programs reach this server only by address" not in reprinted
    assert answered[0] == 200
    assert ended == (-signal.SIGTERM, "")
    assert not door.exists()


def in_threads(count, *call):
    """A call through a private file in each of some threads; their answers.

    A call the server no longer takes is answered None.
    """
    answers = []

    def answered():
        try:
            answers.append(called(*call))
        except OSError:
            answers.append(None)

    threads = [threading.Thread(target=answered) for _ in range(count)]
    for thread in threads:
        thread.start()
    return threads, answers


def left_running(store):
    """End the job scripts of a store that have not ended, with their groups.

    A job's script leads a session of its own; its ``started`` line names it.
    """
    for job in (store / "jobs").iterdir():
        found = lines(store, job.name)
        if any(line.startswith("ended ") for line in found):
            continue
        for line in found:
            if line.startswith("started "):
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(int(line.split()[4]), signal.SIGKILL)


def joined(threads):
    for thread in threads:
        thread.join(DEADLINE)
    return not any(thread.is_alive() for thread in threads)


SHORT = 10.0
"""How long a call may take while others wait: well below their 30 s."""


def test_calls_that_wait_hold_no_worker_and_end_with_the_job_or_the_stop(tmp_path):
    store = tmp_path / "store"
    programs(Store(store), "helper")
    port = free_port()
    first = Started(store, "--port", str(port))
    try:
        cookie = login(port, first.banner())
        door = Path(
            json.loads((store / "server.json").read_text(encoding="utf-8"))["socket"]
        )
        arguments = {
            "command": "imgtool wait",
            "key": "k1",
            "settings": {"seconds": 600},
        }
        job_id = called(door, "launch_job", arguments)[1]["data"]["job"]["job_id"]
        until(
            lambda: (
                called(door, "get_job", {"job_id": job_id})[1]["data"]["state"]
                == "running"
            )
        )
        waits = {"job_id": job_id, "wait_seconds": 30}
        waiting = [sent(door, "get_job", waits) for _ in range(45)]
        time.sleep(1)
        began = time.monotonic()
        listed = called(door, "list_projects", seconds=SHORT)
        page = send(port, "GET", "/api/jobs", cookie)
        meanwhile = time.monotonic() - began
        quiet, _, _ = select.select([one.sock for one in waiting], [], [], 0)
        stopped = send(port, "POST", f"/api/jobs/{job_id}/stop", cookie)
        answers = [reply(one) for one in waiting]
        second = called(door, "launch_job", {**arguments, "key": "k2"})
        other = second[1]["data"]["job"]["job_id"]
        until(
            lambda: (
                called(door, "get_job", {"job_id": other})[1]["data"]["state"]
                == "running"
            )
        )
        late, cut = in_threads(
            3, door, "get_job", {"job_id": other, "wait_seconds": 30}
        )
        time.sleep(0.5)
        began = time.monotonic()
        status = first.stop(signal.SIGINT)
        took = time.monotonic() - began
        cut_ended = joined(late)
    finally:
        first.close()
        left_running(store)

    assert (page[0], listed[0], stopped[0]) == (200, 200, 200)
    assert meanwhile < SHORT
    assert quiet == []
    assert [answer[0] for answer in answers] == [200] * 45
    assert {answer[1]["data"]["state"] for answer in answers} == {"stopped"}
    assert cut_ended is True
    assert len(cut) == 3
    assert {None if answer is None else answer[0] for answer in cut} <= {200, 503, None}
    assert status[0] == 130
    assert took < DEADLINE
    assert not door.exists()
