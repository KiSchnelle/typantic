"""An AI program lists, follows and stops jobs through the private file."""

import json
import threading
import time
from importlib import metadata

import pytest
from conftest import Clock, Fake, programs
from starlette.testclient import TestClient

from typantic import _names
from typantic.server.ai_calls import Calls
from typantic.server.http import private_application
from typantic.server.jobs import Jobs, Launch
from typantic.server.states import Listed
from typantic.server.store import Store
from typantic.server.tools import Tools

VERSION = metadata.version(_names.PACKAGE)
DEADLINE = 30.0
EARLY = 5.0
"""How long a wait that ends early may take, well below the 30 s it asks for."""

OUTLAST = DEADLINE + EARLY
"""How long a test waits for a wait's thread: past a wait's 30 s, so that a
wait that runs to its end has ended, and is told by its time, before the
test's client closes."""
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
    """A store with the default project, holiday, and helper and other."""
    monkeypatch.setenv("HOME", "/home/ana")
    made = Store(tmp_path / "store")
    made.projects.mkdir(parents=True)
    made.jobs.mkdir()
    made.write_default()
    (made.projects / "holiday.json").write_text(
        json.dumps({"locations": {"here": {"kind": "local"}}}), encoding="utf-8"
    )
    programs(made, "helper", "other")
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
        store, tools, kinds={"local": fake}, clock=clock, every=None, delete_wait=0.05
    )


@pytest.fixture
def closing():
    return threading.Event()


@pytest.fixture
def client(tools, store, jobs, closing):
    calls = Calls(tools, store, jobs, port=8800)
    with TestClient(private_application(calls, jobs, closing=closing)) as made:
        yield made


def call(client, tool, arguments=None, *, caller="helper"):
    document = {
        "version": VERSION,
        "caller": caller,
        "tool": tool,
        "arguments": arguments or {},
    }
    return client.post("/call", json=document)


def data(answer):
    assert answer.status_code == 200, answer.text
    return answer.json()["data"]


def said(answer):
    found = answer.json()
    assert found["text"] == found["error"]
    return answer.status_code, found["error"]


def launched(jobs, clock, by, *, words=("resize",), project="default", key=None):
    """A job launched by who is named, a second after the last."""
    clock.advance(1)
    request = Launch(
        key=key or f"k-{clock.now:%H%M%S}",
        project=project,
        location="here",
        app="imgtool",
        words=list(words),
        version="1.2",
        given={"folder": "/f"} if words == ("resize",) else {},
    )
    return jobs.launch(request, by=by).job["id"]


def running(store, jobs, fake, job_id):
    """Make a job run: its start line written, its location listing it."""
    (store.jobs / job_id / "job.status").write_text(
        "started 1 2026-11-17T14:07:51Z node12 30211\n", encoding="utf-8"
    )
    fake.present[job_id] = Listed(30211, "node12", None)
    jobs.follow()


def ended(store, jobs, job_id, status=0, log=""):
    """End a job's run with a status, its log written first."""
    folder = store.jobs / job_id
    (folder / "job.log").write_text(log, encoding="utf-8")
    (folder / "job.status").write_text(
        "started 1 2026-11-17T14:07:51Z node12 30211\n"
        f"ended 1 2026-11-17T14:21:38Z {status}\n",
        encoding="utf-8",
    )
    jobs.follow()


@pytest.fixture
def several(jobs, clock):
    """Four jobs, their ids oldest first.

    The person's resize, helper's wait, other's fail, helper's resize in holiday.
    """
    return [
        launched(jobs, clock, None),
        launched(jobs, clock, "helper", words=("wait",)),
        launched(jobs, clock, "other", words=("fail",)),
        launched(jobs, clock, "helper", project="holiday"),
    ]


def ids(found):
    return [row["job_id"] for row in found["jobs"]]


def test_list_jobs_lists_every_job_newest_first_with_its_row(client, several):
    found = data(call(client, "list_jobs"))

    assert ids(found) == several[::-1]
    assert found["more"] == 0
    first = found["jobs"][-1]
    assert first == {
        "job_id": several[0],
        "name": None,
        "command": "imgtool resize",
        "project": "default",
        "location": "here",
        "state": "queued",
        "message": first["message"],
        "final": False,
        "runs_until_stopped": False,
        "launched_by": "the person",
        "launched": "2026-11-17T14:05:10Z",
        "ended": None,
    }
    assert found["jobs"][2]["runs_until_stopped"] is True
    assert found["jobs"][2]["launched_by"] == "helper"


