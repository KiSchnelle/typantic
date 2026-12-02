"""An app run from its command line: its words, its sources, the run, its exit status.

``main`` is an app's console script, and ``invoke`` runs a command line in the
caller's own process, as the package's tests do; both go the same way. Each
takes the app's registry.

- With the machine entry's variable set, the app answers as its entry does, and
  nothing else is read.
- A group the app describes that no command makes refuses the app, each named.
  An app option comes first: ``--version`` prints the app's name and version,
  and ``--completion`` with ``bash``, ``zsh`` or ``fish`` a completion script.
  The words then select a command, matched exactly; a word that selects none
  is named as the command line names a refused word, a secret glued to its
  flag by the flag alone. An app or a group called
  alone writes its page, the commands below it, to standard error and exits 2,
  so that a script reading standard output never takes a help page for a
  result; ``-h`` or ``--help`` there writes it to standard output. The app's
  page starts with the first paragraph of its help, a group's with that of its
  text, and a group below is listed with its text's. An app whose command is
  the root command has no words, and its command's page lists the app's
  options too, and starts with the app's help where it has one.
- ``-h`` or ``--help`` after a command's words writes the command's page to
  standard output. A page is laid out for the stream it is written to: its
  terminal's width, styled where it is a terminal that takes it, in what its
  encoding can write. ``--generate-config`` writes the command's config
  template to a new file, or with ``-`` to standard output.
- The command's line is read, with the config file it names and the environment
  variables, and the sources are merged by precedence; a command whose settings
  are given in a config file only reads that file alone, and refuses a line
  without one. Where every source was read without a problem and there is a
  terminal, a required secret still missing is asked for, unless the rules, as
  what was given judges them, drop the setting it belongs to: no validator of
  the model has run by then, so a secret in a nested model that only a
  validator makes count is not asked for, and is then reported as missing. The
  command then
  runs through the registry's ``run``: a value a rule dropped is warned about
  once the settings are built, before the function is called, and a typed
  result is written as JSON to standard output, or whole to the file the
  variable ``RESULT`` names. ``main`` takes that variable out of the process's
  environment as it starts, whatever the line asks, so that a program the tool
  starts never takes it for its own; a relative path is taken from the folder
  the run starts in.

The problems of a run are reported together, each on a line that starts
``error:`` and names where its value came from: the flag, the positional values,
the variable, the config file and the key path, a path inside a list or a JSON
value, or the settings as a whole. A line, a config file or a variable that
cannot be read is refused with every problem of reading, and its settings are
not built; once everything reads, the settings are built inside the app's
``around``, and every problem of the values is reported. A setting that is
missing is told every way to give it. A warning starts ``warning:``. A control
character in a message, which a value given can bring, is written as its escape,
as a page writes one. The exit status is 0 when done, 1 when the application's
code raised (its traceback is on standard error), the app's ``around`` handled
an error of the run (the tool has reported it, and nothing more is said), the
command cannot be built, or its result cannot be written as JSON or to its file
(the function has run then), 2 for usage or
validation, 130 when interrupted, and 141 when standard output was closed before
all was written to it (``| head``), as for a process that the signal of a closed
pipe ends; nothing more is said then.
"""

import contextlib
import difflib
import getpass
import io
import os
import sys
import traceback
import typing
from collections.abc import Callable, Iterable, Mapping, MutableMapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple, TextIO

from pydantic import BaseModel
from pydantic_core import PydanticSerializationError

from .command import AppError, Command
from .completion import SHELLS, script
from .description import Description, ModelError, describe
from .documents import read_as_json
from .entry import ANSWER, RESULT, VARIABLE, answer, write_whole
from .line import (
    HELP,
    LOOK_ALIKES,
    NOTHING,
    Given,
    Misread,
    Place,
    named,
    read_line,
    secret_flag,
    secret_flags,
    secret_short,
)
from .options import Option
from .pages import (
    Screen,
    command_page,
    escaped,
    group_page,
    screen,
    summary,
    written,
)
from .rules import Notice, apply
from .sources import asked, merged, settings_file, variables
from .template import template
from .validation import Problem

