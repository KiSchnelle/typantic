"""An AI program runs a job again: as a launch of its own, held to every rule.

Each test calls ``run_job_again`` as helper through both of its entrances, the
private file and its address.
"""

import json
import threading
import time
from importlib import metadata
from typing import Annotated

import pytest
from conftest import Clock, Fake, programs, tag_of
from pydantic import AliasChoices, AliasPath, BaseModel, ConfigDict, Field
from starlette.testclient import TestClient

from typantic import _names
from typantic.description import describe
from typantic.server import ai
from typantic.server.ai_calls import Calls, _laid_over
from typantic.server.ai_tools import RunJobAgain
from typantic.server.http import application, private_application
from typantic.server.jobs import Jobs, Launch, Restart
from typantic.server.states import Listed
from typantic.server.store import RUN_FILES, Store
from typantic.server.tools import Refusal, Tools

VERSION = metadata.version(_names.PACKAGE)
SECRET = bytes(range(32))
BASE = "http://127.0.0.1:8800"
META = {
    "io.modelcontextprotocol/protocolVersion": "2026-07-28",
    "io.modelcontextprotocol/clientCapabilities": {},
}
HEADERS = {"content-type": "application/json", "mcp-protocol-version": "2026-07-28"}
GIVEN = {"folder": "/data/holiday", "width": 1024}
PERSON_AGAIN = (
    "an AI program runs a job again only at a location as the project saves it "
    "now: a person can run it again, or launch_job launches a new job"
)
TO_WAIT = "; stop one with stop_job or wait for one with get_job"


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


HOLIDAY = {
    "roots": ["/data/holiday"],
    "ai_destructive": True,
    "locations": {
        "here": {"kind": "local", "setup": ["module load photo/1"]},
        "far": {"kind": "ssh", "host": "node1"},
        "box": {"kind": "container", "engine": "docker", "image": "photo:1"},
        "gpu": {"kind": "slurm", "partition": "gpu", "extra": ["--qos=short"]},
        "spare": {"kind": "local"},
    },
}
"""The project holiday, whose switch allows AI programs what is destructive."""


@pytest.fixture
def store(tmp_path, monkeypatch):
    """A store with the default project, holiday, and helper and other."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    made = Store(tmp_path / "store")
    made.projects.mkdir(parents=True)
    made.jobs.mkdir()
    made.write_default()
    saved(made, HOLIDAY)
    programs(made, "helper", "other")
    return made


def saved(store, project):
    (store.projects / "holiday.json").write_text(json.dumps(project), "utf-8")


@pytest.fixture
def fake(store):
    return Fake(store.jobs)


@pytest.fixture
def clock():
    return Clock()


def made_jobs(store, tools, fake, clock):
    kinds = dict.fromkeys(("local", "ssh", "container", "slurm"), fake)
    return Jobs(store, tools, kinds=kinds, clock=clock, every=None, delete_wait=0)


@pytest.fixture
def jobs(store, tools, fake, clock):
    return made_jobs(store, tools, fake, clock)


@pytest.fixture
def calls(tools, store, jobs):
    return Calls(tools, store, jobs, port=8800)


@pytest.fixture(params=["private file", "address"])
def use(request, tools, store, jobs, calls):
    """A call of a tool as helper, through one of its two entrances.

    It answers the call's text, and its data, None for a refusal.
    """
    if request.param == "private file":
        made = private_application(calls, jobs, closing=threading.Event())
        with TestClient(made) as client:

            def privately(tool, arguments):
                document = {
                    "version": VERSION,
                    "caller": "helper",
                    "tool": tool,
                    "arguments": arguments,
                }
                found = client.post("/call", json=document).json()
                return found["text"], found.get("data")

            yield privately
        return
    made = application(
        tools,
        store,
        jobs,
        calls=calls,
        secret=SECRET,
        token="vQ3kT9xLr2mWb7nY0sPq4Hc8",
        cookie=f"{_names.PACKAGE}_3f1c9a0b5e27",
        machine="login1",
    )
    address = f"/mcp/helper/{ai.key(SECRET, 'helper', tag_of('helper'))}"
    with TestClient(made, base_url=BASE) as client:

        def addressed(tool, arguments):
            message = {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": tool, "arguments": arguments, "_meta": META},
            }
            answer = client.post(address, content=json.dumps(message), headers=HEADERS)
            found = answer.json()["result"]
            (content,) = found["content"]
            return content["text"], found.get("structuredContent")

        yield addressed


def launched(jobs, clock, by, **fields):
    """A job launched by who is named, a second after the last, at holiday's here."""
    clock.advance(1)
    request = {
        "key": f"k-{clock.now:%H%M%S}",
        "project": "holiday",
        "location": "here",
        "app": "imgtool",
        "words": ["resize"],
        "version": "1.2",
        "given": GIVEN,
        **fields,
    }
    return jobs.launch(Launch.model_validate(request), by=by).job["id"]


