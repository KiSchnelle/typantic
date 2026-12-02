"""The jobs over HTTP: launched, listed, read, stopped, deleted, and their changes."""

import asyncio
import errno
import json
import os
import threading
import time

import pytest
from conftest import NOTICE, Clock, Fake, fresh_id, programs
from starlette.testclient import TestClient

from typantic import _names
from typantic.server.ai_calls import Calls
from typantic.server.http import OFFSET, STOPPING, _operated, application
from typantic.server.jobs import LOG_PIECE, Event, Jobs, Launch
from typantic.server.locations import Refused
from typantic.server.states import Gone, Listed
from typantic.server.store import Store
from typantic.server.tools import Tools

TOKEN = "vQ3kT9xLr2mWb7nY0sPq4Hc8"
SECRET = bytes(range(32))
"""The secret of the start the application is made for."""
NAME = f"{_names.PACKAGE}_3f1c9a0b5e27"
"""The name of the cookie the application is given."""
COOKIE = f"{NAME}={TOKEN}"
HELD = {"cookie": COOKIE}
SENT = {**HELD, "content-type": "application/json"}
KEY = "c41b6a0e-5d2f-4c8e-9a37-0f1d2e3b4a59"
DEADLINE = 30.0
STARTED = "started 1 2026-11-17T14:07:51Z node12 30211"
ENDED = "ended 1 2026-11-17T14:21:38Z 0"


@pytest.fixture(autouse=True)
def zone(monkeypatch):
    monkeypatch.setenv("TZ", "Europe/Berlin")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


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
    made.write_default()
    return made


@pytest.fixture
def fake(store):
    return Fake(store.jobs)


@pytest.fixture
def jobs(store, tools, fake):
    return Jobs(
        store, tools, kinds={"local": fake}, clock=Clock(), every=None, delete_wait=0
    )


@pytest.fixture
def client(tools, store, jobs):
    with TestClient(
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
    ) as made:
        yield made


def launch(client, **fields):
    body = {
        "key": KEY,
        "project": "default",
        "location": "here",
        "app": "imgtool",
        "words": ["resize"],
        "version": "1.2",
        "given": {"folder": "/data/lab/2026-11-16", "width": 1024},
        **fields,
    }
    return client.post("/api/jobs", headers=SENT, content=json.dumps(body))


def refused(answer, status, message):
    assert (answer.status_code, answer.json()) == (status, {"error": message})


def status(store, job_id, *lines):
    (store.jobs / job_id / "job.status").write_text(
        "".join(f"{line}\n" for line in lines), encoding="utf-8"
    )


def test_a_launch_answers_201_with_the_job_and_200_when_sent_again(client):
    first = launch(client)
    again = launch(client)

    assert first.status_code == 201
    assert first.json()["existing"] is False
    job = first.json()["job"]
    assert (job["state"], job["message"], job["name"]) == ("queued", "starting", None)
    assert again.status_code == 200
    assert again.json() == {"job": job, "existing": True, "notices": []}
    assert first.json()["notices"] == []


def test_a_launch_and_a_restart_answer_the_notices_of_the_tool_s_check(
    client, store, jobs, noticing
):
    launched = launch(client).json()
    status(store, launched["job"]["id"], STARTED, ENDED)
    jobs.follow()

    restarted = restart(client, launched["job"]["id"]).json()

    assert launched["notices"] == restarted["notices"] == [NOTICE]
    assert list(launched) == list(restarted) == ["job", "existing", "notices"]


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        pytest.param({"nmae": "x"}, "nmae: Extra inputs are not permitted", id="extra"),
        pytest.param({"version": 1.2}, "version: Input should be a valid string"),
        pytest.param({"key": ""}, "key: String should have at least 1 character"),
        pytest.param(
            {"key": "k" * 201}, "key: String should have at most 200 characters"
        ),
        pytest.param(
            {"name": "n" * 201}, "name: String should have at most 200 characters"
        ),
    ],
)
def test_a_launch_of_the_wrong_shape_is_refused_with_400(
    client, store, fields, message
):
    refused(launch(client, **fields), 400, message)
    assert list(store.jobs.iterdir()) == []


