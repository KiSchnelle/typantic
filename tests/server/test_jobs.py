"""The jobs: a launch and its key, the watcher's pass, a stop."""

import dataclasses
import errno
import json
import os
import re
import stat
import threading
import time
from pathlib import Path
from typing import Annotated

import pytest
from conftest import NOTICE, Clock, Fake, end, held_by_another, programs
from pydantic import AliasChoices, AliasPath, BaseModel, Field

from typantic import Output
from typantic.description import describe
from typantic.server import jobs as jobs_module
from typantic.server import private
from typantic.server import store as store_module
from typantic.server.jobs import Event, Jobs, Launch, Restart, outputs
from typantic.server.locations import Accepted, Here, Refused, Unconfirmed
from typantic.server.schedulers import Slurm
from typantic.server.script import direct, script
from typantic.server.states import Elsewhere, Gone, Listed
from typantic.server.store import Store
from typantic.server.tools import Refusal, Tools

DEADLINE = 30.0
ID = re.compile(r"20261117-140509-[0-9a-f]{4}")


@pytest.fixture(autouse=True)
def zone(monkeypatch):
    """Messages show times in Berlin, an hour ahead of UTC in November."""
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
    (made.projects / "lab.json").write_text(
        json.dumps(
            {
                "roots": ["/data/lab"],
                "locations": {
                    "gpu": {"kind": "slurm", "partition": "gpu", "time_minutes": 120},
                    "here": {"kind": "local"},
                },
            }
        ),
        encoding="utf-8",
    )
    programs(made, "helper", "other")
    return made


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def fake(store):
    return Fake(store.jobs)


@pytest.fixture
def jobs(store, tools, fake, clock):
    return Jobs(store, tools, kinds={"local": fake}, clock=clock, every=None)


def heard(jobs):
    """The events a listener hears."""
    events = []
    jobs.listen(events.append)
    return events


def request(**fields):
    asked = {
        "key": "c41b6a0e-5d2f-4c8e-9a37-0f1d2e3b4a59",
        "project": "default",
        "location": "here",
        "app": "imgtool",
        "words": ["resize"],
        "version": "1.2",
        "given": {"folder": "/data/lab/2026-11-16", "width": 1024},
        "name": "holiday day 16",
        **fields,
    }
    return Launch.model_validate(asked)


def refusal(call, *arguments, **keywords):
    with pytest.raises(Refusal) as refused:
        call(*arguments, **keywords)
    error = refused.value
    return error.status, error.message, error.problems


def read(folder, name):
    return (folder / name).read_text(encoding="utf-8")


def test_a_launch_writes_the_job_s_files_and_answers_it_starting(
    jobs, store, fake, tools
):
    events = heard(jobs)
    given = {
        "folder": "/data/lab/2026-11-16",
        "width": 1024,
        "out": "/data/lab/2026-11-16/resized",
    }

    summary, existing, _ = jobs.launch(request(given=given), by=None)

    [folder] = store.jobs.iterdir()
    assert ID.fullmatch(folder.name)
    assert existing is False
    assert summary == {
        "id": folder.name,
        "run": 1,
        "name": "holiday day 16",
        "project": "default",
        "app": "imgtool",
        "words": ["resize"],
        "marks": [],
        "location": "here",
        "kind": "local",
        "scheduler_id": None,
        "state": "queued",
        "message": "starting",
        "launched": "2026-11-17T14:05:09Z",
        "by": None,
        "ended": None,
        "log_size": 0,
        "stop_asked": False,
    }
    assert events == [Event("job", summary)]
    assert read(folder, "job.run") == "1\n"
    assert read(folder, "job.settings.json") == f"{json.dumps(given, indent=2)}\n"
    program = next(tool.program for tool in tools.read() if tool.name == "imgtool")
    parts = direct(folder, program, ["resize"])
    assert read(folder, "job.sh") == script(
        folder, 1, parts, unset=["IMGTOOL_WIDTH"], expected="imgtool 1.2"
    )
    assert json.loads(read(folder, "job.json")) == {
        "format": 1,
        "id": folder.name,
        "run": 1,
        "key": "c41b6a0e-5d2f-4c8e-9a37-0f1d2e3b4a59",
        "by": None,
        "name": "holiday day 16",
        "project": "default",
        "app": "imgtool",
        "words": ["resize"],
        "version": "1.2",
        "marks": [],
        "location": {"name": "here", "kind": "local", "setup": []},
        "outputs": {"out": "/data/lab/2026-11-16/resized"},
        "launched": "2026-11-17T14:05:09Z",
        "scheduler_id": None,
        "state": None,
    }
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700
    assert {stat.S_IMODE(file.stat().st_mode) for file in folder.iterdir()} == {0o600}
    [(started, record)] = fake.started
    assert (started, record.id, record.location["kind"]) == (
        folder,
        folder.name,
        "local",
    )


def test_a_launch_in_a_project_whose_file_is_another_account_s_is_refused(
    jobs, store, monkeypatch
):
    owner = held_by_another(monkeypatch, store.projects / "lab.json")

    status, message, _ = refusal(jobs.launch, request(project="lab"), by=None)

    assert (status, message) == (409, f"project lab cannot be read: belongs to {owner}")
    assert list(store.jobs.iterdir()) == []


def test_jobs_are_written_and_read_through_the_account_s_own_link(
    store, tools, clock, tmp_path
):
    elsewhere = tmp_path / "disk" / "jobs"
    elsewhere.mkdir(parents=True, mode=0o700)
    store.jobs.rmdir()
    store.jobs.symlink_to(elsewhere)
    kinds = {"local": Fake(store.jobs)}
    jobs = Jobs(store, tools, kinds=kinds, clock=clock, every=None)

    assert private.refused_store(store.root) is None
    job_id = launched(jobs)

    assert [folder.name for folder in elsewhere.iterdir()] == [job_id]
    again = Jobs(store, tools, kinds=kinds, clock=clock, every=None)
    assert [each["id"] for each in again.summaries()] == [job_id]


def test_a_job_records_who_launched_it_and_each_summary_says_so(jobs, store):
    events = heard(jobs)

    summary, _, _ = jobs.launch(request(), by="helper")

    record = json.loads(read(store.jobs / summary["id"], "job.json"))
    page = jobs.job(summary["id"])
    assert list(record)[3:5] == ["key", "by"]
    assert record["by"] == "helper"
    assert summary["by"] == page["job"]["by"] == page["record"].by == "helper"
    assert [found["by"] for found in jobs.summaries()] == ["helper"]
    assert [event.data["by"] for event in events] == ["helper"]


def test_a_record_without_by_is_the_person_s_and_stays_as_it_is(
    store, tools, fake, clock, job
):
    folder = job(store.jobs, "20261117-140509-3fa2")
    held = json.loads(read(folder, "job.json"))
    del held["by"]
    written = json.dumps(held)
    (folder / "job.json").write_text(written, encoding="utf-8")

    jobs = Jobs(store, tools, kinds={"local": fake}, clock=clock, every=None)

    [summary] = jobs.summaries()
    assert (summary["id"], summary["by"]) == ("20261117-140509-3fa2", None)
    assert jobs.job(summary["id"])["record"].by is None
    assert read(folder, "job.json") == written


def test_a_relative_output_lands_in_the_job_s_folder(jobs, store):
    summary, _, _ = jobs.launch(
        request(words=["resize"], given={"folder": "/data"}), by=None
    )

    record = json.loads(read(store.jobs / summary["id"], "job.json"))
    assert record["outputs"] == {"out": str(store.jobs / summary["id"] / "resized")}


def test_a_service_s_marks_are_recorded(jobs, store):
    summary, _, _ = jobs.launch(request(words=["wait"], given={"seconds": 5}), by=None)

    assert summary["marks"] == ["service"]
    record = json.loads(read(store.jobs / summary["id"], "job.json"))
    assert (record["marks"], record["outputs"]) == (["service"], {})


def test_a_location_s_changes_are_merged_and_recorded_with_its_name(
    store, tools, fake, clock
):
    jobs = Jobs(store, tools, kinds={"slurm": fake}, clock=clock, every=None)

    summary, _, _ = jobs.launch(
        request(project="lab", location="gpu", location_changes={"cpus": 8}), by=None
    )

    record = json.loads(read(store.jobs / summary["id"], "job.json"))
    assert record["location"] == {
        "name": "gpu",
        "kind": "slurm",
        "partition": "gpu",
        "cpus": 8,
        "gpus": None,
        "mem": None,
        "time_minutes": 120,
        "extra": [],
        "setup": [],
    }
    assert summary["kind"] == "slurm"


READ_FROM_ITS_VARIABLE = (
    "token: a secret does not pass through the server; the job reads it from "
    "IMGTOOL_TOKEN where it runs"
)


REFUSALS = [
    pytest.param(
        {"project": "scop"}, (404, "no project is named 'scop'"), id="no project"
    ),
    pytest.param(
        {"project": "../default"},
        (404, "no project is named '../default'"),
        id="no project's name",
    ),
    pytest.param(
        {"project": "broken"},
        (409, "project broken cannot be read: no JSON document"),
        id="a project that does not validate",
    ),
    pytest.param(
        {"location": "gpu2"},
        (404, "project default has no location named 'gpu2'"),
        id="no location",
    ),
    pytest.param(
        {"location_changes": {"kind": "ssh"}},
        (400, "location here: kind is not changed for one job"),
        id="a kind changed",
    ),
    pytest.param(
        {
            "project": "lab",
            "location": "gpu",
            "location_changes": {"time_minutes": 0},
        },
        (
            400,
            "location gpu: time_minutes: Input should be greater than or equal to 1",
        ),
        id="changes that do not fit",
    ),
    pytest.param({"app": "imgtol"}, (404, "no tool is named 'imgtol'"), id="no tool"),
    pytest.param(
        {"words": ["resize", "big"]},
        (404, "imgtool has no command 'resize big'"),
        id="no command",
    ),
    pytest.param(
        {"words": ["upload"], "given": {"folder": "/data", "token": "t0k3n"}},
        (400, READ_FROM_ITS_VARIABLE),
        id="a required secret given",
    ),
    pytest.param(
        {"words": ["upload"], "given": {"folder": "/data", "token": None}},
        (422, "the tool refuses these settings"),
        id="a required secret null",
    ),
    pytest.param(
        {"version": "1.3"},
        (409, "imgtool is 1.2 now; the form was prepared for 1.3"),
        id="another version",
    ),
    pytest.param(
        {"version": None},
        (409, "imgtool is 1.2 now; the form was prepared for without a version"),
        id="without a version",
    ),
]


