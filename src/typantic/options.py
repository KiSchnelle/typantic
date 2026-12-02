"""Which option a setting gets on the command line.

``assign`` reads a model's description, and its fields' annotations and
defaults, and gives each setting one option, in the order the settings are
declared, the settings of a nested model after it:

- ``none``: it cannot be set, as the description says.
- ``nested``: a nested model the description goes into; its settings follow,
  their flags starting with its own: ``--window-low``.
- ``switch``: every value but null is a boolean: ``--fast`` and ``--no-fast``.
- ``text``: one scalar value, read from its text: ``--width 640``.
- ``repeated``: a list of scalars, one item per use: ``--tag a --tag b``.
- ``tuple``: a fixed number of scalars after one flag: ``--size 640 480``.
- ``json``: anything else, one JSON document: a mapping, a list of structures,
  a nested model that is one value.

A secret setting that is one scalar is ``text``, and any other secret is
``json``. A ``Hint`` makes a ``text`` or ``repeated`` setting positional, and
gives a setting its short flag, its variable, or a flag in place of the one
its key makes. A root model's one setting is the option ``--value``.

The model is refused with every problem at once: the core's, and a key that
makes no flag, two settings that take one flag or variable, a reserved flag, a
positional setting that cannot be one or cannot follow the one before, and a
``Hint`` that makes positional, or gives a short flag or a variable to, a
setting that cannot be set.
"""

import re
import typing
from collections.abc import Iterator
from typing import Literal, NamedTuple

from pydantic import BaseModel
from pydantic.fields import FieldInfo

from . import validation
from .description import (
    MARK,
    ModelError,
    Node,
    Setting,
    branches,
    describe,
    model_node,
    one_model_class,
    property_node,
    resolve,
)
from .markers import Value
from .reading import member_kinds

type Kind = Literal["none", "nested", "switch", "text", "repeated", "tuple", "json"]
"""The kind of option a setting gets."""

RESERVED = {
    "--help": "help",
    "-h": "help",
    "--config": "the config file",
    "--generate-config": "the config template",
}
"""The flags of every command, which no setting takes, with what each is for."""

APP_OPTIONS = {"--version": "the app's version", "--completion": "completion"}
"""The app's own flags, which no setting of a root command takes either."""

_OWN = re.compile(r"[a-z][a-z0-9]*(-[a-z0-9]+)*")
"""The part of a flag a key makes."""


class Default(NamedTuple):
    """What an option shows as its default.

    Attributes:
        shown: ``stated``: the description states it, as ``value``, or it is
            None, which a secret setting's description leaves out;
            ``computed``: a factory makes it when the command runs;
            ``unstated``: it has no JSON form; ``none``: the setting is
            required, or secret with a default other than None.
        value: The default as JSON, where it is stated.
    """

    shown: Literal["stated", "computed", "unstated", "none"]
    value: object = None


class Option(NamedTuple):
    """The option one setting gets.

    Attributes:
        name: The setting's name, after its nested model's: ``window.low``.
        path: The input keys it is given under, from the top; none for a root
            model's value.
        kind: The kind of option.
        flag: Its long flag; for a ``nested`` model the start of its settings'
            flags; None for a positional setting and one that cannot be set.
        short: Its short flag, or None.
        envvar: The environment variable it is read from, or None.
        positional: It is given as a positional argument.
        group: The help group and form section it is shown in, or None.
        required: It has no default.
        secret: It is secret.
        default: What it shows as its default.
        node: Its schema node; None where pydantic's schema leaves it out.
        places: The schema node each value's text is read at
            (``reading.read``): the setting's own for ``switch`` and ``text``,
            its item's for ``repeated`` and one per slot for ``tuple``; none for
            any other.
        why: Why it cannot be set, or why a nested model is one value; or None.
        applies_when: The alternatives under which it counts, each the values
            the settings of its model that it names must all have; None where
            it always counts.
    """

    name: str
    path: tuple[str, ...]
    kind: Kind
    flag: str | None
    short: str | None
    envvar: str | None
    positional: bool
    group: str | None
    required: bool
    secret: bool
    default: Default
    node: Node | None
    places: tuple[Node, ...]
    why: str | None
    applies_when: list[dict[str, list[Value]]] | None

    @property
    def negative(self) -> str | None:
        """The flag that sets a switch false, ``--no-fast``; None for any other."""
        if self.kind != "switch" or self.flag is None:
            return None
        return f"--no-{self.flag[2:]}"