def ended(jobs, job_id):
    """End a job's current run, with a log and a result."""
    folder = jobs.store.jobs / job_id
    run = jobs._jobs[job_id].record.run
    (folder / "job.log").write_text(f"run {run}\n", encoding="utf-8")
    (folder / "job.result.json").write_text('{"images": 3}', encoding="utf-8")
    (folder / "job.status").write_text(
        f"started {run} 2026-11-17T14:07:51Z node12 30211\n"
        f"ended {run} 2026-11-17T14:21:38Z 0\n",
        encoding="utf-8",
    )
    jobs.follow()


def again(use, job_id, key="a1", **arguments):
    return use("run_job_again", {"job_id": job_id, "key": key, **arguments})


def files(folder):
    """Everything under a folder by its path: a file's bytes, None for a folder."""
    return {
        str(path.relative_to(folder)): path.read_bytes() if path.is_file() else None
        for path in sorted(folder.rglob("*"))
    }


def record(store, job_id):
    return json.loads((store.jobs / job_id / "job.json").read_text("utf-8"))


def taken(use, job_id, **arguments):
    """A run again that is taken: its answer's data."""
    text, data = again(use, job_id, overwrite=True, **arguments)
    assert data is not None, text
    return data


@pytest.mark.parametrize("overwrite", [False, True])
def test_a_project_whose_switch_is_off_refuses_it_changing_and_counting_nothing(
    use, store, jobs, clock, overwrite
):
    ai.limit(store, "helper", per_minute=2, at_once=100)
    job_id = launched(jobs, clock, "helper", project="default")
    ended(jobs, job_id)
    before = files(store.root)

    refused = again(use, job_id, overwrite=overwrite)
    other = again(use, job_id, key="a2", overwrite=overwrite)

    assert (
        refused
        == other
        == (
            (
                "the run again would replace what is there: run 1's log, status and "
                "result; AI programs may not replace what exists in project default "
                "until a person allows it in the project's settings; launch_job "
                "launches a new job with the settings get_job gives"
            ),
            None,
        )
    )
    assert files(store.root) == before
    assert jobs._pending == {}
    assert launched(jobs, clock, "helper", project="default") != job_id


def test_where_the_switch_is_on_it_needs_overwrite_and_says_so(use, store, jobs, clock):
    job_id = launched(jobs, clock, "helper")
    ended(jobs, job_id)
    before = files(store.root)

    assert again(use, job_id) == (
        (
            "the run again would replace what is there: run 1's log, status and "
            "result; run_job_again with overwrite: true replaces it"
        ),
        None,
    )
    assert files(store.root) == before


@pytest.mark.parametrize(
    "by", ["helper", None, "other"], ids=["own", "the person's", "another program's"]
)
def test_any_job_runs_again_as_the_program_s_run_with_the_earlier_run_s_files_gone(
    use, jobs, clock, fake, by
):
    store = jobs.store
    job_id = launched(jobs, clock, by)
    ended(jobs, job_id)

    data = taken(use, job_id)
    fake.present[job_id] = Listed(30211, "node12", None)
    jobs.follow()
    summary, sent, _ = jobs.stop(job_id, by="helper")

    assert data["said"] == f"ran job {job_id} again as run 2; follow it with get_job"
    assert (data["existing"], data["settings"], data["from_usual_values"]) == (
        False,
        GIVEN,
        [],
    )
    assert (data["job"]["job_id"], data["job"]["launched_by"]) == (job_id, "helper")
    assert data["page"] == f"http://127.0.0.1:8800/#/job/{job_id}"
    assert (record(store, job_id)["run"], record(store, job_id)["by"]) == (2, "helper")
    folder = store.jobs / job_id
    assert [name for name in RUN_FILES if (folder / name).exists()] == ["job.stop"]
    assert (summary["by"], sent) == ("helper", True)


def test_settings_are_laid_over_the_job_s_and_those_left_out_are_not_handed_on(
    use, store, jobs, clock
):
    job_id = launched(jobs, clock, None, given={**GIVEN, "out": "big"})
    ended(jobs, job_id)

    data = taken(use, job_id, settings={"width": 1200}, leave_out=["out", "nothing"])

    expected = {"folder": "/data/holiday", "width": 1200}
    assert data["settings"] == expected
    settings = (store.jobs / job_id / "job.settings.json").read_text("utf-8")
    assert json.loads(settings) == expected
    assert record(store, job_id)["outputs"] == {
        "out": str(store.jobs / job_id / "resized")
    }


def test_a_setting_given_as_null_is_handed_on_as_a_value(use, jobs, clock):
    job_id = launched(jobs, clock, None)
    ended(jobs, job_id)

    text, data = again(use, job_id, overwrite=True, settings={"width": None})

    assert data is None
    assert text == (
        "the tool refuses these settings\n  width: Input should be a valid integer"
    )


def test_settings_given_as_a_text_that_spells_an_object_are_that_object(
    use, store, jobs, clock
):
    job_id = launched(jobs, clock, None)
    ended(jobs, job_id)

    data = taken(use, job_id, settings='{"width": 640}')

    assert data["settings"] == {"folder": "/data/holiday", "width": 640}


def gave(store, job_id, **more):
    """Give a job's settings file settings the tool does not have."""
    file = store.jobs / job_id / "job.settings.json"
    held = json.loads(file.read_text("utf-8"))
    file.write_text(json.dumps({**held, **more}), "utf-8")


