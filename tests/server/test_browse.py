"""Any folder of the machine browsed, and a folder made in one, by the person."""

import contextlib
import errno
import inspect
import json
import os
import pathlib
import threading
from importlib import metadata

import pytest
from conftest import Clock, Fake, programs, tag_of
from starlette.testclient import TestClient

from typantic import _names
from typantic.server import ai, files, mcp_messages
from typantic.server.ai_calls import Calls
from typantic.server.ai_tools import TOOLS
from typantic.server.closed import Place, Rule
from typantic.server.files import ABSOLUTE, NAMED, RELATIVE, Shut, lies_inside
from typantic.server.http import EXPIRED, FOREIGN, application, private_application
from typantic.server.jobs import Jobs, Launch
from typantic.server.store import Store
from typantic.server.tools import Refusal, Tools

VERSION = metadata.version(_names.PACKAGE)
TOKEN = "vQ3kT9xLr2mWb7nY0sPq4Hc8"
SECRET = bytes(range(32))
"""The secret of the start the application is made for."""
COOKIE = f"{_names.PACKAGE}_3f1c9a0b5e27"
HELD = {"cookie": f"{COOKIE}={TOKEN}"}
SENT = {**HELD, "content-type": "application/json"}
BASE = "http://127.0.0.1:8800"
"""Where the test client sends, at a name an AI program's address takes."""
NOT_VALID = (
    "This AI program's address is not valid: the server started again since it was "
    "copied, or the AI program was removed or never added. Tell the person, who "
    "opens the page anew from the server's Open: line and copies the address again "
    "from Tools."
)
ASKED = ("browse", "new_folder", "mkdir")
"""Names an AI program might call a tool that browses or makes a folder."""


@pytest.fixture(scope="module")
def tools():
    return Tools()


@pytest.fixture
def home(tmp_path, monkeypatch):
    """The home folder of the server's account, with a folder and a file."""
    made = tmp_path / "home"
    (made / "photos").mkdir(parents=True)
    (made / "notes.txt").write_text("north\n", encoding="utf-8")
    monkeypatch.setenv("HOME", str(made))
    return made


@pytest.fixture
def store(tmp_path, home):
    """A store whose project holiday has the folder photos, and AI program helper."""
    made = Store(tmp_path / "store")
    made.projects.mkdir(parents=True)
    made.jobs.mkdir()
    made.write_default()
    (made.projects / "holiday.json").write_text(
        json.dumps(
            {"roots": [str(home / "photos")], "locations": {"here": {"kind": "local"}}}
        ),
        encoding="utf-8",
    )
    programs(made, "helper")
    return made


@pytest.fixture
def jobs(store, tools):
    return Jobs(
        store, tools, kinds={"local": Fake(store.jobs)}, clock=Clock(), every=None
    )


@pytest.fixture
def calls(tools, store, jobs):
    return Calls(tools, store, jobs, port=8800)


@pytest.fixture
def client(tools, store, jobs, calls):
    made = application(
        tools,
        store,
        jobs,
        calls=calls,
        secret=SECRET,
        token=TOKEN,
        cookie=COOKIE,
        machine="login1",
    )
    with TestClient(made, base_url=BASE) as opened:
        yield opened


@pytest.fixture
def private(calls, jobs):
    with TestClient(
        private_application(calls, jobs, closing=threading.Event())
    ) as opened:
        yield opened


def ask(client, **params):
    return client.get("/api/browse", params=params, headers=HELD)


def make(client, path, name, headers=SENT):
    body = json.dumps({"path": str(path), "name": name})
    return client.post("/api/folders", headers=headers, content=body)


def refused(answer, status, message):
    assert (answer.status_code, answer.json()) == (status, {"error": message})


def names(answer):
    return [(entry["name"], entry["kind"]) for entry in answer.json()["entries"]]


def denied(path):
    return PermissionError(errno.EACCES, os.strerror(errno.EACCES), str(path))


# -- browsing -------------------------------------------------------------------


