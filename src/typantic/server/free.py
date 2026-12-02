r"""What a run location has free: a fixed menu of commands an AI program asks for.

Each entry of the menu is one fixed command, or a few, by the kind of the
location; a name or a path the AI program gives is checked first, and put into
a command as one word. On this machine a command runs as its own words,
without a shell; over ssh its words are joined with shell quoting and run as
an ssh location runs a command, so that each stays one word on the host. The
host's ssh server hands that line to the account's login shell, which may read
quotes its own way: inside single quotes ``fish`` reads a backslash before a
quote as an escape, and ``csh`` reads ``!``. A path therefore holds none of
the six characters ``\``, ``'``, ``"``, `` ` ``, ``$`` and ``!``, and the
quotes of the line are read alike by sh, bash, zsh, fish and csh. No entry asks
a scheduler for a job's long view, which holds the job's environment, nor for
its script.

An answer is kept for ``KEPT`` under what was really asked (``Asked``), and
the questions to one place, a kind of location where its commands run, are
asked one at a time.
"""

import os
import pwd
import re
import shlex
import subprocess
import threading
import unicodedata
from collections.abc import Callable, Sequence
from datetime import datetime, timedelta
from typing import Final, NamedTuple

from pydantic import JsonValue

from .ai_tools import TEXT
from .locations import SSH_FAILED, Runner, over
from .tools import Refusal

KEPT: Final = timedelta(seconds=30)
"""How long an answer is kept, and given again in place of a new question."""

WAIT: Final = 10.0
"""The seconds a question waits for its turn at a place before it is refused."""

HERE: Final = "this machine"
"""Where the commands of a location that is not over ssh run."""

PARTITIONS: Final = ("sinfo", "-o", "%P %a %l %D %t %C %m %G")
"""Slurm's partitions: name, state, time limit, nodes, their state, CPUs
allocated/idle/other/total, memory per node in MB and generic resources."""

SLURM_NODES: Final = ("sinfo", "-N", "-o", "%N %P %t %C %m %e %G")
"""Slurm's nodes: name, partition, state, CPUs allocated/idle/other/total,
memory and free memory in MB, and generic resources."""

SLURM_GPUS: Final = (
    "sinfo",
    "-N",
    "-O",
    "NodeList:40,Partition:20,StateCompact:10,Gres:60,GresUsed:60",
)
"""Slurm's generic resources per node, configured and in use."""

SLURM_MINE: Final = "%i %P %j %T %M %l %D %C %m %b %R"
"""``squeue``'s format of the account's jobs: id, partition, name, state, time
used and limit, nodes, CPUs, memory, generic resources, and the reason or the
nodes."""

QUEUES: Final = ("qstat", "-Q")
"""PBS's queues."""

PBS_NODES: Final = ("pbsnodes", "-aS")
"""PBS's nodes, in the short form."""

PBS_GPUS: Final = ("pbsnodes", "-aSj")
"""PBS's nodes with their resources free and in all: CPUs, memory, GPUs."""

SYSTEM: Final = ("uname", "-s")
"""The system's name, which chooses how memory is asked."""

PROCESSORS: Final = ("getconf", "_NPROCESSORS_ONLN")
"""The number of processors."""

LOAD: Final = ("uptime",)
"""The load."""

LINUX_MEMORY: Final = (("free", "-b"),)
"""The memory as Linux tells it."""

MACOS_MEMORY: Final = (("sysctl", "-n", "hw.memsize"), ("vm_stat",))
"""The memory as macOS tells it."""

DARWIN: Final = "Darwin"
"""``uname -s`` on macOS."""

GPUS: Final = (
    "nvidia-smi",
    "--query-gpu=index,name,memory.total,memory.used,utilization.gpu",
    "--format=csv",
)
"""The GPUs of a machine, as NVIDIA's tool tells them."""

DISK: Final = ("df", "-Pk", "--")
"""The free space of the file system that holds a path, the path after it."""

BATCH: Final = frozenset({"slurm", "pbs"})
"""The kinds of location whose commands are a scheduler's."""

NAMED: Final = {
    "partition": "a partition's name",
    "queue": "a queue's name",
    "node": "a node's name",
    "job": "a job's id, as list_jobs gives it",
}
"""The entries that take a name, and what the name is."""

PATHED: Final = frozenset({"disk"})
"""The entries that take a path."""

