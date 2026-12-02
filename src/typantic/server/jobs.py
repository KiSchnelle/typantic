"""The jobs: kept in memory, launched with a key, followed, stopped.

Every fact about a job is in its folder; the jobs are read from the folders when
the server starts and kept in memory, each with its own lock, beside two maps
under the jobs' lock: the jobs by id and their keys. The watcher follows the
jobs that are not final, one pass at a time, and every change of a job's summary
is handed to whoever listens, from the thread that made it.

A launch, a restart and a stop are told who asks, ``by``: None for the person at
the page, else a caller's name. A job's record holds who launched its current
run, and a key belongs to who gave it: the keys are kept by who gave each and
its text, so the same text from two callers is two keys.

A caller with a name is an AI program, held to its rules where the operations
are; the person is held to none of them. A name that ``ai.json`` does not hold
launches, runs again, renames and stops nothing, and is refused before anything
is written or claimed. An AI program changes nothing of a location for one job
but the resources of a Slurm or PBS location (``RESOURCES``), each value in a
narrower form than the person's, runs a job again only where the job's record
holds the command lines the project saves for its location now, launches and
runs again no command marked destructive unless the project allows it, writes
no output where what is closed to AI programs forbids it
(``closed.refuse_outputs``, before the tool is asked), and stops only the jobs
whose current run it launched; a run again is the run of who asks, whoever
launched the run before. Each refusal is one sentence, written for the AI that
reads it.

A launch or a run again that would write over something is refused unless it
is given ``overwrite``: the earlier run's files at a run again, and what its
output paths hold or another job that has not ended writes there. A launch or
a run again first meets what the other writers hold and claims its output
paths, in one step under the jobs' lock, and only then looks at the disk, with
no lock held: a job running at the claim is met as a writer, and one that
ended before it has written before the disk is read. The claim holds until
its job stands among the jobs as not ended, or it is refused or fails, so that
two sent together do not both write one path unasked. An AI program's
``overwrite`` is followed only in a project that allows it what is
destructive; nothing is remembered between two requests.

An AI program has two limits: at most ``per_minute`` launches and runs again
in any 60 seconds, and at most ``at_once`` of its jobs whose current run has
not ended, counted from the jobs' records. A launch or a run again counts to
the minute from the moment its key is claimed, so that those sent together
cannot all pass. The time of each that makes a run is kept in memory for a
minute, its claim's, so that the wait the minute names holds however long the
tool's check took, and one job run again over and over counts each time; one
answered from its key, or refused, counts for nothing. A restart of the server
knows the records alone: a job read at its start counts to the minute from its
record's ``launched`` until it is run again, so that the restart frees no
launch a record tells of; of several runs of one job before it, a record tells
of the last alone.
"""

import codecs
import contextlib
import json
import math
import os
import re
import threading
import traceback
import typing
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated, Final, NamedTuple

from pydantic import BaseModel, ConfigDict, Field, JsonValue, ValidationError

from ..description import Description
from . import ai, locations, overwrite
from .ai_tools import JobName
from .answers import DeletedJob, JobDeleted, JobPage, LogPiece, Place, Summary
from .closed import Rule, at_start, refuse_outputs
from .locations import Accepted, Kind, Refused
from .overwrite import Reached, Replaced, Writer
from .script import bad_bind, script, variables
from .states import (
    FINAL,
    STARTING,
    TIME,
    Derived,
    Elsewhere,
    Facts,
    Gone,
    Listed,
    Presence,
    Run,
    Shown,
    Silent,
    derive,
    read,
)
from .store import (
    Location,
    Project,
    Record,
    State,
    Store,
    joined,
    located,
    read_document,
    read_json,
    read_unfollowed,
)
from .tools import (
    Notice,
    Refusal,
    Tool,
    Tools,
    check,
    command_of,
    refuse_required_secrets,
    refuse_secrets,
    without_read_secrets,
)
from .tools import version_text as _version_text

EVERY: Final = 2.0
"""The seconds the watcher waits between two passes."""

KILL_AFTER: Final = 30.0
"""The seconds after a TERM that was sent before a job still listed gets KILL."""

DELETE_WAIT: Final = 60.0
"""The seconds a delete waits for a job that has not ended."""

LOG_PIECE: Final = 1024 * 1024
"""The most bytes of a job's log one read answers."""

UNCONFIRMED: Final = "start not confirmed"
"""The message of a job whose start got no answer in time."""

RESOURCES: Final = ("partition", "cpus", "gpus", "mem", "time_minutes")
"""What an AI program may change of a Slurm or PBS location for one job."""

RESOURCES_ONLY: Final = (
    "an AI program changes only partition, cpus, gpus, mem and time_minutes, of a "
    "slurm or pbs location, for one job; a location's command lines are the "
    "person's"
)
"""Why an AI program's other change of a location is refused."""

PARTITION: Final = re.compile(r"[A-Za-z0-9_.][A-Za-z0-9_.-]*")
"""A partition or a queue as an AI program gives it: one plain name."""

MEMORY: Final = {
    "slurm": (re.compile(r"[0-9]+[KMGT]?"), "digits and K, M, G or T, as in 32G"),
    "pbs": (
        re.compile(r"[0-9]+(?:[kKmMgGtTpP]?[bBwW])?"),
        "digits and a unit such as gb or mw, as in 32gb",
    ),
}
"""Memory as an AI program gives it, in each scheduler's own form, with how a
sentence says it."""

COMMAND_LINES: Final = {
    "kind": "a kind",
    "setup": "setup lines",
    "extra": "scheduler lines",
    "host": "a host",
    "image": "an image",
    "engine": "an engine",
}
"""The settings of a location that decide which command lines run, the
person's own among them, as a sentence names them."""

PERSON_AGAIN: Final = (
    "an AI program runs a job again only at a location as the project saves it "
    "now: a person can run it again, or launch_job launches a new job"
)
"""What the refusal of an AI program's run again at another location adds."""

MINUTE: Final = timedelta(seconds=60)
"""The time in which an AI program's launches count to its ``per_minute``."""

NAMED: Final = 5
"""How many of its jobs the sentence of an AI program's ``at_once`` names."""


class Launch(BaseModel):
    """What a launch takes.

    ``location_changes`` are merged over the settings of the location the project
    saved, for this job; ``given`` is what was given, as the machine entry reads
    it; ``overwrite`` lets it replace what exists.
    """

    model_config = ConfigDict(extra="forbid")

    key: Annotated[str, Field(min_length=1, max_length=200)]
    project: str
    location: str
    location_changes: dict[str, JsonValue] = {}
    app: str
    words: list[str]
    version: str | None
    given: JsonValue
    name: JobName = None
    overwrite: bool = False


class Restart(BaseModel):
    """What a restart takes.

    ``given`` replaces the job's settings where it is present, null included; where
    it is absent, they are kept. ``location_changes`` are merged over the job's
    recorded location; ``overwrite`` lets it replace the earlier run's files
    and what else exists.
    """

    model_config = ConfigDict(extra="forbid")

    key: Annotated[str, Field(min_length=1, max_length=200)]
    version: str | None
    given: JsonValue = None
    location_changes: dict[str, JsonValue] = {}
    overwrite: bool = False


class Rename(BaseModel):
    """What a rename takes: the job's new name, or null for none."""

    model_config = ConfigDict(extra="forbid")

    name: JobName


class Answer(NamedTuple):
    """What a launch or a restart answers.

    ``existing`` is true where the key had made the job's current run, and nothing
    was run; a repeat has no notices.
    """

    job: Summary
    existing: bool
    notices: list[Notice]


class StopResult(NamedTuple):
    """What a stop answers: the job, whether sent, and whether already asked."""

    job: Summary
    sent: bool
    before: bool


class Event(NamedTuple):
    """A change, as the stream of changes sends it.

    A ``job`` event holds the changed job's summary, a ``deleted`` event the deleted
    job's id.
    """

    kind: str
    data: Summary | JobDeleted