def test_a_launch_without_its_version_is_refused(client):
    body = {
        "key": KEY,
        "project": "default",
        "location": "here",
        "app": "imgtool",
        "words": ["resize"],
        "given": {},
    }

    answer = client.post("/api/jobs", headers=SENT, content=json.dumps(body))

    refused(answer, 400, "version: Field required")


def test_a_launch_refused_by_a_check_answers_its_refusal(client):
    refused(launch(client, project="scop"), 404, "no project is named 'scop'")
    problems = launch(client, given={"folder": "/data", "width": 50})

    assert problems.status_code == 422
    assert problems.json()["error"] == "the tool refuses these settings"
    assert [found["path"] for found in problems.json()["problems"]] == [["width"]]


def test_the_jobs_are_listed_newest_first_and_by_project(client, store):
    (store.projects / "lab.json").write_text(
        '{"locations": {"here": {"kind": "local"}}}', encoding="utf-8"
    )
    first = launch(client).json()["job"]["id"]
    second = launch(client, key="k2", project="lab").json()["job"]["id"]

    every = client.get("/api/jobs", headers=HELD).json()["jobs"]
    lab = client.get("/api/jobs?project=lab", headers=HELD).json()["jobs"]
    none = client.get("/api/jobs?project=nothing", headers=HELD).json()["jobs"]

    assert [job["id"] for job in every] == sorted([first, second], reverse=True)
    assert [job["id"] for job in lab] == [second]
    assert none == []


def test_a_job_is_read_whole(client, store, jobs, fake):
    job_id = launch(client).json()["job"]["id"]
    folder = store.jobs / job_id
    status(store, job_id, STARTED, "the tool wrote this", ENDED)
    (folder / "job.result.json").write_text('{"images": 412}\n', encoding="utf-8")
    jobs.follow()

    answer = client.get(f"/api/jobs/{job_id}", headers=HELD)

    assert answer.status_code == 200
    found = answer.json()
    assert list(found) == ["job", "record", "settings", "status", "result", "places"]
    assert (found["job"]["state"], found["job"]["message"]) == ("done", "exit status 0")
    assert found["record"] == json.loads((folder / "job.json").read_text("utf-8"))
    assert found["settings"] == {"folder": "/data/lab/2026-11-16", "width": 1024}
    assert found["status"] == [STARTED, ENDED]
    assert found["result"] == {"images": 412}
    assert found["places"] == [
        {"place": "job", "path": str(folder)},
        {"place": "output:out", "path": str(folder / "resized")},
    ]


def test_a_job_s_result_and_settings_that_are_no_json_are_null(client, store):
    job_id = launch(client).json()["job"]["id"]
    folder = store.jobs / job_id
    (folder / "job.result.json").write_text("{", encoding="utf-8")
    (folder / "job.settings.json").unlink()

    found = client.get(f"/api/jobs/{job_id}", headers=HELD).json()

    assert (found["settings"], found["result"], found["status"]) == (None, None, [])


@pytest.mark.parametrize(
    ("method", "route"),
    [
        ("GET", "/api/jobs/20261117-140509-3fb0"),
        ("GET", "/api/jobs/20261117-140509-3fb0/log"),
        ("POST", "/api/jobs/20261117-140509-3fb0/stop"),
        ("DELETE", "/api/jobs/20261117-140509-3fb0"),
    ],
)
def test_a_job_that_is_not_there_answers_404(client, method, route):
    refused(
        client.request(method, route, headers=HELD),
        404,
        "no job is named '20261117-140509-3fb0'",
    )


def log(client, job_id, offset=None):
    params = {} if offset is None else {"offset": offset}
    answer = client.get(f"/api/jobs/{job_id}/log", headers=HELD, params=params)
    assert answer.status_code == 200
    return answer.json()