if TYPE_CHECKING:  # pragma: no cover - read by type checkers, never run
    from .app import Registry

FILE_ONLY = "required, since the command takes its settings from a config file only"
"""Why a file-only command is refused without a config file."""

DONE = 0
"""The exit status of a run that is done, and of help and the version."""

FAILED = 1
"""The exit status of a run whose application code raised, whose error the app's
``around`` handled, whose command cannot be built or whose result cannot be
written, and of an app whose ``groups=`` describes a group no command makes."""

USAGE = 2
"""The exit status of a command line or settings that are refused."""

INTERRUPTED = 130
"""The exit status of a run that was interrupted."""

CLOSED = 141
"""The exit status of a run whose standard output was closed before all was
written to it: 128 and the number of the signal of a closed pipe, as a shell
reports a process that signal ends."""


class Invocation(NamedTuple):
    """What a command line came to, run in the caller's own process.

    Attributes:
        exit_code: The exit status.
        stdout: What was written to standard output.
        stderr: What was written to standard error.
        given: What the sources gave together, as validation took it: a sparse
            mapping in input keys, or a root model's value, which is ``NOTHING``
            where no source gave one.
        settings: The settings built, or None.
        result: What the command's function returned, or None.
    """

    exit_code: int
    stdout: str
    stderr: str
    given: object
    settings: BaseModel | None
    result: BaseModel | None


@dataclass
class _Session:
    """What one run reads and writes, and what it records."""

    stdin: TextIO | None
    stdout: TextIO
    stderr: TextIO
    env: Mapping[str, str]
    ask: Callable[[str], str] | None
    out_screen: Screen
    err_screen: Screen
    result_file: Path | None = None
    given: object = NOTHING
    settings: BaseModel | None = None
    result: BaseModel | None = None

    def error(self, where: str, message: str) -> None:
        self.said("error", f"{where}: {message}")

    def said(self, kind: str, text: str) -> None:
        """Write a line of standard error, each control character as its escape."""
        self.stderr.write(f"{kind}: {escaped(text)}\n")


def main(app: "Registry", argv: Sequence[str] | None) -> int:
    """Run an app from the process's command line; return the exit status.

    The variable ``RESULT`` is taken out of the process's environment first,
    before anything of the tool runs. A secret is asked for only where standard
    input is a terminal. A page is laid out for the stream it is written to: the
    width of its terminal, styled where it is one, in what its encoding can
    write.
    """
    result_file = _result_file(os.environ)
    stdin = sys.stdin
    terminal = stdin is not None and stdin.isatty()
    session = _Session(
        stdin,
        sys.stdout,
        sys.stderr,
        os.environ,
        getpass.getpass if terminal else None,
        _screen(sys.stdout, os.environ),
        _screen(sys.stderr, os.environ),
        result_file=result_file,
    )
    code = _run(app, sys.argv[1:] if argv is None else argv, session)
    try:
        sys.stdout.flush()
    except BrokenPipeError:
        code = CLOSED
    if code == CLOSED:
        # The interpreter flushes standard output once more as it exits, and into
        # a closed pipe that says an error of its own.
        with contextlib.suppress(OSError, ValueError):
            os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
    return code


def _result_file(env: MutableMapping[str, str]) -> Path | None:
    """Take ``RESULT`` out of an environment; return the file it names, or None.

    An empty variable names none. A relative path is taken from the current
    folder, so that a function that changes it does not move the file.
    """
    named = env.pop(RESULT, "")
    return Path(named).absolute() if named else None


def _screen(stream: TextIO, env: Mapping[str, str]) -> Screen:
    """How a page is written to a stream of this process."""
    columns = None
    if stream.isatty():
        try:
            columns = os.get_terminal_size(stream.fileno()).columns
        except (OSError, ValueError):
            columns = 80
    return screen(columns=columns, env=env, encoding=stream.encoding or "utf-8")