def test_a_setting_the_tool_no_longer_has_is_named_with_how_to_leave_it_out(
    use, store, jobs, clock
):
    job_id = launched(jobs, clock, None)
    ended(jobs, job_id)
    gave(store, job_id, sharpen=2)

    refused = again(use, job_id, overwrite=True)
    given = again(use, job_id, overwrite=True, settings={"colour": "red"})
    data = taken(use, job_id, key="a2", leave_out=["sharpen"])

    assert refused == (
        (
            "the tool refuses these settings; job "
            f"{job_id} was given sharpen, which imgtool no longer has: leave_out "
            '["sharpen"] leaves it out\n  sharpen: no setting is read under this key'
        ),
        None,
    )
    assert given[0].startswith(
        f"the tool refuses these settings; job {job_id} was given sharpen, which"
    )
    assert "colour" not in given[0].split("\n")[0]
    assert data["settings"] == GIVEN


def test_settings_the_tool_no_longer_has_are_named_together(use, store, jobs, clock):
    job_id = launched(jobs, clock, None)
    ended(jobs, job_id)
    gave(store, job_id, sharpen=2, mode="fast", grid=3)

    text, _ = again(use, job_id, overwrite=True, settings={"grid": 4})

    assert text.split("\n")[0] == (
        f"the tool refuses these settings; job {job_id} was given sharpen and mode, "
        'which imgtool no longer has: leave_out ["sharpen", "mode"] leaves them out'
    )


def test_a_setting_the_ai_program_gives_that_the_tool_has_not_is_named_alone(
    use, jobs, clock
):
    job_id = launched(jobs, clock, None)
    ended(jobs, job_id)

    text, _ = again(use, job_id, overwrite=True, settings={"colour": "red"})

    assert text == (
        "the tool refuses these settings\n  colour: no setting is read under this key"
    )


def test_the_replaced_run_is_named_with_the_version_it_was_made_with(
    store, tools, fake, clock
):
    jobs = made_jobs(store, tools, fake, clock)
    job_id = launched(jobs, clock, "helper")
    ended(jobs, job_id)
    held = record(store, job_id)
    (store.jobs / job_id / "job.json").write_text(
        json.dumps({**held, "version": "1.1"}), "utf-8"
    )
    read = made_jobs(store, tools, fake, clock)
    calls = Calls(tools, store, read, port=8800)

    with pytest.raises(Refusal) as refused:
        calls.call("run_job_again", {"job_id": job_id, "key": "a1"}, "helper")

    assert (refused.value.status, refused.value.message) == (
        409,
        (
            "the run again would replace what is there: run 1's log, status and "
            "result, made with imgtool 1.1; run_job_again with overwrite: true "
            "replaces it"
        ),
    )


def test_a_command_whose_settings_are_one_value_takes_the_value_whole(
    use, store, jobs, clock
):
    total = {"app": "formtool", "words": ["total"], "version": "0.1"}
    job_id = launched(jobs, clock, None, **total, given=[1, 2])
    ended(jobs, job_id)

    left_out = again(use, job_id, overwrite=True, leave_out=["value"])
    other = again(use, job_id, overwrite=True, settings={"numbers": [3]})
    data = taken(use, job_id, settings={"value": [3, 4]})

    assert left_out == (
        (
            "formtool total's settings are one value: give it whole as "
            '{"value": …}, and leave_out nothing'
        ),
        None,
    )
    assert other == (
        'formtool total\'s settings are one value: give it as {"value": …}',
        None,
    )
    assert data["settings"] == [3, 4]
    settings = (store.jobs / job_id / "job.settings.json").read_text("utf-8")
    assert json.loads(settings) == [3, 4]


@pytest.mark.parametrize(
    "case",
    [
        ("here", {"setup": ["module load photo/2"]}, "setup lines"),
        ("here", {"setup": []}, "setup lines"),
        ("far", {"host": "node2"}, "a host"),
        ("far", {"host": "node2", "setup": ["cd /data"]}, "setup lines and a host"),
        ("box", {"image": "photo:2"}, "an image"),
        ("box", {"engine": "podman"}, "an engine"),
        ("gpu", {"extra": []}, "scheduler lines"),
        ("spare", {"kind": "ssh", "host": "node1"}, "a kind and a host"),
        (
            "gpu",
            {"kind": "pbs", "partition": "gpu", "extra": ["--qos=short"]},
            "a kind",
        ),
    ],
)
def test_a_record_whose_command_lines_the_project_no_longer_saves_is_refused(
    use, jobs, clock, case
):
    store = jobs.store
    location, changed, what = case
    job_id = launched(jobs, clock, None, location=location)
    ended(jobs, job_id)
    locations = HOLIDAY["locations"]
    moved = changed if "kind" in changed else {**locations[location], **changed}
    saved(store, {**HOLIDAY, "locations": {**locations, location: moved}})
    before = files(store.root)

    refused = again(use, job_id, overwrite=True)

    assert refused == (
        (
            f"job {job_id} ran at location {location} with {what} other than "
            f"project holiday saves for it now; {PERSON_AGAIN}"
        ),
        None,
    )
    assert files(store.root) == before
    assert jobs._pending == {}
    restart = Restart(key="p1", version="1.2", overwrite=True)
    assert jobs.restart(job_id, restart, by=None).job["run"] == 2


