"""The projects over HTTP: listed, saved and deleted."""

import json
import threading
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from typantic import _names
from typantic.server.ai_calls import Calls
from typantic.server.http import application
from typantic.server.jobs import Jobs
from typantic.server.store import (
    NAMED,
    Container,
    Local,
    Pbs,
    Slurm,
    Ssh,
    Store,
)
from typantic.server.tools import Tools

TOKEN = "vQ3kT9xLr2mWb7nY0sPq4Hc8"
SECRET = bytes(range(32))
"""The secret of the start the application is made for."""
NAME = f"{_names.PACKAGE}_3f1c9a0b5e27"
"""The name of the cookie the application is given."""
HELD = {"cookie": f"{NAME}={TOKEN}"}
KINDS_FILE = Path(__file__).parents[2] / "web" / "test" / "kinds.json"
"""The kinds' schemas the page's tests read, as ``GET /api/projects`` answers them."""


@pytest.fixture(scope="module")
def tools():
    """The tools installed beside the tests, described once for the module."""
    return Tools()


@pytest.fixture
def store(tmp_path, monkeypatch, job):
    monkeypatch.setenv("HOME", "/home/ana")
    made = Store(tmp_path / "store")
    made.projects.mkdir(parents=True)
    made.jobs.mkdir()
    made.write_default()
    for job_id, project in [("j1", "lab"), ("j2", "lab"), ("j3", "other")]:
        job(made.jobs, job_id, project=project)
    return made


@pytest.fixture
def client(tools, store):
    jobs = Jobs(store, tools, every=None)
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


def put(client, name, body):
    content = body if isinstance(body, bytes) else json.dumps(body).encode()
    headers = {**HELD, "content-type": "application/json"}
    return client.put(f"/api/projects/{name}", headers=headers, content=content)


def test_the_projects_are_listed_with_those_refused_and_every_kind_s_schema(
    client, store
):
    (store.projects / "broken.json").write_text("{", encoding="utf-8")
    (store.projects / "lab.json").write_text(
        '{"roots": ["/data/lab/"], "locations": {"here": {"kind": "local"}}}',
        encoding="utf-8",
    )

    answer = client.get("/api/projects", headers=HELD)

    assert answer.status_code == 200
    assert answer.json() == {
        "projects": {
            "default": {
                "format": 1,
                "roots": ["/home/ana"],
                "locations": {"here": {"kind": "local", "setup": []}},
                "defaults": {},
                "ai_destructive": False,
            },
            "lab": {
                "format": 1,
                "roots": ["/data/lab"],
                "locations": {"here": {"kind": "local", "setup": []}},
                "defaults": {},
                "ai_destructive": False,
            },
        },
        "refused": {"broken": "no JSON document"},
        "kinds": {
            "local": Local.model_json_schema(),
            "ssh": Ssh.model_json_schema(),
            "container": Container.model_json_schema(),
            "slurm": Slurm.model_json_schema(),
            "pbs": Pbs.model_json_schema(),
        },
    }
    assert list(answer.json()["kinds"]) == ["local", "ssh", "container", "slurm", "pbs"]


def test_the_page_s_tests_read_the_kinds_as_the_listing_answers_them(client):
    answer = client.get("/api/projects", headers=HELD)

    written = json.loads(KINDS_FILE.read_text(encoding="utf-8"))
    assert written == answer.json()["kinds"]
    assert list(written) == list(answer.json()["kinds"])


def test_a_project_is_saved_and_answered_as_written(client, store):
    body = {
        "roots": ["/tmp"],
        "locations": {
            "gpu": {
                "kind": "slurm",
                "partition": "gpu",
                "time_minutes": 120,
                "setup": [". /etc/profile.d/modules.sh", "module load cuda"],
            },
            "here": {"kind": "local"},
        },
        "defaults": {"imgtool resize": {"width": 1024}},
    }

    answer = put(client, "lab", body)

    written = json.loads((store.projects / "lab.json").read_text(encoding="utf-8"))
    assert answer.status_code == 200
    assert answer.json() == {"name": "lab", "project": written}
    assert written["locations"]["gpu"] == {
        "partition": "gpu",
        "cpus": None,
        "gpus": None,
        "mem": None,
        "time_minutes": 120,
        "extra": [],
        "setup": [". /etc/profile.d/modules.sh", "module load cuda"],
        "kind": "slurm",
    }
    assert written["defaults"] == {"imgtool resize": {"width": 1024}}
    listed = client.get("/api/projects", headers=HELD).json()
    assert listed["projects"]["lab"] == written


def test_a_project_s_switch_for_ai_programs_is_saved_listed_and_off_unless_on(
    client, store
):
    body = {"locations": {"here": {"kind": "local"}}, "ai_destructive": True}

    saved = put(client, "holiday", body)
    unset = put(client, "plain", {"locations": {"here": {"kind": "local"}}})
    listed = client.get("/api/projects", headers=HELD).json()["projects"]

    assert saved.json() == {
        "name": "holiday",
        "project": {
            "format": 1,
            "roots": [],
            "locations": {"here": {"kind": "local", "setup": []}},
            "defaults": {},
            "ai_destructive": True,
        },
    }
    assert unset.json()["project"]["ai_destructive"] is False
    assert [listed[name]["ai_destructive"] for name in listed] == [False, True, False]
    file = json.loads((store.projects / "holiday.json").read_text(encoding="utf-8"))
    assert file["ai_destructive"] is True


