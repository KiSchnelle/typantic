"""The rules of an AI program: what a caller with a name launches, runs again, stops."""

import json
import time
from datetime import date

import pytest
from conftest import Clock, Fake, programs

from typantic.server import ai
from typantic.server import jobs as jobs_module
from typantic.server.jobs import Jobs, Launch, Restart
from typantic.server.states import Listed
from typantic.server.store import Store
from typantic.server.tools import Refusal, Tools

KEY = "k1"
GIVEN = {"folder": "/data/holiday", "width": 1024}
STARTED = "started 1 2026-11-17T14:07:51Z node12 30211"
ENDED = "ended 1 2026-11-17T14:21:38Z 0"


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
    """A store with the default project, the project holiday, helper and other."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    made = Store(tmp_path / "store")
    made.projects.mkdir(parents=True)
    made.jobs.mkdir()
    made.write_default()
    (made.projects / "holiday.json").write_text(
        json.dumps(
            {
                "roots": ["/data/holiday"],
                "locations": {
                    "here": {"kind": "local"},
                    "gpu": {"kind": "slurm", "partition": "gpu"},
                },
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
    return Jobs(
        store, tools, kinds={"local": fake, "slurm": fake}, clock=Clock(), every=None
    )


def request(**fields):
    return Launch.model_validate(
        {
            "key": KEY,
            "project": "holiday",
            "location": "here",
            "app": "imgtool",
            "words": ["resize"],
            "version": "1.2",
            "given": GIVEN,
            **fields,
        }
    )


def launched(jobs, *, by, **fields):
    summary, _, _ = jobs.launch(request(**fields), by=by)
    return summary["id"]


def again(**fields):
    return Restart.model_validate(
        {"overwrite": True, "key": "k2", "version": "1.2", **fields}
    )


def refusal(call, *arguments, **keywords):
    with pytest.raises(Refusal) as refused:
        call(*arguments, **keywords)
    return refused.value.status, refused.value.message


def files(folder):
    """Everything under a folder by its path: a file's bytes, None for a folder."""
    return {
        str(path.relative_to(folder)): path.read_bytes() if path.is_file() else None
        for path in sorted(folder.rglob("*"))
    }


def ended(jobs, job_id):
    (jobs.store.jobs / job_id / "job.status").write_text(
        f"{STARTED}\n{ENDED}\n", encoding="utf-8"
    )
    jobs.follow()


def unknown(name):
    return (
        403,
        (
            f"{name} is not an AI program this server knows: it was removed or never "
            "added. Tell the person."
        ),
    )


@pytest.fixture
def unasked(monkeypatch):
    """The tool's checks a launch asks, by the words of their command."""
    asked = []
    real = jobs_module.check

    def check(program, words, given):
        asked.append(words)
        return real(program, words, given)

    monkeypatch.setattr(jobs_module, "check", check)
    return asked


@pytest.mark.parametrize("name", ["nobody", "a b", "", "x" * 65, "helper\n"])
def test_a_name_that_ai_json_does_not_hold_launches_runs_again_and_stops_nothing(
    jobs, store, name, unasked
):
    job_id = launched(jobs, by="helper")
    before = files(store.root)

    refused = [
        refusal(jobs.launch, request(key="k-new"), by=name),
        refusal(jobs.restart, job_id, again(), by=name),
        refusal(jobs.stop, job_id, by=name),
        refusal(jobs.stop, "20261117-000000-0000", by=name),
    ]

    assert refused == [unknown(name)] * 4
    assert files(store.root) == before
    assert jobs._pending == {}
    assert list(jobs._keys) == [("helper", KEY)]
    assert unasked == [["resize"]]


def test_a_removed_program_is_unknown_at_once_and_its_jobs_stay(jobs, store, fake):
    job_id = launched(jobs, by="helper")
    fake.present[job_id] = Listed(30211, "node12", None)
    jobs.follow()

    ai.remove(store, "helper")
    stop = refusal(jobs.stop, job_id, by="helper")
    launch = refusal(jobs.launch, request(), by="helper")
    ai.add(
        store,
        "helper",
        per_minute=6,
        at_once=4,
        today=date(2026, 11, 22),
        tag="3f9c2a7d1e5b8046",
    )
    summary, sent, _ = jobs.stop(job_id, by="helper")

    assert stop == launch == unknown("helper")
    assert (summary["by"], sent) == ("helper", True)


@pytest.mark.parametrize("text", ["{", '{"format": 2, "programs": {}}'])
def test_an_ai_json_that_cannot_be_read_holds_every_name_unknown(jobs, store, text):
    job_id = launched(jobs, by="helper")
    (store.root / "ai.json").write_text(text, encoding="utf-8")

    assert refusal(jobs.launch, request(), by="helper") == unknown("helper")
    assert refusal(jobs.stop, job_id, by="other") == unknown("other")
    assert jobs.stop(job_id, by=None)[0]["stop_asked"] is True


def test_an_ai_program_changes_only_the_resources_of_a_batch_location(
    jobs, store, fake, unasked
):
    before = files(store.root)

    refused = [
        refusal(
            jobs.launch,
            request(location="gpu", location_changes={"setup": ["echo hi"]}),
            by="helper",
        ),
        refusal(
            jobs.launch,
            request(location="here", location_changes={"setup": []}),
            by="helper",
        ),
    ]
    unchanged = files(store.root)
    summary, _, _ = jobs.launch(
        request(location="gpu", location_changes={"time_minutes": 240}), by="helper"
    )
    person, _, _ = jobs.launch(
        request(key="k-person", location="gpu", location_changes={"setup": ["cd"]}),
        by=None,
    )

    only = (
        "an AI program changes only partition, cpus, gpus, mem and time_minutes, of a "
        "slurm or pbs location, for one job; a location's command lines are the "
        "person's"
    )
    assert refused == [(403, f"location gpu: {only}"), (403, f"location here: {only}")]
    assert unchanged == before
    assert unasked == [["resize"], ["resize"]]
    assert (summary["by"], person["by"]) == ("helper", None)
    assert jobs._pending == {}


