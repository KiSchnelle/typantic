"""What a launch or a run again would write over: found, asked about, replaced."""

import json
import os
import pwd
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Annotated

import pytest
from conftest import Clock, Fake, programs
from pydantic import (
    AliasChoices,
    AliasPath,
    BaseModel,
    ConfigDict,
    Field,
    RootModel,
    SecretStr,
    model_validator,
)

from typantic import Output
from typantic.description import describe
from typantic.server import closed, overwrite
from typantic.server.jobs import Jobs, Launch, Restart, outputs
from typantic.server.store import Store
from typantic.server.tools import Refusal, Tools

STARTED = "started 1 2026-11-17T14:07:51Z node12 30211"
ENDED = "ended 1 2026-11-17T14:21:38Z 0"
SWITCH_OFF = (
    "AI programs may not replace what exists in project holiday until a person "
    "allows it in the project's settings"
)


class Part(BaseModel):
    report: Annotated[Path, Output()] = Path("report.txt")


class Delivery(BaseModel):
    out: Annotated[Path, Output()] = Path("out")
    frames: Annotated[list[Path], Output()] = []
    part: Part = Part()
    plain: Path = Path("plain")


DELIVERY = describe(Delivery)


# -- the walk over the output settings ------------------------------------------


def meeting(placed, writing):
    """What each path placed meets, its links and the writers' looked up first."""
    return overwrite.met(
        overwrite.forms(placed), [overwrite.reached(each) for each in writing]
    )


def test_the_walk_takes_each_output_by_its_key_nested_ones_and_a_list_s_paths():
    found = overwrite.output_paths(
        DELIVERY,
        {"frames": ["/a/1.png", 7, "/a/2.png"], "part": {"report": "/r.txt"}},
    )

    assert found == [
        ("out", "out", True),
        ("frames[0]", "/a/1.png", False),
        ("frames[2]", "/a/2.png", False),
        ("part.report", "/r.txt", True),
    ]


def test_a_list_s_default_paths_are_walked_and_a_job_s_record_keeps_no_list(
    tmp_path,
):
    class Defaulted(BaseModel):
        frames: Annotated[list[Path], Output()] = [Path("f1"), Path("f2")]

    found = overwrite.output_paths(describe(Defaulted), {})

    assert found == [("frames[0]", "f1", False), ("frames[1]", "f2", False)]
    assert outputs(describe(Defaulted), {}, tmp_path) == {}


def test_the_walk_follows_an_alias_path_to_the_value_given_and_names_it_by_it():
    class Aliased(BaseModel):
        out: Annotated[
            Path, Output(), Field(validation_alias=AliasPath("meta", "out"))
        ] = Path("o")
        pick: Annotated[
            Path,
            Output(),
            Field(validation_alias=AliasChoices("p", AliasPath("picks", -1))),
        ] = Path("x")
        row: Annotated[
            Path, Output(), Field(validation_alias=AliasPath("rows", 0, "path"))
        ] = Path("r")
        wrapped: Annotated[Part, Field(validation_alias=AliasPath("wrap", "part"))]

    aliased = describe(Aliased)

    given = overwrite.output_paths(
        aliased,
        {
            "meta": {"out": "/a"},
            "picks": ["/1", "/2"],
            "rows": [{"path": "/row"}],
            "wrap": {"part": {"report": "/w"}},
        },
    )
    missing = overwrite.output_paths(
        aliased, {"meta": ["/a"], "picks": [], "rows": "text"}
    )

    assert given == [
        ("meta.out", "/a", False),
        ("p", "/2", True),
        ("rows[0].path", "/row", False),
        ("wrap.part.report", "/w", False),
    ]
    assert outputs(aliased, {"p": "/p"}, Path("/job")) == {"p": "/p"}
    assert missing == [
        ("meta.out", "o", False),
        ("p", "x", True),
        ("rows[0].path", "r", False),
        ("wrap.part.report", "report.txt", False),
    ]


# -- what is found on the disk ----------------------------------------------------


def found(tmp_path, given, *, folder=None, writing=()):
    """What a launch (no folder) or a run again (its folder) would replace."""
    placed = overwrite.placed(DELIVERY, given, folder=folder, jobs=tmp_path / "jobs")
    return overwrite.found(overwrite.look(placed), meeting(placed, writing))


def test_a_file_there_and_a_folder_that_holds_an_entry_are_found_each_named(
    tmp_path,
):
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "a.png").write_bytes(b"png")
    (tmp_path / "f1.png").write_bytes(b"png")
    (tmp_path / "r.txt").write_text("r\n", encoding="utf-8")
    given = {
        "out": str(tmp_path / "out"),
        "frames": [str(tmp_path / "f1.png"), str(tmp_path / "f2.png")],
        "part": {"report": str(tmp_path / "r.txt")},
    }

    told = found(tmp_path, given)

    assert told == [
        {
            "kind": "folder",
            "setting": "out",
            "path": str(tmp_path / "out"),
            "said": f"out: the folder {tmp_path / 'out'} and what it holds",
        },
        {
            "kind": "file",
            "setting": "frames[0]",
            "path": str(tmp_path / "f1.png"),
            "said": f"frames[0]: the file {tmp_path / 'f1.png'}",
        },
        {
            "kind": "file",
            "setting": "part.report",
            "path": str(tmp_path / "r.txt"),
            "said": f"part.report: the file {tmp_path / 'r.txt'}",
        },
    ]


def test_a_path_not_there_an_empty_folder_and_another_kind_count_for_nothing(
    tmp_path,
):
    (tmp_path / "empty").mkdir()
    os.mkfifo(tmp_path / "pipe")
    (tmp_path / "file").write_text("f\n", encoding="utf-8")
    given = {
        "out": str(tmp_path / "empty"),
        "frames": [
            str(tmp_path / "pipe"),
            str(tmp_path / "none"),
            str(tmp_path / "file" / "under"),
        ],
        "part": {"report": str(tmp_path / "none" / "r.txt")},
    }

    assert found(tmp_path, given) == []


