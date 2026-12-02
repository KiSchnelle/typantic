"""What a launch or a run again would write over, looked for on this machine.

The output settings are walked once (``output_paths``): each setting marked
``Output()``, inside a nested model or as a root model's value too, takes
every value given under any of its keys, an alias path followed step by step,
else its schema default, and a list of paths is taken path by path; ``walked``
also names each value that is neither null, a text nor a list of texts, which
the look passes over. An optional nested model that is omitted or null is not
walked into. What is looked for
is, for each such path, a regular file that is there, a folder that holds at
least one entry or that cannot be looked into, and a path whose kind cannot be
seen, as under a folder that may not be searched (``look``, on the disk); and a
path that is, lies inside, or holds an output of a writer (``met``, against
the writers the jobs hold when it is called, comparing both lexical and
symlink-resolved paths): a job that has not ended, which
may not have written anything yet, or a launch or a run again that has claimed
its output paths and whose job does not stand among the jobs as not ended yet.
The paths are placed first (``placed``), with nothing read, so that the writers
can be met before the disk is looked at, and ``found`` lists both. A job
launched or run again in the server's life is compared by every output path
the walk found for it, a list's paths included; one read at the server's start
by the single paths its record holds and their other readings, so that the
paths of its lists, and an output read only through an alias path, are not
compared. A path that is not
there, an empty folder, and any other kind of entry count for nothing.

A relative path lies in the job's folder. At a launch that folder is not made
yet: a relative path that stays inside it counts for nothing, and one that
climbs out of it with ``..`` is looked at where it lands, under the store's
jobs. A path is looked at also where a tool may read it otherwise
(``readings``), under its setting's key: where the home folder puts a ``~``,
and where the server's environment puts a variable. ``/dev/null``,
``/dev/stdout`` and ``/dev/stderr``, each written just so (``WRITTEN``), are
not looked at, nor met. The server looks on its own machine only; an output
that is not given and has no default in the schema is not looked at, nor is an
output setting inside a nested model that the form shows as one value, as where
the model's default holds values or is made by a factory.
"""

import os
import re
import stat
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Final, Literal, NamedTuple, TypedDict

from ..description import (
    Description,
    Key,
    Node,
    Setting,
    model_node,
    property_node,
    resolve,
)

WRITTEN: Final = frozenset({"/dev/null", "/dev/stdout", "/dev/stderr"})
"""The paths a launch writes that are not looked at, and that an AI program's
launch may write in a closed place all the same, each written just so: another
spelling of one is judged where it lies."""

WORKING: Final = re.compile(r"\$(?:PWD(?![A-Za-z0-9_])|\{PWD\})")
"""``$PWD`` or ``${PWD}``: the folder a job's shell runs in."""

_STARTING: Final = re.compile(rf"/*(?:{WORKING.pattern})")
"""``WORKING`` at a path's start, behind any slashes: an absolute folder that
follows slashes is that folder."""

SIBLING: Final = "PWD"
"""What stands for the job folder's own name in a path beside it."""


class Replaced(TypedDict):
    """One thing a launch or a run again would write over.

    Attributes:
        kind: ``run`` for the earlier run's files, ``file`` for a file there,
            ``folder`` for a folder that holds something or cannot be looked
            into, or a path whose kind cannot be seen, ``job`` for the output
            of a job that has not ended or of a launch or a run again under
            way.
        setting: The output setting's dotted key, with ``[n]`` for a list's
            path; None for a run.
        path: The path, absolute: the job's folder for a run.
        said: What it is, as a sentence names it.
    """

    kind: Literal["run", "file", "folder", "job"]
    setting: str | None
    path: str
    said: str


type _Held = Literal["file", "folder", "closed", "unseen"]
"""What lies at a path: a file, a folder that holds something, a folder that
cannot be looked into, or what cannot be seen."""


class Placed(NamedTuple):
    """One output path of a launch or a run again, placed.

    Attributes:
        key: Its setting's dotted key, with ``[n]`` for a list's path.
        path: Where it lies, absolute and normalised.
    """

    key: str
    path: str


class Looked(NamedTuple):
    """One output path of a launch or a run again, placed, and what lies there.

    Attributes:
        key: Its setting's dotted key, with ``[n]`` for a list's path.
        path: Where it lies, absolute and normalised.
        held: What lies there that a write would replace; None for nothing.
    """

    key: str
    path: str
    held: _Held | None