def test_a_record_whose_location_the_project_dropped_is_refused(
    use, store, jobs, clock
):
    job_id = launched(jobs, clock, None, location="spare")
    ended(jobs, job_id)
    locations = {
        name: settings
        for name, settings in HOLIDAY["locations"].items()
        if name != "spare"
    }
    saved(store, {**HOLIDAY, "locations": locations})
    before = files(store.root)

    refused = again(use, job_id, overwrite=True)

    assert refused == (
        (
            "project holiday has no location named 'spare' now, where job "
            f"{job_id} ran; {PERSON_AGAIN}"
        ),
        None,
    )
    assert files(store.root) == before


def test_a_record_whose_resources_differ_runs_again_with_the_recorded_ones(
    use, store, jobs, clock
):
    job_id = launched(jobs, clock, None, location="gpu")
    ended(jobs, job_id)
    gpu = {**HOLIDAY["locations"]["gpu"], "partition": "big", "cpus": 8}
    saved(store, {**HOLIDAY, "locations": {**HOLIDAY["locations"], "gpu": gpu}})

    taken(use, job_id)

    location = record(store, job_id)["location"]
    assert (location["partition"], location["cpus"]) == ("gpu", None)


def test_a_command_marked_destructive_runs_again_only_where_the_project_allows_it(
    use, store, jobs, clock, tmp_path
):
    folder = tmp_path / "old"
    folder.mkdir()
    cleared = {
        "app": "formtool",
        "words": ["clear", "out"],
        "version": "0.1",
        "given": {"folder": str(folder)},
    }
    elsewhere = launched(jobs, clock, None, project="default", **cleared)
    allowed = launched(jobs, clock, None, **cleared)
    ended(jobs, elsewhere)
    ended(jobs, allowed)
    before = files(store.root)

    refused = again(use, elsewhere, overwrite=True)
    unchanged = files(store.root)

    assert refused == (
        (
            "formtool clear out is marked destructive; AI programs may not run "
            "destructive commands in project default until a person allows it in the "
            "project's settings"
        ),
        None,
    )
    assert unchanged == before
    assert taken(use, allowed)["job"]["launched_by"] == "helper"


def test_a_job_that_has_not_ended_does_not_run_again(use, jobs, clock):
    job_id = launched(jobs, clock, "helper")

    assert again(use, job_id, overwrite=True) == (
        f"job {job_id} is queued; only a job that has ended runs again",
        None,
    )
    assert jobs._pending == {}


def test_a_job_that_is_not_there_does_not_run_again(use):
    assert again(use, "20261117-000000-0000", overwrite=True) == (
        "no job is named '20261117-000000-0000'",
        None,
    )


def test_its_outputs_are_judged_as_a_launch_s_are(use, store, jobs, clock):
    job_id = launched(jobs, clock, None)
    ended(jobs, job_id)
    before = files(store.root)

    text, data = again(use, job_id, overwrite=True, settings={"out": "job.json"})

    assert data is None
    assert "job.json" in text
    assert files(store.root) == before


def test_three_runs_again_of_one_job_count_as_three_launches_in_the_minute(
    use, store, jobs, clock
):
    ai.limit(store, "helper", per_minute=3, at_once=100)
    job_id = launched(jobs, clock, "helper")
    for key in ("a1", "a2"):
        clock.advance(10)
        ended(jobs, job_id)
        taken(use, job_id, key=key)
    clock.advance(10)
    ended(jobs, job_id)

    refused = again(use, job_id, key="a3", overwrite=True)
    clock.advance(31)
    later = taken(use, job_id, key="a3")

    assert refused == (
        "helper has launched 3 jobs in the last minute, its limit; try again in 30 s",
        None,
    )
    assert later["job"]["job_id"] == job_id
    assert record(store, job_id)["run"] == 4


def test_a_run_again_counts_as_a_job_not_ended_and_one_refused_counts_nothing(
    use, store, jobs, clock
):
    ai.limit(store, "helper", per_minute=3, at_once=1)
    job_id = launched(jobs, clock, "helper")
    ended(jobs, job_id)
    running = launched(jobs, clock, "helper", key="k2")

    busy = again(use, job_id, overwrite=True)
    ended(jobs, running)
    data = taken(use, job_id, key="a2")
    minute = again(use, running, key="a3", overwrite=True)

    assert busy == (
        f"helper has 1 job that has not ended, its limit: {running}{TO_WAIT}",
        None,
    )
    assert (data["job"]["job_id"], record(store, job_id)["run"]) == (job_id, 2)
    assert minute == (
        "helper has launched 3 jobs in the last minute, its limit; try again in 59 s",
        None,
    )


def test_a_restart_of_the_server_counts_a_job_from_its_record_s_last_run_alone(
    store, tools, fake, clock
):
    ai.limit(store, "helper", per_minute=2, at_once=100)
    jobs = made_jobs(store, tools, fake, clock)
    job_id = launched(jobs, clock, "helper")
    ended(jobs, job_id)
    clock.advance(10)
    restart = Restart(key="a1", version="1.2", overwrite=True)
    jobs.restart(job_id, restart, by="helper")
    ended(jobs, job_id)
    clock.advance(10)

    read = made_jobs(store, tools, fake, clock)
    other = launched(read, clock, "helper", key="k2")
    with pytest.raises(Refusal) as refused:
        launched(read, clock, "helper", key="k3")

    assert other != job_id
    assert refused.value.message == (
        "helper has launched 2 jobs in the last minute, its limit; try again in 48 s"
    )


