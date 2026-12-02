"""The app: the commands an author adds, each a settings model and its function.

>>> from pydantic import BaseModel
>>> class Resize(BaseModel):
...     '''Resize every image in a folder.'''
...
...     width: int = 800
>>> def resize(settings: Resize) -> None: ...
>>> app = App("imgtool", help="Prepare images.", groups={"import": "Bring images in."})
>>> app.add(Resize, resize)
>>> app.add(Resize, "imgtool.importing:run", name="import images")

An app offers ``add`` and ``main``, and nothing else. ``add`` describes nothing
and imports nothing: it checks the command's name and the shape of a function
named as text, and keeps the rest. ``main`` runs the app from its command line,
as its console script. A command is built the first time it is used, and a
model the command line cannot serve is refused then, naming every problem; a
group the app's ``groups=`` describes that no command makes is refused the
first time the app is used.

Everything else is the package's own, and lives in the app's ``Registry``, which
the app holds and ``registry`` hands out: the commands, a run from what was
given inside the app's ``around``, and every command built at once.
"""

import functools
import inspect
import re
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager, nullcontext
from dataclasses import replace
from importlib import metadata
from typing import NoReturn

from pydantic import BaseModel

from . import console
from .command import (
    AppError,
    Command,
    Function,
    Mark,
    Outcome,
    is_reference,
    label,
)
from .description import ModelError

_WORD = re.compile(r"[\w.][\w.-]*")
"""A word a shell holds without quotes, and that does not start like an option."""

_SHELL_WORD = "takes only letters, digits, '_', '.' and '-', and no '-' first"
"""What a name or a word of one must be."""


class App:
    """An author's tool: its commands, each a settings model and its function.

    It offers ``add`` and ``main``; what it holds is its ``Registry``, which
    ``registry`` hands out.
    """

    def __init__(
        self,
        name: str,
        *,
        help: str | None = None,  # noqa: A002 - the word an author writes
        groups: Mapping[str, str] | None = None,
        version: str | None = None,
        around: Callable[[], AbstractContextManager[object]] | None = None,
    ) -> None:
        """Make an app, named as its program is.

        Args:
            name: The program's name: one word a shell holds without quotes.
            help: What the tool is; its first paragraph is the summary line of
                the tool's page. None for none.
            groups: What each group of commands is, by its words (``"import"``,
                ``"import remote"``); a text's first paragraph describes the
                group on its parent's page and is the summary line of its own.
            version: The app's version; None for the installed version of the
                distribution named like the app, read when it is asked for.
            around: A callable, such as a ``@contextmanager`` function, that
                makes the context entered around every run of a command, such
                as a logging set-up, and around nothing else. A context that
                handles an error of the run has reported it: the run has
                failed, and nothing more is said of it. The settings are built
                inside it; settings that are refused leave it by a
                ``SystemExit`` with status 2, since no function ran, and their
                problems are reported where it lets that exit through or
                swallows it. An exit or an error it raises in that exit's place
                ends the run with that, and the problems are not reported.

        Raises:
            AppError: The name is not one word a shell holds without quotes, or
                ``around`` is not callable.
        """
        if not _WORD.fullmatch(name):
            raise AppError([f"the app's name {name!r} {_SHELL_WORD}"])
        if around is not None and not callable(around):
            msg = (
                "the app's around= takes a callable that makes a context manager, "
                f"such as a @contextmanager function, not {type(around).__name__}"
            )
            raise AppError([msg])
        described = {
            tuple(words.split()): text for words, text in (groups or {}).items()
        }
        vars(self)["_registry"] = Registry(name, version, around, help, described)

    def add[M: BaseModel](  # noqa: PLR0913 - an author's keywords, with defaults
        self,
        model: type[M],
        function: Function[M] | str,
        *,
        name: str | None = None,
        help: str | None = None,  # noqa: A002 - the word an author writes
        destructive: bool = False,
        service: bool = False,
        hidden: bool = False,
        file_only: bool = False,
    ) -> None:
        """Add a command; nothing of it is described or imported yet.

        Args:
            model: Its settings model.
            function: What runs it: a callable that takes the settings alone and
                returns a pydantic model as its result or None; or the text
                ``"package.module:attribute"``, imported only to run it. A
                function that requires more than one argument or cannot take the
                settings as its one positional argument, and a coroutine or
                generator function, are refused the first time the command is
                used, before its settings are built.
            name: Its name, words split by spaces making groups
                (``"import images"``); an empty name makes the root command,
                which stands alone. None takes the function's name without the
                underscores at its edges, with dashes for the others
                (``import_`` is ``import``).
            help: What it does; None takes the model's docstring.
            destructive: It deletes or overwrites what it is given.
            service: It runs until it is stopped.
            hidden: It is left out of the lists people read.
            file_only: Its settings are given in a config file only.

        Raises:
            AppError: Its name is taken, is the group of another command, holds a
                word a shell cannot hold, or is missing where the function's name
                gives none; or a text names no ``module:attribute``.
        """
        held = registry(self)
        words = _words(name, function, model)
        problems = [
            f"{label(words)}: the word {word!r} {_SHELL_WORD}"
            for word in words
            if not _WORD.fullmatch(word)
        ]
        if isinstance(function, str) and not is_reference(function):
            text = f"its function {function!r} is not 'module:attribute'"
            problems.append(f"{label(words)}: {text}")
        problems += [
            clash for other in held.by_words if (clash := _clash(words, other))
        ]
        if problems:
            raise AppError(problems)
        on: dict[Mark, bool] = {
            "destructive": destructive,
            "service": service,
            "hidden": hidden,
            "file_only": file_only,
        }
        marks = frozenset(mark for mark, marked in on.items() if marked)
        about = inspect.cleandoc(model.__doc__ or "") if help is None else help
        held.by_words[words] = Command(words, model, function, about, marks)

    def main(self, argv: Sequence[str] | None = None) -> NoReturn:
        """Run the app from its command line, as its console script, and exit.

        Args:
            argv: The arguments after the program's name; None for the process's
                own.
        """
        raise SystemExit(console.main(registry(self), argv))


