"""Building the model: what was given, validated once or, for its rules, again.

A field's own strictness holds (``Field(strict=True)``, ``Strict()``,
``StrictInt``): the command line reads a flag's text into the kind its place
takes, so a strict integer is given an integer. The validation is lenient only
for a model whose own configuration is strict, or that has a nested model with
a flag per field whose configuration is strict, since a strict model takes no
text for a path; every strictness in it is then set aside.

Before it, the values of settings that do not count are dropped, as the rules
judge them on what was given, and after it the rules are judged again on the
built settings: where they then drop another setting or keep one that was
dropped, the model is validated again from what was given (``build``). What was
given is checked against the description: a key nobody reads is refused, since
pydantic ignores an unknown key and a misspelt setting would silently do
nothing, and so is a setting given under two of its keys. Where a model forbids
other keys, such a key is refused the same way, once, in place of pydantic's own
refusal. A setting is known by its text keys alone: an alias path is not
followed, so the first step of one given as a key is refused as unknown. A model
whose configuration says ``extra="ignore"`` itself has asked for unknown keys to
be ignored, and they are, at the root and in the nested models the description
goes into; inside a value that is one unit, the refusal stays. Inside a member
of a union the keys are checked where a field's name discriminates the union;
under a callable discriminator, and in a union that holds a discriminated
union beside another type, pydantic alone reads the member, and a key it does
not know is ignored there.

A refusal holds every problem of the run as plain data, so that every interface
can show a problem at its own field. A problem's message is pydantic's, without
its input field, and can quote part of the value given; at or below a secret
setting it says only that the value is not accepted, and its path ends at the
setting, since a secret can be a mapping's key there. A value missing at the
secret setting itself keeps pydantic's message, which quotes nothing.

``check`` refuses a model that no interface can serve: a required setting that
cannot be set, a key two settings are read under, a marker inside a setting's
type or a second ``Hint`` on one, a rule that cannot be followed, or a strict
setting of a type whose strict form takes only an object of its own (a path, a
date, an enum), which no file or flag gives. ``build`` does not run
it: it refuses a misplaced or second marker and a rule that cannot be followed,
and builds any other model ``check`` refuses as pydantic builds it.
"""

import collections
import contextlib
import datetime as dt
import decimal
import enum
import ipaddress
import pathlib
import types
import typing
import uuid
from collections.abc import Iterable, Iterator, Mapping
from typing import NamedTuple, Self

from pydantic import BaseModel, RootModel, Secret, SecretBytes, Strict, ValidationError
from pydantic.fields import FieldInfo
from pydantic_core import PydanticUndefined

from . import rules
from .description import (
    Description,
    Key,
    ModelError,
    Node,
    Setting,
    branches,
    describe,
    model_node,
    one_model_class,
    property_node,
    resolve,
    type_key,
    unwrap_alias,
)
from .markers import AppliesWhen, Hint, Output
from .rules import Notice, Path

NOT_ACCEPTED = "the value is not accepted"
"""The message of every problem at or below a secret setting, but a value missing at
the setting itself."""

TOO_DEEP = "the input is nested too deeply to be checked"
"""The message of the one problem of input nested beyond the recursion limit."""

INPUT_KEYED = frozenset({"unknown_key", "given_twice", "rules_unsettled"})
"""The kinds of problem whose path is in input keys, not in pydantic's places."""

UNSETTLED = (
    "whether it counts cannot be settled: the model's validators change the "
    "settings its rule reads as it is given or dropped"
)
"""The message of a setting the rules drop and keep in turn, never coming to rest."""

_UNWRAP_LIMIT = 100

_OBJECTS: tuple[type, ...] = (
    pathlib.PurePath,
    dt.date,
    dt.time,
    dt.timedelta,
    enum.Enum,
    decimal.Decimal,
    bytes,
    SecretBytes,
    tuple,
    set,
    frozenset,
    collections.deque,
    collections.Counter,
    collections.OrderedDict,
    collections.defaultdict,
    uuid.UUID,
    ipaddress.IPv4Address,
    ipaddress.IPv6Address,
    ipaddress.IPv4Network,
    ipaddress.IPv6Network,
    complex,
)
"""The types whose strict form takes only an object of their own: a file or a flag
gives text, a number, a list or a mapping, and pydantic refuses each of them there.
A datetime is a date, an address's interface an address."""


class Problem(NamedTuple):
    """One reason what was given is refused.

    Attributes:
        path: Where in what was given, in input keys and list positions.
        kind: pydantic's error type, ``unknown_key``, ``given_twice``,
            ``rules_unsettled`` or ``recursion_depth_exceeded``.
        message: What is wrong: pydantic's message without its input field,
            which can quote part of the value given, or the package's own;
            ``NOT_ACCEPTED`` at or below a secret setting, but a value missing
            at the setting itself.
    """

    path: Path
    kind: str
    message: str


