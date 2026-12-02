"""What is closed to AI programs: judged on what was opened, for reads and outputs."""

import contextlib
import errno
import json
import os
import pwd
import socket
import stat
import threading
from importlib import metadata
from pathlib import Path
from types import SimpleNamespace
from typing import Annotated

import pytest
from conftest import Clock, Fake, programs, tag_of, unreadable
from pydantic import BaseModel
from starlette.testclient import TestClient

from typantic import Output, _names
from typantic.description import describe
from typantic.server import ai, closed, overwrite, private
from typantic.server.ai_calls import Calls
from typantic.server.closed import Place, Rule
from typantic.server.files import ABSOLUTE, NAMED
from typantic.server.http import application, private_application
from typantic.server.jobs import Jobs, Launch
from typantic.server.store import Store
from typantic.server.tools import Refusal, Tools

VERSION = metadata.version(_names.PACKAGE)
TOKEN = "vQ3kT9xLr2mWb7nY0sPq4Hc8"
COOKIE = f"{_names.PACKAGE}_3f1c9a0b5e27"
SECRET = bytes(range(32))
ID = "20261117-140509-3fa2"
OTHER = "20261117-150000-0000"
META = {
    "io.modelcontextprotocol/protocolVersion": "2026-07-28",
    "io.modelcontextprotocol/clientCapabilities": {},
}
MODERN = {"mcp-protocol-version": "2026-07-28"}
KEPT = "holds the account's keys and sign-ins"
WHERE = "is closed to AI programs"


@pytest.fixture(scope="module")
def tools():
    return Tools()


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A home folder with a key in ``.ssh`` and photos, named by ``HOME`` alone."""
    made = tmp_path / "home"
    (made / ".ssh").mkdir(parents=True)
    (made / ".ssh" / "id_ed25519").write_text("KEY\n", encoding="utf-8")
    (made / "photos").mkdir()
    (made / "photos" / "p1.png").write_bytes(b"png")
    monkeypatch.setenv("HOME", str(made))
    for variable in (*closed.NAMED_BY, *(moving for moving, _ in closed.MOVED)):
        monkeypatch.delenv(variable, raising=False)
    return made


def project(store, name, roots, *, allowed=False):
    document = {
        "roots": [str(root) for root in roots],
        "locations": {"here": {"kind": "local"}},
        "ai_destructive": allowed,
    }
    (store.projects / f"{name}.json").write_text(json.dumps(document), "utf-8")


@pytest.fixture
def store(tmp_path, home, job):
    """A store with two jobs, holiday, open (its switch on), keys, and helper.

    The job ``ID`` has outputs at the home folder, inside its own folder, at
    the store, at the home's ``.ssh`` and at a folder not there inside it.
    """
    made = Store(tmp_path / "store")
    made.projects.mkdir(parents=True)
    made.jobs.mkdir()
    made.write_default()
    project(made, "holiday", [home])
    project(made, "open", [home], allowed=True)
    project(made, "keys", [home / ".ssh"])
    programs(made, "helper")
    outputs = {
        "home": str(home),
        "inside": str(made.jobs / ID / "out"),
        "store": str(made.root),
        "keys": str(home / ".ssh"),
        "spelled": str(home / "photos" / ".." / ".ssh"),
        "unmade": str(home / ".ssh" / "gone"),
    }
    folder = job(made.jobs, ID, outputs=outputs)
    (folder / "job.log").write_text("resized\n", encoding="utf-8")
    (folder / "out").mkdir()
    (folder / "out" / "p1.png.txt").write_text("p1.png: 800 px\n", encoding="utf-8")
    other = job(made.jobs, OTHER)
    (other / "job.log").write_text("another's\n", encoding="utf-8")
    return made


@pytest.fixture
def fake(store):
    return Fake(store.jobs)


@pytest.fixture
def jobs(store, tools, fake):
    return Jobs(store, tools, kinds={"local": fake}, clock=Clock(), every=None)


@pytest.fixture
def calls(tools, store, jobs):
    return Calls(tools, store, jobs, port=8800)


@pytest.fixture
def page(tools, store, jobs, calls):
    return TestClient(
        application(
            tools,
            store,
            jobs,
            calls=calls,
            secret=SECRET,
            token=TOKEN,
            cookie=COOKIE,
            machine="login1",
        ),
        base_url="http://127.0.0.1:8800",
    )


@pytest.fixture(params=["private file", "address"])
def use(request, page, calls, jobs):
    """Call a tool as helper through one of the two entrances an AI program has.

    The call answers its data, None where it is refused, and its text.
    """
    if request.param == "private file":
        door = TestClient(private_application(calls, jobs, closing=threading.Event()))

        def through_the_file(tool, arguments):
            answer = door.post(
                "/call",
                json={
                    "version": VERSION,
                    "caller": "helper",
                    "tool": tool,
                    "arguments": arguments,
                },
            )
            found = answer.json()
            return found.get("data") if answer.status_code == 200 else None, found[
                "text"
            ]

        return through_the_file
    key = ai.key(SECRET, "helper", tag_of("helper"))

    def at_the_address(tool, arguments):
        message = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": tool, "arguments": arguments, "_meta": META},
        }
        answer = page.post(
            f"/mcp/helper/{key}",
            content=json.dumps(message),
            headers={"content-type": "application/json", **MODERN},
        )
        found = answer.json()["result"]
        (content,) = found["content"]
        return found.get("structuredContent"), content["text"]

    return at_the_address


def shut(shown, path, why=KEPT):
    return f"{shown} {WHERE}: {path} {why}"


# -- a job's files, through its places ------------------------------------------


def test_a_closed_folder_is_named_in_its_parent_and_refused_by_the_job_tools(use, home):
    listed, _ = use("list_job_files", {"job_id": ID, "folder": "output:home"})
    listing = use(
        "list_job_files", {"job_id": ID, "folder": "output:home", "path": ".ssh"}
    )
    reading = use(
        "read_job_file",
        {"job_id": ID, "folder": "output:home", "path": ".ssh/id_ed25519"},
    )

    assert ".ssh" in [entry["name"] for entry in listed["entries"]]
    assert listing == (None, shut(".ssh", home / ".ssh"))
    assert reading == (None, shut(".ssh/id_ed25519", home / ".ssh"))


def test_a_closed_folder_is_refused_through_a_link_and_as_a_job_s_output_folder(
    use, home
):
    (home / "photos" / "k").symlink_to(home / ".ssh")

    linked = use(
        "read_job_file",
        {"job_id": ID, "folder": "output:home", "path": "photos/k/id_ed25519"},
    )
    output = use("list_job_files", {"job_id": ID, "folder": "output:keys"})
    spelled = use("list_job_files", {"job_id": ID, "folder": "output:spelled"})

    assert linked == (None, shut("photos/k/id_ed25519", home / ".ssh"))
    assert output == (None, shut("output:keys", home / ".ssh"))
    assert spelled == (None, shut("output:spelled", home / ".ssh"))


def test_a_job_s_own_folder_is_read_through_each_of_its_places(use, store):
    log, _ = use("read_job_file", {"job_id": ID, "folder": "job", "path": "job.log"})
    inside, _ = use(
        "read_job_file", {"job_id": ID, "folder": "output:inside", "path": "p1.png.txt"}
    )
    through, _ = use(
        "read_job_file",
        {"job_id": ID, "folder": "output:store", "path": f"jobs/{ID}/job.log"},
    )
    listed, _ = use("list_job_files", {"job_id": ID})

    assert log["text"] == through["text"] == "resized\n"
    assert inside["text"] == "p1.png: 800 px\n"
    assert "job.log" in [entry["name"] for entry in listed["entries"]]


def test_nothing_else_of_the_store_is_read_through_a_job_s_places(use, store):
    another = use(
        "read_job_file",
        {"job_id": ID, "folder": "output:store", "path": f"jobs/{OTHER}/job.log"},
    )
    projects = use(
        "list_job_files", {"job_id": ID, "folder": "output:store", "path": "projects"}
    )
    whole = use("list_job_files", {"job_id": ID, "folder": "output:store"})

    assert another == (None, shut(f"jobs/{OTHER}/job.log", store.jobs, closed.JOBS))
    assert projects == (None, shut("projects", store.projects, closed.PROJECTS))
    assert whole == (None, shut("output:store", store.root, closed.STORED))


def test_the_default_store_is_closed_beside_the_store_served(use, home):
    (home / f".{_names.PACKAGE}").mkdir()

    answer = use(
        "list_job_files",
        {"job_id": ID, "folder": "output:home", "path": f".{_names.PACKAGE}"},
    )

    assert answer == (
        None,
        shut(f".{_names.PACKAGE}", home / f".{_names.PACKAGE}", closed.DEFAULT),
    )


def test_a_closed_place_is_refused_to_list_files_and_read_file_by_any_name(use, home):
    (home / "photos" / "k").symlink_to(home / ".ssh")
    projects, _ = use("list_projects", {})
    (keys,) = [
        each["folders"] for each in projects["projects"] if each["project"] == "keys"
    ]
    listed, _ = use("list_files", {"path": str(home)})

    for path in (*keys, str(home / "photos" / "k"), f"{home}/photos/../.ssh"):
        shown = os.path.normpath(path)
        assert use("list_files", {"path": path}) == (None, shut(shown, home / ".ssh"))
    read = use("read_file", {"path": f"{home}/photos/k/id_ed25519"})

    assert ".ssh" in [entry["name"] for entry in listed["entries"]]
    assert read == (None, shut(f"{home}/photos/k/id_ed25519", home / ".ssh"))


BELOW = (".ssh/gone", ".ssh/gone/deeper", ".ssh/id_ed25519/inside")
"""Paths below the home's ``.ssh``: not there, deeper, and inside a file."""


