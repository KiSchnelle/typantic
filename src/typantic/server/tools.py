"""The tools installed beside the server: found, described and asked to check.

A tool registers one entry point in ``APPS_GROUP``, named like its console
script; nothing of a tool is imported. It is described by running its program
with the machine entry's variables, in a fresh empty folder, once per install,
and asked the same way whether what was given makes its command's settings.
"""

import json
import os
import subprocess
import tempfile
import threading
import typing
from collections.abc import Iterator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from importlib import metadata
from pathlib import Path
from typing import Final, Literal, NotRequired, TypedDict

from pydantic import JsonValue, TypeAdapter, ValidationError

from .._names import APPS_GROUP
from ..description import (
    Description,
    Key,
    Node,
    Setting,
    at_path,
    branches,
    model_node,
    property_node,
    secret_value,
)
from ..entry import ANSWER, VARIABLE
from ._subprocess import last_line, run_tool
from .overwrite import Replaced

TIMEOUT: Final = 60.0
"""The seconds describe and check may take before the program is killed."""


class Row(TypedDict):
    """One command as describe gives it: its description, or an error in its place."""

    words: list[str]
    help: str
    marks: list[str]
    description: NotRequired[Description]
    error: NotRequired[str]


class _Written(TypedDict):
    """A row as describe writes it, its description read as it is written."""

    words: list[str]
    help: str
    marks: list[str]
    description: NotRequired[dict[str, JsonValue]]
    error: NotRequired[str]


class _Described(TypedDict):
    """The document describe writes.

    A description is the package's own, written by the tool's describe in the
    server's environment; it is kept as written, not checked again here.
    """

    format: Literal[1]
    name: str
    version: str | None
    commands: list[_Written]


class Notice(TypedDict):
    """A value given for a setting that does not count, which check dropped.

    ``path`` is where it was given, ``control`` where the setting that decided
    it is, each in input keys.
    """

    path: list[str | int]
    control: list[str | int]
    message: str


class Problem(TypedDict):
    """One reason what was given is refused: where, pydantic's kind, and what."""

    path: list[str | int]
    kind: str
    message: str


@typing.final
class Passed(TypedDict):
    """What check answers where what was given makes the settings."""

    ok: Literal[True]
    notices: list[Notice]


@typing.final
class Problems(TypedDict):
    """What check answers where what was given is refused."""

    ok: Literal[False]
    problems: list[Problem]


@typing.final
class _Unasked(TypedDict):
    """What check answers where the tool refuses the question."""

    error: str


_DESCRIBED: Final = TypeAdapter(_Described)
_CHECKED: Final = TypeAdapter(Passed | Problems | _Unasked)

type _Key = tuple[str, str, str, int | None, int | None]
"""A tool's install: the distribution, its version, and the program's path,
size and modification time."""


class Refusal(Exception):  # noqa: N818 - what the server answers is a refusal
    """A request the server refuses: the HTTP status that answers it, and why.

    ``problems`` are listed beside the message, where there are any, and so is
    what a launch would replace, ``replaced``.
    """

    def __init__(
        self,
        status: int,
        message: str,
        *,
        problems: list[Problem] | None = None,
        replaced: list[Replaced] | None = None,
    ) -> None:
        """Keep the status, the message, the problems and what would be replaced."""
        self.status = status
        self.message = message
        self.problems = problems
        self.replaced = replaced
        super().__init__(message)


@dataclass(frozen=True)
class Tool:
    """An installed tool: its entry and what its description says.

    ``program`` is None where no program is found, and ``error`` says why the tool
    cannot be described, None where it is.
    """

    name: str
    distribution: str
    program: str | None
    version: str | None
    error: str | None
    commands: tuple[Row, ...] = ()