def test_without_a_path_the_home_folder_is_listed_folders_first(client, home):
    os.utime(home / "notes.txt", (0, 1_700_000_000))

    answer = ask(client)

    assert answer.status_code == 200
    assert answer.headers["cache-control"] == "no-store"
    assert answer.json() == {
        "path": str(home),
        "parent": str(home.parent),
        "file": None,
        "entries": [
            {
                "name": "photos",
                "kind": "folder",
                "size": None,
                "modified": answer.json()["entries"][0]["modified"],
            },
            {
                "name": "notes.txt",
                "kind": "file",
                "size": 6,
                "modified": "2023-11-14T22:13:20Z",
            },
        ],
        "total": 2,
        "cut": False,
    }


def test_a_deep_folder_lists_its_folders_then_its_files_each_by_name_without_case(
    client, tmp_path
):
    folder = tmp_path / "a" / "b" / "c" / "d"
    for name in ("b", "C", "A"):
        (folder / name).mkdir(parents=True)
    for name in ("B.txt", "a.png"):
        (folder / name).write_bytes(b"12345")
    os.mkfifo(folder / "pipe")

    answer = ask(client, path=str(folder))

    assert answer.json()["path"] == str(folder)
    assert answer.json()["parent"] == str(folder.parent)
    assert names(answer) == [
        ("A", "folder"),
        ("b", "folder"),
        ("C", "folder"),
        ("a.png", "file"),
        ("B.txt", "file"),
        ("pipe", "other"),
    ]


def test_a_file_s_path_answers_its_folder_and_names_the_file(client, home):
    answer = ask(client, path=str(home / "notes.txt"))

    assert answer.status_code == 200
    assert answer.json()["path"] == str(home)
    assert answer.json()["file"] == "notes.txt"
    assert names(answer) == [("photos", "folder"), ("notes.txt", "file")]


def test_a_link_to_a_file_answers_the_folder_the_link_lies_in(client, home, tmp_path):
    (tmp_path / "elsewhere").mkdir()
    (tmp_path / "elsewhere" / "far.txt").write_text("far\n", encoding="utf-8")
    (home / "near.txt").symlink_to(tmp_path / "elsewhere" / "far.txt")

    answer = ask(client, path=str(home / "near.txt"))

    assert (answer.json()["path"], answer.json()["file"]) == (str(home), "near.txt")


def test_a_path_that_is_neither_file_nor_folder_is_refused(client, tmp_path):
    os.mkfifo(tmp_path / "pipe")

    for path in (tmp_path / "pipe", pathlib.Path("/dev/null")):
        refused(
            ask(client, path=str(path)),
            400,
            f"{path} is neither a file nor a folder",
        )


def test_a_folder_is_named_normalised_not_resolved(client, tmp_path):
    (tmp_path / "data" / "lab").mkdir(parents=True)
    (tmp_path / "data" / "raw").mkdir()
    (tmp_path / "link").symlink_to(tmp_path / "data")

    given = ask(client, path=f"{tmp_path}//data/./raw/../lab/")
    linked = ask(client, path=str(tmp_path / "link"))
    inside = ask(client, path=str(tmp_path / "link" / "lab"))

    assert given.json()["path"] == str(tmp_path / "data" / "lab")
    assert (linked.json()["path"], linked.json()["parent"]) == (
        str(tmp_path / "link"),
        str(tmp_path),
    )
    assert names(linked) == [("lab", "folder"), ("raw", "folder")]
    assert inside.json()["parent"] == str(tmp_path / "link")


def test_a_link_to_a_folder_is_listed_as_a_folder_and_one_to_nowhere_as_other(
    client, tmp_path
):
    folder = tmp_path / "data"
    (tmp_path / "elsewhere").mkdir()
    folder.mkdir()
    (folder / "linked").symlink_to(tmp_path / "elsewhere")
    (folder / "broken").symlink_to("nowhere")

    answer = ask(client, path=str(folder))

    assert names(answer) == [("linked", "folder"), ("broken", "other")]
    assert [entry["size"] for entry in answer.json()["entries"]] == [None, None]


def test_the_machine_s_root_has_no_parent(client):
    answer = ask(client, path="/")

    assert answer.status_code == 200
    assert (answer.json()["path"], answer.json()["parent"]) == ("/", None)