@pytest.mark.parametrize("below", BELOW)
def test_a_path_below_a_closed_place_is_closed_whether_its_name_is_there_or_not(
    use, home, below
):
    path = str(home / below)
    folder = {"job_id": ID, "folder": "output:home", "path": below}
    before = sorted(str(each) for each in home.rglob("*"))

    answers = [
        use("list_files", {"path": path}),
        use("read_file", {"path": path}),
        use("list_job_files", folder),
        use("read_job_file", folder),
    ]
    made = use("make_folder", {"path": path, "name": "new"})

    assert (
        answers
        == [(None, shut(path, home / ".ssh"))] * 2
        + [(None, shut(below, home / ".ssh"))] * 2
    )
    assert made == (None, shut(path, home / ".ssh"))
    assert sorted(str(each) for each in home.rglob("*")) == before


def test_a_job_s_output_place_not_there_inside_a_closed_place_is_closed(use, home):
    listed = use("list_job_files", {"job_id": ID, "folder": "output:unmade"})
    read = use(
        "read_job_file", {"job_id": ID, "folder": "output:unmade", "path": "a.txt"}
    )

    assert listed == (None, shut("output:unmade", home / ".ssh"))
    assert read == (None, shut("a.txt", home / ".ssh"))


def test_a_path_below_proc_is_closed_whether_its_process_is_there_or_not(use):
    if not Path("/proc/self").exists():
        pytest.skip("this machine has no /proc")
    for path in ("/proc/self/gone", "/proc/self/environ/inside"):
        data, text = use("read_file", {"path": path})
        assert data is None
        assert text.startswith(f"{path} {WHERE}: /proc holds")


def test_a_path_not_there_outside_a_closed_place_is_not_there(use, home):
    path = str(home / "photos" / "gone" / "deeper")

    assert use("list_files", {"path": path}) == (None, f"{path} is not there")
    assert use("make_folder", {"path": path, "name": "new"}) == (
        None,
        f"{path} is not there",
    )
    assert use(
        "list_job_files",
        {"job_id": ID, "folder": "output:home", "path": "photos/gone"},
    ) == (None, "photos/gone is not there")


def test_a_path_gone_once_it_was_found_below_a_closed_place_is_closed(home, rule):
    for path in (home / ".ssh" / "gone", home / ".ssh" / "id_ed25519" / "inside"):
        assert refusal_of(path, rule) == (403, shut(path, home / ".ssh"))


def test_a_path_whose_nearest_entry_cannot_be_looked_at_is_not_there(
    home, rule, monkeypatch
):
    def unseen(_entry):
        raise PermissionError(errno.EACCES, os.strerror(errno.EACCES))

    monkeypatch.setattr(closed, "_located", unseen)

    assert closed.below(rule, home / ".ssh" / "gone") is None
    assert refusal_of(home / ".ssh" / "gone", rule) == (
        404,
        f"{home / '.ssh' / 'gone'} is not there",
    )


def told(entry):
    return entry["kind"], entry["size"], entry["modified"]


def test_a_link_to_a_closed_place_is_listed_by_its_name_alone(use, page, home):
    photos = home / "photos"
    (photos / "key").symlink_to(home / ".ssh" / "id_ed25519")
    (photos / "keys").symlink_to(home / ".ssh")
    (photos / "gone").symlink_to(home / "nowhere")
    (photos / "same").symlink_to(photos / "p1.png")
    place = {"job": ID, "place": "output:home", "path": "photos"}

    machine, _ = use("list_files", {"path": str(photos)})
    job, _ = use(
        "list_job_files", {"job_id": ID, "folder": "output:home", "path": "photos"}
    )
    person = page.get(
        "/api/files", params=place, headers={"cookie": f"{COOKIE}={TOKEN}"}
    ).json()

    for listed in (machine, job):
        named = {entry["name"]: entry for entry in listed["entries"]}
        assert list(named) == ["gone", "key", "keys", "p1.png", "same"]
        for name in ("gone", "key", "keys"):
            assert told(named[name]) == ("other", None, None)
        assert told(named["same"]) == told(named["p1.png"])
    shown = {entry["name"]: entry for entry in person["entries"]}
    assert list(shown) == ["keys", "gone", "key", "p1.png", "same"]
    assert (shown["key"]["kind"], shown["key"]["size"]) == ("file", 4)


def test_a_job_s_own_files_read_through_a_link_answer_as_not_there(use, store, home):
    folder = store.jobs / ID
    (folder / "job.log").unlink()
    for name in ("job.log", "job.settings.json", "job.result.json"):
        (folder / name).symlink_to(home / ".ssh" / "id_ed25519")

    job, _ = use("get_job", {"job_id": ID})
    tail, _ = use("read_job_log", {"job_id": ID})
    after, _ = use("read_job_log", {"job_id": ID, "after": 0})

    assert (job["settings"], job["result"]) == (None, None)
    assert (tail["size"], tail["text"]) == (0, "")
    assert (after["size"], after["text"]) == (0, "")


def test_a_job_s_log_that_is_no_regular_file_reads_as_none(use, store):
    folder = store.jobs / ID
    (folder / "job.log").unlink()
    os.mkfifo(folder / "job.log")
    (folder / "job.result.json").mkdir()

    job, _ = use("get_job", {"job_id": ID})
    tail, _ = use("read_job_log", {"job_id": ID})

    assert job["result"] is None
    assert (tail["size"], tail["text"]) == (0, "")


def test_a_job_s_own_files_are_read_where_they_are_files(use, store):
    folder = store.jobs / ID
    (folder / "job.settings.json").write_text('{"width": 800}', encoding="utf-8")
    (folder / "job.result.json").write_text('{"done": 1}', encoding="utf-8")

    job, _ = use("get_job", {"job_id": ID})
    tail, _ = use("read_job_log", {"job_id": ID})

    assert (job["settings"], job["result"]) == ({"width": 800}, {"done": 1})
    assert (tail["size"], tail["text"]) == (8, "resized\n")


def test_a_link_that_cannot_be_followed_is_not_reached(rule, home):
    link = home / "photos" / "gone"
    link.symlink_to(home / "nowhere")

    assert not closed.reached(rule, link, (home / "photos" / "p1.png").stat())


def test_a_file_of_proc_is_refused_to_read_file(use):
    if not Path("/proc/self/environ").exists():
        pytest.skip("this machine has no /proc")

    data, text = use("read_file", {"path": "/proc/self/environ"})

    assert data is None
    assert text.startswith(f"/proc/self/environ {WHERE}: /proc holds")


def test_the_person_s_page_lists_and_reads_a_closed_place_as_the_account_does(page):
    held = {"cookie": f"{COOKIE}={TOKEN}"}

    listed = page.get(
        "/api/files", params={"job": ID, "place": "output:keys"}, headers=held
    )
    read = page.get(
        "/api/file",
        params={"job": ID, "place": "output:home", "path": ".ssh/id_ed25519"},
        headers=held,
    )

    assert [entry["name"] for entry in listed.json()["entries"]] == ["id_ed25519"]
    assert read.content == b"KEY\n"


# -- the rule, on what was opened ------------------------------------------------


def judged(path, rule):
    """What lies at a path, resolved as a request resolves it, opened and judged."""
    found = closed.opened(Path(path).resolve(), str(path), rule)
    if found.descriptor is not None:
        os.close(found.descriptor)
    return found


def refusal_of(path, rule):
    with pytest.raises(Refusal) as refusal:
        judged(path, rule)
    return refusal.value.status, refusal.value.message


@pytest.fixture
def rule(home, tmp_path):
    return closed.at_start(tmp_path / "store", streams=())


def test_a_closed_place_is_refused_by_its_path_through_a_link_and_through_dots(
    home, rule
):
    (home / "photos" / "k").symlink_to(home / ".ssh")
    spelled = home / "photos" / ".." / ".ssh" / "id_ed25519"

    for path in (home / ".ssh", home / "photos" / "k" / "id_ed25519", spelled):
        assert refusal_of(path, rule) == (403, shut(path, home / ".ssh"))


def test_what_is_open_is_opened_and_what_is_neither_file_nor_folder_is_not(
    home, rule, monkeypatch
):
    os.mkfifo(home / "photos" / "pipe")
    held = socket.socket(socket.AF_UNIX)
    monkeypatch.chdir(home / "photos")
    held.bind("sock")
    try:
        pipe = judged(home / "photos" / "pipe", rule)
        bound = judged(home / "photos" / "sock", rule)
    finally:
        held.close()
    folder = judged(home / "photos", rule)
    picture = judged(home / "photos" / "p1.png", rule)

    assert (pipe.descriptor, bound.descriptor) == (None, None)
    assert folder.info.st_ino == (home / "photos").stat().st_ino
    assert picture.info.st_size == 3


def test_the_machine_s_root_is_opened_and_judged(rule):
    found = closed.opened(Path("/"), "/", rule)
    os.close(found.descriptor)

    assert found.info.st_ino == Path("/").stat().st_ino


def test_a_path_not_there_and_one_that_cannot_be_opened_are_refused(
    home, rule, monkeypatch
):
    missing = refusal_of(home / "gone", rule)
    opening = os.open

    def refusing(path, *args, **kwargs):
        if path == "p1.png":
            raise PermissionError(errno.EACCES, os.strerror(errno.EACCES))
        return opening(path, *args, **kwargs)

    monkeypatch.setattr(os, "open", refusing)

    assert missing == (404, f"{home / 'gone'} is not there")
    assert refusal_of(home / "photos" / "p1.png", rule) == (
        403,
        f"{home / 'photos' / 'p1.png'} cannot be read: {os.strerror(errno.EACCES)}",
    )


