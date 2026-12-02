"""A restart: a job that has ended runs again in its folder, as its next run."""

import errno
import json
import os
import subprocess
import threading
import time

import pytest
from conftest import NOTICE, Clock, Fake, programs
from pydantic import RootModel

from typantic.description import describe
from typantic.server import jobs as jobs_module
from typantic.server import store as store_module
from typantic.server.jobs import Event, Jobs, Launch, Restart
from typantic.server.locations import Accepted, Refused
from typantic.server.script import direct, script
from typantic.server.states import UNSTARTED, Listed
from typantic.server.store import RUN_FILES, Store
from typantic.server.tools import Refusal, Tool, Tools

DEADLINE = 30.0
KEY = "c41b6a0e-5d2f-4c8e-9a37-0f1d2e3b4a59"
GIVEN = {"folder": "/data/lab/2026-11-16", "width": 1024}
STARTED = "started 1 2026-11-17T14:07:51Z node12 30211"
UNWRITABLE = "the job's folder cannot be written: Disk quota exceeded"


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
                "locations": {"gpu": {"kind": "slurm", "partition": "gpu"}},
            }
        ),
        encoding="utf-8",
    )
    programs(made, "helper", "other")
    return made


@pytest.fixture
def fake(store):
    return Fake(store.jobs)


@pytest.fixture
def jobs(store, tools, fake):
    return Jobs(store, tools, kinds={"local": fake}, clock=Clock(), every=None)


def fresh(jobs):
    """The jobs a server started anew on the same store reads."""
    return Jobs(jobs.store, jobs.tools, kinds=jobs.kinds, clock=jobs.clock, every=None)


def launch(**fields):
    """The test's launch request, with the fields given."""
    asked = {
        "key": KEY,
        "project": "default",
        "location": "here",
        "app": "imgtool",
        "words": ["resize"],
        "version": "1.2",
        "given": GIVEN,
        "name": "holiday day 16",
        **fields,
    }
    return Launch.model_validate(asked)


def launched(jobs, *, by=None, **fields):
    """A job launched with the test's request, by who is named; its id."""
    summary, _, _ = jobs.launch(launch(**fields), by=by)
    return summary["id"]


def again(**fields):
    """A restart with the key ``k2``, prepared for version 1.2."""
    return Restart.model_validate(
        {"overwrite": True, "key": "k2", "version": "1.2", **fields}
    )


def ended(jobs, job_id, *lines):
    """Write a run's lines into the job's ``job.status``, and follow the jobs."""
    (jobs.store.jobs / job_id / "job.status").write_text(
        "".join(f"{line}\n" for line in lines), encoding="utf-8"
    )
    jobs.follow()


def finished(jobs, job_id):
    """A job that ran to its end, leaving its log and its result."""
    folder = jobs.store.jobs / job_id
    (folder / "job.log").write_text("sail_0001.png: 1024 px wide\n", encoding="utf-8")
    (folder / "job.result.json").write_text('{"images": 1}\n', encoding="utf-8")
    ended(jobs, job_id, STARTED, "ended 1 2026-11-17T14:21:38Z 0")


def stopped_on_request(jobs, job_id):
    jobs.stop(job_id, by=None)
    ended(jobs, job_id, STARTED, "ended 1 2026-11-17T14:21:38Z 143")


def failed(jobs, job_id):
    ended(jobs, job_id, STARTED, "ended 1 2026-11-17T14:21:38Z 1")


def summary_of(jobs, job_id):
    [found] = [summary for summary in jobs.summaries() if summary["id"] == job_id]
    return found


def record_of(jobs, job_id):
    file = jobs.store.jobs / job_id / "job.json"
    return json.loads(file.read_text(encoding="utf-8"))


def text(folder, name):
    return (folder / name).read_text(encoding="utf-8")


def files(folder):
    """Everything under a folder by its path: a file's bytes, None for a folder."""
    return {
        str(path.relative_to(folder)): path.read_bytes() if path.is_file() else None
        for path in sorted(folder.rglob("*"))
    }


def refusal(call, *arguments, **keywords):
    with pytest.raises(Refusal) as refused:
        call(*arguments, **keywords)
    error = refused.value
    return error.status, error.message, error.problems