def test_a_destructive_command_is_refused_to_an_ai_program_before_the_tool_is_asked(
    jobs, store, tmp_path, unasked
):
    folder = tmp_path / "old"
    folder.mkdir()
    cleared = {"words": ["clear", "out"], "app": "formtool", "version": "0.1"}
    before = files(store.root)

    refused = refusal(
        jobs.launch, request(**cleared, given={"folder": str(folder)}), by="helper"
    )
    unchanged = files(store.root)
    summary, _, _ = jobs.launch(
        request(**cleared, given={"folder": str(folder)}), by=None
    )

    assert refused == (
        403,
        (
            "formtool clear out is marked destructive; AI programs may not run "
            "destructive commands in project holiday until a person allows it in the "
            "project's settings"
        ),
    )
    assert unchanged == before
    assert unasked == [["clear", "out"]]
    assert (summary["by"], summary["marks"]) == (None, ["destructive"])


def test_a_project_s_switch_allows_an_ai_program_its_destructive_commands(
    jobs, store, tmp_path, unasked
):
    folder = tmp_path / "old"
    folder.mkdir()
    holiday = store.projects / "holiday.json"
    saved = json.loads(holiday.read_text(encoding="utf-8"))

    def cleared(key, project="holiday"):
        return request(
            key=key,
            project=project,
            app="formtool",
            words=["clear", "out"],
            version="0.1",
            given={"folder": str(folder)},
        )

    holiday.write_text(json.dumps({**saved, "ai_destructive": True}), "utf-8")
    allowed, _, _ = jobs.launch(cleared("k1"), by="helper")
    elsewhere = refusal(jobs.launch, cleared("k2", project="default"), by="helper")
    holiday.write_text(json.dumps({**saved, "ai_destructive": False}), "utf-8")
    switched_off = refusal(jobs.launch, cleared("k3"), by="helper")

    assert (allowed["by"], allowed["project"]) == ("helper", "holiday")
    assert elsewhere == (
        403,
        (
            "formtool clear out is marked destructive; AI programs may not run "
            "destructive commands in project default until a person allows it in the "
            "project's settings"
        ),
    )
    assert switched_off == (
        403,
        (
            "formtool clear out is marked destructive; AI programs may not run "
            "destructive commands in project holiday until a person allows it in the "
            "project's settings"
        ),
    )
    assert unasked == [["clear", "out"]]


def test_an_ai_program_runs_a_job_again_only_where_the_project_lets_it_replace(
    jobs, store
):
    own = launched(jobs, by="helper")
    ended(jobs, own)
    before = files(store.root)

    refused = refusal(jobs.restart, own, again(), by="helper")
    unchanged = files(store.root)
    holiday = store.projects / "holiday.json"
    saved = json.loads(holiday.read_text(encoding="utf-8"))
    holiday.write_text(json.dumps({**saved, "ai_destructive": True}), "utf-8")
    ran = jobs.restart(own, again(), by="helper").job

    assert refused == (
        403,
        (
            "the run again would replace what is there: run 1's log, status and "
            "result; AI programs may not replace what exists in project holiday "
            "until a person allows it in the project's settings; launch_job "
            "launches a new job with the settings get_job gives"
        ),
    )
    assert unchanged == before
    assert jobs._pending == {}
    assert (ran["run"], ran["by"]) == (2, "helper")


def test_an_ai_program_stops_only_the_jobs_whose_current_run_it_launched(jobs, fake):
    own = launched(jobs, by="helper")
    other = launched(jobs, by="other", key="k-other")
    person = launched(jobs, by=None, key="k-person")
    again_by_person = launched(jobs, by="helper", key="k-again")
    ended(jobs, again_by_person)
    jobs.restart(again_by_person, again(), by=None)
    for job_id in (own, other, person, again_by_person):
        fake.present[job_id] = Listed(30211, "node12", None)
    jobs.follow()

    refused = [
        refusal(jobs.stop, job_id, by="helper")
        for job_id in (other, person, again_by_person)
    ]
    summary, sent, _ = jobs.stop(own, by="helper")

    assert refused == [
        (
            403,
            (
                f"helper did not launch job {job_id}; an AI program stops only its own "
                "jobs"
            ),
        )
        for job_id in (other, person, again_by_person)
    ]
    assert (summary["id"], sent) == (own, True)
    assert fake.signals == [(own, "TERM")]
    assert jobs.stop(other, by=None)[1] is True


def test_a_launch_s_key_is_looked_up_before_the_rules(jobs, fake):
    first = launched(jobs, by="helper", location="gpu")

    repeat = jobs.launch(
        request(location="gpu", location_changes={"partition": "gpu"}), by="helper"
    )
    other = refusal(
        jobs.launch,
        request(location="gpu", location_changes={"partition": "cpu"}),
        by="helper",
    )

    assert (repeat.job["id"], repeat.existing) == (first, True)
    assert other == (409, f"the key {KEY} launched job {first} with other settings")
    assert len(fake.started) == 1
