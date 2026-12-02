"""ssh: a job's script detached on a host, followed there by its path, signalled."""

import contextlib
import errno
import json
import os
import re
import shutil
import signal
import subprocess
import time
from pathlib import Path

import pytest
from conftest import RECORD, Clock, fresh_id

from typantic.entry import RESULT
from typantic.server._subprocess import run_tool
from typantic.server.jobs import Jobs, Launch, Restart
from typantic.server.locations import (
    SSH,
    Accepted,
    Refused,
    Ssh,
    Unconfirmed,
)
from typantic.server.script import direct, script
from typantic.server.states import Elsewhere, Gone, Listed, read
from typantic.server.store import Record, Store
from typantic.server.store import Ssh as SshSettings
from typantic.server.tools import Tool, Tools

BIN = Path(__file__).parent / "bin"
DEADLINE = 30.0
HOST = os.uname().nodename
GPU1 = SshSettings(kind="ssh", host="gpu1")
STANDIN = Tool("imgtool", "imgtool", str(BIN / "imgtool-standin"), "1.2", None)
"""The stand-in of a tool's program, whose settings file names what it does."""


@pytest.fixture(autouse=True)
def zone(monkeypatch):
    """Messages show times in Berlin, an hour ahead of UTC in November."""
    monkeypatch.setenv("TZ", "Europe/Berlin")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def record(job_id=None, host="gpu1", **fields):
    """A job's record at a host; a fresh id where none is given."""
    return Record.model_validate(
        {
            **RECORD,
            "id": fresh_id() if job_id is None else job_id,
            "location": {"name": host, "kind": "ssh", "host": host},
            "scheduler_id": None,
            "state": None,
            **fields,
        }
    )


def until(condition):
    """Wait until a condition holds, at most DEADLINE seconds; what it gave."""
    deadline = time.monotonic() + DEADLINE
    while not (held := condition()):
        assert time.monotonic() < deadline, "the condition did not come to hold"
        time.sleep(0.01)
    return held


def scripts(root):
    """The pids of the job scripts under a folder that run now, as ``ps`` shows them.

    A script that ``setsid -f`` has forked and not yet run is counted too.
    """
    listed = subprocess.run(  # noqa: S603 - the system's ps, no shell
        ["ps", "-ww", "-o", "pid=,args=", "-u", str(os.getuid())],  # noqa: S607
        capture_output=True,
        text=True,
        check=True,
    )
    found = []
    for line in listed.stdout.splitlines():
        pid, _, args = line.strip().partition(" ")
        started = args.removeprefix("setsid -f ")
        if started.startswith(f"/bin/sh {root}/") and started.endswith("/job.sh"):
            found.append(int(pid))
    return found


@pytest.fixture
def tidy(tmp_path):
    """Every job script started under the test's folder ends with the test."""
    yield
    deadline = time.monotonic() + DEADLINE
    while left := scripts(tmp_path):
        for pid in left:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(pid, signal.SIGKILL)
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.kill(pid, signal.SIGKILL)
        assert time.monotonic() < deadline, f"job scripts are left running: {left}"
        time.sleep(0.01)


def prepared(jobs, mode, host="gpu1"):
    """A job's folder with its files, as a launch writes them, for a stand-in tool.

    The job has a fresh id.
    """
    job = record(host=host)
    folder = jobs / job.id
    folder.mkdir(parents=True)
    parts = Ssh(jobs).parts(job, GPU1, STANDIN, [])
    text = script(folder, 1, parts, unset=[], expected="imgtool 1.2")
    (folder / "job.sh").write_text(text, encoding="utf-8")
    (folder / "job.run").write_text("1\n", encoding="utf-8")
    settings = json.dumps({"mode": mode}, indent=2)
    (folder / "job.settings.json").write_text(f"{settings}\n", "utf-8")
    return job, folder


def logged(folder, line):
    log = folder / "job.log"
    return lambda: log.exists() and line in log.read_text(encoding="utf-8").split("\n")


def ended(folder):
    return lambda: read(folder, 1).end


SHELLS = [
    pytest.param(
        shell,
        marks=pytest.mark.skipif(
            shutil.which(shell) is None, reason=f"{shell} is not installed here"
        ),
        id=shell,
    )
    for shell in ("/bin/sh", "bash", "fish")
]
"""Login shells of a far side: a POSIX one, bash, and fish, which is not POSIX."""


