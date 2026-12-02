"""An AI program sees what a run location has free: a fixed menu, as printed.

Each location's kind runs its commands through a runner that stands in for
the programs, so that no test needs a scheduler, a GPU or another machine.
Most tests call ``location_status`` as helper through both of its entrances,
the private file and its address.
"""

import errno
import json
import os
import pwd
import shlex
import shutil
import subprocess
import threading
import time
from importlib import metadata

import pytest
from conftest import RECORD, Clock, programs, tag_of
from starlette.testclient import TestClient

from typantic import _names
from typantic.server import ai, free
from typantic.server.ai_calls import Calls
from typantic.server.ai_tools import What
from typantic.server.http import COUNTED, application, private_application
from typantic.server.jobs import Jobs
from typantic.server.locations import SSH, Container, Here, Ssh
from typantic.server.schedulers import Pbs, Slurm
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
DEADLINE = 30.0
UID = str(os.getuid())
ACCOUNT = pwd.getpwuid(os.getuid()).pw_name
SLURM_JOB = "20261117-140509-3fa2"
PBS_JOB = "20261117-150000-0b1c"
UNSTARTED = "20261117-160000-77d0"
ELSEWHERE = "20261117-170000-e19b"

HOLIDAY = {
    "roots": ["/data/holiday"],
    "locations": {
        "here": {"kind": "local"},
        "far": {"kind": "ssh", "host": "node1"},
        "box": {"kind": "container", "engine": "docker", "image": "photo:1"},
        "gpu": {"kind": "slurm", "partition": "gpu"},
        "queue": {"kind": "pbs", "partition": "workq"},
    },
}
"""The project holiday, with a location of each kind."""

PARTITIONS = ["sinfo", "-o", "%P %a %l %D %t %C %m %G"]
SQUEUE = ["squeue", "-u", UID, "-o", "%i %P %j %T %M %l %D %C %m %b %R"]
QUEUES = ["qstat", "-Q"]
QSTAT_MINE = ["qstat", "-u", ACCOUNT]
NVIDIA = [
    "nvidia-smi",
    "--query-gpu=index,name,memory.total,memory.used,utilization.gpu",
    "--format=csv",
]
LINUX = [["uname", "-s"], ["getconf", "_NPROCESSORS_ONLN"], ["uptime"], ["free", "-b"]]

MENU = [
    ("gpu", "overview", None, None, [PARTITIONS, SQUEUE]),
    ("gpu", "partitions", None, None, [PARTITIONS]),
    ("gpu", "nodes", None, None, [["sinfo", "-N", "-o", "%N %P %t %C %m %e %G"]]),
    (
        "gpu",
        "gpus",
        None,
        None,
        [
            [
                "sinfo",
                "-N",
                "-O",
                "NodeList:40,Partition:20,StateCompact:10,Gres:60,GresUsed:60",
            ]
        ],
    ),
    ("gpu", "my_jobs", None, None, [SQUEUE]),
    ("gpu", "partition", "gpu", None, [["scontrol", "show", "partition", "gpu"]]),
    ("gpu", "node", "n01.a+b_c-d", None, [["scontrol", "show", "node", "n01.a+b_c-d"]]),
    ("gpu", "job", SLURM_JOB, None, [["scontrol", "show", "job", "98765"]]),
    ("gpu", "disk", None, "/data/holiday", [["df", "-Pk", "--", "/data/holiday"]]),
    ("queue", "overview", None, None, [QUEUES, QSTAT_MINE]),
    ("queue", "queues", None, None, [QUEUES]),
    ("queue", "nodes", None, None, [["pbsnodes", "-aS"]]),
    ("queue", "gpus", None, None, [["pbsnodes", "-aSj"]]),
    ("queue", "my_jobs", None, None, [QSTAT_MINE]),
    ("queue", "queue", "workq", None, [["qstat", "-Q", "workq"]]),
    ("queue", "node", "cn7", None, [["pbsnodes", "cn7"]]),
    ("queue", "job", PBS_JOB, None, [["qstat", "-x", "--", "4242.pbs1"]]),
    ("queue", "disk", None, "/scratch", [["df", "-Pk", "--", "/scratch"]]),
    ("here", "overview", None, None, [*LINUX, NVIDIA]),
    ("here", "gpus", None, None, [NVIDIA]),
    ("here", "disk", None, "/data", [["df", "-Pk", "--", "/data"]]),
    ("box", "overview", None, None, [*LINUX, NVIDIA]),
    ("box", "gpus", None, None, [NVIDIA]),
    ("box", "disk", None, "/data", [["df", "-Pk", "--", "/data"]]),
    ("far", "overview", None, None, [*LINUX, NVIDIA]),
    ("far", "gpus", None, None, [NVIDIA]),
    ("far", "disk", None, "/data", [["df", "-Pk", "--", "/data"]]),
]
"""Every entry of the menu at every kind, and the commands it runs, word for word."""

