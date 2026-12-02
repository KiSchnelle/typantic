"""The machine entry: how a program that never imports an app learns about it.

The program runs the app's own script with the environment variable
``VARIABLE`` set to what it asks, and ``ANSWER`` set to the path of the file the
answer is written to:

- ``describe``: the answer is one JSON document: the format version, the app's
  name and version, and one row per command, hidden ones too, with its words,
  help and marks, and the description of its settings, or, where its model
  cannot be described or served or its description holds what JSON cannot write
  (an infinite example, an enum member that is NaN, a path), the error as text,
  so that one broken command does not hide the others. No function is imported.
- ``check``: the program's arguments are a command's words and standard input
  holds what was given, as JSON. The answer is ``{"ok": true, "notices":
  [...]}`` with exit status 0, or ``{"ok": false, "problems": [...]}`` with
  exit status 2. A notice gives where the dropped value was, where the setting
  that decided it is, and the sentence that says why. No function runs.

The answer is written whole to the file ``ANSWER`` names: beside it first, then
renamed into place, so that the program never reads half of one. Nothing is
redirected, and what the tool prints while it is imported, through a logging
handler, from a child process or at exit goes where it goes and never into the
file. Where ``ANSWER`` is not set, or empty, the answer is written to standard
output instead, for a person to read.

Every document is strict JSON, without infinity or NaN, so that a browser can
read it. Anything else asked, words that select no command, input that is no
JSON, and a model that cannot be described or served are answered with
``{"error": "..."}`` and exit status 2. An exception of the application's own
code passes through.
"""

import json
import os
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Final, Protocol, TextIO

from ._names import ENV_PREFIX
from .command import AppError, Command
from .documents import document
from .reading import ReadError
from .rules import Notice
from .validation import Problem

VARIABLE: Final = f"{ENV_PREFIX}ENTRY"
"""The environment variable that asks an app's script to answer as the entry."""

ANSWER: Final = f"{VARIABLE}_ANSWER"
"""The environment variable that names the file the entry's answer is written to."""

RESULT: Final = f"{ENV_PREFIX}RESULT"
"""The environment variable that names the file a command's result is written to.

The command line reads it; the entry ignores it.
"""

FORMAT: Final = 1
"""The version of the format of the documents the entry prints."""

REFUSED: Final = 2
"""The exit status of an answer that refuses."""

type Document = dict[str, object]
"""A JSON document the entry prints."""


class AppView(Protocol):
    """What the entry reads of an app.

    Attributes:
        name: The program's name.
    """

    name: str

    @property
    def version(self) -> str | None:
        """The app's version; None where it is not known."""

    @property
    def commands(self) -> tuple[Command, ...]:
        """The commands in the order they were added, hidden ones included."""

    def command(self, words: Sequence[str]) -> Command:
        """The command its words select.

        Raises:
            AppError: The words select no command.
        """


def answer(  # noqa: PLR0913, PLR0917 - what was asked, the words, two streams, a file
    app: AppView,
    value: str,
    argv: Sequence[str],
    stdin: TextIO,
    stdout: TextIO,
    file: str | None,
) -> int:
    """Answer what ``value`` asks of an app; return the exit status.

    Args:
        app: What the entry reads of the app.
        value: What ``VARIABLE`` asks: ``describe`` or ``check``.
        argv: The program's arguments: the command's words for ``check``.
        stdin: Where what was given is read from, as JSON, for ``check``.
        stdout: Where the answer is written when no file is named.
        file: The file the answer is written to, whole; None for ``stdout``.
    """
    document, status = _answer(app, value, argv, stdin)
    text = json.dumps(document, allow_nan=False) + "\n"
    if file is None:
        stdout.write(text)
    else:
        write_whole(text, Path(file))
    return status


def write_whole(text: str, file: Path) -> None:
    """Write a text to a file whole: beside it first, then renamed into place."""
    handle, name = tempfile.mkstemp(prefix=f".{file.name}.", dir=file.parent)
    part = Path(name)
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(text)
        part.replace(file)
    except BaseException:
        part.unlink()
        raise


def _answer(
    app: AppView,
    value: str,
    argv: Sequence[str],
    stdin: TextIO,
) -> tuple[Document, int]:
    if value == "describe":
        if argv:
            return _refused(f"describe takes no arguments: {' '.join(argv)!r}")
        return _described(app), 0
    if value == "check":
        return _checked(app, argv, stdin)
    return _refused(f"{VARIABLE} is {value!r}; it asks for describe or check")


def _described(app: AppView) -> Document:
    return {
        "format": FORMAT,
        "name": app.name,
        "version": app.version,
        "commands": [_row(command) for command in app.commands],
    }


def _row(command: Command) -> Document:
    row: Document = {
        "words": list(command.words),
        "help": command.help,
        "marks": sorted(command.marks),
    }
    try:
        description = command.description()
        json.dumps(description, allow_nan=False)
    except Exception as error:  # noqa: BLE001 - one broken command hides no other
        row["error"] = f"{type(error).__name__}: {error}"
    else:
        row["description"] = description
    return row


def _checked(app: AppView, argv: Sequence[str], stdin: TextIO) -> tuple[Document, int]:
    try:
        command = app.command(argv)
    except AppError as error:
        return _refused(str(error))
    try:
        command.description()
    except Exception as error:  # noqa: BLE001 - told as describe tells it in a row
        return _refused(f"{type(error).__name__}: {error}")
    try:
        given = document(stdin.read())
    except (ReadError, UnicodeDecodeError):
        return _refused("standard input holds no JSON document")
    outcome = command.check_given(given)
    if outcome.ok:
        return {"ok": True, "notices": [_notice(n) for n in outcome.notices]}, 0
    problems = [_problem(problem) for problem in outcome.problems]
    return {"ok": False, "problems": problems}, REFUSED


def _notice(notice: Notice) -> Document:
    """A notice without its values, which an enum can make infinite or NaN."""
    return {
        "path": list(notice.path),
        "control": list(notice.control),
        "message": notice.message,
    }


def _problem(problem: Problem) -> Document:
    return {
        "path": list(problem.path),
        "kind": problem.kind,
        "message": problem.message,
    }


def _refused(message: str) -> tuple[Document, int]:
    return {"error": message}, REFUSED