def test_a_run_again_sent_again_with_its_key_is_answered_and_counts_once(
    use, store, jobs, clock, fake
):
    ai.limit(store, "helper", per_minute=3, at_once=100)
    job_id = launched(jobs, clock, "helper")
    launch_key = jobs._jobs[job_id].record.key
    ended(jobs, job_id)
    launch = again(use, job_id, key=launch_key, overwrite=True)
    first = taken(use, job_id, settings={"width": 640})

    repeat = taken(use, job_id, settings={"width": 640})
    changed = again(use, job_id, overwrite=True, settings={"width": 700})
    later = launched(jobs, clock, "helper", key="k2")

    assert repeat["existing"] is True
    assert repeat["said"] == (
        f"the key a1 ran job {job_id} again at {first['job']['launched']}; nothing "
        "new was started"
    )
    assert changed == (
        (
            f"the key a1 restarted job {job_id} with other settings; give the "
            "restart a key of its own"
        ),
        None,
    )
    assert launch == (
        (
            f"the key {launch_key} launched job {job_id}; give the restart a key "
            "of its own"
        ),
        None,
    )
    assert later != job_id
    assert len(fake.started) == 3


def test_overlay_refuses_corrupt_missing_symlinked_or_non_object_settings(
    use, store, jobs, clock, tmp_path
):
    job_id = launched(jobs, clock, "helper")
    ended(jobs, job_id)
    settings = store.jobs / job_id / "job.settings.json"

    settings.write_text("{", encoding="utf-8")
    text, data = again(use, job_id, key="c1", overwrite=True, settings={"width": 640})
    assert data is None
    assert "saved settings cannot be read" in text
    assert settings.read_text(encoding="utf-8") == "{"

    settings.write_text("null\n", encoding="utf-8")
    text, data = again(use, job_id, key="c2", overwrite=True, settings={"width": 640})
    assert data is None
    assert "saved settings cannot be read" in text
    assert settings.read_text(encoding="utf-8") == "null\n"

    settings.unlink()
    text, data = again(use, job_id, key="c3", overwrite=True, leave_out=["width"])
    assert data is None
    assert "saved settings cannot be read" in text
    assert not settings.exists()

    other = tmp_path / "elsewhere.json"
    other.write_text(json.dumps(GIVEN), encoding="utf-8")
    settings.symlink_to(other)
    text, data = again(use, job_id, key="c4", overwrite=True, settings={"width": 640})
    assert data is None
    assert "saved settings cannot be read" in text
    assert settings.is_symlink()


def test_laid_over_clears_conflicting_sibling_aliases_and_alias_paths(tmp_path):
    class AliasedOverlay(BaseModel):
        model_config = ConfigDict(extra="forbid")

        width: Annotated[
            int,
            Field(validation_alias=AliasChoices(AliasPath("dim", "w"), "width", "w")),
        ] = 100
        height: Annotated[
            int,
            Field(validation_alias=AliasChoices(AliasPath("dim", "h"), "height")),
        ] = 50
        item: Annotated[
            int,
            Field(validation_alias=AliasChoices(AliasPath("items", 0, "v"), "item")),
        ] = 1

    description = describe(AliasedOverlay)
    folder = tmp_path / "j1"
    folder.mkdir()
    file = folder / "job.settings.json"

    def ask(saved, settings, leave_out=()):
        file.write_text(json.dumps(saved), encoding="utf-8")
        asked = RunJobAgain.model_validate(
            {
                "job_id": "20261117-000000-0000",
                "key": "k1",
                "settings": settings,
                "leave_out": list(leave_out),
            }
        )
        return _laid_over("tool cmd", description, folder, asked)

    assert ask({"width": 100}, {"w": 200}) == {"w": 200}
    assert ask({"dim": {"w": 100}}, {"width": 200}) == {"width": 200}
    assert ask({"width": 100}, {"dim": {"w": 200}}) == {"dim": {"w": 200}}
    assert ask({"dim": {"w": 100, "h": 50}}, {"width": 200}) == {
        "dim": {"h": 50},
        "width": 200,
    }
    assert ask({"items": [{"v": 7, "keep": 1}]}, {"item": 9}) == {
        "items": [{"keep": 1}],
        "item": 9,
    }
    assert ask({"items": [{"v": 7}]}, {"item": 9}) == {"item": 9}


