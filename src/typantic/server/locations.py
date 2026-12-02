"""The run locations, each kind a subclass of ``Kind``.

Each kind is registered by its ``kind`` in one map, ``kinds``; the batch
schedulers are in ``schedulers``. This machine and a container run a job's
script here, and ssh on another machine, where the store is at the same path,
each in a session of its own, so that the script goes on when the server ends.
A job is found alive by its script, a ``/bin/sh`` whose path ends in the job's
id and ``job.sh``, never by a pid alone, which a zombie or a reused pid fools.
"""

import contextlib
import os
import re
import shlex
import signal as signals
import subprocess
import threading
import typing
from abc import ABC, abstractmethod
from collections.abc import Callable, Iterable, Sequence
from dataclasses import KW_ONLY, dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Final, Literal, NamedTuple

from ._subprocess import last_line, run_tool
from .script import Parts, contained, container_name, direct, variables
from .states import Elsewhere, Gone, Listed, read
from .store import Batch, Local, Location, Record
from .store import Container as ContainerSettings
from .store import Ssh as SshSettings
from .tools import Tool

if TYPE_CHECKING:  # pragma: no cover - read by type checkers, never run
    from ..description import Description

TIMEOUT: Final = 30.0
"""The seconds a location's command may take before it counts as no answer."""

SSH: Final = ("ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10")
"""ssh as every command over it starts: no question asked, a connection in 10 s."""

UNREADABLE: Final = 3
"""The status of an ssh start whose host cannot read the job's script."""

NO_SETSID: Final = 4
"""The status of an ssh start whose host has no ``setsid``."""

SSH_FAILED: Final = 255
"""The status ssh ends with where it failed itself, the connection or the login."""

NOT_THE_SCRIPT: Final = 66
"""The status of an ssh stop whose pid no longer runs the job's script."""

NAMED: Final = "host="
"""What the line of a host's name starts with, in its answer about its jobs."""

OBSERVE: Final = (
    f'printf "{NAMED}%s\\n" "$(uname -n)"; ps -ww -o pid=,args= -u "$(id -u)"'
)
"""What a host runs when it is asked about its jobs: its name, then its ``ps``."""

_SCRIPT: Final = re.compile(r"/bin/sh /.*/([^/]+)/job\.sh")
"""A job's script in ``ps``'s arguments; the group is the job's id."""

_PROC: Path | None = Path("/proc") if Path("/proc").is_dir() else None
"""Where Linux exposes each process's command line; None elsewhere."""

type Runner = Callable[[list[str]], subprocess.CompletedProcess[str]]
"""Runs a location's command to its end: its status and its decoded output.

It raises ``OSError`` where the command cannot be run, and
``subprocess.TimeoutExpired`` where it outlived its timeout (its process group
killed).
"""

type Answer = dict[str, Listed | Gone | Elsewhere] | None
"""A location's answer about its jobs, by id; None for no answer.

A job missing from it got no answer.
"""


class Accepted(NamedTuple):
    """A start the location took; the scheduler's id, None outside a scheduler."""

    scheduler_id: str | None


class Refused(NamedTuple):
    """A start the location refused; why, as the job's failed state says it."""

    message: str


class Unconfirmed(NamedTuple):
    """A start that got no answer in time."""


def run_location(argv: list[str]) -> subprocess.CompletedProcess[str]:
    """Run a location's command, at most ``TIMEOUT`` seconds."""
    return run_tool(argv, timeout=TIMEOUT)


