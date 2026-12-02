"""The batch schedulers, Slurm and PBS, each a run location.

A job's script goes to the scheduler, whose directives come first in the script
and whose answer is the job's id; the scheduler runs the script on one of its
nodes, where the store is at the same path, so the script's lines reach
``job.status`` here. A stop is the scheduler's cancel, with TERM alone, since
the scheduler sends KILL after its own wait.
"""

import contextlib
import os
import re
import subprocess
import typing
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import ClassVar, Final, Literal

from ._subprocess import last_line
from .locations import Accepted, Answer, Kind, Refused, Runner, Unconfirmed
from .script import Parts
from .states import Elsewhere, Gone, Listed
from .store import Batch, Location, Record
from .tools import Tool

GOING: Final = frozenset(
    {"PENDING", "RUNNING", "COMPLETING", "CONFIGURING", "SUSPENDED"}
)
"""The words ``sacct`` gives a job that has not ended: they are no word yet."""

LEFT: Final = frozenset({"F", "X"})
"""The ``job_state`` letters of a PBS job that has left the queue."""

_UNKNOWN: Final = re.compile(r"Unknown Job Id (\S+)")
"""How ``qstat`` names, on standard error, an id it does not know."""


def slurm_directives(settings: Batch) -> list[str]:
    """The ``#SBATCH`` lines of a request, each only where its setting is set."""
    lines: list[str] = []
    if settings.partition is not None:
        lines.append(f"#SBATCH --partition={settings.partition}")
    if settings.cpus is not None:
        lines.append(f"#SBATCH --cpus-per-task={settings.cpus}")
    if settings.gpus:
        lines.append(f"#SBATCH --gres=gpu:{settings.gpus}")
    if settings.mem is not None:
        lines.append(f"#SBATCH --mem={settings.mem}")
    if settings.time_minutes is not None:
        lines.append(f"#SBATCH --time={settings.time_minutes}")
    lines.extend(f"#SBATCH {line}" for line in settings.extra)
    return lines


def pbs_directives(settings: Batch) -> list[str]:
    """The ``#PBS`` lines of a request, each only where its setting is set."""
    lines: list[str] = []
    if settings.partition is not None:
        lines.append(f"#PBS -q {settings.partition}")
    chunk: list[str] = []
    if settings.cpus is not None:
        chunk.append(f"ncpus={settings.cpus}")
    if settings.gpus:
        chunk.append(f"ngpus={settings.gpus}")
    if settings.mem is not None:
        chunk.append(f"mem={settings.mem}")
    if chunk:
        lines.append(f"#PBS -l select=1:{':'.join(chunk)}")
    if settings.time_minutes is not None:
        hours, minutes = divmod(settings.time_minutes, 60)
        lines.append(f"#PBS -l walltime={hours:02d}:{minutes:02d}:00")
    lines.extend(f"#PBS {line}" for line in settings.extra)
    return lines


def pbs_name(job_id: str) -> str:
    """A job's name at PBS: ``j`` and its id without its year and dashes.

    ``20261117-140509-3fa2`` is named ``j11171405093fa2``: 15 letters and
    digits, the first a letter, which every PBS takes.
    """
    return "j" + job_id[4:].replace("-", "")


@dataclass(eq=False, kw_only=True)
class _Batch(Kind):
    """A batch scheduler, which a stop asks to cancel a job by its id."""

    interval: float = 15.0
    wait: float = 120.0
    cancel: ClassVar[str]

    def signal(
        self,
        record: Record,
        listed: Listed,  # noqa: ARG002 - the id is all a cancel takes
        name: Literal["TERM", "KILL"],
    ) -> bool:
        """Cancel the job by its id; whether the scheduler took it.

        A KILL asked of it runs nothing, and counts as sent.
        """
        if name == "KILL":
            return True
        # A job is listed only by its id.
        job_id = typing.cast("str", record.scheduler_id)
        try:
            done = self.runner([self.cancel, job_id])
        except (OSError, subprocess.TimeoutExpired):
            return False
        return done.returncode == 0


