"""The AI programs a person adds by name, each with its two limits.

``ai.json`` in the store holds each AI program by its name, with how many jobs
it may launch in any 60 seconds, how many of its jobs may not have ended at one
time, the day it was added, in UTC, and a tag of 16 hex digits made anew at each
add; it holds nothing secret. The key of an AI program's address is worked out
from the tag and a secret of the server's start (``key``), and kept nowhere. It
is read
whole and written whole, as the project files are, readable by its owner
alone, and every write takes the lock on ``ai.lock`` beside it, so that two
writers at the same moment lose no change. The server reads the file again
each time it needs it.

The commands ``ai add``, ``ai list`` and ``ai remove`` work with and without a
server on the store, and take a store only where its folder is the account's
own and closed to other accounts' writes and what they read at its top is the
account's own, checked before they read or write anything, and by ``ai add``
again once it has made or found the folder; a refusal writes one line
``error: <message>`` on standard error and exits with status 1, as ``serve``
does. The page lists the AI
programs, changes their limits and removes them through the server's routes,
with the same functions. ``ai add`` prints, after its
sentence, what an AI program does and what it may not (``ai_tools.ABLE``,
which the page shows too), then the line to give the AI program as its MCP
server, ``mcp NAME`` by
the console script's full path, on this machine and from another one over
ssh, the command that gives each line to Claude Code, as an example, and a
last line that says where the AI program's own address is shown:
only the running server knows its key.
"""

import base64
import contextlib
import fcntl
import hmac
import json
import os
import secrets
import shlex
import sys
import textwrap
from collections.abc import Callable, Iterator, Sequence
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Annotated, Final, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .._names import SCRIPT, STORE
from ..entry import write_whole
from . import CALLER, HIGHEST, AiAdd, AiList, AiRemove, private
from .ai_tools import ABLE
from .states import TIME, read
from .store import Record, Store, joined, opened_without_link, read_json
from .tools import Refusal

FILE: Final = "ai.json"
"""The file in the store that holds the AI programs."""

LOCK: Final = "ai.lock"
"""The file in the store whose lock every write of ``FILE`` takes."""

TAG: Final = r"^[0-9a-f]{16}$"
"""An entry's tag: 16 hex digits, made anew at each add."""

GAP: Final = "   "
"""What stands between two columns of ``ai list``."""

NO_JSON: Final = "no JSON document"
"""Why a file that holds no JSON, or no UTF-8, cannot be read."""

SSH: Final = "ssh -T -o BatchMode=yes -o ConnectTimeout=10 -o ServerAliveInterval=30"
"""How the line from another machine starts: no terminal, which would mangle
MCP's messages; no question asked, so that a login that needs one fails at
once; at most 10 s to connect; and every 30 s a word to the far side, so that a
dead connection is seen."""


WIDTH: Final = 79
"""The columns at which ``ai add`` wraps what an AI program does and may not."""

CLAUDE_CODE: Final = f"claude mcp add --scope user {SCRIPT} --"
"""How the command that gives Claude Code a line starts: for every project of
the person's, under the package's name."""


class Program(BaseModel):
    """An AI program's entry: its two limits, the day it was added, its tag.

    Each limit is a whole number from 1 to ``HIGHEST``; a file that holds
    another cannot be read. The day is in UTC. The tag is not secret: a name
    removed and added again gets a new one, and so a new key.
    """

    model_config = ConfigDict(extra="forbid")

    per_minute: Annotated[int, Field(ge=1, le=HIGHEST)]
    at_once: Annotated[int, Field(ge=1, le=HIGHEST)]
    added: date
    tag: Annotated[str, Field(pattern=TAG)]


class Programs(BaseModel):
    """What ``ai.json`` holds: every AI program by its name."""

    model_config = ConfigDict(extra="forbid")

    format: Literal[1]
    programs: dict[Annotated[str, Field(pattern=CALLER)], Program]