class InputError(ValueError):
    """What was given cannot build the model; every problem of the run is held."""

    def __init__(self, problems: Iterable[Problem]) -> None:
        """Keep the problems, and say each on a line of its own."""
        self.problems = tuple(problems)
        super().__init__(
            "\n".join(f"{_where(p.path)}: {p.message}" for p in self.problems)
        )

    @typing.override
    def __reduce__(self) -> tuple[type[Self], tuple[object, ...], dict[str, object]]:
        """Pickle the problems, from which the error is made again."""
        return type(self), (self.problems,), self.__dict__


class Built[M: BaseModel](NamedTuple):
    """The model built from what was given, and the values that were dropped."""

    settings: M
    notices: tuple[Notice, ...]


def build[M: BaseModel](model: type[M], given: object) -> Built[M]:
    """Build a model from what was given, validating it once or, for its rules, again.

    ``given`` is a sparse mapping of what was given, in input keys, or the root
    value of a root model. A field's own strictness holds; a model whose
    configuration is strict, or that has a nested model with a flag per field
    whose configuration is strict, is validated leniently.

    The rules are judged on what was given, the model is validated without
    what they drop, and they are judged again on the built settings. Where that
    drops another setting, or keeps one that was dropped, the model is
    validated again from what was given, until the rules leave what the last
    validation left; the notices are those of the last judging, so each agrees
    with the built settings. A set of dropped settings that comes back a second
    time never comes to rest, and is refused (``rules_unsettled``). A first
    validation that fails after the rules dropped something is tried once more
    with nothing dropped: a validator may need a setting that only the built
    settings show to count.

    Validators, default factories and ``model_post_init`` run once per
    validation: once where no setting with a rule is given, and for any model
    whose validators change no setting a rule reads. Where a setting with a
    rule is given, every validation reads a copy, so ``given`` is not changed
    and a validator never meets its own result; elsewhere pydantic reads
    ``given``'s own keys from a new mapping, their values as they are, and
    the rules are not judged.

    The refusal is raised once pydantic's error, which quotes the input, is let
    go, so that it keeps nothing of it. ``check`` is not run: a model it refuses
    for a required setting that cannot be set, or for a key two settings are read
    under, is built as pydantic builds it.

    Raises:
        ModelError: A marker lies inside a setting's type, a setting has a second
            ``Hint``, or a rule of the model cannot be followed.
        InputError: What was given cannot build the model, is nested too
            deeply for its keys to be checked, or its rules never come to rest.
    """
    description = describe(model)
    settings = description["settings"]
    misplaced = _misplaced(model, settings, "")
    broken = [*misplaced, *rules.problems(model, description)]
    if broken:
        raise ModelError(model, broken)
    if (
        description["root"]
        and given is PydanticUndefined
        and settings["root"]["required"]
    ):
        raise InputError([Problem((), "missing", "Field required")])
    strict = False if _lenient(model, settings) else None
    if description["root"] or not isinstance(given, Mapping):
        return Built(_validated(model, description, given, strict=strict), ())
    if not rules.gated(settings, given):
        own = dict(given)
        return Built(_validated(model, description, own, strict=strict), ())
    kept, notices = rules.apply(model, settings, given)
    built, without = _first(
        model, description, given, kept, _dropped(notices), strict=strict
    )
    validated = [without]
    while True:
        kept, notices = rules.apply(model, settings, given, built=built)
        dropped = _dropped(notices)
        if dropped == validated[-1]:
            return Built(built, tuple(notices))
        if dropped in validated:
            unsettled = sorted(dropped ^ validated[-1], key=_where)
            raise InputError(
                _told(
                    model,
                    description,
                    [Problem(path, "rules_unsettled", UNSETTLED) for path in unsettled],
                )
            )
        validated.append(dropped)
        built = _validated(model, description, kept, strict=strict, copy=True)


def _first[M: BaseModel](  # noqa: PLR0913 - a model, what was given, what was kept of it
    model: type[M],
    description: Description,
    given: Mapping[str, object],
    kept: Mapping[str, object],
    dropped: frozenset[Path],
    *,
    strict: bool | None,
) -> tuple[M, frozenset[Path]]:
    """The first build of a model, and where the values it was built without were.

    It is built from what the rules kept. Where that is refused and the rules
    dropped something, it is built from everything given; where that is
    refused too, the first refusal is raised.
    """
    try:
        return _validated(model, description, kept, strict=strict, copy=True), dropped
    except InputError:
        if dropped:
            with contextlib.suppress(InputError):
                all_given = _validated(
                    model, description, given, strict=strict, copy=True
                )
                return all_given, frozenset()
        raise


def _dropped(notices: Iterable[Notice]) -> frozenset[Path]:
    """Where the values a judging of the rules dropped were given."""
    return frozenset(notice.path for notice in notices)


