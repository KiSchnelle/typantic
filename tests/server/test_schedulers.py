"""Slurm and PBS: a job's directives, its submission, the queue, the word, a stop."""

import errno
import json
import os
import re
import signal
import subprocess
import time
from pathlib import Path

import pytest
from conftest import RECORD, end

from typantic import _names
from typantic.entry import RESULT
from typantic.server._subprocess import run_tool
from typantic.server.jobs import Jobs, Launch, Restart
from typantic.server.locations import Accepted, Refused, Unconfirmed
from typantic.server.schedulers import (
    GOING,
    LEFT,
    Pbs,
    Slurm,
    pbs_directives,
    pbs_name,
    slurm_directives,
)
from typantic.server.script import script
from typantic.server.states import UNSTARTED, Gone, Listed, parse
from typantic.server.store import Pbs as PbsSettings
from typantic.server.store import Record, Store
from typantic.server.store import Slurm as SlurmSettings
from typantic.server.tools import Tool, Tools

BIN = Path(__file__).parent / "bin"
DEADLINE = 30.0
HOST = os.uname().nodename
JOBS = Path(f"/home/ana/.{_names.PACKAGE}/jobs")
GPU = SlurmSettings.model_validate(
    {key: value for key, value in RECORD["location"].items() if key != "name"}
)
"""The example location ``gpu``."""
CLUSTER_A = (
    "sbatch sent it to the cluster clusterA as job 98765; "
    "only this cluster's jobs are followed"
)
"""The start of the message of a job sbatch sent to the cluster clusterA."""


def record(job_id="20261117-140509-3fa2", **fields):
    return Record.model_validate(
        {**RECORD, "id": job_id, "scheduler_id": "98765", "state": None, **fields}
    )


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


def test_the_directives_come_in_their_order_each_where_it_is_set():
    full = GPU.model_copy(update={"extra": ["--account=lab", "--qos=short"]})

    assert slurm_directives(full) == [
        "#SBATCH --partition=gpu",
        "#SBATCH --cpus-per-task=8",
        "#SBATCH --gres=gpu:1",
        "#SBATCH --mem=32G",
        "#SBATCH --time=120",
        "#SBATCH --account=lab",
        "#SBATCH --qos=short",
    ]
    assert slurm_directives(SlurmSettings(kind="slurm")) == []
    assert slurm_directives(SlurmSettings(kind="slurm", gpus=0)) == []


def test_slurm_s_script_is_written_line_by_line():
    tool = Tool("imgtool", "imgtool", "/home/ana/venv/bin/imgtool", "1.2", None)
    folder = JOBS / "20261117-140509-3fa2"
    parts = Slurm(JOBS).parts(record(), GPU, tool, ["/data/lab"])

    text = script(folder, 1, parts, unset=["IMGTOOL_WIDTH"], expected="imgtool 1.2")

    now = '"$("$job_date" -u +%Y-%m-%dT%H:%M:%SZ)"'
    assert text.splitlines() == [
        "#!/bin/sh",
        "#SBATCH --partition=gpu",
        "#SBATCH --cpus-per-task=8",
        "#SBATCH --gres=gpu:1",
        "#SBATCH --mem=32G",
        "#SBATCH --time=120",
        "#SBATCH --account=lab",
        f"cd {folder} || exit 97",
        '[ "$(cat job.run 2>/dev/null)" = 1 ] || exit 98',
        "exec </dev/null >>job.log 2>&1",
        "job_date=$(command -v date)",
        "if [ -e job.stop ]; then",
        f"  printf 'not-run 1 %s stopped before it started\\n' {now} >>job.status",
        "  exit 99",
        "fi",
        (
            f'printf \'started 1 %s %s %s %s\\n\' {now} "$(uname -n)" "$$" '
            '"$SLURM_JOB_ID" >>job.status'
        ),
        (
            "command unset IMGTOOL_WIDTH || { printf 'not-run 1 %s a setup line "
            "made a variable of the settings read-only; see the log\\n' "
            f"{now} >>job.status; exit 99; }}"
        ),
        "if ! said=$(/home/ana/venv/bin/imgtool --version); then",
        '  [ -z "$said" ] || printf \'%s\\n\' "$said"',
        (
            "  printf 'not-run 1 %s the tool did not start here; see the log\\n' "
            f"{now} >>job.status"
        ),
        "  exit 99",
        "fi",
        "said=${said##*",
        "}",
        "if [ \"$said\" != 'imgtool 1.2' ]; then",
        (
            "  printf 'error: this job was prepared for %s; here the tool says: %s\\n' "
            "'imgtool 1.2' \"$said\""
        ),
        (
            f"  printf 'not-run 1 %s prepared for %s; here: %s\\n' {now} 'imgtool 1.2' "
            '"$said" >>job.status'
        ),
        "  exit 99",
        "fi",
        "trap : TERM INT",
        (
            f"{RESULT}={folder}/job.result.json /home/ana/venv/bin/imgtool resize "
            "--config job.settings.json"
        ),
        "s=$?",
        f"printf 'ended 1 %s %s\\n' {now} \"$s\" >>job.status",
        'exit "$s"',
    ]


def test_a_scheduler_s_parts_hold_the_setup_lines_after_its_directives():
    tool = Tool("imgtool", "imgtool", "/home/ana/venv/bin/imgtool", "1.2", None)
    setup = ["module load cuda"]
    slurm = GPU.model_copy(update={"setup": setup})
    pbs = PbsSettings(kind="pbs", partition="gpuq", setup=setup)

    at_slurm = Slurm(JOBS).parts(record(), slurm, tool, [])
    at_pbs = Pbs(JOBS).parts(record(), pbs, tool, [])

    assert at_slurm == Slurm(JOBS).parts(record(), GPU, tool, [])._replace(
        setup=("module load cuda",)
    )
    assert (at_pbs.directives, at_pbs.setup) == (
        ["#PBS -q gpuq"],
        ("module load cuda",),
    )


STARTS = [
    pytest.param(answering(stdout="98765\n"), Accepted("98765"), id="an id"),
    pytest.param(
        answering(stdout="\n98765;clusterA\n"),
        Refused(f"{CLUSTER_A}, so it was cancelled there"),
        id="an id;cluster",
    ),
    pytest.param(
        answering(stdout=" \n"), Refused("sbatch answered no job id"), id="no id"
    ),
    pytest.param(
        answering(stdout="Submitted batch job 98765\n"),
        Refused("sbatch answered no job id"),
        id="no id alone",
    ),
    pytest.param(
        answering(
            1,
            stderr=(
                "sbatch: error: invalid partition specified: gpux\n"
                "sbatch: error: Batch job submission failed: Invalid partition\n\n"
            ),
        ),
        Refused("sbatch: error: Batch job submission failed: Invalid partition"),
        id="refused, the last line",
    ),
    pytest.param(
        answering(255, stderr=" \n"),
        Refused("sbatch ended with status 255"),
        id="refused without a word",
    ),
    pytest.param(
        raising(OSError(errno.ENOENT, os.strerror(errno.ENOENT))),
        Refused("sbatch cannot be run: No such file or directory"),
        id="cannot run",
    ),
    pytest.param(
        raising(subprocess.TimeoutExpired(["sbatch"], 30)),
        Unconfirmed(),
        id="no answer in time",
    ),
]


@pytest.mark.parametrize(("runner", "outcome"), STARTS)
def test_a_start_is_what_sbatch_answers(runner, outcome):
    folder = JOBS / "20261117-140509-3fa2"

    assert Slurm(JOBS, runner=runner).start(folder, record()) == outcome


@pytest.mark.parametrize(
    ("cancel", "said"),
    [
        pytest.param((0, "", ""), ", so it was cancelled there", id="cancelled"),
        *(
            pytest.param(
                answer,
                ", and scancel -M clusterA 98765 failed: it may run there",
                id=name,
            )
            for answer, name in (
                ((1, "", "scancel: error: Invalid job id specified\n"), "refused"),
                (OSError(errno.ENOENT, os.strerror(errno.ENOENT)), "cannot run"),
                (subprocess.TimeoutExpired(["scancel"], 30), "no answer in time"),
            )
        ),
    ],
)
def test_a_job_sbatch_sent_to_another_cluster_is_cancelled_there_and_refused(
    cancel, said
):
    seen = []

    def runner(argv):
        seen.append(argv)
        if argv[0] == "sbatch":
            return subprocess.CompletedProcess(argv, 0, "98765;clusterA\n", "")
        if isinstance(cancel, Exception):
            raise cancel
        return subprocess.CompletedProcess(argv, *cancel)

    started = Slurm(JOBS, runner=runner).start(JOBS / "j1", record("j1"))

    assert started == Refused(f"{CLUSTER_A}{said}")
    assert seen[1:] == [["scancel", "-M", "clusterA", "98765"]]