def test_a_name_swapped_for_a_link_after_it_was_resolved_is_refused(home, rule):
    (home / "photos" / "k").symlink_to(home / ".ssh")

    with pytest.raises(Refusal) as refusal:
        closed.opened(home / "photos" / "k", "k", rule)

    assert (refusal.value.status, refusal.value.message) == (
        403,
        f"k cannot be read: {os.strerror(errno.ELOOP)}",
    )


def test_a_folder_swapped_for_a_link_into_a_closed_place_after_it_was_resolved(
    home, rule
):
    sub = home / "photos" / "sub"
    sub.mkdir()
    (sub / "notes.txt").write_text("open\n", encoding="utf-8")
    real = (sub / "notes.txt").resolve()
    (home / ".ssh" / "sub").mkdir()
    (home / ".ssh" / "sub" / "notes.txt").write_text("closed\n", encoding="utf-8")
    sub.rename(home / "photos" / "moved")
    sub.symlink_to(home / ".ssh" / "sub")

    with pytest.raises(Refusal) as refusal:
        closed.opened(real, "notes.txt", rule)

    assert refusal.value.message == shut("notes.txt", home / ".ssh")


def case_folds(folder):
    (folder / "Folded").mkdir()
    return (folder / "fOLDED").exists()


def test_a_closed_folder_spelled_in_another_letter_case_is_that_folder(home, rule):
    if not case_folds(home):
        pytest.skip("this file system tells letter cases apart")

    assert refusal_of(home / ".SSH" / "id_ed25519", rule)[0] == 403


def test_a_key_folder_made_later_is_closed_and_one_renamed_keeps_its_identity(
    home, rule
):
    (home / ".aws").mkdir()
    (home / ".aws" / "credentials").write_text("[default]\n", encoding="utf-8")
    (home / ".ssh").rename(home / "old")

    assert refusal_of(home / ".aws" / "credentials", rule)[1] == shut(
        home / ".aws" / "credentials", home / ".aws"
    )
    assert refusal_of(home / "old" / "id_ed25519", rule)[1] == shut(
        home / "old" / "id_ed25519", home / ".ssh"
    )


def test_an_open_place_inside_a_closed_one_is_open_and_what_is_inside_it_closed(
    tmp_path,
):
    run = tmp_path / "run"
    (run / "media" / "disk" / "keys").mkdir(parents=True)
    (run / "media" / "disk" / "photo.png").write_bytes(b"png")
    (run / "socket").write_bytes(b"")
    keys = run / "media" / "disk" / "keys"
    made = Rule(
        [Place(run, "holds the running state"), Place(keys, KEPT)],
        opened=[run / "media"],
    )

    assert judged(run / "media" / "disk" / "photo.png", made).info.st_size == 3
    assert refusal_of(run / "socket", made)[1] == shut(
        run / "socket", run, "holds the running state"
    )
    assert refusal_of(keys, made)[1] == shut(keys, keys)


def test_the_machine_s_own_folders_are_closed_and_run_media_is_open(tmp_path):
    made = closed.at_start(tmp_path / "store", streams=())

    paths = {str(place.path) for place in made.places}

    assert {"/proc", "/sys", "/dev", "/run"} <= paths
    assert made.opened == (Path("/run/media"),)


@pytest.mark.parametrize("path", ["/proc/self/environ", "/proc/self/cmdline"])
def test_a_file_of_proc_is_refused_by_the_rule_not_by_its_size(rule, path):
    if not Path(path).exists():
        pytest.skip("this machine has no /proc")

    assert refusal_of(path, rule)[1].startswith(f"{path} {WHERE}: /proc holds")


def test_a_file_of_sys_is_refused_by_the_rule_not_by_its_size(rule):
    found = next(
        (
            Path(top, name)
            for top, _, names in os.walk("/sys/kernel")
            for name in names
            if os.access(Path(top, name), os.R_OK)
        ),
        None,
    )
    if found is None:
        pytest.skip("this machine has no readable file under /sys")

    assert refusal_of(found, rule)[1].startswith(f"{found} {WHERE}: /sys holds")


def test_run_media_is_read_where_it_is_there(rule):
    if not Path("/run/media").is_dir():
        pytest.skip("this machine has no /run/media")

    assert stat.S_ISDIR(judged("/run/media", rule).info.st_mode)


def test_a_device_is_refused_by_the_rule_and_not_opened_without_one():
    assert refusal_of("/dev/null", closed.at_start(Path("/nowhere")))[1] == (
        f"/dev/null {WHERE}: /dev holds the machine's devices"
    )
    assert judged("/dev/null", None).descriptor is None


def test_the_store_given_and_its_jobs_and_the_private_folder_are_closed(
    tmp_path, home, monkeypatch
):
    store = tmp_path / "elsewhere"
    (store / "jobs" / ID).mkdir(parents=True)
    (store / "projects").mkdir()
    monkeypatch.setattr(private, "ROOT", tmp_path)
    private.folder().mkdir()
    made = closed.at_start(store, streams=())

    assert refusal_of(store / "jobs" / ID, made)[1] == shut(
        store / "jobs" / ID, store / "jobs", closed.JOBS
    )
    assert refusal_of(store / "projects", made)[1] == shut(
        store / "projects", store / "projects", closed.PROJECTS
    )
    assert refusal_of(private.folder(), made)[1] == shut(
        private.folder(), private.folder(), closed.PRIVATE
    )


def test_the_file_the_server_s_output_goes_to_is_closed_and_a_pipe_is_no_file(
    tmp_path,
):
    log = tmp_path / "serve.log"
    reading, writing = os.pipe()
    with log.open("w") as output:
        made = closed.at_start(tmp_path / "store", streams=(output.fileno(), writing))
        broken = closed.at_start(tmp_path / "store", streams=(reading + 1000,))
    os.close(reading)
    os.close(writing)

    assert refusal_of(log, made) == (403, f"{log} {WHERE}: {closed.OUTPUT}")
    assert [place for place in made.places if place.path is None] == [
        Place(None, closed.OUTPUT, (log.stat().st_dev, log.stat().st_ino))
    ]
    assert all(place.path is not None for place in broken.places)


def test_the_key_places_lie_under_both_homes_the_config_folder_and_the_variables(
    tmp_path, home, monkeypatch
):
    config = tmp_path / "config"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config))
    monkeypatch.setenv("KUBECONFIG", f"{tmp_path / 'a'}{os.pathsep}{tmp_path / 'b'}")
    monkeypatch.setenv("NETRC", "~/netrc")
    entry = Path(pwd.getpwuid(os.getuid()).pw_dir)

    places = {
        place.path: place.why
        for place in closed.at_start(tmp_path / "store", streams=()).places
    }

    assert places[home / ".ssh"] == places[entry / ".ssh"] == KEPT
    assert places[home / ".claude.json"] == closed.ADDRESSES
    assert places[home / "Library" / "Application Support" / "Claude"] == (
        closed.ADDRESSES
    )
    assert places[config / "gh"] == KEPT
    assert places[config / "Claude"] == closed.ADDRESSES
    assert config / ".ssh" not in places
    assert (
        places[tmp_path / "a"]
        == places[tmp_path / "b"]
        == (f"{KEPT}, as KUBECONFIG names it")
    )
    assert places[home / "netrc"] == f"{KEPT}, as NETRC names it"


NAMED_NOW = (
    "CLAUDE_CONFIG_DIR",
    "CODEX_HOME",
    "GH_CONFIG_DIR",
    "CLOUDSDK_CONFIG",
    "RCLONE_CONFIG",
)
"""The variables of AI clients and tools that move where they keep keys."""


def test_the_cache_folder_s_places_lie_under_xdg_cache_home_too(
    tmp_path, home, monkeypatch
):
    cache = tmp_path / "cache"
    (cache / "huggingface").mkdir(parents=True)
    (cache / "huggingface" / "token").write_text("hf_x\n", encoding="utf-8")
    monkeypatch.setenv("XDG_CACHE_HOME", str(cache))

    made = closed.at_start(tmp_path / "store", streams=())
    places = {place.path: place.why for place in made.places}

    assert places[cache / "huggingface"] == KEPT
    assert places[home / ".cache" / "huggingface"] == KEPT
    assert cache / "gh" not in places
    assert refusal_of(cache / "huggingface" / "token", made) == (
        403,
        shut(cache / "huggingface" / "token", cache / "huggingface"),
    )


@pytest.mark.parametrize("variable", NAMED_NOW)
def test_the_clients_and_tools_own_variables_name_closed_places(
    tmp_path, home, monkeypatch, variable
):
    named = tmp_path / "elsewhere"
    named.mkdir()
    (named / "kept").write_text("secret\n", encoding="utf-8")
    monkeypatch.setenv(variable, str(named))

    made = closed.at_start(tmp_path / "store", streams=())

    assert variable in closed.NAMED_BY
    assert refusal_of(named / "kept", made) == (
        403,
        shut(named / "kept", named, f"{KEPT}, as {variable} names it"),
    )


USER_LEVEL = (
    ".claude.json",
    ".config/Claude/claude_desktop_config.json",
    "Library/Application Support/Claude/claude_desktop_config.json",
    ".cursor/mcp.json",
    ".copilot/mcp-config.json",
    ".codex/config.toml",
    ".gemini/settings.json",
)
"""Where under a home folder the AI clients that the document on AI programs
names keep the lines and addresses given to them for every project."""