@dataclass(eq=False)
class _Job:
    """A job in memory: its record and what the watcher knows of it.

    Attributes:
        answered: The time of the last answer that held it; at first, when the
            server took it up.
        lock: Held by whatever changes the job: a launch, a restart, a stop, a
            rename, a pass.
        last: What the last answer that listed it gave.
        presence: What its location said last; None until the location has
            been asked since the job started.
        gone_since: The time of the first answer that had it gone, since it was
            last listed.
        unstarted: It was read at the server's start, and no answer has held it
            since.
        tick: The start's place among the starts this server made, taken when
            the start returned.
        stop_done: A stop was sent in this server's life, or found nothing to
            send.
        unwritten: Its final state is not in ``job.json`` yet.
        removed: It was deleted; a pass that took it before then passes it over.
        kept: It was read at the server's start, and no launch or run again
            has made a run of it since: the minute counts its run from its
            record's ``launched``.
        writes: Every output path the walk found for its current run, a list's
            paths included, where this server launched it or ran it again;
            None for a run read at the server's start, whose record holds its
            single paths alone, each met also as its other readings
            (``_recorded``).
        reached: Those paths as they were looked up on disk when the run
            began or was read at the server's start; None for a job that had
            ended when it was read.
    """

    record: Record
    answered: datetime
    lock: threading.Lock = field(default_factory=threading.Lock)
    current: Shown = STARTING
    last: Shown = STARTING
    summary: Summary | None = None
    presence: Presence | None = None
    gone_since: datetime | None = None
    waited: bool = False
    unstarted: bool = False
    tick: int = 0
    stop_done: bool = False
    term_at: datetime | None = None
    killed: bool = False
    unwritten: bool = False
    deleting: bool = False
    removed: bool = False
    kept: bool = False
    writes: list[str] | None = None
    reached: Reached | None = None


class _Prepared(NamedTuple):
    """A launch that passed every check: its job's parts, and the check's notices."""

    project: Project
    settings: Location
    kind: Kind
    tool: Tool
    row_marks: list[str]
    description: Description
    notices: list[Notice]


type _Key = tuple[str | None, str]
"""A key as the jobs keep it: who gave it, and its text."""


def _now() -> datetime:
    return datetime.now(UTC)