def test_a_log_is_read_from_an_offset_in_whole_characters(client, store):
    job_id = launch(client).json()["job"]["id"]
    file = store.jobs / job_id / "job.log"
    head = b"a" * (LOG_PIECE - 1)
    file.write_bytes(head + "é\n".encode())

    first = log(client, job_id)
    second = log(client, job_id, first["offset"])
    third = log(client, job_id, second["offset"])

    size = LOG_PIECE + 2
    assert first == {
        "run": 1,
        "from": 0,
        "offset": LOG_PIECE - 1,
        "size": size,
        "text": head.decode(),
    }
    assert second == {
        "run": 1,
        "from": LOG_PIECE - 1,
        "offset": size,
        "size": size,
        "text": "é\n",
    }
    assert third == {"run": 1, "from": size, "offset": size, "size": size, "text": ""}


def test_a_log_read_past_its_end_starts_again_from_0(client, store):
    job_id = launch(client).json()["job"]["id"]
    (store.jobs / job_id / "job.log").write_bytes(b"new\n\xff")

    assert log(client, job_id, 9817) == {
        "run": 1,
        "from": 0,
        "offset": 5,
        "size": 5,
        "text": "new\n�",
    }


def test_a_missing_log_is_empty(client):
    job_id = launch(client).json()["job"]["id"]

    assert log(client, job_id, 50) == {
        "run": 1,
        "from": 0,
        "offset": 0,
        "size": 0,
        "text": "",
    }


@pytest.mark.parametrize("offset", ["-1", "x", "1.5", "", " 1", "²", "9" * 5000])
def test_a_log_s_offset_is_a_whole_number_from_0(client, offset):
    job_id = launch(client).json()["job"]["id"]

    answer = client.get(
        f"/api/jobs/{job_id}/log", headers=HELD, params={"offset": offset}
    )

    refused(answer, 400, OFFSET)


def restart(client, job_id, **fields):
    sent = {"key": "k2", "version": "1.2", "overwrite": True, **fields}
    return client.post(
        f"/api/jobs/{job_id}/restart", headers=SENT, content=json.dumps(sent)
    )


def test_a_restart_answers_200_with_the_new_run_and_whether_its_key_had(
    client, store, jobs
):
    job_id = launch(client).json()["job"]["id"]
    status(store, job_id, STARTED, ENDED)
    jobs.follow()
    given = {"folder": "/data/lab/2026-11-16", "width": 1200}

    first = restart(client, job_id, given=given, location_changes={})
    again = restart(client, job_id)

    assert first.status_code == 200
    assert first.json()["existing"] is False
    job = first.json()["job"]
    assert (job["run"], job["state"], job["message"]) == (2, "queued", "starting")
    assert again.status_code == 200
    assert again.json() == {"job": job, "existing": True, "notices": []}
    settings = (store.jobs / job_id / "job.settings.json").read_text("utf-8")
    assert json.loads(settings) == given


def test_the_routes_launch_and_run_again_as_the_person(client, store, jobs, fake):
    programs(store, "helper")
    launched = launch(client).json()["job"]
    by_helper = jobs.launch(Launch.model_validate(body(key="k-helper")), by="helper")
    job_id = by_helper.job["id"]
    status(store, job_id, STARTED, ENDED)
    jobs.follow()

    restarted = restart(client, job_id).json()["job"]
    fake.present[job_id] = Listed(30211, "node12", None)
    jobs.follow()
    stopped = client.post(f"/api/jobs/{job_id}/stop", headers=HELD).json()["job"]
    page = client.get(f"/api/jobs/{launched['id']}", headers=HELD).json()

    assert (by_helper.job["by"], launched["by"], page["record"]["by"]) == (
        "helper",
        None,
        None,
    )
    assert (restarted["run"], restarted["by"], stopped["by"]) == (2, None, None)
    record = json.loads((store.jobs / job_id / "job.json").read_text("utf-8"))
    assert (record["key"], record["by"]) == ("k2", None)
    listed = client.get("/api/jobs", headers=HELD).json()["jobs"]
    assert [job["by"] for job in listed] == [None, None]


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        pytest.param({"nmae": "x"}, "nmae: Extra inputs are not permitted", id="extra"),
        pytest.param({"version": 1.2}, "version: Input should be a valid string"),
        pytest.param({"key": ""}, "key: String should have at least 1 character"),
        pytest.param(
            {"location_changes": []},
            "location_changes: Input should be a valid dictionary",
        ),
    ],
)
def test_a_restart_of_the_wrong_shape_is_refused_with_400(client, fields, message):
    refused(restart(client, "20261117-140509-3fb0", **fields), 400, message)


