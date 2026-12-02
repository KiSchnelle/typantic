"""A job's folder and outputs listed and read."""

import asyncio
import errno
import io
import os
import pathlib
import shutil
from datetime import UTC, datetime

import pytest
from conftest import unreadable
from starlette.testclient import TestClient

from typantic import _names
from typantic.server import files
from typantic.server.ai_calls import Calls
from typantic.server.files import LOADED, RELATIVE, SHAPE
from typantic.server.http import application
from typantic.server.jobs import Jobs
from typantic.server.store import Store
from typantic.server.tools import Tools

TOKEN = "vQ3kT9xLr2mWb7nY0sPq4Hc8"
SECRET = bytes(range(32))
"""The secret of the start the application is made for."""
NAME = f"{_names.PACKAGE}_3f1c9a0b5e27"
"""The name of the cookie the application is given."""
HELD = {"cookie": f"{NAME}={TOKEN}"}
ID = "20261117-140509-3fa2"
WHEN = datetime(2026, 11, 17, 14, 8, 2, tzinfo=UTC).timestamp()
MODIFIED = "2026-11-17T14:08:02Z"


@pytest.fixture(scope="module")
def tools():
    return Tools()


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    made = Store(tmp_path / "store")
    made.projects.mkdir(parents=True)
    made.jobs.mkdir()
    return made


def serve(store, tools):
    jobs = Jobs(store, tools, kinds={}, every=None)
    return TestClient(
        application(
            tools,
            store,
            jobs,
            calls=Calls(tools, store, jobs, port=8800),
            secret=SECRET,
            token=TOKEN,
            cookie=NAME,
            machine="login1",
        ),
        base_url="http://127.0.0.1:8800",
    )


@pytest.fixture
def ask(store, tools):
    """Ask a route of an application over the store as it is now."""

    def get(route, **params):
        return serve(store, tools).get(route, params=params, headers=HELD)

    return get


@pytest.fixture
def folder(store, job):
    """A job's folder, whose output ``out`` is its folder ``resized``."""
    made = job(store.jobs, ID, outputs={"out": str(store.jobs / ID / "resized")})
    (made / "resized").mkdir()
    return made


def refused(answer, status, message):
    assert (answer.status_code, answer.json()) == (status, {"error": message})


def made(path, content=b"12345"):
    path.write_bytes(content)
    os.utime(path, (WHEN, WHEN))
    return path


def entry(name, kind="file", size=5, modified=MODIFIED):
    return {"name": name, "kind": kind, "size": size, "modified": modified}


def names_of(listed):
    return [found["name"] for found in listed["entries"]]


def names(answer):
    return names_of(answer.json())


def test_a_folder_lists_its_folders_first_then_the_rest_each_by_name_without_case(
    ask, folder
):
    out = folder / "resized"
    for name in ("b.png", "C", "A.txt"):
        made(out / name)
    for name in ("Thumbs", "big"):
        (out / name).mkdir()
        os.utime(out / name, (WHEN, WHEN))

    answer = ask("/api/files", job=ID, place="output:out")

    assert answer.status_code == 200
    assert answer.json() == {
        "place": "output:out",
        "path": "",
        "folder": True,
        "entries": [
            entry("big", "folder", None),
            entry("Thumbs", "folder", None),
            entry("A.txt"),
            entry("b.png"),
            entry("C"),
        ],
        "total": 5,
        "cut": False,
    }


def test_the_job_s_folder_is_listed_and_a_path_goes_into_it(ask, folder):
    made(folder / "resized" / "sail_0001.png.txt")

    top = ask("/api/files", job=ID, place="job")
    inside = ask("/api/files", job=ID, place="job", path="resized")

    assert [(found["name"], found["kind"]) for found in top.json()["entries"]] == [
        ("resized", "folder"),
        ("job.json", "file"),
    ]
    assert (inside.json()["place"], inside.json()["path"]) == ("job", "resized")
    assert inside.json()["folder"] is True
    assert inside.json()["entries"] == [entry("sail_0001.png.txt")]