@dataclass(eq=False)
class Kind(ABC):
    """One kind of run location, which each kind subclasses.

    A kind is made with the store's folder of jobs and what runs its commands.
    ``interval`` is the seconds between two questions to the location, and
    ``wait`` the seconds a job is gone without its end line before it is
    concluded. Unless a kind says otherwise, the script runs the tool's program
    itself, and there is no scheduler's word and nothing to reap.
    """

    jobs: Path
    _: KW_ONLY
    runner: Runner = run_location
    interval: float = 2.0
    wait: float = 2.0

    def parts(
        self,
        record: Record,
        settings: Location,
        tool: Tool,
        roots: list[str],  # noqa: ARG002 - read where the script differs
    ) -> Parts:
        """What the location puts into the script.

        The scheduler's directives and variable, the tool's two commands, and the
        location's lines of shell before them.
        """
        # A tool without a program cannot be launched: its check is refused.
        program = typing.cast("str", tool.program)
        # Every kind whose script runs the tool's program itself has setup lines.
        setup = typing.cast("Local | SshSettings | Batch", settings).setup
        return direct(self.jobs / record.id, program, record.words, setup)

    @abstractmethod
    def start(self, folder: Path, record: Record) -> Accepted | Refused | Unconfirmed:
        """Start a job's script."""

    @abstractmethod
    def observe(self, records: list[Record]) -> dict[str, Answer]:
        """Ask the location about these jobs; one answer per thing asked."""

    @abstractmethod
    def signal(
        self,
        record: Record,
        listed: Listed,
        name: Literal["TERM", "KILL"],
    ) -> bool:
        """Send a stop; whether the location took it.

        A stop that found nothing left to stop counts as taken.
        """

    def word(self, record: Record) -> str | None:  # noqa: ARG002 - no scheduler
        """The scheduler's word for a job, asked once when it is concluded."""
        return None

    def reap(self) -> None:  # noqa: B027 - nothing to reap but on this machine
        """Collect what the location's starts left behind once it has ended."""


def kinds(jobs: Path, runner: Runner = run_location) -> dict[str, Kind]:
    """The kinds of run location the server runs jobs at, each by its kind."""
    from .schedulers import Pbs, Slurm  # noqa: PLC0415 - schedulers imports this module

    return {
        "local": Here(jobs, runner=runner),
        "ssh": Ssh(jobs, runner=runner),
        "container": Container(jobs, runner=runner),
        "slurm": Slurm(jobs, runner=runner),
        "pbs": Pbs(jobs, runner=runner),
    }


