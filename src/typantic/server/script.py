"""A job's script, ``job.sh``: what ``/bin/sh`` runs for one run of a job.

Every text that varies is quoted for the shell, and every text that varies
inside a ``printf`` is an argument, never part of the format. What differs
between run locations are the script's ``Parts``.
"""

import os
import shlex
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Final, NamedTuple

from .._names import PACKAGE
from ..entry import RESULT

if TYPE_CHECKING:  # pragma: no cover - read by type checkers, never run
    from ..description import Setting

ENTERED: Final = 97
"""The status of a script that cannot enter the job's folder; it wrote nothing."""

FENCED: Final = 98
"""The status of a script whose run ``job.run`` does not hold; it wrote nothing."""

NOT_RUN: Final = 99
"""The status of a script that wrote a ``not-run`` line."""

SETTINGS: Final = "job.settings.json"
"""The file the tool reads its settings from, in the job's folder."""

RESULT_FILE: Final = "job.result.json"
"""The file the tool writes its result to, in the job's folder."""

DATE: Final = "job_date"
"""The script's variable for the path of ``date``, taken before the setup runs:
a setup line that replaces ``PATH`` then leaves the script its clock."""

_NOW: Final = f'"$("${DATE}" -u +%Y-%m-%dT%H:%M:%SZ)"'
"""The time, in UTC, as an argument of ``printf``."""

SETUP_LINE: Final = "job_setup_line"
"""The script's variable for the setup line that runs; empty outside the setup."""

STOPS: Final = ("TERM", "INT", "HUP")
"""The signals that end a script during its setup as a stop, not a failed line."""


class Parts(NamedTuple):
    """What a run location puts into the script.

    The scheduler's directives and the variable that holds its id of the job (None
    elsewhere), the commands that ask the tool for its version and run it, and the
    lines of shell the script runs before them, in its own shell.
    """

    directives: list[str]
    variable: str | None
    version: str
    command: str
    setup: tuple[str, ...] = ()


def direct(
    folder: Path, program: str, words: Sequence[str], setup: Sequence[str] = ()
) -> Parts:
    """The parts of a script that runs the tool's program itself, as this machine.

    ``setup`` are the lines of shell it runs first.
    """
    result = f"{RESULT}={shlex.quote(str(folder / RESULT_FILE))}"
    command = shlex.join([program, *words, "--config", SETTINGS])
    return Parts(
        directives=[],
        variable=None,
        version=f"{shlex.quote(program)} --version",
        command=f"{result} {command}",
        setup=tuple(setup),
    )


def bad_bind(engine: str, place: str) -> str | None:
    """The separator character a container engine splits a bind path on; else None."""
    forbidden = ":," if engine == "apptainer" else ":"
    for mark in forbidden:
        if mark in place:
            return mark
    return None


def contained(  # noqa: PLR0913 - a container's commands are made of each of these
    folder: Path,
    run: int,
    tool: Sequence[str],
    *,
    engine: str,
    image: str,
    roots: Sequence[str],
    secret: Sequence[str],
) -> Parts:
    """The parts of a script that runs the tool in a container on this machine.

    The job's folder is its working folder, and each of the project's roots is
    bound at its own path beside it without duplicates. docker and podman run
    it as the server's user, behind an init that passes TERM on to the tool,
    and pass in the result's variable and those of the secret settings;
    apptainer is told not to bind the account's home folder, which it does
    by itself, so that it too holds only those folders. It passes the
    environment by itself and receives the result's variable through
    ``APPTAINERENV_<RESULT>`` so commas in the path are never split.
    """
    places = list(dict.fromkeys([str(folder), *roots]))
    for place in places:
        if (mark := bad_bind(engine, place)) is not None:
            msg = f"{engine} cannot bind path holding {mark!r}: {place}"
            raise ValueError(msg)
    result = f"{RESULT}={folder / RESULT_FILE}"
    if engine == "apptainer":
        start = ["apptainer", "exec", "--no-home"]
        named: list[str] = []
        binds = [word for place in places for word in ("--bind", place)]
        shared = [*binds, "--pwd", str(folder)]
        passed: list[str] = []
    else:
        start = [engine, "run", "--rm", "--init"]
        named = ["--name", container_name(folder.name, run)]
        user = (
            ["--userns=keep-id"]
            if engine == "podman"
            else ["--user", f"{os.getuid()}:{os.getgid()}"]
        )
        binds = [word for place in places for word in ("-v", f"{place}:{place}")]
        shared = [*user, *binds, "-w", str(folder)]
        passed = [word for variable in (result, *secret) for word in ("-e", variable)]
    version = shlex.join([*start, *shared, image, tool[0], "--version"])
    command = shlex.join(
        [*start, *named, *shared, *passed, image, *tool, "--config", SETTINGS]
    )
    if engine == "apptainer":
        env = f"APPTAINERENV_{RESULT}={shlex.quote(str(folder / RESULT_FILE))}"
        command = f"{env} {command}"
    return Parts(
        directives=[],
        variable=None,
        version=version,
        command=command,
    )