@pytest.mark.parametrize(
    ("arguments", "picked", "more"),
    [
        ({"project": "holiday"}, [3], 0),
        ({"command": "imgtool resize"}, [3, 0], 0),
        ({"command": "imgtool"}, [], 0),
        ({"launched_by": "the person"}, [0], 0),
        ({"launched_by": "helper"}, [3, 1], 0),
        ({"launched_by": "helper", "limit": 1}, [3], 1),
        ({"limit": 2}, [3, 2], 2),
        ({"before": None, "limit": 3}, [3, 2, 1], 1),
    ],
)
def test_list_jobs_filters_and_counts_how_many_more_match(
    client, several, arguments, picked, more
):
    found = data(call(client, "list_jobs", arguments))

    assert ids(found) == [several[index] for index in picked]
    assert found["more"] == more


def test_list_jobs_gives_the_older_ones_before_a_job(client, several):
    found = data(call(client, "list_jobs", {"before": several[2]}))

    assert ids(found) == [several[1], several[0]]


def test_list_jobs_filters_by_state(client, several, store, jobs):
    ended(store, jobs, several[2], status=1)

    found = data(call(client, "list_jobs", {"state": "failed"}))

    assert ids(found) == [several[2]]
    assert found["jobs"][0]["final"] is True
    assert found["jobs"][0]["ended"] == "2026-11-17T14:21:38Z"


def test_get_job_gives_the_job_whole_with_what_a_launch_again_needs(
    client, store, jobs, clock
):
    job_id = launched(jobs, clock, "helper")
    (store.jobs / job_id / "job.result.json").write_text('{"images": 3}', "utf-8")

    found = data(call(client, "get_job", {"job_id": job_id}))

    row = data(call(client, "list_jobs"))["jobs"][0]
    assert found == {
        **row,
        "run": 1,
        "stop_asked": False,
        "settings": {"folder": "/f"},
        "result": {"images": 3},
        "log_tail": None,
        "folders": [
            {"folder": "job", "path": str(store.jobs / job_id)},
            {"folder": "output:out", "path": str(store.jobs / job_id / "resized")},
        ],
        "page": f"http://127.0.0.1:8800/#/job/{job_id}",
    }


def test_get_job_of_a_failed_job_gives_its_log_s_last_lines(client, store, jobs, clock):
    job_id = launched(jobs, clock, "helper", words=("fail",))
    log = "".join(f"line {number}\n" for number in range(1, 41))
    ended(store, jobs, job_id, status=1, log=log)

    found = data(call(client, "get_job", {"job_id": job_id}))

    assert found["state"] == "failed"
    assert found["log_tail"] == "".join(f"line {n}\n" for n in range(21, 41))


def test_a_failed_job_s_log_tail_holds_at_most_2000_characters(
    client, store, jobs, clock
):
    job_id = launched(jobs, clock, "helper", words=("fail",))
    ended(store, jobs, job_id, status=1, log=("x" * 149 + "\n") * 30)

    found = data(call(client, "get_job", {"job_id": job_id}))

    assert found["log_tail"] == ("x" * 149 + "\n") * 13


@pytest.mark.parametrize(
    ("log", "tail"),
    [
        pytest.param(
            "z" * (1024 * 1024) + "\nlast words\nno break",
            "last words\nno break",
            id="a log longer than its last piece, ending without a break",
        ),
        pytest.param(
            "first\n" + "y" * 3000, "y" * 2000, id="a last line too long alone"
        ),
        pytest.param(None, "", id="no log"),
    ],
)
def test_a_failed_job_s_log_tail_is_read_from_its_last_piece(
    client, jobs, clock, log, tail
):
    job_id = launched(jobs, clock, "helper", words=("fail",))
    ended(jobs.store, jobs, job_id, status=1, log=log or "")
    if log is None:
        (jobs.store.jobs / job_id / "job.log").unlink()

    found = data(call(client, "get_job", {"job_id": job_id}))

    assert found["log_tail"] == tail


def waiting(client, arguments, answers):
    """A call of get_job in a thread of its own; its answer joins the answers."""
    thread = threading.Thread(
        target=lambda: answers.append(call(client, "get_job", arguments)), daemon=True
    )
    thread.start()
    return thread


def until(condition, seconds=DEADLINE):
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, "the condition did not come to hold"
        time.sleep(0.01)


def listened(jobs, count=1):
    return lambda: len(jobs._listeners) >= count


def test_a_wait_ends_once_the_job_s_state_changes(client, store, jobs, fake, clock):
    job_id = launched(jobs, clock, "helper")
    other = launched(jobs, clock, "other")
    answers = []
    thread = waiting(client, {"job_id": job_id, "wait_seconds": 30}, answers)
    until(listened(jobs))
    running(store, jobs, fake, other)
    began = time.monotonic()
    running(store, jobs, fake, job_id)
    thread.join(OUTLAST)

    assert time.monotonic() - began < EARLY
    [answer] = answers
    assert data(answer)["state"] == "running"
    assert jobs._listeners == []


