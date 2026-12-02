"""A container: a job's tool run in docker, podman or apptainer on this machine."""

import contextlib
import json
import os
import re
import signal
import subprocess
import time
from pathlib import Path
from typing import Annotated

import imgtool
import pytest
from conftest import RECORD, Clock, Fake, alive, end, fresh_id
from pydantic import AliasPath, BaseModel, Field, RootModel

from typantic import Output
from typantic.description import describe
from typantic.entry import RESULT
from typantic.server import jobs as jobs_module
from typantic.server._subprocess import run_tool
from typantic.server.jobs import Jobs, Launch, Restart
from typantic.server.locations import Accepted, Container, Here
from typantic.server.script import contained, container_name, script
from typantic.server.states import Gone, Listed, read
from typantic.server.store import Container as ContainerSettings
from typantic.server.store import Record, Store
from typantic.server.tools import Refusal, Tool, Tools

BIN = Path(__file__).parent / "bin"
DEADLINE = 30.0
HOST = os.uname().nodename
ENGINES = ["docker", "podman", "apptainer"]
IMAGES = {
    "docker": "example/imgtool:1.2",
    "podman": "example/imgtool:1.2",
    "apptainer": "/images/imgtool-1.2.sif",
}
STANDIN = Tool(
    "imgtool",
    "imgtool",
    str(BIN / "imgtool-standin"),
    "1.2",
    None,
    (
        {
            "words": ["resize"],
            "help": "",
            "marks": [],
            "description": describe(imgtool.Resize),
        },
    ),
)
"""The stand-in of a tool, whose settings file names what it does."""


@pytest.fixture(autouse=True)
def zone(monkeypatch):
    """Messages show times in Berlin, an hour ahead of UTC in November."""
    monkeypatch.setenv("TZ", "Europe/Berlin")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def until(condition):
    """Wait until a condition holds, at most DEADLINE seconds; what it gave."""
    deadline = time.monotonic() + DEADLINE
    while not (held := condition()):
        assert time.monotonic() < deadline, "the condition did not come to hold"
        time.sleep(0.01)
    return held


def scripts(root):
    """The pids of the job scripts under a folder that run now, as ``ps`` shows them."""
    listed = subprocess.run(  # noqa: S603 - the system's ps, no shell
        ["ps", "-ww", "-o", "pid=,args=", "-u", str(os.getuid())],  # noqa: S607
        capture_output=True,
        text=True,
        check=True,
    )
    found = []
    for line in listed.stdout.splitlines():
        pid, _, args = line.strip().partition(" ")
        if args.startswith(f"/bin/sh {root}/") and args.endswith("/job.sh"):
            found.append(int(pid))
    return found


class Engines:
    """The engines' stand-in's state: the calls it took, the containers it runs."""

    def __init__(self, state):
        self.state = state

    def calls(self, word=""):
        """The calls taken, those that hold a word where given."""
        calls = self.state / "calls"
        lines = calls.read_text(encoding="utf-8").splitlines() if calls.exists() else []
        return [line for line in lines if word in line]

    def running(self):
        """The pid of each container that runs now, by its name."""
        found = {}
        for record in sorted((self.state / "containers").glob("*")):
            with contextlib.suppress(OSError, ValueError):
                pid = int(record.read_text(encoding="utf-8"))
                if alive(pid) and os.getpgid(pid) == pid:
                    found[record.name] = pid
        return found