class Jobs:
    """The jobs of a store, kept in memory, and the watcher that follows them."""

    def __init__(  # noqa: PLR0913 - the store, the tools, and what tests inject
        self,
        store: Store,
        tools: Tools,
        *,
        kinds: Mapping[str, Kind] | None = None,
        clock: Callable[[], datetime] = _now,
        every: float | None = EVERY,
        kill_after: float = KILL_AFTER,
        delete_wait: float = DELETE_WAIT,
        closed: Rule | None = None,
    ) -> None:
        """Read the store's job folders.

        ``kinds`` replace this machine's own kinds of run location of the same kind;
        ``clock`` gives the time, aware; ``every`` is the seconds between two passes of
        the watcher's thread, None for no thread. ``closed`` is what is closed to
        AI programs, by default as it is now for a server of the store.
        """
        self.store = store
        self.tools = tools
        self.closed = closed if closed is not None else at_start(store.root)
        self.kinds = {**locations.kinds(store.jobs), **(kinds or {})}
        self.clock = clock
        self.every = every
        self.kill_after = kill_after
        self.delete_wait = delete_wait
        self._lock = threading.Lock()
        self._changed = threading.Condition(self._lock)
        self._jobs: dict[str, _Job] = {}
        self._keys: dict[_Key, str] = {}
        self._pending: dict[_Key, threading.Event] = {}
        self._launching: dict[_Key, datetime] = {}
        self._project_launches: dict[str, int] = {}
        self._deleting_projects: set[str] = set()
        self._made: dict[str | None, list[datetime]] = {}
        self._writing: dict[object, Reached] = {}
        self._listeners: list[Callable[[Event | None], None]] = []
        self._asked: dict[str, datetime] = {}
        self._tick = 0
        self._halted = False
        self._operations = 0
        found = store.read_jobs()
        self.not_jobs = found.not_jobs
        self.copies = found.copies
        now = clock()
        for found_record in found.jobs.values():
            record = found_record
            if record.state is None:
                record = _identified(record, read(store.jobs / record.id, record.run))
            job = _Job(record, now, unstarted=record.state is None, kept=True)
            if record.state is None:
                job.reached = _reached(store.jobs, job)
            else:
                job.current = Shown(record.state.name, record.state.message)
            job.summary = self._summary(job.record, job.current)
            self._jobs[record.id] = job
            self._keys[_keyed(record)] = record.id

    def listen(self, listener: Callable[[Event | None], None]) -> Callable[[], None]:
        """Hand every change to a listener, from the thread that made it.

        Once the server stops (``halt``), the listener is handed None: nothing
        more comes.

        Returns:
            What stops it; it may be called more than once.
        """
        with self._lock:
            self._listeners.append(listener)
            halted = self._halted
        if halted:
            self._deliver([listener], None)
        return lambda: self.unlisten(listener)

    def unlisten(self, listener: Callable[[Event | None], None]) -> None:
        """Stop handing events to a listener; harmless where already gone."""
        with self._lock, contextlib.suppress(ValueError):
            self._listeners.remove(listener)

    def summaries(self, project: str | None = None) -> list[Summary]:
        """Every job's summary, newest id first; a project's alone where named."""
        with self._lock:
            snaps = sorted(
                ((job.record, job.current) for job in self._jobs.values()),
                key=lambda pair: pair[0].id,
            )
        return [
            self._summary(record, current)
            for record, current in reversed(snaps)
            if project is None or record.project == project
        ]

    def count(self, project: str) -> int:
        """How many jobs were launched into a project."""
        with self._lock:
            return sum(job.record.project == project for job in self._jobs.values())

    def delete_project(self, name: str) -> None:
        """Delete a project unless it has jobs or a launch under way.

        Blocks any new launch into ``name`` until the check and unlink finish,
        so a delete cannot strand a concurrently launched job.

        Raises:
            Refusal: Why the delete is refused.
        """
        with self._changed:
            self._changed.wait_for(lambda: name not in self._deleting_projects)
            self._deleting_projects.add(name)
            existing = sum(job.record.project == name for job in self._jobs.values())
            launching = self._project_launches.get(name, 0)
        try:
            self.store.delete_project(name, existing, launching=launching)
        finally:
            with self._changed:
                self._deleting_projects.discard(name)
                self._changed.notify_all()

    @property
    def halted(self) -> bool:
        """Whether the server has begun to stop."""
        return self._halted

    @contextlib.contextmanager
    def operation(self) -> Iterator[bool]:
        """Count an operation while it runs: True where it may begin.

        Once the server has begun to stop, it is False and nothing is counted.
        """
        with self._lock:
            begun = not self._halted
            self._operations += begun
        try:
            yield begun
        finally:
            if begun:
                with self._lock:
                    self._operations -= 1
                    self._changed.notify_all()

    def halt(self) -> None:
        """Begin the server's stop, and wait until the operations under way end.

        No operation begins from now on; a delete's wait for its job's end is
        cut short, and every listener is handed None.
        """
        with self._lock:
            self._halted = True
            listeners = list(self._listeners)
            self._changed.notify_all()
        self._deliver(listeners, None)
        with self._changed:
            self._changed.wait_for(lambda: self._operations == 0)

    def launch(self, request: Launch, *, by: str | None) -> Answer:
        """Launch a job, or answer the one its key launched.

        ``by`` is who asks; the job's first run is theirs, and so is its key. An AI
        program is known first, its key looked up next, then its rules and the
        checks of every launch, each rule before the tool's check is asked.

        Raises:
            Refusal: Why the launch is refused.
        """
        key = (by, request.key)
        program = None if by is None else self.known(by)
        while (held := self._claim(key, program)) is not None:
            with held.lock:
                if self._stands(key, held):
                    return self._launched_by(held, request)
        job: _Job | None = None
        writing: object = None
        self._begin_project(request.project)
        try:
            prepared = self._prepare(request, by=by)
            writing = self._replaces(request, prepared, None, [], by=by)
            job = self._make(request, prepared, by, writing)
            try:
                self._show(job, STARTING)
                self._start(job, prepared)
                summary = self._summary(job.record, job.current)
            finally:
                self._release(key, job.record.id)
                job.lock.release()
        finally:
            if job is None:
                self._end_project(request.project)
                self._let_go(writing)
                self._release(key, None)
        return Answer(summary, existing=False, notices=prepared.notices)

    def restart(self, job_id: str, request: Restart, *, by: str | None) -> Answer:
        """Run a job that has ended again in its folder, or answer the run its key made.

        ``by`` is who asks; the new run is theirs, and so is its key, whoever
        launched the run before. An AI program is held as at a launch: known
        first, its key looked up next, then its limits, its rules and the checks
        of every run again.

        Raises:
            Refusal: Why the restart is refused.
        """
        key = (by, request.key)
        program = None if by is None else self.known(by)
        while (held := self._claim(key, program)) is not None:
            with held.lock:
                if self._stands(key, held):
                    return self._restarted_by(held, job_id, request)
        try:
            job = self._job(job_id)
        except Refusal:
            self._release(key, None)
            raise
        with job.lock:
            try:
                notices = self._again(job, request, by)
                summary = self._summary(job.record, job.current)
            finally:
                made = _keyed(job.record) == key
                self._release(key, job_id if made else None)
        return Answer(summary, existing=False, notices=notices)

    def stop(self, job_id: str, *, by: str | None) -> StopResult:
        """Stop a job; whether the location took the stop, and whether asked before.

        ``by`` is who asks; the person stops any job, and an AI program only a job
        whose current run it launched. A stop that is not sent now, where the
        location did not answer, is sent by the watcher at each pass until it is
        taken or the job ends.

        Raises:
            Refusal: Why the stop is refused.
        """
        if by is not None:
            self.known(by)
        job = self._job(job_id)
        with job.lock:
            if by is not None and job.record.by != by:
                msg = (
                    f"{by} did not launch job {job_id}; an AI program stops only its "
                    "own jobs"
                )
                raise Refusal(403, msg)
            if job.record.state is not None or self._over(job):
                raise Refusal(409, f"job {job_id} has ended")
            if isinstance(job.presence, Gone):
                msg = (
                    f"job {job_id} is no longer listed at its location; the server "
                    "waits for its end line"
                )
                raise Refusal(409, msg)
            if job.deleting:
                raise Refusal(409, f"job {job_id} is being deleted")
            before, sent = self._ask_stop(job, self.clock())
            summary = self._show(job, job.current)
        return StopResult(summary, sent, before)

    def rename(self, job_id: str, name: str | None, *, by: str | None) -> Summary:
        """Give a job another name, or none, and publish it.

        ``by`` is who asks: the person and every AI program ``ai.json`` holds
        rename any job. The rename waits for the job's lock, as long as a
        launch or a restart holds it, so that no later write of the record
        undoes the name. A name whose write fails is not taken: the job keeps
        the one it had.

        Raises:
            Refusal: Why the rename is refused.
        """
        if by is not None:
            self.known(by)
        job = self._job(job_id)
        with job.lock:
            if job.deleting:
                raise Refusal(409, f"job {job_id} is being deleted")
            renamed = job.record.model_copy(update={"name": name})
            try:
                self.store.write_record(renamed)
            except OSError as error:
                msg = (
                    "the name could not be kept: the job's folder cannot be "
                    f"written: {error.strerror}"
                )
                raise Refusal(500, msg) from None
            with self._lock:
                job.record = renamed
            return self._show(job, job.current)

    def delete(self, job_id: str) -> DeletedJob:
        """Delete a job: stop it where it has not ended, wait for its end, remove it.

        The wait is at most ``delete_wait`` seconds, and the server's stop cuts it
        short. ``Output()`` folders outside the job's folder stay.

        Raises:
            Refusal: Why the delete is refused.
        """
        job = self._job(job_id)
        with job.lock:
            if job.deleting:
                raise Refusal(409, f"job {job_id} is being deleted")
            if job.record.state is None:
                self._ask_stop(job, self.clock())
                self._show(job, job.current)
            job.deleting = True
        with self._changed:
            self._changed.wait_for(
                lambda: job.record.state is not None or self._halted,
                timeout=self.delete_wait,
            )
            ended = job.record.state is not None
            halted = self._halted
        with job.lock:
            left = self.store.remove_job(job_id)
            job.removed = True
            with self._lock:
                del self._jobs[job_id]
                self._keys.pop(_keyed(job.record), None)
        self._publish(Event("deleted", {"id": job_id}))
        note = None
        if not ended:
            waited = (
                "the server stopped before the job ended"
                if halted
                else f"the job had not ended after {self.delete_wait:g} s"
            )
            note = f"{waited}; it may still run at {_running_at(job.record)}"
        return {"id": job_id, "left": list(left), "note": note}

    def job(self, job_id: str) -> JobPage:
        """A job whole: its summary, record, settings, run's lines, result, places.

        Its settings and its result are read without following a link at their
        names: a link there holds none.

        Raises:
            Refusal: No job is named so (404).
        """
        record, current = self._snapshot(job_id)
        folder = self.store.jobs / record.id
        places: list[Place] = [
            {"place": place, "path": path}
            for place, path in _places(self.store.jobs, record).items()
        ]
        status = list(read(folder, record.run).lines)
        return {
            "job": self._summary(record, current),
            "record": record,
            "settings": read_document(folder / "job.settings.json"),
            "status": status,
            "result": read_document(folder / "job.result.json"),
            "places": places,
        }

    def location(self, job_id: str) -> dict[str, JsonValue]:
        """The location of a job's current run, as its record holds it.

        Raises:
            Refusal: No job is named so (404).
        """
        record, _ = self._snapshot(job_id)
        return dict(record.location)

    def places(self, job_id: str) -> dict[str, str]:
        """A job's places by name: its folder, ``job``, and ``output:<key>`` each.

        Raises:
            Refusal: No job is named so (404).
        """
        record, _ = self._snapshot(job_id)
        return _places(self.store.jobs, record)

    def log(self, job_id: str, offset: int, *, most: int | None = None) -> LogPiece:
        """A piece of a job's log, at most ``LOG_PIECE`` bytes from an offset.

        The piece ends on a whole character: the bytes of one it cuts are left
        for the next read, from the ``offset`` answered, except at the end of
        an ended job's log. Where ``most`` is given, at most that many
        characters are kept, counted against the raw bytes they came from so
        ``offset`` stays exact even across non-UTF-8 bytes. An offset past the
        end (a new run began a new log) reads from 0, and ``from`` says where
        the text starts. The log is opened without following a link at its
        name: a link there reads as no log.

        Raises:
            Refusal: No job is named so (404).
        """
        run, size, start, raw = self._read_log(job_id, offset)
        if most is not None and len(raw) > most:
            raw = raw[:most]
        kept = raw.encode("utf-8", "surrogateescape")
        return {
            "run": run,
            "from": start,
            "offset": start + len(kept),
            "size": size,
            "text": kept.decode("utf-8", "replace"),
        }

    def tail(self, job_id: str, lines: int, most: int) -> LogPiece:
        """The last lines of a job's log, byte-exact even across non-UTF-8 bytes.

        It is read from ``max(0, size - LOG_PIECE)``; where that piece does not
        start at 0, its first partial line is dropped. At most ``lines`` lines
        and ``most`` characters are kept, and ``from`` is the exact byte offset
        where the returned text begins.

        Raises:
            Refusal: No job is named so (404).
        """
        self._job(job_id)
        size = _log_size(self.store.jobs / job_id)
        run, size, start, raw = self._read_log(job_id, max(0, size - LOG_PIECE))
        end = start + len(raw.encode("utf-8", "surrogateescape"))
        tail_start, text = _tailed(raw, start, end, lines, most)
        return {
            "run": run,
            "from": tail_start,
            "offset": end,
            "size": size,
            "text": text,
        }

    def _read_log(self, job_id: str, offset: int) -> tuple[int, int, int, str]:
        """Read up to ``LOG_PIECE`` bytes from ``offset`` via ``surrogateescape``."""
        record, _ = self._snapshot(job_id)
        run = record.run
        ended = record.state is not None
        try:
            with read_unfollowed(self.store.jobs / job_id / "job.log") as stream:
                size = os.fstat(stream.fileno()).st_size
                start = offset if offset <= size else 0
                stream.seek(start)
                piece = stream.read(LOG_PIECE)
        except OSError:
            size, start, piece = 0, 0, b""
        decoder = codecs.getincrementaldecoder("utf-8")(errors="surrogateescape")
        final = ended and start + len(piece) >= size
        return run, size, start, decoder.decode(piece, final=final)

    def follow(self) -> None:
        """One pass of the watcher.

        The kinds reap, and those due are asked about their jobs; then each job that is
        not final, or whose final state is not written yet, and whose lock is free, is
        followed, in id order.
        """
        now = self.clock()
        for kind in self.kinds.values():
            kind.reap()
        self._ask(now)
        with self._lock:
            jobs = [
                job
                for _, job in sorted(self._jobs.items())
                if job.record.state is None or job.unwritten
            ]
        for job in jobs:
            if job.lock.acquire(blocking=False):
                try:
                    self._look(job, now)
                finally:
                    job.lock.release()

    @contextlib.contextmanager
    def watching(self) -> Iterator[None]:
        """Run the watcher's thread while the context lasts: a pass, then a wait.

        A pass that fails is told on standard error, and the next one runs.
        """
        if self.every is None:
            yield
            return
        stopped = threading.Event()
        thread = threading.Thread(
            target=self._watch, args=(stopped, self.every), name="watcher"
        )
        thread.start()
        try:
            yield
        finally:
            stopped.set()
            thread.join()

    def _watch(self, stopped: threading.Event, every: float) -> None:
        while True:
            try:
                self.follow()
            except Exception:  # noqa: BLE001 - the next pass tries again
                traceback.print_exc()
            if stopped.wait(every):
                return

    def known(self, by: str) -> ai.Program:
        """The entry of an AI program; a refusal (403) where ``ai.json`` holds none.

        A file that cannot be read holds none.
        """
        program = ai.known(self.store).get(by)
        if program is None:
            msg = (
                f"{by} is not an AI program this server knows: it was removed or "
                "never added. Tell the person."
            )
            raise Refusal(403, msg)
        return program

    def _stands(self, key: _Key, job: _Job) -> bool:
        """Whether a key still stands for a job's current run, under the job's lock.

        A run again or a delete of the job, made since the key was looked up,
        frees it.
        """
        with self._lock:
            return self._keys.get(key) == job.record.id

    def _launched_by(self, held: _Job, request: Launch) -> Answer:
        """The answer of a launch whose key stands for a job's current run.

        Raises:
            Refusal: The key restarted the job, or launched it with other settings.
        """
        record = held.record
        if record.run > 1:
            msg = (
                f"the key {request.key} restarted job {record.id}; give the "
                "launch a key of its own"
            )
            raise Refusal(409, msg)
        if not self._same(held, request):
            msg = f"the key {request.key} launched job {record.id} with other settings"
            raise Refusal(409, msg)
        return Answer(
            self._summary(held.record, held.current), existing=True, notices=[]
        )

    def _restarted_by(self, held: _Job, job_id: str, request: Restart) -> Answer:
        """The answer of a restart whose key stands for a job's current run.

        Raises:
            Refusal: The key belongs to another job, launched this one, or
                restarted it with other settings.
        """
        record = held.record
        if record.id != job_id:
            msg = f"the key {request.key} belongs to job {record.id}"
            raise Refusal(409, msg)
        if record.run == 1:
            msg = (
                f"the key {request.key} launched job {job_id}; give the "
                "restart a key of its own"
            )
            raise Refusal(409, msg)
        if not self._repeated(held, request):
            msg = (
                f"the key {request.key} restarted job {job_id} with other "
                "settings; give the restart a key of its own"
            )
            raise Refusal(409, msg)
        return Answer(
            self._summary(held.record, held.current), existing=True, notices=[]
        )

    def _claim(self, key: _Key, program: ai.Program | None = None) -> _Job | None:
        """The job a key holds; None where the key is now this caller's, pending.

        A key whose launch is still being made is waited for; the same text from
        another caller is another key, and is not. A key that names a job the
        map of jobs does not hold is free. A free key an AI program gives,
        ``program`` its entry, is taken only within its limits, and its launch
        counts from then on.

        Raises:
            Refusal: The AI program is at one of its limits (429).
        """
        while True:
            with self._lock:
                held = self._keys.get(key)
                if held is not None:
                    job = self._jobs.get(held)
                    if job is not None:
                        return job
                    del self._keys[key]
                pending = self._pending.get(key)
                if pending is None:
                    if program is not None:
                        now = self.clock()
                        self._limit(key[0], program, now)
                        self._launching[key] = now
                    self._pending[key] = threading.Event()
                    return None
            pending.wait()

    def _limit(self, by: str | None, program: ai.Program, now: datetime) -> None:
        """Refuse a launch or a run again past an AI program's limits.

        It runs under the jobs' lock. Its jobs are those whose record names it.
        The minute counts the runs this server made for it, each from its
        claim, those under way, from their claim too, and each of its jobs read
        at the server's start and not run since, from its record's
        ``launched``; those under way count as jobs that have not ended. A time
        after now, as where the clock was set back, counts as now, so that the
        wait named is never more than 60 seconds. The wait is until the
        launches of the last minute are below ``per_minute`` again: until the
        oldest of those that must leave has left. Each sentence names the limit
        in force where the count is above it, as after a limit set below what
        the AI program holds.

        Raises:
            Refusal: The AI program is at one of its limits (429).
        """
        under_way = [at for (caller, _), at in self._launching.items() if caller == by]
        mine = [job for job in self._jobs.values() if job.record.by == by]
        records = [job.record for job in mine]
        kept = [at for job in mine if job.kept and (at := ai.launched(job.record))]
        made = self._recent(by, now)
        recent = sorted(
            min(at, now) for at in (*made, *kept, *under_way) if now - at < MINUTE
        )
        if len(recent) >= program.per_minute:
            leaves = recent[len(recent) - program.per_minute] + MINUTE
            wait = math.ceil((leaves - now).total_seconds())
            many = ai.counted(len(recent), "job", "jobs")
            limit = (
                "its limit"
                if len(recent) == program.per_minute
                else f"over its limit of {program.per_minute}"
            )
            msg = (
                f"{by} has launched {many} in the last minute, {limit}; try again "
                f"in {wait} s"
            )
            raise Refusal(429, msg)
        running = sorted(
            (record for record in records if record.state is None),
            key=lambda record: record.id,
        )
        if len(running) + len(under_way) >= program.at_once:
            raise Refusal(429, _busy(by, running, len(under_way), program.at_once))

    def _recent(self, by: str | None, now: datetime) -> list[datetime]:
        """The times of the runs this server made for a caller in the last minute.

        It runs under the jobs' lock; older times are dropped.
        """
        made = [at for at in self._made.get(by, []) if now - at < MINUTE]
        self._made[by] = made
        return made

    def _count(self, key: _Key) -> None:
        """Count a run made with a key to its caller's minute, under the jobs' lock.

        It counts from the moment its key was claimed, where an AI program gave
        it; the person's keys are claimed with no time, and count nothing.
        """
        claimed = self._launching.pop(key, None)
        if claimed is not None:
            self._made.setdefault(key[0], []).append(claimed)

    def _release(self, key: _Key, job_id: str | None) -> None:
        """End a key's launch: the key is the job's, or free where none was made.

        A launch or a restart that made its job or run calls it under that job's
        lock, so that a run again or a delete of the job waits until the key is
        in the map, and then frees it.
        """
        with self._lock:
            if job_id is not None:
                self._keys[key] = job_id
            self._launching.pop(key, None)
            self._pending.pop(key).set()

    def _same(self, job: _Job, request: Launch) -> bool:
        """Whether a request is the launch that made a job, sent again.

        Its location changes are the same where, merged over the location as
        the project saves it now, they give the location the job recorded.
        """
        record = job.record
        try:
            project = self.store.served(request.project)
            saved = project.locations[request.location]
            located = _changed(request.location, saved, request.location_changes)
        except (Refusal, KeyError):
            return False
        return (
            record.app == request.app
            and record.words == request.words
            and record.project == request.project
            and record.location
            == {"name": request.location, **located.model_dump(mode="json")}
            and self._holds(job, request.given)
        )

    def _repeated(self, job: _Job, request: Restart) -> bool:
        """Whether a restart would make the job's current run again.

        It would where its ``given`` is absent or what the job's settings file
        holds, and its location changes change nothing of the location the job
        recorded.
        """
        record = job.record
        recorded = located(record.location)
        name = str(record.location.get("name"))
        try:
            changed = _changed(name, recorded, request.location_changes)
        except Refusal:
            return False
        return changed.model_dump(mode="json") == recorded.model_dump(mode="json") and (
            "given" not in request.model_fields_set or self._holds(job, request.given)
        )

    def _holds(self, job: _Job, given: JsonValue) -> bool:
        """Whether a job's settings file holds what was given, as JSON."""
        try:
            held = read_json(self.store.jobs / job.record.id / "job.settings.json")
        except (OSError, ValueError, RecursionError):
            return False
        return _canonical(held) == _canonical(given)

    def _prepare(
        self,
        request: Launch,
        recorded: Location | None = None,
        folder: Path | None = None,
        *,
        by: str | None = None,
    ) -> _Prepared:
        """Every check of a launch, nothing written.

        A restart hands in its job's recorded location and folder; a launched job has
        no folder yet. ``by`` is who asks: a command marked destructive, as the tool
        describes it now, is refused to an AI program before the tool is asked,
        unless the project, as it is saved now, allows it, and so is a launch
        whose output paths it may not write (``closed.refuse_outputs``). An AI
        program's restart is refused first where the project, as it is saved
        now, has no location of the recorded name, or one whose command lines
        are not the recorded location's; then an AI program's changes of the
        location are judged, once its kind is known.
        """
        project = self.store.served(request.project)
        saved = recorded
        if saved is None:
            saved = project.locations.get(request.location)
        elif by is not None and folder is not None:
            _refuse_moved(request, saved, project, folder.name)
        if saved is None:
            msg = (
                f"project {request.project} has no location named {request.location!r}"
            )
            raise Refusal(404, msg)
        if by is not None:
            _refuse_changes(request.location, saved.kind, request.location_changes)
        settings = _changed(request.location, saved, request.location_changes)
        tools = self.tools.read()
        program, row = command_of(tools, request.app, request.words)
        label = " ".join((request.app, *request.words))
        if (
            by is not None
            and "destructive" in row["marks"]
            and not project.ai_destructive
        ):
            msg = (
                f"{label} is marked destructive; AI programs may not run destructive "
                f"commands in project {request.project} until a person allows it in "
                "the project's settings"
            )
            raise Refusal(403, msg)
        refuse_secrets(label, row, request.given)
        description = typing.cast("Description", row.get("description"))
        if by is not None:
            refuse_outputs(self.closed, description, request.given, folder)
        tool = next(tool for tool in tools if tool.name == request.app)
        if (tool.version or None) != (request.version or None):
            msg = (
                f"{request.app} is {_version(tool.version)} now; the form was "
                f"prepared for {_version(request.version)}"
            )
            raise Refusal(409, msg)
        answer = without_read_secrets(row, check(program, request.words, request.given))
        if answer["ok"] is False:
            problems = answer["problems"]
            refuse_required_secrets(label, row, request.given, problems)
            raise Refusal(422, "the tool refuses these settings", problems=problems)
        if settings.kind == "container":
            _refuse_binds(
                settings.engine,
                [str(self.store.jobs if folder is None else folder), *project.roots],
            )
            _contain(description, request.given, folder, project.roots)
        return _Prepared(
            project,
            settings,
            self.kinds[settings.kind],
            tool,
            sorted(row["marks"]),
            description,
            answer["notices"],
        )

    def _replaces(
        self,
        request: Launch,
        prepared: _Prepared,
        folder: Path | None,
        run: list[Replaced],
        *,
        by: str | None,
    ) -> object:
        """Refuse a launch, or a run again, that would write over something.

        ``folder`` is the job's at a run again, and ``run`` its earlier run's
        files. The person's ``overwrite`` replaces what is found; an AI
        program's only in a project, as it is saved now, that allows it what is
        destructive.

        First the output paths' links are resolved, with no lock held. Then, in
        one step under the jobs' lock and without reading the disk, the paths
        are met with the other writers and claimed, so that every launch and
        run again from then on meets them. Then the disk is looked at, again
        with no lock held: a job that was running at the claim was met as a
        writer, and one that ended before it has written by then, so nothing
        it writes goes unseen. Where anything is found that may not be
        replaced, the claim is let go and the request refused; otherwise the
        claim holds until ``_make`` (or
        ``_again``) puts its job among the jobs, or ``_let_go`` lets go. A
        request is met as a writer from its claim on, also where it is refused
        after its look at the disk: one refused on its account is sent again.

        Returns:
            What holds its output paths among the writers.

        Raises:
            Refusal: What would be replaced, listed (409; 403 to an AI program
                in a project that does not allow it).
        """
        placed = overwrite.placed(
            prepared.description, request.given, folder=folder, jobs=self.store.jobs
        )
        of = (
            "a launch under way, which has no job yet"
            if folder is None
            else f"job {folder.name}, which is being run again"
        )
        writing = object()
        forms = overwrite.forms(placed)
        mine = overwrite.reached(Writer(of, [each.path for each in placed]))
        with self._lock:
            met = overwrite.met(forms, self._writers())
            self._writing[writing] = mine
        passes = False
        try:
            found = [*run, *overwrite.found(overwrite.look(placed), met)]
            allowed = by is None or prepared.project.ai_destructive
            passes = not found or (request.overwrite and allowed)
        finally:
            if not passes:
                self._let_go(writing)
        if passes:
            return writing
        raise _replacing(
            request, found, again=folder is not None, by=by, allowed=allowed
        )

    def _writers(self) -> list[Reached]:
        """Who writes now, under the jobs' lock; the disk is not read.

        The jobs that have not ended, each as its paths were looked up when its
        run began, and the launches and runs again that have claimed their
        output paths and not let go.
        """
        jobs = [
            job.reached or _reached(self.store.jobs, job)
            for job in self._jobs.values()
            if job.record.state is None
        ]
        return [*jobs, *self._writing.values()]

    def _begin_project(self, project: str) -> None:
        """Record a launch under way for ``project``, waiting on any delete of it."""
        with self._changed:
            self._changed.wait_for(lambda: project not in self._deleting_projects)
            self._project_launches[project] = self._project_launches.get(project, 0) + 1

    def _drop_project(self, project: str) -> None:
        """Drop one in-flight launch for ``project``, under ``self._lock``."""
        left = self._project_launches[project] - 1
        if left:
            self._project_launches[project] = left
        else:
            del self._project_launches[project]

    def _end_project(self, project: str) -> None:
        """Drop one in-flight launch for ``project`` after a failed launch."""
        with self._lock:
            self._drop_project(project)

    def _let_go(self, writing: object) -> None:
        """Let go of the output paths a launch or a run again held, if it held any."""
        with self._lock:
            self._writing.pop(writing, None)

    def _make(
        self, request: Launch, prepared: _Prepared, by: str | None, writing: object
    ) -> _Job:
        """Make the job's folder and files; the job, its lock taken, among the jobs.

        Once it is among them, it holds its output paths in place of
        ``writing``, and ends its in-flight project count, in the same step.
        """
        now = self.clock()
        try:
            folder = self.store.make_job(now)
        except OSError as error:
            raise _unwritable(error) from None
        record, text = self._drafted(request, prepared, folder, 1, now, by=by)
        try:
            self.store.write_job(record, request.given, text)
        except OSError as error:
            raise _unwritable(error) from None
        writes, reached = _looked_up(
            record.id, prepared.description, request.given, folder
        )
        job = _Job(record, now, writes=writes, reached=reached)
        job.lock.acquire()
        with self._lock:
            self._jobs[record.id] = job
            self._drop_project(request.project)
            self._writing.pop(writing, None)
            self._count((by, request.key))
        return job

    def _again(self, job: _Job, request: Restart, by: str | None) -> list[Notice]:
        """A restart under the job's lock: its checks, its files, its start.

        Once the record holds the new run, the job is that run's, launched by who
        asks, and its earlier key no longer names it.
        """
        record = job.record
        if job.deleting:
            raise Refusal(409, f"job {record.id} is being deleted")
        if record.state is None:
            msg = (
                f"job {record.id} is {job.current.state}; only a job that has "
                "ended runs again"
            )
            raise Refusal(409, msg)
        folder = self.store.jobs / record.id
        if "given" in request.model_fields_set:
            given = request.given
        else:
            try:
                given = read_json(folder / "job.settings.json")
            except (OSError, ValueError, RecursionError):
                msg = f"job {record.id}'s saved settings cannot be read"
                raise Refusal(409, msg) from None
        asked = Launch.model_construct(
            key=request.key,
            project=record.project,
            location=str(record.location.get("name")),
            location_changes=request.location_changes,
            app=record.app,
            words=record.words,
            version=request.version,
            given=given,
            name=record.name,
            overwrite=request.overwrite,
        )
        prepared = self._prepare(asked, located(record.location), folder, by=by)
        sent = "given" in request.model_fields_set
        files = "log, status, result and settings" if sent else "log, status and result"
        said = f"run {record.run}'s {files}"
        if (record.version or None) != (prepared.tool.version or None):
            said += f", made with {record.app} {_version(record.version)}"
        run: Replaced = {
            "kind": "run",
            "setting": None,
            "path": str(folder),
            "said": said,
        }
        writing = self._replaces(asked, prepared, folder, [run], by=by)
        try:
            now = self.clock()
            renewed, text = self._drafted(
                asked, prepared, folder, record.run + 1, now, by=by
            )
            try:
                self.store.write_run(renewed)
                self.store.write_record(renewed)
            except OSError as error:
                raise _unwritable(error) from None
            written = _looked_up(record.id, prepared.description, given, folder)
            with self._lock:
                self._keys.pop(_keyed(record), None)
                _renew(job, renewed, now, *written)
                self._writing.pop(writing, None)
                self._count((by, request.key))
        finally:
            self._let_go(writing)
        try:
            self.store.write_inputs(renewed, given, text)
        except OSError as error:
            refusal = _unwritable(error)
            self._conclude(job, Shown("failed", refusal.message), now.strftime(TIME))
            raise refusal from None
        self._show(job, STARTING)
        self._start(job, prepared)
        return prepared.notices

    def _drafted(  # noqa: PLR0913 - a run's parts, and who launched it
        self,
        request: Launch,
        prepared: _Prepared,
        folder: Path,
        run: int,
        now: datetime,
        *,
        by: str | None,
    ) -> tuple[Record, str]:
        """A run's record, launched by ``by``, and the text of its script."""
        record = Record(
            format=1,
            id=folder.name,
            run=run,
            key=request.key,
            by=by,
            name=request.name,
            project=request.project,
            app=request.app,
            words=request.words,
            version=request.version,
            marks=prepared.row_marks,
            location={
                "name": request.location,
                **prepared.settings.model_dump(mode="json"),
            },
            outputs=outputs(prepared.description, request.given, folder),
            launched=now.strftime(TIME),
            scheduler_id=None,
            state=None,
        )
        parts = prepared.kind.parts(
            record, prepared.settings, prepared.tool, prepared.project.roots
        )
        plain, _secret = variables(prepared.description["settings"])
        text = script(
            folder,
            run,
            parts,
            unset=plain,
            expected=_version_text(prepared.tool.name, prepared.tool.version),
        )
        return record, text

    def _start(self, job: _Job, prepared: _Prepared) -> None:
        """Start the job at its location, and record what the location answered.

        Once the start has returned, the job takes its tick and the scheduler's
        id under the jobs' lock, and what answers said of it is dropped: an
        answer asked before then says nothing of the job.
        """
        record = job.record
        folder = self.store.jobs / record.id
        started = prepared.kind.start(folder, record)
        now = self.clock()
        with self._lock:
            self._tick += 1
            job.tick = self._tick
            job.presence = job.gone_since = None
            job.waited = False
            if isinstance(started, Accepted) and started.scheduler_id is not None:
                job.record = record.model_copy(
                    update={"scheduler_id": started.scheduler_id}
                )
        if isinstance(started, Accepted):
            if started.scheduler_id is not None:
                with contextlib.suppress(OSError):
                    self.store.write_record(job.record)
            self._show(job, job.current)
            return
        if isinstance(started, Refused):
            message = started.message
        else:
            message = UNCONFIRMED
            with contextlib.suppress(OSError):
                self.store.write_stop(record.id, now.strftime(TIME))
        self._conclude(job, Shown("failed", message), now.strftime(TIME))

    def _ask(self, now: datetime) -> None:
        """Ask each kind with jobs that are not final, where it is due.

        A kind is due where its interval has passed since it was last asked, or one of
        its jobs started since. A job whose start returned after the question keeps
        nothing of the answer.
        """
        with self._lock:
            waiting: dict[str, list[_Job]] = {}
            for job in self._jobs.values():
                if job.record.state is None:
                    waiting.setdefault(job.record.kind, []).append(job)
            due = [
                (name, [job.record for job in jobs], self._tick)
                for name, jobs in waiting.items()
                if self._due(name, jobs, now)
            ]
        for name, records, tick in due:
            kind = self.kinds[name]
            answers = kind.observe(records)
            held: dict[str, Listed | Gone | Elsewhere] = {}
            for answer in answers.values():
                held |= answer or {}
            with self._lock:
                self._asked[name] = now
                for record in records:
                    asked = self._jobs.get(record.id)
                    if asked is not None and asked.tick <= tick:
                        _seen(asked, held.get(record.id), now, kind.wait)

    def _due(self, name: str, jobs: list[_Job], now: datetime) -> bool:
        asked = self._asked.get(name)
        return (
            asked is None
            or any(job.presence is None for job in jobs)
            or (now - asked).total_seconds() >= self.kinds[name].interval
        )

    def _look(self, job: _Job, now: datetime) -> None:
        """Follow one job: send its stop, derive its state, and record it.

        A job whose final state is not written yet gets the write alone.
        """
        if job.removed:
            return
        if job.unwritten:
            self._write(job)
            return
        record = job.record
        presence = job.presence
        if record.state is not None or presence is None:
            return
        folder = self.store.jobs / record.id
        run = read(folder, record.run)
        if (identified := _identified(record, run)) is not record:
            # The answers so far were asked without the id: they said nothing of it.
            with self._lock:
                job.record = identified
                job.presence = job.gone_since = None
                job.waited = False
            self._show(job, job.current)
            return
        stop = (folder / "job.stop").exists()
        kind = self.kinds[record.kind]
        self._stop_again(job, kind, stop=stop, now=now)
        facts = Facts(
            record, run, stop, presence, job.waited, None, job.unstarted, job.last
        )
        derived = derive(facts)
        if derived.state in FINAL:
            if record.scheduler_id is not None:
                derived = derive(facts._replace(word=kind.word(record)))
            self._end(job, derived, run, now)
            return
        shown = Shown(derived.state, derived.message)
        if isinstance(presence, Listed):
            job.last = shown
        if not isinstance(presence, Silent):
            job.unstarted = False
        self._show(job, shown)

    def _end(self, job: _Job, derived: Derived, run: Run, now: datetime) -> None:
        """Conclude a job, at the time of its run's end line where it has one."""
        if derived.row == 10:  # noqa: PLR2004 - the row of a job left mid-launch
            with contextlib.suppress(OSError):
                self.store.write_stop(job.record.id, now.strftime(TIME))
        at = now.strftime(TIME) if run.end is None else run.end.at
        self._conclude(job, Shown(derived.state, derived.message), at)

    def _stop_again(self, job: _Job, kind: Kind, *, stop: bool, now: datetime) -> None:
        """Send a stop not sent yet, and KILL after a TERM the job outlived."""
        presence = job.presence
        if stop and not job.stop_done:
            if isinstance(presence, Listed):
                self._term(job, kind, presence, now)
            elif not isinstance(presence, Silent):
                job.stop_done = True
        if (
            job.term_at is not None
            and not job.killed
            and isinstance(presence, Listed)
            and (now - job.term_at).total_seconds() >= self.kill_after
        ):
            job.killed = kind.signal(job.record, presence, "KILL")

    def _term(self, job: _Job, kind: Kind, listed: Listed, now: datetime) -> bool:
        sent = kind.signal(job.record, listed, "TERM")
        if sent:
            job.stop_done = True
            job.term_at = job.term_at or now
        return sent

    def _over(self, job: _Job) -> bool:
        """Whether a job's run has ended: its end line is there."""
        return read(self.store.jobs / job.record.id, job.record.run).end is not None

    def _ask_stop(self, job: _Job, now: datetime) -> tuple[bool, bool]:
        """Write ``job.stop`` and send the stop where the job is listed."""
        try:
            before = self.store.write_stop(job.record.id, now.strftime(TIME))
        except OSError as error:
            raise _unwritable(error) from None
        presence = job.presence
        if not isinstance(presence, Listed):
            job.stop_done = isinstance(presence, Gone | Elsewhere)
            return before, False
        return before, self._term(job, self.kinds[job.record.kind], presence, now)

    def _conclude(self, job: _Job, shown: Shown, at: str) -> None:
        """Give a job its final state, write it into ``job.json``, and publish it.

        The state is the job's whether or not the write holds; ``at`` is its
        time, in UTC as written on disk.
        """
        state = State.model_validate(
            {"name": shown.state, "message": shown.message, "at": at}
        )
        with self._lock:
            job.record = job.record.model_copy(update={"state": state})
            job.current = shown
        self._write(job)
        self._show(job, shown)

    def _write(self, job: _Job) -> None:
        """Write a job's record; one that fails is tried again at the next pass."""
        try:
            self.store.write_record(job.record)
        except OSError:
            unwritten = True
        else:
            unwritten = False
        with self._lock:
            job.unwritten = unwritten

    def _show(self, job: _Job, shown: Shown) -> Summary:
        """Take a job's state and message; publish its summary where it changed."""
        with self._lock:
            job.current = shown
            record = job.record
        summary = self._summary(record, shown)
        before = job.summary
        if before is None or any(summary[key] != before[key] for key in _CHANGES):
            job.summary = summary
            self._publish(Event("job", summary))
        return summary

    def _publish(self, event: Event) -> None:
        with self._lock:
            listeners = list(self._listeners)
            self._changed.notify_all()
        self._deliver(listeners, event)

    def _deliver(
        self,
        listeners: Sequence[Callable[[Event | None], None]],
        event: Event | None,
    ) -> None:
        for listener in listeners:
            try:
                listener(event)
            except Exception:  # noqa: BLE001 - one listener's fault must not stop others
                traceback.print_exc()

    def _summary(self, record: Record, current: Shown) -> Summary:
        folder = self.store.jobs / record.id
        log_size = _log_size(folder)
        return {
            "id": record.id,
            "run": record.run,
            "name": record.name,
            "project": record.project,
            "app": record.app,
            "words": list(record.words),
            "marks": list(record.marks),
            "location": record.location.get("name"),
            "kind": record.kind,
            "scheduler_id": record.scheduler_id,
            "state": current.state,
            "message": current.message,
            "launched": record.launched,
            "by": record.by,
            "ended": None if record.state is None else record.state.at,
            "log_size": log_size,
            "stop_asked": (folder / "job.stop").exists(),
        }

    def _snapshot(self, job_id: str) -> tuple[Record, Shown]:
        """A job's record and shown state as one atomic read, or a refusal (404)."""
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                raise Refusal(404, f"no job is named {job_id!r}")
            return job.record, job.current

    def _job(self, job_id: str) -> _Job:
        """The job of an id, or a refusal (404)."""
        with self._lock:
            job = self._jobs.get(job_id)
        if job is None:
            raise Refusal(404, f"no job is named {job_id!r}")
        return job