def far_side(shell, env=None):
    """The host gpu1, whose login shell here runs each remote command as ssh sends it.

    The statuses it answered are kept in ``statuses``.
    """
    program = shutil.which(shell)

    def runner(argv):
        assert argv[:-1] == [*SSH, "gpu1"]
        done = run_tool([program, "-c", argv[-1]], timeout=DEADLINE, env=env)
        runner.statuses.append(done.returncode)
        return done

    runner.statuses = []
    return runner


@pytest.mark.parametrize("shell", SHELLS)
def test_a_host_runs_the_start_observe_and_stop_as_its_login_shell_gets_them(
    tmp_path, monkeypatch, tidy, shell
):
    monkeypatch.setenv("STANDIN_RESULT", RESULT)
    jobs = tmp_path / "a store" / "jobs"
    job, folder = prepared(jobs, "sleep")
    kind = Ssh(jobs, runner=far_side(shell))

    started = kind.start(folder, job)
    until(logged(folder, "waiting"))
    listed = kind.observe([job])
    taken = kind.signal(job, listed["gpu1"][job.id], "TERM")
    until(ended(folder))
    gone = until(lambda: kind.observe([job]) == {"gpu1": {job.id: Gone(None)}})

    pid = read(folder, 1).started.pid
    assert started == Accepted(None)
    assert listed == {"gpu1": {job.id: Listed(pid, HOST, None)}}
    assert taken is True
    assert read(folder, 1).end.status == 143
    assert gone is True
    assert scripts(tmp_path) == []
    assert kind.runner.statuses[:3] == [0, 0, 0]


@pytest.mark.parametrize("shell", SHELLS)
def test_a_host_without_the_script_or_setsid_refuses_the_start(tmp_path, shell):
    jobs = tmp_path / "a store" / "jobs"
    job = record()
    folder = jobs / job.id
    folder.mkdir(parents=True)
    empty = tmp_path / "empty"
    empty.mkdir()
    bare = {**os.environ, "PATH": str(empty)}

    missing = Ssh(jobs, runner=far_side(shell)).start(folder, job)
    (folder / "job.sh").write_text("exit 0\n", encoding="utf-8")
    unset = Ssh(jobs, runner=far_side(shell, bare)).start(folder, job)

    assert missing == Refused(
        f"gpu1 cannot read {folder}/job.sh; the store must be at the same path there"
    )
    assert unset == Refused("gpu1 has no setsid")


def test_the_stop_signals_only_the_job_s_script_while_it_leads_its_group(
    tmp_path, monkeypatch, tidy
):
    monkeypatch.setenv("STANDIN_RESULT", RESULT)
    jobs = tmp_path / "a store" / "jobs"
    job, folder = prepared(jobs, "ignore")
    kind = Ssh(jobs, runner=far_side("/bin/sh"))
    kind.start(folder, job)
    until(logged(folder, "waiting"))
    pid = read(folder, 1).started.pid
    leader = subprocess.Popen(["sleep", "60"], start_new_session=True)  # noqa: S607
    member = subprocess.Popen(["sleep", "60"])  # noqa: S607 - in this test's group
    gone = subprocess.Popen(["true"])  # noqa: S607 - a process that ends
    gone.wait(timeout=DEADLINE)
    try:
        others = [
            kind.signal(job, Listed(other.pid, HOST, None), "KILL")
            for other in (leader, member, gone)
        ]
        alive = (leader.poll(), member.poll())
        termed = kind.signal(job, Listed(pid, HOST, None), "TERM")
        seen = (folder / "job.log").stat().st_size
        until(lambda: (folder / "job.log").stat().st_size > seen)
        survived = scripts(tmp_path)
        killed = kind.signal(job, Listed(pid, HOST, None), "KILL")
        until(lambda: not scripts(tmp_path))
    finally:
        for other in (leader, member):
            other.kill()
            other.wait(timeout=DEADLINE)

    assert others == [True, True, True]
    assert alive == (None, None)
    assert (termed, killed) == (True, True)
    assert survived == [pid]
    assert kind.runner.statuses[1:] == [66, 66, 66, 0, 0]
    assert read(folder, 1).end is None