@dataclass(eq=False, kw_only=True)
class Slurm(_Batch):
    """A Slurm cluster, reached from this machine with its commands.

    ``user`` is the numeric id of the person whose jobs ``squeue`` lists: the
    server's, as the system knows it, whatever the environment names.
    """

    cancel = "scancel"
    user: str = field(default_factory=lambda: str(os.getuid()), init=False)

    def parts(
        self,
        record: Record,
        settings: Location,
        tool: Tool,
        roots: list[str],
    ) -> Parts:
        """The request's directives; the script runs the tool's program itself."""
        directives = slurm_directives(typing.cast("Batch", settings))
        made = super().parts(record, settings, tool, roots)
        return made._replace(directives=directives, variable="SLURM_JOB_ID")

    def start(self, folder: Path, record: Record) -> Accepted | Refused | Unconfirmed:
        """Hand the script to ``sbatch``; accepted with the id it answers.

        Slurm reads ``--output`` as a pattern, so each percent sign of the folder's path
        is doubled. A job ``sbatch`` sent to a cluster it names is cancelled there, and
        the start refused: ``squeue``, ``sacct`` and ``scancel`` ask this cluster
        alone.
        """
        argv = [
            "sbatch",
            "--parsable",
            f"--job-name={record.id}",
            f"--output={str(folder).replace('%', '%%')}/job.log",
            "--open-mode=append",
            f"--chdir={folder}",
            "--no-requeue",
            f"{folder}/job.sh",
        ]
        started = _submit(self.runner, argv, _slurm_id)
        if not isinstance(started, Accepted):
            return started
        job_id, _, cluster = typing.cast("str", started.scheduler_id).partition(";")
        return self._elsewhere(job_id, cluster) if cluster else started

    def _elsewhere(self, job_id: str, cluster: str) -> Refused:
        """Cancel a job ``sbatch`` sent to another cluster; its start is refused."""
        sent = (
            f"sbatch sent it to the cluster {cluster} as job {job_id}; "
            "only this cluster's jobs are followed"
        )
        argv = ["scancel", "-M", cluster, job_id]
        with contextlib.suppress(OSError, subprocess.TimeoutExpired):
            if self.runner(argv).returncode == 0:
                return Refused(f"{sent}, so it was cancelled there")
        return Refused(f"{sent}, and {' '.join(argv)} failed: it may run there")

    def observe(self, records: list[Record]) -> dict[str, Answer]:
        """List the person's jobs in the queue, each with the queue's word.

        A job whose id the queue does not hold, one without an id included, is gone.
        """
        argv = ["squeue", "-h", "-u", self.user, "-o", "%i %T"]
        try:
            done = self.runner(argv)
        except (OSError, subprocess.TimeoutExpired):
            return {"slurm": None}
        if done.returncode != 0:
            return {"slurm": None}
        queue: dict[str, str] = {}
        for line in done.stdout.splitlines():
            words = line.split()
            if len(words) == 2:  # noqa: PLR2004 - the id and the state
                queue.setdefault(words[0], words[1])
        answer: dict[str, Listed | Gone | Elsewhere] = {}
        for record in records:
            word = queue.get(record.scheduler_id or "")
            answer[record.id] = Gone(None) if word is None else Listed(None, None, word)
        return {"slurm": answer}

    def word(self, record: Record) -> str | None:
        """The word Slurm recorded for a job that left its queue.

        It is the first word of ``sacct``'s first line, in upper case
        (``CANCELLED by 1001`` gives ``CANCELLED``). An answer that is empty,
        fails, or holds the word of a job that has not ended gives none.
        """
        # The word is asked only of a job with an id.
        job_id = typing.cast("str", record.scheduler_id)
        argv = ["sacct", "-X", "-n", "--parsable2", "-j", job_id, "-o", "State"]
        try:
            done = self.runner(argv)
        except (OSError, subprocess.TimeoutExpired):
            return None
        first = _first(done.stdout)
        if done.returncode != 0 or first is None:
            return None
        word = first.split()[0].upper()
        return None if word in GOING else word


@dataclass(eq=False, kw_only=True)
class Pbs(_Batch):
    """A PBS cluster, PBS Professional or OpenPBS, reached from this machine."""

    cancel = "qdel"
    _words: dict[str, str] = field(default_factory=dict, init=False)

    def parts(
        self,
        record: Record,
        settings: Location,
        tool: Tool,
        roots: list[str],
    ) -> Parts:
        """The request's directives; the script runs the tool's program itself."""
        directives = pbs_directives(typing.cast("Batch", settings))
        made = super().parts(record, settings, tool, roots)
        return made._replace(directives=directives, variable="PBS_JOBID")

    def start(self, folder: Path, record: Record) -> Accepted | Refused | Unconfirmed:
        """Hand the script to ``qsub``; accepted with the id it answers.

        PBS runs the script with ``/bin/sh`` rather than the person's login shell, and
        sends its output to ``/dev/null``: the script writes its own log.
        """
        argv = [
            "qsub",
            "-V",
            "-S",
            "/bin/sh",
            "-N",
            pbs_name(record.id),
            "-o",
            "/dev/null",
            "-j",
            "oe",
            "-r",
            "n",
            f"{folder}/job.sh",
        ]
        return _submit(self.runner, argv, _pbs_id)

    def observe(self, records: list[Record]) -> dict[str, Answer]:
        """Ask ``qstat`` about the jobs by their ids, in one command.

        A job of which the answer says nothing gets no answer; the word of each
        job the answer held is kept for ``word``, and one of which it said
        nothing or that has since left PBS's history keeps the word it had.
        """
        answer: dict[str, Listed | Gone | Elsewhere] = {
            record.id: Gone(None) for record in records if record.scheduler_id is None
        }
        asked = [record for record in records if record.scheduler_id is not None]
        if not asked:
            self._words.clear()
            return {"pbs": answer}
        ids = list(dict.fromkeys(typing.cast("str", job.scheduler_id) for job in asked))
        try:
            done = self.runner(["qstat", "-x", "-f", *ids])
        except (OSError, subprocess.TimeoutExpired):
            return {"pbs": None}
        blocks = _blocks(done.stdout)
        unknown = set(_UNKNOWN.findall(done.stderr))
        if done.returncode != 0 and not blocks and not unknown:
            return {"pbs": None}
        words: dict[str, str] = {}
        for record in asked:
            job_id = typing.cast("str", record.scheduler_id)
            said = _said(blocks.get(job_id), unknown=job_id in unknown)
            if said is None:
                if job_id in self._words:
                    words[job_id] = self._words[job_id]
                continue
            if isinstance(said, Gone):
                word = said.word or self._words.get(job_id)
                if word is not None:
                    words[job_id] = word
                said = Gone(word)
            answer[record.id] = said
        self._words = words
        return {"pbs": answer}

    def word(self, record: Record) -> str | None:
        """The word the last answer that held the job gave; nothing is asked.

        It is ``Exit_status <n>``, with PBS's comment after it where the status
        is not 0; None where the last answer held no word.
        """
        # The word is asked only of a job with an id.
        return self._words.get(typing.cast("str", record.scheduler_id))