def container_name(job_id: str, run: int) -> str:
    """The name of the container of one run of a job, for docker and podman."""
    return f"{PACKAGE}-{job_id}-{run}"


def variables(settings: dict[str, "Setting"]) -> tuple[list[str], list[str]]:
    """The variables settings are read from, at any depth: plain ones, then secret.

    Each is the variable of a setting's ``Hint``, through the settings of the
    nested models gone into; each list is sorted, without repeats.
    """
    plain: set[str] = set()
    secret: set[str] = set()
    for setting, variable in _hinted(settings):
        (secret if setting["secret"] else plain).add(variable)
    return sorted(plain), sorted(secret)


def _hinted(settings: dict[str, "Setting"]) -> Iterator[tuple["Setting", str]]:
    for setting in settings.values():
        hint = setting["hint"]
        if hint is not None and hint["envvar"]:
            yield setting, hint["envvar"]
        if setting["settings"] is not None:
            yield from _hinted(setting["settings"])


def script(
    folder: Path,
    run: int,
    parts: Parts,
    *,
    unset: Sequence[str],
    expected: str,
) -> str:
    """The text of the script of one run of a job.

    ``unset`` are the variables of every setting that is not secret, unset before
    the tool runs, since a variable beats the settings file; ``expected`` is the
    last line the tool's ``--version`` must print. The lines of ``parts.setup``
    run once the run's start is written, before the variables are unset and the
    tool is asked for its version; the script then enters the job's folder again.
    """
    said = f'{shlex.quote(expected)} "$said"'
    enter = f"cd {shlex.quote(str(folder))} || exit {ENTERED}"
    started = f'{_NOW} "$(uname -n)" "$$"'
    if parts.variable is None:
        start = f"printf 'started {run} %s %s %s\\n' {started}"
    else:
        start = f"printf 'started {run} %s %s %s %s\\n' {started} \"${parts.variable}\""
    lines = [
        "#!/bin/sh",
        *parts.directives,
        enter,
        f'[ "$(cat job.run 2>/dev/null)" = {run} ] || exit {FENCED}',
        "exec </dev/null >>job.log 2>&1",
        f"{DATE}=$(command -v date)",
        "if [ -e job.stop ]; then",
        f"  printf 'not-run {run} %s stopped before it started\\n' {_NOW} >>job.status",
        f"  exit {NOT_RUN}",
        "fi",
        f"{start} >>job.status",
        *_set_up(folder, run, parts.setup, enter),
        *_unset(run, unset),
        f"if ! said=$({parts.version}); then",
        '  [ -z "$said" ] || printf \'%s\\n\' "$said"',
        (
            f"  printf 'not-run {run} %s the tool did not start here; see the log\\n' "
            f"{_NOW} >>job.status"
        ),
        f"  exit {NOT_RUN}",
        "fi",
        "said=${said##*\n}",
        f'if [ "$said" != {shlex.quote(expected)} ]; then',
        (
            "  printf 'error: this job was prepared for %s; here the tool says: %s\\n' "
            f"{said}"
        ),
        (
            f"  printf 'not-run {run} %s prepared for %s; here: %s\\n' {_NOW} {said} "
            ">>job.status"
        ),
        f"  exit {NOT_RUN}",
        "fi",
        "trap : TERM INT",
        parts.command,
        "s=$?",
        f"printf 'ended {run} %s %s\\n' {_NOW} \"$s\" >>job.status",
        'exit "$s"',
    ]
    return "".join(f"{line}\n" for line in lines)