@pytest.mark.parametrize(
    "spelling",
    [
        pytest.param("letter", id="a letter the host's ps cannot print"),
        pytest.param("link", id="another spelling of the store"),
    ],
)
def test_a_host_finds_and_stops_a_job_s_script_by_its_id(
    tmp_path, monkeypatch, tidy, spelling
):
    monkeypatch.setenv("STANDIN_RESULT", RESULT)
    if spelling == "letter":
        jobs = asked = tmp_path / "Données" / "jobs"
        env = {**os.environ, "LC_ALL": "C"}
    else:
        jobs = tmp_path / "real" / "jobs"
        jobs.mkdir(parents=True)
        (tmp_path / "link").symlink_to(tmp_path / "real")
        asked = tmp_path / "link" / "jobs"
        env = None
    job, folder = prepared(jobs, "sleep")
    Ssh(jobs, runner=far_side("/bin/sh", env)).start(folder, job)
    until(logged(folder, "waiting"))
    kind = Ssh(asked, runner=far_side("/bin/sh", env))
    pid = read(folder, 1).started.pid

    listed = kind.observe([job])
    taken = kind.signal(job, Listed(pid, HOST, None), "TERM")
    until(ended(folder))

    assert listed == {"gpu1": {job.id: Listed(pid, HOST, None)}}
    assert taken is True
    assert kind.runner.statuses == [0, 0]
    assert read(folder, 1).end.status == 143


def answering(status=0, stdout="", stderr=""):
    """A runner that answers every command alike, and records each."""

    def runner(argv):
        runner.seen.append(argv)
        return subprocess.CompletedProcess(argv, status, stdout, stderr)

    runner.seen = []
    return runner


def raising(error):
    def runner(argv):
        raise error

    return runner


JOBS = Path("/home/ana/store/jobs")
JOB = "20261117-160233-b81d"
"""The example job at an ssh host, whose script the answers below name."""
SCRIPT = f"{JOBS}/{JOB}/job.sh"

STARTS = [
    pytest.param(answering(stdout="started\n"), Accepted(None), id="started"),
    pytest.param(
        answering(stdout="Welcome to gpu1.\n\nstarted\n"),
        Accepted(None),
        id="started after a banner",
    ),
    pytest.param(
        answering(stdout="\n", stderr="  \n"),
        Refused("ssh gpu1 ended with status 0"),
        id="status 0 without started",
    ),
    pytest.param(
        answering(3),
        Refused(f"gpu1 cannot read {SCRIPT}; the store must be at the same path there"),
        id="no script there",
    ),
    pytest.param(answering(4), Refused("gpu1 has no setsid"), id="no setsid"),
    pytest.param(
        answering(
            255,
            stdout="started\n",
            stderr="Warning: Permanently added 'gpu1'.\nConnection to gpu1 closed.\n",
        ),
        Refused("ssh gpu1 failed: Connection to gpu1 closed."),
        id="ssh failed after the start",
    ),
    pytest.param(answering(255), Refused("ssh gpu1 failed"), id="ssh failed silently"),
    pytest.param(
        answering(127, stderr="tcsh: /bin/sh: Command not found.\n"),
        Refused("ssh gpu1 ended with status 127: tcsh: /bin/sh: Command not found."),
        id="another status",
    ),
    pytest.param(
        answering(1), Refused("ssh gpu1 ended with status 1"), id="another, silently"
    ),
    pytest.param(
        raising(OSError(errno.ENOENT, os.strerror(errno.ENOENT))),
        Refused("ssh cannot be run: No such file or directory"),
        id="no ssh",
    ),
    pytest.param(
        raising(subprocess.TimeoutExpired(["ssh"], 30)),
        Unconfirmed(),
        id="no answer in time",
    ),
]


@pytest.mark.parametrize(("runner", "outcome"), STARTS)
def test_a_start_is_what_the_host_answers(runner, outcome):
    job = record(JOB)

    assert Ssh(JOBS, runner=runner).start(JOBS / job.id, job) == outcome