@pytest.mark.parametrize("kept", USER_LEVEL)
def test_each_client_s_user_level_configuration_lies_in_a_closed_place(kept):
    assert any(
        kept == client or kept.startswith(f"{client}/") for client in closed.CLIENTS
    )


def test_an_account_without_an_entry_has_its_home_from_home_alone(
    tmp_path, home, monkeypatch
):
    def missing(_uid):
        raise KeyError(_uid)

    monkeypatch.setattr(pwd, "getpwuid", missing)
    monkeypatch.delenv("HOME")

    places = closed.at_start(tmp_path / "store", streams=()).places

    assert not any(place.why == KEPT for place in places)


def test_without_o_path_a_folder_is_opened_to_be_read_and_else_taken_by_its_path(
    home, rule, monkeypatch
):
    monkeypatch.setattr(closed, "_PASSED", None)
    read = judged(home / "photos" / "p1.png", rule)
    opening = os.open
    unread = {str(home / "photos"), "photos", ".."}

    def refusing(path, *args, **kwargs):
        if str(path) in unread:
            raise PermissionError(errno.EACCES, os.strerror(errno.EACCES))
        return opening(path, *args, **kwargs)

    monkeypatch.setattr(os, "open", refusing)
    below = judged(home / "photos" / "p1.png", rule)
    up = judged(home / ".ssh" / "id_ed25519", None)
    unread.clear()

    assert read.info.st_size == below.info.st_size == 3
    assert up.info.st_size == 4
    assert refusal_of(home / ".ssh" / "id_ed25519", rule)[0] == 403
    unread.add("..")
    assert refusal_of(home / ".ssh" / "id_ed25519", rule)[0] == 403


def test_a_folder_above_that_may_be_passed_through_but_not_read_is_passed(
    tmp_path, home, rule
):
    if os.geteuid() == 0:
        pytest.skip("root reads every folder; this needs an account that is not root")
    above = tmp_path / "above"
    (above / "below").mkdir(parents=True)
    (above / "below" / "notes.txt").write_text("north\n", encoding="utf-8")
    above.chmod(0o711)
    try:
        listed = judged(above / "below", rule)
        read = judged(above / "below" / "notes.txt", rule)
    finally:
        above.chmod(0o755)

    assert listed.info.st_ino == (above / "below").stat().st_ino
    assert read.info.st_size == 6


# -- where an AI program's launch writes ----------------------------------------


def launching(use, out, *, key="k1", project="holiday", overwrite=False):
    return use(
        "launch_job",
        {
            "command": "imgtool resize",
            "key": key,
            "project": project,
            "settings": {"folder": "/data/holiday", "out": out},
            "overwrite": overwrite,
        },
    )


@pytest.mark.parametrize(
    ("out", "why"),
    [
        ("{home}/.ssh/x", f"{WHERE}: {{home}}/.ssh {KEPT}"),
        ("{home}/.SSH/x", f"{WHERE}: {{home}}/.ssh {KEPT}"),
        ("{home}/.gnupg", f"{WHERE}: {{home}}/.gnupg {KEPT}"),
        ("{store}/x", f"{WHERE}: {{store}} {closed.STORED}"),
        ("../../x", closed.CLIMBS),
        ("..", closed.CLIMBS),
        ("job.json", closed.OWN),
        (".", closed.ITSELF),
        ("a/..", closed.ITSELF),
        ("", closed.ITSELF),
        ("$PWD", closed.ITSELF),
        ("${{PWD}}/job.json", closed.OWN),
        (f"$PWD/../{OTHER}/job.json", closed.CLIMBS),
        (f"${{{{PWD}}}}.bak/../{OTHER}/job.json", closed.CLIMBS),
        ("/$PWD/../../projects/default.json", closed.CLIMBS),
        ("//${{PWD}}/job.json", closed.OWN),
        ("./$PWD/../../../job.json", closed.BEHIND),
        ("out/${{PWD}}", closed.BEHIND),
    ],
)
@pytest.mark.parametrize(("project", "overwrite"), [("holiday", False), ("open", True)])
def test_an_ai_program_s_output_in_a_closed_place_is_refused_with_nothing_written(  # noqa: PLR0917
    use, jobs, store, home, out, why, project, overwrite
):
    out = out.format(home=home, store=store.root)
    why = why.format(home=home, store=store.root)

    answer = launching(use, out, project=project, overwrite=overwrite)

    assert answer == (None, f"out: {out} {why}")
    assert sorted(path.name for path in store.jobs.iterdir()) == [ID, OTHER]
    assert jobs._launching == {}
    assert jobs._writing == {}


def test_an_output_value_the_server_cannot_read_is_refused(use, store):
    answer = launching(use, {"to": "x"})

    assert answer == (None, f"out: {closed.UNREAD}")
    assert sorted(path.name for path in store.jobs.iterdir()) == [ID, OTHER]


@pytest.mark.parametrize("out", ["/dev/null", "out"])
def test_an_output_to_dev_null_and_one_inside_the_job_s_folder_are_launched(use, out):
    data, text = launching(use, out)

    assert data["job"]["state"] == "queued", text


def test_the_standard_output_and_error_are_outputs_a_launch_may_name(rule):
    for out in ("/dev/null", "/dev/stdout", "/dev/stderr"):
        closed.refuse_outputs(rule, DELIVERY, {"out": out}, None)


@pytest.mark.parametrize(
    "out", ["//dev/null", "/dev//null", "/dev/./null", "/dev/../dev/null"]
)
def test_another_spelling_of_dev_null_is_judged_where_it_lies(rule, out):
    assert outputs_refused(rule, {"out": out}) == (
        403,
        f"out: {out} {WHERE}: /dev {closed.SYSTEM[2][1]}",
    )


def test_dots_after_a_link_climb_from_where_the_link_leads(home, rule):
    link = home / "photos" / "deep"
    climbs = len(link.parts) - 1
    target = home / ".ssh" / Path(*["d"] * climbs)
    target.mkdir(parents=True)
    link.symlink_to(target)
    out = str(link) + "/.." * climbs + "/dev/null"

    assert os.path.normpath(out) == "/dev/null"
    assert outputs_refused(rule, {"out": out}) == (
        403,
        f"out: {out} {WHERE}: {home / '.ssh'} {KEPT}",
    )


def test_an_ai_program_s_tilde_output_is_judged_where_the_home_puts_it(
    use, store, home
):
    refused = launching(use, "~/.ssh/authorized_keys")
    data, text = launching(use, "~/photos/small", key="k2")

    assert refused == (
        None,
        f"out: ~/.ssh/authorized_keys {WHERE}: {home / '.ssh'} {KEPT}",
    )
    assert data["job"]["state"] == "queued", text


def test_a_tilde_path_is_judged_for_another_account_and_at_a_run_again(
    rule, home, store, monkeypatch
):
    def getpwnam(name):
        if name == "ana":
            return SimpleNamespace(pw_dir=str(home))
        raise KeyError(name)

    monkeypatch.setattr(pwd, "getpwnam", getpwnam)
    folder = store.jobs / ID

    assert outputs_refused(rule, {"out": "~ana/.ssh/x"}) == (
        403,
        f"out: ~ana/.ssh/x {WHERE}: {home / '.ssh'} {KEPT}",
    )
    assert outputs_refused(rule, {"out": "~/.gnupg"}, folder)[1] == (
        f"out: ~/.gnupg {WHERE}: {home / '.gnupg'} {KEPT}"
    )
    closed.refuse_outputs(rule, DELIVERY, {"out": "~nobody-at-all/.ssh/x"}, None)
    closed.refuse_outputs(rule, DELIVERY, {"out": "~/photos/new"}, folder)


@pytest.mark.parametrize("name", ["JOB.json", "Job.Log", "JOB.settings.json"])
def test_a_job_s_own_file_in_another_letter_case_is_refused_at_a_launch_and_again(
    rule, store, name
):
    folder = store.jobs / ID

    assert outputs_refused(rule, {"out": name}) == (403, f"out: {name} {closed.OWN}")
    assert outputs_refused(rule, {"out": name}, folder) == (
        403,
        f"out: {name} {closed.OWN}",
    )


def test_an_existing_own_file_in_another_letter_case_is_refused_at_a_run_again(
    rule, store
):
    folder = store.jobs / ID
    (folder / "JOB.LOG").write_text("as a file system that ignores case\n", "utf-8")

    assert outputs_refused(rule, {"out": "JOB.LOG"}, folder) == (
        403,
        f"out: JOB.LOG {closed.OWN}",
    )


@pytest.mark.parametrize(
    "out",
    [
        "$HOME/.ssh/authorized_keys",
        "${HOME}/.ssh/x",
        "$KEYS/x",
        "$TOP/.ssh",
        "~/.ssh/$SUB",
    ],
)
def test_an_output_written_with_a_variable_is_judged_where_the_environment_puts_it(
    rule, store, home, monkeypatch, out
):
    monkeypatch.setenv("KEYS", str(home / ".ssh"))
    monkeypatch.setenv("TOP", "~")
    monkeypatch.setenv("SUB", "x")
    said = (403, f"out: {out} {WHERE}: {home / '.ssh'} {KEPT}")

    assert outputs_refused(rule, {"out": out}) == said
    assert outputs_refused(rule, {"out": out}, store.jobs / ID) == said


def test_an_ai_program_s_variable_output_is_refused_and_an_open_one_launched(use, home):
    refused = launching(use, "$HOME/.ssh/authorized_keys")
    data, text = launching(use, "${HOME}/photos/small", key="k2")
    unset, said = launching(use, "$NO_SUCH_VARIABLE_AT_ALL/.ssh", key="k3")

    assert refused == (
        None,
        f"out: $HOME/.ssh/authorized_keys {WHERE}: {home / '.ssh'} {KEPT}",
    )
    assert data["job"]["state"] == "queued", text
    assert unset["job"]["state"] == "queued", said