@pytest.mark.parametrize(
    ("end", "before"),
    [
        pytest.param(finished, ("done", "exit status 0"), id="done"),
        pytest.param(
            stopped_on_request,
            ("stopped", "stopped on request; exit status 143"),
            id="stopped",
        ),
        pytest.param(failed, ("failed", "exit status 1"), id="failed"),
    ],
)
def test_a_job_that_ended_runs_again_in_its_folder(jobs, fake, end, before):
    job_id = launched(jobs)
    folder = jobs.store.jobs / job_id
    end(jobs, job_id)
    ended_as = summary_of(jobs, job_id)
    settings = text(folder, "job.settings.json")
    events = []
    jobs.listen(events.append)
    jobs.clock.advance(3600)

    summary, existing, _ = jobs.restart(job_id, again(), by=None)

    assert (ended_as["state"], ended_as["message"]) == before
    assert existing is False
    assert summary == {
        **ended_as,
        "run": 2,
        "state": "queued",
        "message": "starting",
        "launched": "2026-11-17T15:05:09Z",
        "ended": None,
        "log_size": 0,
        "stop_asked": False,
    }
    assert events == [Event("job", summary)]
    assert text(folder, "job.run") == "2\n"
    assert record_of(jobs, job_id) == {
        "format": 1,
        "id": job_id,
        "run": 2,
        "key": "k2",
        "by": None,
        "name": "holiday day 16",
        "project": "default",
        "app": "imgtool",
        "words": ["resize"],
        "version": "1.2",
        "marks": [],
        "location": {"name": "here", "kind": "local", "setup": []},
        "outputs": {"out": str(folder / "resized")},
        "launched": "2026-11-17T15:05:09Z",
        "scheduler_id": None,
        "state": None,
    }
    assert not any((folder / name).exists() for name in RUN_FILES)
    assert text(folder, "job.settings.json") == settings
    tools = jobs.tools.read()
    program = next(tool.program for tool in tools if tool.name == "imgtool")
    parts = direct(folder, program, ["resize"])
    assert text(folder, "job.sh") == script(
        folder, 2, parts, unset=["IMGTOOL_WIDTH"], expected="imgtool 1.2"
    )
    assert [(started, record.run) for started, record in fake.started] == [
        (folder, 1),
        (folder, 2),
    ]
    assert jobs._keys == {(None, "k2"): job_id}
    assert jobs._pending == {}


@pytest.mark.parametrize(
    "launcher", ["helper", None], ids=["after helper", "after the person"]
)
def test_a_run_is_who_launched_it_whoever_launched_the_run_before(jobs, launcher):
    job_id = launched(jobs, by=launcher)
    finished(jobs, job_id)
    ended_as = summary_of(jobs, job_id)
    events = []
    jobs.listen(events.append)

    summary, existing, _ = jobs.restart(job_id, again(), by=None)
    repeat = jobs.restart(job_id, again(), by=None)

    assert (ended_as["by"], summary["run"], summary["by"]) == (launcher, 2, None)
    assert existing is False
    assert repeat == (summary, True, [])
    assert summary_of(jobs, job_id) == summary
    assert record_of(jobs, job_id)["by"] is None
    assert [event.data["by"] for event in events] == [None]


def test_a_restart_takes_edited_settings_and_location_changes(store, tools):
    fake = Fake(store.jobs)
    fake.outcome = Accepted("98765")
    jobs = Jobs(store, tools, kinds={"slurm": fake}, clock=Clock(), every=None)
    job_id = launched(jobs, project="lab", location="gpu", location_changes={"cpus": 8})
    folder = store.jobs / job_id
    finished(jobs, job_id)
    fake.outcome = Accepted("98766")
    edited = {"folder": "/data/lab/2026-11-17", "width": 1200, "out": "big"}

    changes = {"time_minutes": 240, "setup": ["module load cuda"]}

    summary, _, _ = jobs.restart(
        job_id, again(given=edited, location_changes=changes), by=None
    )

    record = record_of(jobs, job_id)
    assert record["location"] == {
        "name": "gpu",
        "kind": "slurm",
        "partition": "gpu",
        "cpus": 8,
        "gpus": None,
        "mem": None,
        "time_minutes": 240,
        "extra": [],
        "setup": ["module load cuda"],
    }
    assert record["outputs"] == {"out": str(folder / "big")}
    assert record["scheduler_id"] == summary["scheduler_id"] == "98766"
    assert json.loads(text(folder, "job.settings.json")) == edited
    [_, (_, started)] = fake.started
    assert (started.location["cpus"], started.location["time_minutes"]) == (8, 240)