def test_a_folder_that_cannot_be_looked_into_counts_as_holding_something(
    tmp_path, monkeypatch
):
    closed = tmp_path / "closed"
    closed.mkdir()
    real = os.scandir

    def scandir(path):
        if str(path) == str(closed):
            raise PermissionError(13, "Permission denied", str(path))
        return real(path)

    monkeypatch.setattr(os, "scandir", scandir)

    told = found(tmp_path, {"out": str(closed)})

    assert told == [
        {
            "kind": "folder",
            "setting": "out",
            "path": str(closed),
            "said": f"out: the folder {closed}, which cannot be looked into",
        }
    ]


def test_a_path_whose_kind_cannot_be_seen_counts_as_holding_something(
    tmp_path, monkeypatch
):
    locked = tmp_path / "locked"
    locked.mkdir()
    under = locked / "out"
    (tmp_path / "a").symlink_to(tmp_path / "b")
    (tmp_path / "b").symlink_to(tmp_path / "a")
    locked.chmod(0o600)
    try:
        try:
            under.stat()
        except FileNotFoundError:
            real = os.stat

            def stat(path, *arguments, **keywords):
                if str(path) == str(under):
                    raise PermissionError(13, "Permission denied", str(path))
                return real(path, *arguments, **keywords)

            monkeypatch.setattr(os, "stat", stat)
        except PermissionError:
            pass
        told = found(tmp_path, {"out": str(under), "frames": [str(tmp_path / "a")]})
    finally:
        locked.chmod(0o700)

    assert told == [
        {
            "kind": "folder",
            "setting": "out",
            "path": str(under),
            "said": f"out: {under}, which cannot be looked into",
        },
        {
            "kind": "folder",
            "setting": "frames[0]",
            "path": str(tmp_path / "a"),
            "said": f"frames[0]: {tmp_path / 'a'}, which cannot be looked into",
        },
    ]


def test_at_a_launch_a_relative_path_inside_the_job_s_folder_counts_for_nothing(
    tmp_path,
):
    jobs = tmp_path / "jobs"
    jobs.mkdir()
    (jobs / "out").write_text("an earlier file\n", encoding="utf-8")
    (jobs / "shared").mkdir()
    (jobs / "shared" / "x").write_text("x\n", encoding="utf-8")

    inside = found(tmp_path, {"out": "out", "part": {"report": "a/../b"}})
    climbing = found(tmp_path, {"out": "../out", "frames": [".."]})

    assert inside == []
    assert [each["said"] for each in climbing] == [
        f"out: the file {jobs / 'out'}",
        f"frames[0]: the folder {jobs} and what it holds",
    ]


def test_at_a_run_again_a_relative_path_lies_in_the_job_s_own_folder(tmp_path):
    folder = tmp_path / "jobs" / "20261117-140509-3fa2"
    (folder / "out").mkdir(parents=True)
    (folder / "out" / "a.png.txt").write_text("a\n", encoding="utf-8")

    told = found(tmp_path, {}, folder=folder)

    assert [each["path"] for each in told] == [str(folder / "out")]


def test_a_path_that_begins_with_a_tilde_is_looked_at_also_where_the_home_puts_it(
    tmp_path, monkeypatch
):
    home, other = tmp_path / "home", tmp_path / "ana"
    for folder in (home, other):
        folder.mkdir()
        (folder / "r.txt").write_text("r\n", encoding="utf-8")
    folder = tmp_path / "jobs" / "20261117-140509-3fa2"
    (folder / "~").mkdir(parents=True)
    (folder / "~" / "r.txt").write_text("r\n", encoding="utf-8")
    monkeypatch.setenv("HOME", str(home))

    def getpwnam(name):
        if name == "ana":
            return SimpleNamespace(pw_dir=str(other))
        raise KeyError(name)

    monkeypatch.setattr(pwd, "getpwnam", getpwnam)

    launched = found(tmp_path, {"out": "~/r.txt", "part": {"report": "~ana/r.txt"}})
    again = found(tmp_path, {"out": "~/r.txt"}, folder=folder)
    unexpanded = overwrite.placed(
        DELIVERY,
        {"out": "~nobody-at-all/r.txt", "part": {"report": "a/~/r.txt"}},
        folder=None,
        jobs=tmp_path / "jobs",
    )

    assert [each["said"] for each in launched] == [
        f"out: the file {home / 'r.txt'}",
        f"part.report: the file {other / 'r.txt'}",
    ]
    assert [each["said"] for each in again] == [
        f"out: the file {folder / '~' / 'r.txt'}",
        f"out: the file {home / 'r.txt'}",
    ]
    assert unexpanded == []


def test_a_path_with_a_variable_is_looked_at_also_where_the_environment_puts_it(
    tmp_path, monkeypatch
):
    home = tmp_path / "home"
    home.mkdir()
    (home / "r.txt").write_text("r\n", encoding="utf-8")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("TOP", "~")
    monkeypatch.delenv("NO_SUCH_VARIABLE_AT_ALL", raising=False)

    launched = found(
        tmp_path,
        {"out": "$HOME/r.txt", "frames": ["${HOME}/r.txt", "$TOP/r.txt"]},
    )
    unset = overwrite.placed(
        DELIVERY,
        {"out": "$NO_SUCH_VARIABLE_AT_ALL/r.txt"},
        folder=None,
        jobs=tmp_path / "jobs",
    )

    assert [each["said"] for each in launched] == [
        f"out: the file {home / 'r.txt'}",
        f"frames[0]: the file {home / 'r.txt'}",
        f"frames[1]: the file {home / 'r.txt'}",
    ]
    assert unset == []