def test_names_that_are_not_utf8_are_left_out(client, tmp_path):
    folder = tmp_path / "data"
    (folder / "kept").mkdir(parents=True)
    pathlib.Path(os.fsdecode(os.fsencode(folder) + b"/caf\xe9")).mkdir()

    assert names(ask(client, path=str(folder))) == [("kept", "folder")]


@pytest.mark.parametrize("path", ["", "photos", "./photos", "~", "~/photos", ".."])
def test_a_path_that_is_not_absolute_is_refused(client, home, path):
    refused(ask(client, path=path), 400, ABSOLUTE)


def test_what_is_not_there_is_refused(client, tmp_path):
    (tmp_path / "notes.txt").write_text("north\n", encoding="utf-8")
    (tmp_path / "broken").symlink_to("nowhere")

    for path in ("gone", "notes.txt/inside", "broken", "a\x00b"):
        refused(
            ask(client, path=str(tmp_path / path)),
            404,
            f"{tmp_path / path} is not there",
        )


def test_a_folder_that_cannot_be_read_is_refused_and_listed_in_its_parent(
    client, tmp_path, monkeypatch
):
    closed = tmp_path / "closed"
    closed.mkdir()
    (closed / "notes.txt").write_text("north\n", encoding="utf-8")
    scandir = os.scandir

    def refusing(path):
        if pathlib.Path(path) == closed:
            raise denied(path)
        return scandir(path)

    monkeypatch.setattr(os, "scandir", refusing)

    for path in (closed, closed / "notes.txt"):
        refused(
            ask(client, path=str(path)),
            403,
            f"{closed} cannot be read: Permission denied",
        )
    assert ("closed", "folder") in names(ask(client, path=str(tmp_path)))


def test_a_path_whose_status_cannot_be_read_is_refused(client, tmp_path, monkeypatch):
    inside = tmp_path / "closed" / "inside"
    inside.mkdir(parents=True)
    status = os.stat

    def refusing(path, *args, **kwargs):
        if pathlib.Path(path) == inside:
            raise denied(path)
        return status(path, *args, **kwargs)

    monkeypatch.setattr(os, "stat", refusing)

    refused(
        ask(client, path=str(inside)),
        403,
        f"{inside} cannot be read: Permission denied",
    )


@pytest.mark.parametrize(
    ("caps", "expected"),
    [
        pytest.param((10, 5), (5, 5, False), id="every entry"),
        pytest.param((5, 5), (5, 5, False), id="exactly the caps"),
        pytest.param((10, 2), (2, 5, True), id="more than answered"),
        pytest.param((3, 10), (3, 3, True), id="more than read"),
    ],
)
def test_a_listing_reads_and_answers_at_most_its_caps(tmp_path, caps, expected):
    read, answer = caps
    for name in "abc":
        (tmp_path / name).mkdir()
    for name in ("d.txt", "e.txt"):
        (tmp_path / name).write_bytes(b"1")

    listed = files.browse({"path": str(tmp_path)}, read=read, answer=answer)

    assert (len(listed["entries"]), listed["total"], listed["cut"]) == expected


def test_a_browsed_listing_holds_to_the_caps_of_the_other_listings():
    parameters = inspect.signature(files.browse).parameters

    assert parameters["read"].default == files.READ
    assert parameters["answer"].default == files.ANSWER


# -- a new folder ---------------------------------------------------------------


def test_a_folder_is_made_and_its_listing_answered(client, home):
    answer = make(client, home, "trips")

    assert answer.status_code == 200
    assert answer.json() == {
        "path": str(home / "trips"),
        "parent": str(home),
        "file": None,
        "entries": [],
        "total": 0,
        "cut": False,
    }
    assert (home / "trips").is_dir()


def test_a_folder_made_in_a_path_spelled_loosely_lies_where_it_is_normalised(
    client, home
):
    answer = make(client, f"{home}/./photos/../photos/", "may")

    assert answer.json()["path"] == str(home / "photos" / "may")
    assert (home / "photos" / "may").is_dir()


def test_a_folder_already_there_is_answered_as_it_is(client, home):
    (home / "photos" / "may.png").write_bytes(b"1")

    answer = make(client, home, "photos")

    assert answer.status_code == 200
    assert names(answer) == [("may.png", "file")]