def test_the_queue_lists_the_jobs_it_holds_by_their_ids_with_its_word():
    runner = answering(
        stdout=(
            "98765 PENDING\n"
            "98766 RUNNING\n"
            "98767\n"
            "  98768   COMPLETING  \n"
            "98769 RUNNING and more\n"
            "98765 RUNNING\n"
        )
    )
    asked = [
        record("a", scheduler_id="98765"),
        record("b", scheduler_id="98766"),
        record("c", scheduler_id="98767"),
        record("d", scheduler_id="98768"),
        record("e", scheduler_id="98769"),
        record("f", scheduler_id="98770"),
        record("g", scheduler_id=None),
    ]

    answer = Slurm(JOBS, runner=runner).observe(asked)

    assert answer == {
        "slurm": {
            "a": Listed(None, None, "PENDING"),
            "b": Listed(None, None, "RUNNING"),
            "c": Gone(None),
            "d": Listed(None, None, "COMPLETING"),
            "e": Gone(None),
            "f": Gone(None),
            "g": Gone(None),
        }
    }


def test_the_queue_is_asked_for_the_person_s_jobs_by_their_user_id(monkeypatch):
    monkeypatch.setattr(os, "getuid", lambda: 1001)
    runner = answering()

    made = Slurm(JOBS, runner=runner)
    made.observe([])

    assert made.user == "1001"
    assert runner.seen == [["squeue", "-h", "-u", "1001", "-o", "%i %T"]]


def test_the_queue_is_asked_by_the_user_id_whatever_the_environment_names(
    monkeypatch,
):
    monkeypatch.setenv("LOGNAME", "someone-else")
    monkeypatch.setenv("USER", "someone-else")
    runner = answering()

    Slurm(JOBS, runner=runner).observe([])

    assert runner.seen == [["squeue", "-h", "-u", str(os.getuid()), "-o", "%i %T"]]


@pytest.mark.parametrize(
    "runner",
    [
        pytest.param(answering(1, "98765 PENDING\n"), id="another status"),
        pytest.param(
            raising(OSError(errno.ENOENT, os.strerror(errno.ENOENT))), id="cannot run"
        ),
        pytest.param(
            raising(subprocess.TimeoutExpired(["squeue"], 30)), id="no answer in time"
        ),
    ],
)
def test_a_queue_that_does_not_answer_is_no_answer(runner):
    assert Slurm(JOBS, runner=runner).observe([record()]) == {"slurm": None}


WORDS = [
    pytest.param(answering(stdout="COMPLETED\n"), "COMPLETED", id="COMPLETED"),
    pytest.param(answering(stdout="CANCELLED by 1001\n"), "CANCELLED", id="by whom"),
    pytest.param(answering(stdout="\n  timeout \n"), "TIMEOUT", id="upper case"),
    pytest.param(answering(stdout="NODE_FAIL\nCOMPLETED\n"), "NODE_FAIL", id="first"),
    pytest.param(answering(stdout=""), None, id="empty"),
    pytest.param(
        answering(1, stderr="Slurm accounting storage is disabled\n"),
        None,
        id="accounting off",
    ),
    *(
        pytest.param(answering(stdout=f"{going}\n"), None, id=going)
        for going in sorted(GOING)
    ),
    pytest.param(
        raising(OSError(errno.ENOENT, os.strerror(errno.ENOENT))), None, id="no sacct"
    ),
    pytest.param(
        raising(subprocess.TimeoutExpired(["sacct"], 30)), None, id="no answer"
    ),
]


@pytest.mark.parametrize(("runner", "word"), WORDS)
def test_the_word_is_the_first_of_sacct_s_answer_once_the_job_has_ended(runner, word):
    assert Slurm(JOBS, runner=runner).word(record()) == word


def test_the_words_of_a_job_still_going_are_these():
    assert {"PENDING", "RUNNING", "COMPLETING", "CONFIGURING", "SUSPENDED"} == GOING


@pytest.mark.parametrize(
    ("runner", "taken"),
    [
        pytest.param(answering(), True, id="taken"),
        pytest.param(
            answering(1, stderr="scancel: error: Invalid job id specified\n"),
            False,
            id="refused",
        ),
        pytest.param(
            raising(OSError(errno.ENOENT, os.strerror(errno.ENOENT))),
            False,
            id="cannot run",
        ),
        pytest.param(
            raising(subprocess.TimeoutExpired(["scancel"], 30)),
            False,
            id="no answer in time",
        ),
    ],
)
def test_a_stop_is_scancel_and_taken_where_it_ends_with_status_0(runner, taken):
    listed = Listed(None, None, "RUNNING")

    assert Slurm(JOBS, runner=runner).signal(record(), listed, "TERM") is taken


def test_slurm_sends_its_own_kill_and_reaps_nothing_here():
    runner = answering()
    made = Slurm(JOBS, runner=runner)

    killed = made.signal(record(), Listed(None, None, "COMPLETING"), "KILL")
    made.reap()

    assert killed is True
    assert runner.seen == []
    assert (made.interval, made.wait) == (15.0, 120.0)