def test_a_restart_without_its_version_is_refused(client):
    answer = client.post(
        "/api/jobs/20261117-140509-3fb0/restart",
        headers=SENT,
        content=json.dumps({"key": "k2"}),
    )

    refused(answer, 400, "version: Field required")


def test_a_restart_of_no_job_answers_404(client):
    refused(
        restart(client, "20261117-140509-3fb0"),
        404,
        "no job is named '20261117-140509-3fb0'",
    )


def test_a_stop_answers_the_job_and_whether_it_was_sent(client, jobs, fake):
    job_id = launch(client).json()["job"]["id"]
    fake.present[job_id] = Listed(30211, "node12", None)
    jobs.follow()

    answer = client.post(f"/api/jobs/{job_id}/stop", headers=HELD)

    assert answer.status_code == 200
    assert answer.json()["sent"] is True
    assert answer.json()["job"]["stop_asked"] is True
    assert fake.signals == [(job_id, "TERM")]


def test_a_stop_of_a_job_that_ended_is_refused_with_409(client, fake):
    fake.outcome = Refused("no")
    job_id = launch(client).json()["job"]["id"]

    answer = client.post(f"/api/jobs/{job_id}/stop", headers=HELD)

    refused(answer, 409, f"job {job_id} has ended")


def test_a_delete_of_a_job_that_ended_removes_its_folder_and_frees_its_key(
    client, store, jobs, fake
):
    job_id = launch(client).json()["job"]["id"]
    status(store, job_id, STARTED, ENDED)
    jobs.follow()
    events = []
    jobs.listen(events.append)

    answer = client.delete(f"/api/jobs/{job_id}", headers=HELD)

    assert answer.status_code == 200
    assert answer.json() == {"id": job_id, "left": [], "note": None}
    assert not (store.jobs / job_id).exists()
    assert events == [Event("deleted", {"id": job_id})]
    assert client.get(f"/api/jobs/{job_id}", headers=HELD).status_code == 404
    assert launch(client).status_code == 201
    assert fake.signals == []


def test_a_delete_stops_a_running_job_and_waits_for_its_end(store, tools):
    fake = Fake(store.jobs)
    jobs = Jobs(store, tools, kinds={"local": fake}, every=0.01, delete_wait=DEADLINE)
    job_id = jobs.launch(Launch.model_validate(body()), by=None)[0]["id"]
    fake.present[job_id] = Listed(30211, "node12", None)
    status(store, job_id, STARTED)
    jobs.follow()

    def signal(record, listed, name):
        status(store, job_id, STARTED, "ended 1 2026-11-17T14:21:38Z 143")
        fake.present[job_id] = Gone(None)
        fake.signals.append((record.id, name))
        return True

    fake.signal = signal
    with jobs.watching():
        deleted = jobs.delete(job_id)

    assert deleted == {"id": job_id, "left": [], "note": None}
    assert fake.signals == [(job_id, "TERM")]
    assert not (store.jobs / job_id).exists()


def body(**fields):
    return {
        "key": KEY,
        "project": "default",
        "location": "here",
        "app": "imgtool",
        "words": ["resize"],
        "version": "1.2",
        "given": {"folder": "/data/lab/2026-11-16", "width": 1024},
        **fields,
    }


def test_a_delete_of_a_job_that_does_not_end_says_where_it_may_still_run(
    client, store, jobs
):
    job_id = launch(client).json()["job"]["id"]

    answer = client.delete(f"/api/jobs/{job_id}", headers=HELD).json()

    assert answer == {
        "id": job_id,
        "left": [],
        "note": "the job had not ended after 0 s; it may still run at this machine",
    }
    assert not (store.jobs / job_id).exists()