@pytest.mark.parametrize(("fields", "refused"), REFUSALS)
def test_a_launch_is_refused_with_nothing_written_and_its_key_released(
    jobs, store, fake, fields, refused
):
    (store.projects / "broken.json").write_text("{", encoding="utf-8")

    status, message, _ = refusal(jobs.launch, request(**fields), by=None)

    assert (status, message) == refused
    assert list(store.jobs.iterdir()) == []
    assert fake.started == []
    assert jobs._pending == {}
    assert jobs._keys == {}


def test_a_required_secret_the_job_reads_from_its_variable_is_launched_without_it(
    jobs, store
):
    summary, existing, notices = jobs.launch(
        request(words=["upload"], given={"folder": "/data"}), by=None
    )

    [folder] = store.jobs.iterdir()
    assert (summary["id"], summary["words"], existing) == (
        folder.name,
        ["upload"],
        False,
    )
    assert notices == []
    assert read(folder, "job.settings.json") == '{\n  "folder": "/data"\n}\n'


def test_a_launch_without_a_required_secret_still_answers_the_tool_s_other_problems(
    jobs, store
):
    status, message, problems = refusal(
        jobs.launch, request(words=["upload"], given={}), by=None
    )

    assert (status, message) == (422, "the tool refuses these settings")
    assert [problem["path"] for problem in problems] == [["folder"]]
    assert list(store.jobs.iterdir()) == []


def test_a_launch_the_tool_s_check_refuses_answers_its_problems(jobs, store):
    status, message, problems = refusal(
        jobs.launch, request(given={"folder": "/data", "width": 50}), by=None
    )

    assert (status, message) == (422, "the tool refuses these settings")
    assert [problem["path"] for problem in problems] == [["width"]]
    assert list(store.jobs.iterdir()) == []
    assert jobs._pending == {}


def test_a_version_null_or_empty_reads_without_a_version(jobs, tools, monkeypatch):
    [tool] = [tool for tool in tools.read() if tool.name == "imgtool"]
    unversioned = dataclasses.replace(tool, version="")
    monkeypatch.setattr(jobs.tools, "read", lambda: [unversioned])

    _, message, _ = refusal(jobs.launch, request(version="1.2"), by=None)

    assert message == "imgtool is without a version now; the form was prepared for 1.2"


@pytest.mark.parametrize(("held", "sent"), [(None, ""), ("", None)])
def test_a_null_and_an_empty_version_are_the_same(jobs, fake, monkeypatch, held, sent):
    [tool] = [tool for tool in jobs.tools.read() if tool.name == "imgtool"]
    unversioned = dataclasses.replace(tool, version=held)
    monkeypatch.setattr(jobs.tools, "read", lambda: [unversioned])

    summary, existing, _ = jobs.launch(request(version=sent), by=None)

    assert (summary["state"], summary["message"], existing) == (
        "queued",
        "starting",
        False,
    )
    assert len(fake.started) == 1


def test_a_folder_that_cannot_be_made_is_refused_with_500(jobs, store, monkeypatch):
    def make_job(self, now):
        raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))

    monkeypatch.setattr(Store, "make_job", make_job)

    assert refusal(jobs.launch, request(), by=None) == (
        500,
        "the job's folder cannot be written: No space left on device",
        None,
    )
    assert jobs._pending == {}


def test_a_file_that_cannot_be_written_removes_the_folder(jobs, store, monkeypatch):
    real = store_module.write_whole

    def write_whole(text, file):
        if file.name == "job.sh":
            raise OSError(errno.EDQUOT, os.strerror(errno.EDQUOT))
        real(text, file)

    monkeypatch.setattr(store_module, "write_whole", write_whole)

    assert refusal(jobs.launch, request(), by=None)[:2] == (
        500,
        "the job's folder cannot be written: Disk quota exceeded",
    )
    assert list(store.jobs.iterdir()) == []
    assert jobs._pending == {}


def test_a_launch_answers_the_notices_of_the_tool_s_check(jobs, noticing):
    first = jobs.launch(request(), by=None)
    again = jobs.launch(request(), by=None)

    assert (first.existing, first.notices) == (False, [NOTICE])
    assert again == (first.job, True, [])


CALLERS = pytest.mark.parametrize("by", [None, "helper"], ids=["person", "helper"])
"""A key's rules hold alike for the person and for a caller with a name."""


@CALLERS
def test_a_launch_sent_again_answers_the_job_its_key_made(jobs, store, fake, by):
    first, _, _ = jobs.launch(request(), by=by)
    reordered = {"width": 1024, "folder": "/data/lab/2026-11-16"}

    again, existing, _ = jobs.launch(
        request(given=reordered, name="another name"), by=by
    )

    assert (again, existing) == (first, True)
    assert len(fake.started) == 1
    assert len(list(store.jobs.iterdir())) == 1


@CALLERS
@pytest.mark.parametrize(
    "fields",
    [
        {"given": {"folder": "/data/lab/2026-11-16", "width": 1200}},
        {"given": {"folder": "/data/lab/2026-11-16", "width": 1024.0}},
        {"words": ["wait"], "given": {"seconds": 5}},
        {"words": ["wait"]},
        {"project": "lab"},
        {"project": "scop"},
        {"location": "gpu2"},
        {"location_changes": {"x": 1}},
    ],
)
def test_a_key_sent_with_another_request_is_refused(jobs, store, fields, by):
    first, _, _ = jobs.launch(request(), by=by)

    status, message, _ = refusal(jobs.launch, request(**fields), by=by)

    assert (status, message) == (
        409,
        (
            "the key c41b6a0e-5d2f-4c8e-9a37-0f1d2e3b4a59 launched job "
            f"{first['id']} with other settings"
        ),
    )


def test_a_launch_sent_again_with_other_location_changes_is_refused(
    store, tools, fake, clock
):
    jobs = Jobs(store, tools, kinds={"slurm": fake}, clock=clock, every=None)
    at = {"project": "lab", "location": "gpu"}
    first, _, _ = jobs.launch(request(**at, location_changes={"cpus": 8}), by=None)
    other = (
        f"the key c41b6a0e-5d2f-4c8e-9a37-0f1d2e3b4a59 launched job {first['id']} "
        "with other settings"
    )

    more = refusal(jobs.launch, request(**at, location_changes={"cpus": 16}), by=None)
    none = refusal(jobs.launch, request(**at), by=None)
    again = jobs.launch(
        request(**at, location_changes={"cpus": 8, "gpus": None}, version="1.3"),
        by=None,
    )

    assert more[:2] == none[:2] == (409, other)
    assert again == (first, True, [])
    assert len(fake.started) == 1


def test_a_launch_sent_again_after_its_location_changed_is_refused(
    store, tools, fake, clock
):
    jobs = Jobs(store, tools, kinds={"slurm": fake}, clock=clock, every=None)
    at = {"project": "lab", "location": "gpu"}
    first, _, _ = jobs.launch(request(**at), by=None)
    file = store.projects / "lab.json"
    project = json.loads(file.read_text(encoding="utf-8"))
    project["locations"]["gpu"]["time_minutes"] = 240
    file.write_text(json.dumps(project), encoding="utf-8")

    assert refusal(jobs.launch, request(**at), by=None)[:2] == (
        409,
        (
            "the key c41b6a0e-5d2f-4c8e-9a37-0f1d2e3b4a59 launched job "
            f"{first['id']} with other settings"
        ),
    )


def test_a_key_sent_again_at_another_location_of_equal_settings_is_refused(
    jobs, store, fake
):
    (store.projects / "pair.json").write_text(
        json.dumps(
            {"locations": {"here": {"kind": "local"}, "there": {"kind": "local"}}}
        ),
        encoding="utf-8",
    )
    first, _, _ = jobs.launch(request(project="pair"), by=None)

    status, message, _ = refusal(
        jobs.launch, request(project="pair", location="there"), by=None
    )

    assert (status, message) == (
        409,
        (
            "the key c41b6a0e-5d2f-4c8e-9a37-0f1d2e3b4a59 launched job "
            f"{first['id']} with other settings"
        ),
    )
    assert len(fake.started) == 1


def test_a_key_whose_job_lost_its_settings_is_another_request(jobs, store):
    first, _, _ = jobs.launch(request(), by=None)
    (store.jobs / first["id"] / "job.settings.json").unlink()

    assert refusal(jobs.launch, request(), by=None)[0] == 409


def test_one_key_from_two_callers_is_two_keys(jobs, store, fake):
    other = {"folder": "/data/lab/2026-11-16", "width": 1200}

    first, _, _ = jobs.launch(request(), by=None)
    helper_job, existing, _ = jobs.launch(request(), by="helper")
    other_job, _, _ = jobs.launch(request(given=other), by="other")
    repeats = [jobs.launch(request(), by=by) for by in (None, "helper")]

    assert existing is False
    assert len({first["id"], helper_job["id"], other_job["id"]}) == 3
    assert [summary["by"] for summary in (first, helper_job, other_job)] == [
        None,
        "helper",
        "other",
    ]
    assert repeats == [(first, True, []), (helper_job, True, [])]
    assert len(fake.started) == 3
    key = request().key
    assert jobs._keys == {
        (None, key): first["id"],
        ("helper", key): helper_job["id"],
        ("other", key): other_job["id"],
    }
    assert refusal(jobs.launch, request(given=other), by="helper")[:2] == (
        409,
        f"the key {key} launched job {helper_job['id']} with other settings",
    )


class Watched(threading.Event):
    """A key's pending event that says when a second request waits on it."""

    def __init__(self):
        super().__init__()
        self.entered = threading.Event()

    def wait(self, timeout=None):
        self.entered.set()
        return super().wait(timeout)


