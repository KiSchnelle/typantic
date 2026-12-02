"""Every literal command line of every run location, in one table."""

import os
import subprocess
from pathlib import Path

import imgtool
import pytest
from conftest import RECORD

from typantic import _names
from typantic.description import describe
from typantic.entry import RESULT
from typantic.server import locations
from typantic.server.locations import Container, Here, Ssh
from typantic.server.schedulers import Pbs, Slurm
from typantic.server.states import Listed
from typantic.server.store import Container as ContainerSettings
from typantic.server.store import Record
from typantic.server.store import Ssh as SshSettings
from typantic.server.tools import Tool

JOBS = Path(f"/home/ana/.{_names.PACKAGE}/jobs")
JOB = "20261117-160233-b81d"
PERCENT = Path(f"/home/ana/my store/50%j/.{_names.PACKAGE}/jobs")
"""A store's folder of jobs whose path holds a space and a pattern of Slurm's."""
LOCAL = Record.model_validate(
    {
        **RECORD,
        "id": JOB,
        "location": {"name": "here", "kind": "local"},
        "scheduler_id": None,
        "state": None,
    }
)
BATCH = Record.model_validate({**RECORD, "state": None})
"""The example job at Slurm, ``20261117-140509-3fa2``, Slurm's 98765."""
FAR = LOCAL.model_copy(
    update={"location": {"name": "far", "kind": "ssh", "host": "gpu1"}}
)
"""The example job ``20261117-160233-b81d``, at the ssh host ``gpu1``."""
GPU1 = SshSettings(kind="ssh", host="gpu1")


def here_start(monkeypatch):
    seen = []

    class Popen:
        def __init__(self, argv, **keywords):
            seen.append(argv)

    monkeypatch.setattr(subprocess, "Popen", Popen)
    Here(JOBS).start(JOBS / JOB, LOCAL)
    return seen


def here_observe(monkeypatch):
    seen = []

    def runner(argv):
        seen.append(argv)
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(os, "getuid", lambda: 1001)
    Here(JOBS, runner=runner).observe([LOCAL])
    return seen


def slurm(monkeypatch, answer):
    """Slurm for the person of user id 1001, its commands recorded and answered."""
    seen = []

    def runner(argv):
        seen.append(argv)
        return subprocess.CompletedProcess(argv, 0, answer, "")

    monkeypatch.setattr(os, "getuid", lambda: 1001)
    return Slurm(JOBS, runner=runner), seen


def slurm_start(monkeypatch, jobs=JOBS, answer="98765\n"):
    made, seen = slurm(monkeypatch, answer)
    made.start(jobs / BATCH.id, BATCH)
    return seen


def slurm_start_in_a_store_with_a_space_and_a_percent_sign(monkeypatch):
    return slurm_start(monkeypatch, PERCENT)


def slurm_start_at_another_cluster(monkeypatch):
    return slurm_start(monkeypatch, answer="98765;clusterA\n")


def slurm_observe(monkeypatch):
    made, seen = slurm(monkeypatch, "98765 PENDING\n")
    made.observe([BATCH])
    return seen


def slurm_word(monkeypatch):
    made, seen = slurm(monkeypatch, "COMPLETED\n")
    made.word(BATCH)
    return seen


def slurm_stop(monkeypatch):
    made, seen = slurm(monkeypatch, "")
    made.signal(BATCH, Listed(None, None, "RUNNING"), "TERM")
    made.signal(BATCH, Listed(None, None, "COMPLETING"), "KILL")
    return seen


QUEUED = BATCH.model_copy(
    update={
        "location": {"name": "batch", "kind": "pbs", "partition": "workq"},
        "scheduler_id": "1234.pbs01",
    }
)
"""The example job ``20261117-140509-3fa2`` at PBS, PBS's 1234.pbs01."""


def pbs(answer):
    """PBS, its commands recorded and answered."""
    seen = []

    def runner(argv):
        seen.append(argv)
        return subprocess.CompletedProcess(argv, 0, answer, "")

    return Pbs(JOBS, runner=runner), seen


def pbs_start(monkeypatch):
    made, seen = pbs("1234.pbs01\n")
    made.start(JOBS / QUEUED.id, QUEUED)
    return seen