def invoke(  # noqa: PLR0913 - the line, and what its process would have
    app: "Registry",
    argv: Sequence[str],
    *,
    env: Mapping[str, str] | None = None,
    stdin: str | None = "",
    terminal: bool = False,
    answers: Sequence[str] = (),
    columns: int | None = None,
    encoding: str = "utf-8",
) -> Invocation:
    """Run a command line in this process, with what its process would have.

    Every command is built first, so that a model the command line refuses fails
    a test and not a user's run. Nothing of the process itself is read: its
    environment, standard input and terminal are the arguments.

    Args:
        app: The app's registry.
        argv: The arguments after the program's name.
        env: The environment; None for an empty one. ``RESULT`` in it names
            the file a result is written to, as for ``main``.
        stdin: What standard input holds; None for one that is closed.
        terminal: Standard input is a terminal, where a secret is asked for.
        answers: What is typed at each prompt, in order, after which input ends.
        columns: The width of the terminal standard output and standard error
            are; None where they are no terminal.
        encoding: What standard output and standard error write in.

    Raises:
        AppError: A command cannot be built.
    """
    app.check()
    out, err = io.StringIO(), io.StringIO()
    pending = list(answers)

    def ask(prompt: str) -> str:
        err.write(f"{prompt}\n")
        if not pending:
            raise EOFError
        return pending.pop(0)

    stream = None if stdin is None else io.StringIO(stdin)
    environment = dict(env or {})
    result_file = _result_file(environment)
    shown = screen(columns=columns, env=environment, encoding=encoding)
    asking = ask if terminal else None
    session = _Session(
        stream,
        out,
        err,
        environment,
        asking,
        shown,
        shown,
        result_file=result_file,
    )
    code = _run(app, argv, session)
    return Invocation(
        code,
        out.getvalue(),
        err.getvalue(),
        session.given,
        session.settings,
        session.result,
    )


def page(app: "Registry", words: tuple[str, ...], shown: Screen) -> str:
    """The page of a group or the app: the commands below it, each with its summary.

    It starts with the summary of the app's help or the group's text; a group
    below it is listed with the summary of its text.
    """
    listed = [
        (word, summary(found.help if found else app.groups.get((*words, word))))
        for word in _listed(app, words)
        for found in [app.by_words.get((*words, word))]
    ]
    usage = " ".join((app.name, *words))
    about = app.groups.get(words) if words else app.help
    return written(
        group_page(usage, summary(about), listed, shown.width, app=not words), shown
    )


def _run(app: "Registry", argv: Sequence[str], session: _Session) -> int:
    try:
        return _dispatch(app, list(argv), session)
    except KeyboardInterrupt:
        return INTERRUPTED
    except BrokenPipeError:
        return CLOSED


def _dispatch(app: "Registry", argv: list[str], session: _Session) -> int:
    asked_of = session.env.get(VARIABLE)
    if asked_of:
        stdin = io.StringIO() if session.stdin is None else session.stdin
        file = session.env.get(ANSWER) or None
        return answer(app, asked_of, argv, stdin, session.stdout, file)
    unknown = app.unknown_groups()
    for problem in unknown:
        session.said("error", problem)
    if unknown:
        return FAILED
    answered = _app_option(app, argv, session)
    if answered is not None:
        return answered
    words: tuple[str, ...] = ()
    while not any(command.words == words for command in app.commands):
        word = argv[len(words)] if len(words) < len(argv) else None
        if word is None or word in HELP:
            alone = word is None
            shown = session.err_screen if alone else session.out_screen
            (session.stderr if alone else session.stdout).write(page(app, words, shown))
            return USAGE if alone else DONE
        if not any(c.words[: len(words) + 1] == (*words, word) for c in app.commands):
            listed = _listed(app, words)
            known = f"; the commands are {', '.join(listed)}" if listed else ""
            session.error(_unselecting(app, word), f"no such command{known}")
            return USAGE
        words = (*words, word)
    return _command(app, app.command(words), argv[len(words) :], session)