class OutputPath(NamedTuple):
    """One output path a launch gives.

    Attributes:
        key: Its setting's dotted key, with ``[n]`` for a list's path.
        value: The path as given or defaulted.
        recorded: A job's record names it: it is no path of a list, and its
            setting is read under a name, not only through an alias path.
    """

    key: str
    value: str
    recorded: bool


def output_paths(description: Description, given: object) -> list[OutputPath]:
    """Each output path given, else defaulted, in the order of the settings.

    A setting's key is the dotted path of its first keys, an alias path's
    steps among them, with ``[n]`` for an index; a list's paths are each under
    that key with ``[n]``, and what is not text is passed over.
    """
    return walked(description, given)[0]


def walked(
    description: Description, given: object
) -> tuple[list[OutputPath], list[str]]:
    """Each output path, as ``output_paths`` finds it, and the values not read.

    The second list holds the key of each output setting whose value is
    neither null, a text nor a list, and of each value of a list that is not
    a text, in the order of the settings.
    """
    schema = description["schema"]
    defs = schema.get("$defs", {})
    found: list[OutputPath] = []
    unread: list[str] = []
    if description["root"]:
        if description["settings"]["root"]["output"]:
            _kept("root", given, (found, unread), recorded=True)
        return found, unread
    _walk(
        description["settings"],
        resolve(schema, defs),
        defs,
        given,
        "",
        (found, unread),
    )
    return found, unread


def _walk(  # noqa: PLR0913, PLR0917 - one level of the walk
    settings: dict[str, Setting],
    node: Node,
    defs: Node,
    given: object,
    prefix: str,
    kept: tuple[list[OutputPath], list[str]],
    *,
    recorded: bool = True,
) -> None:
    for name, setting in settings.items():
        keys = setting["keys"]
        prop = property_node(node, name, keys) or {}
        values = _given_all(given, keys)
        key = f"{prefix}{_named(keys[0])}"
        named = isinstance(keys[0], str) and recorded
        nested = setting["settings"]
        if nested is not None:
            _walk_nested(nested, prop, defs, values, f"{key}.", kept, recorded=named)
            continue
        if not setting["output"]:
            continue
        if not values:
            _kept(key, prop.get("default"), kept, recorded=named)
            continue
        for value in values:
            _kept(key, value, kept, recorded=named)


def _walk_nested(  # noqa: PLR0913, PLR0917 - one nested model of the walk
    nested: dict[str, Setting],
    prop: Node,
    defs: Node,
    values: Sequence[object],
    prefix: str,
    kept: tuple[list[OutputPath], list[str]],
    *,
    recorded: bool,
) -> None:
    """Walk a nested model where it is given as a mapping, or not defaulted null."""
    inner = model_node(prop, defs) or {}
    if values:
        for value in values:
            if isinstance(value, dict):
                _walk(nested, inner, defs, value, prefix, kept, recorded=recorded)
            elif value is not None and _has_output(nested):
                kept[1].append(prefix.removesuffix("."))
    elif "default" not in prop or prop["default"] is not None:
        _walk(nested, inner, defs, {}, prefix, kept, recorded=recorded)


def _has_output(settings: dict[str, Setting]) -> bool:
    """Whether a model or any of its nested models holds an ``Output()`` setting."""
    return any(
        setting["output"]
        or (setting["settings"] is not None and _has_output(setting["settings"]))
        for setting in settings.values()
    )


def _kept(
    key: str,
    value: object,
    kept: tuple[list[OutputPath], list[str]],
    *,
    recorded: bool,
) -> None:
    """An output setting's value: each path it holds, or the key of what is not read."""
    found, unread = kept
    if isinstance(value, str):
        found.append(OutputPath(key, value, recorded=recorded))
    elif isinstance(value, list):
        for at, each in enumerate(value):
            if isinstance(each, str):
                found.append(OutputPath(f"{key}[{at}]", each, recorded=False))
            else:
                unread.append(f"{key}[{at}]")
    elif value is not None:
        unread.append(key)


def _given_all(given: object, keys: Sequence[Key]) -> list[object]:
    """Every value given under any of a setting's keys, in key order.

    An alias path holds one where each of its steps does: a name in a mapping,
    an index in a list, from its end where it is below zero.
    """
    found: list[object] = []
    for key in keys:
        value = given
        for step in [key] if isinstance(key, str) else key:
            if isinstance(value, dict) and isinstance(step, str) and step in value:
                value = value[step]
            elif isinstance(value, list) and isinstance(step, int):
                if not -len(value) <= step < len(value):
                    break
                value = value[step]
            else:
                break
        else:
            found.append(value)
    return found