def test_a_restart_sent_again_answers_the_run_its_key_made(jobs, fake):
    job_id = launched(jobs, by=None)
    finished(jobs, job_id)
    edited = {**GIVEN, "width": 1200}

    first = jobs.restart(job_id, again(given=edited), by=None)
    repeat = jobs.restart(job_id, again(given=edited, location_changes={}), by=None)
    kept = jobs.restart(job_id, again(version="1.3"), by=None)

    assert first[1] is False
    assert repeat == kept == (first[0], True, [])
    assert len(fake.started) == 2
    assert record_of(jobs, job_id)["run"] == 2


def test_a_restart_answers_the_notices_of_the_tool_s_check(jobs, noticing):
    job_id = launched(jobs)
    finished(jobs, job_id)

    first = jobs.restart(job_id, again(), by=None)
    repeat = jobs.restart(job_id, again(), by=None)

    assert (first.existing, first.notices) == (False, [NOTICE])
    assert repeat == (first.job, True, [])


def test_the_key_that_launched_the_job_is_refused_at_its_restart(jobs, fake):
    job_id = launched(jobs, by=None)
    finished(jobs, job_id)
    before = files(jobs.store.root)

    assert refusal(jobs.restart, job_id, again(key=KEY), by=None)[:2] == (
        409,
        f"the key {KEY} launched job {job_id}; give the restart a key of its own",
    )
    assert files(jobs.store.root) == before
    assert len(fake.started) == 1
    assert jobs._pending == {}


@pytest.mark.parametrize(
    "fields",
    [
        pytest.param({"given": {**GIVEN, "width": 2000}}, id="other settings"),
        pytest.param({"given": "nonsense"}, id="settings of no shape"),
        pytest.param({"location_changes": {"time_minutes": 300}}, id="more time"),
        pytest.param({"location_changes": {"kind": "ssh"}}, id="another kind"),
    ],
)
def test_a_restart_s_key_sent_with_another_request_is_refused(store, tools, fields):
    fake = Fake(store.jobs)
    jobs = Jobs(store, tools, kinds={"slurm": fake}, clock=Clock(), every=None)
    job_id = launched(jobs, project="lab", location="gpu")
    finished(jobs, job_id)
    first, _, _ = jobs.restart(
        job_id, again(location_changes={"time_minutes": 240}), by=None
    )
    same = jobs.restart(job_id, again(location_changes={"time_minutes": 240}), by=None)
    before = files(jobs.store.root)

    status, message, _ = refusal(jobs.restart, job_id, again(**fields), by=None)

    assert same == (first, True, [])
    assert (status, message) == (
        409,
        (
            f"the key k2 restarted job {job_id} with other settings; give the "
            "restart a key of its own"
        ),
    )
    assert files(jobs.store.root) == before
    assert len(fake.started) == 2


def test_a_key_that_restarted_a_job_is_refused_at_a_launch(jobs, fake):
    job_id = launched(jobs)
    finished(jobs, job_id)
    jobs.restart(job_id, again(), by=None)

    with pytest.raises(Refusal) as refused:
        launched(jobs, key="k2", by=None)

    assert (refused.value.status, refused.value.message) == (
        409,
        f"the key k2 restarted job {job_id}; give the launch a key of its own",
    )
    assert len(fake.started) == 2


def test_a_restart_the_location_refuses_leaves_the_new_run_failed(jobs, fake):
    job_id = launched(jobs)
    finished(jobs, job_id)
    fake.outcome = Refused("the job could not be started: Resource unavailable")

    summary, existing, _ = jobs.restart(job_id, again(), by=None)

    assert existing is False
    assert (summary["run"], summary["state"], summary["message"]) == (
        2,
        "failed",
        "the job could not be started: Resource unavailable",
    )
    assert record_of(jobs, job_id)["state"]["name"] == "failed"
    assert not (jobs.store.jobs / job_id / "job.log").exists()


def test_a_new_run_s_log_is_read_from_0(jobs):
    job_id = launched(jobs)
    finished(jobs, job_id)
    before = jobs.log(job_id, 0)

    jobs.restart(job_id, again(), by=None)
    (jobs.store.jobs / job_id / "job.log").write_text("new\n", encoding="utf-8")

    assert jobs.log(job_id, before["offset"]) == {
        "run": 2,
        "from": 0,
        "offset": 4,
        "size": 4,
        "text": "new\n",
    }


