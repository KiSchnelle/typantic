"""A job's state: the lines its script writes, and the table that derives it.

``parse`` reads a run's lines of ``job.status``; ``derive`` gives a job's state
and its message from what is known of it, as the first row of the table that
matches. The times a message shows are in the server's local time zone, those
on disk in UTC.
"""

import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Final, Literal, NamedTuple

from .store import Record, read_unfollowed

type State = Literal["queued", "running", "done", "stopped", "failed"]
"""A job's state."""

TIME: Final = "%Y-%m-%dT%H:%M:%SZ"
"""How a time is written on disk, in UTC."""

FINAL: Final = frozenset({"done", "stopped", "failed"})
"""The states a job does not leave."""

BEFORE: Final = "stopped before it started"
"""The reason of a run that ``job.stop`` kept from starting."""

UNSTARTED: Final = "not started; the server stopped during the launch"
"""The message of a job whose start a server stopped during."""

_RUN = r"(?P<run>[1-9][0-9]*)"
_AT = r"(?P<at>[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z)"
_STARTED = re.compile(
    rf"started {_RUN} {_AT} (?P<host>\S+) (?P<pid>[0-9]+)(?: (?P<scheduler_id>\S+))?"
)
_ENDED = re.compile(
    rf"ended {_RUN} {_AT} (?P<status>25[0-5]|2[0-4][0-9]|1[0-9][0-9]|[1-9]?[0-9])"
)
_NOT_RUN = re.compile(rf"not-run {_RUN} {_AT} (?P<reason>.+)")

_LABELS: Final = {"slurm": "Slurm", "pbs": "PBS"}
"""How a scheduler is named in a message, by its kind."""

_SCHEDULERS: Final = frozenset(_LABELS)
"""The kinds whose jobs a scheduler holds, and which the server asks by an id."""


class Started(NamedTuple):
    """A run's ``started`` line; its time is in UTC."""

    at: str
    host: str
    pid: int
    scheduler_id: str | None


class Ended(NamedTuple):
    """A run's ``ended`` line: its time, in UTC, and the tool's exit status."""

    at: str
    status: int


class NotRun(NamedTuple):
    """A run's ``not-run`` line: its time, in UTC, and why the tool did not run."""

    at: str
    reason: str


class Run(NamedTuple):
    """A run's lines in ``job.status``.

    Its start is its first ``started`` line, and its end its first ``ended`` or
    ``not-run`` line; ``lines`` holds every line of the run that parses.
    """

    started: Started | None
    end: Ended | NotRun | None
    lines: list[str]


class Listed(NamedTuple):
    """A job its location lists: its script alive, or in the scheduler's queue.

    The location gives the script's pid where the server signals it, the host that
    answered where it names one, and the queue's word at a scheduler.
    """

    pid: int | None
    host: str | None
    word: str | None


class Gone(NamedTuple):
    """A job its location answered without; the scheduler's word, where it held one."""

    word: str | None


class Elsewhere(NamedTuple):
    """A job whose location answered from another host than the job's start."""

    host: str


class Silent(NamedTuple):
    """A job its location gave no answer for, since the time of the last answer."""

    since: datetime


type Presence = Listed | Gone | Elsewhere | Silent
"""What a job's location says of it."""


class Shown(NamedTuple):
    """A state and its message."""

    state: State
    message: str


STARTING: Final = Shown("queued", "starting")
"""What a job shows before its location has listed it."""


class Facts(NamedTuple):
    """What a job's state is derived from.

    Attributes:
        waited: It is gone at least its location's wait.
        word: The scheduler's word, asked once the job is concluded; None for
            none.
        unstarted: It was read at the server's start, and this is its
            location's first answer since.
        last: What the last answer that listed it gave; ``STARTING`` before.
    """

    record: Record
    run: Run
    stop: bool
    presence: Presence
    waited: bool
    word: str | None
    unstarted: bool
    last: Shown


class Derived(NamedTuple):
    """A job's state, its message, and the row of the table that gave them."""

    row: int
    state: State
    message: str


def parse(text: str, run: int) -> Run:
    """A run's lines among those of ``job.status``."""
    started: Started | None = None
    end: Ended | NotRun | None = None
    lines: list[str] = []
    for raw in text.split("\n"):
        line = raw.rstrip()
        parsed = _line(line)
        if parsed is None or parsed[0] != run:
            continue
        lines.append(line)
        event = parsed[1]
        if isinstance(event, Started):
            started = started or event
        else:
            end = end or event
    return Run(started, end, lines)


def read(folder: Path, run: int) -> Run:
    """A run's lines in the ``job.status`` of a job's folder; none where unread.

    The file is opened as ``read_unfollowed`` opens it: a link, a pipe or
    anything but a regular file at its name reads as no file.
    """
    try:
        with read_unfollowed(folder / "job.status") as stream:
            text = stream.read().decode("utf-8", "replace")
    except OSError:
        text = ""
    return parse(text, run)


def moment(text: str) -> datetime:
    """A time as written on disk, in UTC."""
    return datetime.strptime(text, TIME).replace(tzinfo=UTC)


def clock(at: datetime) -> str:
    """A time as a message shows it: ``HH:MM`` in the server's local zone."""
    return at.astimezone().strftime("%H:%M")


