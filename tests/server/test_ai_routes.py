"""The AI programs over HTTP: listed, their limits changed, and removed."""

import errno
import json
import os
import threading
from contextlib import nullcontext
from datetime import date

import pytest
from conftest import Clock, Fake, tag_of
from starlette.testclient import TestClient

from typantic import _names
from typantic.server import ai
from typantic.server.ai import Program, read_programs
from typantic.server.ai_calls import Calls
from typantic.server.http import STOPPING, application
from typantic.server.jobs import Jobs, Launch
from typantic.server.store import Store
from typantic.server.tools import Refusal, Tools

TOKEN = "vQ3kT9xLr2mWb7nY0sPq4Hc8"
SECRET = bytes(range(32))
"""The secret of the start the application is made for."""
NAME = f"{_names.PACKAGE}_3f1c9a0b5e27"
"""The name of the cookie the application is given."""
HELD = {"cookie": f"{NAME}={TOKEN}"}
SENT = {**HELD, "content-type": "application/json"}
STARTED = "started 1 2026-11-17T14:07:51Z node12 30211"
ENDED = "ended 1 2026-11-17T14:21:38Z 0"
TO_WAIT = "stop one with stop_job or wait for one with get_job"
UNKNOWN = (
    "helper is not an AI program this server knows: it was removed or never added. "
    "Tell the person."
)
DEADLINE = 30.0
"""The longest a test waits for a thread of its own."""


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
def clock():
    return Clock()


@pytest.fixture
def jobs(store, tools, clock):
    return Jobs(
        store, tools, kinds={"local": Fake(store.jobs)}, clock=clock, every=None
    )


@pytest.fixture
def client(tools, store, jobs):
    made = application(
        tools,
        store,
        jobs,
        calls=Calls(tools, store, jobs, port=8800),
        secret=SECRET,
        token=TOKEN,
        cookie=NAME,
        machine="login1",
    )
    with TestClient(made, base_url="http://127.0.0.1:8800") as opened:
        yield opened


def added(store, name, *, per_minute=6, at_once=4, today=date(2026, 11, 22)):
    ai.add(
        store,
        name,
        per_minute=per_minute,
        at_once=at_once,
        today=today,
        tag=tag_of(name),
    )


def key_of(name, secret=SECRET):
    """The key of an AI program ``added`` added, at a start of this secret."""
    return ai.key(secret, name, tag_of(name))


def written(store):
    """The bytes ``ai.json`` holds."""
    return (store.root / ai.FILE).read_bytes()


def refused(answer, status, message):
    assert (answer.status_code, answer.json()) == (status, {"error": message})


def limited(client, name, body):
    content = body if isinstance(body, bytes) else json.dumps(body).encode()
    return client.put(f"/api/ai/{name}", headers=SENT, content=content)


def launch(jobs, key, by="helper"):
    """A launch of ``imgtool resize`` by a caller; its job's id."""
    request = Launch.model_validate(
        {
            "key": key,
            "project": "default",
            "location": "here",
            "app": "imgtool",
            "words": ["resize"],
            "version": "1.2",
            "given": {"folder": "/data/holiday"},
        }
    )
    summary, _, _ = jobs.launch(request, by=by)
    return summary["id"]


def ended(jobs, job_id):
    (jobs.store.jobs / job_id / "job.status").write_text(
        f"{STARTED}\n{ENDED}\n", encoding="utf-8"
    )
    jobs.follow()


def test_the_list_is_empty_where_no_ai_program_is_added(client, store):
    answer = client.get("/api/ai", headers=HELD)

    assert (answer.status_code, answer.json()) == (200, {"programs": []})
    assert not (store.root / ai.FILE).exists()


def test_the_list_names_each_ai_program_with_its_limits_and_its_day_by_name(
    client, store
):
    added(store, "helper")
    added(store, "other", per_minute=20, at_once=20, today=date(2026, 11, 20))
    held = json.loads(written(store))
    held["programs"] = dict(reversed(held["programs"].items()))
    (store.root / ai.FILE).write_text(json.dumps(held), encoding="utf-8")

    answer = client.get("/api/ai", headers=HELD)

    assert list(json.loads(written(store))["programs"]) == ["other", "helper"]
    assert (answer.status_code, answer.json()) == (
        200,
        {
            "programs": [
                {
                    "name": "helper",
                    "per_minute": 6,
                    "at_once": 4,
                    "added": "2026-11-22",
                    "key": key_of("helper"),
                },
                {
                    "name": "other",
                    "per_minute": 20,
                    "at_once": 20,
                    "added": "2026-11-20",
                    "key": key_of("other"),
                },
            ]
        },
    )


