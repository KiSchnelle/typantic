"""The store: the run locations' settings, projects as files, the job folders."""

import errno
import json
import os
import stat
import threading
from datetime import UTC, datetime
from typing import Annotated

import imgtool
import pytest
from conftest import RECORD, held_by_another
from pydantic import (
    AliasPath,
    BaseModel,
    Field,
    RootModel,
    TypeAdapter,
    ValidationError,
)

from typantic.description import describe
from typantic.server import store as storing
from typantic.server.store import (
    KINDS,
    NAMED,
    Container,
    Local,
    Location,
    Pbs,
    Project,
    Record,
    Slurm,
    Ssh,
    Store,
)
from typantic.server.tools import Refusal, Tool

LOCATION = TypeAdapter(Location)


def errors(validate, value):
    """Each error of a value that does not validate: its location and its kind."""
    with pytest.raises(ValidationError) as raised:
        validate(value)
    return [(found["loc"], found["type"]) for found in raised.value.errors()]


def listed(folder):
    return sorted(path.name for path in folder.iterdir())


@pytest.fixture
def store(tmp_path):
    made = Store(tmp_path / "store")
    made.projects.mkdir(parents=True)
    made.jobs.mkdir()
    return made


SLURM = {
    "kind": "slurm",
    "partition": "gpu",
    "cpus": 8,
    "gpus": 1,
    "mem": "32G",
    "time_minutes": 120,
    "extra": ["--account=lab"],
}
PBS = {
    "kind": "pbs",
    "partition": "gpuq",
    "cpus": 8,
    "gpus": 1,
    "mem": "32gb",
    "time_minutes": 120,
    "extra": ["-A lab"],
}


@pytest.mark.parametrize(
    ("settings", "model"),
    [
        ({"kind": "local"}, Local),
        ({"kind": "ssh", "host": "gpu1"}, Ssh),
        ({"kind": "ssh", "host": "ana@gpu1.cluster.example"}, Ssh),
        ({"kind": "ssh", "host": "_gpu-1"}, Ssh),
        (
            {"kind": "container", "engine": "docker", "image": "ghcr.io/ana/i:1.2"},
            Container,
        ),
        ({"kind": "container", "engine": "podman", "image": "imgtool"}, Container),
        (
            {"kind": "container", "engine": "apptainer", "image": "/data/i-1.2.sif"},
            Container,
        ),
        (
            {"kind": "container", "engine": "apptainer", "image": "docker://i:1"},
            Container,
        ),
        (SLURM, Slurm),
        (PBS, Pbs),
        ({"kind": "slurm", "gpus": 0, "extra": [""]}, Slurm),
        *(
            (
                {
                    **settings,
                    "setup": [". /etc/profile.d/modules.sh", "module load cuda"],
                },
                model,
            )
            for settings, model in [
                ({"kind": "local"}, Local),
                ({"kind": "ssh", "host": "gpu1"}, Ssh),
                (SLURM, Slurm),
                (PBS, Pbs),
            ]
        ),
    ],
)
def test_each_kind_of_location_takes_its_settings(settings, model):
    location = LOCATION.validate_python(settings)

    assert type(location) is model
    assert KINDS[settings["kind"]] is model
    assert {**location.model_dump(), **settings} == location.model_dump()


def test_a_batch_request_sets_nothing_it_is_not_given():
    location = LOCATION.validate_python({"kind": "pbs"})

    assert location.model_dump() == {
        "partition": None,
        "cpus": None,
        "gpus": None,
        "mem": None,
        "time_minutes": None,
        "extra": [],
        "setup": [],
        "kind": "pbs",
    }


def test_the_kinds_are_the_five_locations_in_their_order():
    assert list(KINDS) == ["local", "ssh", "container", "slurm", "pbs"]


@pytest.mark.parametrize(
    ("settings", "refused"),
    [
        ({"kind": "lxc"}, [((), "union_tag_invalid")]),
        ({}, [((), "union_tag_not_found")]),
        ({"kind": "local", "host": "x"}, [(("local", "host"), "extra_forbidden")]),
        ({"kind": "ssh"}, [(("ssh", "host"), "missing")]),
        *(
            (
                {"kind": "ssh", "host": host},
                [(("ssh", "host"), "string_pattern_mismatch")],
            )
            for host in [
                "-oProxyCommand=sh",
                "-Jjump.example",
                "-v",
                "gpu 1",
                "gpu1;id",
                "",
                "gpu1\n",
                ".x",
            ]
        ),
        (
            {"kind": "container", "engine": "lxc", "image": "i"},
            [(("container", "engine"), "literal_error")],
        ),
        *(
            (
                {"kind": "container", "engine": "docker", "image": image},
                [(("container", "image"), "string_pattern_mismatch")],
            )
            for image in ["-v/:/x", "i 1", "", "i\n", " i"]
        ),
        *(
            (
                {"kind": "slurm", key: value},
                [(("slurm", key), "string_pattern_mismatch")],
            )
            for key in ["partition", "mem"]
            for value in ["gpu x", "gpu#1", "gpu\n", "", "#"]
        ),
        ({"kind": "slurm", "cpus": 0}, [(("slurm", "cpus"), "greater_than_equal")]),
        ({"kind": "slurm", "gpus": -1}, [(("slurm", "gpus"), "greater_than_equal")]),
        (
            {"kind": "slurm", "time_minutes": 0},
            [(("slurm", "time_minutes"), "greater_than_equal")],
        ),
        (
            {"kind": "slurm", "extra": ["--a", "x\ny", "x\ry"]},
            [
                (("slurm", "extra", 1), "string_pattern_mismatch"),
                (("slurm", "extra", 2), "string_pattern_mismatch"),
            ],
        ),
        (
            {"kind": "slurm", "account": "a"},
            [(("slurm", "account"), "extra_forbidden")],
        ),
        ({"kind": "pbs", "cpus": 0}, [(("pbs", "cpus"), "greater_than_equal")]),
        *(
            (
                {**settings, "setup": ["module load cuda", "", "a\nb", "a\rb"]},
                [
                    ((kind, "setup", 1), "string_too_short"),
                    ((kind, "setup", 2), "string_pattern_mismatch"),
                    ((kind, "setup", 3), "string_pattern_mismatch"),
                ],
            )
            for kind, settings in [
                ("local", {"kind": "local"}),
                ("ssh", {"kind": "ssh", "host": "gpu1"}),
                ("slurm", {"kind": "slurm"}),
                ("pbs", {"kind": "pbs"}),
            ]
        ),
        (
            {"kind": "container", "engine": "docker", "image": "i", "setup": []},
            [(("container", "setup"), "extra_forbidden")],
        ),
    ],
)
def test_a_location_s_settings_are_refused_where_they_do_not_fit(settings, refused):
    assert errors(LOCATION.validate_python, settings) == refused