def test_laid_over_handles_multi_element_list_alias_paths(tmp_path):
    class Pair(BaseModel):
        model_config = ConfigDict(extra="ignore")

        item0: Annotated[
            int, Field(validation_alias=AliasChoices(AliasPath("items", 0), "item0"))
        ] = 1
        item1: Annotated[
            int, Field(validation_alias=AliasChoices(AliasPath("items", 1), "item1"))
        ] = 2
        item2: Annotated[
            int, Field(validation_alias=AliasChoices(AliasPath("items", 2), "item2"))
        ] = 3

    class Tail(BaseModel):
        model_config = ConfigDict(extra="ignore")

        tail: Annotated[
            int, Field(validation_alias=AliasChoices(AliasPath("items", -1), "tail"))
        ] = 1

    class DictPair(BaseModel):
        model_config = ConfigDict(extra="forbid")

        a: Annotated[
            int, Field(validation_alias=AliasChoices(AliasPath("items", 0, "v"), "a"))
        ] = 1
        b: Annotated[
            int, Field(validation_alias=AliasChoices(AliasPath("items", 1, "v"), "b"))
        ] = 2

    class Unmovable(BaseModel):
        item0: Annotated[
            int, Field(validation_alias=AliasChoices(AliasPath("items", 0), "item0"))
        ] = 1
        pinned: Annotated[int, Field(validation_alias=AliasPath("items", 1))] = 2

    class Shared(BaseModel):
        items: list[int] = []
        tail: Annotated[
            int, Field(validation_alias=AliasChoices(AliasPath("items", -1), "tail"))
        ] = 1

    folder = tmp_path / "j2"
    folder.mkdir()
    file = folder / "job.settings.json"

    def ask(model, saved, settings):
        file.write_text(json.dumps(saved), encoding="utf-8")
        asked = RunJobAgain.model_validate(
            {"job_id": "20261117-000000-0000", "key": "k1", "settings": settings}
        )
        return _laid_over("tool cmd", describe(model), folder, asked)

    assert ask(Tail, {"items": [7]}, {"tail": 9}) == {"tail": 9}
    assert ask(Tail, {"items": [7, 8]}, {"tail": 9}) == {"tail": 9}
    assert ask(Pair, {"items": [7, 8]}, {"item0": 9}) == {"item1": 8, "item0": 9}
    assert ask(Pair, {"items": [7, 8]}, {"item0": 9, "item1": 10}) == {
        "item0": 9,
        "item1": 10,
    }
    assert ask(DictPair, {"items": [{"v": 7}, {"v": 8}]}, {"a": 9, "b": 10}) == {
        "a": 9,
        "b": 10,
    }
    assert ask(Unmovable, {"items": [7, 8]}, {"items": [9, 8]}) == {"items": [9, 8]}
    with pytest.raises(Refusal) as refused:
        ask(Unmovable, {"items": [7, 8]}, {"item0": 9})
    assert refused.value.status == 400
    assert "items" in refused.value.message
    with pytest.raises(Refusal) as shared_refused:
        ask(Shared, {"items": [7, 8]}, {"tail": 9})
    assert shared_refused.value.status == 400
    assert "items" in shared_refused.value.message