def _validated[M: BaseModel](
    model: type[M],
    description: Description,
    given: object,
    *,
    strict: bool | None,
    copy: bool = False,
) -> M:
    """The model built from what is given, checked against the description first.

    With ``copy`` pydantic reads a copy, so that a validator that changes its
    input leaves ``given`` as it is.

    Raises:
        InputError: A key nobody reads or a setting given twice, pydantic's
            own refusal, or input nested too deeply to be checked or copied.
    """
    shaped = _shape(model, description, given)
    taken = given
    if shaped is not None and copy:
        try:
            taken = _copied(given)
        except RecursionError:
            shaped = None
    if shaped is None:
        raise InputError([Problem((), "recursion_depth_exceeded", TOO_DEEP)])
    found, unknown = shaped
    settings = None
    try:
        settings = model.model_validate(taken, strict=strict)
    except ValidationError as error:
        found = found + [
            problem
            for problem in _problems_of(error)
            if problem.kind != "extra_forbidden" or problem.path not in unknown
        ]
    if found or settings is None:
        raise InputError(_told(model, description, found))
    return settings


_CONTAINERS: tuple[type, ...] = (dict, list, set, bytearray, tuple)


def _copied(value: object, memo: dict[int, object] | None = None) -> object:
    """A value with its standard containers copied, anything else shared.

    A container met a second time is its first copy, so a value that holds
    itself is copied as it is.
    """
    kind = type(value)
    if kind not in _CONTAINERS:
        return value
    seen = {} if memo is None else memo
    ident = id(value)
    if ident in seen:
        return seen[ident]
    return _copied_container(kind, value, ident, seen)


def _copied_container(
    kind: type, value: object, ident: int, seen: dict[int, object]
) -> object:
    if kind is dict:
        copied: dict[object, object] = {}
        seen[ident] = copied
        for key, item in typing.cast("dict[object, object]", value).items():
            copied[key] = _copied(item, seen)
        return copied
    if kind is list:
        items: list[object] = []
        seen[ident] = items
        items.extend(_copied(item, seen) for item in typing.cast("list[object]", value))
        return items
    if kind is set:
        members = set(typing.cast("set[object]", value))
        seen[ident] = members
        return members
    if kind is bytearray:
        copied_bytes = bytearray(typing.cast("bytearray", value))
        seen[ident] = copied_bytes
        return copied_bytes
    return tuple(
        _copied(item, seen) for item in typing.cast("tuple[object, ...]", value)
    )


def check(model: type[BaseModel]) -> None:
    """Refuse a model that no interface can serve.

    Raises:
        ModelError: A required setting cannot be set, two settings are read
            under one key, a marker lies inside a setting's type, a setting has a
            second ``Hint``, a rule cannot be followed, or a strict setting
            takes only an object no file or flag gives; each is named with why.
    """
    description = describe(model)
    settings = description["settings"]
    lenient = _lenient(model, settings)
    problems = [
        *_unsettable(settings, ""),
        *_shared(settings, ""),
        *_misplaced(model, settings, ""),
        *rules.problems(model, description),
        *([] if lenient else _unmet(model, settings, "")),
    ]
    if problems:
        raise ModelError(model, problems)


def _lenient(model: type[BaseModel], settings: dict[str, Setting]) -> bool:
    """Whether a model's configuration, or a nested model's it goes into, is strict.

    The validation is lenient then, every strictness in it set aside.
    """
    if model.model_config.get("strict"):
        return True
    return any(
        _lenient(_nested_class(model, name), nested)
        for name, setting in settings.items()
        if (nested := setting["settings"]) is not None
    )


def _nested_class(model: type[BaseModel], name: str) -> type[BaseModel]:
    """The class of a nested model the description goes into."""
    annotation = model.model_fields[name].annotation
    return typing.cast("type[BaseModel]", one_model_class(annotation))


def _unmet(
    model: type[BaseModel],
    settings: dict[str, Setting],
    prefix: str,
) -> Iterator[str]:
    """Each settable setting whose strictness takes only an object of its type.

    A strict place is the field's type where the field is strict, or a part of
    its type that ``Strict`` or ``Field(strict=True)`` marks; the last marker of
    one place counts, as pydantic applies them in order. A model held inside a
    whole setting or a container is inspected the same way, honoring its own
    ``strict`` configuration.
    """
    for name, setting in settings.items():
        nested = setting["settings"]
        if nested is not None:
            yield from _unmet(_nested_class(model, name), nested, f"{prefix}{name}.")
            continue
        if not setting["settable"]:
            continue
        field = model.model_fields[name]
        found = _unmet_in_type(
            field.annotation,
            strict=_strict(field.metadata),
            propagate=False,
            seen=frozenset({model}),
        )
        if found is not None:
            yield (
                f"{prefix}{name}: strict=True cannot be met there; a file or a flag "
                f"gives no {found.__name__} object"
            )


def _strict(markers: Iterable[object]) -> bool | None:
    """The last non-None ``Strict`` among markers or ``Field``s, or None."""
    strict: bool | None = None
    for marker in markers:
        inner = marker.metadata if isinstance(marker, FieldInfo) else [marker]
        for each in inner:
            if isinstance(each, Strict) and each.strict is not None:
                strict = each.strict
    return strict