def pbs_observe(monkeypatch):
    made, seen = pbs("Job Id: 1234.pbs01\n    job_state = Q\n")
    other = QUEUED.model_copy(
        update={"id": "20261117-140510-3fa3", "scheduler_id": "1235.pbs01"}
    )
    made.observe([QUEUED, other])
    return seen


def pbs_word(monkeypatch):
    made, seen = pbs("")
    made.word(QUEUED)
    return seen


def pbs_stop(monkeypatch):
    made, seen = pbs("")
    made.signal(QUEUED, Listed(None, None, "R"), "TERM")
    made.signal(QUEUED, Listed(None, None, "E"), "KILL")
    return seen


def ssh(answer, jobs=JOBS):
    """The ssh kind over a store's jobs, its commands recorded and answered."""
    seen = []

    def runner(argv):
        seen.append(argv)
        return subprocess.CompletedProcess(argv, 0, answer, "")

    return Ssh(jobs, runner=runner), seen


def ssh_start(monkeypatch):
    made, seen = ssh("started\n")
    made.start(JOBS / JOB, FAR)
    return seen


def ssh_start_in_a_store_with_a_space(monkeypatch):
    jobs = Path(f"/home/ana/my store/.{_names.PACKAGE}/jobs")
    made, seen = ssh("started\n", jobs)
    made.start(jobs / JOB, FAR)
    return seen


def ssh_observe(monkeypatch, jobs=JOBS):
    made, seen = ssh("host=gpu1\n", jobs)
    made.observe([FAR])
    return seen


def ssh_observe_in_a_store_with_a_space(monkeypatch):
    return ssh_observe(monkeypatch, SPACED)


def ssh_stop(monkeypatch, jobs=JOBS):
    made, seen = ssh("", jobs)
    made.signal(FAR, Listed(52311, "gpu1", None), "TERM")
    made.signal(FAR, Listed(52311, "gpu1", None), "KILL")
    return seen


def ssh_stop_in_a_store_with_a_space(monkeypatch):
    return ssh_stop(monkeypatch, Path(f"/home/ana/my store/.{_names.PACKAGE}/jobs"))


IMGTOOL = Tool(
    "imgtool",
    "imgtool",
    "/home/ana/venv/bin/imgtool",
    "1.2",
    None,
    tuple(
        {"words": [words], "help": "", "marks": [], "description": describe(model)}
        for words, model in (("resize", imgtool.Resize), ("upload", imgtool.Upload))
    ),
)
"""The example tool, with a command that reads a secret, ``upload``."""

IMAGES = {
    "docker": "ghcr.io/ana/imgtool:1.2",
    "podman": "ghcr.io/ana/imgtool:1.2",
    "apptainer": "/data/images/imgtool-1.2.sif",
}
"""The example image for each engine."""


def boxed(engine, words="resize"):
    """The example job ``20261117-160233-b81d`` in a container of an engine."""
    settings = {"kind": "container", "engine": engine, "image": IMAGES[engine]}
    record = LOCAL.model_copy(
        update={"words": [words], "location": {"name": "box", **settings}}
    )
    return record, ContainerSettings.model_validate(settings)


def container_parts(engine, jobs, roots, words="resize"):
    def run(monkeypatch):
        monkeypatch.setattr(os, "getuid", lambda: 1001)
        monkeypatch.setattr(os, "getgid", lambda: 1001)
        record, settings = boxed(engine, words)
        made = Container(jobs).parts(record, settings, IMGTOOL, roots)
        return [made.version, made.command]

    return run


def container_start(monkeypatch):
    seen = []

    class Popen:
        def __init__(self, argv, **keywords):
            seen.append(argv)

    monkeypatch.setattr(subprocess, "Popen", Popen)
    record, _ = boxed("docker")
    Container(JOBS).start(JOBS / JOB, record)
    return seen


def container_observe(monkeypatch):
    seen = []

    def runner(argv):
        seen.append(argv)
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(os, "getuid", lambda: 1001)
    Container(JOBS, runner=runner).observe([boxed("podman")[0]])
    return seen


def container_stop(engine):
    def run(monkeypatch):
        seen = []

        def runner(argv):
            seen.append(argv)
            return subprocess.CompletedProcess(argv, 0, "", "")

        record, _ = boxed(engine)
        made = Container(JOBS, runner=runner)
        made.signal(record, Listed(None, "login1", None), "TERM")
        made.signal(record, Listed(None, "login1", None), "KILL")
        return seen

    return run


