"""An AI program reads a job's log and files, and lists and reads the machine's."""

import functools
import json
import os
import pathlib
import socket
import threading
from importlib import metadata

import pytest
from conftest import Clock, Fake, programs, unreadable
from starlette.testclient import TestClient

from typantic import _names
from typantic.server import ai_calls
from typantic.server.ai_calls import Calls
from typantic.server.ai_tools import TOOLS
from typantic.server.files import ABSOLUTE, files_with_top, listed
from typantic.server.http import private_application
from typantic.server.jobs import LOG_PIECE, Jobs, Launch
from typantic.server.store import Store
from typantic.server.tools import Tools

VERSION = metadata.version(_names.PACKAGE)


@pytest.fixture(scope="module")
def tools():
    """The tools installed beside the tests, described once for the module."""
    return Tools()


@pytest.fixture
def photos(tmp_path):
    """A project's folder: two pictures, a folder, a text."""
    made = tmp_path / "photos"
    (made / "trip").mkdir(parents=True)
    (made / "b.png").write_bytes(b"\x89PNG")
    (made / "a.png").write_bytes(b"\x89PNG")
    (made / "notes.txt").write_text("north\n", encoding="utf-8")
    return made


@pytest.fixture
def store(tmp_path, monkeypatch, photos):
    """A store whose project holiday has the folder of photos, and helper."""
    monkeypatch.setenv("HOME", "/home/ana")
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
def jobs(store, tools):
    return Jobs(
        store, tools, kinds={"local": Fake(store.jobs)}, clock=Clock(), every=None
    )


@pytest.fixture
def client(tools, store, jobs):
    calls = Calls(tools, store, jobs, port=8800)
    with TestClient(
        private_application(calls, jobs, closing=threading.Event())
    ) as made:
        made.store = store
        yield made


@pytest.fixture
def job(jobs, store):
    """A job of resize, launched by helper; its id."""
    request = Launch(
        key="k1",
        project="default",
        location="here",
        app="imgtool",
        words=["resize"],
        version="1.2",
        given={"folder": "/f"},
    )
    return jobs.launch(request, by="helper").job["id"]


def call(client, tool, arguments):
    document = {
        "version": VERSION,
        "caller": "helper",
        "tool": tool,
        "arguments": arguments,
    }
    return client.post("/call", json=document)


def data(answer):
    assert answer.status_code == 200, answer.text
    return answer.json()


def said(answer):
    found = answer.json()
    assert found["text"] == found["error"]
    return answer.status_code, found["error"]


def logged(store, job_id, content):
    (store.jobs / job_id / "job.log").write_bytes(content)


def log(client, job_id, **arguments):
    return data(call(client, "read_job_log", {"job_id": job_id, **arguments}))


def test_a_log_s_last_100_lines_are_read_and_its_text_follows_its_place(
    client, store, job
):
    content = "".join(f"line {number}\n" for number in range(1, 151)).encode()
    logged(store, job, content)

    answer = log(client, job)

    text = "".join(f"line {number}\n" for number in range(51, 151))
    place = {
        "job_id": job,
        "run": 1,
        "start": len(content) - len(text.encode()),
        "end": len(content),
        "size": len(content),
        "cut_before": True,
    }
    assert answer["data"] == {**place, "text": text}
    head, _, rest = answer["text"].partition("\n")
    assert (json.loads(head), rest) == (place, text)
    assert head == json.dumps(place, separators=(",", ":"))


@pytest.mark.parametrize(
    ("content", "lines", "expected"),
    [
        (b"a\nb\nc", 2, ("b\nc", 2)),
        (b"a\nb\nc\n", 2, ("b\nc\n", 2)),
        (b"a\nb\n", 5, ("a\nb\n", 0)),
        (b"", 3, ("", 0)),
        ("ä\nö\n".encode(), 1, ("ö\n", 3)),
    ],
)
def test_a_log_s_last_lines_count_a_last_line_without_a_break(
    client, job, content, lines, expected
):
    text, start = expected
    logged(client.store, job, content)

    found = log(client, job, lines=lines)["data"]

    assert (found["text"], found["start"], found["end"]) == (text, start, len(content))
    assert found["cut_before"] is (start > 0)