def per_host(answers):
    """A runner that answers each host as given: a completed process or an error."""

    def runner(argv):
        runner.hosts.append(argv[len(SSH)])
        answer = answers[argv[len(SSH)]]
        if isinstance(answer, Exception):
            raise answer
        return subprocess.CompletedProcess(argv, *answer)

    runner.hosts = []
    return runner


def test_each_host_is_asked_once_and_lists_its_jobs_by_the_name_it_answers(tmp_path):
    jobs = tmp_path / "jobs"
    for name in ("j1", "j2", "j3", "j4", "j5", "j6"):
        (jobs / name).mkdir(parents=True)
    started = "started 1 2026-11-17T14:07:51Z {} 4242\n"
    (jobs / "j2" / "job.status").write_text(started.format("node7"), "utf-8")
    (jobs / "j3" / "job.status").write_text(started.format("node8"), "utf-8")
    (jobs / "j4" / "job.status").write_text(started.format("node7"), "utf-8")
    (jobs / "j6" / "job.status").write_text(
        started.format("node8").replace("started 1", "started 2"), "utf-8"
    )
    gpu1 = (
        "Last login: Tue Nov 17 14:02:11 2026 from 10.0.0.5\n"
        "host=login1\n"
        "host=node7\n"
        "    1 /sbin/init\n"
        f"  311 /bin/sh {jobs}/j1/job.sh\n"
        f"  312 /bin/sh {jobs}/j2/job.sh\n"
        f"  313 /bin/sh {jobs}/j3/job.sh\n"
        f"  315 /bin/sh {jobs}/j5/job.sh --more\n"
        f"x316 /bin/sh {jobs}/j5/job.sh\n"
        f"  317 /bin/sh {jobs}/j6/job.sh\n"
        f"  318 /bin/sh {jobs}/j1/job.sh\n"
    )
    runner = per_host(
        {
            "gpu1": (0, gpu1, ""),
            "gpu2": (255, "", "ssh: connect to host gpu2 port 22: No route to host\n"),
            "gpu3": subprocess.TimeoutExpired(["ssh"], 30),
            "gpu4": OSError(errno.ENOENT, os.strerror(errno.ENOENT)),
            "gpu5": (0, "", ""),
            "gpu6": (0, f"node7\n  311 /bin/sh {jobs}/k6/job.sh\n", ""),
            "gpu7": (0, "Welcome.\nhost= \n", ""),
            "gpu8": (127, "host=node7\n", "sh: 1: ps: not found\n"),
        }
    )
    asked = [record(name) for name in ("j1", "j2", "j3", "j4", "j5", "j6")]
    asked += [record(f"k{number}", f"gpu{number}") for number in range(2, 9)]
    asked.append(record("k7", "gpu1"))

    answer = Ssh(jobs, runner=runner).observe(asked)

    assert answer == {
        "gpu1": {
            "j1": Listed(311, "node7", None),
            "j2": Listed(312, "node7", None),
            "j3": Elsewhere("node7"),
            "j4": Gone(None),
            "j5": Gone(None),
            "j6": Listed(317, "node7", None),
            "k7": Gone(None),
        },
        "gpu2": None,
        "gpu3": None,
        "gpu4": None,
        "gpu5": None,
        "gpu6": None,
        "gpu7": None,
        "gpu8": None,
    }
    assert runner.hosts == [f"gpu{number}" for number in range(1, 9)]


@pytest.mark.parametrize(
    ("runner", "taken"),
    [
        pytest.param(answering(0), True, id="sent"),
        pytest.param(answering(66), True, id="nothing to stop"),
        pytest.param(answering(1), False, id="kill failed"),
        pytest.param(answering(2, stderr="sh: 1: Syntax error\n"), False, id="2"),
        pytest.param(
            answering(255, stderr="ssh: connect to host gpu1 port 22: timed out\n"),
            False,
            id="ssh failed",
        ),
        pytest.param(
            raising(OSError(errno.ENOENT, os.strerror(errno.ENOENT))),
            False,
            id="no ssh",
        ),
        pytest.param(
            raising(subprocess.TimeoutExpired(["ssh"], 30)),
            False,
            id="no answer in time",
        ),
    ],
)
def test_a_stop_is_taken_where_the_host_sent_it_or_found_nothing_to_stop(runner, taken):
    assert (
        Ssh(JOBS, runner=runner).signal(record(), Listed(52311, "gpu1", None), "TERM")
        is taken
    )