BOX = f"/home/ana/.{_names.PACKAGE}/jobs/{JOB}"
"""The example job's folder."""

SPACED = Path(f"/home/ana/my store/.{_names.PACKAGE}/jobs")
"""A store's folder of jobs whose path holds a space."""

SPACED_BOX = f"'{SPACED}/{JOB}'"
"""Its job's folder, quoted."""

SPACED_BIND = f"'{SPACED}/{JOB}:{SPACED}/{JOB}'"
"""Its job's folder bound at its own path, quoted."""

NAME = f"{_names.PACKAGE}-{JOB}-1"
"""The name of the container of the job's first run."""

BATCH_FOLDER = f"/home/ana/.{_names.PACKAGE}/jobs/20261117-140509-3fa2"
SSH = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", "gpu1"]
FAR_SCRIPT = f"/home/ana/.{_names.PACKAGE}/jobs/{JOB}/job.sh"
DETACHED = (
    '[ -r "$f" ] || exit 3; command -v setsid >/dev/null || exit 4; '
    'setsid -f /bin/sh "$f" </dev/null >/dev/null 2>&1 && echo started'
)
"""The start's command after the script's path."""

LINES = [
    pytest.param(
        here_start,
        [["/bin/sh", f"/home/ana/.{_names.PACKAGE}/jobs/{JOB}/job.sh"]],
        id="this machine: the start",
    ),
    pytest.param(
        here_observe,
        [["ps", "-ww", "-o", "pid=,args=", "-u", "1001"]],
        id="this machine: observe",
    ),
    pytest.param(
        slurm_start,
        [
            [
                "sbatch",
                "--parsable",
                "--job-name=20261117-140509-3fa2",
                f"--output={BATCH_FOLDER}/job.log",
                "--open-mode=append",
                f"--chdir={BATCH_FOLDER}",
                "--no-requeue",
                f"{BATCH_FOLDER}/job.sh",
            ]
        ],
        id="Slurm: the start",
    ),
    pytest.param(
        slurm_start_in_a_store_with_a_space_and_a_percent_sign,
        [
            [
                "sbatch",
                "--parsable",
                "--job-name=20261117-140509-3fa2",
                (
                    f"--output=/home/ana/my store/50%%j/.{_names.PACKAGE}/jobs/"
                    "20261117-140509-3fa2/job.log"
                ),
                "--open-mode=append",
                f"--chdir={PERCENT}/20261117-140509-3fa2",
                "--no-requeue",
                f"{PERCENT}/20261117-140509-3fa2/job.sh",
            ]
        ],
        id="Slurm: the start, a store whose path holds a space and a percent sign",
    ),
    pytest.param(
        slurm_start_at_another_cluster,
        [
            [
                "sbatch",
                "--parsable",
                "--job-name=20261117-140509-3fa2",
                f"--output={BATCH_FOLDER}/job.log",
                "--open-mode=append",
                f"--chdir={BATCH_FOLDER}",
                "--no-requeue",
                f"{BATCH_FOLDER}/job.sh",
            ],
            ["scancel", "-M", "clusterA", "98765"],
        ],
        id="Slurm: a start that sbatch sent to another cluster, cancelled there",
    ),
    pytest.param(
        slurm_observe,
        [["squeue", "-h", "-u", "1001", "-o", "%i %T"]],
        id="Slurm: observe",
    ),
    pytest.param(
        slurm_word,
        [["sacct", "-X", "-n", "--parsable2", "-j", "98765", "-o", "State"]],
        id="Slurm: the word",
    ),
    pytest.param(
        slurm_stop,
        [["scancel", "98765"]],
        id="Slurm: the stop, and no KILL of its own",
    ),
    pytest.param(
        pbs_start,
        [
            [
                "qsub",
                "-V",
                "-S",
                "/bin/sh",
                "-N",
                "j11171405093fa2",
                "-o",
                "/dev/null",
                "-j",
                "oe",
                "-r",
                "n",
                f"{BATCH_FOLDER}/job.sh",
            ]
        ],
        id="PBS: the start",
    ),
    pytest.param(
        pbs_observe,
        [["qstat", "-x", "-f", "1234.pbs01", "1235.pbs01"]],
        id="PBS: observe, every job by its id in one command",
    ),
    pytest.param(pbs_word, [], id="PBS: the word, asked of no command"),
    pytest.param(
        pbs_stop,
        [["qdel", "1234.pbs01"]],
        id="PBS: the stop, and no KILL of its own",
    ),
    pytest.param(
        ssh_start,
        [
            [
                *SSH,
                f"/bin/sh -c 'f={FAR_SCRIPT}; {DETACHED}'",
            ]
        ],
        id="ssh: the start",
    ),
    pytest.param(
        ssh_start_in_a_store_with_a_space,
        [
            [
                *SSH,
                (
                    "/bin/sh -c 'f='\"'\"'"
                    f"/home/ana/my store/.{_names.PACKAGE}/jobs/{JOB}/job.sh"
                    f"'\"'\"'; {DETACHED}'"
                ),
            ]
        ],
        id="ssh: the start, a store whose path holds a space",
    ),
    *(
        pytest.param(
            observe,
            [
                [
                    *SSH,
                    (
                        """/bin/sh -c 'printf "host=%s\\n" "$(uname -n)"; """
                        """ps -ww -o pid=,args= -u "$(id -u)"'"""
                    ),
                ]
            ],
            id=f"ssh: observe{where}",
        )
        for observe, where in (
            (ssh_observe, ""),
            (ssh_observe_in_a_store_with_a_space, ", a store whose path holds a space"),
        )
    ),
    *(
        pytest.param(
            stop,
            [
                [
                    *SSH,
                    (
                        "/bin/sh -c 'set -- $(ps -o pgid= -p 52311); "
                        '[ "$1" = 52311 ] || exit 66; '
                        'case "$(ps -ww -o args= -p 52311)" in '
                        f'"/bin/sh /"*/{JOB}/job.sh) kill -s {name} -- -52311 ;; '
                        "*) exit 66 ;; esac'"
                    ),
                ]
                for name in ("TERM", "KILL")
            ],
            id=f"ssh: the stop, TERM then KILL{where}",
        )
        for stop, where in (
            (ssh_stop, ""),
            (ssh_stop_in_a_store_with_a_space, ", a store whose path holds a space"),
        )
    ),
    pytest.param(
        container_start,
        [["/bin/sh", f"{BOX}/job.sh"]],
        id="a container: the start",
    ),
    pytest.param(
        container_observe,
        [["ps", "-ww", "-o", "pid=,args=", "-u", "1001"]],
        id="a container: observe",
    ),
    pytest.param(
        container_parts("docker", JOBS, ["/data/lab"]),
        [
            (
                "docker run --rm --init --user 1001:1001 "
                f"-v {BOX}:{BOX} -v /data/lab:/data/lab -w {BOX} "
                "ghcr.io/ana/imgtool:1.2 imgtool --version"
            ),
            (
                f"docker run --rm --init --name {NAME} --user 1001:1001 "
                f"-v {BOX}:{BOX} -v /data/lab:/data/lab -w {BOX} "
                f"-e {RESULT}={BOX}/job.result.json "
                "ghcr.io/ana/imgtool:1.2 imgtool resize --config job.settings.json"
            ),
        ],
        id="docker: the two tool commands",
    ),
    pytest.param(
        container_parts("podman", JOBS, ["/data/lab"]),
        [
            (
                "podman run --rm --init --userns=keep-id "
                f"-v {BOX}:{BOX} -v /data/lab:/data/lab -w {BOX} "
                "ghcr.io/ana/imgtool:1.2 imgtool --version"
            ),
            (
                f"podman run --rm --init --name {NAME} --userns=keep-id "
                f"-v {BOX}:{BOX} -v /data/lab:/data/lab -w {BOX} "
                f"-e {RESULT}={BOX}/job.result.json "
                "ghcr.io/ana/imgtool:1.2 imgtool resize --config job.settings.json"
            ),
        ],
        id="podman: the two tool commands",
    ),
    pytest.param(
        container_parts("apptainer", JOBS, ["/data/lab"]),
        [
            (
                f"apptainer exec --no-home --bind {BOX} --bind /data/lab --pwd {BOX} "
                "/data/images/imgtool-1.2.sif imgtool --version"
            ),
            (
                f"APPTAINERENV_{RESULT}={BOX}/job.result.json "
                f"apptainer exec --no-home --bind {BOX} --bind /data/lab --pwd {BOX} "
                "/data/images/imgtool-1.2.sif imgtool resize --config job.settings.json"
            ),
        ],
        id="apptainer: the two tool commands",
    ),
    pytest.param(
        container_parts("docker", SPACED, ["/data/my lab", "/srv/raw"], "upload"),
        [
            (
                f"docker run --rm --init --user 1001:1001 -v {SPACED_BIND} "
                "-v '/data/my lab:/data/my lab' -v /srv/raw:/srv/raw "
                f"-w {SPACED_BOX} ghcr.io/ana/imgtool:1.2 imgtool --version"
            ),
            (
                f"docker run --rm --init --name {NAME} --user 1001:1001 "
                f"-v {SPACED_BIND} -v '/data/my lab:/data/my lab' "
                f"-v /srv/raw:/srv/raw -w {SPACED_BOX} "
                f"-e '{RESULT}={SPACED}/{JOB}/job.result.json' -e IMGTOOL_TOKEN "
                "ghcr.io/ana/imgtool:1.2 imgtool upload --config job.settings.json"
            ),
        ],
        id="docker: paths that hold a space, two roots, a secret's variable",
    ),
    pytest.param(
        container_parts("podman", SPACED, ["/data/my lab", "/srv/raw"], "upload"),
        [
            (
                f"podman run --rm --init --userns=keep-id -v {SPACED_BIND} "
                "-v '/data/my lab:/data/my lab' -v /srv/raw:/srv/raw "
                f"-w {SPACED_BOX} ghcr.io/ana/imgtool:1.2 imgtool --version"
            ),
            (
                f"podman run --rm --init --name {NAME} --userns=keep-id "
                f"-v {SPACED_BIND} -v '/data/my lab:/data/my lab' "
                f"-v /srv/raw:/srv/raw -w {SPACED_BOX} "
                f"-e '{RESULT}={SPACED}/{JOB}/job.result.json' -e IMGTOOL_TOKEN "
                "ghcr.io/ana/imgtool:1.2 imgtool upload --config job.settings.json"
            ),
        ],
        id="podman: paths that hold a space, two roots, a secret's variable",
    ),
    pytest.param(
        container_parts("apptainer", SPACED, ["/data/my lab", "/srv/raw"], "upload"),
        [
            (
                f"apptainer exec --no-home --bind {SPACED_BOX} --bind '/data/my lab' "
                f"--bind /srv/raw --pwd {SPACED_BOX} "
                "/data/images/imgtool-1.2.sif imgtool --version"
            ),
            (
                f"APPTAINERENV_{RESULT}='{SPACED}/{JOB}/job.result.json' "
                f"apptainer exec --no-home --bind {SPACED_BOX} --bind '/data/my lab' "
                f"--bind /srv/raw --pwd {SPACED_BOX} "
                "/data/images/imgtool-1.2.sif imgtool upload --config job.settings.json"
            ),
        ],
        id="apptainer: paths that hold a space, two roots, no secret passed",
    ),
    pytest.param(
        container_stop("docker"),
        [["docker", "kill", NAME]],
        id="docker: the stop, the container killed at the KILL alone",
    ),
    pytest.param(
        container_stop("podman"),
        [["podman", "kill", NAME]],
        id="podman: the stop, the container killed at the KILL alone",
    ),
    pytest.param(
        container_stop("apptainer"),
        [],
        id="apptainer: the stop, no command of its own",
    ),
]


@pytest.mark.parametrize(("run", "lines"), LINES)
def test_a_location_runs_its_command_lines_to_the_letter(monkeypatch, run, lines):
    assert run(monkeypatch) == lines


def test_the_map_of_kinds_holds_this_machine_ssh_a_container_slurm_and_pbs():
    seen = []

    def runner(argv):
        seen.append(argv)
        return subprocess.CompletedProcess(argv, 1, "", "")

    built = locations.kinds(JOBS, runner)
    for kind in built.values():
        kind.observe([FAR, QUEUED])

    assert list(built) == ["local", "ssh", "container", "slurm", "pbs"]
    assert type(built["local"]) is Here
    assert isinstance(built["ssh"], Ssh)
    assert isinstance(built["container"], Container)
    assert isinstance(built["slurm"], Slurm)
    assert isinstance(built["pbs"], Pbs)
    assert [kind.jobs for kind in built.values()] == [JOBS] * 5
    assert [argv[0] for argv in seen] == ["ps", "ssh", "ssh", "ps", "squeue", "qstat"]
    assert (built["container"].interval, built["container"].wait) == (2.0, 2.0)