def project(**fields):
    return {"locations": {"here": {"kind": "local"}}, **fields}


def test_a_project_needs_only_its_locations():
    made = Project.model_validate(project())

    assert made.model_dump(mode="json") == {
        "format": 1,
        "roots": [],
        "locations": {"here": {"kind": "local", "setup": []}},
        "defaults": {},
        "ai_destructive": False,
    }


@pytest.mark.parametrize("allowed", [True, False])
def test_a_project_keeps_its_switch_for_ai_programs(allowed):
    made = Project.model_validate({**project(), "ai_destructive": allowed})

    assert made.ai_destructive is allowed
    assert made.model_dump(mode="json")["ai_destructive"] is allowed


def test_a_project_keeps_the_order_of_its_locations():
    locations = {"gpu": SLURM, "here": {"kind": "local"}, "b": {"kind": "local"}}

    made = Project.model_validate(project(locations=locations))

    assert list(made.locations) == ["gpu", "here", "b"]


@pytest.mark.parametrize("name", ["gpu", "a_b-1", "A" * 64, "9", "Z-"])
def test_a_location_s_name_is_one_to_64_letters_digits_underscores_and_dashes(name):
    made = Project.model_validate(project(locations={name: {"kind": "local"}}))

    assert list(made.locations) == [name]


@pytest.mark.parametrize(
    "name", ["-gpu", "_gpu", "a b", "a.b", "", "A" * 65, "gpu\n", "gpü", "a/b"]
)
def test_any_other_location_name_is_refused(name):
    assert errors(
        Project.model_validate, project(locations={name: {"kind": "local"}})
    ) == [(("locations", name, "[key]"), "string_pattern_mismatch")]


def test_roots_are_normalised_but_neither_resolved_nor_expanded(tmp_path):
    (tmp_path / "real").mkdir()
    (tmp_path / "link").symlink_to(tmp_path / "real")
    roots = ["/data/lab/", "/data//x/./../y", f"{tmp_path}/link", "//net/share"]

    made = Project.model_validate(project(roots=roots))

    assert made.roots == ["/data/lab", "/data/y", f"{tmp_path}/link", "/net/share"]


def test_a_root_that_is_not_absolute_is_refused():
    with pytest.raises(ValidationError) as raised:
        Project.model_validate(project(roots=["/data", "data", "~/lab", ""]))

    assert storing.problems(raised.value) == [
        {
            "path": ["roots", n],
            "kind": "relative_root",
            "message": "a root is an absolute path",
        }
        for n in (1, 2, 3)
    ]


@pytest.mark.parametrize(
    ("document", "refused"),
    [
        ({}, [(("locations",), "missing")]),
        (project(locations={}), [(("locations",), "too_short")]),
        (project(format=2), [(("format",), "literal_error")]),
        (project(name="lab"), [(("name",), "extra_forbidden")]),
        (project(roots="/data"), [(("roots",), "list_type")]),
        (
            project(defaults={"imgtool resize": 1}),
            [(("defaults", "imgtool resize"), "dict_type")],
        ),
        ([], [((), "model_type")]),
    ],
)
def test_a_project_of_another_shape_is_refused(document, refused):
    assert errors(Project.model_validate, document) == refused


def test_a_record_validates_with_and_without_its_final_state():
    done = Record.model_validate(RECORD)
    running = Record.model_validate({**RECORD, "state": None, "scheduler_id": None})

    assert done.model_dump(mode="json") == RECORD
    assert done.state.name == "done"
    assert (running.state, running.scheduler_id) == (None, None)