class Unreadable(Exception):  # noqa: N818 - a file that cannot be read
    """``ai.json`` holds no such document; its message is why."""


def read_programs(store: Store) -> dict[str, Program]:
    """Every AI program of a store, by its name; none where there is no file.

    A link, a pipe or any other file that is not a regular file cannot be read.

    Raises:
        Unreadable: The file cannot be read as its shape.
    """
    file = store.root / FILE
    try:
        document = read_json(file)
    except FileNotFoundError:
        return {}
    except OSError as error:
        raise Unreadable(error.strerror or type(error).__name__) from None
    except (ValueError, RecursionError):
        raise Unreadable(NO_JSON) from None
    try:
        return Programs.model_validate(document).programs
    except ValidationError as error:
        raise Unreadable(joined(error)) from None


def held(store: Store) -> dict[str, Program]:
    """Every AI program of a store, by its name; none where there is no file.

    Raises:
        Refusal: The file cannot be read as its shape (409).
    """
    try:
        return read_programs(store)
    except Unreadable as unreadable:
        msg = f"{store.root / FILE} cannot be read: {unreadable}"
        raise Refusal(409, msg) from None


def known(store: Store) -> dict[str, Program]:
    """Every AI program the server knows: none where the file cannot be read."""
    try:
        return read_programs(store)
    except Unreadable:
        return {}


def problem(store: Store) -> str | None:
    """Why ``ai.json`` cannot be read; None where it can, or is not there."""
    try:
        read_programs(store)
    except Unreadable as unreadable:
        return str(unreadable)
    return None


def add(  # noqa: PLR0913 - the entry's parts, given by its command
    store: Store, name: str, *, per_minute: int, at_once: int, today: date, tag: str
) -> Program:
    """Add an AI program, making the store where it is missing; its entry.

    ``today`` and ``tag`` are given by the command, which makes them. The
    store's folder is judged once it is made or found, before anything is made
    in it (``_own``), and a name that then holds no folder refuses.

    Raises:
        Refusal: The name is taken (409), or a folder cannot be made, or the
            store's folder is refused (403), or the file cannot be read,
            locked or written.
    """

    def added(programs: dict[str, Program]) -> Program:
        if name in programs:
            msg = (
                f"the AI program {name} is added already; its limits are changed "
                "in the page"
            )
            raise Refusal(409, msg)
        programs[name] = Program(
            per_minute=per_minute, at_once=at_once, added=today, tag=tag
        )
        return programs[name]

    _make_folders(store.root)
    _own(store, made=True)
    return _change(store, added, require_store=True)


def remove(store: Store, name: str) -> None:
    """Remove an AI program; the jobs it launched stay as they are.

    Raises:
        Refusal: No AI program is named so (404), or the file cannot be read,
            locked or written.
    """

    def removed(programs: dict[str, Program]) -> None:
        if programs.pop(name, None) is None:
            raise _unknown(name)

    _change(store, removed)


def limit(store: Store, name: str, *, per_minute: int, at_once: int) -> Program:
    """Replace an AI program's two limits and keep its day and tag; its entry.

    The page's Tools is its writer. The entry is made through ``Program``, so
    that a limit below 1 or above ``HIGHEST`` is refused before anything is
    written: a file that held one could not be read, and every AI program
    would be unknown.

    Raises:
        Refusal: No AI program is named so (404), a limit is refused (400),
            or the file cannot be read, locked or written.
    """

    def limited(programs: dict[str, Program]) -> Program:
        entry = programs.get(name)
        if entry is None:
            raise _unknown(name)
        try:
            programs[name] = Program(
                per_minute=per_minute,
                at_once=at_once,
                added=entry.added,
                tag=entry.tag,
            )
        except ValidationError as error:
            raise Refusal(400, joined(error)) from None
        return programs[name]

    return _change(store, limited)