def assign(
    model: type[BaseModel],
    *,
    root_command: bool = False,
) -> tuple[Option, ...]:
    """The option each setting of a model gets.

    Args:
        model: The settings model.
        root_command: The command is the app's root command, whose options sit
            beside the app's own.

    Raises:
        ModelError: The core refuses the model, or the command line cannot serve
            it; every problem is named.
    """
    try:
        validation.check(model)
    except ModelError as error:
        problems = list(error.problems)
    else:
        problems = []
    description = describe(model)
    schema = description["schema"]
    walk = _Walk(schema.get("$defs", {}), [], problems)
    top = resolve(schema, walk.defs)
    if description["root"]:
        root = description["settings"]["root"]
        walk.one(model, "root", root, top, _Place("root", own="value"))
    else:
        walk.model(model, description["settings"], top, _Place())
    reserved = {**RESERVED, **(APP_OPTIONS if root_command else {})}
    problems += _taken(walk.found, reserved)
    problems += _positionals(walk.found)
    if problems:
        raise ModelError(model, problems)
    return tuple(walk.found)


class _Place(NamedTuple):
    """Where a setting sits: its name, its flag's prefix and own part, its keys."""

    name: str = ""
    prefix: str = ""
    own: str = ""
    path: tuple[str, ...] = ()


class _Walk(NamedTuple):
    """The options found so far, and the problems."""

    defs: Node
    found: list[Option]
    problems: list[str]

    def model(
        self,
        model: type[BaseModel],
        settings: dict[str, Setting],
        node: Node,
        within: _Place,
    ) -> None:
        for name, setting in settings.items():
            key = next((k for k in setting["keys"] if isinstance(k, str)), name)
            place = _Place(
                f"{within.name}{name}",
                within.prefix,
                _kebab(key),
                (*within.path, key),
            )
            prop = property_node(node, name, setting["keys"])
            self.one(model, name, setting, prop, place)

    def one(
        self,
        model: type[BaseModel],
        name: str,
        setting: Setting,
        node: Node | None,
        place: _Place,
    ) -> None:
        field = model.model_fields[name]
        hint = setting["hint"]
        written = None if hint is None else hint["flag"]
        base = f"{place.prefix}{place.own}" if written is None else written[2:]
        kind, places, why = _kind(setting, node, self.defs)
        positional = hint is not None and hint["positional"]
        option = Option(
            name=place.name,
            path=place.path,
            kind=kind,
            flag=None if positional or kind == "none" else f"--{base}",
            short=None if hint is None else hint["short"],
            envvar=None if hint is None else hint["envvar"],
            positional=positional,
            group=setting["group"],
            required=setting["required"],
            secret=setting["secret"],
            default=_default(field, node, secret=setting["secret"]),
            node=node,
            places=places,
            why=why,
            applies_when=setting["applies_when"],
        )
        self.found.append(option)
        own_flag = written is None and option.flag is not None
        if own_flag and not _OWN.fullmatch(place.own):
            self.problems.append(
                f"{option.name}: its key makes no flag ({option.flag!r}); give it "
                "Hint(flag=...)",
            )
        self.problems.extend(_refusals(option))
        if kind == "nested":
            cls = typing.cast("type[BaseModel]", one_model_class(field.annotation))
            settings = typing.cast("dict[str, Setting]", setting["settings"])
            inner = typing.cast(
                "Node", model_node(typing.cast("Node", node), self.defs)
            )
            within = _Place(f"{place.name}.", f"{base}-", path=place.path)
            self.model(cls, settings, inner, within)


def _kind(
    setting: Setting,
    node: Node | None,
    defs: Node,
) -> tuple[Kind, tuple[Node, ...], str | None]:
    """The kind of option a setting gets, where its values are read, and why."""
    if node is None or not setting["settable"]:
        return "none", (), setting["why"]
    if setting["settings"] is not None:
        return "nested", (), None
    if setting["whole"] is not None:
        return "json", (), setting["whole"]
    kind, places = _shape(node, defs)
    if setting["secret"] and kind == "switch":
        return "text", places, None
    if setting["secret"] and kind != "text":
        return "json", (), None
    return kind, places, None