def _busy(
    by: str | None, running: Sequence[Record], under_way: int, at_once: int
) -> str:
    """The sentence of an AI program at its ``at_once``: its jobs, five named.

    Each is named by its id, with ``(runs until stopped)`` where its command is a
    service; past five, ``…`` stands for the rest, and the launches under way
    are counted after them. Above ``at_once`` it names the limit, and how many
    must end before a launch is taken: the count less the limit, plus one.
    """
    named = [
        f"{record.id} (runs until stopped)" if "service" in record.marks else record.id
        for record in running
    ]
    if len(named) > NAMED:
        named = [*named[:NAMED], "…"]
    if under_way:
        named.append(ai.counted(under_way, "launch under way", "launches under way"))
    held = len(running) + under_way
    jobs = (
        "1 job that has not ended" if held == 1 else f"{held} jobs that have not ended"
    )
    if held > at_once:
        return (
            f"{by} has {jobs}, over its limit of {at_once}: {', '.join(named)}; "
            f"stop {held - at_once + 1} with stop_job or wait for them with get_job"
        )
    return (
        f"{by} has {jobs}, its limit: {', '.join(named)}; stop one with stop_job or "
        "wait for one with get_job"
    )


_CHANGES: Final = ("state", "message", "run", "scheduler_id", "stop_asked", "name")
"""What changes a job's summary enough to publish it; a growing log does not."""