def test_a_link_to_a_folder_already_there_is_answered_as_it_is(client, home, tmp_path):
    (tmp_path / "elsewhere").mkdir()
    (home / "linked").symlink_to(tmp_path / "elsewhere")

    answer = make(client, home, "linked")

    assert answer.json()["path"] == str(home / "linked")


@pytest.mark.parametrize("kind", ["file", "pipe", "link to nowhere", "link to a file"])
def test_anything_but_a_folder_already_there_is_refused(client, home, kind):
    there = home / "taken"
    if kind == "file":
        there.write_text("north\n", encoding="utf-8")
    elif kind == "pipe":
        os.mkfifo(there)
    elif kind == "link to nowhere":
        there.symlink_to("nowhere")
    else:
        there.symlink_to(home / "notes.txt")

    refused(make(client, home, "taken"), 409, f"{there} is there and is not a folder")


@pytest.mark.parametrize(
    "name",
    ["", ".", "..", "a/b", "/", "a\\b", "a\x00b", "a\nb", "\t", "a\x7f", "a\x85b"],
)
def test_a_name_that_is_not_one_folder_s_name_is_refused(client, home, name):
    before = sorted(home.iterdir())

    refused(make(client, home, name), 400, NAMED)
    assert sorted(home.iterdir()) == before


def test_a_name_may_hold_spaces_dots_and_any_letter(client, home):
    for name in ("my trips", ".hidden", "...", "été 2026", "a.b"):
        assert make(client, home, name).status_code == 200
        assert (home / name).is_dir()


@pytest.mark.parametrize("path", ["", "photos", "~/photos", "."])
def test_a_folder_that_is_not_absolute_is_refused(client, home, path):
    refused(make(client, path, "new"), 400, ABSOLUTE)


def test_a_folder_that_is_not_there_or_is_no_folder_is_refused(client, home):
    refused(make(client, home / "gone", "new"), 404, f"{home / 'gone'} is not there")
    refused(make(client, f"{home}/a\x00b", "new"), 404, f"{home}/a\x00b is not there")
    refused(
        make(client, home / "notes.txt", "new"),
        400,
        f"{home / 'notes.txt'} is not a folder",
    )
    assert not (home / "gone").exists()


def test_a_folder_that_cannot_be_opened_is_refused(client, home, monkeypatch):
    opened = os.open

    def refusing(path, *args, **kwargs):
        if pathlib.Path(path) == home:
            raise denied(path)
        return opened(path, *args, **kwargs)

    monkeypatch.setattr(os, "open", refusing)

    refused(make(client, home, "new"), 403, f"{home} cannot be read: Permission denied")
    assert not (home / "new").exists()


def test_a_folder_above_that_cannot_be_read_is_refused(client, home, monkeypatch):
    opened = os.open

    def refusing(path, *args, **kwargs):
        if path == "..":
            raise denied(path)
        return opened(path, *args, **kwargs)

    monkeypatch.setattr(os, "open", refusing)

    refused(make(client, home, "new"), 403, f"{home} cannot be read: Permission denied")
    assert not (home / "new").exists()


STORE = "lies inside the server's store, where no folder is made"


def test_no_folder_is_made_inside_the_store(client, store):
    for folder in (store.root, store.jobs, store.projects):
        refused(make(client, folder, "new"), 403, f"{folder} {STORE}")
        assert not (folder / "new").exists()


def test_no_folder_is_made_inside_the_store_through_a_link(client, store, home):
    (home / "kept").symlink_to(store.root)
    (home / "jobs").symlink_to(store.jobs)

    refused(make(client, home / "kept", "new"), 403, f"{home / 'kept'} {STORE}")
    refused(make(client, home, "jobs"), 403, f"{home / 'jobs'} {STORE}")
    refused(make(client, home, "kept"), 403, f"{home / 'kept'} {STORE}")
    assert not (store.root / "new").exists()


