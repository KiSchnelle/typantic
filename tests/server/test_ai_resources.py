"""An AI program asks for other resources for one job, at a Slurm or PBS location.

Each test calls ``launch_job`` or ``run_job_again`` as helper through both of
its entrances, the private file and its address.
"""

import json
import threading
import time
from importlib import metadata

import pytest
from conftest import Clock, Fake, programs, tag_of
from starlette.testclient import TestClient

from typantic import _names
from typantic.server import ai
from typantic.server.ai_calls import Calls
from typantic.server.http import application, private_application
from typantic.server.jobs import Jobs, Launch
from typantic.server.store import Store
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
ONLY = (
    "an AI program changes only partition, cpus, gpus, mem and time_minutes, of a "
    "slurm or pbs location, for one job; a location's command lines are the "
    "person's"
)
PARTITION = (
    "partition: an AI program gives one name of letters, digits, '_', '.' and '-', "
    "not starting with '-'"
)
SLURM_MEMORY = "mem: an AI program gives digits and K, M, G or T, as in 32G"
PBS_MEMORY = "mem: an AI program gives digits and a unit such as gb or mw, as in 32gb"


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
        "queue": {"kind": "pbs", "partition": "workq", "mem": "8gb"},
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
    kinds = dict.fromkeys(("local", "ssh", "container", "slurm", "pbs"), fake)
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


def launch(use, location, changes, key="k1"):
    arguments = {
        "command": "imgtool resize",
        "key": key,
        "project": "holiday",
        "location": location,
        "settings": GIVEN,
        "location_changes": changes,
    }
    return use("launch_job", arguments)


def held(store, job_id):
    """The location a job's record holds."""
    record = json.loads((store.jobs / job_id / "job.json").read_text("utf-8"))
    return record["location"]


def files(folder):
    """Everything under a folder by its path: a file's bytes, None for a folder."""
    return {
        str(path.relative_to(folder)): path.read_bytes() if path.is_file() else None
        for path in sorted(folder.rglob("*"))
    }


ALL = {"partition": "big", "cpus": 8, "gpus": 2, "time_minutes": 90}
"""Each resource but memory, as an AI program may ask for it."""


@pytest.mark.parametrize(
    ("location", "changes"),
    [
        *(("gpu", {key: value}) for key, value in ALL.items()),
        ("gpu", {"mem": "32G"}),
        ("gpu", {**ALL, "mem": "512M"}),
        *(("queue", {key: value}) for key, value in ALL.items()),
        ("queue", {"mem": "32gb"}),
        ("queue", {"mem": "4000mw"}),
        ("queue", {"mem": "2TB"}),
        ("queue", {"mem": "100"}),
        ("queue", {**ALL, "mem": "16kb"}),
    ],
)
def test_each_resource_alone_or_with_the_others_is_asked_for_one_job(
    use, store, location, changes
):
    text, data = launch(use, location, changes)

    assert data is not None, text
    assert data["location"] == {"location": location, "changed": changes}
    kept = held(store, data["job"]["job_id"])
    assert {key: kept[key] for key in changes} == changes
    assert kept["extra"] == HOLIDAY["locations"][location].get("extra", [])


def test_null_clears_a_saved_value_and_the_answer_says_so(use, store):
    _, data = launch(use, "queue", {"partition": None, "mem": None, "cpus": None})

    assert data["location"] == {
        "location": "queue",
        "changed": {"partition": None, "mem": None, "cpus": None},
    }
    kept = held(store, data["job"]["job_id"])
    assert (kept["partition"], kept["mem"]) == (None, None)


def test_a_launch_without_changes_names_its_location_and_nothing_changed(use):
    _, data = launch(use, "gpu", {})

    assert data["location"] == {"location": "gpu", "changed": {}}


@pytest.mark.parametrize(
    ("location", "changes", "said"),
    [
        ("gpu", {"mem": "32gb"}, SLURM_MEMORY),
        ("gpu", {"mem": "32g"}, SLURM_MEMORY),
        ("gpu", {"mem": "32G:x"}, SLURM_MEMORY),
        ("queue", {"mem": "32G"}, PBS_MEMORY),
        ("queue", {"mem": "32gb:ngpus=8"}, PBS_MEMORY),
        ("queue", {"mem": "32gb\n"}, PBS_MEMORY),
        ("queue", {"mem": "32\u212ab"}, PBS_MEMORY),
        ("queue", {"mem": "\uff13\uff12gb"}, PBS_MEMORY),
        ("gpu", {"mem": "\uff13\uff12G"}, SLURM_MEMORY),
        ("gpu", {"partition": "a,b"}, PARTITION),
        ("gpu", {"partition": "-x"}, PARTITION),
        ("queue", {"partition": "workq@other"}, PARTITION),
        ("gpu", {"partition": "gpu\n"}, PARTITION),
        ("gpu", {"partition": ""}, PARTITION),
    ],
)
def test_a_value_that_would_carry_more_is_refused_on_this_path(
    use, store, location, changes, said
):
    before = files(store.root)

    assert launch(use, location, changes) == (f"location {location}: {said}", None)
    assert files(store.root) == before