def _unmet_in_model(
    cls: type[BaseModel],
    seen: frozenset[type[BaseModel]],
) -> type | None:
    """First unmet strict object class inside ``cls``, honoring its strict config."""
    if cls in seen:
        return None
    next_seen = seen | {cls}
    model_strict = bool(cls.model_config.get("strict"))
    settings = describe(cls)["settings"]
    for name, field in cls.model_fields.items():
        if not settings[name]["settable"]:
            continue
        found = _unmet_in_type(
            field.annotation,
            strict=_strict(field.metadata),
            propagate=model_strict,
            seen=next_seen,
        )
        if found is not None:
            return found
    return None


class _AliasState(NamedTuple):
    """Visited alias states and per-origin unwrap counts for one field."""

    visited: set[object]
    counts: dict[int, int]


def _unmet_in_type(
    annotation: object,
    *,
    strict: bool | None,
    propagate: bool,
    seen: frozenset[type[BaseModel]],
    aliases: _AliasState | None = None,
) -> type | None:
    """First unmet strict object class reached inside ``annotation``, or None."""
    tracker = _AliasState(set(), {}) if aliases is None else aliases
    origin = typing.get_origin(annotation)
    args = typing.get_args(annotation)

    if origin is typing.Annotated:
        next_strict = strict if strict is not None else _strict(args[1:])
        return _unmet_in_type(
            args[0],
            strict=next_strict,
            propagate=propagate,
            seen=seen,
            aliases=tracker,
        )

    unwrapped = unwrap_alias(annotation)
    if unwrapped is not annotation:
        key = (type_key(annotation), strict, propagate)
        origin_id = id(annotation if origin is None else origin)
        count = tracker.counts.get(origin_id, 0)
        if key in tracker.visited or count >= _UNWRAP_LIMIT:
            return None
        tracker.visited.add(key)
        tracker.counts[origin_id] = count + 1
        return _unmet_in_type(
            unwrapped,
            strict=strict,
            propagate=propagate,
            seen=seen,
            aliases=tracker,
        )

    if isinstance(annotation, typing.NewType):
        return _unmet_in_type(
            annotation.__supertype__,
            strict=strict,
            propagate=propagate,
            seen=seen,
            aliases=tracker,
        )

    if origin in (typing.Union, types.UnionType):
        return _first_unmet(
            (arg for arg in args if arg is not type(None)),
            strict=strict,
            propagate=propagate,
            seen=seen,
            aliases=tracker,
        )

    return _unmet_in_class(
        origin or annotation,
        args,
        strict=strict,
        propagate=propagate,
        seen=seen,
        aliases=tracker,
    )


def _unmet_in_class(  # noqa: PLR0913 - type check arguments
    cls: object,
    args: tuple[object, ...],
    *,
    strict: bool | None,
    propagate: bool,
    seen: frozenset[type[BaseModel]],
    aliases: _AliasState,
) -> type | None:
    """Check one resolved class or generic origin and its type arguments."""
    if isinstance(cls, type) and issubclass(cls, BaseModel):
        return _unmet_in_model(cls, seen)
    effective = propagate if strict is None else strict
    if effective and isinstance(cls, type) and issubclass(cls, _OBJECTS):
        return cls
    if isinstance(cls, type) and issubclass(cls, Secret) and not args:
        inner = _secret_inner(cls)
        if inner is not None:
            return _unmet_in_type(
                inner,
                strict=None,
                propagate=propagate,
                seen=seen,
                aliases=aliases,
            )
    return _first_unmet(
        args, strict=None, propagate=propagate, seen=seen, aliases=aliases
    )


def _first_unmet(
    members: Iterable[object],
    *,
    strict: bool | None,
    propagate: bool,
    seen: frozenset[type[BaseModel]],
    aliases: _AliasState,
) -> type | None:
    """Return the first unmet strict object class among ``members``, or None."""
    for member in members:
        found = _unmet_in_type(
            member,
            strict=strict,
            propagate=propagate,
            seen=seen,
            aliases=aliases,
        )
        if found is not None:
            return found
    return None


def _problems_of(error: ValidationError) -> Iterator[Problem]:
    lines = error.errors(include_url=False, include_context=False, include_input=False)
    for line in lines:
        yield Problem(tuple(line["loc"]), line["type"], line["msg"])


def _told(
    model: type[BaseModel],
    description: Description,
    problems: Iterable[Problem],
) -> list[Problem]:
    """The problems as a refusal tells them.

    One at or below a secret setting ends at the setting and says only that the
    value is not accepted. Two keep their message, which quotes nothing: a
    value missing at the setting itself, and a problem with a key (one nobody
    reads, one given twice, a rule that does not settle) whose path was not
    cut short.
    """
    settings = description["settings"]
    told: list[Problem] = []
    for problem in problems:
        if description["root"]:
            cut = 0 if settings["root"]["secret"] else None
        else:
            input_keys = problem.kind in INPUT_KEYED
            cut = _secret_steps(model, settings, problem.path, input_keys=input_keys)
        path = problem.path if cut is None else problem.path[:cut]
        whole = path == problem.path
        quiet = whole and (problem.kind == "missing" or problem.kind in INPUT_KEYED)
        message = problem.message if cut is None or quiet else NOT_ACCEPTED
        told.append(Problem(path, problem.kind, message))
    return told


