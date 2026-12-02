"""The server's real answers have the shapes the page is told, field by field."""

import json
from datetime import date
from pathlib import Path

import pytest
from conftest import Clock, Fake, tag_of
from pydantic import TypeAdapter, ValidationError
from starlette.testclient import TestClient
from test_job_routes import stream

from typantic import _names
from typantic.server import ai, answers
from typantic.server.ai_calls import Calls
from typantic.server.http import application
from typantic.server.jobs import Jobs, Launch
from typantic.server.store import Store
from typantic.server.tools import Tools

TOKEN = "vQ3kT9xLr2mWb7nY0sPq4Hc8"
SECRET = bytes(range(32))
"""The secret of the start the application is made for."""
NAME = f"{_names.PACKAGE}_3f1c9a0b5e27"
HELD = {"cookie": f"{NAME}={TOKEN}"}
SENT = {**HELD, "content-type": "application/json"}
STARTED = "started 1 2026-11-17T14:07:51Z node12 30211"
ENDED = "ended 1 2026-11-17T14:21:38Z 0"


@pytest.fixture(scope="module")
def tools():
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
def jobs(store, tools):
    fake = Fake(store.jobs)
    return Jobs(
        store, tools, kinds={"local": fake}, clock=Clock(), every=None, delete_wait=0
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


JSON_TYPES = {
    bool: "boolean",
    int: "number",
    float: "number",
    str: "string",
    type(None): "null",
}


def typed(value):
    """A JSON value with each of its scalars beside its JSON type.

    Python holds ``True == 1``; ``true`` and ``1`` compared so differ.
    """
    if isinstance(value, dict):
        return {key: typed(each) for key, each in value.items()}
    if isinstance(value, list):
        return [typed(each) for each in value]
    return JSON_TYPES[type(value)], value


def shaped(kind, answer):
    """The answer's bytes, read strictly as its type; JSON values back as they were.

    Strictly, as the page takes them: ``true`` is no number and ``1`` no
    boolean, at every place. A literal is read by equality, so ``1`` passes for
    ``Literal[True]`` and ``true`` for ``Literal[1]``; written back, each is of
    another JSON type than the answer's, and the two are compared with their
    JSON types.
    """
    adapter = TypeAdapter(kind)
    checked = adapter.validate_json(answer.content, strict=True)
    assert typed(adapter.dump_python(checked, mode="json")) == typed(answer.json())
    return answer.json()


class Said:
    """A piece of JSON as an answer carries it: its bytes, and their value."""

    def __init__(self, text):
        self.content = text.encode()

    def json(self):
        return json.loads(self.content)


SUMMARY = {
    "id": "20261119-140212-8c97",
    "run": 1,
    "name": None,
    "project": "default",
    "app": "imgtool",
    "words": ["resize"],
    "marks": [],
    "location": "here",
    "kind": "local",
    "scheduler_id": None,
    "state": "running",
    "message": "on login1 since 14:02",
    "launched": "2026-11-19T14:02:12Z",
    "by": None,
    "ended": None,
    "log_size": 0,
    "stop_asked": False,
}


@pytest.mark.parametrize("by", [None, "helper"])
def test_a_summary_has_its_shape_read_strictly(by):
    summary = {**SUMMARY, "by": by}

    assert shaped(answers.Summary, Said(json.dumps(summary))) == summary


@pytest.mark.parametrize(
    "wrong",
    [{"run": True}, {"log_size": False}, {"stop_asked": 1}, {"run": 1.0}, {"by": 1}],
    ids=[
        "true for a number",
        "false for a number",
        "1 for a boolean",
        "a float",
        "a number for a name",
    ],
)
def test_a_value_of_another_json_type_is_refused(wrong):
    with pytest.raises(ValidationError):
        shaped(answers.Summary, Said(json.dumps({**SUMMARY, **wrong})))


@pytest.mark.parametrize(
    ("kind", "document"),
    [
        (answers.Passed | answers.Problems, {"ok": 1, "notices": []}),
        (answers.Passed | answers.Problems, {"ok": 0, "problems": []}),
        (answers.Passed, {"ok": 1, "notices": []}),
        (answers.Problems, {"ok": 0, "problems": []}),
    ],
    ids=["1 for true", "0 for false", "1 for a pass's true", "0 for problems' false"],
)
def test_a_check_s_ok_of_another_json_type_is_refused(kind, document):
    with pytest.raises(AssertionError):
        shaped(kind, Said(json.dumps(document)))


def launched(client, key="k1", words=("resize",), given=None, **more):
    body = {
        **more,
        "key": key,
        "project": "default",
        "location": "here",
        "app": "imgtool",
        "words": list(words),
        "version": "1.2",
        "given": {"folder": "/data/lab"} if given is None else given,
    }
    return client.post("/api/jobs", headers=SENT, content=json.dumps(body))


def test_the_tools_and_the_projects_have_their_shapes(client):
    tools = shaped(answers.ToolList, client.get("/api/tools", headers=HELD))
    projects = shaped(answers.ProjectList, client.get("/api/projects", headers=HELD))

    assert "imgtool" in [tool["name"] for tool in tools["tools"]]
    assert "default" in projects["projects"]


def test_a_saved_and_a_deleted_project_have_their_shapes(client):
    project = {"roots": ["/data"], "locations": {"here": {"kind": "local"}}}
    saved = client.put("/api/projects/lab", headers=SENT, content=json.dumps(project))
    deleted = client.delete("/api/projects/lab", headers=SENT)

    assert shaped(answers.Saved, saved)["project"]["roots"] == ["/data"]
    assert shaped(answers.ProjectDeleted, deleted) == {"deleted": "lab"}


def test_a_launched_job_its_list_its_page_its_log_and_its_stop_have_their_shapes(
    client, store
):
    launch = shaped(answers.Launched, launched(client))
    job_id = launch["job"]["id"]
    (store.jobs / job_id / "job.log").write_text("a line\n", encoding="utf-8")

    listed = shaped(answers.JobList, client.get("/api/jobs", headers=HELD))
    page = shaped(answers.JobPage, client.get(f"/api/jobs/{job_id}", headers=HELD))
    log = shaped(answers.LogPiece, client.get(f"/api/jobs/{job_id}/log", headers=HELD))
    stopped = client.post(f"/api/jobs/{job_id}/stop", headers=SENT)
    listing = client.get(f"/api/files?job={job_id}&place=job", headers=HELD)

    assert [job["id"] for job in listed["jobs"]] == [job_id]
    assert page["record"]["id"] == job_id
    assert log["text"] == "a line\n"
    assert shaped(answers.Stopped, stopped)["job"]["stop_asked"] is True
    assert shaped(answers.Listing, listing)["place"] == "job"


def test_a_machine_listing_and_a_new_folder_have_their_shape(client):
    (Path.home() / "photos").mkdir(parents=True)
    (Path.home() / "notes.txt").write_text("north\n", encoding="utf-8")

    home = client.get("/api/browse", headers=HELD)
    filed = client.get(
        "/api/browse", params={"path": str(Path.home() / "notes.txt")}, headers=HELD
    )
    top = client.get("/api/browse", params={"path": "/"}, headers=HELD)
    made = client.post(
        "/api/folders",
        headers=SENT,
        content=json.dumps({"path": str(Path.home()), "name": "trips"}),
    )

    assert [
        entry["name"] for entry in shaped(answers.MachineListing, home)["entries"]
    ] == [
        "photos",
        "notes.txt",
    ]
    assert shaped(answers.MachineListing, filed)["file"] == "notes.txt"
    assert shaped(answers.MachineListing, top)["parent"] is None
    assert shaped(answers.MachineListing, made)["path"] == str(Path.home() / "trips")


def test_a_record_s_format_of_another_json_type_is_refused(client):
    job_id = launched(client).json()["job"]["id"]
    page = client.get(f"/api/jobs/{job_id}", headers=HELD).json()
    page["record"]["format"] = True

    with pytest.raises(AssertionError):
        shaped(answers.JobPage, Said(json.dumps(page)))


def test_the_stream_s_changes_have_their_shapes(tools, store, jobs):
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
    body = {
        "key": "k1",
        "project": "default",
        "location": "here",
        "app": "imgtool",
        "words": ["resize"],
        "version": "1.2",
        "given": {"folder": "/data/lab"},
    }

    def act():
        summary, _, _ = jobs.launch(Launch.model_validate(body), by=None)
        jobs.delete(summary["id"])

    _, pieces = stream(app, act, lambda pieces: len(pieces) == 3)

    told = [piece.removesuffix("\n\n").split("\n") for piece in pieces]
    kinds = [head.removeprefix("event: ") for head, _ in told]
    events = {"job": answers.Summary, "deleted": answers.JobDeleted}
    for kind, (_, data) in zip(kinds, told, strict=True):
        shaped(events[kind], Said(data.removeprefix("data: ")))
    assert kinds == ["job", "job", "deleted"]


def test_a_restarted_and_a_deleted_job_have_their_shapes(client, store, jobs):
    job_id = launched(client).json()["job"]["id"]
    (store.jobs / job_id / "job.status").write_text(
        f"{STARTED}\n{ENDED}\n", encoding="utf-8"
    )
    jobs.follow()
    body = json.dumps({"key": "k2", "version": "1.2", "overwrite": True})

    restarted = client.post(f"/api/jobs/{job_id}/restart", headers=SENT, content=body)
    deleted = client.delete(f"/api/jobs/{job_id}", headers=SENT)

    assert shaped(answers.Launched, restarted)["job"]["run"] == 2
    assert shaped(answers.DeletedJob, deleted)["id"] == job_id


@pytest.mark.parametrize("given", [{"folder": "/data", "width": 5}, {"width": "x"}])
def test_a_check_has_its_shape(client, given):
    body = json.dumps({"app": "imgtool", "words": ["resize"], "given": given})

    checked = client.post("/api/check", headers=SENT, content=body)

    shaped(answers.Passed | answers.Problems, checked)


def test_a_refusal_and_a_refusal_with_problems_have_their_shape(client):
    refused = client.get("/api/jobs/none", headers=HELD)
    problems = launched(client, given={"width": "x"})

    assert set(shaped(answers.Refused, refused)) == {"error"}
    assert shaped(answers.Refused, problems)["problems"]


def test_a_refusal_of_what_a_launch_would_replace_has_its_shape(client, tmp_path):
    (tmp_path / "out.txt").write_text("there\n", encoding="utf-8")
    given = {"folder": "/data/lab", "out": str(tmp_path / "out.txt")}

    answer = launched(client, given=given)
    replaced = launched(client, given=given, overwrite=True)

    assert answer.status_code == 409
    assert shaped(answers.Refused, answer) == {
        "error": f"the launch would replace what is there: out: the file "
        f"{tmp_path / 'out.txt'}",
        "replaced": [
            {
                "kind": "file",
                "setting": "out",
                "path": str(tmp_path / "out.txt"),
                "said": f"out: the file {tmp_path / 'out.txt'}",
            }
        ],
    }
    assert replaced.status_code == 201


def test_the_ai_programs_their_change_and_a_removal_have_their_shapes(client, store):
    ai.add(
        store,
        "helper",
        per_minute=6,
        at_once=4,
        today=date(2026, 11, 22),
        tag=tag_of("helper"),
    )
    ai.add(
        store,
        "other",
        per_minute=2,
        at_once=1,
        today=date(2026, 11, 20),
        tag=tag_of("other"),
    )

    listed = shaped(answers.AiProgramList, client.get("/api/ai", headers=HELD))
    changed = client.put(
        "/api/ai/other", headers=SENT, content=b'{"per_minute": 3, "at_once": 4}'
    )
    removed = client.delete("/api/ai/other", headers=HELD)

    assert [program["name"] for program in listed["programs"]] == ["helper", "other"]
    assert shaped(answers.AiProgram, changed) == {
        "name": "other",
        "per_minute": 3,
        "at_once": 4,
        "added": "2026-11-20",
        "key": ai.key(SECRET, "other", tag_of("other")),
    }
    assert shaped(answers.AiProgramRemoved, removed) == {
        "removed": "other",
        "said": "Removed the AI program other.",
    }