def test_a_folder_with_one_same_named_file_is_still_marked_as_a_folder(
    ask, store, job, tmp_path
):
    out = tmp_path / "out"
    out.mkdir()
    made(out / "out", b"inside")
    job(store.jobs, ID, outputs={"out": str(out)})

    listed = ask("/api/files", job=ID, place="output:out")

    assert listed.json() == {
        "place": "output:out",
        "path": "",
        "folder": True,
        "entries": [entry("out", size=6)],
        "total": 1,
        "cut": False,
    }


def test_a_file_output_is_its_own_place_listed_alone_and_read(
    ask, store, job, tmp_path
):
    made(tmp_path / "report.html", b"<p>412</p>")
    job(store.jobs, ID, outputs={"report": str(tmp_path / "report.html")})

    listed = ask("/api/files", job=ID, place="output:report")
    read = ask("/api/file", job=ID, place="output:report")

    assert listed.json() == {
        "place": "output:report",
        "path": "",
        "folder": False,
        "entries": [entry("report.html", size=10)],
        "total": 1,
        "cut": False,
    }
    assert read.status_code == 200
    assert read.content == b"<p>412</p>"
    assert read.headers["content-type"] == "text/html; charset=utf-8"
    assert read.headers["content-security-policy"] == "sandbox; default-src 'none'"


def test_a_file_asked_by_its_path_is_listed_alone(ask, folder):
    made(folder / "resized" / "sail_0001.png.txt")

    answer = ask("/api/files", job=ID, place="job", path="resized/sail_0001.png.txt")

    assert answer.json()["folder"] is False
    assert answer.json()["entries"] == [entry("sail_0001.png.txt")]
    assert (answer.json()["total"], answer.json()["cut"]) == (1, False)


@pytest.mark.parametrize("route", ["/api/files", "/api/file"])
@pytest.mark.parametrize(
    "params",
    [
        pytest.param({}, id="nothing"),
        pytest.param({"job": ID}, id="a job alone"),
        pytest.param({"place": "job"}, id="a place alone"),
        pytest.param({"project": "lab", "root": "0"}, id="a project and a root"),
        pytest.param({"job": ID, "root": "0"}, id="a job and a root"),
    ],
)
def test_a_request_names_a_job_and_a_place(ask, folder, route, params):
    refused(ask(route, **params), 400, SHAPE)


@pytest.mark.parametrize("route", ["/api/files", "/api/file"])
@pytest.mark.parametrize(
    "path", ["/etc", "/", "..", "../job.json", "resized/../../x", "resized/.."]
)
def test_a_path_that_is_absolute_or_has_a_dot_dot_part_is_refused(
    ask, folder, route, path
):
    refused(ask(route, job=ID, place="output:out", path=path), 400, RELATIVE)


@pytest.mark.parametrize(
    ("params", "status", "message"),
    [
        pytest.param(
            {"job": "20261117-140509-3fb0", "place": "job"},
            404,
            "no job is named '20261117-140509-3fb0'",
            id="no job",
        ),
        pytest.param(
            {"job": ID, "place": "output:outt"},
            404,
            f"no place output:outt in job {ID}",
            id="no place",
        ),
        pytest.param(
            {"job": ID, "place": "root:0"},
            404,
            f"no place root:0 in job {ID}",
            id="a root in a job",
        ),
        pytest.param(
            {"job": ID, "place": "job", "path": "nothing"},
            404,
            "nothing is not there",
            id="no path",
        ),
        pytest.param(
            {"job": ID, "place": "job", "path": "a\x00b"},
            404,
            "a\x00b is not there",
            id="a null character",
        ),
    ],
)
def test_what_is_not_there_is_refused(ask, folder, params, status, message):
    refused(ask("/api/files", **params), status, message)


def test_a_place_that_is_not_there_is_named(ask, folder):
    folder.joinpath("resized").rmdir()

    refused(
        ask("/api/files", job=ID, place="output:out"),
        404,
        f"out: {folder / 'resized'} is not there",
    )