def test_a_new_run_is_sent_only_its_own_stop_and_kill(jobs, fake):
    job_id = launched(jobs)
    fake.present[job_id] = Listed(30211, "node12", None)
    jobs.follow()
    jobs.stop(job_id, by=None)
    jobs.clock.advance(30)
    jobs.follow()
    del fake.present[job_id]
    ended(jobs, job_id, STARTED, "ended 1 2026-11-17T14:21:38Z 143")
    before = list(fake.signals)

    jobs.restart(job_id, again(), by=None)
    fake.present[job_id] = Listed(30212, "node12", None)
    jobs.follow()
    jobs.clock.advance(30)
    jobs.follow()
    unasked = list(fake.signals)
    jobs.stop(job_id, by=None)
    jobs.clock.advance(30)
    jobs.follow()

    assert before == unasked == [(job_id, "TERM"), (job_id, "KILL")]
    assert fake.signals == [(job_id, "TERM"), (job_id, "KILL")] * 2


@pytest.mark.parametrize(
    ("fields", "refused"),
    [
        pytest.param(
            {"version": "1.3"},
            (409, "imgtool is 1.2 now; the form was prepared for 1.3", None),
            id="another version",
        ),
        pytest.param(
            {"given": {"folder": "/data", "width": 50}},
            (422, "the tool refuses these settings", [["width"]]),
            id="problems",
        ),
        pytest.param(
            {"location_changes": {"kind": "ssh"}},
            (400, "location here: kind is not changed for one job", None),
            id="a kind changed",
        ),
        pytest.param(
            {"location_changes": {"host": "gpu1"}},
            (400, "location here: host: Extra inputs are not permitted", None),
            id="changes that do not fit",
        ),
    ],
)
def test_a_refused_restart_leaves_every_file_as_it_was(jobs, fake, fields, refused):
    job_id = launched(jobs)
    finished(jobs, job_id)
    before = files(jobs.store.root)

    status, message, problems = refusal(jobs.restart, job_id, again(**fields), by=None)

    paths = None if problems is None else [problem["path"] for problem in problems]
    assert (status, message, paths) == refused
    assert files(jobs.store.root) == before
    assert len(fake.started) == 1
    assert summary_of(jobs, job_id)["run"] == 1
    assert jobs._keys == {(None, KEY): job_id}
    assert jobs._pending == {}


@pytest.mark.parametrize(
    ("token", "status", "message"),
    [
        (
            "t0k3n",
            400,
            (
                "token: a secret does not pass through the server; the job reads "
                "it from IMGTOOL_TOKEN where it runs"
            ),
        ),
        (None, 422, "the tool refuses these settings"),
    ],
    ids=["given", "null"],
)
def test_a_required_secret_given_or_null_at_a_restart_refuses_it(
    jobs, job, token, status, message
):
    job(
        jobs.store.jobs,
        "20261117-140509-3fa2",
        project="default",
        words=["upload"],
        location={"name": "here", "kind": "local"},
    )
    found = fresh(jobs)
    before = files(jobs.store.root)

    refused, said, _ = refusal(
        found.restart,
        "20261117-140509-3fa2",
        again(given={"folder": "/data", "token": token}),
        by=None,
    )

    assert (refused, said) == (status, message)
    assert files(jobs.store.root) == before


def test_a_job_that_has_not_ended_does_not_run_again(jobs, fake):
    queued = launched(jobs)
    running = launched(jobs, key="k-running")
    fake.present[running] = Listed(30211, "node12", None)
    ended(jobs, running, STARTED)
    before = files(jobs.store.root)

    assert refusal(jobs.restart, queued, again(), by=None)[:2] == (
        409,
        f"job {queued} is queued; only a job that has ended runs again",
    )
    assert refusal(jobs.restart, running, again(), by=None)[:2] == (
        409,
        f"job {running} is running; only a job that has ended runs again",
    )
    assert files(jobs.store.root) == before
    assert jobs._pending == {}


def test_a_restart_with_another_job_s_key_is_refused(jobs):
    first = launched(jobs, by=None)
    second = launched(jobs, key="k-second", by=None)
    finished(jobs, first)
    before = files(jobs.store.root)

    assert refusal(jobs.restart, first, again(key="k-second"), by=None)[:2] == (
        409,
        f"the key k-second belongs to job {second}",
    )
    assert files(jobs.store.root) == before