def _named(key: Key) -> str:
    """A key as a setting's dotted key names it: an index as ``[n]``."""
    if isinstance(key, str):
        return key
    named = ""
    for step in key:
        if isinstance(step, int):
            named += f"[{step}]"
        else:
            named += f".{step}" if named else step
    return named


class Writer(NamedTuple):
    """What writes where a launch or a run again may: a job, or a launch under way.

    Attributes:
        of: What it is, as a sentence names it after "the output of".
        paths: Its output paths, absolute.
    """

    of: str
    paths: Sequence[str]


def placed(
    description: Description,
    given: object,
    *,
    folder: Path | None,
    jobs: Path,
) -> list[Placed]:
    """Where each output path of a launch or a run again lies, nothing read.

    ``folder`` is the job's folder at a run again, None at a launch, whose job
    gets a folder under ``jobs`` once it is taken; a path that counts for
    nothing where it lies is left out.
    """
    found: list[Placed] = []
    for output in output_paths(description, given):
        for value in (output.value, *readings(output.value)):
            path = None if value in WRITTEN else _placed(value, folder, jobs)
            if path is not None:
                found.append(Placed(output.key, path))
    return found


def readings(value: str) -> list[str]:
    """The other texts a tool may read a path as, as many tools expand it.

    Where the home folder puts a ``~`` at its start (``~`` the server's
    account's home, ``~NAME`` that of the account NAME); where ``$PWD`` at
    its start puts it, which is the job's folder (``from_folder``); where
    the server's environment puts its other variables (``$NAME``,
    ``${NAME}``, as ``os.path.expandvars`` reads them); and the home's
    reading of the latter. Each differs from the path and from the others;
    none where none does.
    """
    found: list[str] = []
    here = from_folder(value)
    varied = os.path.expandvars(here)
    for reading in (_at_home(value), here, varied, _at_home(varied)):
        if reading is not None and reading != value and reading not in found:
            found.append(reading)
    return found


def from_folder(value: str) -> str:
    """A path that starts with ``$PWD`` or ``${PWD}``, as read in the job's folder.

    The job's shell sets ``PWD`` when it enters the job's folder, so a tool
    that expands the variable reads the path from there, whatever ``PWD`` is
    for the server: the path is given back relative to the job's folder, as
    a relative output path is judged. What follows the variable without a
    separator names a sibling of the folder (``SIBLING`` stands for the
    folder's own name, which a launch does not know yet). Slashes before
    the variable change nothing, the folder being absolute. Any other path
    is given back as it is.
    """
    match = _STARTING.match(value)
    if match is None:
        return value
    rest = value[match.end() :]
    if not rest or rest.startswith(os.sep):
        return f"{os.curdir}{rest}"
    return f"{os.pardir}{os.sep}{SIBLING}{rest}"


def _at_home(value: str) -> str | None:
    """Where the home folder puts a path that begins with ``~``; else None."""
    if not value.startswith("~"):
        return None
    try:
        return os.path.expanduser(value)  # noqa: PTH111 - a path as text
    except ValueError:
        return None


class Reached(NamedTuple):
    """A writer whose paths were looked up: what ``met`` compares, nothing read.

    Attributes:
        of: What it is, as ``Writer.of``.
        paths: Its paths, each as it is written and as its links resolve.
        above: Every folder above one of ``paths``.
    """

    of: str
    paths: frozenset[str]
    above: frozenset[str]


def reached(writer: Writer) -> Reached:
    """A writer's paths, lexical and resolved, and the folders above them.

    The disk is read here, once for a writer, so that ``met`` reads nothing.
    """
    forms = frozenset(form for path in writer.paths for form in _forms(path))
    above = frozenset(folder for path in forms for folder in _above(path))
    return Reached(writer.of, forms, above)


def forms(placed: Sequence[Placed]) -> list[tuple[str, ...]]:
    """Each placed path as it is written and, where it differs, as it resolves.

    The disk is read here, so that ``met`` reads nothing.
    """
    return [_forms(each.path) for each in placed]