def key(secret: bytes, name: str, tag: str) -> str:
    """The key of an AI program's address at a start: 24 URL-safe characters.

    It is the first 18 bytes of HMAC-SHA256 of the start's secret over the
    name and the tag, in URL-safe base64: the same for the same three, another
    at a new start, and another for a name added again.
    """
    digest = hmac.digest(secret, f"{name}\0{tag}".encode(), "sha256")[:18]
    return base64.urlsafe_b64encode(digest).decode()


def _change[T](
    store: Store,
    changed: Callable[[dict[str, Program]], T],
    *,
    require_store: bool = False,
) -> T:
    """Read the programs under the lock, change them, and write them whole.

    Without ``require_store``, a store that is not there holds no AI program,
    and nothing is made for it.

    Raises:
        Refusal: The file cannot be read (409), locked or written (500), or
            ``changed`` refuses.
    """
    if not require_store and not store.root.is_dir():
        return changed({})
    file = store.root / FILE
    with _locked(store.root / LOCK):
        programs = held(store)
        made = changed(programs)
        kept = Programs(format=1, programs=dict(sorted(programs.items())))
        text = (
            f"{json.dumps(kept.model_dump(mode='json'), indent=2, allow_nan=False)}\n"
        )
        try:
            write_whole(text, file)
        except OSError as error:
            msg = f"{file} cannot be written: {error.strerror}"
            raise Refusal(500, msg) from None
    return made


@contextlib.contextmanager
def _locked(file: Path) -> Iterator[None]:
    """Hold the lock on a file while the context lasts; its descriptor is closed.

    A link at its name is replaced by the file, never followed.

    Raises:
        Refusal: The file cannot be opened or locked (500).
    """
    try:
        held = opened_without_link(file)
    except OSError as error:
        raise Refusal(500, f"{file} cannot be opened: {error.strerror}") from None
    try:
        try:
            fcntl.flock(held, fcntl.LOCK_EX)
        except OSError as error:
            raise Refusal(500, f"{file} cannot be locked: {error.strerror}") from None
        yield
    finally:
        os.close(held)


def _make_folders(root: Path) -> None:
    """Make the store and its missing parents, each with mode 0700.

    A folder that another command made meanwhile is taken as made.

    Raises:
        Refusal: A folder cannot be made, or its path is there and is no
            folder (500).
    """
    for folder in (*reversed(root.parents), root):
        if folder.is_dir():
            continue
        try:
            folder.mkdir(mode=0o700, exist_ok=True)
        except OSError as error:
            raise Refusal(500, f"{folder} cannot be made: {error.strerror}") from None


def _unknown(name: str) -> Refusal:
    return Refusal(404, f"no AI program is named {name!r}")


def _own(store: Store, *, made: bool = False) -> None:
    """Refuse a store another account can replace or has written, before any work.

    With ``made``, once the store was made or found, a name that holds no
    folder is refused too.

    Raises:
        Refusal: A link on the way to it or the folder is another account's,
            others can write the folder, what is read at its top is another
            account's, or, with ``made``, its name holds no folder (403).
    """
    refused = private.refused_store(store.root, made=made)
    if refused is not None:
        raise Refusal(403, refused)


def store_of(folder: Path) -> Store:
    """The store of a folder as given: ``~`` expanded, absolute and normalised."""
    return Store(private.store_root(folder))


def listing(store: Store, now: datetime) -> list[str]:
    """The lines of ``ai list``: one per AI program, by name, in columns.

    Each line holds the name, the limits, the day it was added, and when it last
    launched a job, read from the jobs' records and told in the machine's own
    time zone: ``today HH:MM``, else the day, with its year where it is not this
    year's; ``never launched a job`` where none of the records names it. With
    none added, one line says how to add one.

    Raises:
        Refusal: The file or the jobs' folder cannot be read (409).
    """
    programs = held(store)
    if not programs:
        return [f"No AI program is added; add one with {SCRIPT} ai add NAME."]
    records = _records(store)
    today = now.astimezone().date()
    rows = [
        (
            name,
            f"{program.per_minute} a minute, {program.at_once} not ended",
            f"added {_day(program.added, today)}",
            _last(records, name, today),
        )
        for name, program in sorted(programs.items())
    ]
    widths = [max(len(row[column]) for row in rows) for column in range(3)]
    return [
        GAP.join([*(row[column].ljust(widths[column]) for column in range(3)), row[3]])
        for row in rows
    ]