def _seen(
    job: _Job, presence: Listed | Gone | Elsewhere | None, now: datetime, wait: float
) -> None:
    """Take what an answer said of a job; None is no answer for it."""
    if presence is None:
        job.presence = Silent(job.answered)
        return
    job.presence = presence
    job.answered = now
    if isinstance(presence, Gone):
        job.gone_since = job.gone_since or now
        job.waited = (now - job.gone_since).total_seconds() >= wait
    else:
        job.gone_since = None
        job.waited = False


def _log_size(folder: Path) -> int:
    """The size of the log in a job's folder, opened as its log is read; else 0."""
    try:
        with read_unfollowed(folder / "job.log") as stream:
            return os.fstat(stream.fileno()).st_size
    except OSError:
        return 0


def _keyed(record: Record) -> _Key:
    """A run's key as the jobs keep it: who launched the run, and its key."""
    return record.by, record.key


def _renew(
    job: _Job, record: Record, now: datetime, writes: list[str], reached: Reached
) -> None:
    """Make a job its new run's: what was known of the earlier run is dropped.

    ``writes`` are the new run's output paths, ``reached`` those paths as they
    were looked up on disk.
    """
    job.record = record
    job.writes = writes
    job.reached = reached
    job.answered = now
    job.current = job.last = STARTING
    job.presence = job.gone_since = job.term_at = None
    job.waited = job.unstarted = job.stop_done = job.killed = job.unwritten = False
    job.kept = False