@pytest.mark.parametrize("name", ["jobs", "projects"])
def test_no_folder_is_made_behind_a_linked_folder_of_the_store(
    client, store, tmp_path, name
):
    elsewhere = tmp_path / "disk" / name
    elsewhere.parent.mkdir()
    entry = store.root / name
    entry.rename(elsewhere)
    entry.symlink_to(elsewhere)

    refused(make(client, elsewhere, "new"), 403, f"{elsewhere} {STORE}")
    assert not (elsewhere / "new").exists()


def test_a_store_reached_by_a_link_is_the_store(tools, tmp_path, home):
    (tmp_path / "real").mkdir()
    (tmp_path / "real" / "projects").mkdir()
    (tmp_path / "real" / "jobs").mkdir()
    (tmp_path / "named").symlink_to(tmp_path / "real")
    linked = Store(tmp_path / "named")
    jobs = Jobs(linked, tools, every=None)
    made = application(
        tools,
        linked,
        jobs,
        calls=Calls(tools, linked, jobs, port=8800),
        secret=SECRET,
        token=TOKEN,
        cookie=COOKIE,
        machine="login1",
    )

    with TestClient(made, base_url=BASE) as client:
        answer = make(client, tmp_path / "real" / "jobs", "new")

    refused(answer, 403, f"{tmp_path / 'real' / 'jobs'} {STORE}")


def test_a_folder_beside_the_store_is_made(client, store, tmp_path):
    assert make(client, tmp_path, "beside").status_code == 200
    assert (tmp_path / "beside").is_dir()


def shut(*places):
    return Shut(Rule([Place(path, why) for path, why in places]), lies_inside)


def test_a_closed_place_that_is_not_there_closes_nothing(tmp_path):
    closed = shut((tmp_path / "gone", "a place"), (tmp_path / "a\x00b", "x"))

    listed = files.make_folder(str(tmp_path), "new", closed)

    assert listed["path"] == str(tmp_path / "new")


def test_a_closed_place_is_named_as_it_is_given(tmp_path):
    (tmp_path / "keys").mkdir()

    with pytest.raises(Refusal) as raised:
        files.make_folder(
            str(tmp_path / "keys"), "new", shut((tmp_path, "a folder of keys"))
        )

    assert (raised.value.status, raised.value.message) == (
        403,
        f"{tmp_path / 'keys'} lies inside a folder of keys, where no folder is made",
    )


LINKS = os.strerror(errno.EMLINK)


@pytest.mark.parametrize(
    ("number", "said"),
    [
        (errno.EACCES, (403, "{home} does not let the server's account make a folder")),
        (errno.EPERM, (403, "{home} does not let the server's account make a folder")),
        (errno.EROFS, (403, "{home} lies on a file system that is read only")),
        (errno.ENAMETOOLONG, (400, "new is too long a name for a folder")),
        (errno.ENOSPC, (507, "{home} has no space left for a folder")),
        (errno.EDQUOT, (507, "{home} has no space left for a folder")),
        (errno.EMLINK, (409, f"no folder new is made in {{home}}: {LINKS}")),
    ],
)
def test_what_the_system_refuses_is_one_sentence(
    client, home, monkeypatch, number, said
):
    status, sentence = said

    def refusing(*_args, **_kwargs):
        raise OSError(number, os.strerror(number))

    monkeypatch.setattr(os, "mkdir", refusing)

    refused(make(client, home, "new"), status, sentence.format(home=home))
    assert not (home / "new").exists()


def test_a_folder_s_making_is_counted_and_refused_once_the_stop_has_begun(
    client, jobs, home, monkeypatch
):
    @contextlib.contextmanager
    def stopped():
        yield False

    monkeypatch.setattr(jobs, "operation", stopped)

    refused(make(client, home, "new"), 503, "the server is stopping")
    assert not (home / "new").exists()


@pytest.mark.parametrize(
    "sent",
    [
        pytest.param({"origin": "http://evil.example"}, id="another origin"),
        pytest.param({"sec-fetch-site": "cross-site"}, id="another site"),
    ],
)
def test_a_folder_asked_for_by_another_origin_is_not_made(client, home, sent):
    refused(make(client, home, "new", headers={**SENT, **sent}), 403, FOREIGN)
    assert not (home / "new").exists()


