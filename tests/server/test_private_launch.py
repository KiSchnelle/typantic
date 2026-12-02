"""An AI program checks settings and launches jobs, a project's usual values filled."""

import json
import threading
from importlib import metadata

import pytest
from conftest import Clock, Fake, programs
from starlette.testclient import TestClient

from typantic import _names
from typantic.server.ai_calls import Calls
from typantic.server.http import private_application
from typantic.server.jobs import Jobs
from typantic.server.store import Store
from typantic.server.tools import Tools

VERSION = metadata.version(_names.PACKAGE)
WIDTH = "Input should be greater than or equal to 100"
DROPPED = (
    'quality is dropped: it counts only when format is "jpeg", and format is "png"'
)


@pytest.fixture(scope="module")
def tools():
    """The tools installed beside the tests, described once for the module."""
    return Tools()


def project(store, name, **document):
    (store.projects / f"{name}.json").write_text(json.dumps(document), "utf-8")


@pytest.fixture
def store(tmp_path, monkeypatch):
    """A store with holiday's usual values, small's wrong one, and helper."""
    monkeypatch.setenv("HOME", "/home/ana")
    made = Store(tmp_path / "store")
    made.projects.mkdir(parents=True)
    made.jobs.mkdir()
    made.write_default()
    project(
        made,
        "holiday",
        roots=["/home/ana/photos"],
        locations={"here": {"kind": "local"}, "gpu": {"kind": "slurm"}},
        defaults={
            "imgtool resize": {"width": 1024},
            "formtool export": {"quality": 80},
        },
    )
    project(
        made,
        "small",
        locations={"here": {"kind": "local"}},
        defaults={"imgtool resize": {"width": 50}},
    )
    programs(made, "helper")
    return made


@pytest.fixture
def fake(store):
    return Fake(store.jobs)


@pytest.fixture
def client(tools, store, fake):
    jobs = Jobs(
        store, tools, kinds={"local": fake, "slurm": fake}, clock=Clock(), every=None
    )
    calls = Calls(tools, store, jobs, port=8800)
    with TestClient(
        private_application(calls, jobs, closing=threading.Event())
    ) as made:
        yield made


def call(client, tool, arguments):
    document = {
        "version": VERSION,
        "caller": "helper",
        "tool": tool,
        "arguments": arguments,
    }
    return client.post("/call", json=document)


def data(answer):
    assert answer.status_code == 200, answer.text
    return answer.json()["data"]


def refused(answer):
    found = answer.json()
    assert found["text"].splitlines()[0] == found["error"]
    return answer.status_code, found


def test_check_settings_fills_the_project_s_usual_values_and_shows_what_it_checked(
    client,
):
    found = data(
        call(
            client,
            "check_settings",
            {
                "command": "imgtool resize",
                "project": "holiday",
                "settings": {"folder": "/home/ana/photos/trip"},
            },
        )
    )

    assert found == {
        "command": "imgtool resize",
        "project": "holiday",
        "settings": {"folder": "/home/ana/photos/trip", "width": 1024},
        "from_usual_values": ["width"],
        "ok": True,
        "notices": [],
    }


def test_check_settings_is_in_project_default_unless_one_is_named(client):
    found = data(
        call(client, "check_settings", {"command": "imgtool resize", "settings": {}})
    )

    assert found == {
        "command": "imgtool resize",
        "project": "default",
        "settings": {},
        "from_usual_values": [],
        "ok": False,
        "problems": [
            {"setting": "folder", "message": "Field required", "usual_value": False}
        ],
    }


def test_check_settings_says_which_problem_lies_at_a_usual_value(client):
    given = {"folder": "/f"}
    usual = data(
        call(
            client,
            "check_settings",
            {"command": "imgtool resize", "project": "small", "settings": given},
        )
    )
    typed = data(
        call(
            client,
            "check_settings",
            {
                "command": "imgtool resize",
                "project": "holiday",
                "settings": {**given, "width": 50},
            },
        )
    )

    assert usual["problems"] == [
        {"setting": "width", "message": WIDTH, "usual_value": True}
    ]
    assert typed["problems"] == [
        {"setting": "width", "message": WIDTH, "usual_value": False}
    ]
    assert typed["from_usual_values"] == []