@pytest.fixture
def checks(monkeypatch):
    """The tool's check held until the test lets it answer."""
    asked = threading.Event()
    answer = threading.Event()
    answers = []
    real = jobs_module.check

    def check(program, words, given):
        asked.set()
        answer.wait(DEADLINE)
        return answers.pop(0) if answers else real(program, words, given)

    monkeypatch.setattr(jobs_module, "check", check)
    return asked, answer, answers


def in_thread(call, *arguments, **keywords):
    """Run a call in a thread; its outcome, once it is joined."""
    outcome = {}

    def run():
        try:
            outcome["answer"] = call(*arguments, **keywords)
        except Refusal as refused:
            outcome["refusal"] = refused

    thread = threading.Thread(target=run)
    thread.start()
    return thread, outcome


@CALLERS
def test_a_repeat_during_the_first_launch_waits_for_it(jobs, store, checks, by):
    asked, answer, _ = checks
    first, launched = in_thread(jobs.launch, request(), by=by)
    asked.wait(DEADLINE)
    watched = Watched()
    jobs._pending[(by, request().key)] = watched
    second, repeated = in_thread(jobs.launch, request(), by=by)
    watched.entered.wait(DEADLINE)

    answer.set()
    first.join(DEADLINE)
    second.join(DEADLINE)

    assert launched["answer"][1] is False
    assert repeated["answer"] == (launched["answer"][0], True, [])
    assert len(list(store.jobs.iterdir())) == 1


def until(condition):
    deadline = time.monotonic() + DEADLINE
    while not condition():
        assert time.monotonic() < deadline, "the condition did not come to hold"
        time.sleep(0.01)


def test_a_launch_under_way_holds_its_key_from_its_own_caller_alone(
    jobs, store, checks
):
    asked, answer, _ = checks
    first, launched = in_thread(jobs.launch, request(), by=None)
    asked.wait(DEADLINE)
    watched = Watched()
    jobs._pending[(None, request().key)] = watched
    second, helped = in_thread(jobs.launch, request(), by="helper")
    try:
        until(lambda: ("helper", request().key) in jobs._pending)
    finally:
        answer.set()
        first.join(DEADLINE)
        second.join(DEADLINE)

    assert not watched.entered.is_set()
    assert launched["answer"][1] is helped["answer"][1] is False
    assert launched["answer"][0]["id"] != helped["answer"][0]["id"]
    assert len(list(store.jobs.iterdir())) == 2


def test_a_repeat_of_a_refused_launch_goes_on_as_a_new_one(jobs, store, checks):
    asked, answer, answers = checks
    answers.append(
        {
            "ok": False,
            "problems": [
                {
                    "path": ["width"],
                    "kind": "greater_than_equal",
                    "message": "Input should be greater than or equal to 100",
                }
            ],
        }
    )
    first, refused = in_thread(jobs.launch, request(), by=None)
    asked.wait(DEADLINE)
    watched = Watched()
    jobs._pending[(None, request().key)] = watched
    second, launched = in_thread(jobs.launch, request(), by=None)
    watched.entered.wait(DEADLINE)

    answer.set()
    first.join(DEADLINE)
    second.join(DEADLINE)

    assert refused["refusal"].status == 422
    assert launched["answer"][1] is False
    assert [folder.name for folder in store.jobs.iterdir()] == [
        launched["answer"][0]["id"]
    ]


def test_a_start_the_location_refuses_leaves_the_job_failed(jobs, store, fake):
    fake.outcome = Refused("the job could not be started: Resource unavailable")
    events = heard(jobs)

    summary, existing, _ = jobs.launch(request(), by=None)

    assert existing is False
    assert (summary["state"], summary["message"], summary["ended"]) == (
        "failed",
        "the job could not be started: Resource unavailable",
        "2026-11-17T14:05:09Z",
    )
    record = json.loads(read(store.jobs / summary["id"], "job.json"))
    assert record["state"] == {
        "name": "failed",
        "message": "the job could not be started: Resource unavailable",
        "at": "2026-11-17T14:05:09Z",
    }
    assert [event.data["state"] for event in events] == ["queued", "failed"]
    assert jobs.launch(request(), by=None) == (summary, True, [])


def test_a_start_not_confirmed_writes_job_stop_and_fails(jobs, store, fake):
    fake.outcome = Unconfirmed()

    summary, _, _ = jobs.launch(request(), by=None)

    assert (summary["state"], summary["message"]) == ("failed", "start not confirmed")
    assert summary["stop_asked"] is True
    assert read(store.jobs / summary["id"], "job.stop") == "2026-11-17T14:05:09Z\n"


def test_a_scheduler_s_id_is_recorded(store, tools, fake, clock):
    fake.outcome = Accepted("98765")
    jobs = Jobs(store, tools, kinds={"slurm": fake}, clock=clock, every=None)
    events = heard(jobs)

    summary, _, _ = jobs.launch(request(project="lab", location="gpu"), by=None)

    assert summary["scheduler_id"] == "98765"
    record = json.loads(read(store.jobs / summary["id"], "job.json"))
    assert record["scheduler_id"] == "98765"
    assert [event.data["scheduler_id"] for event in events] == [None, "98765"]


def launched(jobs, *, by=None, **fields):
    summary, _, _ = jobs.launch(request(**fields), by=by)
    return summary["id"]


def status(store, job_id, *lines):
    (store.jobs / job_id / "job.status").write_text(
        "".join(f"{line}\n" for line in lines), encoding="utf-8"
    )


STARTED = "started 1 2026-11-17T14:07:51Z node12 30211"
ENDED = "ended 1 2026-11-17T14:21:38Z 0"


def state(jobs, job_id):
    [summary] = [found for found in jobs.summaries() if found["id"] == job_id]
    return summary["state"], summary["message"]


def test_the_watcher_follows_a_job_from_its_start_to_its_end(jobs, store, fake, clock):
    job_id = launched(jobs)
    events = heard(jobs)
    fake.present[job_id] = Listed(30211, "node12", None)

    jobs.follow()
    queued = state(jobs, job_id)
    status(store, job_id, STARTED)
    clock.advance(2)
    jobs.follow()
    running = state(jobs, job_id)
    jobs.follow()
    status(store, job_id, STARTED, ENDED)
    clock.advance(2)
    jobs.follow()
    ended = state(jobs, job_id)
    del fake.present[job_id]
    jobs.follow()

    assert queued == ("queued", "starting")
    assert running == ("running", "on node12 since 15:07")
    assert ended == ("done", "exit status 0")
    record = json.loads(read(store.jobs / job_id, "job.json"))
    assert record["state"] == {
        "name": "done",
        "message": "exit status 0",
        "at": "2026-11-17T14:21:38Z",
    }
    assert [(event.data["state"], event.data["message"]) for event in events] == [
        running,
        ("done", "exit status 0"),
    ]
    assert fake.reaped == 5


def test_a_job_gone_without_its_end_line_is_concluded_after_the_wait(
    jobs, store, fake, clock
):
    job_id = launched(jobs)
    fake.present[job_id] = Listed(30211, "node12", None)
    jobs.follow()
    status(store, job_id, STARTED)
    jobs.follow()
    del fake.present[job_id]

    clock.advance(1)
    jobs.follow()
    kept = state(jobs, job_id)
    clock.advance(1.5)
    jobs.follow()
    early = state(jobs, job_id)
    clock.advance(0.5)
    jobs.follow()

    assert kept == early == ("running", "on node12 since 15:07")
    assert state(jobs, job_id) == ("failed", "ended without a status")


def test_a_location_that_does_not_answer_keeps_the_state_and_says_so(
    jobs, store, fake, clock
):
    job_id = launched(jobs)
    fake.present[job_id] = Listed(30211, "node12", None)
    status(store, job_id, STARTED)
    jobs.follow()
    fake.silent = True
    clock.advance(600)
    jobs.follow()
    silent = state(jobs, job_id)
    status(store, job_id, STARTED, ENDED)
    jobs.follow()

    assert silent == (
        "running",
        "on node12 since 15:07; ps has not answered since 15:05",
    )
    assert state(jobs, job_id) == ("done", "exit status 0")


def test_a_location_is_asked_again_once_its_interval_passed(store, tools, clock):
    fake = Fake(store.jobs, interval=15)
    jobs = Jobs(store, tools, kinds={"local": fake}, clock=clock, every=None)
    first = launched(jobs)
    fake.present[first] = Listed(30211, "node12", None)

    jobs.follow()
    clock.advance(14)
    jobs.follow()
    second = launched(jobs, key="k2")
    fake.present[second] = Listed(30212, "node12", None)
    jobs.follow()
    clock.advance(15)
    jobs.follow()
    jobs.follow()

    assert fake.asked == [[first], [first, second], [first, second]]


def test_a_job_started_after_the_question_has_no_presence_yet(jobs, store, fake):
    job_id = launched(jobs)
    status(store, job_id, STARTED, ENDED)

    def start_meanwhile():
        jobs._jobs[job_id].tick = jobs._tick + 1

    fake.during = start_meanwhile
    jobs.follow()

    assert state(jobs, job_id) == ("queued", "starting")
    assert jobs._jobs[job_id].presence is None


def held_start(fake):
    """Hold the fake's starts until the test lets them answer.

    Returns:
        The event set once a start begins, and the one that lets it answer.
    """
    begun = threading.Event()
    answer = threading.Event()
    start = fake.start

    def held(folder, record):
        begun.set()
        answer.wait(DEADLINE)
        return start(folder, record)

    fake.start = held
    return begun, answer