@pytest.mark.parametrize(
    "body",
    [
        pytest.param({"path": "/"}, id="no name"),
        pytest.param({"name": "new"}, id="no path"),
        pytest.param({"path": "/", "name": 3}, id="a name that is no text"),
        pytest.param({"path": "/", "name": "new", "mode": 7}, id="another field"),
    ],
)
def test_a_body_of_another_shape_is_refused(client, body):
    answer = client.post("/api/folders", headers=SENT, content=json.dumps(body))

    assert answer.status_code == 400


# -- no road of an AI program ---------------------------------------------------


def key():
    return ai.key(SECRET, "helper", tag_of("helper"))


def address():
    return f"/mcp/helper/{key()}"


def call(rid, tool, arguments):
    return {
        "jsonrpc": "2.0",
        "id": rid,
        "method": "tools/call",
        "params": {"name": tool, "arguments": arguments},
    }


def test_the_tools_an_ai_program_is_told_of_are_the_seventeen_without_a_new_one():
    told_of = [tool["name"] for tool in mcp_messages.described()]

    assert told_of == [tool.name for tool in TOOLS]
    assert told_of == [
        "list_commands",
        "describe_command",
        "check_settings",
        "launch_job",
        "run_job_again",
        "list_jobs",
        "get_job",
        "read_job_log",
        "stop_job",
        "rename_job",
        "list_job_files",
        "read_job_file",
        "list_files",
        "read_file",
        "make_folder",
        "list_projects",
        "location_status",
    ]


def told(answer):
    """A call's result at the address: its text, and whether it is an error."""
    assert answer.status_code == 200, answer.content
    found = answer.json()["result"]
    (content,) = found["content"]
    return content["text"], found["isError"]


def posted(client, message, path):
    return client.post(
        path,
        content=json.dumps(message).encode(),
        headers={"content-type": "application/json"},
    )


def through_private(private, tool, arguments):
    answer = private.post(
        "/call",
        json={
            "version": VERSION,
            "caller": "helper",
            "tool": tool,
            "arguments": arguments,
        },
    )
    return answer.status_code, answer.json()["error"]


@pytest.mark.parametrize("tool", ASKED)
def test_no_tool_of_that_name_answers_through_the_private_file_or_the_address(
    client, private, home, tool
):
    arguments = {"path": str(home), "name": "new"}

    at_address = posted(client, call(1, tool, arguments), address())
    through = private.post(
        "/call",
        json={
            "version": VERSION,
            "caller": "helper",
            "tool": tool,
            "arguments": arguments,
        },
    )

    assert (through.status_code, through.json()["error"]) == (
        404,
        f"there is no tool named {tool!r}",
    )
    assert at_address.json()["error"] == {
        "code": -32602,
        "message": f"Unknown tool: {tool}",
    }
    assert not (home / "new").exists()


def test_the_tools_that_list_a_job_s_files_reach_no_folder_outside_its_places(
    client, private, store, jobs, home
):
    job_id = jobs.launch(
        Launch(
            key="k1",
            project="default",
            location="here",
            app="imgtool",
            words=["resize"],
            version="1.2",
            given={"folder": "/f"},
        ),
        by="helper",
    ).job["id"]
    upward = {"job_id": job_id, "path": str(home)}
    asked = [
        ("list_job_files", upward, 400, RELATIVE),
        ("read_job_file", {**upward, "folder": "job"}, 400, RELATIVE),
    ]

    for number, (tool, arguments, status, sentence) in enumerate(asked):
        at_address = told(posted(client, call(number, tool, arguments), address()))
        assert through_private(private, tool, arguments) == (status, sentence)
        assert at_address == (sentence, True)


@pytest.mark.parametrize("method", ["GET", "POST"])
@pytest.mark.parametrize(
    "path",
    [
        "{address}/api/browse",
        "{address}/api/folders",
        "/mcp/api/browse",
        "/mcp/helper/api/folders",
        "/.well-known/api/browse",
    ],
)
def test_the_address_reaches_neither_route_by_any_path(client, home, method, path):
    answer = client.request(
        method,
        path.format(address=address()),
        params={"path": str(home)},
        headers={"content-type": "application/json"},
        content=json.dumps({"path": str(home), "name": "new"}).encode(),
    )

    assert answer.status_code == 404
    assert answer.json()["error"]["message"] == NOT_VALID
    assert not (home / "new").exists()