def test_laid_over_protects_shared_containers_precedence_and_nested_lists(tmp_path):
    class Inner(BaseModel):
        x: int = 1
        y: int = 2

    class SharedList(BaseModel):
        items: list[int] = []
        tail: Annotated[
            int, Field(validation_alias=AliasChoices(AliasPath("items", -1), "tail"))
        ] = 1

    class SharedNested(BaseModel):
        cfg: Inner = Inner()
        x: Annotated[
            int, Field(validation_alias=AliasChoices(AliasPath("cfg", "x"), "x"))
        ] = 1

    class SharedNegIndex(BaseModel):
        row: Annotated[dict[str, int], Field(validation_alias=AliasPath("items", 0))]
        cell: Annotated[
            int, Field(validation_alias=AliasChoices(AliasPath("items", -1, "x"), "c"))
        ] = 1

    class SharedReverse(BaseModel):
        items: Annotated[
            list[int], Field(validation_alias=AliasChoices("items", "arr"))
        ] = []
        tail: Annotated[
            int, Field(validation_alias=AliasChoices(AliasPath("items", -1), "tail"))
        ] = 1

    class OverlapNeg(BaseModel):
        model_config = ConfigDict(extra="ignore")

        first: Annotated[
            int, Field(validation_alias=AliasChoices(AliasPath("items", 0), "first"))
        ] = 1
        last: Annotated[
            int, Field(validation_alias=AliasChoices(AliasPath("items", -1), "last"))
        ] = 2

    class SameLeaf(BaseModel):
        model_config = ConfigDict(extra="ignore")

        a: Annotated[
            int, Field(validation_alias=AliasChoices(AliasPath("cfg", "x"), "a"))
        ] = 1
        b: Annotated[
            int, Field(validation_alias=AliasChoices(AliasPath("cfg", "x"), "b"))
        ] = 2

    class PathFirstTwo(BaseModel):
        model_config = ConfigDict(extra="ignore")

        item0: Annotated[
            int, Field(validation_alias=AliasChoices(AliasPath("items", 0), "item0"))
        ] = 1
        item1: Annotated[
            int,
            Field(validation_alias=AliasChoices(AliasPath("items", 1), "i1", "item1")),
        ] = 2

    class StrFirstTwo(BaseModel):
        model_config = ConfigDict(extra="ignore")

        item0: Annotated[
            int, Field(validation_alias=AliasChoices(AliasPath("items", 0), "item0"))
        ] = 1
        item1: Annotated[
            int,
            Field(validation_alias=AliasChoices("i1", "item1", AliasPath("items", 1))),
        ] = 2

    class TwoPaths(BaseModel):
        model_config = ConfigDict(extra="ignore")

        item0: Annotated[
            int, Field(validation_alias=AliasChoices(AliasPath("items", 0), "item0"))
        ] = 1
        item1: Annotated[
            int,
            Field(
                validation_alias=AliasChoices(
                    AliasPath("items", 1), AliasPath("alt", "v"), "item1"
                )
            ),
        ] = 2

    class AltFirst(BaseModel):
        model_config = ConfigDict(extra="ignore")

        item0: Annotated[
            int, Field(validation_alias=AliasChoices(AliasPath("items", 0), "item0"))
        ] = 1
        item1: Annotated[
            int,
            Field(
                validation_alias=AliasChoices(
                    AliasPath("alt", "v"), AliasPath("items", 1), "item1"
                )
            ),
        ] = 2

    class NestedLists(BaseModel):
        model_config = ConfigDict(extra="ignore")

        a: Annotated[
            int,
            Field(
                validation_alias=AliasChoices(AliasPath("outer", "items", 0, 0), "a")
            ),
        ] = 1
        other: Annotated[int, Field(validation_alias=AliasPath("outer", "other"))] = 2

    class NestedMulti(BaseModel):
        model_config = ConfigDict(extra="ignore")

        a: Annotated[
            int,
            Field(validation_alias=AliasChoices(AliasPath("outer", "items", 0), "a")),
        ] = 1
        b: Annotated[
            int,
            Field(validation_alias=AliasChoices(AliasPath("outer", "items", 1), "b")),
        ] = 2
        other: Annotated[int, Field(validation_alias=AliasPath("outer", "other"))] = 3

    folder = tmp_path / "j3"
    folder.mkdir()
    file = folder / "job.settings.json"

    def ask(model, saved, settings):
        file.write_text(json.dumps(saved), encoding="utf-8")
        asked = RunJobAgain.model_validate(
            {"job_id": "20261117-000000-0000", "key": "k1", "settings": settings}
        )
        return _laid_over("tool cmd", describe(model), folder, asked)

    # 1-element shared list, shared nested model, and negative-index prefix refuse.
    with pytest.raises(Refusal) as shared_one:
        ask(SharedList, {"items": [7]}, {"tail": 9})
    assert shared_one.value.status == 400
    assert "items" in shared_one.value.message

    with pytest.raises(Refusal) as shared_nested:
        ask(SharedNested, {"cfg": {"x": 7, "y": 8}}, {"x": 9})
    assert shared_nested.value.status == 400
    assert "cfg" in shared_nested.value.message

    with pytest.raises(Refusal) as shared_neg:
        ask(SharedNegIndex, {"items": [{"x": 7, "y": 8}]}, {"c": 9})
    assert shared_neg.value.status == 400
    assert "items" in shared_neg.value.message

    # Reverse shared container and overlapping leaves preserve untouched siblings.
    assert ask(SharedReverse, {"items": [7, 8]}, {"arr": [1, 2]}) == {
        "tail": 8,
        "arr": [1, 2],
    }
    assert ask(OverlapNeg, {"items": [7]}, {"first": 9}) == {"last": 7, "first": 9}
    assert ask(SameLeaf, {"cfg": {"x": 7}}, {"a": 9}) == {"b": 7, "a": 9}

    # Ambiguous path+text precedence and competing remaining paths refuse instead
    # of silently flipping values or emitting duplicate keys.
    with pytest.raises(Refusal) as amb_path:
        ask(PathFirstTwo, {"items": [7, 8], "item1": 99}, {"item0": 9})
    assert amb_path.value.status == 400
    assert "items" in amb_path.value.message

    with pytest.raises(Refusal) as amb_str:
        ask(StrFirstTwo, {"items": [7, 8], "item1": 99}, {"item0": 9})
    assert amb_str.value.status == 400
    assert "items" in amb_str.value.message

    assert ask(PathFirstTwo, {"items": [7, 8], "item1": 99}, {"i1": 42}) == {
        "item0": 7,
        "i1": 42,
    }

    with pytest.raises(Refusal) as competing:
        ask(TwoPaths, {"items": [7, 8], "alt": {"v": 99}}, {"item0": 9})
    assert competing.value.status == 400
    assert "items" in competing.value.message

    assert ask(AltFirst, {"items": [7, 8], "alt": {"v": 99}}, {"item0": 9}) == {
        "alt": {"v": 99},
        "item0": 9,
    }

    # Nested single- and multi-element lists prune cleanly without touching siblings.
    assert ask(NestedLists, {"outer": {"items": [[7]], "other": 50}}, {"a": 9}) == {
        "outer": {"other": 50},
        "a": 9,
    }
    assert ask(NestedMulti, {"outer": {"items": [7, 8], "other": 50}}, {"a": 9}) == {
        "outer": {"other": 50},
        "b": 8,
        "a": 9,
    }