def _identified(record: Record, run: Run) -> Record:
    """A record without a scheduler id, with the one its run's start line names.

    A server stopped between a submission and the record's write leaves the id
    in the run's ``started`` line alone, which the script writes when it starts,
    before or after the next server reads the record.
    """
    named = None if run.started is None else run.started.scheduler_id
    if record.scheduler_id is not None or named is None:
        return record
    return record.model_copy(update={"scheduler_id": named})


def _places(jobs: Path, record: Record) -> dict[str, str]:
    """A job's folder and each ``Output()`` path, by the name of its place."""
    found = {"job": str(jobs / record.id)}
    found |= {f"output:{key}": path for key, path in record.outputs.items()}
    return found


def _running_at(record: Record) -> str:
    """Where a job runs, as a delete's note names it."""
    kind = record.kind
    if kind == "ssh":
        return str(record.location.get("host"))
    if kind == "slurm":
        return f"Slurm job {record.scheduler_id}"
    if kind == "pbs":
        return f"PBS job {record.scheduler_id}"
    return "this machine"


def _version(version: str | None) -> str:
    return version or "without a version"


def _canonical(document: JsonValue) -> str:
    """A JSON document as one text, whatever the order of its keys."""
    return json.dumps(document, sort_keys=True)


def _changed(name: str, saved: Location, changes: dict[str, JsonValue]) -> Location:
    """A saved location's settings with one job's changes merged over them.

    Raises:
        Refusal: The changes change the kind, or do not fit it (400).
    """
    if "kind" in changes:
        raise Refusal(400, f"location {name}: kind is not changed for one job")
    try:
        return type(saved).model_validate(saved.model_dump() | changes)
    except ValidationError as error:
        raise Refusal(400, f"location {name}: {joined(error)}") from None