class Cluster:
    """The stand-ins' state: their modes, their calls, and the jobs they hold.

    Slurm's stand-ins keep a job in ``jobs/<id>``, and ``standin-slurm-node``
    runs it.
    """

    node = "standin-slurm-node"
    held = "jobs"

    def __init__(self, state):
        self.state = state
        self.nodes = []

    def mode(self, program, mode):
        (self.state / program).write_text(f"{mode}\n", encoding="utf-8")

    def calls(self, program):
        calls = self.state / "calls"
        lines = calls.read_text(encoding="utf-8").splitlines() if calls.exists() else []
        return [line for line in lines if line.split(" ", 1)[0] == program]

    def read(self, scheduler_id, name):
        """One of the files the stand-ins keep of a job, stripped."""
        held = self.state / self.held / scheduler_id / name
        return held.read_text("utf-8").strip()

    def word(self, scheduler_id):
        return self.read(scheduler_id, "state")

    def run(self, scheduler_id):
        """Run a job the queue holds, as a node does; the test ends it."""
        node = subprocess.Popen(  # noqa: S603 - a stand-in, no shell
            [BIN / self.node, self.state / self.held / scheduler_id],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        self.nodes.append(node)
        return node

    def group(self, scheduler_id, number):
        """Signal the process group a running job wrote down."""
        os.killpg(int(self.read(scheduler_id, "pgid")), number)

    def end(self):
        for node in self.nodes:
            end(node)


def standing_in(made, monkeypatch, program):
    """The stand-ins first on PATH, their state's folder made, the submission held."""
    made.state.mkdir()
    monkeypatch.setenv("PATH", f"{BIN}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("STANDIN_STATE", str(made.state))
    made.mode(program, "hold")
    return made


@pytest.fixture
def cluster(tmp_path, monkeypatch):
    """The Slurm stand-ins first on PATH; every job a test ran ends with it."""
    made = standing_in(Cluster(tmp_path / "cluster"), monkeypatch, "sbatch")
    yield made
    made.end()


class Server(Cluster):
    """PBS's stand-ins keep a job in ``pbs/<id>``, and ``standin-pbs-node`` runs it."""

    node = "standin-pbs-node"
    held = "pbs"


@pytest.fixture
def pbs(tmp_path, monkeypatch):
    """The PBS stand-ins first on PATH; every job a test ran ends with it."""
    made = standing_in(Server(tmp_path / "pbs"), monkeypatch, "qsub")
    yield made
    made.end()


@pytest.mark.parametrize(
    "program", ["sbatch", "squeue", "sacct", "scancel", "qsub", "qstat", "qdel"]
)
def test_a_stand_in_refuses_an_option_it_does_not_know(cluster, program):
    done = subprocess.run(  # noqa: S603 - a stand-in, no shell
        [BIN / program, "--bogus"], capture_output=True, text=True, check=False
    )

    assert done.returncode == 2
    assert done.stderr == f"{program}: unrecognized option '--bogus'\n"
    assert cluster.calls(program) == [f"{program} --bogus"]


def standins(argv):
    return run_tool(argv, timeout=DEADLINE)


def held_script(folder, settings, *, mode="sleep"):
    """A job's folder at Slurm or PBS, its script running the tool's stand-in."""
    folder.mkdir(parents=True)
    tool = Tool("imgtool", "imgtool", str(BIN / "imgtool-standin"), "1.2", None)
    kind = Pbs if settings.kind == "pbs" else Slurm
    location = {"name": "gpu", **settings.model_dump(mode="json")}
    job = record(folder.name, scheduler_id=None, location=location)
    parts = kind(folder.parent).parts(job, settings, tool, [])
    text = script(folder, 1, parts, unset=[], expected="imgtool 1.2")
    (folder / "job.sh").write_text(text, encoding="utf-8")
    (folder / "job.run").write_text("1\n", encoding="utf-8")
    settings_file = json.dumps({"mode": mode}, indent=2)
    (folder / "job.settings.json").write_text(f"{settings_file}\n", "utf-8")
    return job


@pytest.mark.parametrize(
    ("mode", "settings", "outcome"),
    [
        pytest.param("hold", GPU, Accepted("98765"), id="hold"),
        pytest.param(
            "cluster",
            GPU,
            Refused(f"{CLUSTER_A}, so it was cancelled there"),
            id="cluster",
        ),
        pytest.param(
            "hold",
            GPU.model_copy(update={"partition": "gpux"}),
            Refused("sbatch: error: invalid partition specified: gpux"),
            id="a partition it does not have",
        ),
        pytest.param(
            "hold",
            GPU.model_copy(update={"extra": ["--bogus=1"]}),
            Refused("sbatch: unrecognized option '--bogus=1'"),
            id="a directive it does not know",
        ),
    ],
)
def test_the_stand_in_s_sbatch_takes_the_script_or_refuses_it(
    cluster, tmp_path, mode, settings, outcome
):
    cluster.mode("sbatch", mode)
    (cluster.state / "partitions").write_text("gpu\ndebug\n", encoding="utf-8")
    folder = tmp_path / "jobs" / "20261117-140509-3fa2"
    job = held_script(folder, settings)

    started = Slurm(folder.parent, runner=standins).start(folder, job)

    assert started == outcome
    if isinstance(outcome, Accepted):
        assert cluster.word("98765") == "PENDING"
        copy = cluster.state / "jobs" / "98765" / "script"
        assert copy.read_text("utf-8") == (folder / "job.sh").read_text("utf-8")
    if mode == "cluster":
        assert cluster.word("98765") == f"CANCELLED by {os.getuid()}"
        assert cluster.calls("scancel") == ["scancel -M clusterA 98765"]


def test_the_stand_ins_answer_for_this_cluster_alone(cluster, tmp_path):
    cluster.mode("sbatch", "cluster")
    folder = tmp_path / "jobs" / "20261117-140509-3fa2"
    held_script(folder, GPU)

    sent = standins(["sbatch", "--parsable", f"{folder}/job.sh"])
    listed = standins(["squeue", "-h", "-u", str(os.getuid()), "-o", "%i %T"])
    word = standins(["sacct", "-X", "-n", "--parsable2", "-j", "98765", "-o", "State"])
    here = standins(["scancel", "98765"])
    there = standins(["scancel", "-M", "clusterA", "98765"])
    bare = standins(["scancel", "-M", "clusterA"])

    assert (sent.returncode, sent.stdout) == (0, "98765;clusterA\n")
    assert (listed.returncode, listed.stdout) == (0, "")
    assert (word.returncode, word.stdout) == (0, "")
    assert here.returncode == 1
    assert (there.returncode, there.stderr) == (0, "")
    assert bare.returncode == 2
    assert cluster.word("98765") == f"CANCELLED by {os.getuid()}"


def test_a_percent_sign_in_the_store_s_path_reaches_slurm_s_output_as_it_is(
    cluster, tmp_path, monkeypatch
):
    monkeypatch.setenv("STANDIN_RESULT", RESULT)
    folder = tmp_path / "50%j" / "jobs" / "20261117-140509-3fa2"
    job = held_script(folder, GPU, mode="ok")

    started = Slurm(folder.parent, runner=standins).start(folder, job)
    cluster.run("98765").wait(timeout=DEADLINE)

    assert started == Accepted("98765")
    assert cluster.read("98765", "output") == f"{folder}/job.log"
    assert parse((folder / "job.status").read_text("utf-8"), 1).end[1] == 0
    assert (folder / "job.log").read_text("utf-8") == "a.png: 800 px wide\n"


def test_the_stand_in_s_sbatch_refuses_an_output_pattern_it_cannot_fill(
    cluster, tmp_path
):
    folder = tmp_path / "jobs" / "20261117-140509-3fa2"
    held_script(folder, GPU)

    sent = standins(["sbatch", f"--output={folder}/%u.log", f"{folder}/job.sh"])

    assert (sent.returncode, sent.stdout) == (2, "")
    assert sent.stderr == f"sbatch stand-in: no pattern %u in {folder}/%u.log\n"
    assert not (cluster.state / "jobs").exists()


@pytest.mark.parametrize(
    ("user", "listed"),
    [
        pytest.param(str(os.getuid()), "98765 PENDING\n", id="the caller's id"),
        pytest.param(str(os.getuid() + 1), "", id="another id"),
        pytest.param("someone-else", "", id="a name"),
    ],
)
def test_the_stand_in_s_squeue_lists_the_caller_s_jobs_by_user_id(
    cluster, tmp_path, user, listed
):
    folder = tmp_path / "jobs" / "20261117-140509-3fa2"
    job = held_script(folder, GPU)
    Slurm(folder.parent, runner=standins).start(folder, job)

    done = standins(["squeue", "-h", "-u", user, "-o", "%i %T"])

    assert (done.returncode, done.stdout, done.stderr) == (0, listed, "")


@pytest.fixture(scope="module")
def tools():
    """The tools installed beside the tests, described once for the module."""
    return Tools()


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    made = Store(tmp_path / "store")
    made.projects.mkdir(parents=True)
    made.jobs.mkdir()
    made.write_default()
    (made.projects / "lab.json").write_text(
        json.dumps(
            {
                "roots": [str(tmp_path)],
                "locations": {
                    "gpu": {"kind": "slurm", "partition": "gpu", "time_minutes": 120},
                    "batch": {"kind": "pbs", "partition": "workq", "cpus": 2},
                },
            }
        ),
        encoding="utf-8",
    )
    return made


def at_slurm(store, timeout=DEADLINE):
    """Slurm through the stand-ins, asked at every pass, a job gone concluded."""
    return Slurm(
        store.jobs,
        runner=lambda argv: run_tool(argv, timeout=timeout),
        interval=0,
        wait=0,
    )


@pytest.fixture
def jobs(store, tools, cluster):
    return Jobs(store, tools, kinds={"slurm": at_slurm(store)}, every=None)


@pytest.fixture
def images(tmp_path):
    made = tmp_path / "images"
    made.mkdir()
    for name in ("a.png", "b.png"):
        (made / name).write_bytes(b"")
    return made


def launch(jobs, words, given, *, key="k1", **fields):
    asked = {
        "key": key,
        "project": "lab",
        "location": "gpu",
        "app": "imgtool",
        "words": words,
        "version": "1.2",
        "given": given,
        **fields,
    }
    summary, _, _ = jobs.launch(Launch.model_validate(asked), by=None)
    return summary


def until(jobs, job_id, condition):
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


def queued(summary):
    return summary["message"] != "starting"


def printing(jobs, job_id):
    log = jobs.store.jobs / job_id / "job.log"

    def running(summary):
        printed = log.exists() and "waited 0 s" in log.read_text("utf-8")
        return summary["state"] == "running" and printed

    return running


def test_a_job_waits_in_the_queue_runs_and_ends_with_slurm_s_word(
    jobs, store, cluster, images
):
    job_id = launch(jobs, ["resize"], {"folder": str(images), "width": 1024})["id"]
    folder = store.jobs / job_id

    pending = until(jobs, job_id, queued)
    cluster.run("98765")
    done = until(jobs, job_id, final)

    assert shown(pending) == ("queued", "Slurm job 98765: PENDING")
    assert pending["scheduler_id"] == "98765"
    assert shown(done) == ("done", "exit status 0; Slurm: COMPLETED")
    status = parse((folder / "job.status").read_text("utf-8"), 1)
    assert (status.started.host, status.started.scheduler_id) == (HOST, "98765")
    assert json.loads((folder / "job.result.json").read_text("utf-8")) == {"images": 2}
    assert (folder / "job.log").read_text("utf-8") == (
        "a.png: 1024 px wide\nb.png: 1024 px wide\n"
    )
    assert cluster.calls("sacct") == ["sacct -X -n --parsable2 -j 98765 -o State"]
    assert json.loads((folder / "job.json").read_text("utf-8"))["state"] == {
        "name": "done",
        "message": "exit status 0; Slurm: COMPLETED",
        "at": done["ended"],
    }


def test_a_job_sbatch_sent_to_another_cluster_fails_at_once_cancelled_there(
    jobs, cluster
):
    cluster.mode("sbatch", "cluster")

    summary = launch(jobs, ["wait"], {"seconds": 600})
    jobs.follow()

    assert shown(summary) == ("failed", f"{CLUSTER_A}, so it was cancelled there")
    assert shown(jobs.job(summary["id"])["job"]) == shown(summary)
    assert cluster.word("98765") == f"CANCELLED by {os.getuid()}"
    assert cluster.calls("squeue") == []


def test_a_job_that_fails_is_failed_with_slurm_s_word(jobs, store, cluster):
    job_id = launch(jobs, ["fail"], {})["id"]
    until(jobs, job_id, queued)

    cluster.run("98765")
    done = until(jobs, job_id, final)

    assert shown(done) == ("failed", "exit status 1; Slurm: FAILED")
    log = (store.jobs / job_id / "job.log").read_text("utf-8")
    assert "RuntimeError: the disk is full" in log


TOKEN_SETUP = ["IMGTOOL_TOKEN=t0k3n", "export IMGTOOL_TOKEN"]
"""Setup lines that give the token, which the server's environment does not hold."""


def test_a_variable_a_setup_line_exports_at_slurm_is_seen_by_the_tool(
    jobs, store, cluster, images, monkeypatch
):
    monkeypatch.delenv("IMGTOOL_TOKEN", raising=False)
    changes = {"setup": TOKEN_SETUP}
    given = {"folder": str(images)}
    job_id = launch(jobs, ["upload"], given, location_changes=changes)["id"]
    until(jobs, job_id, queued)

    cluster.run("98765")
    done = until(jobs, job_id, final)

    assert shown(done) == ("done", "exit status 0; Slurm: COMPLETED")
    folder = store.jobs / job_id
    log = (folder / "job.log").read_text("utf-8")
    assert log == "a.png: uploaded\nb.png: uploaded\n"
    record = json.loads((folder / "job.json").read_text("utf-8"))
    assert record["location"]["setup"] == TOKEN_SETUP


def test_a_setup_line_that_fails_at_slurm_fails_the_job_as_not_run(
    jobs, store, cluster, images
):
    changes = {"setup": ["echo 'cuda: no such module' >&2; false", "echo never"]}
    given = {"folder": str(images)}
    job_id = launch(jobs, ["resize"], given, location_changes=changes)["id"]
    until(jobs, job_id, queued)

    cluster.run("98765")
    done = until(jobs, job_id, final)

    assert shown(done) == (
        "failed",
        "not run: setup line 1 failed; see the log; Slurm: FAILED",
    )
    folder = store.jobs / job_id
    assert (folder / "job.log").read_text("utf-8") == "cuda: no such module\n"
    assert not (folder / "job.result.json").exists()


@pytest.mark.parametrize("mode", ["off", "late"])
def test_without_slurm_s_word_the_end_line_alone_tells(jobs, cluster, images, mode):
    cluster.mode("sacct", mode)
    job_id = launch(jobs, ["resize"], {"folder": str(images)})["id"]
    until(jobs, job_id, queued)

    cluster.run("98765")
    done = until(jobs, job_id, final)

    assert shown(done) == ("done", "exit status 0")
    assert len(cluster.calls("sacct")) == 1


def test_a_service_at_its_time_limit_is_stopped(jobs, cluster):
    job_id = launch(jobs, ["wait"], {"seconds": 600})["id"]
    until(jobs, job_id, queued)
    cluster.run("98765")
    running = until(jobs, job_id, printing(jobs, job_id))

    (cluster.state / "timeout").touch()
    cluster.group("98765", signal.SIGTERM)
    done = until(jobs, job_id, final)

    assert running["message"].startswith(f"on {HOST} since ")
    assert shown(done) == ("stopped", "exit status 143; Slurm: TIMEOUT")


def test_another_job_at_its_time_limit_is_failed(store, tools, cluster):
    folder = store.jobs / "20261117-140509-3fa2"
    settings = GPU.model_copy(update={"time_minutes": 1})
    job = held_script(folder, settings)
    kind = at_slurm(store)
    accepted = kind.start(folder, job)
    held = job.model_copy(update={"scheduler_id": accepted.scheduler_id})
    (folder / "job.json").write_text(held.model_dump_json(), encoding="utf-8")
    jobs = Jobs(store, tools, kinds={"slurm": kind}, every=None)
    cluster.run("98765")
    log = folder / "job.log"
    until(jobs, job.id, lambda _: log.exists() and "waiting" in log.read_text("utf-8"))

    (cluster.state / "timeout").touch()
    cluster.group("98765", signal.SIGTERM)
    done = until(jobs, job.id, final)

    assert accepted == Accepted("98765")
    assert shown(done) == ("failed", "exit status 143; Slurm: TIMEOUT")


def test_a_submission_whose_id_was_not_recorded_takes_the_one_its_start_names(
    store, tools, cluster
):
    folder = store.jobs / "20261117-140509-3fa2"
    job = held_script(folder, GPU)
    kind = at_slurm(store)
    accepted = kind.start(folder, job)
    (folder / "job.json").write_text(job.model_dump_json(), encoding="utf-8")
    cluster.run("98765")
    status = folder / "job.status"
    log = folder / "job.log"
    deadline = time.monotonic() + DEADLINE
    # The stop is sent once the tool runs: stopped while the script still
    # checks the tool's version, the run ends without a status.
    while not (
        status.exists()
        and parse(status.read_text("utf-8"), 1).started
        and log.exists()
        and "waiting" in log.read_text("utf-8")
    ):
        assert time.monotonic() < deadline
        time.sleep(0.02)
    jobs = Jobs(store, tools, kinds={"slurm": kind}, every=None)

    jobs.follow()
    running = jobs.job(job.id)["job"]
    _, sent, _ = jobs.stop(job.id, by=None)
    done = until(jobs, job.id, final)

    assert (accepted, job.scheduler_id) == (Accepted("98765"), None)
    assert running["state"] == "running"
    assert running["scheduler_id"] == "98765"
    assert sent is True
    assert shown(done) == (
        "stopped",
        "stopped on request; exit status 143; Slurm: CANCELLED",
    )
    assert cluster.calls("scancel") == ["scancel 98765"]


def test_a_job_read_at_the_start_without_an_id_failed_during_its_launch(
    store, tools, cluster, job
):
    folder = job(store.jobs, "20261117-140509-3fa2", scheduler_id=None, state=None)
    jobs = Jobs(store, tools, kinds={"slurm": at_slurm(store)}, every=None)

    jobs.follow()

    summary = jobs.job("20261117-140509-3fa2")["job"]
    assert shown(summary) == ("failed", UNSTARTED)
    assert (folder / "job.stop").exists()
    assert cluster.calls("sacct") == []


def test_a_job_whose_node_failed_ended_without_a_status(jobs, cluster):
    job_id = launch(jobs, ["wait"], {"seconds": 600})["id"]
    until(jobs, job_id, queued)
    cluster.run("98765")
    until(jobs, job_id, printing(jobs, job_id))

    cluster.group("98765", signal.SIGKILL)
    cluster.nodes[-1].wait(timeout=DEADLINE)
    (cluster.state / "jobs" / "98765" / "state").write_text("NODE_FAIL\n", "utf-8")
    done = until(jobs, job_id, final)

    assert shown(done) == ("failed", "ended without a status; Slurm: NODE_FAIL")


def test_a_job_stopped_in_the_queue_is_cancelled_before_it_started(
    jobs, store, cluster
):
    job_id = launch(jobs, ["wait"], {"seconds": 600})["id"]
    until(jobs, job_id, queued)

    summary, sent, _ = jobs.stop(job_id, by=None)
    done = until(jobs, job_id, final)

    assert (sent, summary["stop_asked"]) == (True, True)
    assert shown(done) == ("stopped", "stopped before it started; Slurm: CANCELLED")
    assert cluster.calls("scancel") == ["scancel 98765"]
    assert not (store.jobs / job_id / "job.status").exists()


def test_a_running_job_is_stopped_with_scancel(jobs, cluster):
    job_id = launch(jobs, ["wait"], {"seconds": 600})["id"]
    until(jobs, job_id, queued)
    cluster.run("98765")
    until(jobs, job_id, printing(jobs, job_id))

    _, sent, _ = jobs.stop(job_id, by=None)
    done = until(jobs, job_id, final)

    assert sent is True
    assert shown(done) == (
        "stopped",
        "stopped on request; exit status 143; Slurm: CANCELLED",
    )
    assert cluster.calls("scancel") == ["scancel 98765"]


def test_a_submission_not_confirmed_fails_and_its_late_run_runs_nothing(
    store, tools, cluster, images
):
    cluster.mode("sbatch", "silent")
    jobs = Jobs(store, tools, kinds={"slurm": at_slurm(store, 2.0)}, every=None)

    summary = launch(jobs, ["resize"], {"folder": str(images)})
    folder = store.jobs / summary["id"]
    node = cluster.run("98765")
    node.wait(timeout=DEADLINE)

    assert shown(summary) == ("failed", "start not confirmed")
    assert summary["scheduler_id"] is None
    assert (folder / "job.stop").exists()
    status = parse((folder / "job.status").read_text("utf-8"), 1)
    assert status.started is None
    assert status.end.reason == "stopped before it started"
    assert cluster.word("98765") == "FAILED"
    assert not (folder / "resized").exists()


def test_a_job_refused_for_its_partition_runs_once_restarted_with_one_there(
    jobs, store, cluster, images
):
    (cluster.state / "partitions").write_text("gpu\n", encoding="utf-8")
    refused = launch(
        jobs,
        ["resize"],
        {"folder": str(images)},
        location_changes={"partition": "gpux"},
    )
    job_id = refused["id"]

    summary, existing, _ = jobs.restart(
        job_id,
        Restart.model_validate(
            {
                "overwrite": True,
                "key": "k2",
                "version": "1.2",
                "location_changes": {"partition": "gpu"},
            }
        ),
        by=None,
    )
    cluster.run("98765")
    done = until(jobs, job_id, final)

    assert shown(refused) == (
        "failed",
        "sbatch: error: invalid partition specified: gpux",
    )
    assert (existing, summary["run"], summary["scheduler_id"]) == (False, 2, "98765")
    assert shown(done) == ("done", "exit status 0; Slurm: COMPLETED")
    record = json.loads((store.jobs / job_id / "job.json").read_text("utf-8"))
    assert record["location"]["partition"] == "gpu"
    assert "#SBATCH --partition=gpu\n" in (store.jobs / job_id / "job.sh").read_text(
        "utf-8"
    )
    assert len(cluster.calls("sbatch")) == 2


def test_a_job_that_ended_is_submitted_again_as_its_next_run(
    jobs, store, cluster, images
):
    job_id = launch(jobs, ["resize"], {"folder": str(images)})["id"]
    folder = store.jobs / job_id
    until(jobs, job_id, queued)
    cluster.run("98765")
    until(jobs, job_id, final)

    summary, _, _ = jobs.restart(
        job_id,
        Restart.model_validate(
            {
                "overwrite": True,
                "key": "k2",
                "version": "1.2",
                "location_changes": {"time_minutes": 5},
            }
        ),
        by=None,
    )
    pending = until(jobs, job_id, queued)
    cluster.run("98766")
    done = until(jobs, job_id, final)

    assert (summary["run"], summary["scheduler_id"]) == (2, "98766")
    assert shown(pending) == ("queued", "Slurm job 98766: PENDING")
    assert shown(done) == ("done", "exit status 0; Slurm: COMPLETED")
    text = (folder / "job.sh").read_text("utf-8")
    assert "#SBATCH --time=5\n" in text
    assert "printf 'started 2 %s %s %s %s\\n'" in text
    status = parse((folder / "job.status").read_text("utf-8"), 2)
    assert (status.started.scheduler_id, status.end.status) == ("98766", 0)
    assert cluster.calls("sacct")[-1] == "sacct -X -n --parsable2 -j 98766 -o State"


def test_a_queue_that_does_not_answer_keeps_the_job_until_its_end_line(
    jobs, cluster, images
):
    job_id = launch(jobs, ["resize"], {"folder": str(images)})["id"]
    until(jobs, job_id, queued)

    cluster.mode("squeue", "down")
    silent = until(jobs, job_id, lambda summary: "answered" in summary["message"])
    cluster.run("98765")
    done = until(jobs, job_id, final)

    assert silent["state"] == "queued"
    assert re.fullmatch(
        r"Slurm job 98765: PENDING; Slurm has not answered since \d\d:\d\d",
        silent["message"],
    )
    assert shown(done) == ("done", "exit status 0; Slurm: COMPLETED")


BATCH = PbsSettings.model_validate(
    {
        "kind": "pbs",
        "partition": "gpuq",
        "cpus": 8,
        "gpus": 1,
        "mem": "32gb",
        "time_minutes": 120,
        "extra": ["-A lab"],
    }
)
"""The example PBS location."""


def at_pbs(job_id="20261117-140509-3fa2", **fields):
    """A job's record at the example PBS location, PBS's 1234.pbs01."""
    location = {"name": "batch", **BATCH.model_dump(mode="json")}
    return record(job_id, location=location, **{"scheduler_id": "1234.pbs01", **fields})


def test_pbs_directives_come_in_their_order_each_where_it_is_set():
    full = BATCH.model_copy(update={"extra": ["-A lab", "-m n"]})

    assert pbs_directives(full) == [
        "#PBS -q gpuq",
        "#PBS -l select=1:ncpus=8:ngpus=1:mem=32gb",
        "#PBS -l walltime=02:00:00",
        "#PBS -A lab",
        "#PBS -m n",
    ]
    assert pbs_directives(PbsSettings(kind="pbs")) == []
    assert pbs_directives(PbsSettings(kind="pbs", gpus=0)) == []
    assert pbs_directives(PbsSettings(kind="pbs", gpus=2)) == [
        "#PBS -l select=1:ngpus=2"
    ]
    assert pbs_directives(PbsSettings(kind="pbs", mem="4gb", time_minutes=5)) == [
        "#PBS -l select=1:mem=4gb",
        "#PBS -l walltime=00:05:00",
    ]


@pytest.mark.parametrize(
    ("minutes", "walltime"),
    [(1, "00:01:00"), (90, "01:30:00"), (125, "02:05:00"), (6000, "100:00:00")],
)
def test_pbs_s_time_limit_is_hours_minutes_and_seconds(minutes, walltime):
    settings = PbsSettings(kind="pbs", time_minutes=minutes)

    assert pbs_directives(settings) == [f"#PBS -l walltime={walltime}"]


def test_a_pbs_job_is_named_j_and_its_id_without_its_year_and_dashes():
    name = pbs_name("20261117-140509-3fa2")

    assert name == "j11171405093fa2"
    assert re.fullmatch(r"[A-Za-z][A-Za-z0-9]{0,14}", name)


def test_pbs_s_script_is_written_line_by_line():
    tool = Tool("imgtool", "imgtool", "/home/ana/venv/bin/imgtool", "1.2", None)
    folder = JOBS / "20261117-140509-3fa2"
    parts = Pbs(JOBS).parts(at_pbs(), BATCH, tool, ["/data/lab"])

    text = script(folder, 1, parts, unset=["IMGTOOL_WIDTH"], expected="imgtool 1.2")

    now = '"$("$job_date" -u +%Y-%m-%dT%H:%M:%SZ)"'
    lines = text.splitlines()
    assert lines[:9] == [
        "#!/bin/sh",
        "#PBS -q gpuq",
        "#PBS -l select=1:ncpus=8:ngpus=1:mem=32gb",
        "#PBS -l walltime=02:00:00",
        "#PBS -A lab",
        f"cd {folder} || exit 97",
        '[ "$(cat job.run 2>/dev/null)" = 1 ] || exit 98',
        "exec </dev/null >>job.log 2>&1",
        "job_date=$(command -v date)",
    ]
    assert lines[13] == (
        f'printf \'started 1 %s %s %s %s\\n\' {now} "$(uname -n)" "$$" '
        '"$PBS_JOBID" >>job.status'
    )
    slurm = Slurm(JOBS).parts(record(), GPU, tool, ["/data/lab"])
    same = script(folder, 1, slurm, unset=["IMGTOOL_WIDTH"], expected="imgtool 1.2")
    assert lines[14:] == same.splitlines()[16:]


PBS_STARTS = [
    pytest.param(answering(stdout="1234.pbs01\n"), Accepted("1234.pbs01"), id="an id"),
    pytest.param(
        answering(stdout="\n  1234.pbs01  \nmore\n"),
        Accepted("1234.pbs01"),
        id="the first line that holds one",
    ),
    pytest.param(
        answering(stdout=" \n"), Refused("qsub answered no job id"), id="none"
    ),
    pytest.param(
        answering(1, stderr="qsub: Unknown queue\n\n"),
        Refused("qsub: Unknown queue"),
        id="refused, the last line",
    ),
    pytest.param(
        answering(2, stderr=""),
        Refused("qsub ended with status 2"),
        id="refused without a word",
    ),
    pytest.param(
        raising(OSError(errno.ENOENT, os.strerror(errno.ENOENT))),
        Refused("qsub cannot be run: No such file or directory"),
        id="cannot run",
    ),
    pytest.param(
        raising(subprocess.TimeoutExpired(["qsub"], 30)),
        Unconfirmed(),
        id="no answer in time",
    ),
]


@pytest.mark.parametrize(("runner", "outcome"), PBS_STARTS)
def test_a_start_is_what_qsub_answers(runner, outcome):
    folder = JOBS / "20261117-140509-3fa2"

    assert Pbs(JOBS, runner=runner).start(folder, at_pbs()) == outcome


COMMENT = "Job run at Tue Nov 17 at 14:07 on (node12:ncpus=8) and finished"
"""PBS's comment on a job that ran."""

QSTAT = f"""Job Id: 1234.pbs01
    Job_Name = j11171405093fa2
    job_state = Q
    queue = workq

Job Id: 1235.pbs01
    job_state = R
    comment = Job run at Tue Nov 17 at 14:07 on (node12:ncpus=8)
    Variable_List = PBS_O_HOME=/home/ana,PBS_O_LANG=en_US.UTF-8,
	PBS_O_LOGNAME=ana,job_state=F
Job Id: 1236.pbs01
    job_state = F
    Exit_status = 0
    comment = {COMMENT}

Job Id: 1237.pbs01
    job_state = F
    Exit_status = 3
    comment = {COMMENT}
Job Id: 1238.pbs01
    job_state = X
    Exit_status = 271
Job Id: 1239.pbs01
    job_state = F
    comment = {COMMENT}
Job Id: 1240.pbs01
    Job_Name = j11171405093fa2
Job Id: 1241.pbs01
    job_state = F
    Exit_status = 1
    comment =
"""
"""``qstat -x -f``'s blocks: queued, running, finished in each way, and one without
its state."""


def asking(*scheduler_ids):
    """Records at PBS, one per id (None for a job without one), ids a, b, c ..."""
    return [
        at_pbs(chr(ord("a") + number), scheduler_id=scheduler_id)
        for number, scheduler_id in enumerate(scheduler_ids)
    ]


def test_qstat_is_asked_about_every_job_by_its_id_and_read_in_blocks():
    runner = answering(
        153,
        stdout=QSTAT,
        stderr="qstat: Unknown Job Id 1242.pbs01\nqstat: Unknown Job Id 1299.pbs01\n",
    )
    asked = asking(*(f"{number}.pbs01" for number in range(1234, 1244)), None)
    made = Pbs(JOBS, runner=runner)

    answer = made.observe(asked)

    assert answer == {
        "pbs": {
            "a": Listed(None, None, "Q"),
            "b": Listed(None, None, "R"),
            "c": Gone("Exit_status 0"),
            "d": Gone(f"Exit_status 3 ({COMMENT})"),
            "e": Gone("Exit_status 271"),
            "f": Gone(None),
            "i": Gone(None),
            "k": Gone(None),
            "h": Gone("Exit_status 1"),
        }
    }
    assert runner.seen == [
        ["qstat", "-x", "-f", *(f"{number}.pbs01" for number in range(1234, 1244))]
    ]
    words = [made.word(job) for job in asked[:10]]
    assert words == [
        None,
        None,
        "Exit_status 0",
        f"Exit_status 3 ({COMMENT})",
        "Exit_status 271",
        None,
        None,
        "Exit_status 1",
        None,
        None,
    ]
    assert {"F", "X"} == LEFT


FOLDED = (
    "Job Id: 1237.pbs01\n"
    "    job_state = F\n"
    "    comment = Job run at Tue Nov 17 at 14:07 on (node12:ncpus=8:ngpus=1:mem=33\n"
    "\t554432kb) and finished\n"
    "    Exit_status = 3\n"
    "    Variable_List = PBS_O_HOME=/home/ana,PBS_O_LANG=en_US.UTF-8,\n"
    "\tPBS_O_LOGNAME=ana,\n"
    "\tExit_status=0\n"
)
"""A block whose comment and variables ``qstat -f`` folded onto tab-led lines."""


def test_a_value_qstat_folded_onto_tab_led_lines_is_read_whole():
    made = Pbs(JOBS, runner=answering(stdout=FOLDED))

    answer = made.observe(asking("1237.pbs01"))

    ran = "Job run at Tue Nov 17 at 14:07 on (node12:ncpus=8:ngpus=1:mem=33554432kb)"
    assert answer == {"pbs": {"a": Gone(f"Exit_status 3 ({ran} and finished)")}}


def test_the_first_line_of_a_key_in_a_block_counts():
    printed = (
        "Job Id: 1235.pbs01\n"
        "    job_state = R\n"
        "    job_state = F\n"
        "    Exit_status = 0\n"
    )
    made = Pbs(JOBS, runner=answering(stdout=printed))

    assert made.observe(asking("1235.pbs01")) == {"pbs": {"a": Listed(None, None, "R")}}


def test_one_id_that_qstat_does_not_know_is_gone():
    runner = answering(153, stderr="qstat: Unknown Job Id 1234.pbs01\n")

    assert Pbs(JOBS, runner=runner).observe(asking("1234.pbs01")) == {
        "pbs": {"a": Gone(None)}
    }


def test_without_an_id_to_ask_about_nothing_is_run():
    runner = answering()

    answer = Pbs(JOBS, runner=runner).observe(asking(None, None))

    assert answer == {"pbs": {"a": Gone(None), "b": Gone(None)}}
    assert Pbs(JOBS, runner=runner).observe([]) == {"pbs": {}}
    assert runner.seen == []


def test_an_answer_that_says_nothing_of_a_job_is_no_answer_for_it():
    runner = answering(stdout="Job Id: 1235.pbs01\n    job_state = R\n")

    answer = Pbs(JOBS, runner=runner).observe(asking("1234.pbs01", "1235.pbs01"))

    assert answer == {"pbs": {"b": Listed(None, None, "R")}}


@pytest.mark.parametrize(
    "runner",
    [
        pytest.param(
            answering(
                1,
                stderr=(
                    "Connection refused\n"
                    "qstat: cannot connect to server pbs01 (errno=111)\n"
                ),
            ),
            id="no server",
        ),
        pytest.param(
            raising(OSError(errno.ENOENT, os.strerror(errno.ENOENT))), id="cannot run"
        ),
        pytest.param(
            raising(subprocess.TimeoutExpired(["qstat"], 30)), id="no answer in time"
        ),
    ],
)
def test_a_qstat_that_does_not_answer_is_no_answer(runner):
    assert Pbs(JOBS, runner=runner).observe(asking("1234.pbs01", None)) == {"pbs": None}


def test_the_word_is_the_one_the_last_answer_that_held_the_job_gave():
    finished = (
        "Job Id: 1234.pbs01\n    job_state = F\n    Exit_status = 3\n"
        f"    comment = {COMMENT}\n"
    )
    made = Pbs(JOBS)
    job = at_pbs()

    made.runner = answering(stdout=finished)
    made.observe([job])
    first = made.word(job)
    made.runner = answering(stdout="")
    made.observe([job])
    kept = made.word(job)
    made.runner = answering(1, stderr="Connection refused\n")
    made.observe([job])
    silent = made.word(job)
    made.runner = answering(153, stderr="qstat: Unknown Job Id 1234.pbs01\n")
    made.observe([job])
    expired = made.word(job)
    made.observe([])
    forgotten = made.word(job)

    assert first == kept == silent == expired == f"Exit_status 3 ({COMMENT})"
    assert forgotten is None
    assert made.word(at_pbs(scheduler_id="1299.pbs01")) is None


@pytest.mark.parametrize(
    ("runner", "taken"),
    [
        pytest.param(answering(), True, id="taken"),
        pytest.param(
            answering(153, stderr="qdel: Unknown Job Id 1234.pbs01\n"),
            False,
            id="refused",
        ),
        pytest.param(
            raising(OSError(errno.ENOENT, os.strerror(errno.ENOENT))),
            False,
            id="cannot run",
        ),
        pytest.param(
            raising(subprocess.TimeoutExpired(["qdel"], 30)),
            False,
            id="no answer in time",
        ),
    ],
)
def test_a_stop_is_qdel_and_taken_where_it_ends_with_status_0(runner, taken):
    listed = Listed(None, None, "R")

    assert Pbs(JOBS, runner=runner).signal(at_pbs(), listed, "TERM") is taken


def test_pbs_sends_its_own_kill_and_reaps_nothing_here():
    runner = answering()
    made = Pbs(JOBS, runner=runner)

    killed = made.signal(at_pbs(), Listed(None, None, "E"), "KILL")
    made.reap()

    assert killed is True
    assert runner.seen == []
    assert (made.interval, made.wait) == (15.0, 120.0)


@pytest.mark.parametrize(
    ("settings", "outcome"),
    [
        pytest.param(BATCH, Accepted("1234.pbs01"), id="held"),
        pytest.param(
            BATCH.model_copy(update={"partition": "gpux"}),
            Refused("qsub: Unknown queue"),
            id="a queue it does not have",
        ),
        pytest.param(
            BATCH.model_copy(update={"extra": ["-Z 1"]}),
            Refused("qsub: unrecognized option '-Z 1'"),
            id="a directive it does not know",
        ),
    ],
)
def test_the_stand_in_s_qsub_takes_the_script_or_refuses_it(
    pbs, tmp_path, settings, outcome
):
    (pbs.state / "queues").write_text("gpuq\nworkq\n", encoding="utf-8")
    folder = tmp_path / "jobs" / "20261117-140509-3fa2"
    job = held_script(folder, settings)

    started = Pbs(folder.parent, runner=standins).start(folder, job)

    assert started == outcome
    if isinstance(outcome, Accepted):
        assert pbs.word("1234.pbs01") == "Q"
        assert pbs.read("1234.pbs01", "name") == "j11171405093fa2"
        assert pbs.read("1234.pbs01", "output") == "/dev/null"
        copy = pbs.state / "pbs" / "1234.pbs01" / "script"
        assert copy.read_text("utf-8") == (folder / "job.sh").read_text("utf-8")


def test_the_stand_in_s_qstat_answers_a_block_per_job_it_knows(pbs, tmp_path):
    jobs = tmp_path / "jobs"
    made = Pbs(jobs, runner=standins)
    for job_id in ("20261117-140509-3fa2", "20261117-140510-3fa3"):
        made.start(jobs / job_id, held_script(jobs / job_id, BATCH))

    answer = made.observe(asking("1234.pbs01", "1299.pbs01", "1235.pbs01"))

    assert answer == {
        "pbs": {
            "a": Listed(None, None, "Q"),
            "b": Gone(None),
            "c": Listed(None, None, "Q"),
        }
    }


def test_the_stand_in_s_qstat_folds_a_long_value_as_qstat_does(pbs, tmp_path):
    folder = tmp_path / "jobs" / "20261117-140509-3fa2"
    job = held_script(folder, BATCH)
    Pbs(folder.parent, runner=standins).start(folder, job)
    path = "PBS_O_PATH=" + "/usr/bin:" * 10 + "/bin"
    variables = f"PBS_O_HOME=/home/ana,PBS_O_LANG=en_US.UTF-8,PBS_O_LOGNAME=ana,{path}"
    (pbs.state / "pbs" / "1234.pbs01" / "comment").write_text(f"{variables}\n", "utf-8")

    printed = standins(["qstat", "-x", "-f", "1234.pbs01"]).stdout

    assert printed.splitlines()[1:] == [
        "    Job_Name = j11171405093fa2",
        "    job_state = Q",
        "    queue = gpuq",
        "    comment = PBS_O_HOME=/home/ana,PBS_O_LANG=en_US.UTF-8,PBS_O_LOGNAME=ana,",
        f"\t{path[:70]}",
        f"\t{path[70:]}",
        "",
    ]


@pytest.fixture
def pbs_jobs(store, tools, pbs):
    return Jobs(store, tools, kinds={"pbs": at_pbs_kind(store)}, every=None)


def at_pbs_kind(store, timeout=DEADLINE):
    """PBS through the stand-ins, asked at every pass, a job gone concluded."""
    return Pbs(
        store.jobs,
        runner=lambda argv: run_tool(argv, timeout=timeout),
        interval=0,
        wait=0,
    )


def to_pbs(jobs, words, given, *, key="k1", **fields):
    return launch(jobs, words, given, key=key, **{"location": "batch", **fields})


def test_a_pbs_job_waits_in_the_queue_runs_and_ends_with_its_exit_status(
    pbs_jobs, store, pbs, images
):
    jobs = pbs_jobs
    job_id = to_pbs(jobs, ["resize"], {"folder": str(images), "width": 1024})["id"]
    folder = store.jobs / job_id

    queued_at = until(jobs, job_id, queued)
    pbs.run("1234.pbs01")
    running = until(jobs, job_id, lambda summary: summary["state"] == "running")
    done = until(jobs, job_id, final)

    assert shown(queued_at) == ("queued", "PBS job 1234.pbs01: Q")
    assert queued_at["scheduler_id"] == "1234.pbs01"
    assert running["message"].startswith(f"on {HOST} since ")
    assert shown(done) == ("done", "exit status 0; PBS: Exit_status 0")
    status = parse((folder / "job.status").read_text("utf-8"), 1)
    assert (status.started.host, status.started.scheduler_id) == (HOST, "1234.pbs01")
    assert json.loads((folder / "job.result.json").read_text("utf-8")) == {"images": 2}
    assert (folder / "job.log").read_text("utf-8") == (
        "a.png: 1024 px wide\nb.png: 1024 px wide\n"
    )
    text = (folder / "job.sh").read_text("utf-8")
    assert text.startswith("#!/bin/sh\n#PBS -q workq\n#PBS -l select=1:ncpus=2\ncd ")
    assert pbs.calls("qsub") == [
        (
            f"qsub -V -S /bin/sh -N {pbs_name(job_id)} -o /dev/null -j oe -r n "
            f"{folder}/job.sh"
        )
    ]
    assert set(pbs.calls("qstat")) == {"qstat -x -f 1234.pbs01"}
    assert json.loads((folder / "job.json").read_text("utf-8"))["state"] == {
        "name": "done",
        "message": "exit status 0; PBS: Exit_status 0",
        "at": done["ended"],
    }


def test_a_pbs_job_that_fails_is_failed_with_its_status_and_pbs_s_comment(
    pbs_jobs, store, pbs
):
    asked = {"cpus": 8, "gpus": 1, "mem": "32gb"}
    job_id = to_pbs(pbs_jobs, ["fail"], {}, location_changes=asked)["id"]
    until(pbs_jobs, job_id, queued)

    pbs.run("1234.pbs01")
    done = until(pbs_jobs, job_id, final)
    printed = standins(["qstat", "-x", "-f", "1234.pbs01"]).stdout

    comment = pbs.read("1234.pbs01", "comment")
    assert comment.endswith(":ncpus=8:ngpus=1:mem=32gb) and finished")
    assert "\n\t" in printed.split("comment = ", 1)[1]
    assert shown(done) == ("failed", f"exit status 1; PBS: Exit_status 1 ({comment})")
    log = (store.jobs / job_id / "job.log").read_text("utf-8")
    assert "RuntimeError: the disk is full" in log


def test_a_variable_a_setup_line_exports_at_pbs_is_seen_by_the_tool(
    pbs_jobs, store, pbs, images, monkeypatch
):
    monkeypatch.delenv("IMGTOOL_TOKEN", raising=False)
    changes = {"setup": TOKEN_SETUP}
    given = {"folder": str(images)}
    job_id = to_pbs(pbs_jobs, ["upload"], given, location_changes=changes)["id"]
    until(pbs_jobs, job_id, queued)

    pbs.run("1234.pbs01")
    done = until(pbs_jobs, job_id, final)

    assert shown(done) == ("done", "exit status 0; PBS: Exit_status 0")
    log = (store.jobs / job_id / "job.log").read_text("utf-8")
    assert log == "a.png: uploaded\nb.png: uploaded\n"


def test_without_pbs_s_job_history_the_end_line_alone_tells(pbs_jobs, pbs, images):
    pbs.mode("qstat", "nohistory")
    job_id = to_pbs(pbs_jobs, ["resize"], {"folder": str(images)})["id"]
    until(pbs_jobs, job_id, queued)

    pbs.run("1234.pbs01").wait(timeout=DEADLINE)
    done = until(pbs_jobs, job_id, final)

    assert shown(done) == ("done", "exit status 0")


def test_a_pbs_job_whose_node_failed_ended_without_a_status(pbs_jobs, pbs):
    job_id = to_pbs(pbs_jobs, ["wait"], {"seconds": 600})["id"]
    until(pbs_jobs, job_id, queued)
    pbs.run("1234.pbs01")
    until(pbs_jobs, job_id, printing(pbs_jobs, job_id))

    pbs.group("1234.pbs01", signal.SIGKILL)
    pbs.nodes[-1].wait(timeout=DEADLINE)
    held = pbs.state / "pbs" / "1234.pbs01"
    (held / "exit").write_text("265\n", encoding="utf-8")
    (held / "state").write_text("F\n", encoding="utf-8")
    done = until(pbs_jobs, job_id, final)

    comment = pbs.read("1234.pbs01", "comment")
    assert shown(done) == (
        "failed",
        f"ended without a status; PBS: Exit_status 265 ({comment})",
    )


def test_a_pbs_job_stopped_in_the_queue_is_deleted_before_it_started(
    pbs_jobs, store, pbs
):
    job_id = to_pbs(pbs_jobs, ["wait"], {"seconds": 600})["id"]
    until(pbs_jobs, job_id, queued)

    summary, sent, _ = pbs_jobs.stop(job_id, by=None)
    done = until(pbs_jobs, job_id, final)

    assert (sent, summary["stop_asked"]) == (True, True)
    assert shown(done) == ("stopped", "stopped before it started")
    assert pbs.calls("qdel") == ["qdel 1234.pbs01"]
    assert pbs.word("1234.pbs01") == "F"
    assert not (store.jobs / job_id / "job.status").exists()


def test_a_running_pbs_job_is_stopped_with_qdel(pbs_jobs, pbs):
    job_id = to_pbs(pbs_jobs, ["wait"], {"seconds": 600})["id"]
    until(pbs_jobs, job_id, queued)
    pbs.run("1234.pbs01")
    until(pbs_jobs, job_id, printing(pbs_jobs, job_id))

    _, sent, _ = pbs_jobs.stop(job_id, by=None)
    done = until(pbs_jobs, job_id, final)

    comment = pbs.read("1234.pbs01", "comment")
    assert sent is True
    assert shown(done) == (
        "stopped",
        f"stopped on request; exit status 143; PBS: Exit_status 271 ({comment})",
    )
    assert pbs.calls("qdel") == ["qdel 1234.pbs01"]


def test_a_pbs_stop_while_qstat_is_silent_fences_the_run(pbs_jobs, store, pbs):
    job_id = to_pbs(pbs_jobs, ["wait"], {"seconds": 600})["id"]
    until(pbs_jobs, job_id, queued)
    pbs.mode("qstat", "down")
    silent = until(pbs_jobs, job_id, lambda summary: "answered" in summary["message"])

    _, sent, _ = pbs_jobs.stop(job_id, by=None)
    pbs.run("1234.pbs01").wait(timeout=DEADLINE)
    pbs.mode("qstat", "up")
    done = until(pbs_jobs, job_id, final)

    assert re.fullmatch(
        r"PBS job 1234\.pbs01: Q; PBS has not answered since \d\d:\d\d",
        silent["message"],
    )
    assert sent is False
    comment = pbs.read("1234.pbs01", "comment")
    assert shown(done) == (
        "stopped",
        f"stopped before it started; PBS: Exit_status 99 ({comment})",
    )
    assert pbs.calls("qdel") == []
    assert not (store.jobs / job_id / "job.log").read_text("utf-8")


def test_a_pbs_job_whose_end_line_comes_while_qstat_is_silent_ends_by_it(
    pbs_jobs, pbs, images
):
    job_id = to_pbs(pbs_jobs, ["resize"], {"folder": str(images)})["id"]
    until(pbs_jobs, job_id, queued)
    pbs.mode("qstat", "down")
    until(pbs_jobs, job_id, lambda summary: "answered" in summary["message"])

    pbs.run("1234.pbs01").wait(timeout=DEADLINE)
    done = until(pbs_jobs, job_id, final)

    assert shown(done) == ("done", "exit status 0")


def test_a_pbs_submission_not_confirmed_fails_and_its_late_run_runs_nothing(
    store, tools, pbs, images
):
    pbs.mode("qsub", "silent")
    jobs = Jobs(store, tools, kinds={"pbs": at_pbs_kind(store, 2.0)}, every=None)

    summary = to_pbs(jobs, ["resize"], {"folder": str(images)})
    folder = store.jobs / summary["id"]
    pbs.run("1234.pbs01").wait(timeout=DEADLINE)

    assert shown(summary) == ("failed", "start not confirmed")
    assert summary["scheduler_id"] is None
    assert (folder / "job.stop").exists()
    status = parse((folder / "job.status").read_text("utf-8"), 1)
    assert status.started is None
    assert status.end.reason == "stopped before it started"
    assert (pbs.word("1234.pbs01"), pbs.read("1234.pbs01", "exit")) == ("F", "99")
    assert not (folder / "resized").exists()


def test_a_pbs_job_read_at_the_start_without_an_id_failed_during_its_launch(
    store, tools, pbs, job
):
    location = {"name": "batch", "kind": "pbs", "partition": "workq"}
    folder = job(store.jobs, "20261117-140509-3fa2", location=location)
    for field in ("scheduler_id", "state"):
        recorded = json.loads((folder / "job.json").read_text("utf-8"))
        (folder / "job.json").write_text(json.dumps({**recorded, field: None}), "utf-8")
    jobs = Jobs(store, tools, kinds={"pbs": at_pbs_kind(store)}, every=None)

    jobs.follow()

    summary = jobs.job("20261117-140509-3fa2")["job"]
    assert shown(summary) == ("failed", UNSTARTED)
    assert (folder / "job.stop").exists()
    assert pbs.calls("qstat") == []


def test_a_pbs_job_refused_for_its_queue_runs_once_restarted_with_one_there(
    pbs_jobs, store, pbs, images
):
    (pbs.state / "queues").write_text("workq\n", encoding="utf-8")
    refused = to_pbs(
        pbs_jobs,
        ["resize"],
        {"folder": str(images)},
        location_changes={"partition": "gpuq"},
    )
    job_id = refused["id"]

    summary, existing, _ = pbs_jobs.restart(
        job_id,
        Restart.model_validate(
            {
                "overwrite": True,
                "key": "k2",
                "version": "1.2",
                "location_changes": {"partition": "workq"},
            }
        ),
        by=None,
    )
    pbs.run("1234.pbs01")
    done = until(pbs_jobs, job_id, final)

    assert shown(refused) == ("failed", "qsub: Unknown queue")
    assert (existing, summary["run"], summary["scheduler_id"]) == (
        False,
        2,
        "1234.pbs01",
    )
    assert shown(done) == ("done", "exit status 0; PBS: Exit_status 0")
    record = json.loads((store.jobs / job_id / "job.json").read_text("utf-8"))
    assert record["location"]["partition"] == "workq"
    assert len(pbs.calls("qsub")) == 2


def test_a_pbs_job_that_ended_is_submitted_again_as_its_next_run(
    pbs_jobs, store, pbs, images
):
    job_id = to_pbs(pbs_jobs, ["resize"], {"folder": str(images)})["id"]
    folder = store.jobs / job_id
    until(pbs_jobs, job_id, queued)
    pbs.run("1234.pbs01")
    until(pbs_jobs, job_id, final)

    summary, _, _ = pbs_jobs.restart(
        job_id,
        Restart.model_validate(
            {
                "overwrite": True,
                "key": "k2",
                "version": "1.2",
                "location_changes": {"time_minutes": 5},
            }
        ),
        by=None,
    )
    queued_at = until(pbs_jobs, job_id, queued)
    pbs.run("1235.pbs01")
    done = until(pbs_jobs, job_id, final)

    assert (summary["run"], summary["scheduler_id"]) == (2, "1235.pbs01")
    assert shown(queued_at) == ("queued", "PBS job 1235.pbs01: Q")
    assert shown(done) == ("done", "exit status 0; PBS: Exit_status 0")
    text = (folder / "job.sh").read_text("utf-8")
    assert "#PBS -l walltime=00:05:00\n" in text
    assert "printf 'started 2 %s %s %s %s\\n'" in text
    status = parse((folder / "job.status").read_text("utf-8"), 2)
    assert (status.started.scheduler_id, status.end.status) == ("1235.pbs01", 0)
    assert pbs.calls("qstat")[-1] == "qstat -x -f 1235.pbs01"


def test_slurm_start_scans_past_site_notices_and_rejects_bad_cluster_names():
    folder = JOBS / "20261117-140509-3fa2"
    notice = answering(stdout="Notice: cluster maintenance Friday\n98765\n")
    assert Slurm(JOBS, runner=notice).start(folder, record()) == Accepted("98765")

    other = answering(stdout="Notice: redirecting\n98765;clusterA\n")
    assert Slurm(JOBS, runner=other).start(folder, record()) == Refused(
        f"{CLUSTER_A}, so it was cancelled there"
    )
    assert other.seen[1:] == [["scancel", "-M", "clusterA", "98765"]]

    for bad in ("98765;-bad\n", "98765;a b\n", "98765;\x1b\n", "98765;\n"):
        runner = answering(stdout=bad)
        assert Slurm(JOBS, runner=runner).start(folder, record()) == Refused(
            "sbatch answered no job id"
        )
        assert len(runner.seen) == 1


def test_pbs_start_scans_past_banners_and_rejects_malformed_ids():
    folder = JOBS / "20261117-140509-3fa2"
    for stdout, expected in [
        ("Notice: queue limits updated\n1234.pbs01\n", Accepted("1234.pbs01")),
        ("1234\n", Accepted("1234")),
        ("1234.pbs01.cluster.edu\n", Accepted("1234.pbs01.cluster.edu")),
    ]:
        assert (
            Pbs(JOBS, runner=answering(stdout=stdout)).start(folder, at_pbs())
            == expected
        )

    for bad in (
        "-f\n",
        "--help\n",
        "Welcome to PBS!\n",
        "1234.pbs01 extra\n",
        "1234.-bad\n",
        "1234.pbs\x1b\n",
    ):
        assert Pbs(JOBS, runner=answering(stdout=bad)).start(
            folder, at_pbs()
        ) == Refused("qsub answered no job id")


def test_pbs_preserves_captured_word_when_finished_job_expires_from_history():
    finished = (
        "Job Id: 1234.pbs01\n    job_state = F\n    Exit_status = 3\n"
        f"    comment = {COMMENT}\n"
    )
    made = Pbs(JOBS)
    job = at_pbs()

    made.runner = answering(stdout=finished)
    made.observe([job])
    made.runner = answering(153, stderr="qstat: Unknown Job Id 1234.pbs01\n")
    expired = made.observe([job])

    assert expired == {"pbs": {job.id: Gone(f"Exit_status 3 ({COMMENT})")}}
    assert made.word(job) == f"Exit_status 3 ({COMMENT})"
    made.runner = answering(stdout="Job Id: 1235.pbs01\n    job_state = R\n")
    made.observe([at_pbs("other", scheduler_id="1235.pbs01")])
    assert made.word(job) is None
