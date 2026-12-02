"""A command: a settings model, the function that takes it, and how it is marked.

A function is a callable or the text ``"package.module:attribute"``, which is
imported only when the command needs it. It is called with the settings alone,
as its one positional argument; a parameter with a default keeps its default. A
function that requires more than one argument is refused, so is one that cannot
take the settings as its one positional argument (it has no parameter, or takes
them by keyword only), and so is a coroutine function or a generator function,
which a run could not call to its end. Each is refused when the
function is loaded: when every command of the app is built, and when a run
first loads it, before the settings are built. Its signature is read without
evaluating its annotations.

A run builds the settings from what was given with the core's one validation,
and calls the function once they are built. What was given that cannot build
the settings comes back as problems; an exception of the function is its own
and passes through.
"""

import functools
import importlib
import inspect
import sys
import typing
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from typing import Any, Literal, Self

from pydantic import BaseModel

from . import validation
from .description import Description, ModelError, describe
from .options import Option, assign
from .rules import Notice
from .validation import InputError, Problem

type Mark = Literal["destructive", "service", "hidden", "file_only"]
"""How a command is marked beside its settings."""

type Function[M: BaseModel] = Callable[[M], BaseModel | None]
"""What runs a command: it takes the settings, and returns a model or None."""

_COLLECTING = {inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD}
"""The kinds of parameter that collect what is left, and require nothing."""

_UNEVALUATED: dict[str, Any] = (
    {"annotation_format": importlib.import_module("annotationlib").Format.FORWARDREF}
    if sys.version_info >= (3, 14)
    else {}
)
"""How a signature is read without evaluating the annotations Python defers."""


class AppError(Exception):
    """An app that cannot do what is asked of it, with every problem found.

    Each problem is one line that names its command, or the words that select
    none.
    """

    def __init__(self, problems: Iterable[str]) -> None:
        """Keep the problems, and say each on a line of its own."""
        self.problems = tuple(problems)
        super().__init__("\n".join(self.problems))

    @typing.override
    def __reduce__(self) -> tuple[type[Self], tuple[object, ...], dict[str, object]]:
        """Pickle the problems, from which the error is made again."""
        return type(self), (self.problems,), self.__dict__


@dataclass(frozen=True)
class Outcome:
    """What a run of a command came to, or a build of what was given for it.

    Either the settings were built and there are no problems, or the one
    validation refused what was given and there are no settings. A run is done,
    or it failed and the app's ``around`` handled its error; a run whose error
    passes through has no outcome.

    Attributes:
        settings: The settings built; None when what was given was refused, and
            when a handled error came before they were built.
        notices: The values given for settings that do not count, which were
            dropped; none when what was given was refused.
        problems: Why the one validation refuses what was given; none when the
            settings were built.
        result: What the function returned; None when it returned nothing, when
            what was given was refused, when the run failed, and for a build
            without running.
        handled: The run failed and the app's ``around`` handled its error: the
            tool has reported it itself.
    """

    settings: BaseModel | None
    notices: tuple[Notice, ...]
    problems: tuple[Problem, ...]
    result: BaseModel | None = None
    handled: bool = False

    @property
    def ok(self) -> bool:
        """Whether nothing was found that refuses what was given."""
        return not self.problems