def test_a_key_holds_for_the_job_s_current_run(jobs, fake):
    job_id = launched(jobs, by=None)
    finished(jobs, job_id)
    jobs.restart(job_id, again(), by=None)

    new = launched(jobs, by=None)

    assert new != job_id
    assert jobs._keys == {(None, "k2"): job_id, (None, KEY): new}
    assert len(fake.started) == 3


def test_a_launch_s_key_given_by_another_caller_runs_the_job_again(jobs, fake):
    job_id = launched(jobs, by="helper")
    finished(jobs, job_id)

    summary, existing, _ = jobs.restart(job_id, again(key=KEY), by=None)
    new = launched(jobs, by="helper")

    assert (summary["run"], summary["by"], existing) == (2, None, False)
    assert (record_of(jobs, job_id)["key"], record_of(jobs, job_id)["by"]) == (
        KEY,
        None,
    )
    assert new != job_id
    assert jobs._keys == {(None, KEY): job_id, ("helper", KEY): new}
    assert len(fake.started) == 3


def test_a_restart_s_key_given_by_another_caller_launches_a_job(jobs, fake):
    job_id = launched(jobs)
    finished(jobs, job_id)
    jobs.restart(job_id, again(), by=None)

    new = launched(jobs, key="k2", by="helper")

    assert new != job_id
    assert jobs._keys == {(None, "k2"): job_id, ("helper", "k2"): new}
    assert len(fake.started) == 3


def test_another_job_s_key_given_by_another_caller_runs_the_job_again(jobs):
    first = launched(jobs)
    second = launched(jobs, key="k-second", by="helper")
    finished(jobs, first)

    summary, existing, _ = jobs.restart(first, again(key="k-second"), by=None)

    assert (summary["id"], summary["run"], existing) == (first, 2, False)
    assert jobs._keys == {
        (None, "k-second"): first,
        ("helper", "k-second"): second,
    }


def test_a_key_another_caller_gave_is_not_answered_with_its_run(jobs, fake):
    job_id = launched(jobs, key="k2", by="helper")

    assert refusal(jobs.restart, job_id, again(), by=None)[:2] == (
        409,
        f"job {job_id} is queued; only a job that has ended runs again",
    )
    assert jobs._keys == {("helper", "k2"): job_id}
    assert jobs._pending == {}
    assert len(fake.started) == 1


def test_a_refused_restart_frees_its_key_where_another_caller_s_run_holds_it(jobs):
    job_id = launched(jobs, key="k2", by="helper")
    finished(jobs, job_id)
    before = files(jobs.store.root)

    refused = refusal(jobs.restart, job_id, again(version="1.3"), by=None)

    assert refused[:2] == (409, "imgtool is 1.2 now; the form was prepared for 1.3")
    assert files(jobs.store.root) == before
    assert jobs._keys == {("helper", "k2"): job_id}
    assert jobs._pending == {}


def interleaved(jobs, monkeypatch, wanted, between):
    """Run ``between`` once, right after ``_claim`` of ``wanted`` finds a job."""
    real = jobs._claim
    done = []

    def claim(key, *limits):
        held = real(key, *limits)
        if key == wanted and held is not None and not done:
            done.append(True)
            between()
        return held

    monkeypatch.setattr(jobs, "_claim", claim)


def run_two_ended(jobs, job_id):
    ended(
        jobs,
        job_id,
        "started 2 2026-11-17T14:30:00Z node12 30212",
        "ended 2 2026-11-17T14:40:00Z 0",
    )


def test_a_launch_sent_again_whose_key_a_run_again_freed_meanwhile_launches_anew(
    jobs, fake, monkeypatch
):
    job_id = launched(jobs, by="helper")
    finished(jobs, job_id)
    interleaved(
        jobs,
        monkeypatch,
        ("helper", KEY),
        lambda: jobs.restart(job_id, again(key="k3"), by=None),
    )

    new = launched(jobs, by="helper")

    assert new != job_id
    assert (record_of(jobs, job_id)["run"], record_of(jobs, job_id)["by"]) == (2, None)
    assert jobs._keys == {(None, "k3"): job_id, ("helper", KEY): new}
    assert len(fake.started) == 3