@pytest.mark.parametrize("restarted", [False, True], ids=["a launch", "a restart"])
def test_an_answer_asked_while_a_start_is_made_says_nothing_of_the_job(
    store, tools, clock, restarted
):
    fake = Fake(store.jobs, interval=15)
    fake.outcome = Accepted("98765")
    jobs = Jobs(store, tools, kinds={"slurm": fake}, clock=clock, every=None)
    if restarted:
        job_id = launched(jobs, project="lab", location="gpu")
        status(store, job_id, f"{STARTED} 98765", ENDED)
        jobs.follow()
        again = Restart.model_validate(
            {"overwrite": True, "key": "k2", "version": "1.2"}
        )
        call = (jobs.restart, job_id, again)
    else:
        call = (jobs.launch, request(project="lab", location="gpu"))
    before = len(fake.asked)
    begun, answer = held_start(fake)
    thread, outcome = in_thread(*call, by=None)
    try:
        assert begun.wait(DEADLINE)
        jobs.follow()
    finally:
        answer.set()
        thread.join(DEADLINE)
    job_id = outcome["answer"][0]["id"]
    started = state(jobs, job_id)
    fake.present[job_id] = Listed(None, None, "PENDING")

    _, sent, _ = jobs.stop(job_id, by=None)
    jobs.follow()

    assert fake.signals == [(job_id, "TERM")]
    assert (started, sent) == (("queued", "starting"), False)
    assert fake.asked[before:] == [[job_id], [job_id]]


def test_a_job_whose_lock_is_held_is_passed_over(jobs, store, fake):
    job_id = launched(jobs)
    status(store, job_id, STARTED, ENDED)
    held = jobs._jobs[job_id].lock

    with held:
        jobs.follow()
        during = state(jobs, job_id)
    jobs.follow()

    assert during == ("queued", "starting")
    assert state(jobs, job_id) == ("done", "exit status 0")


class Contended:
    """A job's lock that sets an event when a caller has to wait for it."""

    def __init__(self, waiting):
        self.held = threading.Lock()
        self.waiting = waiting

    def acquire(self, *, blocking=True):
        if self.held.acquire(blocking=False):
            return True
        if not blocking:
            return False
        self.waiting.set()
        return self.held.acquire()

    def release(self):
        self.held.release()

    def __enter__(self):
        """Take the lock, as ``with`` does: waiting where it is held."""
        return self.acquire()

    def __exit__(self, *_):
        """Release the lock."""
        self.release()


def ended_job(jobs):
    """A job launched and concluded done: its id."""
    job_id = launched(jobs)
    status(jobs.store, job_id, STARTED, ENDED)
    jobs.follow()
    return job_id


def beside_a_restart(jobs, job_id, monkeypatch, call, *arguments, **keywords):
    """A restart of a job held in the tool's check, and a call made meanwhile.

    The check answers once the call has come as far as it goes while the restart
    holds the job: it waits for the job's lock, is in a check of its own, or has
    returned. Both threads are joined, also where an assertion fails.

    Returns:
        The restart's outcome and the call's, as ``in_thread`` gives them.
    """
    begun = threading.Event()
    arrived = threading.Event()
    answer = threading.Event()
    real = jobs_module.check

    def check(program, words, given):
        (arrived if begun.is_set() else begun).set()
        answer.wait(DEADLINE)
        return real(program, words, given)

    def meanwhile():
        try:
            return call(*arguments, **keywords)
        finally:
            arrived.set()

    monkeypatch.setattr(jobs_module, "check", check)
    jobs._jobs[job_id].lock = Contended(arrived)
    restart = Restart.model_validate({"overwrite": True, "key": "k2", "version": "1.2"})
    threads = []
    try:
        first, restarted = in_thread(jobs.restart, job_id, restart, by=None)
        threads.append(first)
        assert begun.wait(DEADLINE)
        second, called = in_thread(meanwhile)
        threads.append(second)
        assert arrived.wait(DEADLINE)
    finally:
        answer.set()
        for thread in threads:
            thread.join(DEADLINE)
    return restarted, called


def told(outcome):
    """What a call in a thread gave: its answer, or its refusal's status and message."""
    if "refusal" in outcome:
        return outcome["refusal"].status, outcome["refusal"].message
    return outcome["answer"]


def test_two_restarts_of_one_job_at_once_make_one_run(jobs, fake, monkeypatch):
    job_id = ended_job(jobs)
    other = Restart.model_validate({"overwrite": True, "key": "k3", "version": "1.2"})

    restarted, again = beside_a_restart(
        jobs, job_id, monkeypatch, jobs.restart, job_id, other, by=None
    )

    assert told(restarted).job["run"] == 2
    assert told(again) == (
        409,
        f"job {job_id} is queued; only a job that has ended runs again",
    )
    assert [record.run for _, record in fake.started] == [1, 2]
    assert jobs._keys == {(None, "k2"): job_id}


def test_a_stop_sent_during_a_restart_stops_the_new_run(jobs, store, monkeypatch):
    job_id = ended_job(jobs)

    restarted, stopped = beside_a_restart(
        jobs, job_id, monkeypatch, jobs.stop, job_id, by=None
    )

    [summary] = jobs.summaries()
    assert told(stopped) == (summary, False, False)
    assert (summary["run"], summary["stop_asked"]) == (2, True)
    assert told(restarted).job["run"] == 2
    assert read(store.jobs / job_id, "job.stop") == "2026-11-17T14:05:09Z\n"


def test_a_delete_sent_during_a_restart_stops_the_new_run_before_it_removes_it(
    store, tools, fake, clock, monkeypatch
):
    jobs = Jobs(
        store, tools, kinds={"local": fake}, clock=clock, every=None, delete_wait=0
    )
    job_id = ended_job(jobs)
    events = heard(jobs)

    restarted, deleted = beside_a_restart(
        jobs, job_id, monkeypatch, jobs.delete, job_id
    )

    assert told(restarted).job["run"] == 2
    assert told(deleted) == {
        "id": job_id,
        "left": [],
        "note": "the job had not ended after 0 s; it may still run at this machine",
    }
    assert [
        (event.kind, event.data.get("run"), event.data.get("stop_asked"))
        for event in events
    ] == [("job", 2, False), ("job", 2, True), ("deleted", None, None)]
    assert jobs.summaries() == []


def as_its_key_is_mapped(jobs, monkeypatch, key, call, *arguments):
    """A call made in a thread of its own as a launch or a restart maps its key.

    The call starts once the key is to become its job's, and the key becomes it
    once the call has come as far as it goes meanwhile: it waits for the job's
    lock, or has returned. Every job takes a lock that tells when the call
    waits for it, a launched one as it is made.

    Returns:
        What ``joined`` reads once the key is mapped.
    """
    arrived = threading.Event()
    returned = threading.Event()
    for job in jobs._jobs.values():
        job.lock = Contended(arrived)
    made = jobs._make
    released = jobs._release
    seen = {}

    def make(request, prepared, by, writing):
        job = made(request, prepared, by, writing)
        job.lock.release()
        job.lock = Contended(arrived)
        job.lock.acquire()
        return job

    def meanwhile():
        try:
            return call(*arguments)
        finally:
            returned.set()
            arrived.set()

    def release(of, job_id):
        if of == key and job_id is not None and not seen:
            seen["thread"], seen["outcome"] = in_thread(meanwhile)
            assert arrived.wait(DEADLINE)
            seen["waited"] = not returned.is_set()
        released(of, job_id)

    monkeypatch.setattr(jobs, "_make", make)
    monkeypatch.setattr(jobs, "_release", release)
    return seen


def joined(seen):
    """Whether the call waited for the job's lock while the key was mapped; its end.

    The call's thread is joined, and its end is what ``told`` gives.
    """
    seen["thread"].join(DEADLINE)
    assert not seen["thread"].is_alive()
    return seen["waited"], told(seen["outcome"])


def test_a_run_again_as_a_launch_s_key_is_mapped_waits_and_frees_it(
    jobs, fake, monkeypatch
):
    fake.outcome = Refused("sbatch: error: invalid partition")
    key = request().key
    again = Restart.model_validate({"overwrite": True, "key": "r1", "version": "1.2"})
    seen = as_its_key_is_mapped(
        jobs,
        monkeypatch,
        ("helper", key),
        lambda: jobs.restart(jobs.summaries()[0]["id"], again, by=None),
    )

    summary, _, _ = jobs.launch(request(), by="helper")
    waited, restarted = joined(seen)
    repeat, existing, _ = jobs.launch(request(), by="helper")

    assert waited is True
    assert (restarted.job["id"], restarted.job["run"], restarted.job["by"]) == (
        summary["id"],
        2,
        None,
    )
    assert (repeat["id"] != summary["id"], repeat["by"], existing) == (
        True,
        "helper",
        False,
    )
    assert jobs._keys == {(None, "r1"): summary["id"], ("helper", key): repeat["id"]}


def test_a_delete_as_a_launch_s_key_is_mapped_waits_and_frees_it(
    jobs, fake, monkeypatch
):
    fake.outcome = Refused("sbatch: error: invalid partition")
    seen = as_its_key_is_mapped(
        jobs,
        monkeypatch,
        ("helper", request().key),
        lambda: jobs.delete(jobs.summaries()[0]["id"]),
    )

    summary, _, _ = jobs.launch(request(), by="helper")
    waited, deleted = joined(seen)
    keys = dict(jobs._keys)
    repeat, existing, _ = jobs.launch(request(), by="helper")

    assert waited is True
    assert deleted == {"id": summary["id"], "left": [], "note": None}
    assert keys == {}
    assert (repeat["id"] != summary["id"], existing) == (True, False)


def test_a_delete_as_a_restart_s_key_is_mapped_waits_and_frees_it(
    jobs, fake, monkeypatch
):
    fake.outcome = Refused("sbatch: error: invalid partition")
    job_id = launched(jobs)
    again = Restart.model_validate({"overwrite": True, "key": "r1", "version": "1.2"})
    seen = as_its_key_is_mapped(
        jobs, monkeypatch, (None, "r1"), lambda: jobs.delete(job_id)
    )

    restarted, _, _ = jobs.restart(job_id, again, by=None)
    waited, deleted = joined(seen)
    keys = dict(jobs._keys)

    assert waited is True
    assert restarted["run"] == 2
    assert deleted == {"id": job_id, "left": [], "note": None}
    assert keys == {}
    assert refusal(jobs.restart, job_id, again, by=None)[:2] == (
        404,
        f"no job is named {job_id!r}",
    )