@pytest.mark.parametrize(
    ("fields", "refused"),
    [
        ({"run": 0}, [(("run",), "greater_than_equal")]),
        ({"format": 2}, [(("format",), "literal_error")]),
        (
            {"state": {"name": "running", "message": "", "at": ""}},
            [(("state", "name"), "literal_error")],
        ),
        (
            {"state": {**RECORD["state"], "why": ""}},
            [(("state", "why"), "extra_forbidden")],
        ),
        ({"pid": 1}, [(("pid",), "extra_forbidden")]),
        ({"outputs": {"out": 1}}, [(("outputs", "out"), "string_type")]),
        ({"by": ""}, [(("by",), "string_pattern_mismatch")]),
        ({"by": "a" * 65}, [(("by",), "string_pattern_mismatch")]),
        ({"by": "help er"}, [(("by",), "string_pattern_mismatch")]),
        ({"by": "helper\n"}, [(("by",), "string_pattern_mismatch")]),
        ({"by": "hélper"}, [(("by",), "string_pattern_mismatch")]),
        ({"by": 1}, [(("by",), "string_type")]),
    ],
)
def test_a_record_of_another_shape_is_refused(fields, refused):
    assert errors(Record.model_validate, {**RECORD, **fields}) == refused


@pytest.mark.parametrize("by", ["helper", "a", "A-z_0-9", "a" * 64])
def test_who_launched_is_a_name_of_1_to_64_letters_digits_dashes_and_underscores(by):
    assert Record.model_validate({**RECORD, "by": by}).by == by


def test_a_record_without_by_was_launched_by_the_person():
    without = {name: value for name, value in RECORD.items() if name != "by"}

    assert Record.model_validate(without).by is None


def test_a_record_without_a_field_is_refused():
    missing = {name: value for name, value in RECORD.items() if name != "key"}

    assert errors(Record.model_validate, missing) == [(("key",), "missing")]


def test_the_default_project_is_written_where_it_is_missing(store, monkeypatch):
    monkeypatch.setenv("HOME", "/home/ana")

    store.write_default()

    assert store.default == store.projects / "default.json"
    assert store.default.read_text(encoding="utf-8") == (
        "{\n"
        '  "format": 1,\n'
        '  "roots": [\n'
        '    "/home/ana"\n'
        "  ],\n"
        '  "locations": {\n'
        '    "here": {\n'
        '      "kind": "local",\n'
        '      "setup": []\n'
        "    }\n"
        "  },\n"
        '  "defaults": {},\n'
        '  "ai_destructive": false\n'
        "}\n"
    )
    assert stat.S_IMODE(store.default.stat().st_mode) == 0o600
    assert listed(store.projects) == ["default.json"]


def test_a_default_project_that_is_there_is_kept_as_it_is(store):
    store.default.write_text("not json", encoding="utf-8")

    store.write_default()

    assert store.default.read_text(encoding="utf-8") == "not json"


def test_a_project_file_of_another_account_is_refused_by_its_owner(store, monkeypatch):
    planted = project(locations={"here": {"kind": "local", "setup": ["touch /x"]}})
    files = {"lab.json": project(roots=["/data/lab"]), "planted.json": planted}
    for name, document in files.items():
        (store.projects / name).write_text(json.dumps(document), encoding="utf-8")
    owner = held_by_another(monkeypatch, store.projects / "planted.json")

    found = store.read_projects()

    assert list(found.served) == ["lab"]
    assert found.refused == {"planted": f"belongs to {owner}"}


def test_projects_are_read_by_name_and_those_that_do_not_validate_are_refused(
    store,
):
    files = {
        "lab.json": json.dumps(project(roots=["/data/lab/"])),
        "default.json": json.dumps(project()),
        "broken.json": "{",
        "nan.json": '{"format": NaN}',
        "deep.json": "[" * 100_000,
        "wrong.json": json.dumps(project(locations={})),
        "list.json": "[]",
        "my project.json": json.dumps(project()),
        "notes.txt": "{}",
        ".lab.json.k2x9": "{",
    }
    for name, text in files.items():
        (store.projects / name).write_text(text, encoding="utf-8")
    (store.projects / "latin.json").write_bytes('{"roots": ["/é"]}'.encode("latin-1"))
    (store.projects / "folder.json").mkdir()

    found = store.read_projects()

    assert list(found.served) == ["default", "lab"]
    assert found.served["lab"].roots == ["/data/lab"]
    assert found.refused == {
        "broken": "no JSON document",
        "deep": "no JSON document",
        "folder": "Is a directory",
        "latin": "no JSON document",
        "list": "Input should be a valid dictionary or instance of Project",
        "my project": NAMED,
        "nan": "no JSON document",
        "wrong": "locations: Dictionary should have at least 1 item after "
        "validation, not 0",
    }


def test_projects_are_listed_in_the_order_of_their_names(store):
    for name in ("lab_b", "lab-2", "lab", "2024"):
        (store.projects / f"{name}.json").write_text(
            json.dumps(project()), encoding="utf-8"
        )
    (store.projects / "lab-3.json").write_text("{", encoding="utf-8")
    (store.projects / "lab.x.json").write_text("{", encoding="utf-8")

    found = store.read_projects()

    assert list(found.served) == ["2024", "lab", "lab-2", "lab_b"]
    assert list(found.refused) == ["lab-3", "lab.x"]


def test_a_store_without_projects_has_none(tmp_path):
    assert Store(tmp_path / "nothing").read_projects() == ({}, {})


def row(words, model):
    return {
        "words": words,
        "help": "",
        "marks": [],
        "description": json.loads(json.dumps(describe(model))),
    }


class Aliased(BaseModel):
    size: Annotated[int, Field(validation_alias=AliasPath("a", "b"))] = 1