def test_the_person_s_launch_into_a_closed_place_runs_as_before(jobs, home):
    request = Launch.model_validate(
        {
            "key": "k1",
            "project": "holiday",
            "location": "here",
            "app": "imgtool",
            "words": ["resize"],
            "version": "1.2",
            "given": {"folder": "/data/holiday", "out": str(home / ".ssh" / "new")},
        }
    )

    assert jobs.launch(request, by=None).job["state"] == "queued"


class Part(BaseModel):
    report: Annotated[Path, Output()] = Path("report.txt")


class Delivery(BaseModel):
    out: Annotated[Path, Output()] = Path("out")
    frames: Annotated[list[Path], Output()] = []
    part: Part = Part()


DELIVERY = describe(Delivery)


def outputs_refused(rule, given, folder=None):
    with pytest.raises(Refusal) as refusal:
        closed.refuse_outputs(rule, DELIVERY, given, folder)
    return refusal.value.status, refusal.value.message


def test_a_list_is_judged_path_by_path_and_a_value_that_is_no_text_refused(home, rule):
    given = {
        "frames": [str(home / "a.png"), str(home / ".ssh" / "b.png"), 7],
        "part": {"report": {"nested": True}},
    }

    assert outputs_refused(rule, given) == (
        403,
        (
            f"frames[2]: {closed.UNREAD}; part.report: {closed.UNREAD}; frames[1]: "
            f"{home / '.ssh' / 'b.png'} {WHERE}: {home / '.ssh'} {KEPT}"
        ),
    )
    closed.refuse_outputs(rule, DELIVERY, {"frames": [str(home / "a.png")]}, None)


def test_the_walk_names_what_it_cannot_read_and_passes_a_null_over():
    found, unread = overwrite.walked(
        DELIVERY, {"out": None, "frames": ["a", None], "part": {"report": 3}}
    )

    assert found == [("frames[0]", "a", False)]
    assert unread == ["frames[1]", "part.report"]


def test_at_a_run_again_a_relative_output_is_judged_by_what_its_links_reach(
    home, rule, store
):
    folder = store.jobs / ID
    (folder / "keys").symlink_to(home / ".ssh")

    def refused_at(value):
        return outputs_refused(rule, {"out": value}, folder)[1]

    assert refused_at("keys/x") == f"out: keys/x {WHERE}: {home / '.ssh'} {KEPT}"
    assert refused_at(".") == f"out: . {closed.ITSELF}"
    assert refused_at("job.json") == f"out: job.json {closed.OWN}"
    assert refused_at("job.new") == f"out: job.new {closed.OWN}"
    assert refused_at("../x") == (f"out: ../x {WHERE}: {store.jobs} {closed.JOBS}")
    assert refused_at(str(folder / "job.log")) == (
        f"out: {folder / 'job.log'} {closed.OWN}"
    )
    closed.refuse_outputs(rule, DELIVERY, {"out": "out/new/x"}, folder)
    closed.refuse_outputs(rule, DELIVERY, {"out": str(folder / "sub")}, folder)


def test_a_folder_that_would_be_a_closed_place_is_refused_in_either_case(home, rule):
    (home / ".ssh").rename(home / "away")

    assert outputs_refused(rule, {"out": str(home / ".Ssh" / "x")})[1] == (
        f"out: {home / '.Ssh' / 'x'} {WHERE}: {home / '.ssh'} {KEPT}"
    )
    assert outputs_refused(rule, {"out": str(home / ".config" / "gh" / "x")})[1] == (
        f"out: {home / '.config' / 'gh' / 'x'} {WHERE}: {home / '.config' / 'gh'} "
        f"{KEPT}"
    )


def test_an_output_whose_path_cannot_be_followed_or_looked_at_is_refused(
    rule, home, monkeypatch
):
    unfollowed = outputs_refused(rule, {"out": "/a\0b"})[1]
    status = os.stat

    def refusing(path, *args, **kwargs):
        if path == "photos":
            raise PermissionError(errno.EACCES, os.strerror(errno.EACCES))
        return status(path, *args, **kwargs)

    monkeypatch.setattr(os, "stat", refusing)

    assert unfollowed == f"out: /a\0b {closed.UNFOLLOWED}"
    assert outputs_refused(rule, {"out": str(home / "photos")})[1] == (
        f"out: {home / 'photos'} cannot be looked at: {os.strerror(errno.EACCES)}"
    )


def test_an_output_at_the_root_or_under_a_folder_not_there_is_judged_there(rule):
    closed.refuse_outputs(rule, DELIVERY, {"out": "/"}, None)
    closed.refuse_outputs(rule, DELIVERY, {"out": "/not-there-at-all/x"}, None)


# -- a folder an AI program makes -----------------------------------------------


def test_an_ai_program_makes_a_folder_and_one_there_is_answered_as_it_is(use, home):
    made = use("make_folder", {"path": str(home / "photos"), "name": "may"})
    again = use("make_folder", {"path": f"{home}/photos/./", "name": "may"})

    assert made[0] == {"path": str(home / "photos" / "may"), "already_there": False}
    assert again[0] == {"path": str(home / "photos" / "may"), "already_there": True}
    assert (home / "photos" / "may").is_dir()


@pytest.mark.parametrize(
    ("asked", "status_text"),
    [
        ({"path": "photos", "name": "may"}, ABSOLUTE),
        ({"path": "{home}", "name": ""}, NAMED),
        ({"path": "{home}", "name": "."}, NAMED),
        ({"path": "{home}", "name": ".."}, NAMED),
        ({"path": "{home}", "name": "a/b"}, NAMED),
        ({"path": "{home}", "name": "a\\b"}, NAMED),
        ({"path": "{home}", "name": "a\nb"}, NAMED),
        ({"path": "{home}/gone", "name": "may"}, "{home}/gone is not there"),
        (
            {"path": "{home}/photos", "name": "p1.png"},
            "{home}/photos/p1.png is there and is not a folder",
        ),
    ],
)
def test_a_folder_an_ai_program_may_not_make_so_is_refused_as_the_page_s(
    use, home, asked, status_text
):
    before = sorted(path.name for path in home.rglob("*"))
    given = {key: value.format(home=home) for key, value in asked.items()}

    answer = use("make_folder", given)

    assert answer == (None, status_text.format(home=home))
    assert sorted(path.name for path in home.rglob("*")) == before


def test_no_folder_is_made_in_a_closed_place_directly_or_through_a_link(use, home):
    (home / "photos" / "k").symlink_to(home / ".ssh")

    direct = use("make_folder", {"path": str(home / ".ssh"), "name": "new"})
    linked = use("make_folder", {"path": str(home / "photos" / "k"), "name": "new"})

    assert direct == (None, shut(home / ".ssh", home / ".ssh"))
    assert linked == (None, shut(home / "photos" / "k", home / ".ssh"))
    assert sorted(path.name for path in (home / ".ssh").iterdir()) == ["id_ed25519"]


def test_no_folder_is_made_in_the_store_nor_in_a_job_s_folder(use, store):
    for folder, place, why in (
        (store.root, store.root, closed.STORED),
        (store.projects, store.projects, closed.PROJECTS),
        (store.jobs / ID, store.jobs, closed.JOBS),
    ):
        answer = use("make_folder", {"path": str(folder), "name": "new"})
        assert answer == (None, shut(folder, place, why))
        assert not (folder / "new").exists()


@pytest.mark.parametrize(
    ("name", "place"), [(".ssh", ".ssh"), (".SSH", ".ssh"), (".netrc", ".netrc")]
)
def test_no_folder_is_made_that_would_be_a_closed_place(use, home, name, place):
    (home / ".ssh").rename(home / "keys")

    answer = use("make_folder", {"path": str(home), "name": name})

    assert answer == (None, shut(home / name, home / place))
    assert not (home / name).exists()


@pytest.mark.parametrize(
    ("number", "said"),
    [
        (errno.EACCES, "{home} does not let the server's account make a folder"),
        (errno.EROFS, "{home} lies on a file system that is read only"),
        (errno.ENOSPC, "{home} has no space left for a folder"),
        (
            errno.EMLINK,
            f"no folder new is made in {{home}}: {os.strerror(errno.EMLINK)}",
        ),
    ],
)
def test_what_the_system_refuses_an_ai_program_s_folder_is_one_sentence(
    use, home, monkeypatch, number, said
):
    def refusing(*_args, **_kwargs):
        raise OSError(number, os.strerror(number))

    monkeypatch.setattr(os, "mkdir", refusing)

    assert use("make_folder", {"path": str(home), "name": "new"}) == (
        None,
        said.format(home=home),
    )


def test_an_ai_program_s_folder_is_counted_and_refused_once_the_stop_has_begun(
    use, jobs, home, monkeypatch
):
    @contextlib.contextmanager
    def stopped():
        yield False

    monkeypatch.setattr(jobs, "operation", stopped)

    assert use("make_folder", {"path": str(home), "name": "new"}) == (
        None,
        "the server is stopping",
    )
    assert not (home / "new").exists()