@pytest.mark.parametrize(
    ("fields", "where"),
    [
        ({"location": {"name": "far", "kind": "ssh", "host": "gpu1"}}, "gpu1"),
        (
            {"location": {"name": "gpu", "kind": "slurm"}, "scheduler_id": "98765"},
            "Slurm job 98765",
        ),
        (
            {"location": {"name": "pbs", "kind": "pbs"}, "scheduler_id": "1234.pbs01"},
            "PBS job 1234.pbs01",
        ),
        (
            {
                "location": {
                    "name": "boxed",
                    "kind": "container",
                    "engine": "docker",
                    "image": "example/imgtool:1.2",
                }
            },
            "this machine",
        ),
    ],
)
def test_a_delete_s_note_names_where_the_job_may_run(store, tools, job, fields, where):
    job_id = fresh_id()
    job(store.jobs, job_id, **{"scheduler_id": None, "state": None, **fields})
    status(store, job_id, STARTED)
    jobs = Jobs(store, tools, kinds={}, every=None, delete_wait=0)

    note = jobs.delete(job_id)["note"]

    assert note == f"the job had not ended after 0 s; it may still run at {where}"


def test_a_delete_names_what_stays_of_the_folder(client, store, monkeypatch):
    job_id = launch(client).json()["job"]["id"]
    folder = store.jobs / job_id
    (folder / "resized").mkdir()
    (folder / "resized" / "a.png.txt").write_text("x", encoding="utf-8")
    real = os.unlink

    def unlink(path, *, dir_fd=None):
        if path == "a.png.txt":
            raise PermissionError(errno.EACCES, os.strerror(errno.EACCES))
        real(path, dir_fd=dir_fd)

    monkeypatch.setattr(os, "unlink", unlink)

    answer = client.delete(f"/api/jobs/{job_id}", headers=HELD).json()

    assert answer["left"] == [
        f"{folder / 'resized' / 'a.png.txt'} (Permission denied)",
        f"{folder / 'resized'} (Directory not empty)",
        f"{folder} (Directory not empty)",
    ]
    assert not (folder / "job.json").exists()


def test_a_folder_removed_by_hand_leaves_nothing(client, store, fake):
    fake.outcome = Refused("no")
    job_id = launch(client).json()["job"]["id"]
    for file in (store.jobs / job_id).iterdir():
        file.unlink()
    (store.jobs / job_id).rmdir()

    answer = client.delete(f"/api/jobs/{job_id}", headers=HELD).json()

    assert answer["left"] == []


def test_a_job_being_deleted_refuses_a_stop_and_another_delete(client, jobs):
    job_id = launch(client).json()["job"]["id"]
    jobs._jobs[job_id].deleting = True

    refused(
        client.post(f"/api/jobs/{job_id}/stop", headers=HELD),
        409,
        f"job {job_id} is being deleted",
    )
    refused(
        client.delete(f"/api/jobs/{job_id}", headers=HELD),
        409,
        f"job {job_id} is being deleted",
    )


def test_a_delete_whose_stop_cannot_be_written_is_refused_and_can_be_tried_again(
    client, jobs, monkeypatch
):
    job_id = launch(client).json()["job"]["id"]

    def write_stop(self, job_id, at):
        raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))

    with monkeypatch.context() as patched:
        patched.setattr(Store, "write_stop", write_stop)
        refused(
            client.delete(f"/api/jobs/{job_id}", headers=HELD),
            500,
            "the job's folder cannot be written: No space left on device",
        )
    assert client.delete(f"/api/jobs/{job_id}", headers=HELD).status_code == 200


def test_a_pass_that_took_a_job_before_its_delete_passes_it_over(store, tools, fake):
    jobs = Jobs(store, tools, kinds={"local": fake}, every=None, delete_wait=0)
    job_id = jobs.launch(Launch.model_validate(body()), by=None)[0]["id"]
    jobs.follow()
    taken = jobs._jobs[job_id]
    events = []
    jobs.listen(events.append)
    jobs.delete(job_id)

    jobs._look(taken, Clock()())

    assert [event.kind for event in events] == ["job", "deleted"]