KINDS = {"here": "local", "far": "ssh", "box": "container", "gpu": "slurm"}
KINDS["queue"] = "pbs"


def far_side(argv):
    """The words a host runs: an ssh command's two layers of quoting undone."""
    if argv[: len(SSH)] != list(SSH):
        return argv
    *_, host, command = argv
    shell, flag, inner = shlex.split(command)
    assert (host in {"node1", "node2"}, shell, flag) == (True, "/bin/sh", "-c")
    return shlex.split(inner)


class Standin:
    """A runner that stands in for every program: it records each command.

    It answers a program by its first word on the far side: the answer set in
    ``answers`` (a completed process's three parts, or an exception), else
    status 0 and a line that names the program.
    """

    def __init__(self):
        self.seen = []
        self.answers = {}
        self.during = None

    def __call__(self, argv):
        self.seen.append(argv)
        if self.during is not None:
            self.during(argv)
        words = far_side(argv)
        answer = self.answers.get(words[0], (0, f"printed by {words[0]}\n", ""))
        if isinstance(answer, BaseException):
            raise answer
        status, stdout, stderr = answer
        return subprocess.CompletedProcess(argv, status, stdout, stderr)

    def words(self):
        return [far_side(argv) for argv in self.seen]


@pytest.fixture(scope="module")
def tools():
    """The tools installed beside the tests, described once for the module."""
    return Tools()


def saved(store, project):
    (store.projects / "holiday.json").write_text(json.dumps(project), "utf-8")


def made_job(store, job_id, location, **fields):
    folder = store.jobs / job_id
    folder.mkdir(parents=True)
    record = {
        **RECORD,
        "id": job_id,
        "key": f"key-{job_id}",
        "project": "holiday",
        "location": {"name": location, **HOLIDAY["locations"][location]},
        **fields,
    }
    (folder / "job.json").write_text(json.dumps(record), encoding="utf-8")