def test_lines_that_hold_more_than_20000_characters_keep_the_whole_ones_that_fit(
    client, store, job
):
    line = "x" * 999 + "\n"
    logged(store, job, (line * 30).encode())

    found = log(client, job, lines=1000)["data"]

    assert found["text"] == line * 20
    assert found["start"] == 10 * 1000


def test_a_last_line_longer_than_20000_characters_gives_its_last_ones(
    client, store, job
):
    logged(store, job, b"first\n" + b"y" * 25_000)

    found = log(client, job)["data"]

    assert found["text"] == "y" * 20_000
    assert found["start"] == 6 + 5_000


def test_a_log_longer_than_its_last_piece_drops_the_line_cut_at_its_start(
    client, store, job
):
    content = b"z" * (LOG_PIECE + 10) + b"\nlast\n"
    logged(store, job, content)

    found = log(client, job)["data"]

    assert (found["text"], found["start"]) == ("last\n", len(content) - 5)
    assert found["size"] == len(content)


def test_a_piece_without_a_line_break_is_one_line(client, store, job):
    content = b"w" * (LOG_PIECE + 10)
    logged(store, job, content)

    found = log(client, job)["data"]

    assert found["text"] == "w" * 20_000
    assert found["start"] == len(content) - 20_000


def test_after_reads_what_was_written_since_and_says_where_it_ends(client, store, job):
    logged(store, job, b"one\ntwo\n")
    first = log(client, job, lines=1)["data"]
    logged(store, job, b"one\ntwo\nthree\n")

    found = log(client, job, after=first["end"])["data"]

    assert found == {
        "job_id": job,
        "run": 1,
        "start": 8,
        "end": 14,
        "size": 14,
        "cut_before": True,
        "text": "three\n",
    }


def test_after_keeps_its_first_20000_characters_whole(client, store, job):
    logged(store, job, ("é" * 30_000).encode())

    found = log(client, job, after=0)["data"]

    assert found["text"] == "é" * 20_000
    assert (found["start"], found["end"]) == (0, 40_000)
    assert found["cut_before"] is False


def test_after_past_the_end_of_a_new_log_reads_it_from_its_start(client, store, job):
    logged(store, job, b"new\n")

    found = log(client, job, after=900)["data"]

    assert (found["start"], found["end"], found["text"]) == (0, 4, "new\n")


def test_a_character_cut_at_a_piece_s_end_is_left_for_the_next_read(client, store, job):
    logged(store, job, "a\nä".encode()[:-1])

    found = log(client, job, after=0)["data"]

    assert (found["text"], found["end"]) == ("a\n", 2)


def test_a_log_read_both_ways_at_once_is_refused(client, job):
    answer = call(client, "read_job_log", {"job_id": job, "lines": 5, "after": 0})

    assert said(answer) == (400, "read_job_log takes lines or after, not both")


def test_a_log_of_a_job_that_is_not_there_is_refused(client):
    assert said(call(client, "read_job_log", {"job_id": "nope"})) == (
        404,
        "no job is named 'nope'",
    )


def test_list_job_files_lists_a_job_s_folder_200_entries_at_a_time(client, store, job):
    folder = store.jobs / job
    for number in range(250):
        (folder / f"f{number:03d}.txt").write_text("", encoding="utf-8")
    (folder / "sub").mkdir()

    first = data(call(client, "list_job_files", {"job_id": job}))["data"]
    second = data(call(client, "list_job_files", {"job_id": job, "offset": 200}))[
        "data"
    ]

    assert {key: value for key, value in first.items() if key != "entries"} == {
        "job_id": job,
        "folder": "job",
        "path": "",
        "full_path": str(folder),
        "total": 255,
        "offset": 0,
        "next_offset": 200,
        "cut": False,
    }
    assert len(first["entries"]) == 200
    assert first["entries"][0]["name"] == "sub"
    assert first["entries"][0]["kind"] == "folder"
    assert set(first["entries"][1]) == {"name", "kind", "size", "modified"}
    assert second["next_offset"] is None
    assert len(second["entries"]) == 55


def test_a_listing_the_server_cuts_says_so_for_a_job_and_a_path(
    client, store, job, photos, monkeypatch
):
    monkeypatch.setattr(
        ai_calls, "files_with_top", functools.partial(files_with_top, answer=2)
    )
    monkeypatch.setattr(ai_calls, "listed", functools.partial(listed, answer=2))

    job_files = data(call(client, "list_job_files", {"job_id": job}))["data"]
    machine = data(call(client, "list_files", {"path": str(photos)}))["data"]

    assert (job_files["cut"], len(job_files["entries"])) == (True, 2)
    assert (machine["cut"], len(machine["entries"])) == (True, 2)