def _ways(
    model: type[BaseModel],
    name: str,
    setting: Setting,
    *,
    input_keys: bool,
) -> set[Path]:
    """The path prefixes that identify one setting in an error location."""
    if not input_keys and not model.model_config.get("loc_by_alias", True):
        return {(name,)}
    ways = {_steps(key) for key in setting["keys"]}
    if input_keys and setting["secret"]:
        ways.update((key[0],) for key in setting["keys"] if isinstance(key, list))
    return ways


def _secret_steps(
    model: type[BaseModel],
    settings: dict[str, Setting],
    path: Path,
    *,
    input_keys: bool,
) -> int | None:
    """How many steps of a place lead to the secret setting it lies at or below.

    None where it lies at or below none. A place is matched by a setting's
    input keys when ``input_keys`` or ``loc_by_alias`` holds, and by its field
    name when pydantic reports ``loc_by_alias=False``; the longest match counts.
    """
    for name, setting in settings.items():
        ways = _ways(model, name, setting, input_keys=input_keys)
        for steps in sorted(ways, key=len, reverse=True):
            if path[: len(steps)] != steps:
                continue
            rest, nested = path[len(steps) :], setting["settings"]
            if nested is not None and rest:
                annotation = model.model_fields[name].annotation
                cls = typing.cast("type[BaseModel]", one_model_class(annotation))
                inner = _secret_steps(cls, nested, rest, input_keys=input_keys)
                if inner is not None:
                    return len(steps) + inner
            elif setting["secret"]:
                return len(steps)
    return None


class _Where(NamedTuple):
    """A place in what was given, and the location pydantic reports for it."""

    path: Path
    loc: Path

    def below(self, step: str | int, loc_step: str | int | None = None) -> "_Where":
        return _Where(
            (*self.path, step), (*self.loc, step if loc_step is None else loc_step)
        )

    def branch(self, step: str | int) -> "_Where":
        return _Where(self.path, (*self.loc, step))


_ROOT = _Where((), ())


def _shape(
    model: type[BaseModel],
    description: Description,
    given: object,
) -> tuple[list[Problem], set[Path]] | None:
    """The problems of what was given that pydantic would not report.

    Returns the problems and the pydantic locations of unknown keys, or None
    where what was given is nested too deeply to be checked.
    """
    schema = description["schema"]
    defs = schema.get("$defs", {})
    settings = description["settings"]
    unknown: set[Path] = set()
    found: Iterator[Problem] = iter(())
    if description["root"]:
        found = _in_value(
            given, schema, defs, _ROOT, unknown, model.model_fields["root"].annotation
        )
    elif isinstance(given, Mapping):
        found = _in_model(
            model, given, settings, resolve(schema, defs), defs, _ROOT, unknown
        )
    try:
        return list(found), unknown
    except RecursionError:
        return None


def _in_model(  # noqa: PLR0913, PLR0917 - a model's class, settings and node, a value
    model: type[BaseModel],
    given: Mapping[str, object],
    settings: dict[str, Setting],
    node: Node,
    defs: Node,
    where: _Where,
    unknown: set[Path],
    *,
    ignore_extra: bool = True,
) -> Iterator[Problem]:
    """Check what was given for a model whose settings the description knows."""
    by_alias = model.model_config.get("loc_by_alias", True)
    known: set[object] = set()
    for name, setting in settings.items():
        keys = [key for key in setting["keys"] if isinstance(key, str)]
        known.update(keys)
        present = [key for key in keys if key in given]
        for key in present[1:]:
            unknown.add(where.below(key).loc)
            message = f"given twice: also as {present[0]}"
            yield Problem((*where.path, key), "given_twice", message)
        if present:
            value = given[present[0]]
            child = where.below(present[0], present[0] if by_alias else name)
            node_of = property_node(node, name, setting["keys"])
            nested = setting["settings"]
            annotation = model.model_fields[name].annotation
            if nested is not None and isinstance(value, Mapping):
                cls = typing.cast("type[BaseModel]", one_model_class(annotation))
                inner = model_node(node_of or {}, defs) or {}
                yield from _in_model(
                    cls,
                    value,
                    nested,
                    inner,
                    defs,
                    child,
                    unknown,
                    ignore_extra=ignore_extra,
                )
            elif isinstance(node_of, dict):
                yield from _in_value(value, node_of, defs, child, unknown, annotation)
    if not ignore_extra or model.model_config.get("extra") != "ignore":
        yield from _unknown(
            given, known, node, defs, where, unknown, _value_type(model)
        )