def test_a_scheduler_s_word_is_asked_once_the_job_is_concluded(
    store, tools, fake, clock
):
    fake.outcome = Accepted("98765")
    fake.said = "COMPLETED"
    jobs = Jobs(store, tools, kinds={"slurm": fake}, clock=clock, every=None)
    job_id = launched(jobs, project="lab", location="gpu")
    fake.present[job_id] = Listed(None, None, "PENDING")

    jobs.follow()
    pending = state(jobs, job_id)
    status(store, job_id, f"{STARTED} 98765", ENDED)
    fake.present[job_id] = Listed(None, None, "COMPLETING")
    jobs.follow()
    completing = state(jobs, job_id)
    del fake.present[job_id]
    jobs.follow()

    assert pending == ("queued", "Slurm job 98765: PENDING")
    assert completing == ("running", "on node12 since 15:07")
    assert state(jobs, job_id) == ("done", "exit status 0; Slurm: COMPLETED")


def test_a_job_that_ended_while_the_server_was_down_ended_at_its_end_line(
    store, tools, fake, clock, job
):
    made_by_hand(job, store, "20261117-140509-3fa2", STARTED, ENDED)
    clock.advance(12 * 3600)
    jobs = Jobs(store, tools, kinds={"local": fake}, clock=clock, every=None)

    jobs.follow()

    [summary] = jobs.summaries()
    assert (summary["state"], summary["ended"]) == ("done", "2026-11-17T14:21:38Z")


def test_a_job_stopped_that_its_location_no_longer_lists_ends_at_once(
    store, tools, fake, clock
):
    fake.outcome = Accepted("98765")
    fake.said = "CANCELLED"
    jobs = Jobs(
        store,
        tools,
        kinds={"slurm": fake},
        clock=clock,
        every=None,
        delete_wait=DEADLINE,
    )
    stopped = launched(jobs, project="lab", location="gpu")
    deleted = launched(jobs, project="lab", location="gpu", key="k2")
    fake.present[stopped] = fake.present[deleted] = Listed(None, None, "PENDING")
    jobs.follow()

    jobs.stop(stopped, by=None)
    thread, outcome = in_thread(jobs.delete, deleted)
    deadline = time.monotonic() + DEADLINE
    while not jobs._jobs[deleted].deleting:
        assert time.monotonic() < deadline
        thread.join(0.01)
    fake.present.clear()
    while thread.is_alive():
        assert time.monotonic() < deadline
        jobs.follow()
        thread.join(0.01)

    assert state(jobs, stopped) == (
        "stopped",
        "stopped before it started; Slurm: CANCELLED",
    )
    assert outcome["answer"]["note"] is None
    assert fake.signals == [(stopped, "TERM"), (deleted, "TERM")]


def full(monkeypatch):
    """The store's disk full: neither ``job.json`` nor ``job.stop`` is written."""

    def refuse(self, *_):
        raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))

    monkeypatch.setattr(Store, "write_record", refuse)
    monkeypatch.setattr(Store, "write_stop", refuse)


DONE = {"name": "done", "message": "exit status 0", "at": "2026-11-17T14:21:38Z"}


def test_a_final_state_that_cannot_be_written_is_shown_and_written_later(
    jobs, store, monkeypatch
):
    job_id = launched(jobs)
    folder = store.jobs / job_id
    status(store, job_id, STARTED, ENDED)
    events = heard(jobs)

    with monkeypatch.context() as patched:
        full(patched)
        jobs.follow()
        shown = state(jobs, job_id)
        on_disk = json.loads(read(folder, "job.json"))["state"]
        stopped = refusal(jobs.stop, job_id, by=None)[:2]
        jobs.follow()
        still = json.loads(read(folder, "job.json"))["state"]
    jobs.follow()

    assert shown == ("done", "exit status 0")
    assert on_disk is still is None
    assert stopped == (409, f"job {job_id} has ended")
    assert jobs.job(job_id)["record"].model_dump(mode="json")["state"] == DONE
    assert json.loads(read(folder, "job.json"))["state"] == DONE
    assert [(event.data["state"], event.data["ended"]) for event in events] == [
        ("done", "2026-11-17T14:21:38Z")
    ]


def test_a_job_whose_final_state_cannot_be_written_is_deleted_at_once(
    store, tools, fake, clock, monkeypatch
):
    jobs = Jobs(
        store, tools, kinds={"local": fake}, clock=clock, every=None, delete_wait=0
    )
    job_id = launched(jobs)
    status(store, job_id, STARTED, ENDED)

    with monkeypatch.context() as patched:
        full(patched)
        jobs.follow()
        deleted = jobs.delete(job_id)

    assert deleted == {"id": job_id, "left": [], "note": None}
    assert not (store.jobs / job_id).exists()
    assert jobs.summaries() == []


def test_a_record_that_left_the_folder_is_written_from_the_one_the_server_holds(
    jobs, store
):
    job_id = launched(jobs)
    folder = store.jobs / job_id
    status(store, job_id, STARTED, ENDED)
    (folder / "job.json").unlink()

    jobs.follow()

    assert state(jobs, job_id) == ("done", "exit status 0")
    record = json.loads(read(folder, "job.json"))
    assert (record["id"], record["key"], record["state"]) == (
        job_id,
        "c41b6a0e-5d2f-4c8e-9a37-0f1d2e3b4a59",
        DONE,
    )


def test_a_stop_writes_job_stop_and_sends_term_to_a_listed_job(
    jobs, store, fake, clock
):
    job_id = launched(jobs)
    fake.present[job_id] = Listed(30211, "node12", None)
    jobs.follow()
    events = heard(jobs)

    summary, sent, _ = jobs.stop(job_id, by=None)

    assert sent is True
    assert summary["stop_asked"] is True
    assert read(store.jobs / job_id, "job.stop") == "2026-11-17T14:05:09Z\n"
    assert fake.signals == [(job_id, "TERM")]
    assert [event.data["stop_asked"] for event in events] == [True]


@pytest.mark.parametrize(
    ("launcher", "stopper"),
    [(None, None), ("helper", None), ("helper", "helper")],
    ids=["the person's own", "the person stops helper's", "helper's own"],
)
def test_the_person_stops_any_job_and_an_ai_program_its_own(
    jobs, fake, launcher, stopper
):
    job_id = launched(jobs, by=launcher)
    fake.present[job_id] = Listed(30211, "node12", None)
    jobs.follow()

    summary, sent, _ = jobs.stop(job_id, by=stopper)

    assert (sent, summary["stop_asked"], summary["by"]) == (True, True, launcher)
    assert fake.signals == [(job_id, "TERM")]


def test_kill_follows_a_term_the_job_outlived(store, tools, fake, clock):
    jobs = Jobs(
        store, tools, kinds={"local": fake}, clock=clock, every=None, kill_after=30
    )
    job_id = launched(jobs)
    fake.present[job_id] = Listed(30211, "node12", None)
    jobs.follow()
    jobs.stop(job_id, by=None)

    clock.advance(29)
    jobs.follow()
    early = list(fake.signals)
    clock.advance(1)
    jobs.follow()
    jobs.follow()

    assert early == [(job_id, "TERM")]
    assert fake.signals == [(job_id, "TERM"), (job_id, "KILL")]


def test_a_kill_not_taken_is_sent_again(store, tools, fake, clock):
    jobs = Jobs(
        store, tools, kinds={"local": fake}, clock=clock, every=None, kill_after=0
    )
    job_id = launched(jobs)
    fake.present[job_id] = Listed(30211, "node12", None)
    jobs.follow()
    jobs.stop(job_id, by=None)
    fake.taken = False

    jobs.follow()
    fake.taken = True
    jobs.follow()
    jobs.follow()

    assert fake.signals == [(job_id, "TERM"), (job_id, "KILL"), (job_id, "KILL")]


def test_kill_waits_while_the_location_does_not_answer(store, tools, fake, clock):
    jobs = Jobs(
        store, tools, kinds={"local": fake}, clock=clock, every=None, kill_after=30
    )
    job_id = launched(jobs)
    fake.present[job_id] = Listed(30211, "node12", None)
    jobs.follow()
    jobs.stop(job_id, by=None)
    fake.silent = True

    clock.advance(30)
    jobs.follow()
    silent = list(fake.signals)
    fake.silent = False
    jobs.follow()

    assert silent == [(job_id, "TERM")]
    assert fake.signals == [(job_id, "TERM"), (job_id, "KILL")]


def test_a_stop_the_location_did_not_take_is_sent_at_each_pass(jobs, store, fake):
    job_id = launched(jobs)
    _, before, _ = jobs.stop(job_id, by=None)
    fake.present[job_id] = Listed(30211, "node12", None)
    fake.taken = False

    jobs.follow()
    fake.taken = True
    jobs.follow()
    jobs.follow()

    assert before is False
    assert fake.signals == [(job_id, "TERM"), (job_id, "TERM")]


def test_a_stop_while_the_location_is_silent_is_sent_once_it_answers(jobs, store, fake):
    job_id = launched(jobs)
    fake.present[job_id] = Listed(30211, "node12", None)
    fake.silent = True
    jobs.follow()

    _, sent, _ = jobs.stop(job_id, by=None)
    jobs.follow()
    fake.silent = False
    jobs.follow()

    assert sent is False
    assert fake.signals == [(job_id, "TERM")]


def test_a_stop_of_a_job_elsewhere_has_nothing_to_send(jobs, store, fake):
    job_id = launched(jobs)
    status(store, job_id, STARTED)
    fake.present[job_id] = Elsewhere("node12")
    jobs.follow()

    _, sent, _ = jobs.stop(job_id, by=None)

    assert sent is False
    assert jobs._jobs[job_id].stop_done is True
    assert state(jobs, job_id) == ("running", "on node12 since 15:07")


def test_a_stop_is_refused_for_no_job_and_one_that_ended(jobs, fake):
    fake.outcome = Refused("no")
    job_id = launched(jobs)

    assert refusal(jobs.stop, "20261117-140509-3fb0", by=None)[:2] == (
        404,
        "no job is named '20261117-140509-3fb0'",
    )
    assert refusal(jobs.stop, job_id, by=None)[:2] == (409, f"job {job_id} has ended")