def test_a_job_whose_folder_is_gone_is_refused(store, tools, folder):
    client = serve(store, tools)
    shutil.rmtree(folder)

    answer = client.get("/api/files", params={"job": ID, "place": "job"}, headers=HELD)

    refused(answer, 404, f"job: {folder} is not there")


def test_a_link_that_leaves_the_place_is_refused(ask, folder, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    made(outside / "secret.txt")
    (folder / "escape").symlink_to(outside)
    (folder / "resized" / "record").symlink_to("../job.json")
    beside = folder / "resized-old"
    beside.mkdir()
    made(beside / "sail_0001.png.txt")
    (folder / "resized" / "old").symlink_to(beside)

    listed = ask("/api/files", job=ID, place="job")

    assert ("escape", "folder") in [
        (found["name"], found["kind"]) for found in listed.json()["entries"]
    ]
    refused(
        ask("/api/files", job=ID, place="job", path="escape"),
        404,
        "escape is outside the place",
    )
    refused(
        ask("/api/file", job=ID, place="job", path="escape/secret.txt"),
        404,
        "escape/secret.txt is outside the place",
    )
    refused(
        ask("/api/file", job=ID, place="output:out", path="record"),
        404,
        "record is outside the place",
    )
    refused(
        ask("/api/files", job=ID, place="output:out", path="old"),
        404,
        "old is outside the place",
    )
    refused(
        ask("/api/file", job=ID, place="output:out", path="old/sail_0001.png.txt"),
        404,
        "old/sail_0001.png.txt is outside the place",
    )
    inside = ask("/api/file", job=ID, place="job", path="resized/record")
    assert inside.status_code == 200


def test_a_link_to_a_file_inside_the_place_is_listed_and_read(ask, folder):
    made(folder / "resized" / "sail_0001.png.txt", b"sail_0001.png: 800 px wide\n")
    (folder / "resized" / "latest.txt").symlink_to("sail_0001.png.txt")

    listed = ask("/api/files", job=ID, place="output:out")
    read = ask("/api/file", job=ID, place="output:out", path="latest.txt")

    assert listed.json()["entries"] == [
        entry("latest.txt", size=27),
        entry("sail_0001.png.txt", size=27),
    ]
    assert read.content == b"sail_0001.png: 800 px wide\n"


def test_a_place_that_is_a_link_is_its_real_path(ask, folder, tmp_path):
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    made(elsewhere / "sail_0001.png.txt")
    (elsewhere / "same.txt").symlink_to(elsewhere / "sail_0001.png.txt")
    folder.joinpath("resized").rmdir()
    (folder / "resized").symlink_to(elsewhere)

    listed = ask("/api/files", job=ID, place="output:out")
    read = ask("/api/file", job=ID, place="output:out", path="same.txt")

    assert names(listed) == ["sail_0001.png.txt", "same.txt"]
    assert read.content == b"12345"
    refused(
        ask("/api/files", job=ID, place="job", path="resized"),
        404,
        "resized is outside the place",
    )


def test_links_that_lead_nowhere_are_listed_as_other_and_are_not_there(ask, folder):
    out = folder / "resized"
    (out / "loop").symlink_to("loop")
    (out / "broken").symlink_to("nowhere")

    listed = ask("/api/files", job=ID, place="output:out")

    found = listed.json()["entries"]
    assert [(each["name"], each["kind"], each["size"]) for each in found] == [
        ("broken", "other", None),
        ("loop", "other", None),
    ]
    assert all(each["modified"] for each in found)
    for path in ("loop", "broken", "loop/x"):
        refused(
            ask("/api/files", job=ID, place="output:out", path=path),
            404,
            f"{path} is not there",
        )


def test_an_entry_that_cannot_be_read_is_other_without_size_or_time(tmp_path):
    assert files._entry("gone", files._status("gone", tmp_path)) == entry(
        "gone", "other", None, None
    )


def test_names_that_are_not_utf8_are_left_out(ask, folder):
    out = folder / "resized"
    made(out / "sail_0001.png")
    made(pathlib.Path(os.fsdecode(os.fsencode(out) + b"/caf\xe9.png")))

    answer = ask("/api/files", job=ID, place="output:out")

    assert names(answer) == ["sail_0001.png"]
    assert answer.json()["total"] == 1


@pytest.mark.parametrize(
    ("caps", "expected"),
    [
        pytest.param((10, 5), (5, 5, False), id="every entry"),
        pytest.param((5, 5), (5, 5, False), id="exactly the caps"),
        pytest.param((10, 2), (2, 5, True), id="more than answered"),
        pytest.param((3, 10), (3, 3, True), id="more than read"),
        pytest.param((3, 2), (2, 3, True), id="both"),
    ],
)
def test_a_listing_reads_and_answers_at_most_its_caps(
    store, tools, folder, caps, expected
):
    read, answer = caps
    for name in "abcde":
        made(folder / "resized" / name)
    jobs = Jobs(store, tools, kinds={}, every=None)
    query = {"job": ID, "place": "output:out"}

    listed = files.files(query, jobs, read=read, answer=answer)

    assert (len(listed["entries"]), listed["total"], listed["cut"]) == expected
    if read >= 5:
        assert names_of(listed) == list("abcde")[: expected[0]]


def test_a_listing_reads_200000_entries_and_answers_50000():
    assert (files.READ, files.ANSWER) == (200_000, 50_000)


@pytest.mark.parametrize(
    ("name", "media"),
    [
        ("sail_0001.png", "image/png"),
        ("sail_0001.png.txt", "text/plain; charset=utf-8"),
        ("job.log", "application/octet-stream"),
    ],
)
def test_a_file_is_answered_typed_by_its_name_in_a_sandbox(ask, folder, name, media):
    made(folder / "resized" / name, b"\x89PNG")

    answer = ask("/api/file", job=ID, place="output:out", path=name)

    assert answer.status_code == 200
    assert answer.content == b"\x89PNG"
    assert answer.headers["content-type"] == media
    assert answer.headers["content-security-policy"] == "sandbox; default-src 'none'"
    assert answer.headers["x-content-type-options"] == "nosniff"
    assert "content-disposition" not in answer.headers


@pytest.mark.parametrize(
    ("name", "download", "disposition"),
    [
        ("sail_0001.png", "1", 'attachment; filename="sail_0001.png"'),
        ("café.txt", "1", "attachment; filename*=utf-8''caf%C3%A9.txt"),
        ("sail_0001.png", "0", None),
        ("sail_0001.png", "yes", None),
    ],
)
def test_download_1_answers_the_file_as_an_attachment(
    ask, folder, name, download, disposition
):
    made(folder / "resized" / name)

    answer = ask("/api/file", job=ID, place="output:out", path=name, download=download)

    assert answer.headers.get("content-disposition") == disposition
    assert answer.headers["content-security-policy"] == "sandbox; default-src 'none'"


@pytest.mark.parametrize("destination", [None, "document", "image", "empty"])
def test_a_file_is_answered_to_a_request_that_opens_it_shows_it_or_reads_it(
    store, tools, folder, destination
):
    made(folder / "resized" / "sail_0001.png", b"\x89PNG")
    named = {} if destination is None else {"sec-fetch-dest": destination}
    params = {"job": ID, "place": "output:out", "path": "sail_0001.png"}

    answer = serve(store, tools).get(
        "/api/file", params=params, headers={**HELD, **named}
    )

    assert (answer.status_code, answer.content) == (200, b"\x89PNG")


@pytest.mark.parametrize(
    "destination",
    [
        "script",
        "style",
        "worker",
        "sharedworker",
        "serviceworker",
        "audioworklet",
        "paintworklet",
        "iframe",
        "frame",
        "object",
        "embed",
        "font",
        "audio",
        "video",
        "track",
        "manifest",
        "report",
        "xslt",
        "Document",
        "",
    ],
)
def test_a_file_asked_for_to_be_loaded_otherwise_is_refused_before_it_is_read(
    store, tools, destination
):
    params = {"job": "20261117-000000-0000", "place": "job", "path": "job.log"}

    answer = serve(store, tools).get(
        "/api/file", params=params, headers={**HELD, "sec-fetch-dest": destination}
    )

    refused(answer, 403, LOADED)
    assert answer.headers["cache-control"] == "no-store"


def test_a_listing_is_answered_whatever_it_is_asked_for_as(store, tools, folder):
    answer = serve(store, tools).get(
        "/api/files",
        params={"job": ID, "place": "job"},
        headers={**HELD, "sec-fetch-dest": "script"},
    )

    assert answer.status_code == 200


def test_file_refuses_a_folder_and_what_is_neither_file_nor_folder(ask, folder):
    os.mkfifo(folder / "resized" / "pipe")

    refused(
        ask("/api/file", job=ID, place="job", path="resized"),
        400,
        "resized is a folder",
    )
    refused(ask("/api/file", job=ID, place="job"), 400, "job is a folder")
    refused(
        ask("/api/file", job=ID, place="output:out", path="pipe"),
        400,
        "pipe is neither a file nor a folder",
    )
    listed = ask("/api/files", job=ID, place="output:out", path="pipe")
    found = listed.json()["entries"]
    assert [(each["name"], each["kind"], each["size"]) for each in found] == [
        ("pipe", "other", None)
    ]


def swapping(monkeypatch, path, swap):
    """Swap what lies at a path once a request has found it, before it is opened."""
    finding = files._found

    def then_swapped(*args):
        found = finding(*args)
        path.unlink()
        swap(path)
        return found

    monkeypatch.setattr(files, "_found", then_swapped)


def read_one(store, tools, path):
    jobs = Jobs(store, tools, kinds={}, every=None)
    query = {"job": ID, "place": "output:out", "path": path}
    return files.read_text(query, jobs, 0, 100)


@pytest.mark.parametrize("route", ["file", "read_text"])
def test_a_file_swapped_for_a_pipe_after_it_was_found_is_neither_waited_on_nor_read(
    store, tools, folder, monkeypatch, route
):
    target = made(folder / "resized" / "notes.txt")
    swapping(monkeypatch, target, os.mkfifo)
    jobs = Jobs(store, tools, kinds={}, every=None)
    query = {"job": ID, "place": "output:out", "path": "notes.txt"}
    asked = {
        "file": lambda: files.file(query, jobs),
        "read_text": lambda: files.read_text(query, jobs, 0, 100),
    }[route]

    with pytest.raises(files.Refusal) as refusal:
        asked()

    assert (refusal.value.status, refusal.value.message) == (
        400,
        "notes.txt is neither a file nor a folder",
    )


def test_a_file_swapped_for_a_folder_after_it_was_found_is_refused(
    store, tools, folder, monkeypatch
):
    target = made(folder / "resized" / "notes.txt")
    swapping(monkeypatch, target, os.mkdir)

    with pytest.raises(files.Refusal) as refusal:
        read_one(store, tools, "notes.txt")

    assert (refusal.value.status, refusal.value.message) == (
        400,
        "notes.txt is a folder",
    )


def test_a_file_swapped_for_a_link_after_it_was_found_is_not_followed(
    store, tools, folder, tmp_path, monkeypatch
):
    target = made(folder / "resized" / "notes.txt")
    elsewhere = made(tmp_path / "elsewhere.txt", b"not this")
    swapping(monkeypatch, target, lambda path: path.symlink_to(elsewhere))

    with pytest.raises(files.Refusal) as refusal:
        read_one(store, tools, "notes.txt")

    assert refusal.value.status == 403
    assert refusal.value.message == (
        f"notes.txt cannot be read: {os.strerror(errno.ELOOP)}"
    )


def test_a_file_whose_read_fails_once_opened_is_refused_with_403(
    store, tools, folder, monkeypatch
):
    made(folder / "resized" / "notes.txt")

    class Failing(io.FileIO):
        def readinto(self, _buffer):
            raise OSError(errno.EIO, os.strerror(errno.EIO))

    def failing(descriptor, *_args, **_kwargs):
        return io.BufferedReader(Failing(descriptor, "rb"))

    monkeypatch.setattr(os, "fdopen", failing)

    with pytest.raises(files.Refusal) as refusal:
        read_one(store, tools, "notes.txt")

    assert (refusal.value.status, refusal.value.message) == (
        403,
        f"notes.txt cannot be read: {os.strerror(errno.EIO)}",
    )


def denied(path):
    return PermissionError(errno.EACCES, os.strerror(errno.EACCES), str(path))


def test_a_folder_that_cannot_be_read_is_refused_with_403(ask, folder, monkeypatch):
    scandir = os.scandir
    out = (folder / "resized").stat().st_ino

    def refusing(path):
        if isinstance(path, int) and os.fstat(path).st_ino == out:
            raise denied(path)
        return scandir(path)

    monkeypatch.setattr(os, "scandir", refusing)

    refused(
        ask("/api/files", job=ID, place="output:out"),
        403,
        "output:out cannot be read: Permission denied",
    )
    assert ask("/api/files", job=ID, place="job").status_code == 200


def test_a_file_that_cannot_be_read_is_refused_with_403(ask, folder, monkeypatch):
    target = made(folder / "resized" / "sail_0001.png").resolve()
    opened = os.open

    def refusing(path, *args, **kwargs):
        if path == target.name:
            raise denied(path)
        return opened(path, *args, **kwargs)

    monkeypatch.setattr(os, "open", refusing)

    refused(
        ask("/api/file", job=ID, place="output:out", path="sail_0001.png"),
        403,
        "sail_0001.png cannot be read: Permission denied",
    )


def sent(answer):
    """What an answer sends: its status, its headers, and its body whole."""
    messages = []

    async def receive():
        await asyncio.Event().wait()

    async def send(message):
        messages.append(message)

    scope = {"type": "http", "method": "GET", "asgi": {"spec_version": "2.4"}}
    asyncio.run(answer(scope, receive, send))
    [start, *pieces] = messages
    body = b"".join(piece["body"] for piece in pieces)
    return start["status"], dict(start["headers"]), body


def test_a_file_that_grows_while_it_is_served_is_served_as_it_was_opened(
    store, tools, folder
):
    target = made(folder / "job.log", b"a" * (3 * files.PIECE + 5))
    jobs = Jobs(store, tools, kinds={}, every=None)
    answer = files.file({"job": ID, "place": "job", "path": "job.log"}, jobs)
    with target.open("ab") as more:
        more.write(b"b" * 4 * files.PIECE)

    status, headers, body = sent(answer)

    assert status == 200
    assert headers[b"content-length"] == str(3 * files.PIECE + 5).encode()
    assert body == b"a" * (3 * files.PIECE + 5)


def test_a_file_cut_shorter_while_it_is_served_ends_its_bytes_early(
    store, tools, folder
):
    target = made(folder / "job.log", b"a" * 1000)
    jobs = Jobs(store, tools, kinds={}, every=None)
    answer = files.file({"job": ID, "place": "job", "path": "job.log"}, jobs)
    os.truncate(target, 10)

    _, headers, body = sent(answer)

    assert headers[b"content-length"] == b"1000"
    assert body == b"a" * 10


def test_intermediate_folder_swapped_for_link_cannot_escape_place(
    store, tools, folder, tmp_path, monkeypatch
):
    sub = folder / "resized" / "sub"
    sub.mkdir()
    made(sub / "notes.txt", b"inside")
    outside = tmp_path / "outside"
    outside.mkdir()
    made(outside / "notes.txt", b"SECRET")

    finding = files._found

    def swap_parent(*args):
        found = finding(*args)
        sub.rename(folder / "resized" / "moved")
        sub.symlink_to(outside)
        return found

    monkeypatch.setattr(files, "_found", swap_parent)
    jobs = Jobs(store, tools, kinds={}, every=None)
    query = {"job": ID, "place": "output:out", "path": "sub/notes.txt"}

    with pytest.raises(files.Refusal) as file_refusal:
        files.file(query, jobs)
    assert (file_refusal.value.status, file_refusal.value.message) == (
        403,
        f"sub/notes.txt cannot be read: {os.strerror(errno.ELOOP)}",
    )

    sub.unlink()
    (folder / "resized" / "moved").rename(sub)
    with pytest.raises(files.Refusal) as list_refusal:
        files.files(query, jobs)
    assert (list_refusal.value.status, list_refusal.value.message) == (
        403,
        f"sub/notes.txt cannot be read: {os.strerror(errno.ELOOP)}",
    )


def test_opened_refuses_target_outside_confinement_and_closes_descriptor(
    tmp_path, monkeypatch
):
    from typantic.server import closed  # noqa: PLC0415

    place = tmp_path / "place"
    place.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    target = made(outside / "secret.txt", b"SECRET")
    within = (place.stat().st_dev, place.stat().st_ino)

    opened_fds: list[int] = []
    real_open = os.open

    def tracking_open(path, flags, *args, **kwargs):
        fd = real_open(path, flags, *args, **kwargs)
        if path == target.name:
            opened_fds.append(fd)
        return fd

    monkeypatch.setattr(os, "open", tracking_open)

    with pytest.raises(files.Refusal) as refusal:
        closed.opened(target.resolve(), "secret.txt", None, within=within)

    assert (refusal.value.status, refusal.value.message) == (
        404,
        "secret.txt is outside the place",
    )
    assert len(opened_fds) == 1
    with pytest.raises(OSError, match=os.strerror(errno.EBADF)) as bad_fd:
        os.fstat(opened_fds[0])
    assert bad_fd.value.errno == errno.EBADF


@pytest.mark.parametrize("bad_mtime", [-62167219200.0, 253402300800.0, 1e20])
def test_entry_with_out_of_range_mtime_sets_modified_to_none(tmp_path, bad_mtime):
    target = made(tmp_path / "ancient.txt", b"hello")
    real = target.stat()
    shifted = os.stat_result((*real[:8], bad_mtime, real[9]))

    result = files._entry("ancient.txt", shifted)

    assert result == {
        "name": "ancient.txt",
        "kind": "file",
        "size": 5,
        "modified": None,
    }


def test_unreadable_directory_inside_place_returns_403(ask, store, job, folder):
    if os.geteuid() == 0:
        pytest.skip("root reads every folder; this needs an account that is not root")
    locked = folder / "resized" / "locked"
    locked.mkdir()
    made(locked / "secret.txt", b"hidden")
    locked_place = locked / "out"
    locked_place.mkdir()
    other = "20261117-140509-3fa3"
    job(store.jobs, other, outputs={"locked": str(locked_place)})
    locked.chmod(0o000)
    try:
        refused(
            ask("/api/files", job=ID, place="output:out", path="locked/secret.txt"),
            403,
            "locked/secret.txt cannot be read: Permission denied",
        )
        refused(
            ask("/api/file", job=ID, place="output:out", path="locked/secret.txt"),
            403,
            "locked/secret.txt cannot be read: Permission denied",
        )
        refused(
            ask("/api/files", job=other, place="output:locked"),
            403,
            f"locked: {locked_place} cannot be read: Permission denied",
        )
    finally:
        locked.chmod(0o700)


def test_a_folder_that_may_not_be_passed_inside_a_place_answers_403(
    ask, store, job, folder, monkeypatch
):
    locked = folder / "resized" / "locked"
    locked.mkdir()
    made(locked / "secret.txt", b"hidden")
    locked_place = locked / "out"
    locked_place.mkdir()
    other = "20261117-140509-3fa3"
    job(store.jobs, other, outputs={"locked": str(locked_place)})
    unreadable(monkeypatch, locked, 0)

    refused(
        ask("/api/files", job=ID, place="output:out", path="locked/secret.txt"),
        403,
        "locked/secret.txt cannot be read: Permission denied",
    )
    refused(
        ask("/api/file", job=ID, place="output:out", path="locked/secret.txt"),
        403,
        "locked/secret.txt cannot be read: Permission denied",
    )
    refused(
        ask("/api/files", job=other, place="output:locked"),
        403,
        f"locked: {locked_place} cannot be read: Permission denied",
    )