def test_a_change_between_the_first_read_and_the_wait_is_not_missed(
    client, jobs, fake, clock, monkeypatch
):
    job_id = launched(jobs, clock, "helper")
    read = Calls.job
    first = []

    def job(calls, asked):
        found = read(calls, asked)
        if not first:
            first.append(found[0]["state"])
            running(jobs.store, jobs, fake, job_id)
        return found

    monkeypatch.setattr(Calls, "job", job)
    began = time.monotonic()

    found = data(call(client, "get_job", {"job_id": job_id, "wait_seconds": 30}))

    assert time.monotonic() - began < EARLY
    assert (first, found["state"]) == (["queued"], "running")
    assert jobs._listeners == []


def test_a_wait_answers_at_once_for_a_job_that_has_ended(client, store, jobs, clock):
    job_id = launched(jobs, clock, "helper")
    ended(store, jobs, job_id)
    began = time.monotonic()

    found = data(call(client, "get_job", {"job_id": job_id, "wait_seconds": 30}))

    assert found["state"] == "done"
    assert time.monotonic() - began < 5


def test_a_wait_ends_after_its_seconds_with_the_job_as_it_is(client, jobs, clock):
    job_id = launched(jobs, clock, "helper")
    began = time.monotonic()

    found = data(call(client, "get_job", {"job_id": job_id, "wait_seconds": 1}))

    assert time.monotonic() - began >= 1
    assert found["state"] == "queued"
    assert jobs._listeners == []


def test_a_wait_for_a_job_deleted_meanwhile_answers_that_it_is_not_there(
    client, jobs, clock
):
    job_id = launched(jobs, clock, "helper")
    answers = []
    thread = waiting(client, {"job_id": job_id, "wait_seconds": 30}, answers)
    until(listened(jobs))
    began = time.monotonic()
    jobs.delete(job_id)
    thread.join(OUTLAST)

    assert time.monotonic() - began < EARLY
    [answer] = answers
    assert said(answer) == (404, f"no job is named {job_id!r}")


def test_the_server_s_stop_ends_a_wait_with_the_job(client, jobs, clock):
    job_id = launched(jobs, clock, "helper")
    answers = []
    thread = waiting(client, {"job_id": job_id, "wait_seconds": 30}, answers)
    until(listened(jobs))
    began = time.monotonic()
    jobs.halt()
    thread.join(OUTLAST)

    assert time.monotonic() - began < EARLY
    [answer] = answers
    assert data(answer)["job_id"] == job_id


def test_a_closing_application_ends_a_wait_within_a_second(
    client, jobs, clock, closing
):
    job_id = launched(jobs, clock, "helper")
    answers = []
    thread = waiting(client, {"job_id": job_id, "wait_seconds": 30}, answers)
    until(listened(jobs))
    began = time.monotonic()
    closing.set()
    thread.join(OUTLAST)

    assert time.monotonic() - began < EARLY
    [answer] = answers
    assert data(answer)["state"] == "queued"


def test_a_caller_removed_during_its_wait_is_told_so(client, store, jobs, clock):
    job_id = launched(jobs, clock, "helper")
    answers = []
    thread = waiting(client, {"job_id": job_id, "wait_seconds": 30}, answers)
    until(listened(jobs))
    began = time.monotonic()
    (store.root / "ai.json").unlink()
    thread.join(OUTLAST)

    assert time.monotonic() - began < EARLY
    [answer] = answers
    assert said(answer) == (403, UNKNOWN.format("helper"))


def test_a_wait_for_a_job_that_is_not_there_is_refused_and_listens_no_more(
    client, jobs
):
    answer = call(client, "get_job", {"job_id": "nope", "wait_seconds": 30})

    assert said(answer) == (404, "no job is named 'nope'")
    assert jobs._listeners == []


def test_stop_job_stops_a_job_the_caller_launched_and_says_when_it_was_asked(
    client, store, jobs, fake, clock
):
    job_id = launched(jobs, clock, "helper", words=("wait",))
    running(store, jobs, fake, job_id)

    first = data(call(client, "stop_job", {"job_id": job_id}))
    again = data(call(client, "stop_job", {"job_id": job_id}))

    assert first["job"]["job_id"] == job_id
    assert (first["asked"], first["sent"]) == ("now", True)
    assert first["job"]["runs_until_stopped"] is True
    assert again["asked"] == "before"
    assert fake.signals[0] == (job_id, "TERM")