@pytest.mark.parametrize(
    ("location", "changes"),
    [
        ("queue", {"mem": "32gb:ngpus=8"}),
        ("gpu", {"partition": "a,b"}),
        ("gpu", {"partition": "-x"}),
        ("gpu", {"mem": "32gb"}),
    ],
)
def test_the_person_s_changes_keep_the_location_s_own_patterns(
    jobs, store, location, changes
):
    request = {
        "key": "k1",
        "project": "holiday",
        "location": location,
        "location_changes": changes,
        "app": "imgtool",
        "words": ["resize"],
        "version": "1.2",
        "given": GIVEN,
    }

    summary = jobs.launch(Launch.model_validate(request), by=None).job

    kept = held(store, summary["id"])
    assert {key: kept[key] for key in changes} == changes


def test_a_line_break_at_a_value_s_end_is_refused_to_the_person_by_the_model(jobs):
    request = {
        "key": "k1",
        "project": "holiday",
        "location": "gpu",
        "location_changes": {"partition": "gpu\n"},
        "app": "imgtool",
        "words": ["resize"],
        "version": "1.2",
        "given": GIVEN,
    }

    with pytest.raises(Refusal) as refused:
        jobs.launch(Launch.model_validate(request), by=None)

    assert refused.value.message.startswith("location gpu: partition: ")


@pytest.mark.parametrize(
    ("location", "changes"),
    [
        ("gpu", {"setup": ["module load photo/2"]}),
        ("gpu", {"extra": ["--account=other"]}),
        ("gpu", {"kind": "pbs"}),
        ("gpu", {"cpus": 4, "setup": []}),
        ("queue", {"extra": []}),
        ("gpu", {"walltime": 5}),
        ("far", {"host": "node2"}),
        ("far", {"setup": ["cd /tmp"]}),
        ("box", {"image": "photo:2"}),
        ("box", {"engine": "podman"}),
        ("here", {"cpus": 2}),
        ("here", {"setup": []}),
    ],
)
def test_any_other_change_is_refused_releasing_the_key_and_counting_nothing(
    use, store, location, changes
):
    ai.limit(store, "helper", per_minute=1, at_once=1)
    before = files(store.root)

    refused = launch(use, location, changes)
    unchanged = files(store.root)
    text, data = launch(use, "gpu", {})

    assert refused == (f"location {location}: {ONLY}", None)
    assert unchanged == before
    assert data is not None, text


@pytest.mark.parametrize(
    ("changes", "said"),
    [
        ({"cpus": "many"}, "cpus: Input should be a valid integer"),
        ({"cpus": 0}, "cpus: Input should be greater than or equal to 1"),
        ({"partition": 5}, "partition: Input should be a valid string"),
    ],
)
def test_a_value_of_another_type_is_refused_by_the_location_s_model(use, changes, said):
    text, data = launch(use, "gpu", changes)

    assert data is None
    assert text.startswith(f"location gpu: {said}")


def test_a_launch_sent_again_with_the_same_changes_is_answered(use, jobs):
    _, first = launch(use, "gpu", {"cpus": 8, "mem": "32G"})

    _, repeat = launch(use, "gpu", {"cpus": 8, "mem": "32G"})
    other = launch(use, "gpu", {"cpus": 16})

    job_id = first["job"]["job_id"]
    assert (repeat["existing"], repeat["job"]["job_id"]) == (True, job_id)
    assert repeat["location"] == first["location"]
    assert other == (f"the key k1 launched job {job_id} with other settings", None)
    assert [summary["id"] for summary in jobs.summaries()] == [job_id]


def ended(jobs, job_id):
    run = jobs._jobs[job_id].record.run
    (jobs.store.jobs / job_id / "job.status").write_text(
        f"started {run} 2026-11-17T14:07:51Z node12 30211\n"
        f"ended {run} 2026-11-17T14:21:38Z 0\n",
        encoding="utf-8",
    )
    jobs.follow()


def again(use, job_id, changes, key="a1"):
    arguments = {
        "job_id": job_id,
        "key": key,
        "overwrite": True,
        "location_changes": changes,
    }
    return use("run_job_again", arguments)


def test_a_run_again_asks_for_other_resources_over_those_the_job_ran_with(
    use, store, jobs
):
    _, first = launch(use, "gpu", {"cpus": 8})
    job_id = first["job"]["job_id"]
    ended(jobs, job_id)

    refused = again(use, job_id, {"extra": []})
    text, data = again(use, job_id, {"time_minutes": 30, "partition": None})

    assert refused == (f"location gpu: {ONLY}", None)
    assert data is not None, text
    assert data["location"] == {
        "location": "gpu",
        "changed": {"time_minutes": 30, "partition": None},
    }
    kept = held(store, job_id)
    assert (kept["cpus"], kept["time_minutes"], kept["partition"]) == (8, 30, None)


def test_a_run_again_s_memory_is_judged_in_its_scheduler_s_form(use, jobs):
    _, first = launch(use, "queue", {})
    job_id = first["job"]["job_id"]
    ended(jobs, job_id)

    assert again(use, job_id, {"mem": "32G"}) == (f"location queue: {PBS_MEMORY}", None)
    assert again(use, job_id, {"mem": "32GB"})[1]["location"]["changed"] == {
        "mem": "32GB"
    }


def test_a_run_again_sent_again_with_the_same_changes_is_answered(use, jobs):
    _, first = launch(use, "gpu", {})
    job_id = first["job"]["job_id"]
    ended(jobs, job_id)
    _, ran = again(use, job_id, {"cpus": 4})

    _, repeat = again(use, job_id, {"cpus": 4})

    assert (ran["existing"], repeat["existing"]) == (False, True)
    assert repeat["location"] == {"location": "gpu", "changed": {"cpus": 4}}
    assert jobs.summaries()[0]["run"] == 2