def _refuse_moved(
    request: Launch, recorded: Location, project: Project, job_id: str
) -> None:
    """Refuse an AI program's run again where the project moved its job's location.

    The project, as it is saved now, must hold a location of the recorded name
    whose kind and command lines (``COMMAND_LINES``) are the recorded
    location's.

    Raises:
        Refusal: The location is gone (404), or its kind or command lines
            differ (403).
    """
    name = request.location
    saved = project.locations.get(name)
    if saved is None:
        msg = (
            f"project {request.project} has no location named {name!r} now, where "
            f"job {job_id} ran; {PERSON_AGAIN}"
        )
        raise Refusal(404, msg)
    held = recorded.model_dump(mode="json")
    now = saved.model_dump(mode="json")
    differ = [
        said for key, said in COMMAND_LINES.items() if held.get(key) != now.get(key)
    ]
    if differ:
        msg = (
            f"job {job_id} ran at location {name} with {' and '.join(differ)} other "
            f"than project {request.project} saves for it now; {PERSON_AGAIN}"
        )
        raise Refusal(403, msg)


def _refuse_changes(name: str, kind: str, changes: dict[str, JsonValue]) -> None:
    """Refuse an AI program's changes of a location, of a kind, for one job.

    Only the resources of a Slurm or PBS location change, ``null`` clearing
    one; a partition is one plain name (``PARTITION``) and memory is in the
    scheduler's own form (``MEMORY``), each matched whole, so that neither
    carries another resource or option. A value of another type is left to
    the location's model.

    Raises:
        Refusal: Another key, or another kind of location (403); a partition
            or memory in another form (400).
    """
    if not changes:
        return
    if kind not in MEMORY or any(key not in RESOURCES for key in changes):
        raise Refusal(403, f"location {name}: {RESOURCES_ONLY}")
    partition = changes.get("partition")
    if isinstance(partition, str) and not PARTITION.fullmatch(partition):
        msg = (
            f"location {name}: partition: an AI program gives one name of letters, "
            "digits, '_', '.' and '-', not starting with '-'"
        )
        raise Refusal(400, msg)
    memory, said = MEMORY[kind]
    mem = changes.get("mem")
    if isinstance(mem, str) and not memory.fullmatch(mem):
        raise Refusal(400, f"location {name}: mem: an AI program gives {said}")