def met(placed: Sequence[Sequence[str]], writing: Sequence[Reached]) -> list[list[str]]:
    """For each path placed, what each writer it meets is, in the writers' order.

    ``placed`` holds each path's forms (``forms``), ``writing`` each writer as
    ``reached`` made it: nothing is read here, so it may run under a lock. A
    path meets a writer where one of its forms is one of the writer's paths,
    lies inside one, or holds one: where it, or a folder above it, is among
    the writer's paths, or it is among the folders above them. The time grows
    with the number of paths and their depth, not with the product of the two
    counts.
    """
    return [
        [
            writer.of
            for writer in writing
            if any(_meets(form, writer.paths, writer.above) for form in each)
        ]
        for each in placed
    ]


def look(placed: Sequence[Placed]) -> list[Looked]:
    """What lies at each path placed, read on the disk."""
    return [Looked(each.key, each.path, _held(each.path)) for each in placed]


def found(looked: Sequence[Looked], met: Sequence[Sequence[str]]) -> list[Replaced]:
    """What the paths looked at would write over, path by path.

    ``met`` holds, for each path in the same order, the writers it meets
    (``met``). For each path, what lies there, then each writer it meets.
    """
    told: list[Replaced] = []
    for each, writers in zip(looked, met, strict=True):
        if each.held is not None:
            told.append(_entry(each.key, each.path, each.held))
        told.extend(
            {
                "kind": "job",
                "setting": each.key,
                "path": each.path,
                "said": f"{each.key}: {each.path}, the output of {of}",
            }
            for of in writers
        )
    return told


def _placed(value: str, folder: Path | None, jobs: Path) -> str | None:
    """Where a path lies, absolute and normalised.

    A relative path lies in the job's folder; where it is not made yet, one
    that stays inside it is None, and one that climbs out lands under ``jobs``.
    """
    if folder is not None or os.path.isabs(value):  # noqa: PTH117 - a path as text
        return os.path.normpath(os.path.join(folder or jobs, value))  # noqa: PTH118 - an absolute value stays
    relative = os.path.normpath(value)
    if relative == os.pardir:
        return str(jobs)
    climbs = f"{os.pardir}{os.sep}"
    if not relative.startswith(climbs):
        return None
    return os.path.normpath(os.path.join(jobs, relative[len(climbs) :]))  # noqa: PTH118 - a path as text


def _held(path: str) -> _Held | None:
    """What lies at a path that a write would replace; None for nothing."""
    try:
        mode = os.stat(path).st_mode  # noqa: PTH116 - a path as text
    except (FileNotFoundError, NotADirectoryError, ValueError):
        return None
    except OSError:
        return "unseen"
    if stat.S_ISREG(mode):
        return "file"
    if not stat.S_ISDIR(mode):
        return None
    try:
        with os.scandir(path) as entries:
            return "folder" if next(entries, None) is not None else None
    except OSError:
        return "closed"


def _entry(key: str, path: str, held: _Held) -> Replaced:
    if held == "file":
        return {
            "kind": "file",
            "setting": key,
            "path": path,
            "said": f"{key}: the file {path}",
        }
    if held == "folder":
        said = f"{key}: the folder {path} and what it holds"
    elif held == "closed":
        said = f"{key}: the folder {path}, which cannot be looked into"
    else:
        said = f"{key}: {path}, which cannot be looked into"
    return {"kind": "folder", "setting": key, "path": path, "said": said}


def normalised(path: str) -> str:
    """A path normalised, two leading separators taken as one.

    ``os.path.normpath`` keeps exactly two leading separators, which name the
    place that one names.
    """
    normal = os.path.normpath(path)
    return normal[1:] if normal.startswith(os.sep * 2) else normal


def _forms(path: str) -> tuple[str, ...]:
    """A path's normalised lexical form, plus its resolved form where it differs."""
    normal = normalised(path)
    try:
        real = normalised(str(Path(path).resolve()))
    except (OSError, RuntimeError, ValueError):
        return (normal,)
    return (normal,) if real == normal else (normal, real)


def _meets(path: str, paths: frozenset[str], above: frozenset[str]) -> bool:
    """Whether a path is one of ``paths``, lies inside one, or holds one."""
    return (
        path in paths
        or path in above
        or any(folder in paths for folder in _above(path))
    )


def _above(path: str) -> Iterator[str]:
    """Each folder above a path, the nearest first, up to its root."""
    parent = os.path.dirname(path)  # noqa: PTH120 - a path as text
    while parent != path:
        yield parent
        path, parent = parent, os.path.dirname(parent)  # noqa: PTH120 - a path as text