def _in_value(  # noqa: PLR0913, PLR0917 - value, schema node, place, unknown and type
    value: object,
    node: Node,
    defs: Node,
    where: _Where,
    unknown: set[Path],
    annotation: object = None,
) -> Iterator[Problem]:
    """Check a value that is one unit, where its schema says one shape."""
    discriminator = _discriminator(node, defs)
    if isinstance(discriminator, Mapping):
        picked = _discriminated(value, discriminator, defs)
        if picked is not None:
            chosen, step, name, raw = picked
            branch_type = _discriminated_type(annotation, raw, name)
            yield from _in_value(
                value, chosen, defs, where.branch(step), unknown, branch_type
            )
        return
    shapes = [branch for branch in branches(node, defs) if branch.get("type") != "null"]
    if len(shapes) != 1:
        return
    node = shapes[0]
    if isinstance(value, Mapping):
        yield from _in_mapping(value, node, defs, where, unknown, annotation)
    elif isinstance(value, list):
        slots = node.get("prefixItems", [])
        for index, item in enumerate(value):
            slot = slots[index] if index < len(slots) else node.get("items")
            if isinstance(slot, dict):
                yield from _in_value(
                    item,
                    slot,
                    defs,
                    where.below(index),
                    unknown,
                    _item_type(annotation, index),
                )


def _in_mapping(  # noqa: PLR0913, PLR0917 - mapping, schema node, place, unknown and type
    value: Mapping[str, object],
    node: Node,
    defs: Node,
    where: _Where,
    unknown: set[Path],
    annotation: object,
) -> Iterator[Problem]:
    """Check one mapping value, using its model description when its class is known."""
    raw_props = node.get("properties")
    cls = _model_type(annotation)
    if cls is not None and isinstance(raw_props, Mapping):
        yield from _in_model(
            cls,
            value,
            describe(cls)["settings"],
            node,
            defs,
            where,
            unknown,
            ignore_extra=False,
        )
        return
    properties = raw_props if isinstance(raw_props, Mapping) else {}
    for key, item in value.items():
        if key in properties and isinstance(properties[key], dict):
            yield from _in_value(item, properties[key], defs, where.below(key), unknown)
    yield from _unknown(
        value, set(properties), node, defs, where, unknown, _value_type(annotation)
    )


def _secret_inner(cls: type[Secret[object]]) -> object:
    """The inner type of a ``Secret`` subclass (e.g. ``class S(Secret[T])``)."""
    for base in cls.__mro__:
        for orig in getattr(base, "__orig_bases__", ()):
            origin = typing.get_origin(orig)
            if isinstance(origin, type) and issubclass(origin, Secret):
                return typing.get_args(orig)[0]
    return None


def _unwrap_model_wrapper(
    annotation: object, origin: object, args: tuple[object, ...]
) -> object:
    """Strip ``Secret`` and ``RootModel`` wrappers, or return ``annotation``."""
    if isinstance(origin, type) and issubclass(origin, Secret) and len(args) == 1:
        return args[0]
    if isinstance(annotation, type) and issubclass(annotation, Secret):
        inner = _secret_inner(annotation)
        return annotation if inner is None else inner
    if isinstance(annotation, type) and issubclass(annotation, RootModel):
        return annotation.model_fields["root"].annotation
    return annotation


def _unwrap_once(annotation: object) -> object:
    """Strip one wrapper layer from ``annotation``, or return it unchanged."""
    origin = typing.get_origin(annotation)
    args = typing.get_args(annotation)
    if origin is typing.Annotated:
        return args[0]
    if origin in (typing.Union, types.UnionType):
        members = [arg for arg in args if arg is not type(None)]
        return members[0] if len(members) == 1 else annotation
    unwrapped = unwrap_alias(annotation)
    if unwrapped is not annotation:
        return unwrapped
    if isinstance(annotation, typing.NewType):
        return annotation.__supertype__
    return _unwrap_model_wrapper(annotation, origin, args)


def _unwrap(annotation: object) -> object:
    """Strip Annotated, Optional, TypeAliasType, NewType, Secret and RootModel."""
    for _ in range(_UNWRAP_LIMIT):
        next_ann = _unwrap_once(annotation)
        if next_ann is annotation:
            return annotation
        annotation = next_ann
    return None


def _model_type(annotation: object) -> type[BaseModel] | None:
    """The non-root model class ``annotation`` names, or None."""
    target = _unwrap(annotation)
    if isinstance(target, type) and issubclass(target, BaseModel):
        return target
    return None


def _item_type(annotation: object, index: int) -> object:
    """The element annotation for a list item or tuple slot; None when unknown."""
    target = _unwrap(annotation)
    origin = typing.get_origin(target)
    args = typing.get_args(target)
    if origin is tuple:
        if len(args) == 2 and args[1] is Ellipsis:  # noqa: PLR2004 - tuple[T, ...]
            return args[0]
        return args[index] if index < len(args) else None
    if len(args) == 1 and isinstance(origin, type) and issubclass(origin, Iterable):
        return args[0]
    return None


