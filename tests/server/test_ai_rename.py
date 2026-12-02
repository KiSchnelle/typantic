"""An AI program renames a job: any job, through both of its entrances."""

import json
import threading
from importlib import metadata

import pytest
from conftest import Clock, Fake, programs, tag_of
from starlette.testclient import TestClient

from typantic import _names
from typantic.server import ai
from typantic.server.ai_calls import Calls
from typantic.server.ai_tools import ONE_LINE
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
    """A store with the default project, and helper and other."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    made = Store(tmp_path / "store")
    made.projects.mkdir(parents=True)
    made.jobs.mkdir()
    made.write_default()
    programs(made, "helper", "other")
    return made


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def jobs(store, tools, clock):
    return Jobs(
        store,
        tools,
        kinds={"local": Fake(store.jobs)},
        clock=clock,
        every=None,
        delete_wait=0,
    )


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


def launched(jobs, clock, by, name=None):
    clock.advance(1)
    request = Launch(
        key=f"k-{clock.now:%H%M%S}",
        project="default",
        location="here",
        app="imgtool",
        words=["wait"],
        version="1.2",
        given={},
        name=name,
    )
    return jobs.launch(request, by=by).job["id"]


def kept(store, job_id):
    """The name a job's record holds on disk."""
    return json.loads((store.jobs / job_id / "job.json").read_text("utf-8"))["name"]


@pytest.mark.parametrize(
    "by", ["helper", None, "other"], ids=["own", "the person's", "another program's"]
)
def test_an_ai_program_renames_any_job_and_reads_its_row(use, store, jobs, clock, by):
    job_id = launched(jobs, clock, by, name="beach")

    text, data = use("rename_job", {"job_id": job_id, "name": "  holiday photos "})

    assert data is not None, text
    assert (data["job_id"], data["name"]) == (job_id, "holiday photos")
    assert data["launched_by"] == ("the person" if by is None else by)
    assert kept(store, job_id) == "holiday photos"
    assert jobs.summaries()[0]["name"] == "holiday photos"


@pytest.mark.parametrize("cleared", [None, "", "  "])
def test_null_or_an_empty_name_takes_the_name_away(use, store, jobs, clock, cleared):
    job_id = launched(jobs, clock, None, name="beach")

    _, data = use("rename_job", {"job_id": job_id, "name": cleared})

    assert data["name"] is None
    assert kept(store, job_id) is None


def test_a_name_of_200_characters_is_taken_and_one_of_201_refused(
    use, store, jobs, clock
):
    job_id = launched(jobs, clock, None)

    taken = use("rename_job", {"job_id": job_id, "name": "x" * 200})
    long = use("rename_job", {"job_id": job_id, "name": "y" * 201})

    assert taken[1]["name"] == "x" * 200
    assert long == ("name: String should have at most 200 characters", None)
    assert kept(store, job_id) == "x" * 200


@pytest.mark.parametrize(
    "name",
    [
        "beach\nphotos",
        "beach photos\n",
        "\u202ebeach",
        "\u061cbeach",
        "beach\u200e",
        "be\u200fach",
    ],
)
def test_a_name_that_is_not_one_line_is_refused(use, store, jobs, clock, name):
    job_id = launched(jobs, clock, None, name="beach")

    assert use("rename_job", {"job_id": job_id, "name": name}) == (
        f"name: {ONE_LINE}",
        None,
    )
    assert kept(store, job_id) == "beach"


def test_a_rename_without_a_name_is_refused_by_the_argument(use, jobs, clock):
    job_id = launched(jobs, clock, None)

    assert use("rename_job", {"job_id": job_id}) == (
        "rename_job needs the argument name",
        None,
    )


def test_a_job_being_deleted_is_not_renamed(use, store, jobs, clock):
    job_id = launched(jobs, clock, "helper", name="beach")
    jobs._jobs[job_id].deleting = True

    assert use("rename_job", {"job_id": job_id, "name": "photos"}) == (
        f"job {job_id} is being deleted",
        None,
    )
    assert kept(store, job_id) == "beach"


def test_a_job_that_is_not_there_is_not_renamed(use):
    assert use("rename_job", {"job_id": "20261117-000000-0000", "name": "x"}) == (
        "no job is named '20261117-000000-0000'",
        None,
    )


def test_a_program_that_ai_json_does_not_hold_renames_nothing(
    store, jobs, clock, calls
):
    job_id = launched(jobs, clock, None, name="beach")
    ai.remove(store, "other")

    with pytest.raises(Refusal) as through_jobs:
        jobs.rename(job_id, "photos", by="other")
    with pytest.raises(Refusal) as through_calls:
        calls.call("rename_job", {"job_id": job_id, "name": "photos"}, "other")

    for refused in (through_jobs, through_calls):
        assert (refused.value.status, refused.value.message) == (
            403,
            UNKNOWN.format("other"),
        )
    assert kept(store, job_id) == "beach"


def test_a_rename_launches_nothing_and_counts_against_no_limit(store, jobs, clock):
    ai.limit(store, "helper", per_minute=1, at_once=1)
    job_id = launched(jobs, clock, "helper")

    for name in ("one", "two", "three"):
        assert jobs.rename(job_id, name, by="helper")["name"] == name
    assert [summary["id"] for summary in jobs.summaries()] == [job_id]