def test_symlinks_inside_proc_and_closed_folders_are_refused_before_following(
    use, home, rule
):
    escape_dir = home / ".ssh" / "escape_dir"
    escape_file = home / ".ssh" / "escape_file"
    escape_dir.symlink_to(home / "photos")
    escape_file.symlink_to(home / "photos" / "p1.png")
    chain = home / "photos" / "via_ssh"
    chain.symlink_to(escape_file)
    sub = home / ".ssh" / "sub"
    sub.mkdir()

    assert use("list_files", {"path": str(escape_dir)}) == (
        None,
        shut(escape_dir, home / ".ssh"),
    )
    assert use("read_file", {"path": str(escape_file)}) == (
        None,
        shut(escape_file, home / ".ssh"),
    )
    assert use("make_folder", {"path": str(escape_dir), "name": "new"}) == (
        None,
        shut(escape_dir, home / ".ssh"),
    )
    assert use(
        "list_job_files",
        {"job_id": ID, "folder": "output:home", "path": ".ssh/escape_dir"},
    ) == (None, shut(".ssh/escape_dir", home / ".ssh"))
    assert use(
        "read_job_file",
        {"job_id": ID, "folder": "output:home", "path": ".ssh/escape_file"},
    ) == (None, shut(".ssh/escape_file", home / ".ssh"))
    assert outputs_refused(rule, {"out": str(escape_dir / "out.txt")}) == (
        403,
        f"out: {escape_dir / 'out.txt'} {WHERE}: {home / '.ssh'} {KEPT}",
    )
    assert not closed.reached(rule, chain, (home / "photos" / "p1.png").stat())
    assert outputs_refused(rule, {"out": f"{sub}/../../photos/out.txt"})[0] == 403
    assert outputs_refused(
        rule, {"out": f"{home}/photos/missing/../../.ssh/out.txt"}
    ) == (
        403,
        (
            f"out: {home}/photos/missing/../../.ssh/out.txt {WHERE}: "
            f"{home / '.ssh'} {KEPT}"
        ),
    )
    assert not (home / "photos" / "new").exists()

    if Path("/proc/self").exists():
        with (home / "photos" / "p1.png").open("rb") as opened:
            proc_paths = (
                "/proc/self/cwd",
                "/proc/self/exe",
                "/proc/self/root",
                "/proc/99999999/root",
                f"/proc/self/fd/{opened.fileno()}",
            )
            for path in proc_paths:
                data, text = use("list_files", {"path": path})
                assert data is None
                assert text.startswith(f"{path} {WHERE}: /proc holds"), path
                rdata, rtext = use("read_file", {"path": path})
                assert rdata is None
                assert rtext.startswith(f"{path} {WHERE}: /proc holds"), path


def test_dangling_symlinks_at_closed_paths_are_refused(use, home, rule):
    (home / ".ssh").rename(home / "moved_ssh")
    (home / ".ssh").symlink_to(home / "photos" / "dangling_ssh")
    (home / ".netrc").symlink_to(home / "photos" / "dangling_netrc")
    (home / ".config").symlink_to(home / "photos" / "dangling_config")

    assert outputs_refused(rule, {"out": str(home / ".netrc")}) == (
        403,
        f"out: {home / '.netrc'} {WHERE}: {home / '.netrc'} {KEPT}",
    )
    assert outputs_refused(rule, {"out": str(home / ".ssh" / "authorized_keys")}) == (
        403,
        f"out: {home / '.ssh' / 'authorized_keys'} {WHERE}: {home / '.ssh'} {KEPT}",
    )
    assert outputs_refused(
        rule, {"out": str(home / ".config" / "gh" / "hosts.yml")}
    ) == (
        403,
        (
            f"out: {home / '.config' / 'gh' / 'hosts.yml'} {WHERE}: "
            f"{home / '.config' / 'gh'} {KEPT}"
        ),
    )
    assert outputs_refused(rule, {"out": f"{home}/.config/other/../gh/hosts.yml"}) == (
        403,
        (
            f"out: {home}/.config/other/../gh/hosts.yml {WHERE}: "
            f"{home / '.config' / 'gh'} {KEPT}"
        ),
    )
    assert use("make_folder", {"path": str(home / ".ssh"), "name": "sub"}) == (
        None,
        shut(home / ".ssh", home / ".ssh"),
    )
    assert use("list_files", {"path": str(home / ".netrc")}) == (
        None,
        shut(home / ".netrc", home / ".netrc"),
    )
    assert use("read_file", {"path": str(home / ".netrc")}) == (
        None,
        shut(home / ".netrc", home / ".netrc"),
    )


def test_a_symlinked_store_still_allows_writing_inside_its_opened_job_folder(
    tmp_path,
):
    real_store = tmp_path / "real_store"
    job_dir = real_store / "jobs" / ID
    job_dir.mkdir(parents=True)
    linked_store = tmp_path / "linked_store"
    linked_store.symlink_to(real_store)
    linked_rule = closed.at_start(linked_store, streams=())
    linked_job = linked_store / "jobs" / ID

    closed.refuse_outputs(linked_rule, DELIVERY, {"out": "out/new.txt"}, linked_job)
    assert (
        outputs_refused(
            linked_rule, {"out": str(linked_store / "projects" / "p.json")}, linked_job
        )[0]
        == 403
    )


def test_the_folder_a_linked_projects_leads_to_is_closed_like_the_store(tmp_path):
    kept = tmp_path / "disk" / "kept-projects"
    kept.mkdir(parents=True)
    (kept / "default.json").write_text("{}", encoding="utf-8")
    store = tmp_path / "store"
    (store / "jobs" / ID).mkdir(parents=True)
    (store / "projects").symlink_to(kept)
    linked_rule = closed.at_start(store, streams=())

    for path in (kept, kept / "default.json", store / "projects" / "default.json"):
        status, message = refusal_of(path, linked_rule)
        assert (status, message.rpartition(": ")[2]) == (
            403,
            f"{store / 'projects'} {closed.PROJECTS}",
        )
    status, message = outputs_refused(
        linked_rule, {"out": str(kept / "default.json")}, store / "jobs" / ID
    )
    assert status == 403
    assert closed.PROJECTS in message


def test_a_symlink_loop_output_is_refused_as_unfollowed(home, rule):
    loop_a = home / "photos" / "loop_a"
    loop_b = home / "photos" / "loop_b"
    loop_a.symlink_to(loop_b)
    loop_b.symlink_to(loop_a)

    assert outputs_refused(rule, {"out": str(loop_a)}) == (
        403,
        f"out: {loop_a} {closed.UNFOLLOWED}",
    )


def test_make_folder_refuses_existing_symlink_into_closed_place_as_closed(use, home):
    (home / "photos" / "key_link").symlink_to(home / ".ssh" / "id_ed25519")
    (home / "photos" / "gone_link").symlink_to(home / ".ssh" / "gone")

    for name in ("key_link", "gone_link"):
        assert use("make_folder", {"path": str(home / "photos"), "name": name}) == (
            None,
            shut(home / "photos" / name, home / ".ssh"),
        )


def test_walk_without_o_path_and_root_boundary_cases(tmp_path, home, rule, monkeypatch):
    if os.geteuid() == 0:
        pytest.skip("root reads every folder; this needs an account that is not root")
    above = tmp_path / "pass_only"
    (above / "sub").mkdir(parents=True)
    (above / "sub" / "note.txt").write_text("ok\n", encoding="utf-8")
    (above / "link").symlink_to("sub/note.txt")
    monkeypatch.setattr(closed, "_PASSED", None)
    above.chmod(0o111)
    try:
        through_link = closed.walk(rule, above / "link")
        climbed = closed.walk(rule, above / ".." / "pass_only" / "sub")
    finally:
        above.chmod(0o755)

    assert isinstance(through_link, closed.Walked)
    assert through_link.real == (above / "sub" / "note.txt").resolve()
    assert isinstance(climbed, closed.Walked)
    assert climbed.real == (above / "sub").resolve()
    root_up = closed.walk(rule, Path("/../not-there-at-all"))
    assert isinstance(root_up, closed.Walked)
    assert root_up.real == Path("/")
    assert root_up.missing == ["not-there-at-all"]
    assert closed.below(rule, Path("/not-there-at-all")) is None


def test_without_o_path_a_walk_passes_a_folder_it_may_not_read_by_its_path(
    tmp_path, rule, monkeypatch
):
    above = tmp_path / "pass_only"
    (above / "sub").mkdir(parents=True)
    (above / "sub" / "note.txt").write_text("ok\n", encoding="utf-8")
    (above / "link").symlink_to("sub/note.txt")
    monkeypatch.setattr(closed, "_PASSED", None)
    unreadable(monkeypatch, above, 0o111)

    with pytest.raises(PermissionError):
        os.close(os.open(above, os.O_RDONLY | os.O_DIRECTORY))
    through_link = closed.walk(rule, above / "link")
    climbed = closed.walk(rule, above / ".." / "pass_only" / "sub")

    assert isinstance(through_link, closed.Walked)
    assert (through_link.real, through_link.missing) == (above / "sub" / "note.txt", [])
    assert isinstance(climbed, closed.Walked)
    assert (climbed.real, climbed.missing) == (above / "sub", [])


def test_a_walk_climbs_no_higher_than_the_machine_s_root(rule):
    found = closed.walk(rule, Path("/../not-there-at-all"))
    root = closed.walk(rule, Path("/"))

    assert isinstance(found, closed.Walked)
    assert isinstance(root, closed.Walked)
    assert (found.real, found.missing) == (Path("/"), ["not-there-at-all"])
    assert found.chain == root.chain