def test_list_job_files_lists_an_output_folder_at_a_path(client, store, job):
    out = store.jobs / job / "resized" / "small"
    out.mkdir(parents=True)
    (out / "a.txt").write_text("a", encoding="utf-8")

    found = data(
        call(
            client,
            "list_job_files",
            {"job_id": job, "folder": "output:out", "path": "small"},
        )
    )["data"]

    assert found["full_path"] == str(out)
    assert [entry["name"] for entry in found["entries"]] == ["a.txt"]
    assert found["folder"] == "output:out"


def test_list_job_files_uses_one_places_snapshot(client, store, jobs, job, monkeypatch):
    out = store.jobs / job / "resized" / "small"
    out.mkdir(parents=True)
    (out / "a.txt").write_text("a", encoding="utf-8")
    real_places = jobs.places
    calls = 0

    def changing_places(job_id):
        nonlocal calls
        calls += 1
        found = real_places(job_id)
        if calls == 1:
            return found
        return {"job": found["job"]}

    monkeypatch.setattr(jobs, "places", changing_places)

    found = data(
        call(
            client,
            "list_job_files",
            {"job_id": job, "folder": "output:out", "path": "small"},
        )
    )["data"]

    assert calls == 1
    assert found["full_path"] == str(out)
    assert [entry["name"] for entry in found["entries"]] == ["a.txt"]


@pytest.mark.parametrize(
    ("arguments", "status", "message"),
    [
        (
            {"path": "../x"},
            400,
            "path: takes a relative path inside the place, without '..'",
        ),
        ({"folder": "output:x"}, 404, "no place output:x in job {job}"),
    ],
)
def test_list_job_files_keeps_the_server_s_refusals(
    client, job, arguments, status, message
):
    answer = call(client, "list_job_files", {"job_id": job, **arguments})

    assert said(answer) == (status, message.format(job=job))


def read(client, job_id, **arguments):
    return data(call(client, "read_job_file", {"job_id": job_id, **arguments}))


def test_read_job_file_reads_a_text_from_a_byte_and_says_where_it_ends(
    client, store, job
):
    file = store.jobs / job / "job.settings.json"
    content = file.read_text(encoding="utf-8")

    answer = read(client, job, folder="job", path="job.settings.json", offset=2)

    place = {
        "job_id": job,
        "folder": "job",
        "path": "job.settings.json",
        "full_path": str(file),
        "kind": "application/json",
        "size": len(content),
        "offset": 2,
        "end": len(content),
    }
    assert answer["data"] == {**place, "text": content[2:]}
    head, _, rest = answer["text"].partition("\n")
    assert (json.loads(head), rest) == (place, content[2:])


def test_a_text_holds_at_most_20000_characters_ending_on_a_whole_one(
    client, store, job
):
    (store.jobs / job / "notes.csv").write_text("ü" * 25_000, encoding="utf-8")

    first = read(client, job, folder="job", path="notes.csv")["data"]
    rest = read(client, job, folder="job", path="notes.csv", offset=first["end"])

    assert (first["text"], first["end"], first["kind"]) == (
        "ü" * 20_000,
        40_000,
        "text/csv",
    )
    assert (rest["data"]["text"], rest["data"]["end"]) == ("ü" * 5_000, 50_000)


def test_bytes_that_are_no_text_past_the_first_8192_are_read_as_replacements(
    client, store, job
):
    (store.jobs / job / "mixed").write_bytes(b"a" * 8192 + b"\xff\xfe" + b"\xc3")

    found = read(client, job, folder="job", path="mixed")["data"]

    assert found["text"] == "a" * 8192 + "�" * 3
    assert (found["end"], found["kind"]) == (8195, "text/plain")


def test_a_character_cut_at_a_read_s_end_is_left_for_the_next(client, store, job):
    (store.jobs / job / "faces.txt").write_text("a" + "😀" * 20_000, "utf-8")

    first = read(client, job, folder="job", path="faces.txt")["data"]
    rest = read(client, job, folder="job", path="faces.txt", offset=first["end"])

    assert (first["text"], first["end"]) == ("a" + "😀" * 19_999, 79_997)
    assert (rest["data"]["text"], rest["data"]["end"]) == ("😀", 80_001)