def _line(line: str) -> tuple[int, Started | Ended | NotRun] | None:
    """A line's run and event; None where it is none."""
    try:
        if found := _STARTED.fullmatch(line):
            sid = found["scheduler_id"]
            event: Started | Ended | NotRun = Started(
                found["at"], found["host"], int(found["pid"]), sid
            )
        elif found := _ENDED.fullmatch(line):
            event = Ended(found["at"], int(found["status"]))
        elif found := _NOT_RUN.fullmatch(line):
            event = NotRun(found["at"], found["reason"])
        else:
            return None
        moment(found["at"])
        return int(found["run"]), event
    except ValueError:
        return None


def derive(facts: Facts) -> Derived:
    """A job's state and message: the first row of the table that matches."""
    record = facts.record
    if record.state is not None:
        return Derived(1, record.state.name, record.state.message)
    end = facts.run.end
    if end is not None and not _in_queue(facts):
        if isinstance(end, NotRun):
            return _not_run(facts, end)
        return _ended(facts, end)
    if _unstarted(facts):
        return Derived(10, "failed", UNSTARTED)
    if isinstance(facts.presence, Gone) and (facts.waited or facts.stop):
        return _vanished(facts)
    return _followed(facts)


def _in_queue(facts: Facts) -> bool:
    """Whether Slurm or PBS still lists the job."""
    return isinstance(facts.presence, Listed) and facts.record.kind in _SCHEDULERS


def _not_run(facts: Facts, end: NotRun) -> Derived:
    """Rows 2, 6 and 9: a run that wrote why the tool did not run."""
    word = _word(facts)
    if end.reason == BEFORE:
        return Derived(2, "stopped", f"{BEFORE}{word}")
    if facts.stop:
        return Derived(6, "stopped", f"stopped on request; not run: {end.reason}{word}")
    return Derived(9, "failed", f"not run: {end.reason}{word}")


def _ended(facts: Facts, end: Ended) -> Derived:
    """Rows 3, 4, 5, 7 and 8: a run that wrote the tool's exit status."""
    word = _word(facts)
    service = "service" in facts.record.marks
    status = end.status
    if status == 0 and service and facts.stop:
        return Derived(3, "stopped", f"stopped on request; exit status 0{word}")
    if status == 0 and not (service and _timeout(facts)):
        return Derived(4, "done", f"exit status 0{word}")
    if facts.stop:
        return Derived(5, "stopped", f"stopped on request; exit status {status}{word}")
    if service and _timeout(facts):
        return Derived(7, "stopped", f"exit status {status}{word}")
    return Derived(8, "failed", f"exit status {status}{word}")


def _unstarted(facts: Facts) -> bool:
    """Row 10: a job left mid-launch, without a line or an id, read at a start.

    Its location's first answer since has it gone; a scheduler is not asked,
    since there is no id to ask it by.
    """
    record = facts.record
    return (
        facts.unstarted
        and facts.run.started is None
        and record.scheduler_id is None
        and (isinstance(facts.presence, Gone) or record.kind in _SCHEDULERS)
    )


def _vanished(facts: Facts) -> Derived:
    """Rows 11 to 15: a job gone without an end line, for the wait or stopped."""
    word = _word(facts)
    started = facts.run.started is not None
    if facts.stop:
        if started:
            message = f"stopped on request; ended without a status{word}"
            return Derived(11, "stopped", message)
        return Derived(12, "stopped", f"{BEFORE}{word}")
    if "service" in facts.record.marks and _timeout(facts):
        return Derived(13, "stopped", f"ended without a status{word}")
    if started:
        return Derived(14, "failed", f"ended without a status{word}")
    message = (
        "ended without a status line; its folder may be missing or not writable "
        f"where it ran{word}"
    )
    return Derived(15, "failed", message)


def _followed(facts: Facts) -> Derived:
    """Rows 16 to 22: a job that is not concluded.

    Where no answer lists the job, its start line shows it running; without
    one, it shows as the last answer that listed it gave.
    """
    presence = facts.presence
    started = facts.run.started
    if isinstance(presence, Listed):
        return _listed(facts, presence)
    if isinstance(presence, Elsewhere) and started is not None:
        return Derived(21, "running", _since(started))
    shown = facts.last if started is None else Shown("running", _since(started))
    if isinstance(presence, Silent):
        where = _where(facts.record)
        message = f"{shown.message}; {where} has not answered since "
        return Derived(20, shown.state, f"{message}{clock(presence.since)}")
    return Derived(22, *shown)


def _listed(facts: Facts, listed: Listed) -> Derived:
    """Rows 16 to 19: a job its location lists."""
    started = facts.run.started
    if started is not None:
        return Derived(16, "running", _since(started))
    kind = facts.record.kind
    if kind in _SCHEDULERS:
        row = 18 if kind == "slurm" else 19
        message = f"{_LABELS[kind]} job {facts.record.scheduler_id}: {listed.word}"
        return Derived(row, "queued", message)
    return Derived(17, *STARTING)


def _since(started: Started) -> str:
    return f"on {started.host} since {clock(moment(started.at))}"


def _word(facts: Facts) -> str:
    """W: the scheduler's word in a message, ``; Slurm: <word>``; empty for none."""
    if facts.word is None:
        return ""
    kind = facts.record.kind
    return f"; {_LABELS.get(kind, kind)}: {facts.word}"


def _timeout(facts: Facts) -> bool:
    """Whether Slurm's word is ``TIMEOUT``: the time limit ended the job."""
    return facts.record.kind == "slurm" and facts.word == "TIMEOUT"


def _where(record: Record) -> str:
    """Who is asked about a job: ``ps``, the ssh host, ``Slurm`` or ``PBS``."""
    kind = record.kind
    if kind == "ssh":
        return str(record.location.get("host"))
    return _LABELS.get(kind, "ps")