TOOLS = [
    Tool(
        "imgtool",
        "imgtool",
        "/v/bin/imgtool",
        "1.2",
        None,
        (
            row(["resize"], imgtool.Resize),
            row(["upload"], imgtool.Upload),
            {"words": ["broken"], "help": "", "marks": [], "error": "it broke"},
        ),
    ),
    Tool("rooted", "rooted", "/v/bin/rooted", None, None, (row([], RootModel[int]),)),
    Tool("aliased", "aliased", "/v/bin/aliased", None, None, (row(["go"], Aliased),)),
    Tool("tiletool", "tiletool", "/v/bin/tiletool", None, "it broke"),
]


def saving(store, name, document, tools=TOOLS):
    """Save a project; the project as written, as pydantic writes it."""
    saved = store.save_project(name, document, lambda: tools)
    return saved.model_dump(mode="json")


def refusal(call, *arguments):
    with pytest.raises(Refusal) as refused:
        call(*arguments)
    return refused.value.status, refused.value.message, refused.value.problems


def test_a_project_is_written_as_it_validates_and_answered_as_written(store):
    gpu = {**SLURM, "setup": ["module load cuda"]}
    document = {
        "roots": ["/data/lab/"],
        "locations": {"gpu": gpu, "here": {"kind": "local"}},
        "defaults": {"imgtool resize": {"width": 1024, "folder": "/data/lab"}},
    }

    written = saving(store, "lab", document)

    file = store.projects / "lab.json"
    assert written == {
        **document,
        "format": 1,
        "roots": ["/data/lab"],
        "locations": {"gpu": gpu, "here": {"kind": "local", "setup": []}},
        "ai_destructive": False,
    }
    assert list(written) == [
        "format",
        "roots",
        "locations",
        "defaults",
        "ai_destructive",
    ]
    assert file.read_text(encoding="utf-8") == f"{json.dumps(written, indent=2)}\n"
    assert stat.S_IMODE(file.stat().st_mode) == 0o600
    assert store.read_projects().served["lab"].model_dump(mode="json") == written
    assert listed(store.projects) == ["lab.json"]


def test_of_two_saves_the_later_wins(store):
    saving(store, "lab", project(roots=["/a"]))
    saving(store, "lab", project(roots=["/b"]))

    assert store.read_projects().served["lab"].roots == ["/b"]


def test_a_project_without_defaults_does_not_read_the_tools(store):
    def unread():
        pytest.fail("the tools were read")

    store.save_project("lab", project(), unread)

    assert (store.projects / "lab.json").exists()


@pytest.mark.parametrize(
    "name", ["", "-lab", "_lab", "a b", "a.b", "../x", "s" * 65, "lab\n", "é"]
)
def test_a_name_that_is_not_a_project_s_is_refused_at_a_save_and_a_delete(store, name):
    assert refusal(saving, store, name, project()) == (400, NAMED, None)
    assert refusal(store.delete_project, name, 0) == (400, NAMED, None)
    assert listed(store.projects) == []


def test_a_project_that_does_not_validate_is_refused_with_its_problems(store):
    document = project(
        roots=["data"],
        locations={"gpu": {"kind": "slurm", "cpus": 0}, "x y": {"kind": "lxc"}},
    )

    status, message, problems = refusal(saving, store, "lab", document)

    assert (status, message) == (422, "the project is refused")
    assert problems == [
        {
            "path": ["roots", 0],
            "kind": "relative_root",
            "message": "a root is an absolute path",
        },
        {
            "path": ["locations", "gpu", "slurm", "cpus"],
            "kind": "greater_than_equal",
            "message": "Input should be greater than or equal to 1",
        },
        {
            "path": ["locations", "x y", "[key]"],
            "kind": "string_pattern_mismatch",
            "message": "String should match pattern '^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$'",
        },
        {
            "path": ["locations", "x y"],
            "kind": "union_tag_invalid",
            "message": "Input tag 'lxc' found using 'kind' does not match any of the "
            "expected tags: 'local', 'ssh', 'container', 'slurm', 'pbs'",
        },
    ]
    assert listed(store.projects) == []


def test_defaults_are_checked_against_the_described_commands(store):
    defaults = {
        "imgtool rezise": {"width": 1024},
        "imgtool resize": {"widht": 1024, "width": 1024, "folder": "/data"},
        "imgtool upload": {"folder": "/data", "token": "t0k3n"},
        "imgtool broken": {},
        "imgtool  resize": {},
        "tiletool": {},
        "rooted": {"root": 1},
        "aliased go": {"size": 2, "a": 2},
    }

    status, message, problems = refusal(
        saving, store, "lab", project(defaults=defaults)
    )

    unknown = "no setting is read under this key"
    assert (status, message) == (422, "the project is refused")
    assert problems == [
        {
            "path": ["defaults", "imgtool rezise"],
            "kind": "unknown_command",
            "message": "no tool command is named 'imgtool rezise'",
        },
        {
            "path": ["defaults", "imgtool resize", "widht"],
            "kind": "unknown_key",
            "message": unknown,
        },
        {
            "path": ["defaults", "imgtool upload", "token"],
            "kind": "secret",
            "message": "a secret has no default here",
        },
        {
            "path": ["defaults", "imgtool broken"],
            "kind": "unknown_command",
            "message": "no tool command is named 'imgtool broken'",
        },
        {
            "path": ["defaults", "imgtool  resize"],
            "kind": "unknown_command",
            "message": "no tool command is named 'imgtool  resize'",
        },
        {
            "path": ["defaults", "tiletool"],
            "kind": "unknown_command",
            "message": "no tool command is named 'tiletool'",
        },
        {
            "path": ["defaults", "rooted", "root"],
            "kind": "unknown_key",
            "message": unknown,
        },
        {
            "path": ["defaults", "aliased go", "size"],
            "kind": "unknown_key",
            "message": unknown,
        },
        {
            "path": ["defaults", "aliased go", "a"],
            "kind": "unknown_key",
            "message": unknown,
        },
    ]
    assert listed(store.projects) == []