def test_the_key_is_given_by_the_list_and_a_change_alone_and_a_change_keeps_it(
    client, store
):
    added(store, "helper")
    added(store, "other")

    listed = client.get("/api/ai", headers=HELD).json()["programs"]
    changed = limited(client, "helper", {"per_minute": 20, "at_once": 20}).json()
    again = client.get("/api/ai", headers=HELD).json()["programs"]
    removed = client.delete("/api/ai/other", headers=HELD).json()

    assert [program["key"] for program in listed] == [
        key_of("helper"),
        key_of("other"),
    ]
    assert changed["key"] == key_of("helper")
    assert again[0]["key"] == key_of("helper")
    assert "key" not in removed


def test_another_start_s_secret_gives_every_ai_program_another_key(tools, store, jobs):
    added(store, "helper")
    made = application(
        tools,
        store,
        jobs,
        calls=Calls(tools, store, jobs, port=8800),
        secret=bytes(32),
        token=TOKEN,
        cookie=NAME,
        machine="login1",
    )

    with TestClient(made, base_url="http://127.0.0.1:8800") as opened:
        listed = opened.get("/api/ai", headers=HELD).json()["programs"]

    assert [program["key"] for program in listed] == [key_of("helper", bytes(32))]
    assert listed[0]["key"] != key_of("helper")


def test_a_list_of_an_ai_json_that_cannot_be_read_is_refused_and_takes_no_lock(
    client, store
):
    (store.root / ai.FILE).write_text("{", encoding="utf-8")

    answer = client.get("/api/ai", headers=HELD)

    refused(answer, 409, f"{store.root / ai.FILE} cannot be read: no JSON document")
    assert not (store.root / ai.LOCK).exists()


def test_a_change_writes_both_limits_and_keeps_the_day(client, store):
    added(store, "helper", today=date(2026, 11, 20))
    added(store, "other")

    answer = limited(client, "helper", {"per_minute": 20, "at_once": 20})

    assert (answer.status_code, answer.json()) == (
        200,
        {
            "name": "helper",
            "per_minute": 20,
            "at_once": 20,
            "added": "2026-11-20",
            "key": key_of("helper"),
        },
    )
    assert read_programs(store) == {
        "helper": Program(
            per_minute=20, at_once=20, added=date(2026, 11, 20), tag=tag_of("helper")
        ),
        "other": Program(
            per_minute=6, at_once=4, added=date(2026, 11, 22), tag=tag_of("other")
        ),
    }
    assert client.get("/api/ai", headers=HELD).json()["programs"][0] == answer.json()


def test_a_change_takes_limits_up_to_1_000_000(client, store):
    added(store, "helper")

    answer = limited(client, "helper", {"per_minute": 1_000_000, "at_once": 1_000_000})

    assert (answer.status_code, answer.json()) == (
        200,
        {
            "name": "helper",
            "per_minute": 1_000_000,
            "at_once": 1_000_000,
            "added": "2026-11-22",
            "key": key_of("helper"),
        },
    )
    assert read_programs(store)["helper"] == Program(
        per_minute=1_000_000,
        at_once=1_000_000,
        added=date(2026, 11, 22),
        tag=tag_of("helper"),
    )


def test_after_a_change_the_ai_program_s_next_launch_is_held_to_the_new_limit(
    client, store, jobs, clock
):
    added(store, "helper", at_once=1)
    first = launch(jobs, "k1")
    with pytest.raises(Refusal) as before:
        launch(jobs, "k2")

    limited(client, "helper", {"per_minute": 6, "at_once": 2})
    clock.advance(1)
    second = launch(jobs, "k2")
    with pytest.raises(Refusal) as after:
        launch(jobs, "k3")

    named = f"{first}, {second}"

    assert before.value.message.startswith("helper has 1 job that has not ended")
    assert (after.value.status, after.value.message) == (
        429,
        f"helper has 2 jobs that have not ended, its limit: {named}; {TO_WAIT}",
    )