UNQUOTED: Final = "\\'\"`$!"
"""The characters a path may not hold, which a login shell may read inside the
single quotes of the line an ssh location's host runs."""

PATH: Final = (
    "path: an absolute path, without a control character or any of "
    f"{' '.join(UNQUOTED)}"
)
"""Why a path is refused."""

PLAIN: Final = re.compile(r"[A-Za-z0-9_.+][A-Za-z0-9_.+-]*")
"""A partition's, a queue's or a node's name as an AI program gives it."""

type Words = Sequence[str]
"""A command's words."""


class Asked(NamedTuple):
    """What was really asked: an answer is kept under it.

    ``where`` is where the commands run, ``HERE`` or an ssh location's host;
    ``name`` is the scheduler's id of a job asked about.
    """

    kind: str
    where: str
    what: str
    name: str | None
    path: str | None


def menu(kind: str, given: str = "") -> dict[str, list[Words]]:
    """A kind's entries, each its fixed commands, ``given`` the name or path.

    The overview of a location that is not a scheduler's is asked step by
    step (``asked``), and holds no command here.
    """
    disk: list[Words] = [(*DISK, given)]
    if kind == "slurm":
        mine: Words = ("squeue", "-u", str(os.getuid()), "-o", SLURM_MINE)
        return {
            "overview": [PARTITIONS, mine],
            "partitions": [PARTITIONS],
            "nodes": [SLURM_NODES],
            "gpus": [SLURM_GPUS],
            "my_jobs": [mine],
            "partition": [("scontrol", "show", "partition", given)],
            "node": [("scontrol", "show", "node", given)],
            "job": [("scontrol", "show", "job", given)],
            "disk": disk,
        }
    if kind == "pbs":
        queued: Words = ("qstat", "-u", account())
        return {
            "overview": [QUEUES, queued],
            "queues": [QUEUES],
            "nodes": [PBS_NODES],
            "gpus": [PBS_GPUS],
            "my_jobs": [queued],
            "queue": [("qstat", "-Q", given)],
            "node": [("pbsnodes", given)],
            "job": [("qstat", "-x", "--", given)],
            "disk": disk,
        }
    return {"overview": [], "gpus": [GPUS], "disk": disk}


def account() -> str:
    """The server's account's name, as the system knows it; its number without one."""
    uid = os.getuid()
    try:
        return pwd.getpwuid(uid).pw_name
    except KeyError:
        return str(uid)


def judged(
    location: str, kind: str, what: str, name: str | None, path: str | None
) -> None:
    """Refuse an entry the kind lacks, and a name or a path that does not fit it.

    A name is needed by the entries of ``NAMED`` and a path by those of
    ``PATHED``, and given to no other; a partition's, a queue's or a node's
    name is ``PLAIN``, matched whole, and a path absolute, without a control
    character or one of ``UNQUOTED``. A job's id is judged where the jobs are known.

    Raises:
        Refusal: Why the question is refused (400).
    """
    entries = list(menu(kind))
    if what not in entries:
        msg = (
            f"location {location}, of kind {kind}, has no entry {what}; its "
            f"entries: {', '.join(entries)}"
        )
        raise Refusal(400, msg)
    if what in NAMED and name is None:
        raise Refusal(400, f"{what} needs name: {NAMED[what]}")
    if what not in NAMED and name is not None:
        raise Refusal(400, f"{what} takes no name")
    if what in PATHED and path is None:
        raise Refusal(400, f"{what} needs path: an absolute path")
    if what not in PATHED and path is not None:
        raise Refusal(400, f"{what} takes no path")
    if what != "job" and name is not None and PLAIN.fullmatch(name) is None:
        msg = (
            f"name: a {what}'s name is ASCII letters, digits, '_', '.', '+' and '-', "
            "not starting with '-'"
        )
        raise Refusal(400, msg)
    if path is not None and (
        not path.startswith("/")
        or any(
            unicodedata.category(character) == "Cc" or character in UNQUOTED
            for character in path
        )
    ):
        raise Refusal(400, PATH)


def _bad_scheduler_id(given: str) -> bool:
    """Whether a scheduler id cannot safely be passed as a positional argument."""
    return (
        not given
        or given.startswith("-")
        or any(
            character.isspace() or unicodedata.category(character) == "Cc"
            for character in given
        )
    )