def test_a_project_s_defaults_are_checked_against_the_installed_tools(client):
    body = {
        "locations": {"here": {"kind": "local"}},
        "defaults": {
            "imgtool rezise": {},
            "imgtool resize": {"widht": 1},
            "imgtool upload": {"token": "t0k3n"},
        },
    }

    answer = put(client, "lab", body)

    assert answer.status_code == 422
    assert answer.json() == {
        "error": "the project is refused",
        "problems": [
            {
                "path": ["defaults", "imgtool rezise"],
                "kind": "unknown_command",
                "message": "no tool command is named 'imgtool rezise'",
            },
            {
                "path": ["defaults", "imgtool resize", "widht"],
                "kind": "unknown_key",
                "message": "no setting is read under this key",
            },
            {
                "path": ["defaults", "imgtool upload", "token"],
                "kind": "secret",
                "message": "a secret has no default here",
            },
        ],
    }


@pytest.mark.parametrize(
    ("body", "problems"),
    [
        (
            {"locations": {"x": {"kind": "lxc"}}},
            [
                {
                    "path": ["locations", "x"],
                    "kind": "union_tag_invalid",
                    "message": "Input tag 'lxc' found using 'kind' does not match "
                    "any of the expected tags: 'local', 'ssh', 'container', "
                    "'slurm', 'pbs'",
                }
            ],
        ),
        (
            [],
            [
                {
                    "path": [],
                    "kind": "model_type",
                    "message": "Input should be a valid dictionary or instance of "
                    "Project",
                }
            ],
        ),
    ],
)
def test_a_project_s_body_of_another_shape_is_refused_with_422(client, body, problems):
    answer = put(client, "lab", body)

    assert answer.status_code == 422
    assert answer.json() == {"error": "the project is refused", "problems": problems}


NO_JSON = "the request body is no JSON document"


@pytest.mark.parametrize(
    ("name", "body", "refused"),
    [
        ("a%20b", {"locations": {"here": {"kind": "local"}}}, (400, NAMED)),
        ("lab", b"{", (400, NO_JSON)),
        ("lab", b"[NaN]", (400, NO_JSON)),
    ],
)
def test_a_save_with_a_name_or_a_body_the_server_cannot_read_is_refused_with_400(
    client, store, name, body, refused
):
    answer = put(client, name, body)

    status, message = refused
    assert (answer.status_code, answer.json()) == (status, {"error": message})
    assert [path.name for path in store.projects.iterdir()] == ["default.json"]


def test_a_project_is_deleted_once(client, store):
    put(client, "spare", {"locations": {"here": {"kind": "local"}}})

    deleted = client.delete("/api/projects/spare", headers=HELD)
    again = client.delete("/api/projects/spare", headers=HELD)

    assert (deleted.status_code, deleted.json()) == (200, {"deleted": "spare"})
    assert (again.status_code, again.json()) == (
        404,
        {"error": "no project is named 'spare'"},
    )
    assert not (store.projects / "spare.json").exists()


@pytest.mark.parametrize(
    ("name", "status", "message"),
    [
        ("default", 409, "the default project is kept; change it instead"),
        ("lab", 409, "project lab has 2 jobs; delete them first"),
        ("other", 409, "project other has 1 job; delete them first"),
        ("a%20b", 400, NAMED),
    ],
)
def test_a_delete_of_the_default_or_of_a_project_with_jobs_is_refused(
    client, store, name, status, message
):
    for named in ("lab", "other"):
        put(client, named, {"locations": {"here": {"kind": "local"}}})

    answer = client.delete(f"/api/projects/{name}", headers=HELD)

    assert (answer.status_code, answer.json()) == (status, {"error": message})
    assert len(list(store.projects.iterdir())) == 3


def test_http_delete_project_returns_409_while_launch_is_in_flight(
    tools, store, monkeypatch
):
    jobs = Jobs(store, tools, every=None)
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
    entered = threading.Event()
    release = threading.Event()
    real_prepare = jobs._prepare

    def slow_prepare(req, *args, **kwargs):
        if req.project == "spare":
            entered.set()
            assert release.wait(10.0)
        return real_prepare(req, *args, **kwargs)

    monkeypatch.setattr(jobs, "_prepare", slow_prepare)
    with TestClient(made, base_url="http://127.0.0.1:8800") as opened:
        put(opened, "spare", {"locations": {"here": {"kind": "local"}}})
        launched = []

        def start_launch():
            launched.append(
                opened.post(
                    "/api/jobs",
                    headers={**HELD, "content-type": "application/json"},
                    json={
                        "key": "sp-http",
                        "project": "spare",
                        "location": "here",
                        "app": "imgtool",
                        "words": ["wait"],
                        "version": "1.2",
                        "given": {"seconds": 0},
                    },
                )
            )

        thread = threading.Thread(target=start_launch)
        thread.start()
        assert entered.wait(10.0)
        answer = opened.delete("/api/projects/spare", headers=HELD)
        release.set()
        thread.join(10.0)

    assert answer.status_code == 409
    assert "launch under way" in answer.json()["error"]
    assert (store.projects / "spare.json").exists()
    assert launched[0].status_code == 201