def _unselecting(app: "Registry", word: str) -> str:
    """A word that selects no command, as an error names it.

    Up to its first ``=``, as the command line names a refused word. A dash
    word that starts with a secret option's short or long flag and goes on is
    named by that flag alone: what follows it in the word is the secret, typed
    without ``=``. The secret options are those of every command whose options
    can be read, and a short flag is read command by command, since a letter
    that is a secret option's in one may be another option's in the next. A
    word that is an option's long flag and no more holds no secret and is
    named whole.
    """
    head, equals, _ = word.partition("=")
    if head and (head[0] == "-" or head[0] in LOOK_ALIKES):
        options: list[Option] = []
        shorts: list[str] = []
        for command in app.commands:
            with contextlib.suppress(ModelError):
                own = command.options()
                options += own
                found_short = secret_short(head, own)
                if found_short is not None:
                    shorts.append(found_short)
        if any(option.flag == head for option in options):
            return head
        long = secret_flag(head, secret_flags(options))
        short = min(shorts, key=len, default=None)
        one_dash = head[0] == "-" and head[1:2] != "-"
        found = (short or long) if one_dash else (long or short)
        if found is not None:
            return found
    return head or equals


def _app_option(app: "Registry", argv: list[str], session: _Session) -> int | None:
    """Answer an app option the line starts with; None where it starts with none.

    ``--version`` prints the app's name and version, ``--completion`` a script.
    """
    if not argv:
        return None
    first, equals, value = argv[0].partition("=")
    if first == "--completion":
        shell = value if equals else "".join(argv[1:2])
        extra = argv[1:] if equals else argv[2:]
        return _completion(app, shell, extra, session)
    if first != "--version":
        return None
    if equals:
        session.error("--version", "takes no value")
        return USAGE
    if len(argv) > 1:
        session.error("--version", "takes no arguments")
        return USAGE
    version = app.version
    said = f"{app.name} {version}" if version else f"{app.name}: no version is known"
    session.stdout.write(f"{said}\n")
    return DONE


def _completion(
    app: "Registry", shell: str, extra: Sequence[str], session: _Session
) -> int:
    """Print the completion script for a shell, made from every command's options.

    A command the command line refuses is named with its problems, and no script
    is printed.
    """
    if shell not in SHELLS:
        session.error("--completion", "takes bash, zsh or fish")
        return USAGE
    if extra:
        session.error("--completion", "takes a shell and no other arguments")
        return USAGE
    built: list[tuple[Command, tuple[Option, ...]]] = []
    for command in app.commands:
        try:
            options = command.options()
            built.append((command, () if "file_only" in command.marks else options))
        except ModelError as error:
            for problem in error.problems:
                session.error(command.label, problem)
    if len(built) < len(app.commands):
        return FAILED
    session.stdout.write(script(app.name, app.version, app.groups, built, shell))
    return DONE


def _command(
    app: "Registry", command: Command, argv: list[str], session: _Session
) -> int:
    """Run a command from its line; a refusal of the command is no traceback."""
    try:
        return _execute(app, command, argv, session)
    except ModelError as error:
        for problem in error.problems:
            session.error(command.label, problem)
    except AppError as error:
        for problem in error.problems:
            session.said("error", problem)
    except BrokenPipeError:
        raise
    except Exception:  # noqa: BLE001 - the application's code raised: its traceback tells
        session.stderr.write(traceback.format_exc())
    return FAILED


def _execute(
    app: "Registry", command: Command, argv: list[str], session: _Session
) -> int:
    options = command.options()
    description = describe(command.model)
    defs = description["schema"].get("$defs", {})
    file_only = "file_only" in command.marks
    taken = () if file_only else options
    line = read_line(taken, defs, argv, session.stdin)
    # A file-only command's line takes no option to tell it of a root model.
    line.root = description["root"]
    if line.help:
        usage = " ".join((app.name, *command.words))
        width = session.out_screen.width
        root = not command.words
        about = app.help if root and app.help else command.help
        shown = command_page(
            usage, about, taken, defs, width, root=root, file_only=file_only
        )
        session.stdout.write(written(shown, session.out_screen))
        return DONE
    if line.template is not None:
        return _template(app, command, options, line, session)
    if file_only and line.config is None:
        line.problems.append(Misread("--config", FILE_ONLY))
    sources = _sources(line, options, description, session.env, file_only=file_only)
    given = merged(description, [source.mapping for source in sources])
    ask = None if file_only else session.ask
    if ask is not None and not any(source.problems for source in sources):
        effective = (
            given
            if description["root"]
            else apply(
                command.model,
                description["settings"],
                typing.cast("Mapping[str, object]", given),
            )[0]
        )
        answers = asked(options, defs, effective, ask)
        sources.append(answers)
        given = merged(description, [given, answers.mapping])
    session.given = given
    report = _Report(session, options, sources, file_only=file_only)
    report.warnings(warning for source in sources for warning in source.warnings)
    if report.misread:
        report.problems(())
        return USAGE
    outcome = app.run(command.words, given, lambda built: report.notices(built.notices))
    session.settings = outcome.settings
    if outcome.problems:
        report.problems(outcome.problems)
        return USAGE
    if outcome.handled:
        return FAILED
    session.result = outcome.result
    return _result(outcome.result, session)