@dataclass(eq=False)
class Here(Kind):
    """This machine: a job's script runs in a session of its own."""

    _started: list[subprocess.Popen[bytes]] = field(default_factory=list, init=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False)

    def start(
        self,
        folder: Path,
        record: Record,  # noqa: ARG002 - the script is all this machine runs
    ) -> Accepted | Refused | Unconfirmed:
        """Run the script with ``/bin/sh`` in a session of its own; keep its process.

        The script's standard streams are ``/dev/null``; it writes its own log.
        """
        try:
            process = subprocess.Popen(  # noqa: S603 - the job's script, no shell
                ["/bin/sh", f"{folder}/job.sh"],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        except OSError as error:
            return Refused(f"the job could not be started: {error.strerror}")
        with self._lock:
            self._started.append(process)
        return Accepted(None)

    def observe(self, records: list[Record]) -> dict[str, Answer]:
        """Find each job's script among the person's processes.

        A job that is not found, and whose started line names another host, is
        elsewhere: the store moved.
        """
        argv = ["ps", "-ww", "-o", "pid=,args=", "-u", str(os.getuid())]
        try:
            done = self.runner(argv)
        except (OSError, subprocess.TimeoutExpired):
            return {"ps": None}
        if done.returncode != 0:
            return {"ps": None}
        scripts = _scripts(done.stdout.splitlines())
        host = os.uname().nodename
        answer: dict[str, Listed | Gone | Elsewhere] = {}
        for record in records:
            pid = scripts.get(record.id)
            if pid is not None:
                answer[record.id] = Listed(pid, host, None)
                continue
            started = read(self.jobs / record.id, record.run).started
            if started is not None and started.host != host:
                answer[record.id] = Elsewhere(started.host)
            else:
                answer[record.id] = Gone(None)
        return {"ps": answer}

    def signal(
        self,
        record: Record,
        listed: Listed,
        name: Literal["TERM", "KILL"],
    ) -> bool:
        """Signal the script's process group, while its pid still runs the script.

        A pid that is gone, is no longer the person's, no longer leads its own group,
        or no longer runs the job's script names nothing to stop, and the stop counts
        as taken.
        """
        number = signals.SIGTERM if name == "TERM" else signals.SIGKILL
        pid = listed.pid
        if pid is None:
            return True
        with contextlib.suppress(ProcessLookupError, PermissionError):
            if os.getpgid(pid) != pid:
                return True
            matched = self._is_script(pid, record.id)
            if matched is None:
                return False
            if matched:
                os.killpg(pid, number)
        return True

    def _is_script(self, pid: int, job_id: str) -> bool | None:
        """Whether ``pid`` runs this job's script; None where it cannot be told."""
        if _PROC is not None:
            try:
                raw = (_PROC / str(pid) / "cmdline").read_bytes()
            except OSError:
                return False
            parts = raw.removesuffix(b"\0").split(b"\0") if raw else []
            suffix = f"/{job_id}/job.sh".encode()
            return (
                len(parts) == 2  # noqa: PLR2004 - /bin/sh and the script
                and parts[0] == b"/bin/sh"
                and parts[1].startswith(b"/")
                and parts[1].endswith(suffix)
            )
        try:
            done = self.runner(["ps", "-ww", "-o", "args=", "-p", str(pid)])
        except (OSError, subprocess.TimeoutExpired):
            return None
        if done.returncode != 0:
            return False
        found = _SCRIPT.fullmatch(done.stdout.strip())
        return found is not None and found[1] == job_id

    def reap(self) -> None:
        """Collect the scripts this server started that have ended."""
        with self._lock:
            self._started = [
                process for process in self._started if process.poll() is None
            ]


class Container(Here):
    """A container on this machine: this machine's kind, its tool run in an engine."""

    def parts(
        self,
        record: Record,
        settings: Location,
        tool: Tool,
        roots: list[str],
    ) -> Parts:
        """The script runs the tool by its name in the location's image."""
        engine = typing.cast("ContainerSettings", settings)
        return contained(
            self.jobs / record.id,
            record.run,
            [tool.name, *record.words],
            engine=engine.engine,
            image=engine.image,
            roots=roots,
            secret=_secret(tool, record.words),
        )

    def signal(
        self,
        record: Record,
        listed: Listed,
        name: Literal["TERM", "KILL"],
    ) -> bool:
        """Signal the script's process group as this machine does.

        At KILL, docker and podman also kill the run's container by its name, since a
        killed client leaves it running; what they answer changes nothing.
        """
        taken = super().signal(record, listed, name)
        engine = str(record.location.get("engine"))
        if name == "KILL" and engine in {"docker", "podman"}:
            with contextlib.suppress(OSError, subprocess.TimeoutExpired):
                self.runner([engine, "kill", container_name(record.id, record.run)])
        return taken


def _secret(tool: Tool, words: Sequence[str]) -> list[str]:
    """The variables of a command's secret settings, at any depth, sorted."""
    # A command is launched only where its tool describes it.
    row = next(row for row in tool.commands if row["words"] == list(words))
    description = typing.cast("Description", row.get("description"))
    return variables(description["settings"])[1]


@dataclass(eq=False, kw_only=True)
class Ssh(Kind):
    """Another machine, reached over ssh: a job's script runs there on its own.

    The host is the one the job's location names, as ssh takes it; its user,
    port and key come from the person's ssh configuration. The store's folder
    of jobs is at the same path there.
    """

    interval: float = 30.0
    wait: float = 120.0

    def start(self, folder: Path, record: Record) -> Accepted | Refused | Unconfirmed:
        """Detach the script on the host with ``setsid -f``; accepted once it says so.

        A connection that fails, even after the start, refuses it with ssh's own words;
        one that gets no answer in time leaves the start unconfirmed.
        """
        host = _host(record)
        script = f"{folder}/job.sh"
        try:
            done = self.runner(over(host, _starting(script)))
        except OSError as error:
            return Refused(f"ssh cannot be run: {error.strerror}")
        except subprocess.TimeoutExpired:
            return Unconfirmed()
        started = [line.strip() for line in done.stdout.splitlines()]
        if done.returncode == 0 and "started" in started:
            return Accepted(None)
        return Refused(_not_started(host, script, done))

    def observe(self, records: list[Record]) -> dict[str, Answer]:
        """Ask each host about its jobs, one command per host; the answers by host."""
        hosts: dict[str, list[Record]] = {}
        for record in records:
            hosts.setdefault(_host(record), []).append(record)
        return {host: self._ask(host, asked) for host, asked in hosts.items()}

    def _ask(self, host: str, records: list[Record]) -> Answer:
        """A host's answer about its jobs.

        The lines after the last that starts with ``NAMED`` are its ``ps``; what a login
        shell printed before it is passed over. A job whose started line names another
        host is elsewhere.
        """
        try:
            done = self.runner(over(host, OBSERVE))
        except (OSError, subprocess.TimeoutExpired):
            return None
        lines = done.stdout.splitlines()
        named = [index for index, line in enumerate(lines) if line.startswith(NAMED)]
        name = lines[named[-1]].removeprefix(NAMED).strip() if named else ""
        if done.returncode != 0 or not name:
            return None
        scripts = _scripts(lines[named[-1] + 1 :])
        answer: dict[str, Listed | Gone | Elsewhere] = {}
        for record in records:
            started = read(self.jobs / record.id, record.run).started
            pid = scripts.get(record.id)
            if started is not None and started.host != name:
                answer[record.id] = Elsewhere(name)
            elif pid is not None:
                answer[record.id] = Listed(pid, name, None)
            else:
                answer[record.id] = Gone(None)
        return answer

    def signal(
        self,
        record: Record,
        listed: Listed,
        name: Literal["TERM", "KILL"],
    ) -> bool:
        """Signal the script's process group on the host, as this machine does.

        Status ``NOT_THE_SCRIPT`` says the pid no longer leads its group and runs the
        job's script: there is nothing to stop, and the stop counts as taken.
        """
        # A job is listed over ssh only with its script's pid.
        pid = typing.cast("int", listed.pid)
        try:
            done = self.runner(over(_host(record), _stopping(record.id, pid, name)))
        except (OSError, subprocess.TimeoutExpired):
            return False
        return done.returncode in {0, NOT_THE_SCRIPT}


def over(host: str, command: str) -> list[str]:
    """The ``ssh`` that runs a command with ``/bin/sh`` on a host, quoted once."""
    return [*SSH, host, f"/bin/sh -c {shlex.quote(command)}"]


def _not_started(host: str, script: str, done: subprocess.CompletedProcess[str]) -> str:
    """Why a host did not start a job's script, from what ``ssh`` answered."""
    status = done.returncode
    if status == UNREADABLE:
        return f"{host} cannot read {script}; the store must be at the same path there"
    if status == NO_SETSID:
        return f"{host} has no setsid"
    said = last_line(done.stderr)
    if status == SSH_FAILED:
        return _with(f"ssh {host} failed", said)
    return _with(f"ssh {host} ended with status {status}", said)


def _starting(script: str) -> str:
    """The command that detaches a job's script on a host and says so."""
    return (
        f'f={shlex.quote(script)}; [ -r "$f" ] || exit {UNREADABLE}; '
        f"command -v setsid >/dev/null || exit {NO_SETSID}; "
        'setsid -f /bin/sh "$f" </dev/null >/dev/null 2>&1 && echo started'
    )


def _stopping(job_id: str, pid: int, name: str) -> str:
    """The command that signals a job's script's group, while the pid still runs it.

    Otherwise it ends with ``NOT_THE_SCRIPT``.
    """
    return (
        f'set -- $(ps -o pgid= -p {pid}); [ "$1" = {pid} ] || exit {NOT_THE_SCRIPT}; '
        f'case "$(ps -ww -o args= -p {pid})" in '
        f'"/bin/sh /"*/{shlex.quote(job_id)}/job.sh) kill -s {name} -- -{pid} ;; '
        f"*) exit {NOT_THE_SCRIPT} ;; esac"
    )


def _scripts(lines: Iterable[str]) -> dict[str, int]:
    """The pid of each job's script by its job's id, from ``ps``'s ``pid=,args=`` lines.

    ``ps`` puts ``?`` for what it cannot print of the path, and the store may be
    reached by another spelling; the id is ASCII, so the script is found by it
    alone. The first process of an id is kept.
    """
    scripts: dict[str, int] = {}
    for line in lines:
        parts = line.strip().split(None, 1)
        if len(parts) != 2:  # noqa: PLR2004 - the pid and the arguments
            continue
        number, args = parts
        found = _SCRIPT.fullmatch(args)
        if found is not None and re.fullmatch(r"[0-9]+", number):
            scripts.setdefault(found[1], int(number))
    return scripts


def _host(record: Record) -> str:
    """The host a job's location names."""
    return str(record.location.get("host"))


def _with(message: str, said: str) -> str:
    """A message and, after a colon, what the program said; the message alone."""
    return f"{message}: {said}" if said else message