class Tools:
    """The tools installed beside the server, each described once per install."""

    def __init__(self, *, timeout: float = TIMEOUT, group: str = APPS_GROUP) -> None:
        """Find tools in an entry-point group, and give describe a timeout."""
        self.timeout = timeout
        self.group = group
        self._described: dict[_Key, Tool] = {}
        self._lock = threading.Lock()

    def read(self) -> list[Tool]:
        """Every tool installed now, by name then distribution.

        The entries are read again; the tools whose install changed, and the new
        ones, are described at the same time, in a pool of threads of Python's
        default size, and only one caller describes at a time.
        """
        with self._lock:
            tools: list[Tool] = []
            kept: dict[_Key, Tool] = {}
            asked: dict[_Key, tuple[str, str, str]] = {}
            for name, entries in _entries(self.group).items():
                if len(entries) > 1:
                    tools += _registered_twice(name, entries)
                    continue
                dist = _distribution(entries[0])
                program = _program(dist, name)
                if program is None:
                    error = (
                        f"its distribution {dist.name} installs no program named {name}"
                    )
                    tools.append(Tool(name, dist.name, None, None, error))
                    continue
                key = _key(dist, program)
                tool = self._described.get(key)
                if tool is None:
                    asked[key] = (name, dist.name, program)
                else:
                    kept[key] = tool
            with ThreadPoolExecutor() as pool:
                running = {
                    key: pool.submit(_describe, *parts, self.timeout)
                    for key, parts in asked.items()
                }
            kept |= {key: future.result() for key, future in running.items()}
            tools += kept.values()
            self._described = kept
        return sorted(tools, key=lambda tool: (tool.name, tool.distribution))


def version_text(name: str, version: str | None) -> str:
    """What ``--version`` of an app of this name and version prints."""
    return f"{name} {version}" if version else f"{name}: no version is known"


def command_of(
    tools: Sequence[Tool], app: str, words: Sequence[str]
) -> tuple[str, Row]:
    """The program of the tool named ``app`` and the row of its command.

    Raises:
        Refusal: No such tool or command (404), or it cannot be used (409).
    """
    tool = next((tool for tool in tools if tool.name == app), None)
    if tool is None:
        raise Refusal(404, f"no tool is named {app!r}")
    if tool.error is not None or tool.program is None:
        raise Refusal(409, f"{app} cannot be described: {tool.error}")
    row = next((row for row in tool.commands if row["words"] == list(words)), None)
    if row is None:
        raise Refusal(404, f"{app} has no command {' '.join(words)!r}")
    if "error" in row:
        label = " ".join((app, *words))
        raise Refusal(409, f"{label} cannot be used: {row['error']}")
    return tool.program, row


def checked(
    tools: Sequence[Tool], app: str, words: Sequence[str], given: JsonValue
) -> Passed | Problems:
    """Whether what was given makes a command's settings, as the page's check asks.

    The command is found, a value given at a secret refused, the tool asked, and
    the problem of a missing secret the job reads dropped from its answer.

    Raises:
        Refusal: The command or a secret is refused, or the tool does not answer.
    """
    program, row = command_of(tools, app, words)
    refuse_secrets(" ".join((app, *words)), row, given)
    return without_read_secrets(row, check(program, words, given))


def refuse_secrets(label: str, row: Row, given: object) -> None:
    """Refuse a value given at a secret setting: no secret passes the server.

    A setting is matched under any of its input keys, an alias path followed
    through what was given (``_given_at``), and its field name
    (``_looked_under``), at any depth through the nested models its description
    goes into; a root model's secret setting is refused whatever was given. A
    secret that must be given (``_demanded``) and that the job reads from no
    variable (``_reads_variable``), or a root model's, which the server cannot
    leave out, refuses the command with these settings (409), as a missing one
    does; any other is refused with where the job reads it (400).
    """
    description = typing.cast("Description", row.get("description"))
    settings = description["settings"]
    schema = description["schema"]
    defs = schema.get("$defs", {})
    if description["root"]:
        root = settings["root"]
        found = [("root", root, schema)] if root["secret"] else []
    else:
        found = list(_secrets(settings, schema, defs, given, ""))
    variables = "file_only" not in row["marks"]
    required = [
        each[:2]
        for each in found
        if _demanded(each[1], each[2], defs)
        and (description["root"] or not _reads_variable(each[1], variables=variables))
    ]
    if required:
        raise _unlaunchable(label, _once(required))
    if found:
        told = [_secret(*each, defs, variables=variables) for each in found]
        raise Refusal(400, "; ".join(told))