def _unset(run: int, names: Sequence[str]) -> list[str]:
    """The line that unsets the settings' variables; none where there are none.

    A variable a setup line marked read-only cannot be unset, and would beat
    the settings file: the job is then written as ``not-run``. ``command``
    keeps the shell from ending at the failed ``unset`` itself.
    """
    if not names:
        return []
    refused = (
        f"printf 'not-run {run} %s a setup line made a variable of the settings "
        f"read-only; see the log\\n' {_NOW} >>job.status; exit {NOT_RUN}"
    )
    quoted = " ".join(shlex.quote(name) for name in names)
    return [f"command unset {quoted} || {{ {refused}; }}"]


def _set_up(folder: Path, run: int, setup: Sequence[str], enter: str) -> Iterator[str]:
    """Each line of shell run by itself, a failure of it written as ``not-run``.

    ``SETUP_LINE`` holds the number of the line that runs (counted from 1) and
    is empty outside the setup. ``command eval`` runs each line on its own
    line, so that ``set -e``, ``set -u``, sourced scripts and ``exit`` behave
    as typed; an unfinished line fails by itself too. A line that ends with a
    status other than 0 is written as ``not-run``, naming it, into the job's
    own ``job.status`` path, and the script exits with ``NOT_RUN``. One
    ``EXIT`` trap, set before the first line, writes the same where a line
    ends the shell itself. It is never set again, so a trap a line sets for
    ``EXIT`` stays in force to the script's end; from then on a line that ends
    the shell itself leaves no status line. A TERM, INT or HUP during the
    setup empties ``SETUP_LINE`` and ends the script by that signal, so that
    a stop is no failed line also where the shell runs its ``EXIT`` trap on a
    signal. The shell acts on such a signal when the command it waits for
    ends, which the same signal ends at once; a signal that meets a line's
    command in the instant the shell starts it is the one case where the
    command runs on, and the script then ends when that command does. After
    the last line the three signals are as they were, ``set
    +eu`` clears shell-exit flags the setup may have enabled, and ``enter``
    enters the job's folder again so the tool runs there whatever folder a
    line went into.
    """
    if not setup:
        return
    status = shlex.quote(str(folder / "job.status"))
    failed = (
        f"set +e; printf 'not-run {run} %s setup line %s failed; see the log\\n' "
        f'{_NOW} "${SETUP_LINE}" >>{status}'
    )
    at_exit = f'[ -z "${SETUP_LINE}" ] || {{ {failed}; exit {NOT_RUN}; }}'
    yield f"{SETUP_LINE}="
    yield f"trap {shlex.quote(at_exit)} EXIT"
    for name in STOPS:
        stopped = f'{SETUP_LINE}=; trap - {name}; kill -s {name} "$$"'
        yield f"trap {shlex.quote(stopped)} {name}"
    for number, line in enumerate(setup, start=1):
        yield f"{SETUP_LINE}={number}"
        yield f"command eval {shlex.quote(line)}"
        yield f"[ $? -eq 0 ] || {{ {failed}; {SETUP_LINE}=; exit {NOT_RUN}; }}"
    yield f"{SETUP_LINE}="
    yield f"trap - {' '.join(STOPS)}"
    yield "set +eu"
    yield enter