def test_check_settings_answers_the_tool_s_notices_by_their_settings(client):
    found = data(
        call(
            client,
            "check_settings",
            {
                "command": "formtool export",
                "project": "holiday",
                "settings": {"picture": "/p.png", "quality": 70},
            },
        )
    )

    assert found["notices"] == [{"setting": "quality", "message": DROPPED}]
    assert found["from_usual_values"] == []


def test_check_settings_says_each_alternative_of_a_dropped_settings_rule(client):
    found = data(
        call(
            client,
            "check_settings",
            {
                "command": "formtool export",
                "settings": {
                    "picture": "/p.png",
                    "format": "jpeg",
                    "compress": False,
                    "strip": True,
                    "effort": 2,
                },
            },
        )
    )

    assert found["notices"] == [
        {
            "setting": "strip",
            "message": (
                'strip is dropped: it counts only when format is "svg", or when '
                'compress is true; format is "jpeg", and compress is false'
            ),
        },
        {
            "setting": "effort",
            "message": (
                'effort is dropped: it counts only when format is "png", and format '
                'is "jpeg"'
            ),
        },
    ]


@pytest.mark.parametrize(
    ("given", "filled"),
    [
        ({"picture": "/p.png"}, []),
        ({"picture": "/p.png", "format": "jpeg"}, ["quality"]),
    ],
)
def test_a_usual_value_fills_a_setting_only_where_it_counts(client, given, filled):
    found = data(
        call(
            client,
            "check_settings",
            {"command": "formtool export", "project": "holiday", "settings": given},
        )
    )

    assert found["from_usual_values"] == filled
    assert ("quality" in found["settings"]) is bool(filled)


def test_a_required_nested_model_in_which_nothing_is_set_is_sent_as_the_page_sends(
    client, store
):
    checked = data(call(client, "check_settings", {"command": "formtool fetch"}))
    launched = data(
        call(client, "launch_job", {"command": "formtool fetch", "key": "k1"})
    )

    job_id = launched["job"]["job_id"]
    settings = json.loads((store.jobs / job_id / "job.settings.json").read_text())
    assert checked == {
        "command": "formtool fetch",
        "project": "default",
        "settings": {"store": {}},
        "from_usual_values": [],
        "ok": True,
        "notices": [],
    }
    assert (launched["settings"], launched["from_usual_values"]) == (
        {"store": {}},
        [],
    )
    assert settings == {"store": {}}


def test_a_usual_value_at_a_setting_that_cannot_be_set_is_neither_filled_nor_shown(
    client, store
):
    project(
        store,
        "trip",
        locations={"here": {"kind": "local"}},
        defaults={"formtool order": {"rule": "upper", "words": ["b", "a"]}},
    )
    arguments = {"command": "formtool order", "project": "trip"}

    described = data(call(client, "describe_command", arguments))
    checked = data(call(client, "check_settings", arguments))
    launched = data(call(client, "launch_job", {**arguments, "key": "k1"}))

    assert described["usual_values"] == {"words": ["b", "a"]}
    assert (checked["ok"], checked["settings"], checked["from_usual_values"]) == (
        True,
        {"words": ["b", "a"]},
        ["words"],
    )
    assert launched["settings"] == {"words": ["b", "a"]}


def test_a_problem_of_settings_that_are_one_value_names_no_setting(client):
    found = data(
        call(
            client,
            "check_settings",
            {"command": "formtool total", "settings": {"value": ["a"]}},
        )
    )

    assert found["settings"] == ["a"]
    assert found["problems"] == [
        {
            "setting": "",
            "message": "Input should be a valid integer, unable to parse string as an "
            "integer",
            "usual_value": False,
        }
    ]