FAILED = "ended 1 2026-11-17T14:21:38Z 1"


def end_line(jobs, fake, job_id):
    """The run writes its end line, and no pass has read it yet."""
    status(jobs.store, job_id, STARTED, FAILED)


def gone(jobs, fake, job_id):
    """The location answers without the job, which wrote no end line."""
    del fake.present[job_id]
    jobs.follow()


WAITS = "is no longer listed at its location; the server waits for its end line"


@pytest.mark.parametrize(
    ("ends", "told"),
    [
        pytest.param(
            end_line, ("has ended", ("failed", "exit status 1")), id="its end line"
        ),
        pytest.param(
            gone,
            (WAITS, ("failed", "ended without a status")),
            id="its location without it",
        ),
    ],
)
def test_a_stop_after_the_job_ended_by_itself_is_refused(jobs, fake, clock, ends, told):
    said, concluded = told
    job_id = launched(jobs)
    fake.present[job_id] = Listed(30211, "node12", None)
    status(jobs.store, job_id, STARTED)
    jobs.follow()
    ends(jobs, fake, job_id)
    shown = state(jobs, job_id)

    refused = refusal(jobs.stop, job_id, by=None)[:2]
    fake.present.clear()
    clock.advance(2)
    jobs.follow()

    assert shown == ("running", "on node12 since 15:07")
    assert refused == (409, f"job {job_id} {said}")
    assert not (jobs.store.jobs / job_id / "job.stop").exists()
    assert fake.signals == []
    assert state(jobs, job_id) == concluded


def test_a_stop_is_taken_while_the_location_is_silent_after_it_missed_the_job(
    jobs, fake, clock
):
    job_id = launched(jobs)
    fake.present[job_id] = listed = Listed(30211, "node12", None)
    status(jobs.store, job_id, STARTED)
    jobs.follow()
    gone(jobs, fake, job_id)
    fake.silent = True
    clock.advance(1)
    jobs.follow()
    silent = state(jobs, job_id)

    sent = jobs.stop(job_id, by=None)[1]
    fake.silent = False
    fake.present[job_id] = listed
    clock.advance(1)
    jobs.follow()

    assert silent == (
        "running",
        "on node12 since 15:07; ps has not answered since 15:05",
    )
    assert sent is False
    assert (jobs.store.jobs / job_id / "job.stop").exists()
    assert fake.signals == [(job_id, "TERM")]


def test_a_stop_after_the_end_line_is_refused_while_slurm_still_lists_the_job(
    store, tools, fake, clock
):
    fake.outcome = Accepted("98765")
    fake.said = "FAILED"
    jobs = Jobs(store, tools, kinds={"slurm": fake}, clock=clock, every=None)
    job_id = launched(jobs, project="lab", location="gpu")
    status(store, job_id, f"{STARTED} 98765", FAILED)
    fake.present[job_id] = Listed(None, None, "COMPLETING")
    jobs.follow()
    completing = state(jobs, job_id)

    refused = refusal(jobs.stop, job_id, by=None)[:2]
    del fake.present[job_id]
    jobs.follow()

    assert completing == ("running", "on node12 since 15:07")
    assert refused == (409, f"job {job_id} has ended")
    assert not (store.jobs / job_id / "job.stop").exists()
    assert state(jobs, job_id) == ("failed", "exit status 1; Slurm: FAILED")


def test_a_stop_whose_file_cannot_be_written_is_refused_with_500(
    jobs, store, monkeypatch
):
    job_id = launched(jobs)

    def write_stop(self, job_id, at):
        raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))

    monkeypatch.setattr(Store, "write_stop", write_stop)

    assert refusal(jobs.stop, job_id, by=None)[:2] == (
        500,
        "the job's folder cannot be written: No space left on device",
    )


def made_by_hand(job, store, job_id, *lines, **fields):
    folder = job(
        store.jobs,
        job_id,
        location={"name": "here", "kind": "local"},
        scheduler_id=None,
        state=None,
        **fields,
    )
    if lines:
        status(store, job_id, *lines)
    return folder


def test_a_new_server_sends_the_stop_a_job_has_beside_it(
    store, tools, fake, clock, job
):
    folder = made_by_hand(job, store, "20261117-140509-3fa2", STARTED)
    (folder / "job.stop").write_text("2026-11-17T14:12:03Z\n", encoding="utf-8")
    fake.present["20261117-140509-3fa2"] = Listed(30211, "node12", None)
    jobs = Jobs(store, tools, kinds={"local": fake}, clock=clock, every=None)

    jobs.follow()
    jobs.follow()

    assert fake.signals == [("20261117-140509-3fa2", "TERM")]


def test_a_stop_beside_a_job_its_location_has_gone_has_nothing_to_send(
    store, tools, fake, clock, job
):
    folder = made_by_hand(job, store, "20261117-140509-3fa2", STARTED)
    (folder / "job.stop").write_text("2026-11-17T14:12:03Z\n", encoding="utf-8")
    jobs = Jobs(store, tools, kinds={"local": fake}, clock=clock, every=None)

    jobs.follow()
    fake.present["20261117-140509-3fa2"] = Listed(30211, "node12", None)
    jobs.follow()

    assert fake.signals == []


def test_a_job_left_mid_launch_fails_at_its_location_s_first_answer(
    store, tools, fake, clock, job
):
    folder = made_by_hand(job, store, "20261117-140509-3fa2")
    jobs = Jobs(store, tools, kinds={"local": fake}, clock=clock, every=None)

    jobs.follow()

    assert state(jobs, "20261117-140509-3fa2") == (
        "failed",
        "not started; the server stopped during the launch",
    )
    assert read(folder, "job.stop") == "2026-11-17T14:05:09Z\n"


def test_a_job_read_at_the_start_and_listed_then_is_followed_as_any(
    store, tools, fake, clock, job
):
    made_by_hand(job, store, "20261117-140509-3fa2")
    fake.present["20261117-140509-3fa2"] = Listed(30211, "node12", None)
    jobs = Jobs(store, tools, kinds={"local": fake}, clock=clock, every=None)

    jobs.follow()
    listed = state(jobs, "20261117-140509-3fa2")
    del fake.present["20261117-140509-3fa2"]
    jobs.follow()
    clock.advance(2)
    jobs.follow()

    assert listed == ("queued", "starting")
    assert state(jobs, "20261117-140509-3fa2") == (
        "failed",
        (
            "ended without a status line; its folder may be missing or not writable "
            "where it ran"
        ),
    )


def test_a_start_line_that_names_the_id_after_the_start_gives_the_job_its_id(
    store, tools, fake, clock, job
):
    job(store.jobs, "20261117-140509-3fa2", scheduler_id=None, state=None)
    asked = []

    def observe(records):
        asked.append([record.scheduler_id for record in records])
        status(store, "20261117-140509-3fa2", f"{STARTED} 98765")
        queue = {"98765": Listed(None, None, "RUNNING")}
        answer = {r.id: queue.get(r.scheduler_id or "", Gone(None)) for r in records}
        return {"slurm": answer}

    fake.observe = observe
    jobs = Jobs(store, tools, kinds={"slurm": fake}, clock=clock, every=None)

    jobs.follow()
    [taken] = jobs.summaries()
    clock.advance(120)
    jobs.follow()
    shown = state(jobs, "20261117-140509-3fa2")
    _, sent, _ = jobs.stop("20261117-140509-3fa2", by=None)

    assert asked == [[None], ["98765"]]
    assert taken["scheduler_id"] == "98765"
    assert shown == ("running", "on node12 since 15:07")
    assert sent is True
    assert fake.signals == [("20261117-140509-3fa2", "TERM")]


def test_a_job_that_takes_its_id_is_asked_about_at_the_next_pass_and_stopped(
    store, tools, fake, clock, job
):
    job(store.jobs, "20261117-140509-3fa2", scheduler_id=None, state=None)
    asked = []

    def observe(records):
        asked.append([record.scheduler_id for record in records])
        status(store, "20261117-140509-3fa2", f"{STARTED} 98765")
        queue = {"98765": Listed(None, None, "RUNNING")}
        answer = {r.id: queue.get(r.scheduler_id or "", Gone(None)) for r in records}
        return {"slurm": answer}

    fake.observe = observe
    fake.interval = 15
    jobs = Jobs(store, tools, kinds={"slurm": fake}, clock=clock, every=None)

    jobs.follow()
    _, sent, _ = jobs.stop("20261117-140509-3fa2", by=None)
    clock.advance(1)
    jobs.follow()

    assert asked == [[None], ["98765"]]
    assert sent is False
    assert (store.jobs / "20261117-140509-3fa2" / "job.stop").exists()
    assert fake.signals == [("20261117-140509-3fa2", "TERM")]


def test_the_jobs_are_listed_newest_first_and_counted_by_project(
    store, tools, fake, clock, job
):
    job(store.jobs, "20261117-140509-3fa2", project="lab")
    job(store.jobs, "20261117-150000-0001", project="other")
    job(store.jobs, "20261117-160000-0002", project="lab")
    (store.jobs / "notes").mkdir()
    jobs = Jobs(store, tools, kinds={"local": fake}, clock=clock, every=None)

    assert [found["id"] for found in jobs.summaries()] == [
        "20261117-160000-0002",
        "20261117-150000-0001",
        "20261117-140509-3fa2",
    ]
    assert [found["id"] for found in jobs.summaries("lab")] == [
        "20261117-160000-0002",
        "20261117-140509-3fa2",
    ]
    assert jobs.summaries("nothing") == []
    assert (jobs.count("lab"), jobs.count("other"), jobs.count("x")) == (2, 1, 0)
    assert jobs.not_jobs == ["notes"]


