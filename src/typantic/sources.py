"""The sources of what was given besides the words of a line, and which one wins.

The config file holds a mapping of settings in their input keys, or a root
model's value; a top level that is no mapping is refused for any other model.
A file that holds no document gives nothing, and says so as a warning. The
file is named in every message about a value it gave.

A setting is read from an environment variable only where its ``Hint`` names
one; there is no prefix that would read a stray variable. The variable of a
boolean pair or of one value is read as a flag's text is (``reading.read``); the
variable of any other option holds one JSON document. A variable is never read
as ``@PATH``, and an empty one is not given: that is how a shell clears one.

Sources are merged lowest first: the model's defaults, which are never placed
and which pydantic fills, then the config file, the environment and the command
line. Before they meet, every key a source gives is brought to its setting's
first input key, at every level the description goes into, so that two
spellings of one setting never meet. A value lands at its key path and the keys
of the sources below it stay: inside a nested model with a flag per field per
inner key, while a list, a tuple or a JSON value replaces whole.

Once they are merged, a required secret of one value that no source gave is
asked for with hidden input, where there is a terminal to ask at; the answers
are one more source, above the others.
"""

import functools
import typing
from collections.abc import Callable, Mapping, Sequence

from .description import Description, Node, Setting
from .documents import document, read_file
from .line import NOTHING, Given, Misread, named
from .options import Option
from .reading import ReadError, read


def settings_file(
    path: str,
    options: Sequence[Option],
    description: Description,
) -> Given:
    """What the config file at a path gives a command.

    Args:
        path: The path the line names.
        options: The command's options.
        description: The description of the command's model.
    """
    root = description["root"]
    given = Given(root=root, file=path)
    try:
        contents = read_file(path)
    except ReadError as error:
        given.problems.append(Misread(path, str(error)))
        return given
    if contents.empty is not None:
        given.warnings.append(f"{path} sets nothing; {contents.empty}")
        return given
    held = found = contents.value
    if isinstance(held, dict) and not root:
        found = normalized(description["settings"], held)
    elif not root:
        message = "its top level is no mapping of settings (key: value)"
        given.problems.append(Misread(path, message))
        return given
    given.held = held
    given.origins = {
        option.path: path for option in options if _holds(found, option.path)
    }
    return given


def variables(options: Sequence[Option], defs: Node, env: Mapping[str, str]) -> Given:
    """What the environment variables the options name give a command.

    Args:
        options: The command's options.
        defs: The definitions of its schema, which ``$ref`` points into.
        env: The environment.
    """
    given = Given(root=any(not option.path for option in options))
    for option in options:
        if option.envvar is None:
            continue
        text = env.get(option.envvar, "")
        if not text:
            continue
        if option.kind in {"switch", "text"}:
            value = functools.partial(read, text, option.places[0], defs)
        else:
            value = functools.partial(document, text)
        given.found(option, f"${option.envvar}", value)
    return given


def merged(description: Description, sources: Sequence[object]) -> object:
    """What the sources give together, each above the ones before it.

    Args:
        description: The description of the command's model.
        sources: What each source gives, lowest first: a mapping in input keys;
            for a root model its value, or ``NOTHING``.

    Returns:
        A sparse mapping in input keys; for a root model the value of the
        highest source that gives one, or ``NOTHING``.
    """
    if description["root"]:
        values = [source for source in sources if source is not NOTHING]
        return values[-1] if values else NOTHING
    settings = description["settings"]
    given: dict[str, object] = {}
    for source in sources:
        mapping = typing.cast("Mapping[str, object]", source)
        given = _over(settings, given, normalized(settings, mapping))
    return given


def asked(
    options: Sequence[Option],
    defs: Node,
    given: object,
    ask: Callable[[str], str],
) -> Given:
    """The answers to what is asked for: each required secret of one value missing.

    A secret is missing where what was given holds nothing at its key path, which
    every input key of it reaches once the sources are merged. Inside a nested
    model it is asked for only where that model is given or required. The prompt
    names the flag; an empty answer, or the end of input, leaves it missing, and
    any other is read as a flag's text is at the secret's place.

    Args:
        options: The command's options.
        defs: The definitions of its schema, which ``$ref`` points into.
        given: What the sources give together.
        ask: Asks with hidden input and returns the answer; raises ``EOFError``
            at the end of input.
    """
    answers = Given(root=any(not option.path for option in options))
    for option in options:
        needed = option.kind == "text" and option.secret and option.required
        if not needed or not _missing(option, options, given):
            continue
        where = named(option)
        try:
            text = ask(f"{where} (secret, not shown): ")
        except EOFError:
            continue
        if text:
            answers.found(
                option, where, functools.partial(read, text, option.places[0], defs)
            )
    return answers


def normalized(
    settings: dict[str, Setting],
    given: Mapping[str, object],
) -> dict[str, object]:
    """What a source gives, each setting under its first input key.

    It goes into the nested models the description goes into. A setting given
    under two of its keys keeps both, which validation refuses.
    """
    found = dict(given)
    for setting in settings.values():
        keys = [key for key in setting["keys"] if isinstance(key, str)]
        present = [key for key in keys if key in found]
        if len(present) != 1:
            continue
        value = found.pop(present[0])
        nested = setting["settings"]
        if nested is not None and isinstance(value, Mapping):
            value = normalized(nested, value)
        found[keys[0]] = value
    return found


def _over(
    settings: dict[str, Setting],
    below: Mapping[str, object],
    above: Mapping[str, object],
) -> dict[str, object]:
    """One source laid over another: per key, and per inner key of a nested model."""
    nested = {
        key: setting["settings"]
        for setting in settings.values()
        if setting["settings"] is not None
        for key in setting["keys"][:1]
        if isinstance(key, str)
    }
    given = dict(below)
    for key, value in above.items():
        inner = nested.get(key)
        under = given.get(key)
        if (
            inner is not None
            and isinstance(value, Mapping)
            and isinstance(under, Mapping)
        ):
            given[key] = _over(inner, under, value)
        else:
            given[key] = value
    return given


def _holds(given: object, path: tuple[str, ...]) -> bool:
    """Whether a mapping holds something at a key path; any value holds the top."""
    for key in path:
        if not isinstance(given, Mapping) or key not in given:
            return False
        given = given[key]
    return True


def _missing(option: Option, options: Sequence[Option], given: object) -> bool:
    """Whether nothing is given for an option where its model is given or required."""
    if not option.path:
        return given is NOTHING
    holder = given
    for depth, key in enumerate(option.path):
        if not isinstance(holder, Mapping):
            return False
        if key not in holder:
            return all(
                other.required
                for other in options
                if other.kind == "nested"
                and depth < len(other.path) < len(option.path)
                and option.path[: len(other.path)] == other.path
            )
        holder = holder[key]
    return False
