"""A job renamed: over HTTP, under its lock, kept on disk, and told to the stream."""

import errno
import json
import os
import threading

import pytest
from conftest import Clock, Fake
from starlette.testclient import TestClient

from typantic import _names
from typantic.server.ai_calls import Calls
from typantic.server.ai_tools import ONE_LINE
from typantic.server.http import application
from typantic.server.jobs import Event, Jobs, Launch, Restart
from typantic.server.locations import Accepted
from typantic.server.store import Store
from typantic.server.tools import Tools

TOKEN = "vQ3kT9xLr2mWb7nY0sPq4Hc8"
SECRET = bytes(range(32))
NAME = f"{_names.PACKAGE}_3f1c9a0b5e27"
HELD = {"cookie": f"{NAME}={TOKEN}"}
SENT = {**HELD, "content-type": "application/json"}
KEY = "c41b6a0e-5d2f-4c8e-9a37-0f1d2e3b4a59"
DEADLINE = 30.0
STARTED = "started 1 2026-11-17T14:07:51Z node12 30211"
ENDED = "ended 1 2026-11-17T14:21:38Z 0"
REFUSED = f"name: {ONE_LINE}"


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


def launch(client, **fields):
    return client.post("/api/jobs", headers=SENT, content=json.dumps(body(**fields)))


def rename(client, job_id, document):
    return client.put(
        f"/api/jobs/{job_id}/name", headers=SENT, content=json.dumps(document)
    )


def refused(answer, status, message):
    assert (answer.status_code, answer.json()) == (status, {"error": message})


def kept(store, job_id):
    """The record of a job as its folder holds it."""
    return json.loads((store.jobs / job_id / "job.json").read_text("utf-8"))


def status(store, job_id, *lines):
    (store.jobs / job_id / "job.status").write_text(
        "".join(f"{line}\n" for line in lines), encoding="utf-8"
    )


def test_a_rename_answers_the_job_s_summary_and_keeps_the_name_in_its_record(
    client, store
):
    launched = launch(client).json()["job"]

    answer = rename(client, launched["id"], {"name": "beach photos"})

    assert answer.status_code == 200
    assert answer.json() == {**launched, "name": "beach photos"}
    assert kept(store, launched["id"])["name"] == "beach photos"
    listed = client.get("/api/jobs", headers=HELD).json()["jobs"]
    assert [summary["name"] for summary in listed] == ["beach photos"]


@pytest.mark.parametrize("cleared", [None, "", "   "])
def test_null_an_empty_name_or_spaces_alone_take_the_name_away(client, store, cleared):
    job_id = launch(client, name="beach photos").json()["job"]["id"]

    answer = rename(client, job_id, {"name": cleared})

    assert answer.json()["name"] is None
    assert kept(store, job_id)["name"] is None


def test_the_spaces_at_both_ends_of_a_name_are_cut(client, store):
    job_id = launch(client).json()["job"]["id"]

    answer = rename(client, job_id, {"name": "  beach photos \u3000"})

    assert answer.json()["name"] == "beach photos"
    assert kept(store, job_id)["name"] == "beach photos"


def test_a_name_of_200_characters_is_taken_and_one_of_201_refused(client, store):
    job_id = launch(client).json()["job"]["id"]

    taken = rename(client, job_id, {"name": "x" * 200})
    long = rename(client, job_id, {"name": "y" * 201})

    assert taken.json()["name"] == "x" * 200
    refused(long, 400, "name: String should have at most 200 characters")
    assert kept(store, job_id)["name"] == "x" * 200


@pytest.mark.parametrize(
    "character",
    [
        "\n",
        "\t",
        "\x85",
        "\u2028",
        "\u2029",
        "\u202a",
        "\u202e",
        "\u2066",
        "\u2069",
        "\u061c",
        "\u200e",
        "\u200f",
        "\r",
        "\x00",
    ],
    ids=[
        "line break",
        "tab",
        "next line",
        "line separator",
        "paragraph separator",
        "first embedding",
        "rtl override",
        "first isolate",
        "last isolate",
        "arabic letter mark",
        "left-to-right mark",
        "right-to-left mark",
        "carriage return",
        "nul",
    ],
)
@pytest.mark.parametrize("where", ["inside", "at the end", "at the start"])
def test_a_name_that_is_not_one_line_is_refused_wherever_the_character_stands(
    client, store, character, where
):
    job_id = launch(client, name="beach").json()["job"]["id"]
    name = {
        "inside": f"beach{character}photos",
        "at the end": f"beach photos{character}",
        "at the start": f"{character}beach photos",
    }[where]

    answer = rename(client, job_id, {"name": name})

    refused(answer, 400, REFUSED)
    assert kept(store, job_id)["name"] == "beach"


@pytest.mark.parametrize(
    "name", ["beach\nphotos", "\u061cbeach", "beach\u200e", "be\u200fach"]
)
def test_a_launch_with_a_name_that_is_not_one_line_is_refused_with_one_sentence(
    client, store, name
):
    answer = launch(client, name=name)

    refused(answer, 400, REFUSED)
    assert list(store.jobs.iterdir()) == []


def test_a_launch_cuts_the_spaces_of_its_name_and_takes_an_empty_one_as_none(
    client,
):
    named = launch(client, name="  beach photos  ").json()["job"]
    empty = launch(client, key="k2", name=" ").json()["job"]

    assert (named["name"], empty["name"]) == ("beach photos", None)