@dataclass(frozen=True)
class Command:
    """One command of an app, as its author added it.

    Attributes:
        words: The words that select it; none for the root command.
        model: Its settings model.
        function: What runs it: a callable, or its ``module:attribute`` text.
        help: What it does: the help given, else the model's docstring.
        marks: How it is marked beside its settings.
    """

    words: tuple[str, ...]
    model: type[BaseModel]
    function: Callable[..., object] | str
    help: str
    marks: frozenset[Mark]

    @property
    def label(self) -> str:
        """The command as a message names it."""
        return label(self.words)

    def description(self) -> Description:
        """The description of its settings, once its model passes the core's check.

        Raises:
            ModelError: No interface can serve its model.
        """
        validation.check(self.model)
        return describe(self.model)

    def options(self) -> tuple[Option, ...]:
        """The option each of its settings gets on the command line.

        Raises:
            ModelError: No interface can serve its model, the command line
                cannot, or pydantic cannot describe it (a forward reference that
                is never defined); that is the one problem then, with the first
                line of what describing it raised.
        """
        try:
            return assign(self.model, root_command=not self.words)
        except ModelError:
            raise
        except Exception as error:  # noqa: BLE001 - whatever describing it raised
            said = str(error).partition("\n")[0]
            problem = (
                f"{self.model.__name__} cannot be described: "
                f"{type(error).__name__}: {said}"
            )
            raise ModelError(self.model, [problem]) from None

    def loaded_function(self) -> Callable[..., object]:
        """Its function, imported when it is named as text, its signature read.

        Raises:
            AppError: It cannot be imported, it is not callable, it is a coroutine
                or generator function, it requires more than one argument, or it
                cannot take the settings as its one positional argument.
        """
        function = _loaded(self, self.function)
        problem = _misshapen(function)
        if problem is not None:
            raise AppError([f"{self.label}: its function {problem}"])
        return function

    def run(self, given: object, built: Callable[[Outcome], object]) -> Outcome:
        """Build the settings from what was given, and run.

        The function is called with the settings, only when they are built.

        Args:
            given: What was given, as validation takes it.
            built: Called with what the build came to once the settings are
                built, before the function is called, so that a notice is said
                before the run and a failed run knows its settings.

        Raises:
            ModelError: No interface can serve its model.
            AppError: Its function cannot run it, found before the settings are
                built, or returns something other than a pydantic model or None.
        """
        function = self.loaded_function()
        outcome = self.check_given(given)
        if outcome.problems:
            return outcome
        built(outcome)
        result = function(outcome.settings)
        if not isinstance(result, BaseModel | None):
            msg = (
                f"{self.label}: its function returned {type(result).__name__}; "
                "a function returns a pydantic model or None"
            )
            raise AppError([msg])
        return replace(outcome, result=result)

    def check_given(self, given: object) -> Outcome:
        """Build the settings from what was given, without running.

        Raises:
            ModelError: No interface can serve its model.
        """
        self.description()
        try:
            built = validation.build(self.model, given)
        except InputError as refused:
            return Outcome(None, (), refused.problems)
        return Outcome(built.settings, built.notices, ())


def label(words: tuple[str, ...]) -> str:
    """A command as a message names it, by its words."""
    return f"command {' '.join(words)!r}" if words else "the root command"


def is_reference(text: str) -> bool:
    """Whether a text names an attribute of a module, as ``module:attribute``."""
    module, colon, attribute = text.partition(":")
    parts = [*module.split("."), *attribute.split(".")]
    return bool(colon) and all(part.isidentifier() for part in parts)


def _loaded(
    command: Command,
    target: Callable[..., object] | str,
) -> Callable[..., object]:
    found: object = target
    if isinstance(target, str):
        module, _, attribute = target.partition(":")
        try:
            found = importlib.import_module(module)
            for step in attribute.split("."):
                found = getattr(found, step)
        except Exception as error:
            msg = (
                f"{command.label}: its function {target!r} cannot be loaded: "
                f"{type(error).__name__}: {error}"
            )
            raise AppError([msg]) from error
    if not callable(found):
        msg = f"{command.label}: its function is not callable: {type(found).__name__}"
        raise AppError([msg])
    return found


def _kind_problem(function: Callable[..., object]) -> str | None:
    """Why a callable's kind refuses it (async or generator); None if plain."""
    target: object = function
    seen: set[int] = set()
    while id(target) not in seen:
        seen.add(id(target))
        if inspect.iscoroutinefunction(target) or inspect.isasyncgenfunction(target):
            return "is async; a function is called and returns a pydantic model or None"
        if inspect.isgeneratorfunction(target):
            return "is a generator; a function returns a pydantic model or None"
        if isinstance(target, functools.partial):
            target = target.func
        elif inspect.isroutine(target):
            return None
        else:
            target = type(target).__call__
    return None


def _misshapen(function: Callable[..., object]) -> str | None:
    """Why a callable cannot be a command's function; None where it can."""
    kind_problem = _kind_problem(function)
    if kind_problem is not None:
        return kind_problem
    signature = _signature(function)
    if signature is None:
        return None
    required = [
        parameter.name
        for parameter in signature.parameters.values()
        if parameter.default is parameter.empty and parameter.kind not in _COLLECTING
    ]
    if len(required) > 1:
        return (
            f"requires {len(required)} arguments ({', '.join(required)}); a function "
            "takes the settings alone"
        )
    try:
        signature.bind(None)
    except TypeError:
        return (
            "cannot take the settings as its one positional argument; a function "
            "takes the settings alone"
        )
    return None


def _signature(function: Callable[..., object]) -> inspect.Signature | None:
    """A callable's signature, read without evaluating its annotations.

    From Python 3.14 reading a signature evaluates its annotations, and one that
    names an import made only for type checkers would raise ``NameError``. A
    callable whose signature Python cannot read has none, and is given the
    settings.
    """
    try:
        return inspect.signature(function, **_UNEVALUATED)
    except ValueError:
        return None