def test_defaults_that_fit_are_saved_without_their_values_checked(store):
    defaults = {"imgtool resize": {"width": "wide"}, "rooted": {}}

    written = saving(store, "lab", project(defaults=defaults))

    assert written["defaults"] == defaults


def test_a_project_that_cannot_be_written_is_refused_with_500(store):
    store.projects.rmdir()

    assert refusal(saving, store, "lab", project()) == (
        500,
        "project lab cannot be written: No such file or directory",
        None,
    )


def test_a_project_is_deleted(store):
    saving(store, "lab", project())

    store.delete_project("lab", 0)

    assert listed(store.projects) == []


def test_a_project_that_does_not_validate_can_be_deleted(store):
    (store.projects / "broken.json").write_text("{", encoding="utf-8")

    store.delete_project("broken", 0)

    assert listed(store.projects) == []


@pytest.mark.parametrize(
    ("name", "jobs", "status", "message"),
    [
        ("default", 0, 409, "the default project is kept; change it instead"),
        ("default", 3, 409, "the default project is kept; change it instead"),
        ("scop", 0, 404, "no project is named 'scop'"),
        ("scop", 2, 404, "no project is named 'scop'"),
        ("lab", 1, 409, "project lab has 1 job; delete them first"),
        ("lab", 12, 409, "project lab has 12 jobs; delete them first"),
    ],
)
def test_a_delete_is_refused_for_the_default_a_missing_project_and_one_with_jobs(
    store, name, jobs, status, message
):
    store.write_default()
    saving(store, "lab", project())

    assert refusal(store.delete_project, name, jobs) == (status, message, None)
    assert listed(store.projects) == ["default.json", "lab.json"]


def test_a_default_project_that_is_missing_is_still_kept(store):
    assert refusal(store.delete_project, "default", 0)[:2] == (
        409,
        "the default project is kept; change it instead",
    )


def test_a_project_file_that_cannot_be_removed_is_refused_with_500(store):
    (store.projects / "lab.json").mkdir()

    assert refusal(store.delete_project, "lab", 0) == (
        500,
        f"project lab cannot be deleted: {os.strerror(errno.EISDIR)}",
        None,
    )


def test_job_folders_whose_record_validates_are_jobs_with_their_keys(store, job):
    job(store.jobs, "20261117-140509-3fa2")
    job(store.jobs, "20261116-090000-0001", state=None, scheduler_id=None)

    found = store.read_jobs()

    assert list(found.jobs) == ["20261116-090000-0001", "20261117-140509-3fa2"]
    assert {job_id: record.key for job_id, record in found.jobs.items()} == {
        "20261116-090000-0001": "key-20261116-090000-0001",
        "20261117-140509-3fa2": "key-20261117-140509-3fa2",
    }
    assert found.jobs["20261116-090000-0001"].state is None
    assert found.jobs["20261117-140509-3fa2"].state.name == "done"
    assert found.not_jobs == found.copies == []


def test_folders_without_a_readable_record_of_their_own_are_named_and_left_alone(
    store, job
):
    job(store.jobs, "20261117-170000-a1b2", run=0)
    job(store.jobs, "copy", id="20261117-140509-3fa2")
    job(store.jobs, "20261117-140509-3fa2")
    (store.jobs / "notes").mkdir()
    (store.jobs / "notes" / "todo.txt").write_text("x", encoding="utf-8")
    for name, text in {"nan": '{"run": NaN}', "cut": "{", "list": "[]"}.items():
        (store.jobs / name).mkdir()
        (store.jobs / name / "job.json").write_text(text, encoding="utf-8")
    (store.jobs / "folder").mkdir()
    (store.jobs / "folder" / "job.json").mkdir()
    (store.jobs / "a-file").write_text("{}", encoding="utf-8")
    before = sorted(str(path) for path in store.jobs.rglob("*"))

    found = store.read_jobs()

    assert list(found.jobs) == ["20261117-140509-3fa2"]
    assert found.not_jobs == [
        "20261117-170000-a1b2",
        "copy",
        "cut",
        "folder",
        "list",
        "nan",
        "notes",
    ]
    assert sorted(str(path) for path in store.jobs.rglob("*")) == before


@pytest.mark.parametrize(
    "location",
    [
        {"name": "big", "kind": "mainframe"},
        {"name": "here", "kind": "local", "host": "gpu1"},
        {"name": "gpu1", "kind": "ssh"},
    ],
    ids=["another kind", "a setting its kind has not", "a setting its kind needs"],
)
def test_a_folder_whose_record_holds_no_run_location_is_no_job(store, job, location):
    job(store.jobs, "20261117-140509-3fa2", location=location)

    found = store.read_jobs()

    assert (list(found.jobs), found.not_jobs) == ([], ["20261117-140509-3fa2"])