def added_line(name: str, program: Program) -> str:
    """What ``ai add`` prints."""
    launches = counted(program.per_minute, "launch", "launches")
    jobs = counted(program.at_once, "job", "jobs")
    return (
        f"Added the AI program {name}: at most {launches} a minute, {jobs} not yet "
        "ended."
    )


def able_lines() -> list[str]:
    """What ``ai add`` prints after its sentence: what an AI program does and may not.

    Each of the two sentences (``ABLE``) is wrapped at ``WIDTH`` columns.
    """
    return [
        line
        for sentence in ABLE
        for line in textwrap.wrap(
            sentence, WIDTH, break_long_words=False, break_on_hyphens=False
        )
    ]


def given_lines(
    name: str, store: Path, *, script: Path, user: str, host: str
) -> list[str]:
    """The lines ``ai add`` prints after its sentence: what to give the AI program.

    Then the command that gives Claude Code each line, as the one example of
    an AI program; the line follows ``--`` as it is printed, quoted for the
    shell that runs the command. The last says where its own address is shown,
    the page's Tools, since no command knows its key.

    The line runs ``mcp NAME`` by the console script's full path, with
    ``--store`` where the store is not the usual one; from another machine, it
    is run over ssh as the person on this machine. Each path is quoted for a
    shell. The person's shell takes one level of quoting away and ssh joins
    the words it is given for the far side's shell, so where a word needed
    quoting, the command is quoted once more as a whole in the ssh line, and
    arrives as this machine's line reads.
    """
    words = [str(script), "mcp", name]
    try:
        default: Path | None = private.store_root(Path(f"~/{STORE}"))
    except RuntimeError:
        default = None
    if store != default:
        words += ["--store", str(store)]
    line = shlex.join(words)
    far = (
        line if all(shlex.quote(word) == word for word in words) else shlex.quote(line)
    )
    remote = f"{SSH} {user}@{host} {far}"
    return [
        f"Give {name} this line as its MCP server.",
        "  On this machine:",
        f"    {line}",
        "  From another machine:",
        f"    {remote}",
        "In Claude Code, for example, one command gives it the line.",
        "  On this machine:",
        f"    {CLAUDE_CODE} {line}",
        "  From another machine:",
        f"    {CLAUDE_CODE} {remote}",
        (
            f"Or give {name} its own address: the page's Tools shows it while the "
            "server runs."
        ),
    ]


def console_script() -> Path:
    """The console script by its full path, as this process was started.

    ``sys.argv[0]`` made absolute, not resolved, where its file is named
    ``SCRIPT`` and is there; else the file ``SCRIPT`` beside
    ``sys.executable``.
    """
    started = Path(sys.argv[0]).absolute()
    if started.name == SCRIPT and started.exists():
        return started
    return Path(sys.executable).parent / SCRIPT


def removed_line(name: str, running: int) -> str:
    """What ``ai remove`` prints, with how many of its jobs have not ended."""
    said = f"Removed the AI program {name}."
    if running == 1:
        return f"{said} Its 1 job that has not ended goes on; stop it on Jobs."
    if running:
        return (
            f"{said} Its {running} jobs that have not ended go on; stop them on Jobs."
        )
    return said


def not_ended(store: Store, name: str) -> int:
    """How many jobs whose current run an AI program launched have not ended.

    A job has ended where its record holds its final state, or its run's end
    line is in its ``job.status``.

    Raises:
        Refusal: The jobs' folder cannot be read (409).
    """
    return sum(
        record.by == name
        and record.state is None
        and read(store.jobs / record.id, record.run).end is None
        for record in _records(store)
    )