def test_a_restart_sent_again_whose_key_a_run_again_freed_meanwhile_is_judged_anew(
    jobs, fake, monkeypatch
):
    job_id = launched(jobs)
    finished(jobs, job_id)
    jobs.restart(job_id, again(), by=None)
    run_two_ended(jobs, job_id)
    interleaved(
        jobs,
        monkeypatch,
        (None, "k2"),
        lambda: jobs.restart(job_id, again(key="k3"), by=None),
    )

    refused = refusal(jobs.restart, job_id, again(), by=None)

    assert refused[:2] == (
        409,
        f"job {job_id} is queued; only a job that has ended runs again",
    )
    assert summary_of(jobs, job_id)["run"] == 3
    assert jobs._keys == {(None, "k3"): job_id}
    assert jobs._pending == {}


def test_a_run_again_waits_while_a_restart_sent_again_is_answered(jobs, monkeypatch):
    job_id = launched(jobs)
    finished(jobs, job_id)
    _first, _, _ = jobs.restart(job_id, again(), by=None)
    run_two_ended(jobs, job_id)
    real = jobs._repeated
    racing = []

    def repeated(job, request):
        thread = threading.Thread(
            target=lambda: racing.append(
                jobs.restart(job_id, again(key="k3"), by=None).job["run"]
            )
        )
        thread.start()
        thread.join(timeout=0.5)
        racing.append(thread)
        return real(job, request)

    monkeypatch.setattr(jobs, "_repeated", repeated)

    summary, existing, _ = jobs.restart(job_id, again(), by=None)
    [thread] = racing
    waited = thread.is_alive()
    thread.join(timeout=DEADLINE)

    assert (summary["run"], summary["state"], existing) == (2, "done", True)
    assert waited is True
    assert racing == [thread, 3]
    assert summary_of(jobs, job_id)["run"] == 3


def test_a_run_again_waits_while_a_launch_sent_again_is_answered(jobs, monkeypatch):
    job_id = launched(jobs, by="helper")
    finished(jobs, job_id)
    real = jobs._same
    racing = []
    waiting = []

    def same(job, request):
        thread = threading.Thread(
            target=lambda: racing.append(
                jobs.restart(job_id, again(key="k3"), by=None).job["run"]
            )
        )
        thread.start()
        thread.join(timeout=0.5)
        racing.append(thread)
        waiting.append(thread.is_alive())
        return real(job, request)

    monkeypatch.setattr(jobs, "_same", same)

    summary, existing, _ = jobs.launch(launch(), by="helper")
    [thread] = [held for held in racing if isinstance(held, threading.Thread)]
    thread.join(timeout=DEADLINE)

    assert (summary["run"], summary["by"], existing) == (1, "helper", True)
    assert waiting == [True]
    assert racing == [thread, 2]
    assert summary_of(jobs, job_id)["run"] == 2


def test_no_job_and_a_job_being_deleted_are_refused(jobs):
    job_id = launched(jobs)
    finished(jobs, job_id)
    jobs._jobs[job_id].deleting = True

    assert refusal(jobs.restart, "20261117-140509-3fb0", again(), by=None)[:2] == (
        404,
        "no job is named '20261117-140509-3fb0'",
    )
    assert refusal(jobs.restart, job_id, again(), by=None)[:2] == (
        409,
        f"job {job_id} is being deleted",
    )
    assert jobs._pending == {}


def test_a_project_that_is_gone_refuses_the_restart(jobs):
    file = jobs.store.projects / "other.json"
    file.write_text('{"locations": {"here": {"kind": "local"}}}', encoding="utf-8")
    job_id = launched(jobs, project="other")
    finished(jobs, job_id)
    file.unlink()

    assert refusal(jobs.restart, job_id, again(), by=None)[:2] == (
        404,
        "no project is named 'other'",
    )


def test_settings_that_hold_no_json_refuse_restart(jobs):
    job_id = launched(jobs)
    finished(jobs, job_id)
    (jobs.store.jobs / job_id / "job.settings.json").write_text("{", encoding="utf-8")

    status, message, problems = refusal(jobs.restart, job_id, again(), by=None)

    assert (status, message, problems) == (
        409,
        f"job {job_id}'s saved settings cannot be read",
        None,
    )


def failing_write(monkeypatch, name):
    """The store's ``write_whole`` refusing one file, as a full disk does."""
    real = store_module.write_whole

    def write_whole(text, file):
        if file.name == name:
            raise OSError(errno.EDQUOT, os.strerror(errno.EDQUOT))
        real(text, file)

    monkeypatch.setattr(store_module, "write_whole", write_whole)