def without_read_secrets(row: Row, answer: Passed | Problems) -> Passed | Problems:
    """A check's answer without the problem of a missing secret the job reads.

    The machine entry reads no environment variable, so the check reports a
    secret that must be given missing, also one that the job reads from its
    variable where it runs (``_reads_variable``); that problem is dropped, so
    that a check accepts what a launch lets through. An answer left with no
    problem passes, with no notice.
    """
    if answer["ok"]:
        return answer
    description = typing.cast("Description", row.get("description"))
    schema = description["schema"]
    defs = schema.get("$defs", {})
    variables = "file_only" not in row["marks"]
    kept = [
        problem
        for problem in answer["problems"]
        if not (
            problem["kind"] == "missing"
            and (
                place := _setting_at(
                    description["settings"], schema, defs, problem["path"]
                )
            )
            and _demanded(*place, defs)
            and _reads_variable(place[0], variables=variables)
        )
    ]
    if kept:
        return {"ok": False, "problems": kept}
    return {"ok": True, "notices": []}


def refuse_required_secrets(
    label: str, row: Row, given: object, problems: Sequence[Problem]
) -> None:
    """Refuse a command whose check reports a secret that must be given missing.

    It is a secret the job reads from no variable (``_reads_variable``); a null
    given there counts as missing. The machine entry reads no environment
    variable, and no secret passes the server, so the command cannot be launched
    from the server with these settings (409). A null given at a secret the job
    reads from its variable is left to the check.
    """
    description = typing.cast("Description", row.get("description"))
    schema = description["schema"]
    defs = schema.get("$defs", {})
    variables = "file_only" not in row["marks"]
    found = [
        (".".join(str(part) for part in path), place[0])
        for problem in problems
        if isinstance(problem, dict)
        and isinstance(path := problem.get("path"), list)
        and (place := _setting_at(description["settings"], schema, defs, path))
        and _demanded(*place, defs)
        and not _reads_variable(place[0], variables=variables)
        and (problem.get("kind") == "missing" or _null_at(given, path))
    ]
    if found:
        raise _unlaunchable(label, _once(found))


def _reads_variable(setting: Setting, *, variables: bool) -> bool:
    """Whether a job reads a setting from the variable it names where it runs.

    A file-only command reads no variable (``variables`` false).
    """
    hint = setting["hint"]
    return variables and hint is not None and bool(hint["envvar"])


def _demanded(setting: Setting, node: Node, defs: Node) -> bool:
    """Whether a setting is a secret that must be given.

    It is a secret value itself, not a model, list, mapping or choice that holds
    one, and it is required and cannot be null.
    """
    return (
        setting["secret"]
        and setting["required"]
        and secret_value(node, defs)
        and all(branch.get("type") != "null" for branch in branches(node, defs))
    )


def _once(found: Sequence[tuple[str, Setting]]) -> list[str]:
    """The paths found, each setting named once, by the first path it was found at."""
    named: dict[int, str] = {}
    for path, setting in found:
        named.setdefault(id(setting), path)
    return list(named.values())


def _unlaunchable(label: str, named: Sequence[str]) -> Refusal:
    """The refusal of a command whose required secrets are named."""
    what = "is a required secret" if len(named) == 1 else "are required secrets"
    msg = (
        f"{label} cannot be launched from the server with these settings: "
        f"{', '.join(named)} {what}, which cannot be given through the server"
    )
    return Refusal(409, msg)


def check(
    program: str,
    words: Sequence[str],
    given: JsonValue,
    *,
    timeout: float = TIMEOUT,
) -> Passed | Problems:
    """Ask a tool's program whether what was given makes its command's settings.

    Raises:
        Refusal: The program does not answer (502).
    """
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        file = Path(folder, "answer.json")
        try:
            done = run_tool(
                [program, *words],
                timeout=timeout,
                env={**os.environ, VARIABLE: "check", ANSWER: str(file)},
                cwd=Path(folder),
                input=json.dumps(given),
            )
        except subprocess.TimeoutExpired:
            raise Refusal(502, f"check did not answer within {timeout:g} s") from None
        except OSError as error:
            raise Refusal(502, f"{program} cannot be run: {_reason(error)}") from None
        if done.returncode not in {0, 2}:
            raise Refusal(502, _ended("check", done))
        answer = _read(file, _CHECKED)
    if answer is None:
        raise Refusal(502, "check wrote no answer")
    if "error" in answer:
        raise Refusal(502, f"check answered: {answer['error']}")
    return answer