def test_a_start_reads_one_key_from_two_callers_as_two_jobs_and_from_one_as_one(
    store, tools, fake, clock, job
):
    of_person, of_helper = "20261117-140509-3fa2", "20261117-150000-0001"
    job(store.jobs, of_person, key="k1")
    job(store.jobs, of_helper, key="k1", by="helper")
    job(store.jobs, "20261117-160000-0002", key="k1", by="helper")
    job(store.jobs, "20261117-170000-0003", key="k1")

    jobs = Jobs(store, tools, kinds={"local": fake}, clock=clock, every=None)

    assert [found["id"] for found in jobs.summaries()] == [of_helper, of_person]
    assert jobs.copies == ["20261117-160000-0002", "20261117-170000-0003"]
    assert jobs._keys == {(None, "k1"): of_person, ("helper", "k1"): of_helper}
    for by, held in [(None, of_person), ("helper", of_helper)]:
        assert refusal(jobs.launch, request(key="k1"), by=by)[:2] == (
            409,
            f"the key k1 launched job {held} with other settings",
        )


def test_a_delete_frees_the_key_of_who_gave_it_alone(jobs, store):
    of_person = launched(jobs)
    of_helper = launched(jobs, by="helper")
    status(store, of_helper, STARTED, ENDED)
    jobs.follow()

    jobs.delete(of_helper)

    assert jobs._keys == {(None, request().key): of_person}


def test_a_key_that_names_a_job_the_jobs_do_not_hold_is_free(jobs):
    ended = launched(jobs, key="k-ended")
    status(jobs.store, ended, STARTED, ENDED)
    jobs.follow()
    jobs._keys[("helper", "k1")] = "20261117-140509-0000"
    jobs._keys[(None, "k2")] = "20261117-140509-0001"
    again = Restart.model_validate({"overwrite": True, "key": "k2", "version": "1.2"})

    launch, existing, _ = jobs.launch(request(key="k1"), by="helper")
    restart, repeated, _ = jobs.restart(ended, again, by=None)

    assert (existing, repeated, restart["run"]) == (False, False, 2)
    assert jobs._keys == {("helper", "k1"): launch["id"], (None, "k2"): ended}


def test_a_summary_holds_the_log_s_size_and_the_final_state_s_time(
    store, tools, fake, clock, job
):
    folder = job(store.jobs, "20261117-140509-3fa2")
    (folder / "job.log").write_text("12345", encoding="utf-8")
    jobs = Jobs(store, tools, kinds={"local": fake}, clock=clock, every=None)

    [summary] = jobs.summaries()

    assert (summary["log_size"], summary["ended"], summary["state"]) == (
        5,
        "2026-11-17T14:21:38Z",
        "done",
    )
    assert summary["message"] == "exit status 0; Slurm: COMPLETED"


def test_a_listener_stops_hearing_once_removed(jobs):
    events = []
    remove = jobs.listen(events.append)

    remove()
    remove()
    launched(jobs)

    assert events == []


def test_the_watcher_s_thread_passes_until_it_stops_and_survives_a_failure(
    store, tools, clock, capfd
):
    fake = Fake(store.jobs)
    passes = []
    second = threading.Event()

    def during():
        passes.append(len(passes))
        if len(passes) == 1:
            raise RuntimeError("ps broke")
        second.set()

    fake.during = during
    jobs = Jobs(store, tools, kinds={"local": fake}, clock=clock, every=0.01)
    launched(jobs)

    with jobs.watching():
        assert second.wait(DEADLINE)

    assert "RuntimeError: ps broke" in capfd.readouterr().err
    count = len(passes)
    assert count >= 2


def test_without_an_interval_no_thread_watches(jobs, fake):
    launched(jobs)

    with jobs.watching():
        pass

    assert fake.asked == []


class Delivery(BaseModel):
    folder: Annotated[Path, Output()] = Path("out")
    report: Annotated[Path | None, Output()] = None


class Export(BaseModel):
    out: Annotated[Path, Output(), Field(validation_alias=AliasChoices("out", "o"))] = (
        Path("export")
    )
    log: Annotated[Path, Output()] = Path("/var/log/export")
    delivery: Delivery
    backup: Delivery = Delivery()
    count: Annotated[int, Output()] = 1
    deep: Annotated[Path, Output(), Field(validation_alias=AliasPath("a", "b"))] = Path(
        "deep"
    )
    plain: Path = Path("x")


def test_outputs_are_found_at_any_depth_by_their_first_keys(tmp_path):
    found = outputs(
        describe(Export),
        {"o": "../shared/./x", "delivery": {"report": "~/r.txt"}, "count": "7"},
        tmp_path,
    )

    assert found == {
        "out": str(tmp_path.parent / "shared" / "x"),
        "log": "/var/log/export",
        "delivery.folder": str(tmp_path / "out"),
        "delivery.report": str(tmp_path / "~" / "r.txt"),
        "backup.folder": str(tmp_path / "out"),
        "count": str(tmp_path / "7"),
    }


def log(folder):
    file = folder / "job.log"
    return file.read_text(encoding="utf-8") if file.exists() else ""


def test_a_real_job_is_launched_followed_and_stopped(store, tools):
    here = Here(store.jobs)
    jobs = Jobs(store, tools, kinds={"local": here}, every=None)
    try:
        summary, _, _ = jobs.launch(
            request(words=["wait"], given={"seconds": 600}, key="wait"), by=None
        )
        job_id = summary["id"]
        folder = store.jobs / job_id
        deadline = time.monotonic() + DEADLINE
        while state(jobs, job_id)[0] != "running" or "waited 0 s" not in log(folder):
            assert time.monotonic() < deadline
            jobs.follow()
            time.sleep(0.05)
        _, sent, _ = jobs.stop(job_id, by=None)
        while state(jobs, job_id)[0] == "running":
            assert time.monotonic() < deadline
            jobs.follow()
            time.sleep(0.05)
    finally:
        for process in here._started:
            end(process)

    assert sent is True
    assert state(jobs, job_id) == ("stopped", "stopped on request; exit status 143")
    assert "waited 0 s" in read(folder, "job.log")
    jobs.follow()
    assert here._started == []


@pytest.fixture
def ran(store, tools, tmp_path, monkeypatch):
    """Run a real job of upload at a location of this machine with setup lines.

    It answers the job's summary once it ended, and its folder. The images to
    upload are a.png and b.png; IMGTOOL_TOKEN, which upload reads, is not in the
    server's environment.
    """
    monkeypatch.delenv("IMGTOOL_TOKEN", raising=False)
    images = tmp_path / "images"
    images.mkdir()
    for name in ("a.png", "b.png"):
        (images / name).write_bytes(b"")
    here = Here(store.jobs)
    jobs = Jobs(store, tools, kinds={"local": here}, every=None)

    def run(setup):
        (store.projects / "prepared.json").write_text(
            json.dumps({"locations": {"here": {"kind": "local", "setup": setup}}}),
            encoding="utf-8",
        )
        asked = request(
            project="prepared", words=["upload"], given={"folder": str(images)}
        )
        summary, _, _ = jobs.launch(asked, by=None)
        deadline = time.monotonic() + DEADLINE
        while state(jobs, summary["id"])[0] not in {"done", "stopped", "failed"}:
            assert time.monotonic() < deadline
            jobs.follow()
            time.sleep(0.05)
        [ended] = [found for found in jobs.summaries() if found["id"] == summary["id"]]
        return ended, store.jobs / summary["id"]

    yield run
    for process in here._started:
        end(process)


def test_a_variable_a_setup_line_exports_here_is_seen_by_the_tool(ran):
    summary, folder = ran(["IMGTOOL_TOKEN=t0k3n", "export IMGTOOL_TOKEN"])

    assert (summary["state"], summary["message"]) == ("done", "exit status 0")
    assert read(folder, "job.log") == "a.png: uploaded\nb.png: uploaded\n"
    record = json.loads(read(folder, "job.json"))
    assert record["location"]["setup"] == [
        "IMGTOOL_TOKEN=t0k3n",
        "export IMGTOOL_TOKEN",
    ]


def test_a_setup_line_that_fails_here_fails_the_job_as_not_run(ran):
    summary, folder = ran(["echo 'cuda: no such module' >&2", "false"])

    assert (summary["state"], summary["message"]) == (
        "failed",
        "not run: setup line 2 failed; see the log",
    )
    assert read(folder, "job.log") == "cuda: no such module\n"
    assert not (folder / "job.result.json").exists()


TABBED = {
    "locations": {
        "here": {"kind": "local", "setup": ["\tsource /opt/env.sh", "echo a\tb"]},
        "gpu": {
            "kind": "slurm",
            "partition": "gpu",
            "extra": ["\t--comment=x", "--comment=a\tb"],
        },
    },
}
"""A project whose setup lines and directive lines hold a TAB."""


def test_a_tab_in_a_setup_or_directive_line_is_served_and_written_as_it_is(
    store, tools, monkeypatch
):
    for kind in (Here, Slurm):
        monkeypatch.setattr(kind, "start", lambda *_: Accepted(None))
    kinds = {"local": Here(store.jobs), "slurm": Slurm(store.jobs)}
    jobs = Jobs(store, tools, kinds=kinds, every=None)

    store.save_project("tabbed", TABBED, tools.read)
    found = store.read_projects()
    served = store.served("tabbed")
    here, _, _ = jobs.launch(
        request(project="tabbed", given={"folder": "/data/a"}), by=None
    )
    gpu, _, _ = jobs.launch(
        request(project="tabbed", location="gpu", key="k2", given={"folder": "/b"}),
        by=None,
    )

    assert (list(found.served), found.refused) == (["default", "lab", "tabbed"], {})
    assert found.served["tabbed"] == served
    assert served.locations["here"].setup == ["\tsource /opt/env.sh", "echo a\tb"]
    assert served.locations["gpu"].extra == ["\t--comment=x", "--comment=a\tb"]
    script_here = read(store.jobs / here["id"], "job.sh").splitlines()
    script_gpu = read(store.jobs / gpu["id"], "job.sh").splitlines()
    assert "command eval '\tsource /opt/env.sh'" in script_here
    assert "command eval 'echo a\tb'" in script_here
    assert script_gpu[1:4] == [
        "#SBATCH --partition=gpu",
        "#SBATCH \t--comment=x",
        "#SBATCH --comment=a\tb",
    ]