def test_check_settings_refuses_a_secret_as_the_page_s_check_does(client):
    answer = call(
        client,
        "check_settings",
        {"command": "imgtool upload", "settings": {"folder": "/f", "token": "t0k"}},
    )

    assert refused(answer) == (
        400,
        {
            "error": "token: a secret does not pass through the server; the job "
            "reads it from IMGTOOL_TOKEN where it runs",
            "text": "token: a secret does not pass through the server; the job reads "
            "it from IMGTOOL_TOKEN where it runs",
        },
    )


def launch(client, **arguments):
    return call(client, "launch_job", {"command": "imgtool resize", **arguments})


def test_launch_job_launches_at_the_project_s_first_location_with_its_usual_values(
    client, store, fake
):
    found = data(
        launch(
            client,
            key="trip-640",
            project="holiday",
            settings={"folder": "/home/ana/photos/trip"},
            name="beach photos",
        )
    )

    job_id = found["job"]["job_id"]
    settings = json.loads((store.jobs / job_id / "job.settings.json").read_text())
    record = json.loads((store.jobs / job_id / "job.json").read_text())
    assert found == {
        "said": f"launched job {job_id}; follow it with get_job",
        "existing": False,
        "job": {
            "job_id": job_id,
            "name": "beach photos",
            "command": "imgtool resize",
            "project": "holiday",
            "location": "here",
            "state": "queued",
            "message": found["job"]["message"],
            "final": False,
            "runs_until_stopped": False,
            "launched_by": "helper",
            "launched": "2026-11-17T14:05:09Z",
            "ended": None,
        },
        "location": {"location": "here", "changed": {}},
        "settings": {"folder": "/home/ana/photos/trip", "width": 1024},
        "from_usual_values": ["width"],
        "notices": [],
        "page": f"http://127.0.0.1:8800/#/job/{job_id}",
    }
    assert settings == {"folder": "/home/ana/photos/trip", "width": 1024}
    assert (record["by"], record["version"], record["location"]) == (
        "helper",
        "1.2",
        {"name": "here", "kind": "local", "setup": []},
    )
    assert len(fake.started) == 1


def test_a_launch_repeated_with_its_key_answers_its_job_and_starts_nothing(
    client, fake
):
    first = data(launch(client, key="trip-640", settings={"folder": "/f"}))
    again = data(launch(client, key="trip-640", settings={"folder": "/f"}))

    job_id = first["job"]["job_id"]
    assert again["existing"] is True
    assert again["said"] == (
        f"the key trip-640 launched job {job_id} at 2026-11-17T14:05:09Z; nothing "
        "new was started"
    )
    assert again["job"]["job_id"] == job_id
    assert again["notices"] == []
    assert len(fake.started) == 1


def test_a_launch_runs_at_the_location_named_and_its_notices_are_told(client):
    found = data(
        call(
            client,
            "launch_job",
            {
                "command": "formtool export",
                "key": "k1",
                "project": "holiday",
                "location": "gpu",
                "settings": {"picture": "/p.png", "quality": 70},
            },
        )
    )

    assert found["job"]["location"] == "gpu"
    assert found["notices"] == [{"setting": "quality", "message": DROPPED}]


def test_a_launch_the_tool_refuses_tells_its_problems_and_which_are_usual_values(
    client, store
):
    answer = launch(client, key="k1", project="small", settings={"folder": "/f"})

    assert refused(answer) == (
        422,
        {
            "error": "the tool refuses these settings",
            "text": f"the tool refuses these settings\n  width (usual value of small): "
            f"{WIDTH}",
            "problems": [{"setting": "width", "message": WIDTH, "usual_value": True}],
        },
    )
    assert list(store.jobs.iterdir()) == []