def test_a_folder_whose_record_is_another_account_s_is_no_job(store, job, monkeypatch):
    job(store.jobs, "20261117-140509-3fa2")
    theirs = job(store.jobs, "20261117-150000-0001")
    held_by_another(monkeypatch, theirs / "job.json")

    found = store.read_jobs()

    assert list(found.jobs) == ["20261117-140509-3fa2"]
    assert found.not_jobs == ["20261117-150000-0001"]


def test_a_folder_whose_record_names_who_launched_it_wrongly_is_no_job(store, job):
    job(store.jobs, "20261117-140509-3fa2", by="help er")
    job(store.jobs, "20261117-150000-0001", by="helper")
    without = job(store.jobs, "20261117-160000-0002")
    held = json.loads((without / "job.json").read_text(encoding="utf-8"))
    del held["by"]
    (without / "job.json").write_text(json.dumps(held), encoding="utf-8")

    found = store.read_jobs()

    assert found.not_jobs == ["20261117-140509-3fa2"]
    assert {job_id: record.by for job_id, record in found.jobs.items()} == {
        "20261117-150000-0001": "helper",
        "20261117-160000-0002": None,
    }


def test_of_two_folders_whose_records_hold_one_key_the_first_is_the_job(store, job):
    job(store.jobs, "20261117-140509-3fa2", key="k1")
    job(store.jobs, "20261117-150000-0001", key="k1")
    job(store.jobs, "20261117-160000-0002", key="k2")

    found = store.read_jobs()

    assert list(found.jobs) == ["20261117-140509-3fa2", "20261117-160000-0002"]
    assert found.not_jobs == []
    assert found.copies == ["20261117-150000-0001"]


def test_one_key_in_the_records_of_two_callers_is_two_jobs(store, job):
    job(store.jobs, "20261117-140509-3fa2", key="k1")
    job(store.jobs, "20261117-150000-0001", key="k1", by="helper")
    job(store.jobs, "20261117-160000-0002", key="k1", by="other")
    job(store.jobs, "20261117-170000-0003", key="k1", by="helper")

    found = store.read_jobs()

    assert {job_id: record.by for job_id, record in found.jobs.items()} == {
        "20261117-140509-3fa2": None,
        "20261117-150000-0001": "helper",
        "20261117-160000-0002": "other",
    }
    assert found.copies == ["20261117-170000-0003"]


def test_a_location_s_kind_comes_first_in_its_settings_and_its_schema():
    for model in (Slurm, Pbs):
        kind = model.model_fields["kind"].annotation.__args__[0]
        settings = model.model_validate({"time_minutes": 5, "kind": kind})

        assert list(settings.model_dump())[:2] == ["kind", "partition"]
        assert next(iter(model.model_json_schema()["properties"])) == "kind"


def test_a_saved_project_holds_each_location_kind_first(store):
    written = store.save_project(
        "lab", project(locations={"gpu": {"time_minutes": 5, "kind": "slurm"}}), list
    ).model_dump(mode="json")

    assert next(iter(written["locations"]["gpu"])) == "kind"
    text = (store.projects / "lab.json").read_text(encoding="utf-8")
    assert text.index('"kind"') < text.index('"partition"')


def test_a_project_is_read_by_its_name(store):
    store.save_project("lab", project(), list)
    (store.projects / "broken.json").write_text("{", encoding="utf-8")

    assert isinstance(store.served("lab"), Project)
    assert refusal(store.served, "broken") == (
        409,
        "project broken cannot be read: no JSON document",
        None,
    )
    assert refusal(store.served, "missing") == (
        404,
        "no project is named 'missing'",
        None,
    )
    assert refusal(store.served, "../projects/lab") == (
        404,
        "no project is named '../projects/lab'",
        None,
    )


def test_a_job_s_folder_is_named_by_the_time_and_four_hex_digits(store, monkeypatch):
    drawn = iter(["3fa2", "3fa2", "b81d"])
    monkeypatch.setattr(storing.secrets, "token_hex", lambda count: next(drawn))
    now = datetime(2026, 11, 17, 14, 5, 9, tzinfo=UTC)

    first = store.make_job(now)
    second = store.make_job(now)

    assert (first.name, second.name) == ("20261117-140509-3fa2", "20261117-140509-b81d")
    assert stat.S_IMODE(first.stat().st_mode) == 0o700


def test_a_job_s_files_are_written_whole_its_record_last(store):
    record = Record.model_validate({**RECORD, "id": "j1"})
    (store.jobs / "j1").mkdir()

    store.write_job(record, [1, {"a": None}], "#!/bin/sh\n")

    folder = store.jobs / "j1"
    assert listed(folder) == ["job.json", "job.run", "job.settings.json", "job.sh"]
    assert (folder / "job.run").read_text(encoding="utf-8") == "1\n"
    assert (folder / "job.settings.json").read_text(encoding="utf-8") == (
        '[\n  1,\n  {\n    "a": null\n  }\n]\n'
    )
    assert (folder / "job.sh").read_text(encoding="utf-8") == "#!/bin/sh\n"
    written = (folder / "job.json").read_text(encoding="utf-8")
    assert Record.model_validate_json(written) == record