def test_a_host_runs_this_machine_s_script_and_has_no_word():
    kind = Ssh(JOBS)
    job = record()

    parts = kind.parts(job, GPU1, STANDIN, ["/data"])
    kind.reap()

    assert parts == direct(JOBS / job.id, STANDIN.program, ["resize"])
    assert kind.word(job) is None
    assert (kind.interval, kind.wait) == (30.0, 120.0)


class Hosts:
    """The ssh stand-in's state: the calls it took, and the mode of each host."""

    def __init__(self, state):
        self.state = state

    def mode(self, host, mode):
        """Make a host do what a mode says, whatever its name."""
        (self.state / "hosts").mkdir(exist_ok=True)
        (self.state / "hosts" / host).write_text(f"{mode}\n", encoding="utf-8")

    def named(self, host):
        """Make a host do what its name says again."""
        (self.state / "hosts" / host).unlink()

    def calls(self, word=""):
        """The calls taken, those whose remote command holds a word where given."""
        calls = self.state / "calls"
        lines = calls.read_text(encoding="utf-8").splitlines() if calls.exists() else []
        return [line for line in lines if word in line]


@pytest.fixture
def hosts(tmp_path, monkeypatch, tidy):
    """The ssh stand-in first on PATH; every job script started ends with the test."""
    state = tmp_path / "standins"
    state.mkdir()
    monkeypatch.setenv("PATH", f"{BIN}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("STANDIN_STATE", str(state))
    monkeypatch.setenv("STANDIN_RESULT", RESULT)
    return Hosts(state)


@pytest.mark.parametrize(
    "argv",
    [
        pytest.param(["-p", "22", "gpu1", "true"], id="an option"),
        pytest.param(["-o", "StrictHostKeyChecking=no", "gpu1", "true"], id="-o"),
        pytest.param(["gpu1"], id="no command"),
    ],
)
def test_the_stand_in_refuses_what_it_does_not_know(hosts, argv):
    done = subprocess.run(  # noqa: S603 - a stand-in, no shell
        [BIN / "ssh", *argv], capture_output=True, text=True, check=False
    )

    assert done.returncode == 2
    assert (
        done.stderr
        == {
            "-p": "ssh: unrecognized option '-p'\n",
            "-o": "ssh: unrecognized option '-o StrictHostKeyChecking=no'\n",
            "gpu1": "ssh stand-in: give a host and a command\n",
        }[argv[0]]
    )
    assert hosts.calls() == [" ".join(["ssh", *argv])]


def standins(timeout=DEADLINE, env=None):
    return lambda argv: run_tool(argv, timeout=timeout, env=env)


@pytest.mark.parametrize(
    ("host", "outcome"),
    [
        pytest.param("gpu1", Accepted(None), id="started"),
        pytest.param(
            "refused",
            Refused(
                "ssh refused failed: ssh: connect to host refused port 22: "
                "Connection refused"
            ),
            id="refused",
        ),
        pytest.param(
            "drops",
            Refused("ssh drops failed: Connection to drops closed by remote host."),
            id="dropped after the start",
        ),
        pytest.param("silent", Unconfirmed(), id="silent"),
    ],
)
def test_the_stand_in_s_hosts_start_a_job_or_refuse_it(hosts, tmp_path, host, outcome):
    jobs = tmp_path / "a store" / "jobs"
    job, folder = prepared(jobs, "sleep", host=host)

    started = Ssh(jobs, runner=standins(1.0)).start(folder, job)
    runs = outcome == Accepted(None) or host == "drops"
    if runs:
        until(logged(folder, "waiting"))

    assert started == outcome
    assert bool(scripts(tmp_path)) is runs
    assert len(hosts.calls("setsid -f")) == 1


def test_the_stand_in_s_host_without_the_script_or_setsid_refuses_it(hosts, tmp_path):
    jobs = tmp_path / "a store" / "jobs"
    job = record()
    folder = jobs / job.id
    folder.mkdir(parents=True)
    bare = {**os.environ, "PATH": str(BIN)}

    missing = Ssh(jobs, runner=standins()).start(folder, job)
    (folder / "job.sh").write_text("exit 0\n", encoding="utf-8")
    unset = Ssh(jobs, runner=standins(env=bare)).start(folder, job)

    assert missing == Refused(
        f"gpu1 cannot read {folder}/job.sh; the store must be at the same path there"
    )
    assert unset == Refused("gpu1 has no setsid")


@pytest.fixture(scope="module")
def tools():
    """The tools installed beside the tests, described once for the module."""
    return Tools()


@pytest.fixture
def store(tmp_path, monkeypatch):
    """A store whose project far has a location at each host, and gpu1 with setup.

    The location ``loaded`` is gpu1 with lines that give the token the server's
    environment does not hold.
    """
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.delenv("IMGTOOL_TOKEN", raising=False)
    made = Store(tmp_path / "a store")
    made.projects.mkdir(parents=True)
    made.jobs.mkdir()
    made.write_default()
    names = ("gpu1", "twin", "refused", "drops", "silent")
    locations = {name: {"kind": "ssh", "host": name} for name in names}
    setup = ["IMGTOOL_TOKEN=t0k3n", "export IMGTOOL_TOKEN"]
    locations["loaded"] = {"kind": "ssh", "host": "gpu1", "setup": setup}
    (made.projects / "far.json").write_text(
        json.dumps({"roots": [str(tmp_path)], "locations": locations}),
        encoding="utf-8",
    )
    return made


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def at_hosts(store, tools, hosts, clock):
    """Jobs at the stand-in's hosts, asked at every pass; ``timeout`` for ssh."""

    def make(timeout=DEADLINE):
        kind = Ssh(store.jobs, runner=standins(timeout), interval=0)
        return Jobs(store, tools, kinds={"ssh": kind}, clock=clock, every=None)

    return make


@pytest.fixture
def images(tmp_path):
    made = tmp_path / "images"
    made.mkdir()
    for name in ("a.png", "b.png"):
        (made / name).write_bytes(b"")
    return made


def launch(jobs, words, given, *, at="gpu1", key="k1"):
    asked = {
        "key": key,
        "project": "far",
        "location": at,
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


def test_a_job_runs_at_a_host_and_ends_with_its_result(at_hosts, hosts, images):
    jobs = at_hosts()
    summary = launch(jobs, ["resize"], {"folder": str(images), "width": 1024})
    folder = jobs.store.jobs / summary["id"]

    done = following(jobs, summary["id"], final)

    assert shown(summary) == ("queued", "starting")
    assert shown(done) == ("done", "exit status 0")
    assert read(folder, 1).started.host == HOST
    assert json.loads((folder / "job.result.json").read_text("utf-8")) == {"images": 2}
    assert (folder / "job.log").read_text("utf-8") == (
        "a.png: 1024 px wide\nb.png: 1024 px wide\n"
    )
    assert len(hosts.calls("setsid -f")) == 1
    assert hosts.calls("uname -n")[0] == (
        "ssh -o BatchMode=yes -o ConnectTimeout=10 gpu1 /bin/sh -c "
        """'printf "host=%s\\n" "$(uname -n)"; ps -ww -o pid=,args= -u "$(id -u)"'"""
    )


def test_a_variable_a_setup_line_exports_at_a_host_is_seen_by_the_tool(
    at_hosts, hosts, images
):
    jobs = at_hosts()
    summary = launch(jobs, ["upload"], {"folder": str(images)}, at="loaded")
    folder = jobs.store.jobs / summary["id"]

    done = following(jobs, summary["id"], final)

    assert shown(done) == ("done", "exit status 0")
    assert (folder / "job.log").read_text("utf-8") == (
        "a.png: uploaded\nb.png: uploaded\n"
    )
    assert "\ncommand eval 'export IMGTOOL_TOKEN'\n" in (folder / "job.sh").read_text(
        "utf-8"
    )
    assert len(hosts.calls("setsid -f")) == 1


def recorded(folder):
    """The state ``job.json`` holds: its name and message."""
    state = json.loads((folder / "job.json").read_text("utf-8"))["state"]
    return state["name"], state["message"]


def test_a_job_whose_host_refuses_the_connection_fails_with_ssh_s_words(
    at_hosts, tmp_path
):
    jobs = at_hosts()

    summary = launch(jobs, ["wait"], {"seconds": 600}, at="refused")
    folder = jobs.store.jobs / summary["id"]

    message = (
        "ssh refused failed: ssh: connect to host refused port 22: Connection refused"
    )
    assert shown(summary) == ("failed", message)
    assert recorded(folder) == ("failed", message)
    assert summary["stop_asked"] is False
    assert scripts(tmp_path) == []
    assert not (folder / "job.status").exists()


def test_a_start_a_host_does_not_confirm_fails_and_its_late_run_runs_nothing(
    at_hosts,
):
    jobs = at_hosts(1.0)

    summary = launch(jobs, ["wait"], {"seconds": 600}, at="silent")
    folder = jobs.store.jobs / summary["id"]
    late = subprocess.run(  # noqa: S603 - the job's script, run late, no shell
        ["/bin/sh", folder / "job.sh"], capture_output=True, check=False
    )

    assert shown(summary) == ("failed", "start not confirmed")
    assert recorded(folder) == ("failed", "start not confirmed")
    assert summary["stop_asked"] is True
    assert late.returncode == 99
    assert read(folder, 1).started is None
    assert read(folder, 1).end.reason == "stopped before it started"


def test_a_connection_that_drops_after_the_start_fails_the_job_while_it_runs(
    at_hosts, tmp_path
):
    jobs = at_hosts()

    summary = launch(jobs, ["wait"], {"seconds": 600}, at="drops")
    folder = jobs.store.jobs / summary["id"]
    until(logged(folder, "waited 0 s"))
    jobs.follow()

    assert shown(summary) == (
        "failed",
        "ssh drops failed: Connection to drops closed by remote host.",
    )
    assert shown(jobs.job(summary["id"])["job"]) == shown(summary)
    assert scripts(tmp_path) == [read(folder, 1).started.pid]


def test_a_running_job_is_stopped_at_its_host(at_hosts, hosts):
    jobs = at_hosts()
    job_id = launch(jobs, ["wait"], {"seconds": 600})["id"]
    running = following(jobs, job_id, printing(jobs, job_id))
    pid = read(jobs.store.jobs / job_id, 1).started.pid

    _, sent, _ = jobs.stop(job_id, by=None)
    done = following(jobs, job_id, final)

    assert SINCE.fullmatch(running["message"])
    assert sent is True
    assert shown(done) == ("stopped", "stopped on request; exit status 143")
    [stop] = hosts.calls("kill -s")
    assert f"kill -s TERM -- -{pid} ;;" in stop


def test_a_host_whose_login_shell_prints_a_line_is_followed_and_stopped(
    at_hosts, hosts
):
    hosts.mode("gpu1", "banner")
    jobs = at_hosts()
    job_id = launch(jobs, ["wait"], {"seconds": 600})["id"]
    running = following(jobs, job_id, printing(jobs, job_id))

    _, sent, _ = jobs.stop(job_id, by=None)
    done = following(jobs, job_id, final)

    assert SINCE.fullmatch(running["message"])
    assert sent is True
    assert shown(done) == ("stopped", "stopped on request; exit status 143")
    assert len(hosts.calls("kill -s TERM")) == 1


def test_a_job_that_ignores_term_gets_kill_after_the_wait(
    at_hosts, hosts, clock, tmp_path
):
    jobs = at_hosts()
    job_id = launch(jobs, ["wait"], {"seconds": 600, "ignore_term": True})["id"]
    following(jobs, job_id, printing(jobs, job_id))

    _, sent, _ = jobs.stop(job_id, by=None)
    log = jobs.store.jobs / job_id / "job.log"
    seen = log.stat().st_size
    until(lambda: log.stat().st_size > seen)
    jobs.follow()
    before = (hosts.calls("kill -s"), scripts(tmp_path))
    clock.advance(30)
    jobs.follow()
    until(lambda: not scripts(tmp_path))
    jobs.follow()
    done = jobs.job(job_id)["job"]

    assert sent is True
    assert len(before[0]) == 1
    assert len(before[1]) == 1
    assert [call.split("kill -s ")[1][:4] for call in hosts.calls("kill -s")] == [
        "TERM",
        "KILL",
    ]
    assert shown(done) == ("stopped", "stopped on request; ended without a status")


def test_a_host_that_answers_as_another_machine_leaves_the_job_to_its_end_line(
    at_hosts, hosts, tmp_path
):
    hosts.mode("twin", "up")
    jobs = at_hosts()
    job_id = launch(jobs, ["wait"], {"seconds": 600}, at="twin")["id"]
    following(jobs, job_id, printing(jobs, job_id))

    hosts.named("twin")
    elsewhere = following(jobs, job_id, lambda summary: True)
    _, sent, _ = jobs.stop(job_id, by=None)
    jobs.follow()
    still = scripts(tmp_path)
    os.killpg(read(jobs.store.jobs / job_id, 1).started.pid, signal.SIGTERM)
    done = following(jobs, job_id, final)

    assert elsewhere["state"] == "running"
    assert SINCE.fullmatch(elsewhere["message"])
    assert sent is False
    assert len(still) == 1
    assert hosts.calls("kill -s") == []
    assert shown(done) == ("stopped", "stopped on request; exit status 143")


def test_a_silent_host_s_job_waits_and_its_stop_is_sent_once_it_answers(
    at_hosts, hosts
):
    jobs = at_hosts(1.0)
    job_id = launch(jobs, ["wait"], {"seconds": 600})["id"]
    following(jobs, job_id, printing(jobs, job_id))

    hosts.mode("gpu1", "silent")
    _, sent, _ = jobs.stop(job_id, by=None)
    silent = following(jobs, job_id, lambda summary: True)
    tried = len(hosts.calls("kill -s"))
    hosts.named("gpu1")
    done = following(jobs, job_id, final)

    assert sent is False
    assert silent["state"] == "running"
    assert re.fullmatch(
        rf"{SINCE.pattern}; gpu1 has not answered since 15:05", silent["message"]
    )
    assert tried == 1
    assert len(hosts.calls("kill -s TERM")) == 2
    assert shown(done) == ("stopped", "stopped on request; exit status 143")


def test_an_end_line_ends_a_job_while_its_host_is_silent(at_hosts, hosts, images):
    jobs = at_hosts(1.0)
    job_id = launch(jobs, ["resize"], {"folder": str(images)})["id"]

    hosts.mode("gpu1", "silent")
    done = following(jobs, job_id, final)

    assert shown(done) == ("done", "exit status 0")
    assert hosts.calls("uname -n")


def test_a_job_that_ended_runs_again_at_its_host(at_hosts, hosts, images):
    jobs = at_hosts()
    job_id = launch(jobs, ["resize"], {"folder": str(images)})["id"]
    following(jobs, job_id, final)

    summary, existing, _ = jobs.restart(
        job_id,
        Restart.model_validate({"overwrite": True, "key": "k2", "version": "1.2"}),
        by=None,
    )
    done = following(jobs, job_id, final)

    assert (existing, summary["run"]) == (False, 2)
    assert shown(done) == ("done", "exit status 0")
    folder = jobs.store.jobs / job_id
    assert read(folder, 2).end.status == 0
    assert "printf 'started 2 %s %s %s\\n'" in (folder / "job.sh").read_text("utf-8")
    assert len(hosts.calls("setsid -f")) == 2


def test_a_server_started_again_finds_a_job_at_its_host_by_its_path(at_hosts):
    first = at_hosts()
    job_id = launch(first, ["wait"], {"seconds": 600})["id"]
    following(first, job_id, printing(first, job_id))

    again = at_hosts()
    running = following(again, job_id, lambda summary: summary["state"] == "running")
    _, sent, _ = again.stop(job_id, by=None)
    done = following(again, job_id, final)

    assert SINCE.fullmatch(running["message"])
    assert sent is True
    assert shown(done) == ("stopped", "stopped on request; exit status 143")


def test_ssh_stop_does_not_conflate_kill_exit_one_with_not_the_script():
    from typantic.server.locations import NOT_THE_SCRIPT  # noqa: PLC0415

    assert NOT_THE_SCRIPT != 1
    assert (
        Ssh(JOBS, runner=answering(1)).signal(
            record(), Listed(52311, "gpu1", None), "TERM"
        )
        is False
    )
    assert (
        Ssh(JOBS, runner=answering(NOT_THE_SCRIPT)).signal(
            record(), Listed(52311, "gpu1", None), "TERM"
        )
        is True
    )