def stream(app, act, enough):
    """Open the stream of changes, act in a thread, and read until enough came.

    Returns:
        The answer's start, the text of each piece of the stream, and whether
        the stream stopped listening once it ended.
    """

    async def run():
        pieces = []
        started = []
        disconnect = asyncio.Event()
        asked = []

        async def receive():
            if not asked:
                asked.append(True)
                return {"type": "http.request", "body": b"", "more_body": False}
            await disconnect.wait()
            return {"type": "http.disconnect"}

        async def send(message):
            if message["type"] == "http.response.start":
                started.append(message)
                await asyncio.to_thread(act)
            elif message.get("body"):
                pieces.append(message["body"].decode())
                if enough(pieces):
                    disconnect.set()

        scope = {
            "type": "http",
            "asgi": {"version": "3.0", "spec_version": "2.3"},
            "http_version": "1.1",
            "method": "GET",
            "scheme": "http",
            "path": "/api/events",
            "raw_path": b"/api/events",
            "query_string": b"",
            "root_path": "",
            "headers": [
                (b"host", b"127.0.0.1:8800"),
                (b"cookie", COOKIE.encode()),
            ],
            "client": ("127.0.0.1", 50000),
            "server": ("127.0.0.1", 8800),
        }
        await asyncio.wait_for(app(scope, receive, send), DEADLINE)
        return started, pieces

    return asyncio.run(run())


def test_the_stream_sends_each_change_as_an_event(tools, store, jobs):
    app = application(
        tools,
        store,
        jobs,
        calls=Calls(tools, store, jobs, port=8800),
        secret=SECRET,
        token=TOKEN,
        cookie=NAME,
        machine="login1",
    )
    made = []

    def act():
        summary, _, _ = jobs.launch(Launch.model_validate(body()), by=None)
        made.append(summary)
        jobs.delete(summary["id"])

    started, pieces = stream(app, act, lambda pieces: len(pieces) == 3)

    [start] = started
    headers = dict(start["headers"])
    assert start["status"] == 200
    assert headers[b"content-type"].startswith(b"text/event-stream")
    assert headers[b"cache-control"] == b"no-store"
    [summary] = made
    stopped = {**summary, "stop_asked": True}
    assert pieces == [
        f"event: job\ndata: {json.dumps(summary)}\n\n",
        f"event: job\ndata: {json.dumps(stopped)}\n\n",
        f"event: deleted\ndata: {json.dumps({'id': summary['id']})}\n\n",
    ]
    assert jobs._listeners == []


def test_the_stream_pings_after_a_while_without_an_event(tools, store, jobs):
    app = application(
        tools,
        store,
        jobs,
        calls=Calls(tools, store, jobs, port=8800),
        secret=SECRET,
        token=TOKEN,
        cookie=NAME,
        machine="login1",
        ping=0.01,
    )

    _, pieces = stream(app, lambda: None, lambda pieces: len(pieces) == 2)

    assert pieces == ["event: ping\ndata: {}\n\n"] * 2
    assert jobs._listeners == []


def test_a_change_from_another_thread_reaches_an_open_stream(tools, store, jobs):
    app = application(
        tools,
        store,
        jobs,
        calls=Calls(tools, store, jobs, port=8800),
        secret=SECRET,
        token=TOKEN,
        cookie=NAME,
        machine="login1",
    )

    def act():
        thread = threading.Thread(
            target=jobs.launch,
            args=(Launch.model_validate(body()),),
            kwargs={"by": None},
        )
        thread.start()
        thread.join(DEADLINE)

    _, pieces = stream(app, act, lambda pieces: True)

    [piece] = pieces
    assert piece.startswith("event: job\ndata: ")
    assert json.loads(piece.split("data: ", 1)[1])["state"] == "queued"


def until(condition):
    deadline = time.monotonic() + DEADLINE
    while not condition():
        assert time.monotonic() < deadline, "the condition did not come to hold"
        time.sleep(0.01)