@pytest.mark.parametrize(
    ("document", "message"),
    [
        ({}, "name: Field required"),
        ({"name": "beach", "by": "x"}, "by: Extra inputs are not permitted"),
        ({"name": 3}, "name: Input should be a valid string"),
        ([], "Input should be a valid dictionary or instance of Rename"),
    ],
)
def test_a_rename_of_another_shape_is_refused_with_400(client, document, message):
    job_id = launch(client).json()["job"]["id"]

    refused(rename(client, job_id, document), 400, message)


def test_a_rename_of_no_job_answers_404(client):
    refused(
        rename(client, "20261117-140509-3fb0", {"name": "beach"}),
        404,
        "no job is named '20261117-140509-3fb0'",
    )


def test_a_rename_of_a_job_being_deleted_is_refused_as_its_stop_is(client, store, jobs):
    job_id = launch(client, name="beach").json()["job"]["id"]
    jobs._jobs[job_id].deleting = True

    refused(
        rename(client, job_id, {"name": "photos"}),
        409,
        f"job {job_id} is being deleted",
    )
    assert kept(store, job_id)["name"] == "beach"


def test_a_rename_of_a_deleted_job_answers_404(client, store, jobs):
    job_id = launch(client).json()["job"]["id"]
    status(store, job_id, STARTED, ENDED)
    jobs.follow()
    client.delete(f"/api/jobs/{job_id}", headers=HELD)

    refused(
        rename(client, job_id, {"name": "beach"}),
        404,
        f"no job is named {job_id!r}",
    )
    assert not (store.jobs / job_id).exists()


def test_a_name_whose_write_fails_is_not_taken_and_the_answer_says_so(
    client, store, jobs, monkeypatch
):
    job_id = launch(client, name="beach").json()["job"]["id"]
    events = []
    jobs.listen(events.append)

    def write_record(self, record):
        raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))

    with monkeypatch.context() as patched:
        patched.setattr(Store, "write_record", write_record)
        answer = rename(client, job_id, {"name": "photos"})

    refused(
        answer,
        500,
        "the name could not be kept: the job's folder cannot be written: No space "
        "left on device",
    )
    assert jobs.summaries()[0]["name"] == "beach"
    assert jobs._jobs[job_id].record.name == "beach"
    assert kept(store, job_id)["name"] == "beach"
    assert events == []


def test_a_rename_is_told_to_the_stream_as_the_job_s_summary(client, jobs):
    launched = launch(client).json()["job"]
    events = []
    jobs.listen(events.append)

    rename(client, launched["id"], {"name": "beach"})
    rename(client, launched["id"], {"name": "beach"})

    assert events == [Event("job", {**launched, "name": "beach"})]


def test_a_rename_before_the_job_ends_is_kept_by_the_write_of_its_final_state(
    client, store, jobs
):
    job_id = launch(client).json()["job"]["id"]

    rename(client, job_id, {"name": "beach"})
    status(store, job_id, STARTED, ENDED)
    jobs.follow()

    record = kept(store, job_id)
    assert (record["name"], record["state"]["name"]) == ("beach", "done")
    assert jobs.summaries()[0]["state"] == "done"


class Slow(Fake):
    """A location whose start waits until the test lets it answer."""

    def __init__(self, jobs):
        super().__init__(jobs)
        self.begun = threading.Event()
        self.answer = threading.Event()

    def start(self, folder, record):
        self.begun.set()
        self.answer.wait(DEADLINE)
        return Accepted("98765")


def test_a_rename_during_a_slow_launch_waits_and_survives_the_launch_s_own_write(
    store, tools
):
    slow = Slow(store.jobs)
    jobs = Jobs(store, tools, kinds={"local": slow}, clock=Clock(), every=None)
    launching = threading.Thread(
        target=jobs.launch, args=(Launch.model_validate(body()),), kwargs={"by": None}
    )
    launching.start()
    slow.begun.wait(DEADLINE)
    [job_id] = list(jobs._jobs)
    answers = []
    renaming = threading.Thread(
        target=lambda: answers.append(jobs.rename(job_id, "beach", by=None))
    )
    renaming.start()
    renaming.join(0.2)
    waited = renaming.is_alive()
    slow.answer.set()
    launching.join(DEADLINE)
    renaming.join(DEADLINE)

    assert waited
    [answer] = answers
    assert (answer["name"], answer["scheduler_id"]) == ("beach", "98765")
    record = kept(store, job_id)
    assert (record["name"], record["scheduler_id"]) == ("beach", "98765")


def test_a_run_again_keeps_a_stored_name_as_it_is(store, tools, fake):
    jobs = Jobs(store, tools, kinds={"local": fake}, clock=Clock(), every=None)
    job_id = jobs.launch(Launch.model_validate(body()), by=None).job["id"]
    status(store, job_id, STARTED, ENDED)
    jobs.follow()
    stored = {**kept(store, job_id), "name": "  two\nlines"}
    (store.jobs / job_id / "job.json").write_text(json.dumps(stored), "utf-8")
    read = Jobs(store, tools, kinds={"local": fake}, clock=Clock(), every=None)

    answer = read.restart(
        job_id,
        Restart.model_validate({"overwrite": True, "key": "k2", "version": "1.2"}),
        by=None,
    )

    assert answer.job["name"] == "  two\nlines"
    assert kept(store, job_id)["name"] == "  two\nlines"