@pytest.mark.parametrize("offset", [6, 7, 10**12, 2**62, 2**63, 2**80])
def test_a_read_from_at_or_past_a_file_s_end_answers_nothing_there(
    client, store, job, offset
):
    file = store.jobs / job / "notes.txt"
    file.write_text("north\n", encoding="utf-8")

    answer = read(client, job, folder="job", path="notes.txt", offset=offset)

    assert answer["data"] == {
        "job_id": job,
        "folder": "job",
        "path": "notes.txt",
        "full_path": str(file),
        "kind": "text/plain",
        "size": 6,
        "offset": offset,
        "end": offset,
        "text": "",
    }


def test_a_read_from_inside_a_character_answers_its_bytes_as_a_replacement(
    client, store, job
):
    (store.jobs / job / "cut.txt").write_text("aé" + "b" * 10, encoding="utf-8")

    found = read(client, job, folder="job", path="cut.txt", offset=2)["data"]

    assert found["text"] == "�" + "b" * 10
    assert found["end"] == 13


@pytest.mark.parametrize(
    ("name", "content", "kind"),
    [
        ("photo.png", b"\x89PNG\r\n\x1a\n\x00\x00", "image/png"),
        ("data.bin", bytes(range(256)), "application/octet-stream"),
        ("latin.txt", "café au lait".encode("latin-1"), "text/plain"),
    ],
)
def test_a_file_that_is_no_text_is_not_read_and_its_address_is_given(
    client, job, name, content, kind
):
    store = client.store
    (store.jobs / job / "resized").mkdir()
    (store.jobs / job / "resized" / name).write_bytes(content)

    answer = read(client, job, folder="output:out", path=name)

    found = answer["data"]
    assert answer["text"] == json.dumps(
        found, separators=(",", ":"), ensure_ascii=False
    )
    assert found == {
        "job_id": job,
        "folder": "output:out",
        "path": name,
        "full_path": str(store.jobs / job / "resized" / name),
        "kind": kind,
        "size": len(content),
        "text": None,
        "address": (
            f"http://127.0.0.1:8800/api/file?job={job}&place=output%3Aout&path={name}"
        ),
    }


def test_a_text_cut_inside_a_character_at_its_first_8192_bytes_is_a_text(
    client, store, job
):
    (store.jobs / job / "long.txt").write_bytes(b"a" * 8191 + "é".encode())

    found = read(client, job, folder="job", path="long.txt")["data"]

    assert found["text"] == "a" * 8191 + "é"


@pytest.mark.parametrize(
    ("path", "status", "message"),
    [
        (".", 400, ". is a folder"),
        ("", 400, "job is a folder"),
        ("../../x", 400, "path: takes a relative path inside the place, without '..'"),
        ("missing.txt", 404, "missing.txt is not there"),
    ],
)
def test_read_job_file_refuses_as_the_page_refuses_a_file(
    client, job, path, status, message
):
    assert said(
        call(client, "read_job_file", {"job_id": job, "folder": "job", "path": path})
    ) == (
        status,
        message,
    )


def test_a_file_that_is_neither_a_file_nor_a_folder_is_refused(client, store, job):
    os.mkfifo(store.jobs / job / "pipe")

    assert said(
        call(client, "read_job_file", {"job_id": job, "folder": "job", "path": "pipe"})
    ) == (400, "pipe is neither a file nor a folder")


def test_a_file_that_cannot_be_read_is_refused_with_403(
    client, store, job, monkeypatch
):
    target = (store.jobs / job / "job.sh").resolve()
    opened = os.open

    def refusing(path, *args, **kwargs):
        if pathlib.Path(path) == target or path == target.name:
            raise PermissionError(13, "Permission denied", str(path))
        return opened(path, *args, **kwargs)

    monkeypatch.setattr(os, "open", refusing)

    assert said(
        call(
            client, "read_job_file", {"job_id": job, "folder": "job", "path": "job.sh"}
        )
    ) == (403, "job.sh cannot be read: Permission denied")