class Registry:
    """What an app holds: its name, its version, the hook around a run, its commands.

    Attributes:
        name: The program's name.
        around: Makes the context entered around every run of a command; None
            for none.
        help: What the tool is; None for none.
        groups: What each group of commands is, by its words.
        by_words: Each command by its words, in the order they were added.
    """

    def __init__(
        self,
        name: str,
        version: str | None,
        around: Callable[[], AbstractContextManager[object]] | None,
        help: str | None,  # noqa: A002 - the word an author writes
        groups: dict[tuple[str, ...], str],
    ) -> None:
        """Hold what an app is made with: its name, version, hook and texts."""
        self.name = name
        self.around = around
        self.help = help
        self.groups = groups
        self.by_words: dict[tuple[str, ...], Command] = {}
        self._version = version

    @property
    def commands(self) -> tuple[Command, ...]:
        """The commands in the order they were added, hidden ones included."""
        return tuple(self.by_words.values())

    def command(self, words: Sequence[str]) -> Command:
        """The command its words select.

        Raises:
            AppError: The words select no command.
        """
        key = tuple(words)
        found = self.by_words.get(key)
        if found is None:
            raise AppError([f"no command is named {' '.join(key)!r}"])
        return found

    def run(
        self,
        words: Sequence[str],
        given: object,
        built: Callable[[Outcome], object] | None = None,
    ) -> Outcome:
        """Run a command from what was given, inside the app's ``around``.

        ``given`` is a sparse mapping of what was given, in input keys, or the
        root value of a root model. The settings are built; once they are,
        ``built`` is called with what the build came to, then the function with
        the settings. An error of the run passes through, unless the ``around``
        handles it (its exit says so): the run has then failed, the tool has
        reported it itself, and the outcome says it was handled, with the
        settings where they were built.

        Settings that are refused leave the ``around`` by a ``SystemExit`` with
        the status of refused settings, raised inside it and caught right
        outside it, so that the context takes them for no finished run and no
        error it handles: the outcome holds their problems where the context
        lets that exit through or swallows it. An exit or an error the context
        raises in that exit's place passes through.

        Raises:
            ModelError: No interface can serve the command's model.
            AppError: The words select no command, or its function cannot run it
                or returns something other than a pydantic model or None.
        """
        command = self.command(words)
        reached: list[Outcome] = []
        refused: Outcome | None = None
        refusal = SystemExit(console.USAGE)

        def noted(outcome: Outcome) -> None:
            reached.append(outcome)
            if built is not None:
                built(outcome)

        try:
            with nullcontext() if self.around is None else self.around():
                outcome = command.run(given, noted)
                if outcome.ok:
                    return outcome
                refused = outcome
                raise refusal
        except SystemExit as exiting:
            if exiting is not refusal:
                raise
        if refused is not None:
            return refused
        failed = reached[0] if reached else Outcome(None, (), ())
        return replace(failed, handled=True)

    def unknown_groups(self) -> list[str]:
        """Each group ``groups=`` describes that no command of the app makes."""
        made = {
            c.words[:depth] for c in self.commands for depth in range(1, len(c.words))
        }
        return [
            f"the app's groups= describes {' '.join(words)!r}, which is no group "
            "of its commands"
            for words in self.groups
            if words not in made
        ]

    def check(self) -> None:
        """Build every command: assign its options, and load its function.

        Raises:
            AppError: A group ``groups=`` describes that no command makes, a
                model no interface can serve, a model the command line cannot
                serve, a function that cannot be loaded, whatever importing it
                raised, or a function that cannot run its command; every
                problem of every command is held.
        """
        problems = self.unknown_groups()
        for command in self.by_words.values():
            try:
                command.options()
            except ModelError as error:
                problems += [f"{command.label}: {line}" for line in error.problems]
            try:
                command.loaded_function()
            except AppError as error:
                problems += error.problems
        if problems:
            raise AppError(problems)

    @functools.cached_property
    def version(self) -> str | None:
        """The app's version: the one given, else its distribution's installed one.

        The distribution is the one named like the app; where it is not
        installed, the version is None.
        """
        if self._version is not None:
            return self._version
        try:
            return metadata.version(self.name)
        except metadata.PackageNotFoundError:
            return None


def registry(app: App) -> Registry:
    """The registry an app holds, through which the package reads and runs it."""
    held: Registry = vars(app)["_registry"]
    return held


def _words(
    name: str | None,
    function: Callable[..., object] | str,
    model: type[BaseModel],
) -> tuple[str, ...]:
    if name is None:
        if isinstance(function, str):
            name = function.rpartition(":")[2].rpartition(".")[2]
        else:
            named = getattr(function, "__name__", None)
            name = named if isinstance(named, str) else ""
        name = name.strip("_").replace("_", "-")
        if not name:
            msg = f"a command of {model.__name__}: its function has no name"
            raise AppError([f"{msg}; give it name="])
    return tuple(name.split())


def _clash(words: tuple[str, ...], other: tuple[str, ...]) -> str:
    """Why a command cannot stand beside another; empty when it can."""
    if other == words:
        return f"{label(words)} is added twice"
    if other[: len(words)] == words or words[: len(other)] == other:
        return (
            f"{label(words)} and {label(other)}: a command cannot also be the "
            "first words of another"
        )
    return ""