def _shape(node: Node, defs: Node) -> tuple[Kind, tuple[Node, ...]]:
    """The kind of option a node's values take, and where they are read."""
    members = [member for member in branches(node, defs) if MARK not in member]
    plain = [member for member in members if member.get("type") != "null"]
    if plain and all(_boolean(member) for member in plain):
        return "switch", (node,)
    if _scalar(node, defs):
        return "text", (node,)
    if len(plain) == 1 and plain[0].get("type") == "array":
        array = plain[0]
        items = array.get("items")
        slots: list[Node] = array.get("prefixItems", [])
        if not slots and isinstance(items, dict) and _scalar(items, defs):
            return "repeated", (items,)
        fixed = array.get("minItems") == array.get("maxItems") == len(slots)
        scalars = all(_scalar(slot, defs) for slot in slots)
        if slots and fixed and scalars and items in (None, False):
            return "tuple", tuple(slots)
    return "json", ()


def _boolean(member: Node) -> bool:
    return member.get("type") == "boolean" and not {"enum", "const"} & member.keys()


def _scalar(node: Node, defs: Node) -> bool:
    """Whether a place takes scalars only, and at least one kind of them."""
    members = [member for member in branches(node, defs) if MARK not in member]
    return bool(members) and all(member_kinds(m) is not None for m in members)


def _default(field: FieldInfo, node: Node | None, *, secret: bool) -> Default:
    if field.is_required():
        return Default("none")
    if node is not None and "default" in node:
        return Default("stated", node["default"])
    if secret:
        # None holds no secret, and says that the setting is not set unless given.
        none = field.default is None and field.default_factory is None
        return Default("stated", None) if none else Default("none")
    if field.default_factory is not None:
        return Default("computed")
    return Default("unstated")


def _refusals(option: Option) -> Iterator[str]:
    """Why a nested, positional or unsettable option refuses its command."""
    name = option.name
    if option.kind == "nested":
        if option.positional or option.short or option.envvar:
            yield (
                f"{name}: a nested model with a flag per field takes no "
                "positional, short flag or variable"
            )
    elif option.kind == "none":
        if option.positional or option.short or option.envvar:
            yield (
                f"{name}: it cannot be set ({option.why}), so it takes no "
                "positional, short flag or variable"
            )
    elif option.positional:
        if option.kind not in {"text", "repeated"}:
            yield (
                f"{name}: it cannot be positional; only one value or a list of "
                "values can"
            )
        if option.secret:
            yield f"{name}: it holds a secret, which a positional would show"
        if len(option.path) > 1:
            yield f"{name}: a setting of a nested model cannot be positional"


def _taken(options: list[Option], reserved: dict[str, str]) -> Iterator[str]:
    """Each reserved flag a setting would take, and what two settings take."""
    flags: dict[str, list[str]] = {}
    variables: dict[str, list[str]] = {}
    for option in options:
        if option.kind in {"none", "nested"}:
            continue
        for flag in filter(None, (option.flag, option.short, option.negative)):
            flags.setdefault(flag, []).append(option.name)
        if option.envvar is not None:
            variables.setdefault(f"${option.envvar}", []).append(option.name)
    for flag, names in flags.items():
        if flag in reserved:
            remedy = "Hint(flag=...)" if flag.startswith("--") else "another short"
            yield from (
                f"{name}: it would take {flag}, which is reserved for "
                f"{reserved[flag]}; give it {remedy}"
                for name in names
            )
    for taken, names in [*flags.items(), *variables.items()]:
        if len(names) > 1:
            verb = "is read from" if taken.startswith("$") else "takes"
            yield f"{', '.join(names)}: each {verb} {taken}"


def _positionals(options: list[Option]) -> Iterator[str]:
    """Why the positional settings cannot fill in the order they are declared."""
    taking = {"text", "repeated"}
    positional = [o for o in options if o.positional and o.kind in taking]
    lists = [o for o in positional if o.kind == "repeated"]
    if len(lists) > 1 or (lists and positional[-1] is not lists[0]):
        names = ", ".join(o.name for o in lists)
        yield f"{names}: only the last positional setting can take several values"
    optional: Option | None = None
    for option in positional:
        if not option.required:
            optional = optional or option
        elif optional is not None:
            yield (
                f"{option.name}: a required positional setting cannot follow "
                f"{optional.name}, which has a default"
            )


def _kebab(key: str) -> str:
    """A key in lowercase words joined by dashes: ``listenPort`` gives listen-port."""
    return re.sub(r"(?<=[a-z0-9])([A-Z])", r"-\1", key).replace("_", "-").lower()