def _entries(group: str) -> dict[str, list[metadata.EntryPoint]]:
    """The group's entry points, by their names."""
    found: dict[str, list[metadata.EntryPoint]] = {}
    for entry in metadata.entry_points(group=group):
        found.setdefault(entry.name, []).append(entry)
    return found


def _distribution(entry: metadata.EntryPoint) -> metadata.Distribution:
    """The distribution an entry was read from, which ``entry_points`` sets."""
    return typing.cast("metadata.Distribution", entry.dist)


def _registered_twice(name: str, entries: list[metadata.EntryPoint]) -> list[Tool]:
    """Each tool of a name more than one distribution registers, with that error."""
    dists = sorted((_distribution(entry) for entry in entries), key=lambda d: d.name)
    count = "two" if len(dists) == 2 else str(len(dists))  # noqa: PLR2004 - a pair
    listed = ", ".join(dist.name for dist in dists)
    error = f"{name} is registered by {count} distributions: {listed}"
    return [Tool(name, dist.name, _program(dist, name), None, error) for dist in dists]


def _program(dist: metadata.Distribution, name: str) -> str | None:
    """The file of a distribution's ``RECORD`` named so in a folder named ``bin``."""
    for file in dist.files or ():
        if file.name == name and file.parent.name == "bin":
            return os.path.normpath(str(dist.locate_file(file)))
    return None


def _key(dist: metadata.Distribution, program: str) -> _Key:
    """A tool's install; a program that cannot be read has no size or time."""
    try:
        found = Path(program).stat()
    except OSError:
        return dist.name, dist.version, program, None, None
    return dist.name, dist.version, program, found.st_size, found.st_mtime_ns


def _describe(name: str, distribution: str, program: str, timeout: float) -> Tool:
    """Run a tool's describe; the tool with its commands, or with its error."""

    def failed(error: str) -> Tool:
        return Tool(name, distribution, program, None, error)

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        file = Path(folder, "answer.json")
        try:
            done = run_tool(
                [program],
                timeout=timeout,
                env={**os.environ, VARIABLE: "describe", ANSWER: str(file)},
                cwd=Path(folder),
            )
        except subprocess.TimeoutExpired:
            return failed(f"describe did not answer within {timeout:g} s")
        except OSError as error:
            return failed(f"{program} cannot be run: {_reason(error)}")
        if done.returncode != 0:
            return failed(_ended("describe", done))
        answer = _read(file, _DESCRIBED)
    if answer is None or any(_misshapen(row) for row in answer["commands"]):
        return failed("describe wrote no answer")
    if answer["name"] != name:
        return failed(
            f"describe answered for an app named {answer['name']!r}; "
            f"the entry is named {name!r}"
        )
    commands = tuple(typing.cast("list[Row]", answer["commands"]))
    return Tool(name, distribution, program, answer["version"], None, commands)


def _misshapen(row: _Written) -> bool:
    """Whether a row holds both a description and an error, or neither."""
    return ("description" in row) == ("error" in row)


def _read[T](file: Path, shape: TypeAdapter[T]) -> T | None:
    """The JSON document a file holds, where it has the shape; else None."""
    try:
        return shape.validate_json(file.read_bytes())
    except (OSError, ValidationError):
        return None


def _ended(asked: str, done: subprocess.CompletedProcess[str]) -> str:
    """How a program that ended with another status says why."""
    said = last_line(done.stderr)
    ended = f"{asked} ended with status {done.returncode}"
    return f"{ended}: {said}" if said else ended


def _reason(error: OSError) -> str:
    return error.strerror or type(error).__name__