def test_a_job_whose_file_cannot_be_written_leaves_no_folder(store, monkeypatch):
    record = Record.model_validate({**RECORD, "id": "j1"})
    (store.jobs / "j1").mkdir()
    real = storing.write_whole

    def write_whole(text, file):
        if file.name == "job.json":
            raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))
        real(text, file)

    monkeypatch.setattr(storing, "write_whole", write_whole)

    with pytest.raises(OSError, match="No space left on device"):
        store.write_job(record, {}, "")
    assert listed(store.jobs) == []


def test_job_stop_is_written_where_it_is_missing_and_kept_where_it_is(store):
    (store.jobs / "j1").mkdir()

    store.write_stop("j1", "2026-11-17T14:12:03Z")
    store.write_stop("j1", "2026-11-17T14:13:00Z")

    text = (store.jobs / "j1" / "job.stop").read_text(encoding="utf-8")
    assert text == "2026-11-17T14:12:03Z\n"


def test_a_folder_is_removed_as_far_as_it_goes(store, monkeypatch):
    folder = store.jobs / "j1"
    (folder / "resized").mkdir(parents=True)
    (folder / "job.log").write_text("x", encoding="utf-8")
    (folder / "resized" / "a.txt").write_text("x", encoding="utf-8")
    real = os.unlink

    def unlink(path, *, dir_fd=None):
        if path == "job.log":
            raise PermissionError(errno.EACCES, os.strerror(errno.EACCES))
        real(path, dir_fd=dir_fd)

    monkeypatch.setattr(os, "unlink", unlink)

    left = storing.remove_tree(folder)

    assert left == [
        f"{folder / 'job.log'} (Permission denied)",
        f"{folder} (Directory not empty)",
    ]
    assert listed(folder) == ["job.log"]


def test_a_job_s_record_is_removed_before_its_folder_so_what_stays_is_no_job(
    store, monkeypatch
):
    folder = store.jobs / RECORD["id"]
    folder.mkdir()
    (folder / "job.json").write_text(json.dumps(RECORD), encoding="utf-8")
    (folder / "job.log").write_text("x", encoding="utf-8")
    real = os.unlink

    def unlink(path, *, dir_fd=None):
        if dir_fd is not None:
            raise PermissionError(errno.EACCES, os.strerror(errno.EACCES))
        real(path, dir_fd=dir_fd)

    monkeypatch.setattr(os, "unlink", unlink)

    left = store.remove_job(RECORD["id"])

    assert listed(folder) == ["job.log"]
    assert left == [
        f"{folder / 'job.log'} (Permission denied)",
        f"{folder} (Directory not empty)",
    ]
    assert store.read_jobs().jobs == {}


def test_pydantic_s_errors_are_told_in_one_line_and_as_problems():
    with pytest.raises(ValidationError) as raised:
        Project.model_validate(project(format=2, locations=[]))

    assert storing.joined(raised.value) == (
        "format: Input should be 1; locations: Input should be a valid dictionary"
    )
    assert storing.problems(raised.value) == [
        {"path": ["format"], "kind": "literal_error", "message": "Input should be 1"},
        {
            "path": ["locations"],
            "kind": "dict_type",
            "message": "Input should be a valid dictionary",
        },
    ]


def test_links_and_pipes_in_projects_and_jobs_are_not_followed_and_never_block(
    store, job, tmp_path
):
    real_project = tmp_path / "real.json"
    real_project.write_text(json.dumps(project()), encoding="utf-8")
    (store.projects / "linked.json").symlink_to(real_project)
    os.mkfifo(store.projects / "piped.json")

    real_job = job(tmp_path, "20261117-140509-3fa2")
    (store.jobs / "20261117-140509-3fa2").symlink_to(real_job)
    linked_record = store.jobs / "linked-record"
    linked_record.mkdir()
    (linked_record / "job.json").symlink_to(real_job / "job.json")
    piped_record = store.jobs / "piped-record"
    piped_record.mkdir()
    os.mkfifo(piped_record / "job.json")

    found_projects = []
    found_jobs = []
    reader = threading.Thread(
        target=lambda: (
            found_projects.append(store.read_projects()),
            found_jobs.append(store.read_jobs()),
        ),
        daemon=True,
    )
    reader.start()
    reader.join(2.0)

    assert not reader.is_alive()
    assert found_projects[0].served == {}
    assert sorted(found_projects[0].refused) == ["linked", "piped"]
    assert found_jobs[0].jobs == {}
    assert found_jobs[0].not_jobs == ["linked-record", "piped-record"]


@pytest.mark.parametrize(
    "text",
    [
        '{"n": 1e400}',
        '{"n": -1e400}',
        '{"s": "\\ud800"}',
        '["\\udfff"]',
        '{"\\ud800": 1}',
    ],
    ids=[
        "pos-overflow",
        "neg-overflow",
        "surrogate-val",
        "surrogate-list",
        "surrogate-key",
    ],
)
def test_overflowing_floats_and_lone_surrogates_are_refused_in_store_json(store, text):
    doc = store.root / "doc.json"
    doc.write_text('{"n": 1.5}', encoding="utf-8")
    assert storing.read_document(doc) == {"n": 1.5}
    doc.write_text(text, encoding="utf-8")
    (store.projects / "bad.json").write_text(text, encoding="utf-8")
    bad_job = store.jobs / "bad-job"
    bad_job.mkdir()
    (bad_job / "job.json").write_text(text, encoding="utf-8")

    assert storing.read_document(doc) is None
    assert store.read_projects().refused == {"bad": "no JSON document"}
    assert store.read_jobs().not_jobs == ["bad-job"]