def test_a_launch_of_settings_that_are_one_value_tells_its_problem_alone(client):
    answer = call(
        client,
        "launch_job",
        {
            "command": "formtool total",
            "key": "k1",
            "settings": {"value": [1, "a", "b"]},
        },
    )

    status, found = refused(answer)
    message = "Input should be a valid integer, unable to parse string as an integer"
    assert status == 422
    assert found["text"] == (
        f"the tool refuses these settings\n  {message}\n  {message}"
    )


AS_OBJECT = (
    "settings: give the settings as a JSON object under the names describe_command "
    'gives, such as {"width": 320}'
)
ONE_VALUE = 'formtool total\'s settings are one value: give it as {"value": …}'
TOOLS = pytest.mark.parametrize("tool", ["check_settings", "launch_job"])


def given_to(tool, command, settings, key="k1"):
    """The arguments of a check, or of a launch with its key."""
    arguments = {"command": command, "settings": settings}
    if tool == "launch_job":
        arguments["key"] = key
    return arguments


def test_settings_as_a_text_that_spells_an_object_are_checked_as_the_object(client):
    given = {"folder": "/home/ana/photos/trip", "out": '{"a": 1}'}
    asked = {"command": "imgtool resize", "project": "holiday"}

    found = data(call(client, "check_settings", {**asked, "settings": given}))
    again = data(
        call(client, "check_settings", {**asked, "settings": json.dumps(given)})
    )

    assert again == found
    assert (found["ok"], found["settings"]) == (True, {**given, "width": 1024})


def test_settings_as_a_text_that_spells_an_object_are_launched_as_the_object(
    client, store
):
    given = {"folder": "/home/ana/photos/trip", "out": '{"a": 1}'}
    asked = {"command": "imgtool resize", "project": "holiday"}

    found = data(call(client, "launch_job", {**asked, "key": "k1", "settings": given}))
    again = data(
        call(
            client,
            "launch_job",
            {**asked, "key": "k2", "settings": json.dumps(given)},
        )
    )

    shown = ("existing", "settings", "from_usual_values", "notices")
    assert {key: again[key] for key in shown} == {key: found[key] for key in shown}
    assert found["settings"] == {**given, "width": 1024}
    held = json.loads(
        (store.jobs / again["job"]["job_id"] / "job.settings.json").read_text()
    )
    assert held == found["settings"]


@pytest.mark.parametrize(
    "given",
    [
        pytest.param("folder=/f", id="a text that is no JSON"),
        pytest.param('["/f"]', id="a text that spells a list"),
        pytest.param(["/f"], id="a list"),
        pytest.param(5, id="a number"),
        pytest.param(None, id="null"),
    ],
)
@TOOLS
def test_settings_that_are_no_object_are_refused_and_nothing_is_launched(
    client, store, fake, tool, given
):
    answer = call(client, tool, given_to(tool, "imgtool resize", given))

    assert refused(answer) == (400, {"error": AS_OBJECT, "text": AS_OBJECT})
    assert list(store.jobs.iterdir()) == []
    assert fake.started == []


def test_the_one_value_is_given_as_value_checked_and_launched_as_the_value(
    client, store
):
    given = {"value": [1, 2]}

    checked, launched = (
        data(call(client, tool, given_to(tool, "formtool total", given)))
        for tool in ("check_settings", "launch_job")
    )

    job_id = launched["job"]["job_id"]
    held = json.loads((store.jobs / job_id / "job.settings.json").read_text())
    assert (checked["ok"], checked["settings"], checked["from_usual_values"]) == (
        True,
        [1, 2],
        [],
    )
    assert (launched["settings"], held) == ([1, 2], [1, 2])


@pytest.mark.parametrize(
    ("given", "message"),
    [
        pytest.param([1, 2], AS_OBJECT, id="the bare value"),
        pytest.param({"value": [1], "other": 2}, ONE_VALUE, id="a second key"),
        pytest.param({"values": [1]}, ONE_VALUE, id="another key"),
        pytest.param({}, ONE_VALUE, id="nothing"),
    ],
)
@TOOLS
def test_the_one_value_given_otherwise_is_refused_in_its_sentence(
    client, store, tool, given, message
):
    answer = call(client, tool, given_to(tool, "formtool total", given))

    assert refused(answer) == (400, {"error": message, "text": message})
    assert list(store.jobs.iterdir()) == []