def test_list_files_lists_a_folder_of_the_machine_with_each_full_path(client, photos):
    found = data(call(client, "list_files", {"path": f"{photos}/./"}))["data"]

    assert {key: value for key, value in found.items() if key != "entries"} == {
        "path": str(photos),
        "total": 4,
        "offset": 0,
        "next_offset": None,
        "cut": False,
    }
    assert [(entry["name"], entry["full_path"]) for entry in found["entries"]] == [
        ("trip", str(photos / "trip")),
        ("a.png", str(photos / "a.png")),
        ("b.png", str(photos / "b.png")),
        ("notes.txt", str(photos / "notes.txt")),
    ]
    assert set(found["entries"][0]) == {
        "name",
        "kind",
        "size",
        "modified",
        "full_path",
    }


def test_list_files_of_a_file_gives_it_alone_with_its_full_path(client, photos):
    found = data(call(client, "list_files", {"path": str(photos / "notes.txt")}))

    assert found["data"]["total"] == 1
    assert [
        (entry["name"], entry["kind"], entry["full_path"])
        for entry in found["data"]["entries"]
    ] == [("notes.txt", "file", str(photos / "notes.txt"))]


def test_list_files_answers_a_folder_200_entries_at_a_time(client, tmp_path):
    big = tmp_path / "big"
    big.mkdir()
    for number in range(205):
        (big / f"{number:03}.txt").write_text("x", encoding="utf-8")

    first = data(call(client, "list_files", {"path": str(big)}))["data"]
    second = data(call(client, "list_files", {"path": str(big), "offset": 200}))

    assert (first["total"], first["next_offset"], len(first["entries"])) == (
        205,
        200,
        200,
    )
    assert second["data"]["next_offset"] is None
    assert [entry["name"] for entry in second["data"]["entries"]] == [
        f"{number:03}.txt" for number in range(200, 205)
    ]


def test_read_file_reads_a_text_from_a_byte_and_past_its_end_reads_nothing(
    client, photos
):
    whole = data(call(client, "read_file", {"path": str(photos / "notes.txt")}))
    rest = data(
        call(client, "read_file", {"path": str(photos / "notes.txt"), "offset": 2})
    )
    past = data(
        call(client, "read_file", {"path": str(photos / "notes.txt"), "offset": 99})
    )

    assert whole["data"] == {
        "path": str(photos / "notes.txt"),
        "kind": "text/plain",
        "size": 6,
        "offset": 0,
        "end": 6,
        "text": "north\n",
    }
    assert whole["text"] == (
        '{"path":"' + str(photos / "notes.txt") + '","kind":"text/plain","size":6,'
        '"offset":0,"end":6}\nnorth\n'
    )
    assert (rest["data"]["text"], rest["data"]["end"]) == ("rth\n", 6)
    assert (past["data"]["text"], past["data"]["end"]) == ("", 99)


def test_read_file_of_a_file_that_is_not_text_gives_its_kind_and_size_alone(
    client, photos
):
    found = data(call(client, "read_file", {"path": str(photos / "a.png")}))

    assert found["data"] == {
        "path": str(photos / "a.png"),
        "kind": "image/png",
        "size": 4,
        "text": None,
    }


@pytest.mark.parametrize("tool", ["list_files", "read_file"])
def test_a_relative_path_and_one_not_there_are_refused(client, photos, tool):
    relative = said(call(client, tool, {"path": "photos"}))
    missing = said(call(client, tool, {"path": str(photos / "gone")}))

    assert relative == (400, ABSOLUTE)
    assert missing == (404, f"{photos / 'gone'} is not there")


def test_a_pipe_a_socket_and_a_device_are_listed_as_other_and_never_read(
    client, photos, monkeypatch
):
    os.mkfifo(photos / "pipe")
    held = socket.socket(socket.AF_UNIX)
    monkeypatch.chdir(photos)
    held.bind("sock")
    try:
        listing = data(call(client, "list_files", {"path": str(photos)}))["data"]
        kinds = {entry["name"]: entry["kind"] for entry in listing["entries"]}
        pipe = said(call(client, "read_file", {"path": str(photos / "pipe")}))
        bound = said(call(client, "read_file", {"path": str(photos / "sock")}))
    finally:
        held.close()

    assert (kinds["pipe"], kinds["sock"]) == ("other", "other")
    assert pipe == (400, f"{photos / 'pipe'} is neither a file nor a folder")
    assert bound == (400, f"{photos / 'sock'} is neither a file nor a folder")