def _secrets(
    settings: dict[str, Setting], node: Node, defs: Node, given: object, prefix: str
) -> Iterator[tuple[str, Setting, Node]]:
    """Each secret setting a value is given at, by the keys it was given under.

    It comes with its schema node, read from its model's ``node``. An alias path
    is followed through what was given and named by its steps joined with dots
    (``auth.token``). A null holds no secret.
    """
    if not isinstance(given, Mapping):
        return
    for name, setting in settings.items():
        place = property_node(node, name, setting["keys"]) or {}
        for key in _looked_under(name, setting, settings):
            value = _given_at(given, key)
            if value is None:
                continue
            named = key if isinstance(key, str) else ".".join(map(str, key))
            path = f"{prefix}{named}"
            nested = setting["settings"]
            if nested is not None and isinstance(value, Mapping):
                inner = model_node(place, defs) or {}
                yield from _secrets(nested, inner, defs, value, f"{path}.")
            elif setting["secret"]:
                yield path, setting, place


def _given_at(given: Mapping[str, object], key: Key) -> object:
    """What was given under a key, an alias path followed as pydantic reads it.

    A text step goes into a mapping and a number step into a list, from its
    end where it is negative; None where a step finds nothing there.
    """
    if isinstance(key, str):
        return given.get(key)
    found: object = given
    for step in key:
        if isinstance(step, str) and isinstance(found, Mapping):
            found = found.get(step)
        elif (
            isinstance(step, int)
            and isinstance(found, list)
            and -len(found) <= step < len(found)
        ):
            found = found[step]
        else:
            return None
    return found


def _looked_under(
    name: str, setting: Setting, settings: dict[str, Setting]
) -> list[Key]:
    """The keys a value of a setting is looked for under: its input keys, and its name.

    A model that ignores keys it does not know passes a value under a field's
    name that is no input key, and the job's settings are written with it, so
    the name is looked under too, where no setting of the model reads it.
    """
    if any(
        (key if isinstance(key, str) else key[0]) == name
        for each in settings.values()
        for key in each["keys"]
    ):
        return setting["keys"]
    return [*setting["keys"], name]


def _same_steps(path: Sequence[JsonValue], steps: Sequence[str | int]) -> bool:
    """Whether ``path`` starts with ``steps``, keeping bools apart from ints."""
    return len(path) >= len(steps) and all(
        each == step and isinstance(each, bool) == isinstance(step, bool)
        for each, step in zip(path, steps, strict=False)
    )


def _setting_at(
    settings: dict[str, Setting], node: Node, defs: Node, path: Sequence[JsonValue]
) -> tuple[Setting, Node] | None:
    """The setting a problem's path names, with its schema node; None for none.

    The path is followed through nested models, from the model's ``node``,
    matching both text keys and multi-step alias paths.
    """
    if not path:
        return None
    for name, setting in settings.items():
        for key in setting["keys"]:
            steps = [key] if isinstance(key, str) else key
            if not _same_steps(path, steps):
                continue
            end = len(steps)
            prop = property_node(node, name, setting["keys"]) or {}
            if end == len(path):
                return setting, prop
            nested = setting["settings"]
            if nested is not None:
                inner = model_node(prop, defs) or {}
                found = _setting_at(nested, inner, defs, path[end:])
                if found is not None:
                    return found
    return None


_MISSING = object()


def _null_at(given: object, path: Sequence[JsonValue]) -> bool:
    """Whether what was given holds a null at a problem's path."""
    return at_path(given, path, _MISSING) is None


def _secret(
    path: str, setting: Setting, node: Node, defs: Node, *, variables: bool
) -> str:
    """The refusal of a value given at a secret setting.

    Where the setting holds a secret in a part of its value, the server cannot
    tell which. A file-only command reads no variable (``variables`` false).
    """
    if secret_value(node, defs):
        told = f"{path}: a secret does not pass through the server"
    else:
        told = (
            f"{path}: the server cannot tell which part of this setting's value is "
            "a secret, so no value of it passes through the server"
        )
    variable = setting["hint"]["envvar"] if setting["hint"] and variables else None
    if variable:
        return f"{told}; the job reads it from {variable} where it runs"
    return f"{told}, and this setting reads no environment variable"