def _value_type(annotation: object) -> object:
    """The value annotation for additional entries of a mapping or model."""
    target = _unwrap(annotation)
    if isinstance(target, type) and issubclass(target, BaseModel):
        target = _unwrap(
            getattr(
                getattr(target, "__pydantic_extra_info__", None),
                "annotation",
                None,
            )
        )
    origin = typing.get_origin(target)
    args = typing.get_args(target)
    if (
        len(args) == 2  # noqa: PLR2004 - Mapping[K, V]
        and isinstance(origin, type)
        and issubclass(origin, Mapping)
    ):
        return args[1]
    return None


def _discriminated_type(annotation: object, raw: object, name: str) -> object:
    """The union member matching a discriminated tag, where exactly one matches."""
    target = _unwrap(annotation)
    if typing.get_origin(target) not in (typing.Union, types.UnionType):
        return None
    matched = [
        arg
        for arg in typing.get_args(target)
        if arg is not type(None) and _member_matches(arg, raw, name)
    ]
    return matched[0] if len(matched) == 1 else None


def _member_matches(annotation: object, raw: object, name: str) -> bool:
    """Whether a union member's model(s) accept ``raw`` for tag property ``name``."""
    target = _unwrap(annotation)
    if isinstance(target, type) and issubclass(target, BaseModel):
        schema = describe(target)["schema"]
        return _compatible(raw, schema, name, schema.get("$defs", {}))
    if typing.get_origin(target) in (typing.Union, types.UnionType):
        return any(
            _member_matches(arg, raw, name)
            for arg in typing.get_args(target)
            if arg is not type(None)
        )
    return False


def _discriminated(
    value: object, discriminator: Mapping[str, object], defs: Node
) -> tuple[Node, str | int, str, object] | None:
    """The chosen branch, pydantic location step, tag name and tag value."""
    if not isinstance(value, Mapping):
        return None
    name = discriminator.get("propertyName")
    mapping = discriminator.get("mapping")
    if (
        not isinstance(name, str)
        or not isinstance(mapping, Mapping)
        or name not in value
    ):
        return None
    raw = value[name]
    for candidate in _tags(raw):
        target = mapping.get(candidate)
        if isinstance(target, str):
            chosen: Node = {"$ref": target}
        elif isinstance(target, dict):
            chosen = target
        else:
            continue
        if _compatible(raw, chosen, name, defs):
            return chosen, _loc_step(raw), name, raw
    return None


def _discriminator(node: Node, defs: Node) -> object:
    """The discriminator of a node, or of the one non-null branch of an optional one."""
    here = resolve(node, defs)
    seen: set[int] = set()
    while "discriminator" not in here:
        ident = id(here)
        if ident in seen:
            return None
        seen.add(ident)
        members = here.get("anyOf") or here.get("oneOf")
        if not members:
            return None
        others = [
            part
            for member in members
            if (part := resolve(member, defs)).get("type") != "null"
        ]
        if len(others) != 1:
            return None
        here = others[0]
    return here["discriminator"]


def _tags(value: object) -> tuple[str, ...]:
    """The mapping keys pydantic may match for a discriminator value."""
    if isinstance(value, enum.Enum):
        value = value.value
    if isinstance(value, bool):
        return ("true", "1") if value else ("false", "0")
    if isinstance(value, int) or (isinstance(value, float) and value.is_integer()):
        whole = int(value)
        if whole in (0, 1):
            return (str(whole), "true" if whole else "false")
        return (str(whole),)
    if isinstance(value, str | bytes):
        return (str(value),)
    if value is None:
        return ("null",)
    return ()


def _compatible(value: object, target: Node, name: str, defs: Node) -> bool:
    """Whether ``value`` matches any leaf branch's tag property in ``target``."""
    if isinstance(value, enum.Enum):
        value = value.value
    leaves = branches(target, defs)
    return any(
        "$ref" not in branch and _accepts(value, branch, name) for branch in leaves
    )


def _accepts(value: object, branch: Node, name: str) -> bool:
    """Whether ``value`` matches one leaf branch's tag property."""
    properties = branch.get("properties")
    prop = properties.get(name) if isinstance(properties, Mapping) else None
    if not isinstance(prop, Mapping):
        return True
    kind = prop.get("type")
    compared: object = value
    if kind in ("boolean", "integer"):
        if not (
            isinstance(value, int) or (isinstance(value, float) and value.is_integer())
        ):
            return False
    elif kind == "string":
        if not isinstance(value, str | bytes):
            return False
        compared = (
            value.decode("utf-8", "surrogateescape")
            if isinstance(value, bytes)
            else value
        )
    if "const" in prop:
        return bool(compared == prop["const"])
    if "enum" in prop:
        return compared in prop["enum"]
    return True


def _loc_step(raw: object) -> str | int:
    """The location step pydantic inserts for a discriminated-union tag."""
    return raw if isinstance(raw, str | int) else repr(raw)