@pytest.fixture
def store(tmp_path, monkeypatch):
    """A store with the default project, holiday and four jobs, and helper."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    made = Store(tmp_path / "store")
    made.projects.mkdir(parents=True)
    made.jobs.mkdir()
    made.write_default()
    saved(made, HOLIDAY)
    programs(made, "helper", per_minute=1, at_once=1)
    made_job(made, SLURM_JOB, "gpu", scheduler_id="98765")
    made_job(made, PBS_JOB, "queue", scheduler_id="4242.pbs1")
    made_job(made, UNSTARTED, "gpu", scheduler_id=None)
    made_job(made, ELSEWHERE, "gpu", scheduler_id="555", project="default")
    return made


@pytest.fixture
def standin():
    return Standin()


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def jobs(store, tools, standin, clock):
    kinds = {
        "local": Here(store.jobs, runner=standin),
        "ssh": Ssh(store.jobs, runner=standin),
        "container": Container(store.jobs, runner=standin),
        "slurm": Slurm(store.jobs, runner=standin),
        "pbs": Pbs(store.jobs, runner=standin),
    }
    return Jobs(store, tools, kinds=kinds, clock=clock, every=None, delete_wait=0)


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


def status(use, location, what=None, *, project="holiday", **given):
    arguments = {"project": project, "location": location, **given}
    if what is not None:
        arguments["what"] = what
    return use("location_status", arguments)


def asked(calls, location, what="overview", **given):
    """A call of ``location_status`` straight to the handlers, as helper."""
    arguments = {"project": "holiday", "location": location, "what": what, **given}
    return calls.call("location_status", arguments, "helper")


@pytest.mark.parametrize(("location", "what", "name", "path", "commands"), MENU)
def test_every_entry_runs_its_fixed_commands_word_for_word(  # noqa: PLR0917
    use, standin, clock, location, what, name, path, commands
):
    given = {key: value for key, value in (("name", name), ("path", path)) if value}

    _, data = status(use, location, what, **given)

    assert standin.words() == commands
    head = {
        "project": "holiday",
        "location": location,
        "kind": KINDS[location],
        "runs_at": "node1" if location == "far" else "this machine",
        "what": what,
        "name": name,
        "path": path,
        "asked_at": "2026-11-17T14:05:09Z",
        "given_again": False,
    }
    if what == "job":
        head["job_id"] = name
        head["scheduler_id"] = commands[0][-1]
    found = dict(data)
    ran = found.pop("commands")
    assert found == head
    assert [command["words"] for command in ran] == standin.seen
    assert all(
        command["ended"] == "exited"
        and command["status"] == 0
        and command["output"] == f"printed by {words[0]}\n"
        and command["errors"] == ""
        and not command["output_cut"]
        and not command["errors_cut"]
        for command, words in zip(ran, commands, strict=True)
    )


def test_a_location_s_overview_is_its_first_entry_and_given_without_what(use, standin):
    status(use, "gpu")

    assert standin.words() == [PARTITIONS, SQUEUE]


def test_an_ssh_location_runs_each_command_on_its_host_as_its_kind_does(use, standin):
    status(use, "far", "disk", path="/data")

    (argv,) = standin.seen
    assert argv == [*SSH, "node1", "/bin/sh -c 'df -Pk -- /data'"]


def test_a_path_with_shell_characters_arrives_on_the_host_as_one_word(use, standin):
    path = "/data/a b;(id) #x & |*>~é"

    _, data = status(use, "far", "disk", path=path)

    assert standin.words() == [["df", "-Pk", "--", path]]
    assert data["path"] == path


def test_on_this_machine_a_command_s_words_are_handed_over_as_they_are(use, standin):
    path = "/data/a b;(id) #x & |*"

    status(use, "here", "disk", path=path)

    assert standin.seen == [["df", "-Pk", "--", path]]


def test_the_overview_on_macos_asks_its_memory_as_macos_tells_it(use, standin):
    standin.answers["uname"] = (0, "Darwin\n", "")

    status(use, "far")

    assert standin.words() == [
        ["uname", "-s"],
        ["getconf", "_NPROCESSORS_ONLN"],
        ["uptime"],
        ["sysctl", "-n", "hw.memsize"],
        ["vm_stat"],
        NVIDIA,
    ]


def test_an_overview_whose_system_does_not_answer_asks_memory_as_linux_does(
    use, standin
):
    standin.answers["uname"] = (1, "Darwin\n", "uname: broken\n")

    status(use, "here")

    assert standin.words() == [*LINUX, NVIDIA]


def test_what_a_command_printed_is_answered_unshaped(use, standin):
    printed = "PARTITION AVAIL\ngpu*  up  \t 1-00:00:00 \x1b[0m ünïcode\n\n"
    standin.answers["sinfo"] = (0, printed, "sinfo: warning: odd\n")

    _, data = status(use, "gpu", "partitions")

    (command,) = data["commands"]
    assert (command["output"], command["errors"]) == (printed, "sinfo: warning: odd\n")


def test_a_command_that_fails_answers_with_its_own_error_text(use, standin):
    said = "sinfo: invalid option -- 'O'\nTry \"sinfo --help\" for more information\n"
    standin.answers["sinfo"] = (1, "", said)

    text, data = status(use, "gpu", "gpus")

    (command,) = data["commands"]
    assert {key: command[key] for key in ("ended", "status", "output", "errors")} == {
        "ended": "exited",
        "status": 1,
        "output": "",
        "errors": said,
    }
    assert "invalid option" in text


@pytest.mark.parametrize(
    ("raised", "ended"),
    [
        (FileNotFoundError(errno.ENOENT, "No such file or directory"), "not found"),
        (
            PermissionError(errno.EACCES, "Permission denied"),
            "not run: Permission denied",
        ),
        (subprocess.TimeoutExpired(["nvidia-smi"], 30), "ran out of time"),
    ],
    ids=["not found", "not run", "out of time"],
)
def test_a_command_that_does_not_run_to_its_end_says_how_it_ended(
    use, standin, raised, ended
):
    standin.answers["nvidia-smi"] = raised

    _, data = status(use, "here", "gpus")

    assert data["commands"] == [
        {
            "words": NVIDIA,
            "ended": ended,
            "status": None,
            "output": "",
            "output_cut": False,
            "errors": "",
            "errors_cut": False,
        }
    ]


def test_an_overview_goes_on_past_a_command_that_is_not_found(use, standin):
    standin.answers["nvidia-smi"] = FileNotFoundError(errno.ENOENT, "No such file")

    _, data = status(use, "here")

    assert [command["ended"] for command in data["commands"]] == [
        "exited",
        "exited",
        "exited",
        "exited",
        "not found",
    ]


def test_an_output_longer_than_a_file_read_is_cut_and_says_so(use, standin):
    standin.answers["pbsnodes"] = (0, "n" * 20_001, "e" * 20_000)

    _, data = status(use, "queue", "nodes")

    (command,) = data["commands"]
    assert command["output"] == "n" * 20_000
    assert command["output_cut"] is True
    assert command["errors"] == "e" * 20_000
    assert command["errors_cut"] is False


def every_question():
    """Every entry of every kind, each with a name or a path where it takes one."""
    for location, what, name, path, _ in MENU:
        given = {key: value for key, value in (("name", name), ("path", path)) if value}
        yield location, what, given


def test_no_entry_asks_for_a_job_s_environment_or_script(calls, standin):
    environment = "Job Id: 4242.pbs1\n    Variable_List = PATH=/usr/bin,TOKEN=s3cret\n"
    standin.answers["qstat"] = (0, environment, "")
    standin.answers["scontrol"] = (0, "JobId=98765 Command=/x/job.sh\n", "")

    for location, what, given in every_question():
        asked(calls, location, what, **given)

    seen = standin.words()
    assert len(seen) == sum(len(commands) for *_, commands in MENU)
    assert not [
        words
        for words in seen
        if (words[0] == "qstat" and "-f" in words)
        or (words[0] == "scontrol" and ({"-d", "--details", "write"} & set(words)))
    ]


def test_a_job_is_asked_by_the_scheduler_s_id_its_record_holds(use, standin):
    _, data = status(use, "gpu", "job", name=SLURM_JOB)

    assert standin.words() == [["scontrol", "show", "job", "98765"]]
    assert (data["job_id"], data["scheduler_id"]) == (SLURM_JOB, "98765")


@pytest.mark.parametrize(
    ("location", "name", "said"),
    [
        (
            "gpu",
            UNSTARTED,
            f"job {UNSTARTED} holds no scheduler's id: it was never started there",
        ),
        (
            "gpu",
            ELSEWHERE,
            (
                f"job {ELSEWHERE} ran at location gpu of project default, not at "
                "location gpu of project holiday"
            ),
        ),
        (
            "queue",
            SLURM_JOB,
            (
                f"job {SLURM_JOB} ran at location gpu of project holiday, not at "
                "location queue of project holiday"
            ),
        ),
        (
            "gpu",
            "98765",
            (
                "no job of this server is named '98765'; job takes a job's id as "
                "list_jobs gives it, not a scheduler's id"
            ),
        ),
    ],
    ids=["unstarted", "another project", "another location", "a scheduler's id"],
)
def test_a_job_without_an_id_at_the_location_or_unknown_is_refused(
    use, standin, location, name, said
):
    assert status(use, location, "job", name=name) == (said, None)
    assert standin.seen == []


@pytest.mark.parametrize(
    ("location", "what", "given", "said"),
    [
        (
            "gpu",
            "queues",
            {},
            (
                "location gpu, of kind slurm, has no entry queues; its entries: "
                "overview, partitions, nodes, gpus, my_jobs, partition, node, job, "
                "disk"
            ),
        ),
        (
            "queue",
            "partition",
            {"name": "gpu"},
            (
                "location queue, of kind pbs, has no entry partition; its entries: "
                "overview, queues, nodes, gpus, my_jobs, queue, node, job, disk"
            ),
        ),
        (
            "far",
            "nodes",
            {},
            (
                "location far, of kind ssh, has no entry nodes; its entries: "
                "overview, gpus, disk"
            ),
        ),
        ("gpu", "node", {}, "node needs name: a node's name"),
        ("queue", "queue", {}, "queue needs name: a queue's name"),
        ("gpu", "partition", {}, "partition needs name: a partition's name"),
        ("gpu", "job", {}, "job needs name: a job's id, as list_jobs gives it"),
        ("gpu", "nodes", {"name": "n01"}, "nodes takes no name"),
        ("here", "overview", {"name": "n01"}, "overview takes no name"),
        ("here", "disk", {}, "disk needs path: an absolute path"),
        ("here", "gpus", {"path": "/data"}, "gpus takes no path"),
        ("gpu", "node", {"name": "n01", "path": "/data"}, "node takes no path"),
        ("gpu", "disk", {"path": "/d", "name": "n01"}, "disk takes no name"),
    ],
)
def test_an_entry_the_kind_lacks_or_a_name_or_path_missing_or_surplus_is_refused(  # noqa: PLR0917
    use, standin, location, what, given, said
):
    assert status(use, location, what, **given) == (said, None)
    assert standin.seen == []


@pytest.mark.parametrize(
    "name",
    ["-n01", "--all", "n 01", "n01;id", "a=b", "a,b", "n@host", "n01\n", "nöde", ""],
    ids=[
        "a dash first",
        "two dashes",
        "a space",
        "a semicolon",
        "an equals sign",
        "a comma",
        "an at sign",
        "a line break at the end",
        "a letter that is not ASCII",
        "empty",
    ],
)
@pytest.mark.parametrize(("location", "what"), [("gpu", "node"), ("queue", "queue")])
def test_a_name_that_is_not_a_plain_name_is_refused(use, standin, location, what, name):
    said = (
        f"name: a {what}'s name is ASCII letters, digits, '_', '.', '+' and '-', not "
        "starting with '-'"
    )

    assert status(use, location, what, name=name) == (said, None)
    assert standin.seen == []


REFUSED_PATHS = {
    "relative": "data/holiday",
    "empty": "",
    "a tilde": "~/data",
    "a line break": "/data/a\nb",
    "a null": "/data/\x00",
    "a delete": "/data/\x7f",
    "a control character past ASCII": "/a\x85",
    "a backslash": "/data/a\\b",
    "a single quote": "/data/a'b",
    "a double quote": '/data/a"b',
    "a backquote": "/data/`id`",
    "a dollar": "/data/$(id)",
    "an exclamation mark": "/data/!!",
    "a backslash before a quote": "/a\\'\"; touch X; #",
}
"""Paths a disk question refuses, by what makes each refused."""

ACCEPTED_PATHS = {
    "a space": "/data/a b",
    "a semicolon": "/data/a;b",
    "a hash": "/data/a #b",
    "a star": "/data/*",
    "parentheses": "/data/(a)",
    "an ampersand": "/data/a&b",
    "a bar": "/data/a|b",
    "a greater-than sign": "/data/a>b",
    "a tilde inside": "/data/~a",
    "a letter that is not ASCII": "/data/é",
    "braces": "/data/{a,b}",
    "a percent sign": "/data/%self",
    "a command after a semicolon": "/data/a; touch X #",
}
"""Paths with characters a shell reads, which a disk question takes."""

DF = """#!/bin/sh
printf '%s\\0' "$@" >> "$ARGUMENTS"
"""
"""A stand-in for ``df``: it adds each of its arguments to a file, each ended
by a null."""


@pytest.mark.parametrize("path", REFUSED_PATHS.values(), ids=REFUSED_PATHS.keys())
@pytest.mark.parametrize("location", ["here", "far", "box", "gpu", "queue"])
def test_a_path_that_is_not_absolute_or_holds_a_character_a_shell_reads_is_refused(
    use, standin, location, path
):
    refused = "path: an absolute path, without a control character or any of "
    said = (f"{refused}\\ ' \" ` $ !", None)

    assert status(use, location, "disk", path=path) == said
    assert standin.seen == []


@pytest.mark.parametrize("path", ACCEPTED_PATHS.values(), ids=ACCEPTED_PATHS.keys())
@pytest.mark.parametrize("shell", ["sh", "bash", "zsh", "fish"])
def test_a_login_shell_on_the_host_runs_df_alone_with_the_path_as_one_word(
    calls, standin, tmp_path, shell, path
):
    found = shutil.which(shell)
    if found is None:
        pytest.skip(f"{shell} is not installed")
    asked(calls, "far", "disk", path=path)
    ((*_, line),) = standin.seen
    folder = tmp_path / "bin"
    folder.mkdir()
    (folder / "df").write_text(DF, encoding="utf-8")
    (folder / "df").chmod(0o755)
    arguments = tmp_path / "arguments"
    here = tmp_path / "here"
    here.mkdir()
    environment = {
        "PATH": f"{folder}{os.pathsep}{os.defpath}",
        "ARGUMENTS": str(arguments),
        "HOME": str(tmp_path / "home"),
        "LC_ALL": "C.UTF-8",
    }

    subprocess.run(  # noqa: S603 - a shell installed here, on a line the test built
        [found, "-c", line], env=environment, cwd=here, check=True, timeout=DEADLINE
    )

    assert arguments.read_bytes().decode().split("\0") == ["-Pk", "--", path, ""]
    assert list(here.iterdir()) == []


def test_an_entry_no_kind_has_is_refused_by_the_tool_s_arguments(use, standin):
    text, data = status(use, "gpu", "env")

    assert data is None
    assert text.startswith("what: Input should be 'overview', 'partitions', ")
    assert standin.seen == []


@pytest.mark.parametrize(
    ("project", "location", "said"),
    [
        ("holiday;id", "gpu", "no project is named 'holiday;id'"),
        ("$(id)", "gpu", "no project is named '$(id)'"),
        (
            "holiday",
            "gpu;$(id)",
            "project holiday has no location named 'gpu;$(id)'",
        ),
        ("holiday", "nowhere", "project holiday has no location named 'nowhere'"),
    ],
)
def test_an_unknown_project_or_location_is_refused_as_launch_job_refuses_it(
    use, standin, project, location, said
):
    assert status(use, location, project=project) == (said, None)
    launched = use(
        "launch_job",
        {
            "command": "imgtool resize",
            "key": "k1",
            "project": project,
            "location": location,
            "settings": {"folder": "/data/holiday"},
        },
    )
    assert launched == (said, None)
    assert standin.seen == []


def test_an_answer_is_given_again_for_30_seconds_and_nothing_is_asked(
    use, standin, clock
):
    _, first = status(use, "gpu", "partitions")
    clock.advance(29)

    _, again = status(use, "gpu", "partitions")

    assert len(standin.seen) == 1
    assert again == {**first, "given_again": True}
    assert again["asked_at"] == "2026-11-17T14:05:09Z"


def test_after_30_seconds_the_question_is_asked_again(use, standin, clock):
    status(use, "gpu", "partitions")
    clock.advance(30)

    _, data = status(use, "gpu", "partitions")

    assert len(standin.seen) == 2
    assert (data["given_again"], data["asked_at"]) == (False, "2026-11-17T14:05:39Z")


@pytest.mark.parametrize(
    ("first", "then"),
    [
        (("gpu", "partitions", {}), ("gpu", "nodes", {})),
        (("gpu", "node", {"name": "a"}), ("gpu", "node", {"name": "b"})),
        (("here", "disk", {"path": "/a"}), ("here", "disk", {"path": "/b"})),
        (("here", "gpus", {}), ("box", "gpus", {})),
        (("gpu", "disk", {"path": "/a"}), ("queue", "disk", {"path": "/a"})),
        (("gpu", "job", {"name": SLURM_JOB}), ("queue", "job", {"name": PBS_JOB})),
    ],
    ids=[
        "another entry",
        "another name",
        "another path",
        "another kind on this machine",
        "another scheduler",
        "another job",
    ],
)
def test_another_question_is_asked(use, standin, first, then):
    location, what, given = first
    status(use, location, what, **given)
    location, what, given = then

    _, data = status(use, location, what, **given)

    assert data["given_again"] is False
    assert len(standin.seen) == 2


def test_another_host_under_the_same_location_name_is_asked(use, store, standin):
    status(use, "far", "gpus")
    moved = json.loads(json.dumps(HOLIDAY))
    moved["locations"]["far"]["host"] = "node2"
    saved(store, moved)

    _, data = status(use, "far", "gpus")

    assert data["runs_at"] == "node2"
    assert standin.seen[-1][len(SSH)] == "node2"
    assert len(standin.seen) == 2


def test_the_same_question_through_another_project_is_given_again_under_its_names(
    use, store, standin
):
    status(use, "gpu", "partitions")
    other = {"roots": ["/data"], "locations": {"cluster": {"kind": "slurm"}}}
    (store.projects / "lab.json").write_text(json.dumps(other), "utf-8")

    _, data = status(use, "cluster", "partitions", project="lab")

    assert (data["project"], data["location"], data["given_again"]) == (
        "lab",
        "cluster",
        True,
    )
    assert len(standin.seen) == 1


def test_a_location_removed_since_is_refused_and_not_answered_from_what_was_kept(
    use, store, standin
):
    status(use, "gpu", "partitions")
    moved = json.loads(json.dumps(HOLIDAY))
    del moved["locations"]["gpu"]
    saved(store, moved)

    said = status(use, "gpu", "partitions")

    assert said == ("project holiday has no location named 'gpu'", None)


def test_a_question_given_again_is_judged_again_first(use, standin):
    status(use, "gpu", "job", name=SLURM_JOB)

    said = status(use, "gpu", "job", name="98765")

    assert said[1] is None
    assert len(standin.seen) == 1


def test_two_questions_to_one_location_run_one_after_the_other(calls, standin):
    running = []
    most = []
    lock = threading.Lock()

    def during(argv):
        with lock:
            running.append(argv)
            most.append(len(running))
        time.sleep(0.05)
        with lock:
            running.remove(argv)

    standin.during = during
    start = threading.Barrier(2)
    answers = []

    def ask(what):
        start.wait(DEADLINE)
        answers.append(asked(calls, "gpu", what))

    threads = [
        threading.Thread(target=ask, args=(what,)) for what in ("overview", "nodes")
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(DEADLINE)

    assert len(answers) == 2
    assert len(standin.seen) == 3
    assert max(most) == 1


def test_the_same_question_asked_twice_at_once_is_asked_once(calls, standin):
    entered = threading.Event()
    go_on = threading.Event()

    def during(argv):
        entered.set()
        go_on.wait(DEADLINE)

    standin.during = during
    answers = []
    first = threading.Thread(target=lambda: answers.append(asked(calls, "gpu")))
    first.start()
    entered.wait(DEADLINE)
    second = threading.Thread(target=lambda: answers.append(asked(calls, "gpu")))
    second.start()
    second.join(0.1)
    assert second.is_alive()
    go_on.set()
    first.join(DEADLINE)
    second.join(DEADLINE)

    assert [answer["given_again"] for answer in answers] == [False, True]
    assert len(standin.seen) == 2


def test_a_question_that_gets_no_turn_in_time_is_refused_and_nothing_is_run(
    calls, standin
):
    entered = threading.Event()
    go_on = threading.Event()

    def during(argv):
        entered.set()
        go_on.wait(DEADLINE)

    standin.during = during
    calls.looks.wait = 0.05
    answers = []
    first = threading.Thread(target=lambda: answers.append(asked(calls, "gpu")))
    first.start()
    entered.wait(DEADLINE)
    seen = len(standin.seen)

    with pytest.raises(Refusal) as refused:
        asked(calls, "gpu", "nodes")
    while_held = len(standin.seen)
    go_on.set()
    first.join(DEADLINE)
    standin.during = None
    after = asked(calls, "gpu", "nodes")

    assert (refused.value.status, refused.value.message) == (
        409,
        "this machine is still answering another question; ask again in a moment",
    )
    assert while_held == seen
    assert len(answers) == 1
    assert after["given_again"] is False


def test_questions_count_against_no_limit_and_are_no_counted_write(use, jobs, standin):
    for what in ("overview", "partitions", "nodes", "gpus", "my_jobs"):
        _, data = status(use, "gpu", what)
        assert data is not None

    assert "location_status" not in COUNTED
    assert jobs._launching == {}
    assert jobs._made == {}


def test_a_pbs_account_without_a_name_is_asked_by_its_number(use, standin, monkeypatch):
    def nameless(uid):
        raise KeyError(uid)

    monkeypatch.setattr(free.pwd, "getpwuid", nameless)

    status(use, "queue", "my_jobs")

    assert standin.words() == [["qstat", "-u", UID]]


def test_the_menu_s_entries_are_the_words_the_tool_takes():
    entries = {entry for kind in KINDS.values() for entry in free.menu(kind)}

    assert sorted(entries) == sorted(What.__args__)


def test_disk_asks_df_for_a_closed_place_s_path_at_every_kind_of_location(
    use, store, standin
):
    closed = [str(store.root), "/proc/self/cwd", "/dev/shm", f"/run/user/{UID}"]
    locations = ("here", "box", "gpu", "far")
    questions = [(location, path) for location in locations for path in closed]

    for location, path in questions:
        text, data = status(use, location, "disk", path=path)
        assert data is not None, text
        assert data["path"] == path

    assert standin.words() == [["df", "-Pk", "--", path] for _, path in questions]


def test_pbs_job_status_passes_double_dash_before_scheduler_id(calls, standin):
    asked(calls, "queue", "job", name=PBS_JOB)

    assert standin.words() == [["qstat", "-x", "--", "4242.pbs1"]]


@pytest.mark.parametrize(
    "case",
    [
        ("queue", "-f"),
        ("queue", "--help"),
        ("gpu", "-d"),
        ("gpu", "123 456"),
        ("gpu", ""),
    ],
)
def test_job_status_refuses_flag_like_or_malformed_scheduler_id(
    tools, store, standin, clock, case
):
    location, bad_id = case
    job_id = "20261117-180000-bad1"
    made_job(store, job_id, location, scheduler_id=bad_id)
    fresh_jobs = Jobs(
        store,
        tools,
        kinds={
            "slurm": Slurm(store.jobs, runner=standin),
            "pbs": Pbs(store.jobs, runner=standin),
        },
        clock=clock,
        every=None,
    )
    fresh_calls = Calls(tools, store, fresh_jobs, port=8800)

    with pytest.raises(Refusal) as refusal:
        asked(fresh_calls, location, "job", name=job_id)

    assert refusal.value.status == 400
    assert standin.seen == []


@pytest.mark.parametrize(
    "failure",
    [
        (255, "", "ssh: connect to host node1 port 22: Connection refused\n"),
        subprocess.TimeoutExpired(["ssh"], 30),
        FileNotFoundError(errno.ENOENT, "No such file or directory"),
    ],
    ids=["ssh exit 255", "timeout", "ssh missing"],
)
def test_ssh_overview_short_circuits_on_transport_failure(calls, standin, failure):
    standin.answers["uname"] = failure

    result = asked(calls, "far", "overview")

    assert len(standin.seen) == 1
    assert len(result["commands"]) == 1


def test_ssh_overview_short_circuits_when_connection_drops_mid_overview(calls, standin):
    standin.answers["uptime"] = (255, "", "Connection to node1 closed.\n")

    result = asked(calls, "far", "overview")

    assert [words[0] for words in standin.words()] == ["uname", "getconf", "uptime"]
    assert len(result["commands"]) == 3


def test_job_status_refuses_when_location_changed_kind_since_job_ran(
    calls, store, standin
):
    saved = json.loads((store.projects / "holiday.json").read_text(encoding="utf-8"))
    saved["locations"]["queue"] = {"kind": "slurm", "partition": "gpu"}
    (store.projects / "holiday.json").write_text(json.dumps(saved), encoding="utf-8")

    with pytest.raises(Refusal) as refusal:
        asked(calls, "queue", "job", name=PBS_JOB)

    assert refusal.value.status == 400
    assert "pbs" in refusal.value.message
    assert "slurm" in refusal.value.message
    assert standin.seen == []