def test_a_folder_read_and_a_folder_that_cannot_be_listed_are_refused(
    client, photos, monkeypatch
):
    folder = said(call(client, "read_file", {"path": str(photos)}))
    scandir = os.scandir

    def refusing(path):
        if isinstance(path, int):
            raise PermissionError(13, "Permission denied")
        return scandir(path)

    monkeypatch.setattr(os, "scandir", refusing)

    assert folder == (400, f"{photos} is a folder")
    assert said(call(client, "list_files", {"path": str(photos)})) == (
        403,
        f"{photos} cannot be read: Permission denied",
    )


def test_the_store_s_jobs_are_refused_to_read_file_and_read_by_read_job_file(
    client, store, job
):
    log = store.jobs / job / "job.log"
    log.write_text("resized\n", encoding="utf-8")

    refused = said(call(client, "read_file", {"path": str(log)}))
    listing = said(call(client, "list_files", {"path": str(store.root)}))
    read = data(
        call(
            client, "read_job_file", {"job_id": job, "folder": "job", "path": "job.log"}
        )
    )

    assert refused == (
        403,
        (
            f"{log} is closed to AI programs: {store.jobs} holds the server's jobs; "
            "list_job_files and read_job_file read a job's files"
        ),
    )
    assert listing == (
        403,
        f"{store.root} is closed to AI programs: {store.root} is the server's store",
    )
    assert read["data"]["text"] == "resized\n"


def test_every_tool_has_a_handler(client, job):
    answers = {
        tool.name: call(client, tool.name, {}).json().get("error", "") for tool in TOOLS
    }

    assert [
        name for name, error in answers.items() if error.startswith("there is no tool")
    ] == []


def test_list_files_and_read_file_report_resolved_path_across_symlink_dot_dot(
    client, tmp_path
):
    a_dir = tmp_path / "a"
    a_dir.mkdir()
    (a_dir / "from_a.txt").write_text("from a\n", encoding="utf-8")
    b_dir = tmp_path / "sub" / "b"
    (b_dir / "inner").mkdir(parents=True)
    (b_dir / "from_b.txt").write_text("from b\n", encoding="utf-8")
    (a_dir / "jump").symlink_to(b_dir / "inner")

    listed_data = data(call(client, "list_files", {"path": f"{a_dir}/jump/.."}))["data"]
    read_data = data(
        call(client, "read_file", {"path": f"{a_dir}/jump/../from_b.txt"})
    )["data"]

    resolved_b = b_dir.resolve()
    assert listed_data["path"] == str(resolved_b)
    entries = {entry["name"]: entry["full_path"] for entry in listed_data["entries"]}
    assert entries["from_b.txt"] == str(resolved_b / "from_b.txt")
    assert "from_a.txt" not in entries
    assert read_data["path"] == str(resolved_b / "from_b.txt")
    assert read_data["text"] == "from b\n"


def test_list_files_and_read_file_return_403_inside_unreadable_folder(client, tmp_path):
    if os.geteuid() == 0:
        pytest.skip("root reads every folder; this needs an account that is not root")
    locked = tmp_path / "locked"
    locked.mkdir()
    secret = locked / "note.txt"
    secret.write_text("hidden\n", encoding="utf-8")
    locked.chmod(0o000)
    try:
        assert said(call(client, "list_files", {"path": str(secret)})) == (
            403,
            f"{secret} cannot be read: Permission denied",
        )
        assert said(call(client, "read_file", {"path": str(secret)})) == (
            403,
            f"{secret} cannot be read: Permission denied",
        )
    finally:
        locked.chmod(0o700)


def test_list_files_and_read_file_return_403_inside_a_folder_that_may_not_be_passed(
    client, tmp_path, monkeypatch
):
    locked = tmp_path / "locked"
    locked.mkdir()
    secret = locked / "note.txt"
    secret.write_text("hidden\n", encoding="utf-8")
    unreadable(monkeypatch, locked, 0)

    assert said(call(client, "list_files", {"path": str(secret)})) == (
        403,
        f"{secret} cannot be read: Permission denied",
    )
    assert said(call(client, "read_file", {"path": str(secret)})) == (
        403,
        f"{secret} cannot be read: Permission denied",
    )