@TOOLS
def test_a_command_that_is_not_there_answers_its_own_refusal_first(client, tool):
    answer = call(client, tool, given_to(tool, "formtool totals", {"x": 1}))

    assert refused(answer) == (
        404,
        {
            "error": "formtool has no command 'totals'; its commands: train, clear "
            "out, report, fill, export, pack, draw, connect, send, fetch, order, "
            "tune, total",
            "text": "formtool has no command 'totals'; its commands: train, clear "
            "out, report, fill, export, pack, draw, connect, send, fetch, order, "
            "tune, total",
        },
    )


@pytest.mark.parametrize(
    ("arguments", "status", "message"),
    [
        (
            {"location": "nope"},
            404,
            "project default has no location named 'nope'",
        ),
        ({"project": "nope"}, 404, "no project is named 'nope'"),
        (
            {"command": "formtool clear out", "settings": {"folder": "/f"}},
            403,
            (
                "formtool clear out is marked destructive; AI programs may not run "
                "destructive commands in project default until a person allows it in "
                "the project's settings"
            ),
        ),
        (
            {"location_changes": {"partition": "big"}},
            403,
            (
                "location here: an AI program changes only partition, cpus, gpus, mem "
                "and time_minutes, of a slurm or pbs location, for one job; a "
                "location's command lines are the person's"
            ),
        ),
        ({"key": ""}, 400, "key: String should have at least 1 character"),
        (
            {"name": "beach\u2028photos"},
            400,
            (
                "name: a job's name is one line, without a line break, a tab, "
                "another control character or a character that reorders text"
            ),
        ),
    ],
)
def test_a_launch_is_refused_with_the_operation_s_own_sentence(
    client, arguments, status, message
):
    answer = launch(client, **{"key": "k1", "settings": {"folder": "/f"}, **arguments})

    assert refused(answer) == (status, {"error": message, "text": message})


def test_a_launch_past_the_limits_is_refused_with_their_sentence(client, store):
    programs(store, "eager", per_minute=1)
    document = {
        "version": VERSION,
        "caller": "eager",
        "tool": "launch_job",
        "arguments": {"command": "imgtool fail", "key": "k1"},
    }

    first = client.post("/call", json=document)
    second = client.post(
        "/call",
        json={**document, "arguments": {"command": "imgtool fail", "key": "k2"}},
    )

    message = (
        "eager has launched 1 job in the last minute, its limit; try again in 60 s"
    )
    assert first.status_code == 200
    assert refused(second) == (429, {"error": message, "text": message})


def test_a_launch_that_would_replace_what_exists_follows_the_project_s_switch(
    client, store, tmp_path
):
    out = tmp_path / "out.txt"
    out.write_text("there\n", encoding="utf-8")
    arguments = {
        "command": "imgtool resize",
        "key": "r1",
        "project": "holiday",
        "settings": {"folder": "/home/ana/photos/trip", "out": str(out)},
    }
    what = f"the launch would replace what is there: out: the file {out}"

    off = refused(call(client, "launch_job", arguments))
    off_with = refused(call(client, "launch_job", {**arguments, "overwrite": True}))
    saved = json.loads((store.projects / "holiday.json").read_bytes())
    project(store, "holiday", **saved, ai_destructive=True)
    on = refused(call(client, "launch_job", arguments))
    on_with = data(call(client, "launch_job", {**arguments, "overwrite": True}))

    switch = (
        f"{what}; AI programs may not replace what exists in project holiday until "
        "a person allows it in the project's settings"
    )
    asked = f"{what}; launch_job with overwrite: true replaces it"
    assert off == off_with == (403, {"error": switch, "text": switch})
    assert on == (409, {"error": asked, "text": asked})
    assert on_with["job"]["launched_by"] == "helper"