@pytest.mark.parametrize(
    "headers",
    [
        pytest.param({}, id="nothing"),
        pytest.param({"authorization": f"Bearer {key()}"}, id="the key as a bearer"),
        pytest.param({"cookie": f"{COOKIE}={key()}"}, id="the key as the cookie"),
    ],
)
def test_both_routes_are_refused_without_the_person_s_cookie(client, home, headers):
    sent = {**headers, "content-type": "application/json"}

    browsed = client.get("/api/browse", params={"path": str(home)}, headers=sent)
    made = make(client, home, "new", headers=sent)

    refused(browsed, 401, EXPIRED)
    refused(made, 401, EXPIRED)
    assert not (home / "new").exists()


def test_the_folders_route_takes_no_get(client, home):
    answer = client.get("/api/folders", params={"path": str(home)}, headers=HELD)

    assert answer.status_code == 405


@pytest.mark.parametrize(
    ("method", "path"), [("GET", "/api/browse"), ("POST", "/api/folders")]
)
def test_the_private_file_has_neither_route(private, home, method, path):
    answer = private.request(
        method, path, json={"path": str(home), "name": "new"}, params={"path": "/"}
    )

    assert answer.status_code == 404
    assert answer.json() == {"error": "Not Found", "text": "Not Found"}
    assert not (home / "new").exists()


def test_browse_without_path_and_unresolvable_home_refuses_cleanly(client, monkeypatch):
    import pwd  # noqa: PLC0415

    monkeypatch.delenv("HOME", raising=False)

    def missing(uid):
        raise KeyError(uid)

    monkeypatch.setattr(pwd, "getpwuid", missing)

    answer = ask(client)

    assert answer.status_code == 404
    assert "error" in answer.json()


def test_new_folder_succeeds_inside_write_execute_only_folder(tmp_path):
    if os.geteuid() == 0:
        pytest.skip("root reads every folder; this needs an account that is not root")
    if not hasattr(os, "O_PATH"):
        pytest.skip("requires O_PATH to open execute-only folders")
    parent = tmp_path / "dropoff"
    parent.mkdir()
    parent.chmod(0o300)
    try:
        target, already = files.new_folder(
            str(parent), "sub", Shut(Rule([]), lies_inside)
        )
        assert (target, already) == (str(parent / "sub"), False)
        assert (parent / "sub").is_dir()
    finally:
        parent.chmod(0o700)


def removed_level_by_level(fd, root):
    """Remove ``root`` and its chain of folders ``d``, deepest first; close ``fd``.

    ``fd`` holds a folder of the chain. The walk goes down from it to the
    deepest folder, then up by ``..``, removing each folder from the one above
    it, holding one descriptor at a time: a chain deeper than a path may be
    long is removed without recursion on every Python, where ``shutil.rmtree``
    recurses on 3.12.
    """
    folder = os.O_RDONLY | os.O_DIRECTORY
    top = root.stat()
    try:
        while True:
            try:
                below = os.open("d", folder, dir_fd=fd)
            except FileNotFoundError:
                break
            os.close(fd)
            fd = below
        while not os.path.samestat(os.fstat(fd), top):
            above = os.open("..", folder, dir_fd=fd)
            os.close(fd)
            fd = above
            os.rmdir("d", dir_fd=fd)
    finally:
        os.close(fd)
    root.rmdir()


def test_outside_handles_directories_deeper_than_path_max(tmp_path):
    root = tmp_path / "deep"
    root.mkdir()
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
    try:
        for _ in range(1450):
            os.mkdir("d", dir_fd=fd)
            nxt = os.open("d", os.O_RDONLY | os.O_DIRECTORY, dir_fd=fd)
            os.close(fd)
            fd = nxt
        chain = files._outside(fd, ".", str(root), Shut(Rule([]), lies_inside))
        assert len(chain) >= 1450
    finally:
        removed_level_by_level(fd, root)
    assert not root.exists()