def test_files_walk_edge_cases_and_toctou_swap_in_new_folder(
    use, home, store, rule, monkeypatch
):
    from typantic.server.files import Shut, listed, new_folder  # noqa: PLC0415

    # Machine listing without a rule resolves existing and refuses missing paths.
    plain = listed(str(home / "photos"), None)
    assert plain.folder is True
    with pytest.raises(Refusal) as missing:
        listed(str(home / "missing-dir"), None)
    assert missing.value.status == 404

    # Job places under a rule: missing open place, symlink loop, and outside link.
    (home / "photos" / "loop_a").symlink_to(home / "photos" / "loop_b")
    (home / "photos" / "loop_b").symlink_to(home / "photos" / "loop_a")
    (store.jobs / ID / "outside").symlink_to(home / "photos")
    assert use(
        "list_job_files",
        {"job_id": ID, "folder": "output:home", "path": "photos/loop_a"},
    ) == (None, "photos/loop_a is not there")
    assert use(
        "list_job_files",
        {"job_id": ID, "folder": "job", "path": "outside"},
    ) == (None, "outside is outside the place")

    inside = store.jobs / ID / "out"
    (inside / "p1.png.txt").unlink()
    inside.rmdir()
    assert use("list_job_files", {"job_id": ID, "folder": "output:inside"}) == (
        None,
        f"inside: {inside} is not there",
    )

    # Concurrent swap into a closed folder between walk() and os.open() in new_folder.
    swapped = home / "photos" / "swapped"
    swapped.mkdir()
    real_open = os.open

    def swap_on_open(path, *args, **kwargs):
        if path == str(swapped):
            swapped.rmdir()
            swapped.symlink_to(home / ".ssh")
        return real_open(path, *args, **kwargs)

    monkeypatch.setattr(os, "open", swap_on_open)
    with pytest.raises(Refusal) as raced:
        new_folder(str(swapped), "new", Shut(rule, closed.refusal, named=True))
    assert (raced.value.status, raced.value.message) == (
        403,
        shut(swapped, home / ".ssh"),
    )
    assert not (home / ".ssh" / "new").exists()


def test_make_folder_and_outputs_refuse_normpath_bypasses_via_enotdir_eloop_or_link(
    use, home, rule
):
    escape_dir = home / ".ssh" / "escape_dir"
    escape_dir.symlink_to(home / "photos")
    loop_a = home / "photos" / "loop_a"
    loop_b = home / "photos" / "loop_b"
    loop_a.symlink_to(loop_b)
    loop_b.symlink_to(loop_a)
    jump = home / "photos" / "jump"
    jump.symlink_to(home / "photos")

    for raw in (
        f"{home}/photos/p1.png/../../.ssh/escape_dir",
        f"{home}/photos/loop_a/../../.ssh/escape_dir",
        f"{home}/photos/jump/../../.ssh/escape_dir",
    ):
        assert use("make_folder", {"path": raw, "name": "new"}) == (
            None,
            shut(escape_dir, home / ".ssh"),
        )
    assert not (home / "photos" / "new").exists()

    # Non-folder / missing names inside .ssh reached after ENOTDIR/.. stay 403 closed.
    for tail in ("id_ed25519", "no_such_key"):
        raw = f"{home}/photos/p1.png/../../.ssh/{tail}"
        assert use("make_folder", {"path": raw, "name": "new"}) == (
            None,
            shut(home / ".ssh" / tail, home / ".ssh"),
        )

    # Dangling closed path reached after ENOTDIR/.. stays 403 closed.
    (home / ".netrc").symlink_to(home / "photos" / "dangling_netrc")
    assert use(
        "make_folder",
        {"path": f"{home}/photos/p1.png/../../.netrc", "name": "sub"},
    ) == (None, shut(home / ".netrc", home / ".netrc"))

    # Lexical normpath landing in .ssh despite open symlink/.. is refused.
    assert outputs_refused(rule, {"out": f"{jump}/../../.ssh/out.txt"}) == (
        403,
        f"out: {jump}/../../.ssh/out.txt {WHERE}: {home / '.ssh'} {KEPT}",
    )
    # Output path whose lexical normpath stays open is still allowed.
    closed.refuse_outputs(rule, DELIVERY, {"out": f"{jump}/../p1.png"}, None)

    if Path("/proc/self").exists():
        climb = "/.." * (len((home / "photos" / "p1.png").parts) + 2)
        for proc_path in (
            "/proc/self/cwd",
            "/proc/self/environ",
            "/proc/99999999/root",
        ):
            data, text = use(
                "make_folder",
                {"path": f"{home}/photos/p1.png{climb}{proc_path}", "name": "new"},
            )
            assert data is None
            assert text.startswith(f"{proc_path} {WHERE}: /proc holds"), proc_path


def test_only_kubeconfig_splits_on_pathsep_and_single_path_variables_keep_colons(
    tmp_path, home, monkeypatch
):
    creds_dir = tmp_path / "a:b"
    creds_dir.mkdir()
    creds = creds_dir / "creds.json"
    creds.write_text('{"secret": true}\n', encoding="utf-8")
    netrc_dir = tmp_path / "c:d"
    netrc_dir.mkdir()
    netrc = netrc_dir / "netrc"
    netrc.write_text("machine example\n", encoding="utf-8")
    kube_a = tmp_path / "kube_a"
    kube_b = tmp_path / "kube_b"
    kube_a.write_text("a\n", encoding="utf-8")
    kube_b.write_text("b\n", encoding="utf-8")
    monkeypatch.setenv("GOOGLE_APPLICATION_CREDENTIALS", str(creds))
    monkeypatch.setenv("NETRC", str(netrc))
    monkeypatch.setenv("KUBECONFIG", f"{kube_a}{os.pathsep}{kube_b}")

    made = closed.at_start(tmp_path / "store", streams=())
    places = {place.path: place.why for place in made.places}

    assert places[creds] == f"{KEPT}, as GOOGLE_APPLICATION_CREDENTIALS names it"
    assert places[netrc] == f"{KEPT}, as NETRC names it"
    assert places[kube_a] == places[kube_b] == f"{KEPT}, as KUBECONFIG names it"
    assert refusal_of(creds, made) == (
        403,
        shut(creds, creds, f"{KEPT}, as GOOGLE_APPLICATION_CREDENTIALS names it"),
    )
    assert refusal_of(netrc, made) == (
        403,
        shut(netrc, netrc, f"{KEPT}, as NETRC names it"),
    )


def test_default_store_under_passwd_home_is_closed_when_home_differs(
    tmp_path, home, monkeypatch
):
    entry_home = tmp_path / "account_home"
    default_store = entry_home / _names.STORE
    default_store.mkdir(parents=True)
    (default_store / "ai.json").write_text("{}\n", encoding="utf-8")
    monkeypatch.setattr(
        pwd,
        "getpwuid",
        lambda _uid: SimpleNamespace(pw_dir=str(entry_home)),
    )

    made = closed.at_start(tmp_path / "other_store", streams=())

    assert refusal_of(default_store / "ai.json", made) == (
        403,
        shut(default_store / "ai.json", default_store, closed.DEFAULT),
    )
    assert any(
        place.path == home / _names.STORE and place.why == closed.DEFAULT
        for place in made.places
    )


def test_environment_paths_with_dot_dot_are_normalised_for_unmade_closed_places(
    tmp_path, monkeypatch
):
    for variable in (*closed.NAMED_BY, *(moving for moving, _ in closed.MOVED)):
        monkeypatch.delenv(variable, raising=False)
    real_home = tmp_path / "home"
    real_home.mkdir()
    monkeypatch.setenv("HOME", f"{tmp_path}/missing_parent/../home")
    monkeypatch.setenv("XDG_CONFIG_HOME", f"{tmp_path}/missing_parent/../cfg")
    monkeypatch.setenv("NETRC", f"{tmp_path}/missing_parent/../my.netrc")
    monkeypatch.setattr(
        pwd,
        "getpwuid",
        lambda _uid: SimpleNamespace(pw_dir=str(real_home)),
    )

    made = closed.at_start(tmp_path / "store", streams=())
    places = {place.path: place.why for place in made.places}

    assert real_home / ".ssh" in places
    assert tmp_path / "cfg" / "gh" in places
    assert tmp_path / "my.netrc" in places
    assert all(".." not in place.path.parts for place in made.places if place.path)
    assert outputs_refused(made, {"out": str(real_home / ".ssh" / "id")})[0] == 403
    assert outputs_refused(made, {"out": str(tmp_path / "cfg" / "gh" / "h")})[0] == 403
    assert outputs_refused(made, {"out": str(tmp_path / "my.netrc")})[0] == 403


def test_subpaths_under_job_dot_names_are_refused_at_launch_and_run_again(rule, store):
    folder = store.jobs / ID

    for value in ("job.foo/bar", "JOB.FOO/bar", "job.stop/nested/x"):
        assert outputs_refused(rule, {"out": value}) == (
            403,
            f"out: {value} {closed.OWN}",
        )
        assert outputs_refused(rule, {"out": value}, folder) == (
            403,
            f"out: {value} {closed.OWN}",
        )

    existing_dir = folder / "job.foo"
    existing_dir.mkdir()
    assert outputs_refused(rule, {"out": "job.foo/bar"}, folder) == (
        403,
        f"out: job.foo/bar {closed.OWN}",
    )
    (existing_dir / "bar").write_text("x\n", encoding="utf-8")
    assert outputs_refused(rule, {"out": "job.foo/bar"}, folder) == (
        403,
        f"out: job.foo/bar {closed.OWN}",
    )

    closed.refuse_outputs(rule, DELIVERY, {"out": "out/job.json"}, None)
    closed.refuse_outputs(rule, DELIVERY, {"out": "out/job.json"}, folder)
    (folder / "out" / "job.json").write_text("{}\n", encoding="utf-8")
    closed.refuse_outputs(rule, DELIVERY, {"out": "out/job.json"}, folder)