def _result(result: BaseModel | None, session: _Session) -> int:
    """Write a typed result as JSON: to the result's file, else to standard output.

    The file is written whole, beside it first and then renamed into place, and
    nothing of the result goes to standard output then. Nothing is written for
    no result, and a file that is there is left as it is.
    """
    if result is None:
        return DONE
    try:
        text = f"{result.model_dump_json(indent=2)}\n"
    except PydanticSerializationError as error:
        session.error("the result cannot be written as JSON", str(error))
        return FAILED
    file = session.result_file
    if file is None:
        session.stdout.write(text)
        return DONE
    try:
        write_whole(text, file)
    except OSError as error:
        reason = error.strerror or type(error).__name__
        session.error(f"the result cannot be written to {file}", reason)
        return FAILED
    return DONE


def _template(
    app: "Registry",
    command: Command,
    options: Sequence[Option],
    line: Given,
    session: _Session,
) -> int:
    """Write the command's config template: to a new file, or to standard output.

    A file that exists is never overwritten, and a folder is refused as one. A
    file named ``.json`` is refused before anything is written, since it would be
    read as JSON and the template is YAML. Where the template went to a file, one
    line on standard error says so. The template holds the defaults, so a line
    that gives a setting or a config file beside it is refused.
    """
    for misread in line.problems:
        session.error(*misread)
    if line.problems:
        return USAGE
    if line.values or line.config is not None:
        said = "writes the defaults, so it takes no setting and no --config beside it"
        session.error("--generate-config", said)
        return USAGE
    text = template(app.name, app.version, command, options)
    path = str(line.template)
    if path == "-":
        session.stdout.write(text)
        return DONE
    where = f"--generate-config {path}"
    if read_as_json(path):
        session.error(where, "the template is YAML; name the file .yaml or .yml")
        return USAGE
    try:
        with Path(path).open("x", encoding="utf-8") as stream:
            stream.write(text)
    except FileExistsError:
        if Path(path).is_dir():
            session.error(where, "it is a folder; name the file to write")
        else:
            session.error(where, "the file exists; it is never overwritten")
    except OSError as error:
        reason = error.strerror or type(error).__name__
        session.error(where, f"the file cannot be written: {reason}")
    else:
        session.stderr.write(f"wrote {escaped(path)}\n")
        return DONE
    return USAGE


def _sources(
    line: Given,
    options: Sequence[Option],
    description: Description,
    env: Mapping[str, str],
    *,
    file_only: bool,
) -> list[Given]:
    """The sources of what was given, lowest first: the file, the variables, the line.

    A file-only command reads no variable.
    """
    defs = description["schema"].get("$defs", {})
    sources: list[Given] = []
    if line.config is not None:
        sources.append(settings_file(line.config, options, description))
    if not file_only:
        sources.append(variables(options, defs, env))
    return [*sources, line]