def test_a_stop_of_the_server_cuts_a_delete_s_wait_short_and_its_note_says_so(
    store, tools
):
    fake = Fake(store.jobs)
    jobs = Jobs(store, tools, kinds={"local": fake}, every=None, delete_wait=DEADLINE)
    job_id = jobs.launch(Launch.model_validate(body()), by=None)[0]["id"]
    fake.present[job_id] = Listed(30211, "node12", None)
    status(store, job_id, STARTED)
    jobs.follow()
    deleted = []
    deleting = threading.Thread(target=lambda: deleted.append(jobs.delete(job_id)))
    deleting.start()
    until(lambda: jobs._jobs[job_id].deleting)

    jobs.halt()
    deleting.join(DEADLINE)

    assert deleted == [
        {
            "id": job_id,
            "left": [],
            "note": (
                "the server stopped before the job ended; it may still run at this "
                "machine"
            ),
        }
    ]
    assert not (store.jobs / job_id).exists()


def test_once_the_server_stops_every_request_is_refused_with_503(client, jobs):
    jobs.halt()

    answers = [
        client.get("/api/tools", headers=HELD),
        client.get("/login", params={"token": TOKEN}, follow_redirects=False),
        client.post("/api/jobs", headers=HELD, json=body()),
        client.get("/api/events", headers=HELD),
    ]

    assert [answer.status_code for answer in answers] == [503] * 4
    assert {answer.json()["error"] for answer in answers} == {STOPPING}
    assert client.get("/api/tools").status_code == 401
    assert list(jobs.store.jobs.iterdir()) == []


def test_an_operation_that_would_begin_once_the_server_stops_is_refused(jobs):
    called = []
    jobs.halt()

    answer = asyncio.run(_operated(jobs, lambda: called.append(True)))

    assert (answer.status_code, json.loads(answer.body)) == (503, {"error": STOPPING})
    assert called == []


def test_the_server_s_stop_waits_for_the_operations_under_way(jobs):
    begun = threading.Event()
    release = threading.Event()
    seen = []

    def operate():
        with jobs.operation() as counted:
            seen.append(counted)
            begun.set()
            release.wait(DEADLINE)

    operating = threading.Thread(target=operate)
    operating.start()
    begun.wait(DEADLINE)
    halting = threading.Thread(target=jobs.halt)
    halting.start()
    until(lambda: jobs.halted)
    waited = halting.is_alive()
    with jobs.operation() as late:
        seen.append(late)
    release.set()
    operating.join(DEADLINE)
    halting.join(DEADLINE)

    assert waited
    assert not halting.is_alive()
    assert seen == [True, False]


def test_the_server_s_stop_ends_every_open_stream_and_tells_later_listeners(
    tools, store, jobs
):
    app = application(
        tools,
        store,
        jobs,
        calls=Calls(tools, store, jobs, port=8800),
        secret=SECRET,
        token=TOKEN,
        cookie=NAME,
        machine="login1",
    )

    started, pieces = stream(app, jobs.halt, lambda pieces: False)
    later = []
    jobs.listen(later.append)

    assert [start["status"] for start in started] == [200]
    assert pieces == []
    assert jobs._listeners == [later.append]
    assert later == [None]


def test_a_launch_without_a_required_secret_the_job_reads_from_its_variable_starts(
    client, store
):
    answer = launch(client, words=["upload"], given={"folder": str(store.root)})

    assert answer.status_code == 201
    assert answer.json()["job"]["words"] == ["upload"]
    assert [folder.name for folder in store.jobs.iterdir()] == [
        answer.json()["job"]["id"]
    ]


def test_a_launch_with_a_value_at_a_required_secret_names_its_variable(client, store):
    given = {"folder": str(store.root), "token": "t0k3n"}

    answer = launch(client, words=["upload"], given=given)

    refused(
        answer,
        400,
        "token: a secret does not pass through the server; the job reads it from "
        "IMGTOOL_TOKEN where it runs",
    )
    assert list(store.jobs.iterdir()) == []