@pytest.mark.parametrize(("name", "run"), [("job.run", "1\n"), ("job.json", "2\n")])
def test_a_write_that_fails_before_the_new_record_leaves_the_job_as_it_was(
    jobs, monkeypatch, name, run
):
    job_id = launched(jobs)
    finished(jobs, job_id)
    folder = jobs.store.jobs / job_id
    ended_as = summary_of(jobs, job_id)
    record = record_of(jobs, job_id)
    failing_write(monkeypatch, name)

    assert refusal(jobs.restart, job_id, again(), by=None) == (500, UNWRITABLE, None)

    assert text(folder, "job.run") == run
    assert record_of(jobs, job_id) == record
    assert summary_of(jobs, job_id) == ended_as
    assert (folder / "job.log").exists()
    assert jobs._keys == {(None, KEY): job_id}
    assert jobs._pending == {}


def test_a_write_that_fails_after_the_new_record_fails_the_new_run(
    jobs, fake, monkeypatch
):
    job_id = launched(jobs)
    finished(jobs, job_id)
    failing_write(monkeypatch, "job.sh")

    assert refusal(jobs.restart, job_id, again(), by=None) == (500, UNWRITABLE, None)

    record = record_of(jobs, job_id)
    assert (record["run"], record["key"], record["state"]["message"]) == (
        2,
        "k2",
        UNWRITABLE,
    )
    summary = summary_of(jobs, job_id)
    assert (summary["run"], summary["state"], summary["message"]) == (
        2,
        "failed",
        UNWRITABLE,
    )
    assert len(fake.started) == 1
    assert jobs._keys == {(None, "k2"): job_id}


def test_a_new_run_whose_failure_cannot_be_written_shows_it_and_writes_it_later(
    jobs, monkeypatch
):
    job_id = launched(jobs)
    finished(jobs, job_id)
    real = Store.write_record

    def write_record(self, record):
        if record.state is not None:
            raise OSError(errno.EROFS, os.strerror(errno.EROFS))
        real(self, record)

    with monkeypatch.context() as patched:
        failing_write(patched, "job.sh")
        patched.setattr(Store, "write_record", write_record)
        assert refusal(jobs.restart, job_id, again(), by=None)[:2] == (500, UNWRITABLE)
        jobs.follow()
        unwritten = record_of(jobs, job_id)["state"]
    shown = summary_of(jobs, job_id)
    jobs.follow()

    assert (shown["run"], shown["state"], shown["message"]) == (2, "failed", UNWRITABLE)
    assert unwritten is None
    assert record_of(jobs, job_id)["state"]["message"] == UNWRITABLE
    assert not (jobs.store.jobs / job_id / "job.stop").exists()
    assert jobs._keys == {(None, "k2"): job_id}


class Stopped(BaseException):
    """The server stopping where a test says, as a KILL would stop it."""


def stopped_after(jobs, monkeypatch, owner, name, when=lambda *_: True):
    """A finished job restarted while the server stops right after a call; its id.

    The call does its work first; the server stops where ``when`` holds for the
    call's arguments.
    """
    job_id = launched(jobs)
    finished(jobs, job_id)
    real = getattr(owner, name)

    def call(*arguments):
        real(*arguments)
        if when(*arguments):
            raise Stopped

    with monkeypatch.context() as patched:
        patched.setattr(owner, name, call)
        with pytest.raises(Stopped):
            jobs.restart(job_id, again(), by=None)
    return job_id


def test_a_server_stopped_after_job_run_finds_the_job_ended_and_restarts_it(
    jobs, fake, monkeypatch
):
    job_id = stopped_after(jobs, monkeypatch, Store, "write_run")
    held = text(jobs.store.jobs / job_id, "job.run")

    found = fresh(jobs)
    found.follow()
    ended_as = summary_of(found, job_id)
    summary, _, _ = found.restart(job_id, again(), by=None)

    assert held == "2\n"
    assert (ended_as["run"], ended_as["state"]) == (1, "done")
    assert summary["run"] == record_of(found, job_id)["run"] == 2
    assert [record.run for _, record in fake.started] == [1, 2]