def _ssh_failed(host: str | None, result: dict[str, JsonValue]) -> bool:
    """Whether an ssh command failed at the transport layer."""
    return host is not None and (
        result["ended"] != "exited" or result["status"] == SSH_FAILED
    )


def asked(
    runner: Runner, kind: str, what: str, given: str, host: str | None
) -> list[JsonValue]:
    """Ask an entry's commands, one after another; each as it was run and ended.

    ``host`` is an ssh location's, None for this machine. The overview of a
    location that is not a scheduler's asks the system's name first, which
    chooses how its memory is asked, and stops on an ssh transport failure.

    Raises:
        Refusal: A job entry holds a scheduler id that cannot be passed (400).
    """
    if what == "job" and _bad_scheduler_id(given):
        raise Refusal(400, f"scheduler id {given!r} cannot be passed to {kind}")
    if kind in BATCH or what != "overview":
        return [ran(runner, words, host) for words in menu(kind, given)[what]]
    system = ran(runner, SYSTEM, host)
    if _ssh_failed(host, system):
        return [system]
    darwin = system["status"] == 0 and str(system["output"]).strip() == DARWIN
    memory = MACOS_MEMORY if darwin else LINUX_MEMORY
    results: list[JsonValue] = [system]
    for words in (PROCESSORS, LOAD, *memory, GPUS):
        result = ran(runner, words, host)
        results.append(result)
        if _ssh_failed(host, result):
            break
    return results


def ran(runner: Runner, words: Words, host: str | None) -> dict[str, JsonValue]:
    """Run one command: its words as run, how it ended and what it printed.

    Over ssh, the words are joined with shell quoting and handed to the way an
    ssh location runs a command. Each output is cut after ``TEXT``
    characters, which ``output_cut`` and ``errors_cut`` say.
    """
    argv = list(words) if host is None else over(host, shlex.join(words))
    status: int | None = None
    output = errors = ""
    try:
        done = runner(argv)
    except FileNotFoundError:
        ended = "not found"
    except OSError as error:
        ended = f"not run: {error.strerror}"
    except subprocess.TimeoutExpired:
        ended = "ran out of time"
    else:
        ended, status = "exited", done.returncode
        output, errors = done.stdout, done.stderr
    shown: list[JsonValue] = list(argv)
    return {
        "words": shown,
        "ended": ended,
        "status": status,
        "output": output[:TEXT],
        "output_cut": len(output) > TEXT,
        "errors": errors[:TEXT],
        "errors_cut": len(errors) > TEXT,
    }


class Kept(NamedTuple):
    """An answer as kept: when it was asked, and its commands."""

    at: datetime
    commands: list[JsonValue]


class Looks:
    """The answers kept, and the places being asked, of every run location.

    ``clock`` gives the time, aware; ``wait`` is how many seconds a question
    waits for its turn at a place.
    """

    def __init__(self, clock: Callable[[], datetime], wait: float = WAIT) -> None:
        """Keep nothing yet."""
        self.clock = clock
        self.wait = wait
        self._lock = threading.Lock()
        self._places: dict[tuple[str, str], threading.Lock] = {}
        self._kept: dict[Asked, Kept] = {}

    def answer(
        self, question: Asked, asking: Callable[[], list[JsonValue]]
    ) -> tuple[Kept, bool]:
        """The answer of a question, and whether it was kept.

        A question waits until no other to the same place is being asked, for
        ``wait`` seconds at most, so that questions to a slow place do not hold
        the server's workers; an answer kept less than ``KEPT`` ago is given
        again, and the older ones are dropped.

        Raises:
            Refusal: The place is still answering another question (409).
        """
        with self._lock:
            place = self._places.setdefault(
                (question.kind, question.where), threading.Lock()
            )
        if not place.acquire(timeout=self.wait):
            msg = (
                f"{question.where} is still answering another question; ask again "
                "in a moment"
            )
            raise Refusal(409, msg)
        try:
            now = self.clock()
            with self._lock:
                self._kept = {
                    held: kept
                    for held, kept in self._kept.items()
                    if now - kept.at < KEPT
                }
                found = self._kept.get(question)
            if found is not None:
                return found, True
            made = Kept(now, asking())
            with self._lock:
                self._kept[question] = made
            return made, False
        finally:
            place.release()