def test_directly_closed_entries_hide_kind_size_and_modified_in_ai_listings(
    use, page, home
):
    (home / ".netrc").write_text("machine example\n", encoding="utf-8")

    machine, _ = use("list_files", {"path": str(home)})
    job_listed, _ = use("list_job_files", {"job_id": ID, "folder": "output:home"})
    person = page.get(
        "/api/files",
        params={"job": ID, "place": "output:home"},
        headers={"cookie": f"{COOKIE}={TOKEN}"},
    ).json()

    for listed in (machine, job_listed):
        named = {entry["name"]: entry for entry in listed["entries"]}
        assert told(named[".ssh"]) == ("other", None, None)
        assert told(named[".netrc"]) == ("other", None, None)
        assert named["photos"]["kind"] == "folder"

    shown = {entry["name"]: entry for entry in person["entries"]}
    assert shown[".ssh"]["kind"] == "folder"
    assert (shown[".netrc"]["kind"], shown[".netrc"]["size"]) == ("file", 16)


def test_symlinks_from_job_place_into_closed_place_return_closed_consistently(
    use, store, home
):
    (store.jobs / ID / "to_key").symlink_to(home / ".ssh" / "id_ed25519")
    (store.jobs / ID / "to_missing").symlink_to(home / ".ssh" / "missing")

    for name in ("to_key", "to_missing"):
        assert use("list_job_files", {"job_id": ID, "folder": "job", "path": name}) == (
            None,
            shut(name, home / ".ssh"),
        )
        assert use("read_job_file", {"job_id": ID, "folder": "job", "path": name}) == (
            None,
            shut(name, home / ".ssh"),
        )


@pytest.mark.parametrize("kind", ["root", "file"])
def test_opened_closes_descriptor_when_fstat_fails(home, rule, monkeypatch, kind):
    target = Path("/") if kind == "root" else (home / "photos" / "p1.png").resolve()
    opened_fds: list[int] = []
    real_open = os.open
    real_fstat = os.fstat

    def tracking_open(path, flags, *args, **kwargs):
        fd = real_open(path, flags, *args, **kwargs)
        if (kind == "root" and path == target) or (
            kind == "file" and path == target.name
        ):
            opened_fds.append(fd)
        return fd

    def failing_fstat(fd):
        if fd in opened_fds:
            raise OSError(errno.ESTALE, os.strerror(errno.ESTALE))
        return real_fstat(fd)

    monkeypatch.setattr(os, "open", tracking_open)
    monkeypatch.setattr(os, "fstat", failing_fstat)

    with pytest.raises(Refusal) as refusal:
        closed.opened(target, str(target), rule)

    assert refusal.value.status == 403
    assert len(opened_fds) == 1
    with pytest.raises(OSError, match=os.strerror(errno.EBADF)) as bad_fd:
        real_fstat(opened_fds[0])
    assert bad_fd.value.errno == errno.EBADF


def test_folder_walk_without_o_path_passes_through_execute_only_ancestors(
    tmp_path, rule, monkeypatch
):
    if os.geteuid() == 0:
        pytest.skip("root reads every folder; this needs an account that is not root")
    outer = tmp_path / "outer"
    inner = outer / "inner"
    inner.mkdir(parents=True)
    note = inner / "note.txt"
    note.write_text("ok\n", encoding="utf-8")
    monkeypatch.setattr(closed, "_PASSED", None)
    assert closed.folder_flags() == os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC
    outer.chmod(0o111)
    try:
        found = closed.opened(note.resolve(), str(note), rule)
        os.close(found.descriptor)
        assert found.info.st_size == 3
        with pytest.raises(Refusal) as missing:
            closed.opened(
                (outer / "missing" / "note.txt").resolve(), "missing/note.txt", rule
            )
        assert missing.value.status == 404
    finally:
        outer.chmod(0o700)


def test_without_o_path_a_file_below_a_folder_that_may_not_be_read_is_opened(
    tmp_path, rule, monkeypatch
):
    outer = tmp_path / "outer"
    inner = outer / "inner"
    inner.mkdir(parents=True)
    note = inner / "note.txt"
    note.write_text("ok\n", encoding="utf-8")
    monkeypatch.setattr(closed, "_PASSED", None)
    unreadable(monkeypatch, outer, 0o111)

    with pytest.raises(PermissionError):
        os.close(os.open(outer, os.O_RDONLY | os.O_DIRECTORY))
    found = closed.opened(note, str(note), rule)
    os.close(found.descriptor)
    with pytest.raises(Refusal) as missing:
        closed.opened(outer / "missing" / "note.txt", "missing/note.txt", rule)

    assert found.info.st_size == 3
    assert (missing.value.status, missing.value.message) == (
        404,
        "missing/note.txt is not there",
    )


def test_ai_job_tools_preserve_403_for_unreadable_dirs_and_closed_places(
    store, tools, home, job
):
    if os.geteuid() == 0:
        pytest.skip("root reads every folder; this needs an account that is not root")
    locked = home / "photos" / "locked"
    locked_out = locked / "out"
    locked_out.mkdir(parents=True)
    (locked / "secret.txt").write_text("hidden\n", encoding="utf-8")
    ssh_locked = home / ".ssh" / "locked"
    ssh_locked_out = ssh_locked / "out"
    ssh_locked_out.mkdir(parents=True)
    other = "20261117-140509-3fb1"
    job(
        store.jobs,
        other,
        outputs={
            "home": str(home),
            "locked": str(locked_out),
            "ssh_locked": str(ssh_locked_out),
        },
    )
    fresh_jobs = Jobs(store, tools, kinds={}, clock=Clock(), every=None)
    calls = Calls(tools, store, fresh_jobs, port=8800)
    locked.chmod(0o000)
    ssh_locked.chmod(0o000)
    try:
        with pytest.raises(Refusal) as inside_err:
            calls.call(
                "list_job_files",
                {"job_id": other, "folder": "output:home", "path": "photos/locked/x"},
                "helper",
            )
        assert (inside_err.value.status, inside_err.value.message) == (
            403,
            "photos/locked/x cannot be read: Permission denied",
        )
        with pytest.raises(Refusal) as place_err:
            calls.call(
                "list_job_files",
                {"job_id": other, "folder": "output:locked"},
                "helper",
            )
        assert (place_err.value.status, place_err.value.message) == (
            403,
            f"locked: {locked_out} cannot be read: Permission denied",
        )
        with pytest.raises(Refusal) as closed_err:
            calls.call(
                "list_job_files",
                {"job_id": other, "folder": "output:ssh_locked"},
                "helper",
            )
        assert (closed_err.value.status, closed_err.value.message) == (
            403,
            shut("output:ssh_locked", home / ".ssh"),
        )
    finally:
        locked.chmod(0o700)
        ssh_locked.chmod(0o700)


def test_job_tools_answer_403_for_a_folder_they_may_not_pass_and_for_a_closed_one(
    store, tools, home, job, monkeypatch
):
    locked = home / "photos" / "locked"
    locked_out = locked / "out"
    locked_out.mkdir(parents=True)
    (locked / "secret.txt").write_text("hidden\n", encoding="utf-8")
    ssh_locked = home / ".ssh" / "locked"
    ssh_locked_out = ssh_locked / "out"
    ssh_locked_out.mkdir(parents=True)
    other = "20261117-140509-3fb1"
    job(
        store.jobs,
        other,
        outputs={
            "home": str(home),
            "locked": str(locked_out),
            "ssh_locked": str(ssh_locked_out),
        },
    )
    calls = Calls(
        tools,
        store,
        Jobs(store, tools, kinds={}, clock=Clock(), every=None),
        port=8800,
    )
    unreadable(monkeypatch, locked, 0)
    unreadable(monkeypatch, ssh_locked, 0)

    def refused(folder, path=None):
        asked = {"job_id": other, "folder": folder}
        if path is not None:
            asked["path"] = path
        with pytest.raises(Refusal) as refusal:
            calls.call("list_job_files", asked, "helper")
        return refusal.value.status, refusal.value.message

    assert refused("output:home", "photos/locked/x") == (
        403,
        "photos/locked/x cannot be read: Permission denied",
    )
    assert refused("output:locked") == (
        403,
        f"locked: {locked_out} cannot be read: Permission denied",
    )
    assert refused("output:ssh_locked") == (
        403,
        shut("output:ssh_locked", home / ".ssh"),
    )


def test_closed_identities_matches_closing_precedence_when_place_is_also_opened(
    tmp_path,
):
    target = tmp_path / "both"
    target.mkdir()
    rule = Rule([Place(target, "closed")]).opening(target)
    info = target.stat()
    identity = (info.st_dev, info.st_ino)

    assert rule.closing([identity]) is not None
    assert identity in rule.closed_identities()


def test_a_variable_that_names_an_unknown_account_s_home_is_taken_as_written(
    tmp_path, monkeypatch
):
    # No account is found for the ~NAME: the path is left as it is, and the
    # server starts.
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("KUBECONFIG", "~no-such-account-here/config")

    made = closed.at_start(tmp_path / "store", streams=())

    assert tmp_path / "~no-such-account-here" / "config" in [
        place.path for place in made.places
    ]


def test_homes_skips_empty_passwd_dir(tmp_path, monkeypatch):
    home = tmp_path / "env_home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    entry = pwd.getpwuid(os.getuid())
    empty = pwd.struct_passwd(
        (
            entry.pw_name,
            entry.pw_passwd,
            entry.pw_uid,
            entry.pw_gid,
            entry.pw_gecos,
            "",
            entry.pw_shell,
        )
    )
    monkeypatch.setattr(pwd, "getpwuid", lambda _uid: empty)

    assert closed._homes() == [home]