@pytest.mark.parametrize(
    ("name", "when"),
    [
        pytest.param(
            "write_record", lambda _store, record: record.run == 2, id="job.json"
        ),
        pytest.param("write_inputs", lambda *_: True, id="the settings and script"),
    ],
)
def test_a_server_stopped_before_the_start_finds_the_new_run_not_started(
    jobs, fake, monkeypatch, name, when
):
    job_id = stopped_after(jobs, monkeypatch, Store, name, when)

    found = fresh(jobs)
    found.follow()

    summary = summary_of(found, job_id)
    assert (summary["run"], summary["state"], summary["message"]) == (
        2,
        "failed",
        UNSTARTED,
    )
    assert (jobs.store.jobs / job_id / "job.stop").exists()
    assert len(fake.started) == 1


def test_a_server_stopped_after_the_start_follows_the_new_run(jobs, fake, monkeypatch):
    job_id = stopped_after(jobs, monkeypatch, fake, "start")
    fake.present[job_id] = Listed(30212, "node12", None)

    found = fresh(jobs)
    found.follow()
    starting = summary_of(found, job_id)
    ended(found, job_id, "started 2 2026-11-17T14:07:51Z node12 30212")

    assert (starting["run"], starting["state"], starting["message"]) == (
        2,
        "queued",
        "starting",
    )
    assert summary_of(found, job_id)["state"] == "running"
    assert len(fake.started) == 2


def test_an_earlier_run_s_script_started_late_runs_nothing(jobs, tmp_path):
    job_id = launched(jobs)
    folder = jobs.store.jobs / job_id
    late = tmp_path / "late.sh"
    late.write_bytes((folder / "job.sh").read_bytes())
    finished(jobs, job_id)
    jobs.restart(job_id, again(), by=None)
    before = files(folder)

    done = subprocess.run(  # noqa: S603 - the job's script, as a server runs it
        ["/bin/sh", str(late)],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=DEADLINE,
        check=False,
    )

    assert (done.returncode, done.stdout, done.stderr) == (98, b"", b"")
    assert files(folder) == before


def test_root_model_restarts_on_json_null_and_refuses_unreadable_settings(
    tmp_path, monkeypatch
):
    class OptionalNote(RootModel[str | None]):
        pass

    made = Store(tmp_path / "store")
    made.projects.mkdir(parents=True)
    made.jobs.mkdir()
    made.write_default()
    tool = Tool(
        "notetool",
        "notetool",
        "/venv/bin/notetool",
        "1.0",
        None,
        (
            {
                "words": ["say"],
                "help": "",
                "marks": [],
                "description": describe(OptionalNote),
            },
        ),
    )

    class _Tools(Tools):
        def read(self):
            return [tool]

    fake = Fake(made.jobs)
    jobs = Jobs(made, _Tools(), kinds={"local": fake}, clock=Clock(), every=None)
    monkeypatch.setattr(
        jobs_module, "check", lambda *_a, **_k: {"ok": True, "notices": []}
    )
    asked = Launch.model_validate(
        {
            "key": "k1",
            "project": "default",
            "location": "here",
            "app": "notetool",
            "words": ["say"],
            "version": "1.0",
            "given": None,
        }
    )
    summary, _, _ = jobs.launch(asked, by=None)
    job_id = summary["id"]
    finished(jobs, job_id)

    restarted, _, _ = jobs.restart(
        job_id,
        Restart.model_validate({"overwrite": True, "key": "k2", "version": "1.0"}),
        by=None,
    )
    assert restarted["run"] == 2
    ended(
        jobs,
        job_id,
        "started 2 2026-11-17T14:22:00Z node12 30212",
        "ended 2 2026-11-17T14:22:01Z 0",
    )

    settings = made.jobs / job_id / "job.settings.json"
    settings.write_text("{", encoding="utf-8")
    status, message, _ = refusal(
        jobs.restart,
        job_id,
        Restart.model_validate({"overwrite": True, "key": "k3", "version": "1.0"}),
        by=None,
    )
    assert status == 409
    assert "saved settings cannot be read" in message
    assert settings.read_text(encoding="utf-8") == "{"

    settings.unlink()
    status, _, _ = refusal(
        jobs.restart,
        job_id,
        Restart.model_validate({"overwrite": True, "key": "k4", "version": "1.0"}),
        by=None,
    )
    assert status == 409

    other = tmp_path / "null.json"
    other.write_text("null\n", encoding="utf-8")
    settings.symlink_to(other)
    status, _, _ = refusal(
        jobs.restart,
        job_id,
        Restart.model_validate({"overwrite": True, "key": "k5", "version": "1.0"}),
        by=None,
    )
    assert status == 409