class _Report:
    """The warnings and errors of one run, each naming where its value came from.

    A value the config file gave is named by the file and its key path. A nested
    model is named by the file only where the file alone gave its settings;
    where a flag or a variable gave any of them, it is named by its flags.
    """

    def __init__(
        self,
        session: _Session,
        options: Sequence[Option],
        sources: Sequence[Given],
        *,
        file_only: bool,
    ) -> None:
        self.session = session
        self.options = options
        self.file_only = file_only
        self.file = next((s.file for s in sources if s.file is not None), None)
        self.origins: dict[Place, str] = {}
        self.filed: set[Place] = set()
        for source in sources:
            self.origins.update(source.origins)
            if source.file is not None:
                self.filed |= source.origins.keys()
                continue
            given = source.origins.keys()
            above = {path[:depth] for path in given for depth in range(1, len(path))}
            self.filed -= given | above
            for path in above - given:
                self.origins.pop(path, None)
        self.misread: list[Misread] = [p for source in sources for p in source.problems]

    def warnings(self, warnings: Iterable[str]) -> None:
        for warning in warnings:
            self.session.said("warning", warning)

    def problems(self, core: Iterable[Problem]) -> None:
        """Report the problems of reading, and those of the values given."""
        for misread in self.misread:
            self.session.error(*misread)
        for problem in core:
            self.session.error(*self.told(problem))

    def notices(self, notices: Iterable[Notice]) -> None:
        """Say which values were dropped, each named as its value came there.

        A nested model with a flag per field is named by its flags.
        """
        for notice in notices:
            dotted = ".".join(map(str, notice.path))
            path = tuple(map(str, notice.path))
            where = self.origins.get(path) or next(
                (named(option) for option in self.options if option.path == path),
                dotted,
            )
            if path in self.filed:
                where = f"{self.file}: {dotted}"
            self.session.said(
                "warning", f"{where}{notice.message.removeprefix(dotted)}"
            )

    def told(self, problem: Problem) -> tuple[str, str]:
        """Where a problem is, named as its value came there, and what it says.

        A setting no source gave is told every way to give it.
        """
        option = max(
            (o for o in self.options if problem.path[: len(o.path)] == o.path),
            key=lambda o: len(o.path),
            default=None,
        )
        message = problem.message
        if problem.kind == "unknown_key":
            message += self.nearest(problem.path)
        at_option = option is not None and problem.path == option.path
        if problem.kind == "missing" and option is not None and at_option:
            if option.path not in self.origins:
                return " or ".join(self.ways(option)), "required"
            # A part of what was given is missing, which a secret does not name.
            message = "required"
        if (
            option is None
            or option.path in self.filed
            or (
                option.kind == "nested"
                and problem.kind in {"unknown_key", "given_twice"}
            )
        ):
            dotted = _dotted(problem.path)
            if option is None and not dotted:
                with_file = f" (with {self.file})" if self.file else ""
                return f"the settings{with_file}", message
            return ": ".join(part for part in (self.file, dotted) if part), message
        where = self.origins.get(option.path, named(option))
        rest = _dotted(problem.path[len(option.path) :])
        return where, f"{rest}: {message}" if rest else message

    def ways(self, option: Option) -> list[str]:
        """Every way to give an option: its flag, its variable, its key in the file.

        A file-only command takes its key in the file alone.
        """
        ways = [] if self.file_only else [named(option)]
        if option.envvar and not self.file_only:
            ways.append(f"${option.envvar}")
        key = ".".join(option.path)
        ways.append(f"{key} in the config file" if key else "the config file")
        return ways

    def nearest(self, path: Sequence[str | int]) -> str:
        """The advice that names the known key nearest to an unknown one, or nothing.

        A key that is a setting's name but is not read under it, as where the
        setting is read through an alias path, is not its own advice.
        """
        known = [
            o.path[-1]
            for o in self.options
            if o.path and o.path[:-1] == path[:-1] and o.path[-1] != path[-1]
        ]
        close = difflib.get_close_matches(str(path[-1]), known, n=1)
        return f"; did you mean {close[0]}?" if close else ""


def _dotted(path: Sequence[str | int]) -> str:
    """A path inside what was given: keys joined by dots, list positions in brackets."""
    text = ""
    for step in path:
        if isinstance(step, int):
            text += f"[{step}]"
        else:
            text += f".{step}" if text else step
    return text


def _listed(app: "Registry", words: tuple[str, ...]) -> list[str]:
    """The words of the commands and groups below a group, hidden ones left out."""
    depth = len(words)
    return list(
        dict.fromkeys(
            command.words[depth]
            for command in app.commands
            if command.words[:depth] == words
            and len(command.words) > depth
            and "hidden" not in command.marks
        ),
    )