@pytest.mark.parametrize(
    ("body", "status", "message"),
    [
        pytest.param(
            {"per_minute": 0, "at_once": 4},
            400,
            "per_minute: Input should be greater than or equal to 1",
            id="a limit below 1",
        ),
        pytest.param(
            {"per_minute": 6, "at_once": 1_000_001},
            400,
            "at_once: Input should be less than or equal to 1000000",
            id="a limit above 1,000,000",
        ),
        pytest.param({"per_minute": 6}, 400, "at_once: Field required", id="missing"),
        pytest.param(
            {"per_minute": 2.5, "at_once": 4},
            400,
            (
                "per_minute: Input should be a valid integer, got a number with a "
                "fractional part"
            ),
            id="not whole",
        ),
        pytest.param(
            {"per_minute": 6, "at_once": 4, "added": "2026-01-01"},
            400,
            "added: Extra inputs are not permitted",
            id="another key",
        ),
        pytest.param(
            [6, 4],
            400,
            "Input should be a valid dictionary or instance of Limits",
            id="no object",
        ),
        pytest.param(b"{", 400, "the request body is no JSON document", id="no JSON"),
    ],
)
def test_a_change_of_another_shape_is_refused_and_writes_nothing(
    client, store, body, status, message
):
    added(store, "helper")
    before = written(store)

    refused(limited(client, "helper", body), status, message)
    assert written(store) == before


def test_a_change_s_limits_are_refused_before_its_name_is_looked_up(client, store):
    answer = limited(client, "nobody", {"per_minute": 1_000_001, "at_once": 0})

    refused(
        answer,
        400,
        "per_minute: Input should be less than or equal to 1000000; "
        "at_once: Input should be greater than or equal to 1",
    )
    assert not (store.root / ai.LOCK).exists()


def test_a_change_sent_as_another_type_is_refused_415(client, store):
    added(store, "helper")
    before = written(store)

    answer = client.put(
        "/api/ai/helper",
        headers={**HELD, "content-type": "text/plain"},
        content=b'{"per_minute": 6, "at_once": 4}',
    )

    refused(answer, 415, "a request body is read only as application/json")
    assert written(store) == before


def test_a_change_or_a_remove_of_a_name_not_added_is_refused_404(client, store):
    added(store, "helper")
    before = written(store)

    changed = limited(client, "other", {"per_minute": 6, "at_once": 4})
    removed = client.delete("/api/ai/other", headers=HELD)

    refused(changed, 404, "no AI program is named 'other'")
    refused(removed, 404, "no AI program is named 'other'")
    assert written(store) == before


def test_a_change_or_a_remove_of_a_store_without_ai_programs_is_refused_404(
    client, store
):
    changed = limited(client, "helper", {"per_minute": 6, "at_once": 4})
    removed = client.delete("/api/ai/helper", headers=HELD)

    refused(changed, 404, "no AI program is named 'helper'")
    refused(removed, 404, "no AI program is named 'helper'")
    assert not (store.root / ai.FILE).exists()


def test_a_change_or_a_remove_of_an_ai_json_that_cannot_be_read_is_refused_409(
    client, store
):
    (store.root / ai.FILE).write_text("{", encoding="utf-8")
    why = f"{store.root / ai.FILE} cannot be read: no JSON document"

    changed = limited(client, "helper", {"per_minute": 6, "at_once": 4})
    removed = client.delete("/api/ai/helper", headers=HELD)

    refused(changed, 409, why)
    refused(removed, 409, why)
    assert written(store) == b"{"


def test_a_change_or_a_remove_whose_lock_cannot_be_taken_is_refused_500(client, store):
    added(store, "helper")
    before = written(store)
    (store.root / ai.LOCK).unlink()
    (store.root / ai.LOCK).mkdir()
    why = f"{store.root / ai.LOCK} cannot be opened: Is a directory"

    changed = limited(client, "helper", {"per_minute": 20, "at_once": 20})
    removed = client.delete("/api/ai/helper", headers=HELD)

    refused(changed, 500, why)
    refused(removed, 500, why)
    assert written(store) == before