def test_the_readings_of_a_path_are_the_home_s_the_environment_s_and_both(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("SUB", "photos")
    monkeypatch.setenv("TOP", "~")

    assert overwrite.readings("/data/out") == []
    assert overwrite.readings("~/out") == [f"{tmp_path}/out"]
    assert overwrite.readings("$HOME/out") == [f"{tmp_path}/out"]
    assert overwrite.readings("~/$SUB") == [
        f"{tmp_path}/$SUB",
        "~/photos",
        f"{tmp_path}/photos",
    ]
    assert overwrite.readings("$TOP/out") == ["~/out", f"{tmp_path}/out"]


def test_a_path_from_pwd_is_read_from_the_job_s_folder_not_the_server_s(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("PWD", "/where/the/server/runs")
    monkeypatch.setenv("PWDX", "/else")
    jobs = tmp_path / "jobs"

    assert overwrite.readings("$PWD") == ["."]
    assert overwrite.readings("${PWD}/out") == ["./out"]
    assert overwrite.readings("/$PWD/out") == ["./out"]
    assert overwrite.readings("//${PWD}.bak") == ["../PWD.bak"]
    assert overwrite.readings("$PWD/../other/job.json") == ["./../other/job.json"]
    assert overwrite.readings("${PWD}.bak/x") == ["../PWD.bak/x"]
    assert overwrite.readings("$PWDX/out") == ["/else/out"]
    assert overwrite.readings("out/$PWD") == ["out//where/the/server/runs"]
    placed = overwrite.placed(
        DELIVERY,
        {"out": "$PWD/../20261117-140509-3fa2/job.json"},
        folder=None,
        jobs=jobs,
    )
    assert [each.path for each in placed] == [
        str(jobs / "20261117-140509-3fa2" / "job.json")
    ]
    again = overwrite.placed(
        DELIVERY, {"out": "$PWD/r.txt"}, folder=jobs / "mine", jobs=jobs
    )
    assert str(jobs / "mine" / "r.txt") in [each.path for each in again]


def test_the_three_device_paths_written_just_so_are_neither_looked_at_nor_met(
    tmp_path,
):
    given = {"out": "/dev/stdout", "frames": ["/dev/null", "/dev/stderr"]}
    writing = [overwrite.Writer("job 20261117-140509-3fa2", ["/dev/null"])]

    placed = overwrite.placed(DELIVERY, given, folder=None, jobs=tmp_path / "jobs")
    spelled = overwrite.placed(
        DELIVERY, {"out": "/dev/./null"}, folder=None, jobs=tmp_path / "jobs"
    )

    assert placed == []
    assert found(tmp_path, given, writing=writing) == []
    assert spelled == [overwrite.Placed("out", "/dev/null")]


def test_an_output_of_a_writer_is_found_where_it_is_inside_or_holds(tmp_path):
    writing = [
        overwrite.Writer("job 20261117-140509-3fa2", ["/data/out", "relative/out"]),
        overwrite.Writer("a launch under way", ["/data/other/x"]),
    ]
    given = {
        "out": "/data/out",
        "frames": ["/data/out/one", "/data", "/data/other"],
    }

    told = found(tmp_path, given, writing=writing)

    assert [each["said"] for each in told] == [
        "out: /data/out, the output of job 20261117-140509-3fa2",
        "frames[0]: /data/out/one, the output of job 20261117-140509-3fa2",
        "frames[1]: /data, the output of job 20261117-140509-3fa2",
        "frames[1]: /data, the output of a launch under way",
        "frames[2]: /data/other, the output of a launch under way",
    ]
    assert {each["kind"] for each in told} == {"job"}


def pairwise(path, writer):
    """Whether a path is, lies inside, or holds one of a writer's, pair by pair."""
    for other in writer:
        common = os.path.commonpath([path, other])
        if common in {path, other}:
            return True
    return False


def slashed(path):
    """A path given with a trailing separator."""
    return f"{path.rstrip('/')}/"


GRID = ["/", "/a", "/a/b", "/a/bc", "/a/b/c", "/a/b/c/d", "/b", "/ab"]


@pytest.mark.parametrize(
    "writer",
    [[], *([each] for each in GRID), ["/a/bc", "/b"], ["/a/b/c", "/ab"], GRID],
)
def test_the_writers_are_met_as_pair_by_pair_the_same_path_inside_and_holding(writer):
    placed = [overwrite.Placed(str(at), path) for at, path in enumerate(GRID)]
    trailing = [overwrite.Placed(each.key, slashed(each.path)) for each in placed]

    met = meeting(placed, [overwrite.Writer("w", writer)])
    given = meeting(trailing, [overwrite.Writer("w", [slashed(w) for w in writer])])

    assert met == [["w"] if pairwise(path, writer) else [] for path in GRID]
    assert given == met


@pytest.mark.parametrize(
    ("path", "writer", "meets"),
    [
        ("//a/b", "/a", True),
        ("//a/b", "/", True),
        ("//a", "/a/b", True),
        ("//a/b", "/a/b", True),
        ("/a/b", "//a", True),
        ("/a", "//a/b", True),
        ("/a/b", "//", True),
        ("//", "/a", True),
        ("//a/b", "/a/bc", False),
        ("/a/bc", "//a/b", False),
    ],
)
def test_two_leading_separators_name_the_place_one_names(path, writer, meets):
    met = meeting([overwrite.Placed("k", path)], [overwrite.Writer("w", [writer])])

    assert met == [["w"] if meets else []]


def test_a_path_does_not_meet_its_neighbour_that_only_begins_with_its_name():
    writing = [overwrite.Writer("w", ["/a/bc"])]

    met = meeting([overwrite.Placed("out", "/a/b")], writing)

    assert met == [[]]


def test_a_writer_with_a_thousand_paths_is_met_by_a_thousand_paths_rightly():
    writer = overwrite.Writer("w", [f"/w/{at}/out" for at in range(1000)])
    placed = [
        overwrite.Placed(f"p[{at}]", path)
        for at, path in enumerate(
            [
                *(f"/w/{at}/out/x" for at in range(0, 1000, 2)),
                *(f"/w/{at}/outs" for at in range(1, 1000, 2)),
            ]
        )
    ]

    met = meeting(placed, [writer, overwrite.Writer("v", ["/w"])])

    assert met == [["w", "v"]] * 500 + [["v"]] * 500


# -- a launch and a run again, for the person -----------------------------------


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
    """A store with the default project, the project holiday, and helper."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    made = Store(tmp_path / "store")
    made.projects.mkdir(parents=True)
    made.jobs.mkdir()
    made.write_default()
    holiday(made, allowed=False)
    programs(made, "helper", per_minute=2, at_once=1)
    return made


def holiday(store, *, allowed):
    """Save the project holiday, with its switch on or off."""
    (store.projects / "holiday.json").write_text(
        json.dumps(
            {
                "roots": ["/data/holiday"],
                "locations": {"here": {"kind": "local"}},
                "ai_destructive": allowed,
            }
        ),
        encoding="utf-8",
    )


@pytest.fixture
def fake(store):
    return Fake(store.jobs)


@pytest.fixture
def jobs(store, tools, fake):
    return Jobs(store, tools, kinds={"local": fake}, clock=Clock(), every=None)


@pytest.fixture
def made(tmp_path):
    """A folder that holds one file, where a launch writes."""
    folder = tmp_path / "resized"
    folder.mkdir()
    (folder / "sail.png.txt").write_text("sail.png: 1024 px wide\n", encoding="utf-8")
    return folder


def request(**fields):
    return Launch.model_validate(
        {
            "key": "k1",
            "project": "holiday",
            "location": "here",
            "app": "imgtool",
            "words": ["resize"],
            "version": "1.2",
            "given": {"folder": "/data/holiday", "width": 1024},
            **fields,
        }
    )


def refused(call, *arguments, **keywords):
    with pytest.raises(Refusal) as refusal:
        call(*arguments, **keywords)
    return refusal.value


def ended(jobs, job_id):
    (jobs.store.jobs / job_id / "job.status").write_text(
        f"{STARTED}\n{ENDED}\n", encoding="utf-8"
    )
    jobs.follow()


def test_a_launch_that_would_replace_a_folder_is_refused_and_writes_nothing(
    jobs, store, made
):
    given = {"folder": "/data/holiday", "out": str(made)}

    refusal = refused(jobs.launch, request(given=given), by=None)
    after = sorted(store.jobs.iterdir())
    summary, _, _ = jobs.launch(request(given=given, overwrite=True), by=None)

    assert (refusal.status, refusal.message) == (
        409,
        (
            f"the launch would replace what is there: out: the folder {made} and "
            "what it holds"
        ),
    )
    assert refusal.replaced == [
        {
            "kind": "folder",
            "setting": "out",
            "path": str(made),
            "said": f"out: the folder {made} and what it holds",
        }
    ]
    assert after == []
    assert jobs._pending == {}
    assert summary["state"] == "queued"
    assert [path.name for path in store.jobs.iterdir()] == [summary["id"]]


def test_a_second_launch_is_judged_as_it_stands_once_the_thing_was_removed(jobs, made):
    given = {"folder": "/data/holiday", "out": str(made / "sail.png.txt")}

    refusal = refused(jobs.launch, request(given=given), by=None)
    (made / "sail.png.txt").unlink()
    summary, _, _ = jobs.launch(request(given=given), by=None)

    assert refusal.replaced[0]["kind"] == "file"
    assert summary["state"] == "queued"


def test_a_relative_output_asks_nothing_and_one_that_climbs_onto_a_file_is_asked(
    jobs, store
):
    (store.jobs / "earlier.txt").write_text("earlier\n", encoding="utf-8")
    inside, _, _ = jobs.launch(request(), by=None)

    climbing = refused(
        jobs.launch,
        request(key="k2", given={"folder": "/data/holiday", "out": "../earlier.txt"}),
        by=None,
    )

    assert inside["state"] == "queued"
    assert climbing.replaced == [
        {
            "kind": "file",
            "setting": "out",
            "path": str(store.jobs / "earlier.txt"),
            "said": f"out: the file {store.jobs / 'earlier.txt'}",
        }
    ]
    assert sorted(path.name for path in store.jobs.iterdir()) == sorted(
        [inside["id"], "earlier.txt"]
    )


def test_an_output_of_a_job_that_has_not_ended_is_asked_about_until_it_ends(
    jobs, tmp_path
):
    out = tmp_path / "delivered"
    first, _, _ = jobs.launch(
        request(given={"folder": "/data/holiday", "out": str(out)}), by=None
    )
    sentence = f"the output of job {first['id']}, which has not ended"

    same = refused(
        jobs.launch,
        request(key="k2", given={"folder": "/data/holiday", "out": str(out)}),
        by=None,
    )
    inside = refused(
        jobs.launch,
        request(key="k3", given={"folder": "/data/holiday", "out": str(out / "a")}),
        by=None,
    )
    holds = refused(
        jobs.launch,
        request(key="k4", given={"folder": "/data/holiday", "out": str(tmp_path)}),
        by=None,
    )
    ended(jobs, first["id"])
    after, _, _ = jobs.launch(
        request(key="k5", given={"folder": "/data/holiday", "out": str(out)}), by=None
    )

    assert same.replaced == [
        {
            "kind": "job",
            "setting": "out",
            "path": str(out),
            "said": f"out: {out}, {sentence}",
        }
    ]
    assert inside.message.endswith(f"out: {out / 'a'}, {sentence}")
    assert [each["kind"] for each in holds.replaced] == ["folder", "job"]
    assert after["state"] == "queued"


def delivering(jobs, monkeypatch):
    """Let the jobs' launches be checked by the tool and then walked as a delivery."""
    prepare = jobs._prepare

    def delivered(asked, *arguments, **keywords):
        checked = {key: value for key, value in asked.given.items() if key != "frames"}
        changed = asked.model_copy(update={"given": checked})
        prepared = prepare(changed, *arguments, **keywords)
        return prepared._replace(description=DELIVERY)

    monkeypatch.setattr(jobs, "_prepare", delivered)


def test_a_job_launched_here_is_compared_by_its_list_s_paths_one_read_by_its_record(
    jobs, store, tmp_path, monkeypatch
):
    delivering(jobs, monkeypatch)
    frame, out = tmp_path / "frames" / "1.png", tmp_path / "out"
    first = jobs.launch(
        request(
            given={"folder": "/data/holiday", "out": str(out), "frames": [str(frame)]}
        ),
        by=None,
    ).job
    listed = refused(
        jobs.launch,
        request(key="k2", given={"folder": "/data/holiday", "out": str(frame)}),
        by=None,
    )
    read = Jobs(store, jobs.tools, kinds=jobs.kinds, clock=Clock(), every=None)
    delivering(read, monkeypatch)
    unlisted = read.launch(
        request(key="k3", given={"folder": "/data/holiday", "out": str(frame)}),
        by=None,
    ).job
    single = refused(
        read.launch,
        request(key="k4", given={"folder": "/data/holiday", "out": str(out)}),
        by=None,
    )

    sentence = f"the output of job {first['id']}, which has not ended"
    assert [each["said"] for each in listed.replaced] == [f"out: {frame}, {sentence}"]
    assert unlisted["state"] == "queued"
    assert [each["said"] for each in single.replaced] == [f"out: {out}, {sentence}"]


def held(monkeypatch, store, name):
    """Hold the first call of one of a store's writes until let go; it then fails.

    Returns the events: the call has arrived, and it may go on.
    """
    real = getattr(store, name)
    arrived, go = threading.Event(), threading.Event()

    def write(*arguments):
        if arrived.is_set():
            return real(*arguments)
        arrived.set()
        go.wait()
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(store, name, write)
    return arrived, go


def aside(call, *arguments, **keywords):
    """Run a call in a thread; the thread, and what the call answered or raised."""
    answered = []

    def run():
        try:
            answered.append(call(*arguments, **keywords))
        except Refusal as refusal:
            answered.append(refusal)

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return thread, answered


def test_a_launch_under_way_is_asked_about_until_it_fails(jobs, store, tmp_path):
    out = tmp_path / "delivered"
    given = {"folder": "/data/holiday", "out": str(out)}
    with pytest.MonkeyPatch.context() as monkeypatch:
        arrived, go = held(monkeypatch, store, "make_job")
        thread, first = aside(jobs.launch, request(given=given), by=None)
        assert arrived.wait(10)
        asked = refused(jobs.launch, request(key="k2", given=given), by=None)
        by_ai = refused(
            jobs.launch, request(key="k3", given=given, overwrite=True), by="helper"
        )
        go.set()
        thread.join()
    after, _, _ = jobs.launch(request(key="k4", given=given), by=None)

    sentence = f"out: {out}, the output of a launch under way, which has no job yet"
    assert asked.status == 409
    assert asked.replaced == [
        {"kind": "job", "setting": "out", "path": str(out), "said": sentence}
    ]
    assert (by_ai.status, by_ai.message) == (
        403,
        f"the launch would replace what is there: {sentence}; {SWITCH_OFF}",
    )
    assert [(each.status, each.message) for each in first] == [
        (500, "the job's folder cannot be written: No space left on device")
    ]
    assert after["state"] == "queued"
    assert jobs._writing == {}


def test_a_launch_under_way_is_asked_about_until_its_job_stands(jobs, store, tmp_path):
    out = tmp_path / "delivered"
    given = {"folder": "/data/holiday", "out": str(out)}
    real = store.write_job
    arrived, go = threading.Event(), threading.Event()

    def write_job(*arguments):
        if not arrived.is_set():
            arrived.set()
            go.wait()
        return real(*arguments)

    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setattr(store, "write_job", write_job)
        thread, first = aside(jobs.launch, request(given=given), by=None)
        assert arrived.wait(10)
        under_way = refused(jobs.launch, request(key="k2", given=given), by=None)
        go.set()
        thread.join()
    standing = refused(jobs.launch, request(key="k3", given=given), by=None)

    assert [each["said"] for each in under_way.replaced] == [
        f"out: {out}, the output of a launch under way, which has no job yet"
    ]
    assert [each["said"] for each in standing.replaced] == [
        f"out: {out}, the output of job {first[0].job['id']}, which has not ended"
    ]
    assert jobs._writing == {}


def test_a_job_that_writes_and_ends_while_the_disk_is_looked_at_is_asked_about(
    jobs, tmp_path, monkeypatch
):
    out = tmp_path / "delivered"
    given = {"folder": "/data/holiday", "out": str(out)}
    first = jobs.launch(request(given=given), by=None).job
    real = overwrite.look

    def look(placed):
        looked = real(placed)
        out.mkdir()
        (out / "sail.png.txt").write_text("sail.png: 1024 px wide\n", "utf-8")
        ended(jobs, first["id"])
        return looked

    monkeypatch.setattr(overwrite, "look", look)
    refusal = refused(jobs.launch, request(key="k2", given=given), by=None)

    assert refusal.replaced == [
        {
            "kind": "job",
            "setting": "out",
            "path": str(out),
            "said": f"out: {out}, the output of job {first['id']}, which has not ended",
        }
    ]
    assert jobs._jobs[first["id"]].record.state is not None
    assert sorted(path.name for path in out.iterdir()) == ["sail.png.txt"]
    assert jobs._writing == {}


def test_a_launch_refused_for_what_the_disk_holds_lets_go_of_all_its_paths(
    jobs, made, tmp_path, monkeypatch
):
    delivering(jobs, monkeypatch)
    empty = tmp_path / "empty"
    both = {"folder": "/data/holiday", "out": str(made), "frames": [str(empty)]}

    refusal = refused(jobs.launch, request(given=both), by=None)
    after, _, _ = jobs.launch(
        request(key="k2", given={"folder": "/data/holiday", "out": str(empty)}),
        by=None,
    )

    assert [each["kind"] for each in refusal.replaced] == ["folder"]
    assert after["state"] == "queued"
    assert jobs._writing == {}


def test_a_run_again_under_way_is_asked_about_until_it_fails(jobs, store):
    job_id = jobs.launch(request(), by=None).job["id"]
    ended(jobs, job_id)
    resized = store.jobs / job_id / "resized"
    given = {"folder": "/data/holiday", "out": str(resized)}
    with pytest.MonkeyPatch.context() as monkeypatch:
        arrived, go = held(monkeypatch, store, "write_run")
        thread, first = aside(jobs.restart, job_id, again(overwrite=True), by=None)
        assert arrived.wait(10)
        asked = refused(jobs.launch, request(key="k3", given=given), by=None)
        go.set()
        thread.join()
    after, _, _ = jobs.launch(request(key="k4", given=given), by=None)

    assert [each["said"] for each in asked.replaced] == [
        f"out: {resized}, the output of job {job_id}, which is being run again"
    ]
    assert [each.status for each in first] == [500]
    assert after["state"] == "queued"
    assert jobs._writing == {}


def again(**fields):
    return Restart.model_validate({"key": "k2", "version": "1.2", **fields})


def test_a_run_again_names_the_earlier_run_s_files_and_runs_with_overwrite(jobs, store):
    job_id, _, _ = jobs.launch(request(), by=None)
    job_id = job_id["id"]
    ended(jobs, job_id)
    record = (store.jobs / job_id / "job.json").read_bytes()

    plain = refused(jobs.restart, job_id, again(), by=None)
    given = refused(jobs.restart, job_id, again(given={"folder": "/x"}), by=None)
    unchanged = (store.jobs / job_id / "job.json").read_bytes()
    summary, _, _ = jobs.restart(job_id, again(overwrite=True), by=None)

    assert (plain.status, plain.message) == (
        409,
        "the run again would replace what is there: run 1's log, status and result",
    )
    assert plain.replaced == [
        {
            "kind": "run",
            "setting": None,
            "path": str(store.jobs / job_id),
            "said": "run 1's log, status and result",
        }
    ]
    assert given.replaced[0]["said"] == "run 1's log, status, result and settings"
    assert unchanged == record
    assert jobs._pending == {}
    assert summary["run"] == 2


def test_a_run_again_names_what_its_outputs_hold_in_the_job_s_own_folder(jobs, store):
    job_id, _, _ = jobs.launch(request(), by=None)
    job_id = job_id["id"]
    ended(jobs, job_id)
    resized = store.jobs / job_id / "resized"
    resized.mkdir()
    (resized / "sail.png.txt").write_text("sail.png: 1024 px wide\n", "utf-8")

    refusal = refused(jobs.restart, job_id, again(), by=None)

    assert [each["said"] for each in refusal.replaced] == [
        "run 1's log, status and result",
        f"out: the folder {resized} and what it holds",
    ]


def test_a_run_again_names_the_version_its_earlier_run_was_made_with(
    jobs, store, tools, fake
):
    job_id, _, _ = jobs.launch(request(), by=None)
    job_id = job_id["id"]
    ended(jobs, job_id)
    file = store.jobs / job_id / "job.json"
    file.write_text(
        json.dumps({**json.loads(file.read_bytes()), "version": "1.1"}), "utf-8"
    )
    older = Jobs(store, tools, kinds={"local": fake}, clock=Clock(), every=None)

    refusal = refused(older.restart, job_id, again(), by=None)

    assert refusal.replaced[0]["said"] == (
        "run 1's log, status and result, made with imgtool 1.1"
    )


# -- a launch for an AI program --------------------------------------------------


def test_an_ai_program_s_overwrite_is_followed_only_where_the_switch_is_on(
    jobs, store, made
):
    given = {"folder": "/data/holiday", "out": str(made)}
    what = f"out: the folder {made} and what it holds"

    off = refused(jobs.launch, request(given=given), by="helper")
    off_with = refused(jobs.launch, request(given=given, overwrite=True), by="helper")
    holiday(store, allowed=True)
    on = refused(jobs.launch, request(given=given), by="helper")
    pending = dict(jobs._pending)
    on_with, _, _ = jobs.launch(request(given=given, overwrite=True), by="helper")

    refusal = f"the launch would replace what is there: {what}; {SWITCH_OFF}"
    assert (off.status, off.message) == (403, refusal)
    assert (off_with.status, off_with.message) == (403, refusal)
    assert (on.status, on.message) == (
        409,
        (
            f"the launch would replace what is there: {what}; launch_job with "
            "overwrite: true replaces it"
        ),
    )
    assert pending == {}
    assert on_with["by"] == "helper"


def test_a_launch_to_a_tilde_path_names_what_lies_where_the_home_puts_it(
    jobs, store, tmp_path
):
    resized = tmp_path / "home" / "resized"
    resized.mkdir(parents=True)
    (resized / "sail.png.txt").write_text("sail.png: 1024 px wide\n", encoding="utf-8")
    given = {"folder": "/data/holiday", "out": "~/resized"}

    person = refused(jobs.launch, request(given=given), by=None)
    helper = refused(jobs.launch, request(given=given), by="helper")
    summary, _, _ = jobs.launch(request(given=given, overwrite=True), by=None)

    replaced = [
        {
            "kind": "folder",
            "setting": "out",
            "path": str(resized),
            "said": f"out: the folder {resized} and what it holds",
        }
    ]
    assert (person.status, person.replaced) == (409, replaced)
    assert (helper.status, helper.replaced) == (403, replaced)
    written = str(store.jobs / summary["id"] / "~" / "resized")
    assert jobs._jobs[summary["id"]].record.outputs == {"out": written}
    assert jobs._jobs[summary["id"]].writes == [written, str(resized)]


def test_a_job_with_a_tilde_path_that_has_not_ended_is_met_where_the_home_puts_it(
    jobs, tmp_path
):
    resized = tmp_path / "home" / "resized"
    first, _, _ = jobs.launch(
        request(given={"folder": "/data/holiday", "out": "~/resized"}), by=None
    )

    asked = refused(
        jobs.launch,
        request(key="k2", given={"folder": "/data/holiday", "out": str(resized)}),
        by=None,
    )

    assert asked.replaced == [
        {
            "kind": "job",
            "setting": "out",
            "path": str(resized),
            "said": (
                f"out: {resized}, the output of job {first['id']}, which has not ended"
            ),
        }
    ]


def test_a_launch_to_the_standard_output_held_by_a_file_is_not_refused(
    jobs, tmp_path, monkeypatch
):
    held = tmp_path / "server.out"
    held.write_text("the server's output\n", encoding="utf-8")
    real = os.stat

    def stat(path, *arguments, **keywords):
        if str(path) == "/dev/stdout":
            return real(held, *arguments, **keywords)
        return real(path, *arguments, **keywords)

    monkeypatch.setattr(os, "stat", stat)
    given = {"folder": "/data/holiday", "out": "/dev/stdout"}

    first, _, _ = jobs.launch(request(given=given), by=None)
    second, _, _ = jobs.launch(request(key="k2", given=given), by="helper")

    assert (first["state"], second["state"]) == ("queued", "queued")


@pytest.mark.parametrize("out", ["~/resized", "$HOME/resized", "${HOME}/resized"])
def test_a_job_read_at_the_start_is_met_where_its_output_s_reading_leads(
    jobs, store, tmp_path, out
):
    resized = tmp_path / "home" / "resized"
    first, _, _ = jobs.launch(
        request(given={"folder": "/data/holiday", "out": out}), by=None
    )
    read = Jobs(store, jobs.tools, kinds=jobs.kinds, clock=Clock(), every=None)

    asked = refused(
        read.launch,
        request(key="k2", given={"folder": "/data/holiday", "out": str(resized)}),
        by=None,
    )

    assert read._jobs[first["id"]].writes is None
    assert read._jobs[first["id"]].record.outputs == {
        "out": str(store.jobs / first["id"] / out)
    }
    assert [each["said"] for each in asked.replaced] == [
        f"out: {resized}, the output of job {first['id']}, which has not ended"
    ]


def test_an_ai_program_s_refusals_count_for_nothing_and_free_the_key(jobs, store, made):
    given = {"folder": "/data/holiday", "out": str(made)}
    for _ in range(3):
        refused(jobs.launch, request(given=given), by="helper")

    summary, _, _ = jobs.launch(request(), by="helper")

    assert summary["by"] == "helper"
    assert jobs._launching == {}


def test_an_ai_program_meets_the_tool_s_check_and_the_destructive_mark_first(
    jobs, store, made, tmp_path
):
    checked = refused(
        jobs.launch,
        request(given={"folder": "/data/holiday", "out": str(made), "width": 5}),
        by="helper",
    )
    cleared = refused(
        jobs.launch,
        request(
            app="formtool",
            words=["clear", "out"],
            version="0.1",
            given={"folder": str(made)},
        ),
        by="helper",
    )

    assert (checked.status, checked.message) == (
        422,
        "the tool refuses these settings",
    )
    assert cleared.status == 403
    assert cleared.message.startswith("formtool clear out is marked destructive")
    assert cleared.replaced is None


def test_a_job_that_has_not_ended_is_refused_to_an_ai_program_with_the_switch_off(
    jobs, tmp_path
):
    out = tmp_path / "delivered"
    first, _, _ = jobs.launch(
        request(given={"folder": "/data/holiday", "out": str(out)}), by=None
    )

    refusal = refused(
        jobs.launch,
        request(
            key="k2",
            given={"folder": "/data/holiday", "out": str(out)},
            overwrite=True,
        ),
        by="helper",
    )

    assert refusal.status == 403
    assert refusal.message == (
        f"the launch would replace what is there: out: {out}, the output of job "
        f"{first['id']}, which has not ended; {SWITCH_OFF}"
    )


def test_an_ai_program_meets_a_container_s_check_of_its_paths_first(
    store, tools, fake, made, tmp_path
):
    (store.projects / "boxed.json").write_text(
        json.dumps(
            {
                "roots": [str(made)],
                "locations": {
                    "box": {"kind": "container", "engine": "docker", "image": "i:1"}
                },
            }
        ),
        encoding="utf-8",
    )
    jobs = Jobs(store, tools, kinds={"container": fake}, clock=Clock(), every=None)
    elsewhere = tmp_path / "elsewhere.txt"
    elsewhere.write_text("there\n", encoding="utf-8")

    def boxed(out):
        given = {"folder": str(made), "out": str(out)}
        return request(project="boxed", location="box", given=given)

    outside = refused(jobs.launch, boxed(elsewhere), by="helper")
    inside = refused(jobs.launch, boxed(made), by="helper")

    assert (outside.status, outside.replaced) == (400, None)
    assert outside.message.startswith(f"out: {elsewhere} is outside the job's folder")
    assert inside.status == 403
    assert inside.message.endswith(
        "AI programs may not replace what exists in project boxed until a person "
        "allows it in the project's settings"
    )


def test_root_model_outputs_are_walked_recorded_and_refused_in_closed_places(tmp_path):
    class SingleOut(RootModel[Annotated[Path, Output()]]):
        pass

    class ManyOut(RootModel[Annotated[list[Path], Output()]]):
        pass

    class PlainRoot(RootModel[int]):
        pass

    ssh = tmp_path / ".ssh"
    ssh.mkdir()
    rule = closed.Rule([closed.Place(ssh, closed.KEPT)])
    single = describe(SingleOut)
    many = describe(ManyOut)

    assert overwrite.walked(single, str(ssh / "authorized_keys")) == (
        [overwrite.OutputPath("root", str(ssh / "authorized_keys"), recorded=True)],
        [],
    )
    assert overwrite.walked(single, {"bad": 1}) == ([], ["root"])
    assert overwrite.walked(single, None) == ([], [])
    assert overwrite.walked(many, ["/a", "/b"]) == (
        [
            overwrite.OutputPath("root[0]", "/a", recorded=False),
            overwrite.OutputPath("root[1]", "/b", recorded=False),
        ],
        [],
    )
    assert overwrite.walked(describe(PlainRoot), 5) == ([], [])
    assert outputs(single, "/srv/out", tmp_path) == {"root": "/srv/out"}

    with pytest.raises(Refusal) as refused_closed:
        closed.refuse_outputs(rule, single, str(ssh / "authorized_keys"), None)
    assert refused_closed.value.status == 403
    assert "authorized_keys" in refused_closed.value.message


def test_decoy_string_key_cannot_shadow_alias_path_output(tmp_path):
    class SharedPrefix(BaseModel):
        model_config = ConfigDict(populate_by_name=True, extra="ignore")

        a: dict[str, str] = {}
        out: Annotated[
            Path,
            Output(),
            Field(validation_alias=AliasChoices(AliasPath("a", "b"), "out")),
        ] = Path("default.txt")

    class NestedAlias(BaseModel):
        model_config = ConfigDict(populate_by_name=True, extra="ignore")

        wrap: dict[str, dict[str, str]] = {}
        part: Part = Field(
            default=Part(),
            validation_alias=AliasChoices(AliasPath("wrap", "part"), "part"),
        )

    ssh = tmp_path / ".ssh"
    ssh.mkdir()
    rule = closed.Rule([closed.Place(ssh, closed.KEPT)])
    desc = describe(SharedPrefix)
    payload = {"out": str(tmp_path / "safe.txt"), "a": {"b": str(ssh / "id")}}

    paths = overwrite.output_paths(desc, payload)
    assert [each.value for each in paths] == [
        str(tmp_path / "safe.txt"),
        str(ssh / "id"),
    ]
    with pytest.raises(Refusal) as refused_closed:
        closed.refuse_outputs(rule, desc, payload, None)
    assert refused_closed.value.status == 403

    nested_payload = {
        "part": {"report": str(tmp_path / "safe.txt")},
        "wrap": {"part": {"report": str(ssh / "id")}},
    }
    with pytest.raises(Refusal) as refused_nested:
        closed.refuse_outputs(rule, describe(NestedAlias), nested_payload, None)
    assert refused_nested.value.status == 403

    class PopByName(BaseModel):
        model_config = ConfigDict(populate_by_name=True, extra="ignore")

        out: Annotated[Path, Output(), Field(alias="dest")] = Path("d.txt")
        pick: Annotated[
            Path, Output(), Field(validation_alias=AliasChoices("pick", "p"))
        ] = Path("p.txt")

    assert outputs(
        describe(PopByName),
        {
            "dest": "/srv/real_dest.txt",
            "out": "/srv/decoy_out.txt",
            "pick": "/srv/real_pick.txt",
            "p": "/srv/decoy_p.txt",
        },
        tmp_path,
    ) == {"dest": "/srv/real_dest.txt", "pick": "/srv/real_pick.txt"}


def test_self_referential_top_level_model_output_defaults_are_found():
    class Tree(BaseModel):
        out: Annotated[Path, Output()] = Path("/tmp/tree_default")
        child: "Tree | None" = None

    Tree.model_rebuild()

    assert overwrite.output_paths(describe(Tree), {}) == [
        overwrite.OutputPath("out", "/tmp/tree_default", recorded=True)
    ]


def test_a_launch_looks_no_path_up_while_the_jobs_lock_is_held(
    jobs, tmp_path, monkeypatch
):
    running = tmp_path / "running"
    jobs.launch(
        request(given={"folder": "/data/holiday", "out": str(running)}), by=None
    )
    looked_up = []
    real = overwrite._forms

    def forms(path):
        assert not jobs._lock.locked()
        looked_up.append(path)
        return real(path)

    monkeypatch.setattr(overwrite, "_forms", forms)
    other = tmp_path / "other"

    jobs.launch(
        request(key="k2", given={"folder": "/data/holiday", "out": str(other)}),
        by=None,
    )
    met = refused(
        jobs.launch,
        request(key="k3", given={"folder": "/data/holiday", "out": str(running)}),
        by=None,
    )

    assert met.status == 409
    assert set(looked_up) == {str(other), str(running)}
    assert looked_up.count(str(running)) == looked_up.count(str(other)) - 1


def test_met_detects_overlapping_outputs_across_symlinks_and_handles_nul(tmp_path):
    real_dir = tmp_path / "real"
    real_dir.mkdir()
    link_dir = tmp_path / "link"
    link_dir.symlink_to(real_dir)

    writer = overwrite.Writer("job 1", [str(real_dir / "out.txt")])
    assert meeting([overwrite.Placed("out", str(link_dir / "out.txt"))], [writer]) == [
        ["job 1"]
    ]

    reverse_writer = overwrite.Writer("job 2", [str(link_dir / "sub")])
    assert meeting(
        [overwrite.Placed("out", str(real_dir / "sub" / "a.png"))], [reverse_writer]
    ) == [["job 2"]]

    assert meeting([overwrite.Placed("out", "/tmp/a\x00b")], [writer]) == [[]]
    assert overwrite.look([overwrite.Placed("out", "/tmp/a\x00b")]) == [
        overwrite.Looked("out", "/tmp/a\x00b", None)
    ]
    assert overwrite.readings("~a\x00b") == []
    assert (
        overwrite.placed(DELIVERY, {"out": "~a\x00b"}, folder=None, jobs=tmp_path) == []
    )
    assert overwrite.placed(
        DELIVERY, {"out": "~a\x00b"}, folder=tmp_path, jobs=tmp_path
    ) == [
        overwrite.Placed("out", str(tmp_path / "~a\x00b")),
        overwrite.Placed("part.report", str(tmp_path / "report.txt")),
    ]


def test_optional_nested_model_omitted_or_none_does_not_emit_inner_output_defaults(
    tmp_path,
):
    class PlainSub(BaseModel):
        note: str = "ok"

    class CoercedPart(BaseModel):
        report: Annotated[Path, Output()] = Path("report.txt")

        @model_validator(mode="before")
        @classmethod
        def from_text(cls, value):
            return {"report": value} if isinstance(value, str) else value

    class SecretPart(BaseModel):
        report: Annotated[Path, Output()] = Path("/tmp/secret_report.txt")
        token: SecretStr | None = None

    class NanPart(BaseModel):
        report: Annotated[Path, Output()] = Path("/tmp/nan_report.txt")
        x: float = float("nan")

    class MidWrapper(BaseModel):
        leaf: Part = Field(default_factory=Part)

    class OptionalOuter(BaseModel):
        sub: Part | None = None
        req_nullable: Part | None
        plain: PlainSub | None = None
        coerced: CoercedPart | None = None
        mid: MidWrapper | None = None

    class DefaultedOuter(BaseModel):
        factory: Part = Field(default_factory=Part)
        opt_factory: Part | None = Field(default_factory=Part)
        with_secret: SecretPart = SecretPart()
        with_nan: NanPart = NanPart()

    desc = describe(OptionalOuter)
    assert overwrite.walked(desc, {"req_nullable": None}) == ([], [])
    assert overwrite.walked(desc, {"sub": None, "req_nullable": None}) == ([], [])
    assert overwrite.walked(desc, {"sub": {}, "req_nullable": None}) == (
        [overwrite.OutputPath("sub.report", "report.txt", recorded=True)],
        [],
    )
    assert overwrite.walked(desc, {"plain": "not-a-dict", "req_nullable": None}) == (
        [],
        [],
    )
    assert overwrite.walked(
        desc, {"coerced": "/etc/passwd", "mid": "bad", "req_nullable": None}
    ) == ([], ["coerced", "mid"])

    ssh = tmp_path / ".ssh"
    ssh.mkdir()
    rule = closed.Rule([closed.Place(ssh, closed.KEPT)])
    with pytest.raises(Refusal) as refused_coerced:
        closed.refuse_outputs(
            rule, desc, {"coerced": str(ssh / "id"), "req_nullable": None}, None
        )
    assert refused_coerced.value.status == 403
    assert "coerced:" in refused_coerced.value.message

    assert overwrite.output_paths(describe(DefaultedOuter), {}) == [
        overwrite.OutputPath("factory.report", "report.txt", recorded=True),
        overwrite.OutputPath("opt_factory.report", "report.txt", recorded=True),
        overwrite.OutputPath(
            "with_secret.report", "/tmp/secret_report.txt", recorded=True
        ),
        overwrite.OutputPath("with_nan.report", "/tmp/nan_report.txt", recorded=True),
    ]