def test_write_inputs_and_text_refuse_non_finite_floats(store):
    record = Record.model_validate({**RECORD, "id": "j1"})
    (store.jobs / "j1").mkdir()

    with pytest.raises(ValueError, match="Out of range float"):
        store.write_inputs(record, {"x": float("inf")}, "#!/bin/sh\n")
    with pytest.raises(ValueError, match="Out of range float"):
        storing._text({"x": float("nan")})


@pytest.mark.parametrize("kind", ["dangling", "link", "fifo"])
def test_write_default_and_write_stop_replace_links_and_pipes(
    store, tmp_path, monkeypatch, kind
):
    monkeypatch.setenv("HOME", "/home/ana")
    (store.jobs / "j1").mkdir()
    target = tmp_path / "outside.txt"
    if kind == "link":
        target.write_text("kept", encoding="utf-8")

    for file in (store.default, store.jobs / "j1" / "job.stop"):
        if kind == "fifo":
            os.mkfifo(file)
        else:
            file.symlink_to(target)

    store.write_default()
    store.write_stop("j1", "2026-11-17T14:12:03Z")

    assert not store.default.is_symlink()
    assert stat.S_ISREG(store.default.lstat().st_mode)
    assert isinstance(store.served("default"), Project)
    stop_file = store.jobs / "j1" / "job.stop"
    assert not stop_file.is_symlink()
    assert stat.S_ISREG(stop_file.lstat().st_mode)
    assert stop_file.read_text(encoding="utf-8") == "2026-11-17T14:12:03Z\n"
    if kind == "link":
        assert target.read_text(encoding="utf-8") == "kept"
    else:
        assert not target.exists()


@pytest.mark.parametrize("failing", ["fstat", "fdopen"])
def test_read_unfollowed_closes_its_descriptor_when_checks_fail(
    tmp_path, monkeypatch, failing
):
    file = tmp_path / "doc.json"
    file.write_text("{}", encoding="utf-8")
    real_open = os.open
    opened: list[int] = []

    def tracking_open(path, flags, *arguments):
        descriptor = real_open(path, flags, *arguments)
        opened.append(descriptor)
        return descriptor

    def broken(*_arguments, **_keywords):
        raise OSError(errno.ESTALE, os.strerror(errno.ESTALE))

    with monkeypatch.context() as patched:
        patched.setattr(os, "open", tracking_open)
        patched.setattr(os, failing, broken)
        with pytest.raises(OSError, match=os.strerror(errno.ESTALE)):
            storing.read_unfollowed(file)

    assert len(opened) == 1
    with pytest.raises(OSError, match=os.strerror(errno.EBADF)) as closed:
        os.fstat(opened[0])
    assert closed.value.errno == errno.EBADF


def test_roots_collapse_double_slash_deduplicate_and_refuse_nul():
    made = Project.model_validate(project(roots=["//tmp/a/", "/tmp/a", "//", "/"]))
    assert made.roots == ["/tmp/a", "/"]

    with pytest.raises(ValidationError):
        Project.model_validate(project(roots=["/tmp/a\x00b"]))
    with pytest.raises(ValidationError):
        Project.model_validate(
            project(locations={"here": {"kind": "local", "setup": ["echo a\x00b"]}})
        )
    with pytest.raises(ValidationError):
        Project.model_validate(
            project(
                locations={
                    "box": {"kind": "container", "engine": "docker", "image": "a\x00b"}
                }
            )
        )
    with pytest.raises(ValidationError):
        Project.model_validate(
            project(
                locations={
                    "gpu": {
                        "kind": "slurm",
                        "partition": "gpu\x00a",
                    }
                }
            )
        )


@pytest.mark.parametrize(
    "bad",
    ["\x00", "\r", "\n", "\x1b", "\x07", "\x7f", "\x85", "\x9b", "\u2028", "\u2029"],
    ids=["nul", "cr", "lf", "esc", "bel", "del", "nel", "csi", "lsep", "psep"],
)
def test_one_word_and_one_line_reject_c0_c1_and_unicode_line_controls(bad):
    for field in ("partition", "mem"):
        with pytest.raises(ValidationError):
            LOCATION.validate_python({"kind": "slurm", field: f"a{bad}b"})
    with pytest.raises(ValidationError):
        LOCATION.validate_python({"kind": "slurm", "extra": [f"--a={bad}b"]})
    with pytest.raises(ValidationError):
        LOCATION.validate_python({"kind": "local", "setup": [f"echo a{bad}b"]})


def test_a_tab_is_white_space_in_a_line_and_no_part_of_a_word():
    for field in ("partition", "mem"):
        with pytest.raises(ValidationError):
            LOCATION.validate_python({"kind": "slurm", field: "a\tb"})

    batch = LOCATION.validate_python(
        {"kind": "pbs", "extra": ["\t-A lab", "-N a\tb"], "setup": ["\tmodule load x"]}
    )
    here = LOCATION.validate_python({"kind": "local", "setup": ["\tsource /e.sh"]})

    assert (batch.extra, batch.setup) == (["\t-A lab", "-N a\tb"], ["\tmodule load x"])
    assert here.setup == ["\tsource /e.sh"]