def test_laid_over_blocks_restoration_hijack_and_preserves_siblings_on_whole_override(
    tmp_path,
):
    class SharedReverseHijack(BaseModel):
        items: Annotated[
            list[object], Field(validation_alias=AliasChoices("items", "arr"))
        ] = []
        b: Annotated[
            dict[str, int],
            Field(validation_alias=AliasChoices(AliasPath("items", 1), "b")),
        ] = {}
        c: Annotated[
            int, Field(validation_alias=AliasChoices(AliasPath("b", "x"), "c"))
        ] = 3

    class BareAliasHijack(BaseModel):
        model_config = ConfigDict(extra="ignore")

        a: Annotated[
            int, Field(validation_alias=AliasChoices(AliasPath("items", 0), "a"))
        ] = 1
        b: Annotated[
            int, Field(validation_alias=AliasChoices(AliasPath("items", 1), "b"))
        ] = 2
        c: Annotated[int, Field(validation_alias=AliasPath("b"))] = 3

    class SharedReverse(BaseModel):
        items: Annotated[
            list[int], Field(validation_alias=AliasChoices("items", "arr"))
        ] = []
        tail: Annotated[
            int, Field(validation_alias=AliasChoices(AliasPath("items", -1), "tail"))
        ] = 1

    class RealContainer(BaseModel):
        cfg: dict[str, int] = {}
        x: Annotated[
            int, Field(validation_alias=AliasChoices(AliasPath("cfg", "x"), "x"))
        ] = 1

    class SharedDictPaths(BaseModel):
        model_config = ConfigDict(extra="ignore")

        a: Annotated[
            int, Field(validation_alias=AliasChoices(AliasPath("cfg", "a"), "a"))
        ] = 1
        b: Annotated[
            int, Field(validation_alias=AliasChoices(AliasPath("cfg", "b"), "b"))
        ] = 2

    class UnmovableDict(BaseModel):
        model_config = ConfigDict(extra="ignore")

        a: Annotated[int, Field(validation_alias=AliasPath("cfg", "a"))] = 1
        b: Annotated[
            int, Field(validation_alias=AliasChoices(AliasPath("cfg", "b"), "b"))
        ] = 2

    class SharedListPaths(BaseModel):
        model_config = ConfigDict(extra="ignore")

        a: Annotated[
            int, Field(validation_alias=AliasChoices(AliasPath("items", 0), "a"))
        ] = 1
        b: Annotated[
            int, Field(validation_alias=AliasChoices(AliasPath("items", 1), "b"))
        ] = 2

    folder = tmp_path / "j4"
    folder.mkdir()
    file = folder / "job.settings.json"

    def ask(model, saved, settings):
        file.write_text(json.dumps(saved), encoding="utf-8")
        asked = RunJobAgain.model_validate(
            {"job_id": "20261117-000000-0000", "key": "k1", "settings": settings}
        )
        return _laid_over("tool cmd", describe(model), folder, asked)

    # Restoring b={"x": 999} would trigger c's AliasPath("b", "x"); must refuse.
    with pytest.raises(Refusal) as hijack:
        ask(SharedReverseHijack, {"items": [10, {"x": 999}]}, {"arr": [], "c": 42})
    assert hijack.value.status == 400
    assert "items" in hijack.value.message

    # Non-matching dict content does not trigger c's AliasPath("b", "x") and succeeds.
    assert ask(SharedReverseHijack, {"items": [10, {"y": 1}]}, {"arr": []}) == {
        "arr": [],
        "b": {"y": 1},
    }

    # Bare 1-step AliasPath("b") on another setting is also caught.
    with pytest.raises(Refusal) as bare_hijack:
        ask(BareAliasHijack, {"items": [10, 999]}, {"a": 50})
    assert bare_hijack.value.status == 400
    assert "items" in bare_hijack.value.message

    # Overriding a container key directly preserves untouched sibling AliasPath values.
    assert ask(SharedReverse, {"items": [7, 8]}, {"items": []}) == {
        "items": [],
        "tail": 8,
    }
    assert ask(RealContainer, {"cfg": {"x": 10, "y": 20}}, {"cfg": {"y": 30}}) == {
        "cfg": {"y": 30},
        "x": 10,
    }
    assert ask(SharedDictPaths, {"cfg": {"a": 10, "b": 20}}, {"cfg": {"b": 99}}) == {
        "cfg": {"b": 99},
        "a": 10,
    }
    assert ask(SharedDictPaths, {"cfg": {"a": 10}, "b": 20}, {"cfg": {"b": 99}}) == {
        "cfg": {"b": 99},
        "a": 10,
    }
    with pytest.raises(Refusal) as amb_dict:
        ask(SharedDictPaths, {"cfg": {"a": 10}, "a": 50}, {"cfg": {"b": 99}})
    assert amb_dict.value.status == 400
    assert "cfg" in amb_dict.value.message

    with pytest.raises(Refusal) as unmovable_dict:
        ask(UnmovableDict, {"cfg": {"a": 10, "b": 20}}, {"cfg": {"b": 99}})
    assert unmovable_dict.value.status == 400
    assert "cfg" in unmovable_dict.value.message

    assert ask(SharedListPaths, {"items": [10, 20]}, {"items": [99]}) == {
        "items": [99],
        "b": 20,
    }
    assert ask(SharedListPaths, {"items": [10, 20]}, {"items": []}) == {
        "items": [],
        "a": 10,
        "b": 20,
    }