def _submit(
    runner: Runner, argv: list[str], job_id: Callable[[str], str | None]
) -> Accepted | Refused | Unconfirmed:
    """Hand a job's script to its scheduler; accepted with the id it answers.

    ``job_id`` finds the id in what the program printed; None for none.
    """
    program = argv[0]
    try:
        done = runner(argv)
    except OSError as error:
        return Refused(f"{program} cannot be run: {error.strerror}")
    except subprocess.TimeoutExpired:
        return Unconfirmed()
    if done.returncode != 0:
        said = last_line(done.stderr)
        return Refused(said or f"{program} ended with status {done.returncode}")
    found = job_id(done.stdout)
    if found is None:
        return Refused(f"{program} answered no job id")
    return Accepted(found)


_SLURM_ID: Final = re.compile(r"[0-9]+(?:;[A-Za-z0-9_.][A-Za-z0-9_.-]*)?")
"""``sbatch --parsable``'s job id: digits, or ``<digits>;<cluster>``."""

_PBS_ID: Final = re.compile(r"[0-9]+(?:\.[A-Za-z0-9_][A-Za-z0-9_.:-]*)?")
"""``qsub``'s job id: digits, optionally ``.<server>``."""


def _matching(printed: str, pattern: re.Pattern[str]) -> str | None:
    """The first non-empty line of ``printed`` matching ``pattern`` whole, stripped."""
    for raw in printed.splitlines():
        line = raw.strip()
        if line and pattern.fullmatch(line):
            return line
    return None


def _slurm_id(printed: str) -> str | None:
    """``sbatch --parsable``'s answer: ``<id>``, digits, or ``<id>;<cluster>``."""
    return _matching(printed, _SLURM_ID)


def _pbs_id(printed: str) -> str | None:
    """``qsub``'s answer: ``<id>``, digits, optionally ``.<server>``."""
    return _matching(printed, _PBS_ID)


def _blocks(printed: str) -> dict[str, dict[str, str]]:
    """``qstat -f``'s blocks by job id, each its ``key = value`` lines.

    ``qstat`` folds a long value onto the lines after it, each of which starts with
    a tab: such a line is joined to the one before it, without the tab. The first
    line of a key counts.
    """
    lines: list[str] = []
    for line in printed.splitlines():
        if line.startswith("\t") and lines:
            lines[-1] += line[1:]
        else:
            lines.append(line)
    blocks: dict[str, dict[str, str]] = {}
    block: dict[str, str] | None = None
    for line in lines:
        if found := re.fullmatch(r"Job Id:\s*(\S+)\s*", line):
            block = blocks.setdefault(found[1], {})
        elif block is not None and "=" in line:
            key, _, value = line.partition("=")
            block.setdefault(key.strip(), value.strip())
    return blocks


def _said(block: dict[str, str] | None, *, unknown: bool) -> Listed | Gone | None:
    """What ``qstat`` said of one job; None where it said nothing."""
    if block is None:
        return Gone(None) if unknown else None
    state = block.get("job_state")
    if not state:
        return None
    if state not in LEFT:
        return Listed(None, None, state)
    status = block.get("Exit_status")
    if status is None:
        return Gone(None)
    comment = block.get("comment")
    if status != "0" and comment:
        return Gone(f"Exit_status {status} ({comment})")
    return Gone(f"Exit_status {status}")


def _first(text: str) -> str | None:
    """The first line of a text that holds more than white space, stripped."""
    return next((line.strip() for line in text.splitlines() if line.strip()), None)