@pytest.fixture
def engines(tmp_path, monkeypatch):
    """The engines' stand-in first on PATH; whatever it started ends with the test.

    Every job script under the test's folder and every container the stand-in
    runs is killed, with its process group.
    """
    state = tmp_path / "standins"
    state.mkdir()
    monkeypatch.setenv("PATH", f"{BIN}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("STANDIN_STATE", str(state))
    monkeypatch.setenv("STANDIN_RESULT", RESULT)
    made = Engines(state)
    yield made
    deadline = time.monotonic() + DEADLINE
    while left := [*scripts(tmp_path), *made.running().values()]:
        for pid in left:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(pid, signal.SIGKILL)
        assert time.monotonic() < deadline, f"processes are left running: {left}"
        time.sleep(0.01)


@pytest.fixture
def standin_tool(tmp_path, monkeypatch, engines):
    """The stand-in tool, found by its name ``imgtool`` on PATH, as in an image."""
    folder = tmp_path / "image"
    folder.mkdir()
    (folder / "imgtool").symlink_to(BIN / "imgtool-standin")
    monkeypatch.setenv(
        "PATH", f"{BIN}{os.pathsep}{folder}{os.pathsep}{os.environ['PATH']}"
    )
    return engines


def boxed(engine):
    return ContainerSettings(kind="container", engine=engine, image=IMAGES[engine])


def record(engine="docker", **fields):
    """A job's record in a container of an engine, under a fresh id."""
    return Record.model_validate(
        {
            **RECORD,
            "id": fresh_id(),
            "location": {"name": engine, **boxed(engine).model_dump()},
            "scheduler_id": None,
            "state": None,
            **fields,
        }
    )


@pytest.fixture
def container(tmp_path, standin_tool):
    """The container kind over a store's jobs; every script it started ends."""
    made = Container(tmp_path / "a store" / "jobs", runner=standins())
    yield made
    for process in made._started:
        end(process)


def prepared(kind, engine, mode, roots=()):
    """A job's folder with its files, as a launch writes them, for the stand-in tool."""
    job = record(engine=engine)
    folder = kind.jobs / job.id
    folder.mkdir(parents=True)
    parts = kind.parts(job, boxed(engine), STANDIN, list(roots))
    text = script(folder, 1, parts, unset=[], expected="imgtool 1.2")
    (folder / "job.sh").write_text(text, encoding="utf-8")
    (folder / "job.run").write_text("1\n", encoding="utf-8")
    settings = json.dumps({"mode": mode}, indent=2)
    (folder / "job.settings.json").write_text(f"{settings}\n", "utf-8")
    return job, folder


def logged(folder, line):
    log = folder / "job.log"
    return lambda: log.exists() and line in log.read_text(encoding="utf-8").split("\n")


def grows(folder):
    """Wait until a job's log has grown."""
    log = folder / "job.log"
    seen = log.stat().st_size
    until(lambda: log.stat().st_size > seen)


def standins(timeout=DEADLINE):
    return lambda argv: run_tool(argv, timeout=timeout)


@pytest.mark.parametrize("engine", ENGINES)
def test_each_engine_runs_the_tool_in_the_job_s_folder_and_passes_its_result(
    tmp_path, container, standin_tool, engine
):
    job, folder = prepared(container, engine, "ok", [str(tmp_path / "data")])

    started = container.start(folder, job)
    until(lambda: read(folder, 1).end)

    assert started == Accepted(None)
    assert read(folder, 1).end.status == 0
    assert (folder / "job.log").read_text("utf-8") == "a.png: 800 px wide\n"
    assert json.loads((folder / "job.result.json").read_text("utf-8")) == {"images": 1}
    verb = "exec" if engine == "apptainer" else "run"
    assert [call.split()[:2] for call in standin_tool.calls()] == [[engine, verb]] * 2
    assert standin_tool.running() == {}


@pytest.mark.parametrize("engine", ENGINES)
def test_a_stop_reaches_the_tool_in_its_container(
    tmp_path, container, standin_tool, engine
):
    kind = container
    job, folder = prepared(kind, engine, "sleep")
    kind.start(folder, job)
    until(logged(folder, "waiting"))

    listed = kind.observe([job])
    taken = kind.signal(job, listed["ps"][job.id], "TERM")
    until(lambda: read(folder, 1).end)
    until(lambda: not scripts(tmp_path))
    gone = kind.observe([job])

    pid = read(folder, 1).started.pid
    assert listed == {"ps": {job.id: Listed(pid, HOST, None)}}
    assert taken is True
    assert read(folder, 1).end.status == 143
    assert gone == {"ps": {job.id: Gone(None)}}
    assert standin_tool.calls(" kill ") == []


@pytest.mark.parametrize("engine", ["docker", "podman"])
def test_a_killed_client_leaves_its_container_which_the_kill_ends_by_name(
    tmp_path, container, standin_tool, engine
):
    kind = container
    job, folder = prepared(kind, engine, "ignore")
    kind.start(folder, job)
    until(logged(folder, "waiting"))
    listed = kind.observe([job])["ps"][job.id]

    kind.signal(job, listed, "TERM")
    grows(folder)
    Here.signal(kind, job, listed, "KILL")
    until(lambda: not scripts(tmp_path))
    grows(folder)
    left = standin_tool.running()
    taken = kind.signal(job, listed, "KILL")
    until(lambda: not standin_tool.running())

    name = container_name(job.id, 1)
    assert list(left) == [name]
    assert taken is True
    assert standin_tool.calls(" kill ") == [f"{engine} kill {name}"]
    assert read(folder, 1).end is None


def test_apptainer_s_tool_ends_with_the_script_s_group(
    tmp_path, container, standin_tool
):
    kind = container
    job, folder = prepared(kind, "apptainer", "ignore")
    kind.start(folder, job)
    until(logged(folder, "waiting"))
    listed = kind.observe([job])["ps"][job.id]

    kind.signal(job, listed, "TERM")
    grows(folder)
    taken = kind.signal(job, listed, "KILL")
    until(lambda: not scripts(tmp_path))
    size = (folder / "job.log").stat().st_size
    until(lambda: kind.observe([job]) == {"ps": {job.id: Gone(None)}})

    assert taken is True
    assert (folder / "job.log").stat().st_size == size
    assert standin_tool.calls(" kill ") == []
    assert read(folder, 1).end is None


def test_a_kill_the_engine_cannot_run_or_answer_still_counts_as_sent(
    tmp_path, monkeypatch
):
    def refusing(argv):
        raise OSError(2, "No such file or directory")

    def silent(argv):
        raise subprocess.TimeoutExpired(argv, 30)

    monkeypatch.setattr(os, "killpg", lambda pid, number: None)
    job = record()
    listed = Listed(os.getpgid(0), HOST, None)

    taken = [
        Container(tmp_path, runner=runner).signal(job, listed, "KILL")
        for runner in (refusing, silent)
    ]

    assert taken == [True, True]


def test_a_secret_s_variable_is_passed_to_docker_and_podman_alone(tmp_path):
    tool = Tool(
        "imgtool",
        "imgtool",
        "/venv/bin/imgtool",
        "1.2",
        None,
        (
            {
                "words": ["upload"],
                "help": "",
                "marks": [],
                "description": describe(imgtool.Upload),
            },
        ),
    )
    job = record(words=["upload"])

    commands = {
        engine: Container(tmp_path).parts(job, boxed(engine), tool, []).command
        for engine in ENGINES
    }

    assert " -e IMGTOOL_TOKEN example/imgtool:1.2 imgtool upload " in commands["docker"]
    assert " -e IMGTOOL_TOKEN example/imgtool:1.2 imgtool upload " in commands["podman"]
    assert "IMGTOOL_TOKEN" not in commands["apptainer"]


@pytest.mark.parametrize(
    ("argv", "status", "said"),
    [
        pytest.param(
            ["docker", "run", "--userns=keep-id", "i", "true"],
            2,
            "unknown flag: --userns=keep-id\n",
            id="docker: podman's user namespace",
        ),
        pytest.param(
            ["podman", "run", "--user", "1:1", "i", "true"],
            2,
            "unknown flag: --user\n",
            id="podman: docker's user",
        ),
        pytest.param(
            ["apptainer", "exec", "-v", "/a:/a", "i", "true"],
            2,
            "unknown flag: -v\n",
            id="apptainer: docker's bind",
        ),
        pytest.param(
            ["docker", "run", "--rm", "i"],
            2,
            "docker stand-in: give an image and a command\n",
            id="no command",
        ),
        pytest.param(
            ["docker", "run", "--name"],
            2,
            "flag needs an argument: --name\n",
            id="a flag without its value",
        ),
        pytest.param(
            ["docker", "exec", "x", "true"],
            2,
            "docker stand-in: no command 'exec'\n",
            id="docker exec",
        ),
        pytest.param(
            ["apptainer", "kill", "x"],
            2,
            "apptainer stand-in: no command 'kill'\n",
            id="apptainer kill",
        ),
        pytest.param(
            ["podman", "kill"],
            2,
            "podman stand-in: give one name to kill\n",
            id="kill without a name",
        ),
        pytest.param(
            ["docker", "kill", "--signal=TERM"],
            2,
            "unknown flag: --signal=TERM\n",
            id="kill with a flag",
        ),
        pytest.param(
            ["docker", "kill", "gone"],
            1,
            "Error response from daemon: No such container: gone\n",
            id="kill of a container that does not run",
        ),
    ],
)
def test_the_stand_in_refuses_what_it_does_not_know(engines, argv, status, said):
    done = subprocess.run(  # noqa: S603 - a stand-in, no shell
        [BIN / argv[0], *argv[1:]], capture_output=True, text=True, check=False
    )

    assert (done.returncode, done.stderr) == (status, said)
    assert engines.calls() == [" ".join(argv)]


def test_the_stand_in_hands_apptainer_s_variables_on_without_their_prefix(
    engines, monkeypatch
):
    monkeypatch.delenv("STANDIN_RESULT")
    monkeypatch.setenv("APPTAINERENV_FIRST", "one")
    monkeypatch.setenv("APPTAINERENV_SECOND", "two words; $HOME")
    monkeypatch.delenv("FIRST", raising=False)
    monkeypatch.delenv("SECOND", raising=False)
    shown = 'printf "%s|%s\\n" "$FIRST" "$SECOND"'

    done = subprocess.run(  # noqa: S603 - a stand-in, no shell
        [BIN / "apptainer", "exec", IMAGES["apptainer"], "sh", "-c", shown],
        capture_output=True,
        text=True,
        check=False,
    )

    assert (done.returncode, done.stdout) == (0, "one|two words; $HOME\n")


@pytest.fixture(scope="module")
def tools():
    """The tools installed beside the tests, described once for the module."""
    return Tools()


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    made = Store(tmp_path / "a store")
    made.projects.mkdir(parents=True)
    made.jobs.mkdir()
    made.write_default()
    (tmp_path / "data").mkdir()
    (made.projects / "boxed.json").write_text(
        json.dumps(
            {
                "roots": [str(tmp_path / "data")],
                "locations": {engine: boxed(engine).model_dump() for engine in ENGINES},
            }
        ),
        encoding="utf-8",
    )
    return made


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def boxes(store, tools, engines, clock):
    """Jobs in the stand-in's containers, asked at every pass."""
    kind = Container(store.jobs, runner=standins(), interval=0)
    return Jobs(store, tools, kinds={"container": kind}, clock=clock, every=None)


@pytest.fixture
def images(tmp_path):
    made = tmp_path / "data" / "images"
    made.mkdir(parents=True)
    for name in ("a.png", "b.png"):
        (made / name).write_bytes(b"")
    return made


def launch(jobs, engine, words, given, *, key="k1"):
    asked = {
        "key": key,
        "project": "boxed",
        "location": engine,
        "app": "imgtool",
        "words": words,
        "version": "1.2",
        "given": given,
    }
    summary, _, _ = jobs.launch(Launch.model_validate(asked), by=None)
    return summary


def following(jobs, job_id, condition):
    """Follow the jobs until a job's summary meets a condition; that summary."""
    deadline = time.monotonic() + DEADLINE
    while True:
        jobs.follow()
        summary = jobs.job(job_id)["job"]
        if condition(summary):
            return summary
        assert time.monotonic() < deadline, f"the job stayed {summary}"
        time.sleep(0.02)


def shown(summary):
    return summary["state"], summary["message"]


def final(summary):
    return summary["state"] in {"done", "stopped", "failed"}


def printing(jobs, job_id):
    log = jobs.store.jobs / job_id / "job.log"

    def running(summary):
        printed = log.exists() and "waited 0 s" in log.read_text("utf-8")
        return summary["state"] == "running" and printed

    return running


SINCE = re.compile(rf"on {re.escape(HOST)} since \d\d:\d\d")


@pytest.mark.parametrize("engine", ENGINES)
def test_a_job_runs_in_each_engine_and_ends_with_its_result(
    boxes, engines, images, engine
):
    summary = launch(boxes, engine, ["resize"], {"folder": str(images), "width": 1024})
    folder = boxes.store.jobs / summary["id"]

    done = following(boxes, summary["id"], final)

    assert shown(summary) == ("queued", "starting")
    assert shown(done) == ("done", "exit status 0")
    assert json.loads((folder / "job.result.json").read_text("utf-8")) == {"images": 2}
    assert (folder / "resized" / "a.png.txt").read_text("utf-8") == (
        "a.png: 1024 px wide\n"
    )
    job = Record.model_validate_json((folder / "job.json").read_text("utf-8"))
    tool = next(tool for tool in boxes.tools.read() if tool.name == "imgtool")
    parts = boxes.kinds["container"].parts(
        job, boxed(engine), tool, [str(images.parent)]
    )
    text = (folder / "job.sh").read_text("utf-8")
    assert f"if ! said=$({parts.version}); then\n" in text
    assert f"\n{parts.command}\n" in text
    assert [call.split()[0] for call in engines.calls()] == [engine, engine]


@pytest.mark.parametrize("engine", ENGINES)
def test_a_running_job_in_a_container_is_stopped(boxes, engines, engine):
    job_id = launch(boxes, engine, ["wait"], {"seconds": 600})["id"]
    running = following(boxes, job_id, printing(boxes, job_id))

    _, sent, _ = boxes.stop(job_id, by=None)
    done = following(boxes, job_id, final)

    assert SINCE.fullmatch(running["message"])
    assert sent is True
    assert shown(done) == ("stopped", "stopped on request; exit status 143")
    assert engines.calls(" kill ") == []
    assert engines.running() == {}


def test_a_job_that_ignores_term_gets_kill_and_its_container_is_killed(
    boxes, engines, clock, tmp_path
):
    job_id = launch(boxes, "docker", ["wait"], {"seconds": 600, "ignore_term": True})[
        "id"
    ]
    following(boxes, job_id, printing(boxes, job_id))
    folder = boxes.store.jobs / job_id

    _, sent, _ = boxes.stop(job_id, by=None)
    grows(folder)
    boxes.follow()
    before = (engines.calls(" kill "), list(engines.running()))
    clock.advance(30)
    boxes.follow()
    until(lambda: not scripts(tmp_path) and not engines.running())
    boxes.follow()
    clock.advance(2)
    done = following(boxes, job_id, final)

    name = container_name(job_id, 1)
    assert sent is True
    assert before == ([], [name])
    assert engines.calls(" kill ") == [f"docker kill {name}"]
    assert shown(done) == ("stopped", "stopped on request; ended without a status")


def test_a_job_that_ended_runs_again_in_a_container_of_its_new_run(
    boxes, engines, images
):
    job_id = launch(boxes, "podman", ["resize"], {"folder": str(images)})["id"]
    following(boxes, job_id, final)

    summary, existing, _ = boxes.restart(
        job_id,
        Restart.model_validate({"overwrite": True, "key": "k2", "version": "1.2"}),
        by=None,
    )
    done = following(boxes, job_id, final)

    folder = boxes.store.jobs / job_id
    assert (existing, summary["run"]) == (False, 2)
    assert shown(done) == ("done", "exit status 0")
    assert read(folder, 2).end.status == 0
    assert f"--name {container_name(job_id, 2)} " in (folder / "job.sh").read_text(
        "utf-8"
    )
    assert len(engines.calls("podman run --rm --init --name ")) == 2


OUTSIDE = (
    "is outside the job's folder and the project's roots, which is all a container sees"
)


@pytest.fixture
def fake(store):
    return Fake(store.jobs)


@pytest.fixture
def ruled(store, tools, fake):
    """Jobs whose containers run nothing: the output rule is all that is looked at."""
    return Jobs(store, tools, kinds={"container": fake}, clock=Clock(), every=None)


def refusal(call, *arguments, **keywords):
    with pytest.raises(Refusal) as refused:
        call(*arguments, **keywords)
    error = refused.value
    return error.status, error.message


@pytest.mark.parametrize(
    "out",
    [
        pytest.param("resized", id="relative"),
        pytest.param("./a/../b", id="relative, back inside"),
        pytest.param("", id="the job's folder"),
        pytest.param("{root}", id="the root"),
        pytest.param("{root}/2026-11-16/resized", id="inside the root"),
    ],
)
def test_an_output_inside_the_job_s_folder_or_a_root_is_launched(
    ruled, fake, tmp_path, out
):
    given = {"folder": "/data", "out": out.format(root=tmp_path / "data")}

    launch(ruled, "docker", ["resize"], given)

    assert len(fake.started) == 1


@pytest.mark.parametrize(
    ("out", "told"),
    [
        pytest.param("/scratch/ana/resized", "/scratch/ana/resized", id="elsewhere"),
        pytest.param("{root}x/resized", "{root}x/resized", id="beside the root"),
        pytest.param("../elsewhere", "../elsewhere", id="climbing out"),
        pytest.param("..", "..", id="the store's jobs"),
        pytest.param("{root}/../resized", "{tmp}/resized", id="out of the root"),
    ],
)
def test_an_output_a_container_does_not_see_refuses_the_launch(
    ruled, fake, tmp_path, out, told
):
    root = tmp_path / "data"
    given = {"folder": "/data", "out": out.format(root=root)}

    status, message = refusal(launch, ruled, "apptainer", ["resize"], given)

    path = told.format(root=root, tmp=tmp_path)
    assert (status, message) == (400, f"out: {path} {OUTSIDE}")
    assert list(ruled.store.jobs.iterdir()) == []
    assert fake.started == []
    assert ruled._pending == {}


def test_an_output_outside_is_launched_where_no_container_runs_the_job(
    store, tools, fake
):
    jobs = Jobs(store, tools, kinds={"local": fake}, clock=Clock(), every=None)
    asked = {
        "key": "k1",
        "project": "default",
        "location": "here",
        "app": "imgtool",
        "words": ["resize"],
        "version": "1.2",
        "given": {"folder": "/data", "out": "/scratch/ana/resized"},
    }

    jobs.launch(Launch.model_validate(asked), by=None)

    assert len(fake.started) == 1


class Delivery(BaseModel):
    folder: Annotated[Path, Output()] = Path("delivered")


class Export(BaseModel):
    out: Annotated[Path, Output()] = Path("exported")
    log: Annotated[Path, Output()] = Path("/var/log/export")
    delivery: Delivery = Delivery()


def test_every_output_a_container_does_not_see_is_named():
    given = {"out": "/scratch/out", "delivery": {"folder": "/srv/raw/in"}}

    with pytest.raises(Refusal) as refused:
        jobs_module._contain(describe(Export), given, None, ["/srv/raw"])

    assert refused.value.status == 400
    assert refused.value.message == (
        f"out: /scratch/out {OUTSIDE}; log: /var/log/export {OUTSIDE}"
    )


def test_contain_checks_lists_alias_paths_and_root_models():
    class Varied(BaseModel):
        many: Annotated[list[Path], Output()] = [Path("/outside/lost.txt")]
        aliased: Annotated[
            Path, Output(), Field(validation_alias=AliasPath("meta", "out"))
        ] = Path("/outside/aliased.txt")
        sink: Annotated[Path, Output()] = Path("/dev/null")

    class RootOut(RootModel[Annotated[Path, Output()]]):
        pass

    with pytest.raises(Refusal) as refused_varied:
        jobs_module._contain(describe(Varied), {}, None, ["/srv/raw"])
    assert refused_varied.value.status == 400
    assert refused_varied.value.message == (
        f"many[0]: /outside/lost.txt {OUTSIDE}; "
        f"meta.out: /outside/aliased.txt {OUTSIDE}"
    )

    jobs_module._contain(
        describe(Varied),
        {"many": ["/srv/raw/ok.txt", "/dev/null"], "meta": {"out": "/srv/raw/a.txt"}},
        None,
        ["/srv/raw"],
    )

    with pytest.raises(Refusal) as refused_root:
        jobs_module._contain(describe(RootOut), "/outside/root.txt", None, ["/srv/raw"])
    assert refused_root.value.status == 400
    assert refused_root.value.message == f"root: /outside/root.txt {OUTSIDE}"


@pytest.mark.parametrize(
    "path",
    [
        "~/res",
        "~ana/res",
        "$SCRATCH/res",
        "${SCRATCH}/res",
        "/srv/raw/$RUN/res",
        "foo/$PWD/res",
        "$PWD/$PWD/res",
        "$PWDX/res",
    ],
)
def test_contain_refuses_an_output_the_tool_would_expand_inside_the_container(path):
    # A container holds the job's folder and the project's folders, nothing
    # else. A "~" or a variable is expanded by the tool inside it, to the
    # container's own home or to nothing: the job ends well and its output is
    # gone with the container.
    class RootOut(RootModel[Annotated[Path, Output()]]):
        pass

    with pytest.raises(Refusal) as refused:
        jobs_module._contain(describe(RootOut), path, None, ["/srv/raw"])

    assert refused.value.status == 400
    assert refused.value.message == (
        f"root: {path} holds a ~ or a variable, which the tool would expand "
        "inside the container, where it leads to no folder the job keeps; "
        "write the path out"
    )


@pytest.mark.parametrize(
    "path",
    ["$PWD/res", "${PWD}/res", "$PWD", "$PWD/a/../res", "res", "/srv/raw/res"],
)
def test_contain_takes_a_path_written_out_or_from_the_job_folder(path):
    class RootOut(RootModel[Annotated[Path, Output()]]):
        pass

    jobs_module._contain(describe(RootOut), path, None, ["/srv/raw"])


@pytest.mark.parametrize(
    ("path", "lies"),
    [
        ("$PWD/../lost.txt", "../lost.txt"),
        ("${PWD}/../lost.txt", "../lost.txt"),
        ("$PWD/a/../../lost.txt", "../lost.txt"),
        ("${PWD}.bak", "../PWD.bak"),
        ("$PWD-sibling", "../PWD-sibling"),
    ],
)
def test_contain_refuses_a_path_that_leaves_the_job_folder_from_pwd(path, lies):
    # The tool expands $PWD to the job's folder, so "$PWD/.." is its parent
    # and "${PWD}.bak" a folder beside it: neither is in the container.
    class RootOut(RootModel[Annotated[Path, Output()]]):
        pass

    with pytest.raises(Refusal) as refused:
        jobs_module._contain(describe(RootOut), path, None, ["/srv/raw"])

    assert refused.value.status == 400
    assert refused.value.message == f"root: {lies} {OUTSIDE}"


def test_contain_judges_a_path_from_pwd_in_the_folder_of_a_job_that_has_one(tmp_path):
    class RootOut(RootModel[Annotated[Path, Output()]]):
        pass

    folder = tmp_path / "jobs" / "j1"
    jobs_module._contain(describe(RootOut), "$PWD/res", folder, [])
    with pytest.raises(Refusal) as refused:
        jobs_module._contain(describe(RootOut), "$PWD/../j2/res", folder, [])
    assert refused.value.message == f"root: {tmp_path}/jobs/j2/res {OUTSIDE}"
    jobs_module._contain(describe(RootOut), "$PWD/../j2/res", folder, [str(tmp_path)])


def files(folder):
    """Everything under a folder by its path: a file's bytes, None for a folder."""
    return {
        str(path.relative_to(folder)): path.read_bytes() if path.is_file() else None
        for path in sorted(folder.rglob("*"))
    }


def ended(jobs, job_id):
    """Write a run that ended into the job's ``job.status``, and follow the jobs."""
    (jobs.store.jobs / job_id / "job.status").write_text(
        "started 1 2026-11-17T14:07:51Z node12 30211\nended 1 2026-11-17T14:21:38Z 0\n",
        encoding="utf-8",
    )
    jobs.follow()


def test_a_restart_with_an_output_a_container_does_not_see_is_refused(
    ruled, fake, tmp_path
):
    job_id = launch(ruled, "podman", ["resize"], {"folder": "/data"})["id"]
    ended(ruled, job_id)
    before = files(ruled.store.root)
    edited = {"folder": "/data", "out": "/scratch/ana/resized"}

    status, message = refusal(
        ruled.restart,
        job_id,
        Restart.model_validate(
            {"overwrite": True, "key": "k2", "version": "1.2", "given": edited}
        ),
        by=None,
    )

    assert (status, message) == (400, f"out: /scratch/ana/resized {OUTSIDE}")
    assert files(ruled.store.root) == before
    assert len(fake.started) == 1
    assert ruled._keys == {(None, "k1"): job_id}


def test_a_restart_may_name_an_output_inside_the_job_s_folder_by_its_path(ruled, fake):
    job_id = launch(ruled, "docker", ["resize"], {"folder": "/data"})["id"]
    ended(ruled, job_id)
    folder = ruled.store.jobs / job_id
    edited = {"folder": "/data", "out": str(folder / "big")}

    summary, _, _ = ruled.restart(
        job_id,
        Restart.model_validate(
            {"overwrite": True, "key": "k2", "version": "1.2", "given": edited}
        ),
        by=None,
    )

    assert summary["run"] == 2
    assert len(fake.started) == 2
    record = json.loads((folder / "job.json").read_text("utf-8"))
    assert record["outputs"] == {"out": str(folder / "big")}


def test_container_binds_deduplicate_use_apptainerenv_and_refuse_separators(
    tmp_path, ruled
):
    folder = tmp_path / "jobs" / "j1"
    parts = contained(
        folder,
        1,
        ["imgtool", "resize"],
        engine="docker",
        image="example/imgtool:1.2",
        roots=[str(folder), "/data/a", "/data/a"],
        secret=[],
    )
    assert parts.version.count(f"-v {folder}:{folder}") == 1
    assert parts.version.count("-v /data/a:/data/a") == 1

    app_parts = contained(
        folder,
        1,
        ["imgtool", "resize"],
        engine="apptainer",
        image="/images/imgtool.sif",
        roots=["/data/a", "/data/a"],
        secret=[],
    )
    assert app_parts.command.startswith(
        f"APPTAINERENV_{RESULT}={folder}/job.result.json "
    )
    assert "--env" not in app_parts.command
    assert app_parts.version.count("--bind /data/a") == 1

    with pytest.raises(ValueError, match="':'"):
        contained(
            folder,
            1,
            ["imgtool"],
            engine="docker",
            image="example/imgtool:1.2",
            roots=["/data/a:b"],
            secret=[],
        )
    with pytest.raises(ValueError, match="','"):
        contained(
            folder,
            1,
            ["imgtool"],
            engine="apptainer",
            image="/images/imgtool.sif",
            roots=["/data/a,b"],
            secret=[],
        )

    (ruled.store.projects / "badbind.json").write_text(
        json.dumps(
            {
                "roots": ["/data/a:b"],
                "locations": {engine: boxed(engine).model_dump() for engine in ENGINES},
            }
        ),
        encoding="utf-8",
    )
    asked = Launch.model_validate(
        {
            "key": "kb1",
            "project": "badbind",
            "location": "docker",
            "app": "imgtool",
            "words": ["resize"],
            "version": "1.2",
            "given": {"folder": "/data/a:b", "out": "/data/a:b/out"},
        }
    )
    status, message = refusal(ruled.launch, asked, by=None)
    assert status == 400
    assert "cannot bind" in message

    (ruled.store.projects / "commabind.json").write_text(
        json.dumps(
            {
                "roots": ["/data/a,b"],
                "locations": {engine: boxed(engine).model_dump() for engine in ENGINES},
            }
        ),
        encoding="utf-8",
    )
    asked_comma = Launch.model_validate(
        {
            "key": "kb2",
            "project": "commabind",
            "location": "apptainer",
            "app": "imgtool",
            "words": ["resize"],
            "version": "1.2",
            "given": {"folder": "/data/a,b", "out": "/data/a,b/out"},
        }
    )
    status, message = refusal(ruled.launch, asked_comma, by=None)
    assert status == 400
    assert "cannot bind" in message

    launch(
        ruled,
        "docker",
        ["resize"],
        {"folder": "/data", "out": f"//{str(tmp_path / 'data').lstrip('/')}/out"},
        key="kslash",
    )