def _records(store: Store) -> Sequence[Record]:
    """Every job's record; none where the store has no jobs' folder.

    Raises:
        Refusal: The jobs' folder cannot be read (409).
    """
    if not store.jobs.is_dir():
        return []
    try:
        return list(store.read_jobs().jobs.values())
    except OSError as error:
        msg = f"{store.jobs} cannot be read: {error.strerror}"
        raise Refusal(409, msg) from None


def _last(records: Sequence[Record], name: str, today: date) -> str:
    """When an AI program last launched a job, as ``ai list`` tells it.

    The time is told by the machine's own rules for that instant, so that a
    launch on the other side of a change to or from summer time is told as
    ``ls`` tells it.
    """
    times = [at for record in records if record.by == name and (at := launched(record))]
    if not times:
        return "never launched a job"
    last = max(times).astimezone()
    if last.date() == today:
        return f"last launched a job today {last:%H:%M}"
    return f"last launched a job {_day(last.date(), today)}"


def launched(record: Record) -> datetime | None:
    """When a record's run was launched, in UTC; None for a time that does not read."""
    try:
        return datetime.strptime(record.launched, TIME).replace(tzinfo=UTC)
    except ValueError:
        return None


def _day(day: date, today: date) -> str:
    """A day as ``ai list`` tells it: ``20 Nov``, with its year in another year."""
    told = f"{day.day} {day:%b}"
    return told if day.year == today.year else f"{told} {day.year}"


def counted(count: int, one: str, several: str) -> str:
    """A count and its noun, ``one`` for 1 and ``several`` for any other."""
    return f"{count} {one if count == 1 else several}"


def _now() -> datetime:
    return datetime.now(UTC)


def _refused(refusal: Refusal) -> SystemExit:
    """Write a refusal's line on standard error; the exit with status 1."""
    sys.stderr.write(f"error: {refusal.message}\n")
    return SystemExit(1)


def add_command(settings: AiAdd) -> None:
    """``ai add``: add an AI program, say what it may do, and the line to give it.

    The line is printed whether or not a server runs, for this machine as the
    banner's tunnel line names it: the account and the host's name.

    Raises:
        SystemExit: The add is refused (status 1).
    """
    store = store_of(settings.store)
    try:
        _own(store)
        program = add(
            store,
            settings.name,
            per_minute=settings.per_minute,
            at_once=settings.at_once,
            today=_now().date(),
            tag=secrets.token_hex(8),
        )
    except Refusal as refusal:
        raise _refused(refusal) from None
    given = given_lines(
        settings.name,
        store.root,
        script=console_script(),
        user=private.user_name(),
        host=private.host_name(),
    )
    lines = [added_line(settings.name, program), *able_lines(), "", *given]
    sys.stdout.write("".join(f"{line}\n" for line in lines))


def list_command(settings: AiList) -> None:
    """``ai list``: one line per AI program.

    Raises:
        SystemExit: The list is refused (status 1).
    """
    store = store_of(settings.store)
    try:
        _own(store)
        lines = listing(store, _now())
    except Refusal as refusal:
        raise _refused(refusal) from None
    sys.stdout.write("".join(f"{line}\n" for line in lines))


def remove_command(settings: AiRemove) -> None:
    """``ai remove``: remove an AI program; its jobs go on.

    Where its jobs cannot be counted once the removal is written, the first
    sentence is printed, and the count's refusal follows.

    Raises:
        SystemExit: The remove is refused, or its jobs cannot be counted
            (status 1).
    """
    store = store_of(settings.store)
    try:
        _own(store)
        remove(store, settings.name)
    except Refusal as refusal:
        raise _refused(refusal) from None
    try:
        running = not_ended(store, settings.name)
    except Refusal as refusal:
        sys.stdout.write(f"{removed_line(settings.name, 0)}\n")
        sys.stdout.flush()
        raise _refused(refusal) from None
    sys.stdout.write(f"{removed_line(settings.name, running)}\n")