@pytest.mark.parametrize("tool", ["launch_job", "stop_job"])
def test_the_server_s_stop_waits_for_a_call_held_at_the_location(
    client, jobs, fake, clock, tool
):
    job_id = launched(jobs, clock, "helper", words=("wait",))
    running(jobs.store, jobs, fake, job_id)
    inside, held = threading.Event(), threading.Event()
    method = "start" if tool == "launch_job" else "signal"
    real = getattr(fake, method)

    def holding(*arguments):
        inside.set()
        held.wait(DEADLINE)
        return real(*arguments)

    setattr(fake, method, holding)
    arguments = {
        "launch_job": {"command": "imgtool wait", "key": "k-held"},
        "stop_job": {"job_id": job_id},
    }[tool]
    answers = []
    calling = threading.Thread(
        target=lambda: answers.append(call(client, tool, arguments)), daemon=True
    )
    calling.start()
    entered = inside.wait(DEADLINE)
    halting = threading.Thread(target=jobs.halt, daemon=True)
    halting.start()
    halting.join(0.5)
    waited = halting.is_alive()
    held.set()
    calling.join(DEADLINE)
    halting.join(DEADLINE)

    assert (entered, waited) == (True, True)
    assert not halting.is_alive()
    assert [answer.status_code for answer in answers] == [200]


def test_a_stop_the_location_did_not_take_now_says_so(client, jobs, clock):
    job_id = launched(jobs, clock, "helper")

    found = data(call(client, "stop_job", {"job_id": job_id}))

    assert (found["asked"], found["sent"]) == ("now", False)


def test_concurrent_stop_job_calls_report_now_once_and_before_once(
    store, tools, fake, clock, monkeypatch
):
    jobs = Jobs(store, tools, kinds={"local": fake}, clock=clock, every=None)
    calls = Calls(tools, store, jobs, port=8800)
    job_id = launched(jobs, clock, "helper")
    ready = threading.Barrier(2)
    real_stop = jobs.stop

    def paused_stop(wanted, *, by):
        ready.wait(timeout=5)
        return real_stop(wanted, by=by)

    monkeypatch.setattr(jobs, "stop", paused_stop)
    answers: list[str] = []
    errors: list[BaseException] = []

    def ask():
        try:
            answer = calls.call("stop_job", {"job_id": job_id}, "helper")
            assert isinstance(answer, dict)
            answers.append(str(answer["asked"]))
        except BaseException as error:  # noqa: BLE001
            errors.append(error)

    threads = [threading.Thread(target=ask) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)

    assert not errors
    assert sorted(answers) == ["before", "now"]


def test_stop_job_refuses_another_s_job_and_a_job_that_has_ended(
    client, store, jobs, clock
):
    theirs = launched(jobs, clock, None)
    others = launched(jobs, clock, "other")
    done = launched(jobs, clock, "helper")
    ended(store, jobs, done)

    assert said(call(client, "stop_job", {"job_id": theirs})) == (
        403,
        f"helper did not launch job {theirs}; an AI program stops only its own jobs",
    )
    assert said(call(client, "stop_job", {"job_id": others})) == (
        403,
        f"helper did not launch job {others}; an AI program stops only its own jobs",
    )
    assert said(call(client, "stop_job", {"job_id": done})) == (
        409,
        f"job {done} has ended",
    )
    assert said(call(client, "stop_job", {"job_id": "nope"})) == (
        404,
        "no job is named 'nope'",
    )


def test_read_job_log_keeps_exact_byte_offsets_across_invalid_utf8(
    client, store, jobs, clock
):
    first = launched(jobs, clock, "helper")
    ended(store, jobs, first)
    (store.jobs / first / "job.log").write_bytes(
        b"\xff" * 5000 + b"A" * 15000 + b"B" * 10000 + b"C" * 5000
    )
    page1 = data(call(client, "read_job_log", {"job_id": first, "after": 0}))
    page2 = data(call(client, "read_job_log", {"job_id": first, "after": page1["end"]}))

    assert (page1["start"], page1["end"], page1["size"]) == (0, 20000, 35000)
    assert page1["text"] == "\ufffd" * 5000 + "A" * 15000
    assert (page2["start"], page2["end"], page2["size"]) == (20000, 35000, 35000)
    assert page2["text"] == "B" * 10000 + "C" * 5000

    second = launched(jobs, clock, "helper")
    ended(store, jobs, second)
    (store.jobs / second / "job.log").write_bytes(b"\xff" * 15000 + b"A" * 10000)
    seen = []
    after = 0
    while after < 25000 and len(seen) < 5:
        piece = data(call(client, "read_job_log", {"job_id": second, "after": after}))
        seen.append((piece["start"], piece["end"]))
        after = piece["end"]

    assert seen == [(0, 20000), (20000, 25000)]

    third = launched(jobs, clock, "helper")
    ended(store, jobs, third)
    (store.jobs / third / "job.log").write_bytes(b"\xff" * 10)
    tailed = data(call(client, "read_job_log", {"job_id": third}))

    assert (tailed["start"], tailed["end"], tailed["size"]) == (0, 10, 10)
    assert tailed["text"] == "\ufffd" * 10
    assert tailed["cut_before"] is False