def _unwritable(error: OSError) -> Refusal:
    return Refusal(500, f"the job's folder cannot be written: {error.strerror}")


def _refuse_binds(engine: str, places: Sequence[str]) -> None:
    """Refuse container bind paths holding a separator ``engine`` splits on."""
    told = [
        f"{engine} cannot bind {place} because it holds {mark!r}"
        for place in dict.fromkeys(places)
        if (mark := bad_bind(engine, place)) is not None
    ]
    if told:
        raise Refusal(400, "; ".join(told))


def _tailed(raw: str, start: int, end: int, lines: int, most: int) -> tuple[int, str]:
    """The last lines of a ``surrogateescape`` log piece and their byte offset."""
    if start > 0 and "\n" in raw:
        raw = raw.split("\n", 1)[1]
    parts = raw.split("\n")
    kept = [f"{part}\n" for part in parts[:-1]]
    if parts[-1]:
        kept.append(parts[-1])
    kept = kept[-lines:]
    taken: list[str] = []
    count = 0
    for part in reversed(kept):
        if count + len(part) > most:
            break
        taken.append(part)
        count += len(part)
    if kept and not taken:
        taken = [kept[-1][-most:]]
    found = "".join(reversed(taken)).encode("utf-8", "surrogateescape")
    return end - len(found), found.decode("utf-8", "replace")


def _contain(
    description: Description,
    given: JsonValue,
    folder: Path | None,
    roots: Sequence[str],
) -> None:
    """Refuse an ``Output()`` path a container would write where nothing sees it.

    Every path ``overwrite.output_paths`` finds — lists, alias paths and root
    models included — must lie inside the job's folder or one of the project's
    roots, lexically and as it is given: a container sees those alone,
    ``overwrite.WRITTEN`` apart. A path that holds a ``~`` at its start or a
    variable is refused: the tool would expand it inside the container, with
    the container's home and environment, where it leads to no folder that
    outlives the job. ``$PWD`` at a path's start is the job's folder and is
    read as that folder (``overwrite.from_folder``), so a path that leaves
    it from there is judged where it lies. A launched job has no folder
    yet, so a relative path is inside it unless it climbs out of it with
    ``..``.
    """
    places = [
        overwrite.normalised(place)
        for place in (*roots, *([] if folder is None else [str(folder)]))
    ]
    base = Path() if folder is None else folder
    told: list[str] = []
    for found in overwrite.output_paths(description, given):
        if found.value in overwrite.WRITTEN:
            continue
        here = overwrite.from_folder(found.value)
        if here.startswith("~") or "$" in here:
            told.append(
                f"{found.key}: {found.value} holds a ~ or a variable, which the "
                "tool would expand inside the container, where it leads to no "
                "folder the job keeps; write the path out"
            )
            continue
        path = overwrite.normalised(os.path.join(base, here))  # noqa: PTH118 - an absolute value stays
        if not _inside(path, places):
            told.append(
                f"{found.key}: {path} is outside the job's folder and the "
                "project's roots, which is all a container sees"
            )
    if told:
        raise Refusal(400, "; ".join(told))


def _inside(path: str, places: Sequence[str]) -> bool:
    """Whether a path lies inside one of the places; a relative one, inside its own."""
    if not os.path.isabs(path):  # noqa: PTH117 - a path as text, compared as text
        return path != os.pardir and not path.startswith(f"{os.pardir}{os.sep}")
    return any(os.path.commonpath([path, place]) == place for place in places)


def _replacing(
    request: Launch,
    found: list[Replaced],
    *,
    again: bool,
    by: str | None,
    allowed: bool,
) -> Refusal:
    """The refusal of a launch, or a run again, that would replace what is found.

    409 to the person, and to an AI program in a project that allows it what is
    destructive (``allowed``); 403 to an AI program in one that does not.
    """
    what = "run again" if again else "launch"
    said = f"the {what} would replace what is there: " + "; ".join(
        each["said"] for each in found
    )
    if by is None:
        return Refusal(409, said, replaced=found)
    tool = "run_job_again" if again else "launch_job"
    if allowed:
        msg = f"{said}; {tool} with overwrite: true replaces it"
        return Refusal(409, msg, replaced=found)
    msg = (
        f"{said}; AI programs may not replace what exists in project "
        f"{request.project} until a person allows it in the project's settings"
    )
    if again:
        msg = f"{msg}; launch_job launches a new job with the settings get_job gives"
    return Refusal(403, msg, replaced=found)


def _written(description: Description, given: JsonValue, folder: Path) -> list[str]:
    """Every ``Output()`` path a run writes, a list's paths included.

    Each joined to the job's folder where relative, and normalised; each also
    where a tool may read it otherwise, as a launch's own paths are looked at
    (``overwrite.readings``).
    """
    return [
        os.path.normpath(os.path.join(folder, value))  # noqa: PTH118 - an absolute value stays
        for found in overwrite.output_paths(description, given)
        for value in (found.value, *overwrite.readings(found.value))
    ]


def _writer(job_id: str, paths: Sequence[str]) -> Writer:
    """A job that has not ended, as a writer of its output paths."""
    return Writer(f"job {job_id}, which has not ended", paths)


def _looked_up(
    job_id: str, description: Description, given: JsonValue, folder: Path
) -> tuple[list[str], Reached]:
    """A run's output paths, and those paths as they are looked up on disk now."""
    writes = _written(description, given, folder)
    return writes, overwrite.reached(_writer(job_id, writes))


def _reached(jobs: Path, job: _Job) -> Reached:
    """What a job writes, its paths looked up on disk now."""
    record = job.record
    paths = _recorded(jobs / record.id, record) if job.writes is None else job.writes
    return overwrite.reached(_writer(record.id, paths))


def _recorded(folder: Path, record: Record) -> list[str]:
    """The paths a job read at the server's start writes, from its record.

    Each output path its record holds, and each other reading of it
    (``overwrite.readings``): one that lies in the job's folder is read from
    the folder on, as the value it was given, such as ``~/out`` recorded as
    ``<folder>/~/out``.
    """
    found: list[str] = []
    for path in record.outputs.values():
        given = os.path.relpath(path, folder) if _inside(path, [str(folder)]) else path
        found.append(path)
        found.extend(
            os.path.normpath(os.path.join(folder, reading))  # noqa: PTH118 - an absolute reading stays
            for reading in overwrite.readings(given)
        )
    return found


def outputs(description: Description, given: JsonValue, folder: Path) -> dict[str, str]:
    """Each ``Output()`` setting's path, by the dotted path of its first keys.

    The value given under its first matching key, else the setting's schema
    default, where it is a text; joined to the job's folder where relative, and
    normalised. A list of paths is not one path, and is left out, as is a
    setting read only through an alias path. A setting's keys list its names
    before its alias paths, so where one is given under a name and under an
    alias path declared before it, the path named here is not the one
    pydantic reads; the checks of what a launch writes judge both.
    """
    found: dict[str, str] = {}
    for output in overwrite.output_paths(description, given):
        if output.recorded:
            found.setdefault(
                output.key,
                os.path.normpath(os.path.join(folder, output.value)),  # noqa: PTH118 - an absolute value stays
            )
    return found