def _unknown(  # noqa: PLR0913, PLR0917 - mapping, known keys, schema node and place
    given: Mapping[str, object],
    known: set[object],
    node: Node,
    defs: Node,
    where: _Where,
    unknown: set[Path],
    extra_type: object = None,
) -> Iterator[Problem]:
    """Refuse each key nobody reads where the node lists properties and no others.

    A node that lists properties and allows no others, as a model that forbids
    other keys says, refuses them the same way.
    """
    extra = node.get("additionalProperties")
    for key, value in given.items():
        if key in known:
            continue
        child = where.below(key)
        if isinstance(extra, dict):
            yield from _in_value(value, extra, defs, child, unknown, extra_type)
        elif (extra is None or extra is False) and isinstance(
            node.get("properties"), Mapping
        ):
            unknown.add(child.loc)
            message = "no setting is read under this key"
            yield Problem(child.path, "unknown_key", message)


def _steps(key: Key) -> Path:
    return (key,) if isinstance(key, str) else tuple(key)


def _where(path: Path) -> str:
    return ".".join(map(str, path)) or "the input"


def _unsettable(settings: dict[str, Setting], prefix: str) -> Iterator[str]:
    for name, setting in settings.items():
        if setting["required"]:
            if not setting["settable"]:
                yield f"{prefix}{name}: required, but cannot be set: {setting['why']}"
            if setting["settings"] is not None:
                yield from _unsettable(setting["settings"], f"{prefix}{name}.")


def _shared(settings: dict[str, Setting], prefix: str) -> Iterator[str]:
    """Each text key that two settings of one model are read under."""
    readers: dict[str, list[str]] = {}
    for name, setting in settings.items():
        for key in setting["keys"]:
            if isinstance(key, str):
                readers.setdefault(key, []).append(f"{prefix}{name}")
    for key, names in readers.items():
        if len(names) > 1:
            yield f"{', '.join(names)}: each is read under the key {key!r}"
    for name, setting in settings.items():
        if setting["settings"] is not None:
            yield from _shared(setting["settings"], f"{prefix}{name}.")


def _misplaced(
    model: type[BaseModel],
    settings: dict[str, Setting],
    prefix: str,
) -> Iterator[str]:
    """Each marker inside a setting's type, where it does nothing, and a second Hint."""
    for name, setting in settings.items():
        field = model.model_fields[name]
        for part in _parts(field.annotation):
            if isinstance(part, AppliesWhen | Output | Hint):
                yield (
                    f"{prefix}{name}: {part!r} inside its type does nothing; it "
                    f"belongs at the top, as in Annotated[..., {part!r}]"
                )
        hints = [marker for marker in field.metadata if isinstance(marker, Hint)]
        if len(hints) > 1:
            yield f"{prefix}{name}: it has {len(hints)} Hints; give it one"
        nested = setting["settings"]
        if nested is not None:
            cls = typing.cast("type[BaseModel]", one_model_class(field.annotation))
            yield from _misplaced(cls, nested, f"{prefix}{name}.")
        else:
            whole = f"{prefix}{name}"
            yield from _held_hints(field.annotation, whole, whole, set())


def _held_hints(
    annotation: object,
    whole: str,
    path: str,
    entered: set[type[BaseModel]],
) -> Iterator[str]:
    """Each Hint inside a model a setting holds as one value, where it does nothing.

    The model is the setting's own class, or the one a root model wraps, and
    the models its fields hold so; each is entered once.
    """
    cls = _held(annotation)
    if cls is None or cls in entered:
        return
    entered.add(cls)
    for name, field in cls.model_fields.items():
        for hint in (m for m in field.metadata if isinstance(m, Hint)):
            yield (
                f"{path}.{name}: {hint!r} does nothing inside {whole}, which is one "
                "value and not a flag per field"
            )
        yield from _held_hints(field.annotation, whole, f"{path}.{name}", entered)


def _held(annotation: object) -> type[BaseModel] | None:
    """The model class a type holds: itself, or the model a root model wraps."""
    root = one_model_class(annotation, root=True)
    held = annotation if root is None else root.model_fields["root"].annotation
    return one_model_class(held)


def _parts(annotation: object) -> Iterator[object]:
    """A type, its arguments and theirs, and what each type alias stands for.

    ``Annotated``'s markers are among its arguments. An alias is a ``type``
    statement's or a ``TypeAliasType`` of ``typing_extensions``, and is entered
    also where it is subscripted (``Alias[int]``). Each is entered once, so an
    alias that holds itself is read to its end.
    """
    pending = [annotation]
    entered: list[object] = []
    while pending:
        part = pending.pop()
        yield part
        for alias in (part, typing.get_origin(part)):
            if type(alias).__name__ == "TypeAliasType" and alias not in entered:
                entered.append(alias)
                pending.append(typing.cast("typing.TypeAliasType", alias).__value__)
        pending.extend(typing.get_args(part))