def test_a_change_or_a_remove_that_cannot_be_written_is_refused_500(
    client, store, monkeypatch
):
    added(store, "helper")
    before = written(store)

    def full(text, file):
        raise OSError(errno.EDQUOT, os.strerror(errno.EDQUOT))

    monkeypatch.setattr(ai, "write_whole", full)
    why = f"{store.root / ai.FILE} cannot be written: Disk quota exceeded"

    changed = limited(client, "helper", {"per_minute": 20, "at_once": 20})
    removed = client.delete("/api/ai/helper", headers=HELD)

    refused(changed, 500, why)
    refused(removed, 500, why)
    assert written(store) == before


CHANGE = b'{"per_minute": 20, "at_once": 20}'


ASKED = [
    pytest.param(("PUT", CHANGE, "limit"), id="change"),
    pytest.param(("DELETE", None, "remove"), id="removal"),
]
"""A change and a removal: the method, the body, and the function of ``ai``."""


@pytest.mark.parametrize("asked", ASKED)
def test_the_server_s_stop_waits_for_a_change_or_a_removal_under_way(
    client, store, jobs, monkeypatch, asked
):
    method, body, function = asked
    added(store, "helper")
    begun = threading.Event()
    release = threading.Event()
    real = getattr(ai, function)

    def held(*arguments, **keywords):
        begun.set()
        release.wait(DEADLINE)
        return real(*arguments, **keywords)

    monkeypatch.setattr(ai, function, held)
    answers = []
    asking = threading.Thread(
        target=lambda: answers.append(
            client.request(method, "/api/ai/helper", headers=SENT, content=body)
        )
    )
    asking.start()
    begun.wait(DEADLINE)
    halting = threading.Thread(target=jobs.halt)
    halting.start()
    halting.join(0.5)
    waited = halting.is_alive()
    release.set()
    asking.join(DEADLINE)
    halting.join(DEADLINE)

    assert waited
    assert not halting.is_alive()
    assert [answer.status_code for answer in answers] == [200]
    assert ("helper" in read_programs(store)) is (method == "PUT")


@pytest.mark.parametrize("asked", ASKED)
def test_a_change_or_a_removal_that_would_begin_once_the_stop_has_begun_is_refused(
    client, store, jobs, monkeypatch, asked
):
    method, body, _ = asked
    added(store, "helper")
    before = written(store)
    monkeypatch.setattr(jobs, "operation", lambda: nullcontext(enter_result=False))

    answer = client.request(method, "/api/ai/helper", headers=SENT, content=body)

    refused(answer, 503, STOPPING)
    assert written(store) == before


def test_of_two_changes_the_later_wins(client, store):
    added(store, "helper")

    limited(client, "helper", {"per_minute": 20, "at_once": 20})
    limited(client, "helper", {"per_minute": 3, "at_once": 2})

    assert read_programs(store)["helper"] == Program(
        per_minute=3, at_once=2, added=date(2026, 11, 22), tag=tag_of("helper")
    )


@pytest.mark.parametrize(
    ("running", "said"),
    [
        (0, "Removed the AI program helper."),
        (
            1,
            (
                "Removed the AI program helper. Its 1 job that has not ended goes "
                "on; stop it on Jobs."
            ),
        ),
        (
            2,
            (
                "Removed the AI program helper. Its 2 jobs that have not ended go "
                "on; stop them on Jobs."
            ),
        ),
    ],
)
def test_a_removal_counts_the_ai_program_s_jobs_that_have_not_ended(
    client, store, jobs, running, said
):
    added(store, "helper")
    added(store, "other")
    for number in range(running):
        launch(jobs, f"k{number}")
    ended(jobs, launch(jobs, "done"))
    launch(jobs, "o1", by="other")
    launch(jobs, "p1", by=None)

    answer = client.delete("/api/ai/helper", headers=HELD)

    assert (answer.status_code, answer.json()) == (
        200,
        {"removed": "helper", "said": said},
    )
    assert list(read_programs(store)) == ["other"]


def test_a_removed_ai_program_s_next_launch_is_refused_as_an_unknown_name(
    client, store, jobs
):
    added(store, "helper")
    launched = launch(jobs, "k1")

    client.delete("/api/ai/helper", headers=HELD)
    with pytest.raises(Refusal) as refusal:
        launch(jobs, "k2")

    assert (refusal.value.status, refusal.value.message) == (403, UNKNOWN)
    assert [summary["by"] for summary in jobs.summaries()] == ["helper"]
    assert jobs.summaries()[0]["id"] == launched