def test_settings_match_refuses_links_pipes_and_bad_json_without_blocking(
    jobs, store, tmp_path
):
    summary, _, _ = jobs.launch(request(key="k1"), by=None)
    job = jobs._jobs[summary["id"]]
    settings = store.jobs / summary["id"] / "job.settings.json"
    copied = tmp_path / "copied.json"
    copied.write_bytes(settings.read_bytes())

    settings.unlink()
    settings.symlink_to(copied)
    assert not jobs._holds(job, request().given)

    settings.unlink()
    os.mkfifo(settings)
    found = []
    reader = threading.Thread(
        target=lambda: found.append(jobs._holds(job, request().given)), daemon=True
    )
    reader.start()
    reader.join(2.0)
    assert not reader.is_alive()
    assert found == [False]

    settings.unlink()
    settings.write_text('{"n": 1e400}', encoding="utf-8")
    assert not jobs._holds(job, {"n": 1})
    settings.write_text('{"s": "\\ud800"}', encoding="utf-8")
    assert not jobs._holds(job, {"s": "x"})


def test_a_failing_listener_does_not_block_other_listeners_locks_or_halt(jobs, store):
    seen = []

    def broken(event):
        raise RuntimeError("Event loop is closed")

    jobs.listen(broken)
    jobs.listen(seen.append)

    summary, _, _ = jobs.launch(request(key="k1"), by=None)
    job = jobs._jobs[summary["id"]]
    assert job.lock.acquire(blocking=False)
    job.lock.release()
    assert any(event is not None and event.kind == "job" for event in seen)

    jobs.halt()
    assert seen[-1] is None


def test_make_releases_job_lock_if_publishing_raises_base_exception(jobs, monkeypatch):
    def interrupted(*_arguments, **_keywords):
        raise KeyboardInterrupt

    monkeypatch.setattr(jobs, "_show", interrupted)

    with pytest.raises(KeyboardInterrupt):
        jobs.launch(request(key="k1"), by=None)

    [job] = jobs._jobs.values()
    assert job.lock.acquire(blocking=False)
    job.lock.release()
    assert jobs._keys[(None, "k1")] == job.record.id


def test_log_flushes_trailing_incomplete_utf8_only_after_the_job_has_ended(jobs, store):
    summary, _, _ = jobs.launch(request(key="k1"), by=None)
    job_id = summary["id"]
    folder = store.jobs / job_id
    (folder / "job.log").write_bytes(b"hi\xc3")

    while_running = jobs.log(job_id, 0)
    assert (while_running["text"], while_running["offset"], while_running["size"]) == (
        "hi",
        2,
        3,
    )

    (folder / "job.status").write_text(
        "started 1 2026-11-17T14:07:51Z node12 30211\nended 1 2026-11-17T14:21:38Z 0\n",
        encoding="utf-8",
    )
    jobs.follow()
    after_end = jobs.log(job_id, 0)
    assert (after_end["text"], after_end["offset"], after_end["size"]) == (
        "hi\ufffd",
        3,
        3,
    )


def test_conclude_disk_write_never_exposes_running_with_ended_timestamp(
    jobs, store, monkeypatch
):
    summary, _, _ = jobs.launch(request(key="k1"), by=None)
    job_id = summary["id"]
    folder = store.jobs / job_id
    (folder / "job.status").write_text(
        "started 1 2026-11-17T14:07:51Z node12 30211\n", encoding="utf-8"
    )
    jobs.follow()
    assert jobs.job(job_id)["job"]["state"] == "running"

    observed = []
    real_write = store.write_record

    def spy_write(rec):
        if rec.state is not None:
            [listed] = jobs.summaries()
            page = jobs.job(job_id)
            observed.append((listed["state"], listed["ended"]))
            observed.append((page["job"]["state"], page["job"]["ended"]))
        return real_write(rec)

    monkeypatch.setattr(store, "write_record", spy_write)
    (folder / "job.status").write_text(
        "started 1 2026-11-17T14:07:51Z node12 30211\nended 1 2026-11-17T14:21:38Z 0\n",
        encoding="utf-8",
    )
    jobs.follow()

    assert observed
    assert all(
        state == "done" and ended == "2026-11-17T14:21:38Z" for state, ended in observed
    )


def test_job_page_never_exposes_mismatched_record_and_summary(jobs, store, monkeypatch):
    summary, _, _ = jobs.launch(request(key="k1"), by=None)
    job_id = summary["id"]
    folder = store.jobs / job_id
    (folder / "job.status").write_text(
        "started 1 2026-11-17T14:07:51Z node12 30211\nended 1 2026-11-17T14:21:38Z 0\n",
        encoding="utf-8",
    )
    jobs.follow()
    assert jobs.job(job_id)["job"]["state"] == "done"

    in_read = threading.Event()
    resume_read = threading.Event()
    real_read = jobs_module.read
    read_once = []

    def slow_read(target, run):
        if not read_once:
            read_once.append(run)
            in_read.set()
            assert resume_read.wait(DEADLINE)
        return real_read(target, run)

    monkeypatch.setattr(jobs_module, "read", slow_read)
    reader, outcome = in_thread(jobs.job, job_id)
    assert in_read.wait(DEADLINE)
    again = Restart.model_validate({"overwrite": True, "key": "k2", "version": "1.2"})
    jobs.restart(job_id, again, by=None)
    resume_read.set()
    reader.join(DEADLINE)
    page = told(outcome)
    assert page["record"].run == page["job"]["run"]
    assert (page["record"].state is None) == (page["job"]["ended"] is None)


def test_renew_never_exposes_next_run_with_stale_final_state(jobs, store, monkeypatch):
    summary, _, _ = jobs.launch(request(key="k1"), by=None)
    job_id = summary["id"]
    folder = store.jobs / job_id
    (folder / "job.status").write_text(
        "started 1 2026-11-17T14:07:51Z node12 30211\nended 1 2026-11-17T14:21:38Z 0\n",
        encoding="utf-8",
    )
    jobs.follow()
    assert jobs.job(job_id)["job"]["state"] == "done"

    in_log_size = threading.Event()
    in_renew = threading.Event()
    resume_log_size = threading.Event()
    resume_renew = threading.Event()
    real_log_size = jobs_module._log_size
    real_renew = jobs_module._renew
    paused_log = []

    def slow_log_size(target):
        if not paused_log:
            paused_log.append(target)
            in_log_size.set()
            assert resume_log_size.wait(DEADLINE)
        return real_log_size(target)

    def split_renew(job, renewed, now, *written):
        job.record = renewed
        in_renew.set()
        assert resume_renew.wait(DEADLINE)
        real_renew(job, renewed, now, *written)

    monkeypatch.setattr(jobs_module, "_log_size", slow_log_size)
    monkeypatch.setattr(jobs_module, "_renew", split_renew)
    sum_thread, sum_out = in_thread(jobs.summaries)
    assert in_log_size.wait(DEADLINE)
    again = Restart.model_validate({"overwrite": True, "key": "k2", "version": "1.2"})
    rst_thread, rst_out = in_thread(jobs.restart, job_id, again, by=None)
    assert in_renew.wait(DEADLINE)
    resume_log_size.set()
    sum_thread.join(DEADLINE)
    resume_renew.set()
    rst_thread.join(DEADLINE)
    told(rst_out)

    [listed] = told(sum_out)
    assert not (
        listed["run"] == 2 and listed["state"] == "done" and listed["ended"] is None
    )


def test_delete_project_refuses_while_launch_is_in_flight_and_blocks_concurrent_launch(
    jobs, store, monkeypatch
):
    (store.projects / "spare.json").write_text(
        json.dumps({"roots": [], "locations": {"here": {"kind": "local"}}}),
        encoding="utf-8",
    )
    both = threading.Barrier(2)
    entered = threading.Event()
    release = threading.Event()
    real_prepare = jobs._prepare

    def slow_prepare(req, *args, **kwargs):
        if req.project == "spare":
            if both.wait(DEADLINE) == 0:
                entered.set()
            assert release.wait(DEADLINE)
        return real_prepare(req, *args, **kwargs)

    monkeypatch.setattr(jobs, "_prepare", slow_prepare)
    t1, out1 = in_thread(jobs.launch, request(key="sp1", project="spare"), by=None)
    t2, out2 = in_thread(jobs.launch, request(key="sp2", project="spare"), by=None)
    assert entered.wait(DEADLINE)

    assert refusal(jobs.delete_project, "spare")[:2] == (
        409,
        "project spare has a launch under way; try again once it ends",
    )
    assert (store.projects / "spare.json").exists()

    release.set()
    t1.join(DEADLINE)
    t2.join(DEADLINE)
    assert told(out1).job["project"] == "spare"
    assert told(out2).job["project"] == "spare"
    assert (store.projects / "spare.json").exists()


def test_failed_launch_releases_project_and_concurrent_delete_blocks_new_launch(
    jobs, store, monkeypatch
):
    (store.projects / "vanish.json").write_text(
        json.dumps({"roots": [], "locations": {"here": {"kind": "local"}}}),
        encoding="utf-8",
    )
    # A launch that fails during _prepare must decrement the in-flight counter.
    assert (
        refusal(
            jobs.launch,
            request(key="bad1", project="vanish", location="missing"),
            by=None,
        )[0]
        == 404
    )

    # Pause mid-delete and verify a concurrent launch waits and fails 404.
    deleting = threading.Event()
    finish = threading.Event()
    real_delete = store.delete_project

    def slow_delete(name, count, *, launching=0):
        deleting.set()
        assert finish.wait(DEADLINE)
        return real_delete(name, count, launching=launching)

    monkeypatch.setattr(store, "delete_project", slow_delete)
    dt, dout = in_thread(jobs.delete_project, "vanish")
    assert deleting.wait(DEADLINE)
    lt, lout = in_thread(jobs.launch, request(key="late1", project="vanish"), by=None)
    time.sleep(0.05)
    assert lt.is_alive()
    finish.set()
    dt.join(DEADLINE)
    lt.join(DEADLINE)

    assert told(dout) is None
    assert not (store.projects / "vanish.json").exists()
    assert told(lout) == (404, "no project is named 'vanish'")
    assert jobs.count("vanish") == 0
