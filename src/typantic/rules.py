"""Rules: a setting marked ``AppliesWhen`` counts only while its conditions hold.

A setting counts while one alternative of its rule has every condition holding.
A condition names a sibling setting that is not secret, whose values are finite
(a boolean, an Enum, a Literal, each possibly optional) and which is required or
has a plain default among them; a setting with a rule has a default, and rules
do not depend on each other in a circle. ``problems`` names each rule that
breaks this. A value given for a setting that does not count is dropped, and a
notice says which conditions decided it. Rules reach the root model and the
nested models the description goes into; inside a value that is one unit,
pydantic alone decides.

The rules are judged twice (``apply``). Before validation, on what was given:
a condition's setting is read leniently by its own type and the validators of
its own ``Annotated`` metadata, else from its default, and no validator of the
model runs. After validation, on the built settings: every condition's setting,
also one that does not count itself, is read as the built model holds it, so a
value a validator of the model sets or normalises decides. What ``build`` makes
of the two is its own to say.

Limits. An invalid value given for a setting that does not count is an input
error where the setting that decides it can be read only through a field or
model validator, not through its own type or metadata. A rule is judged on the
settings built without the dropped value: a validator that turns a setting on
because the setting it gates is given does not keep that setting.
"""

import functools
import json
import math
import typing
from collections.abc import Iterator, Mapping
from graphlib import CycleError, TopologicalSorter
from typing import Annotated, Any, NamedTuple

from pydantic import BaseModel, TypeAdapter, ValidationError
from pydantic.fields import FieldInfo
from pydantic_core import to_jsonable_python

from .description import (
    Description,
    Node,
    Setting,
    among,
    branches,
    model_node,
    one_model_class,
    property_node,
    resolve,
)
from .markers import Value

type Path = tuple[str | int, ...]
"""Where a value is in what was given: its input keys and list positions."""

type _Failed = tuple[Path, tuple[Value, ...], Value]
"""A condition that fails: its setting's place, the values allowed, the value."""

_FIXED: dict[str, list[Value]] = {"boolean": [True, False], "null": [None]}
_NOT_A_CHOICE = frozenset({"enum", "literal_error"})
"""Pydantic's error kinds for a value that is none of an Enum's or a Literal's."""


class _Unknown:
    """The value of a setting a rule cannot read: invalid, or required and absent."""


_UNKNOWN = _Unknown()


class _Level(NamedTuple):
    """One model's rules as they are judged: on what was given, or on what was built.

    Attributes:
        model: The model's class.
        settings: Its settings, as described.
        kept: What remains given for it.
        path: Where the model is in what was given.
        built: The model built from what was given; None before validation.
        read: Before validation, each condition's setting as it was read, once.
    """

    model: type[BaseModel]
    settings: dict[str, Setting]
    kept: dict[str, object]
    path: Path
    built: BaseModel | None
    read: dict[str, Value | _Unknown]


class Notice(NamedTuple):
    """A value given for a setting that does not count, which was dropped.

    The first failing condition of the rule's first alternative decides it; the
    first failing condition of each further alternative is among ``others``,
    where it is no condition named before it.

    Attributes:
        path: Where the value was given, in input keys.
        control: Where the setting that decided it is, in input keys.
        allowed: The values that setting must have for the value to count.
        value: The value that setting has: before validation the one given,
            else its default; after it, the value it has in the built settings.
        others: The condition that failed in each further alternative, as its
            setting's place, the values allowed and the value it has.
    """

    path: Path
    control: Path
    allowed: tuple[Value, ...]
    value: Value
    others: tuple[_Failed, ...] = ()

    @property
    def message(self) -> str:
        """The notice as a sentence."""
        failed = [(self.control, self.allowed, self.value), *self.others]
        when = ", or when ".join(
            f"{_dotted(control)} is {' or '.join(map(json.dumps, allowed))}"
            for control, allowed, _ in failed
        )
        values = {control: value for control, _, value in failed}
        has = ", and ".join(
            f"{_dotted(control)} is {json.dumps(value)}"
            for control, value in values.items()
        )
        joint = "; " if self.others else ", and "
        return (
            f"{_dotted(self.path)} is dropped: it counts only when {when}{joint}{has}"
        )


def problems(model: type[BaseModel], description: Description) -> list[str]:
    """Each rule of a described model that cannot be followed, with the reason."""
    schema = description["schema"]
    defs = schema.get("$defs", {})
    settings = description["settings"]
    return list(_problems(model, settings, resolve(schema, defs), defs, ""))


def apply(
    model: type[BaseModel],
    settings: dict[str, Setting],
    given: Mapping[str, object],
    path: Path = (),
    built: BaseModel | None = None,
) -> tuple[dict[str, object], list[Notice]]:
    """What was given for a model without the values of settings that do not count.

    Without ``built`` the rules are judged on what was given: a setting's
    conditions are read from what remains given for the setting each names, by
    its type and the validators of its own metadata, else from its default; a
    required setting not given decides nothing, and no validator of the model
    runs. With ``built``, the model built from what was given, each condition
    is read from the built settings, also where the setting it names does not
    count itself. A nested model the built settings do not hold as its class
    is judged on what was given. The model's rules must have no problems.
    ``given`` itself is not changed.
    """
    kept = dict(given)
    level = _Level(model, settings, kept, path, built, {})
    notices: list[Notice] = []
    graph = {name: _controls(setting) for name, setting in settings.items()}
    for name in TopologicalSorter(graph).static_order():
        notices += _judge(level, name)
    for name, setting in settings.items():
        key = _given_key(setting, kept)
        nested = setting["settings"]
        inner = None if key is None else kept[key]
        if nested is not None and key is not None and isinstance(inner, Mapping):
            annotation = model.model_fields[name].annotation
            cls = typing.cast("type[BaseModel]", one_model_class(annotation))
            child = None if built is None else getattr(built, name)
            held = child if isinstance(child, cls) else None
            kept[key], more = apply(cls, nested, inner, (*path, key), held)
            notices += more
    return kept, notices


def gated(settings: dict[str, Setting], given: Mapping[str, object]) -> bool:
    """Whether a setting with a rule is given, here or in a nested model given."""
    for setting in settings.values():
        key = _given_key(setting, given)
        if key is None:
            continue
        if setting["applies_when"] is not None:
            return True
        nested = setting["settings"]
        inner = given[key]
        if nested is not None and isinstance(inner, Mapping) and gated(nested, inner):
            return True
    return False


def _judge(level: _Level, name: str) -> list[Notice]:
    """Drop what was given for one setting if each alternative fails; say so."""
    setting = level.settings[name]
    alternatives = setting["applies_when"]
    if alternatives is None:
        return []
    failed: list[_Failed] = []
    for conditions in alternatives:
        failing = _failing(level, conditions)
        if failing is None:
            return []
        if not any(_alike(failing, before) for before in failed):
            failed.append(failing)
    dropped = [k for k in setting["keys"] if isinstance(k, str) and k in level.kept]
    for key in dropped:
        del level.kept[key]
    first, *others = failed
    return [Notice((*level.path, key), *first, tuple(others)) for key in dropped]


def _failing(
    level: _Level,
    conditions: dict[str, list[Value]],
) -> _Failed | None:
    """The first condition of an alternative that fails, where one does."""
    for control, allowed in conditions.items():
        value = _value(level, control)
        if value is not _UNKNOWN and not among(value, allowed):
            where = (*level.path, str(level.settings[control]["keys"][0]))
            return where, tuple(allowed), typing.cast("Value", value)
    return None


def _alike(one: _Failed, other: _Failed) -> bool:
    """Whether two failed conditions are one; a boolean is never equal to a number."""
    return _typed(one) == _typed(other)


def _typed(
    failed: _Failed,
) -> tuple[Path, tuple[tuple[bool, Value], ...], tuple[bool, Value]]:
    control, allowed, value = failed
    marked = tuple((isinstance(each, bool), each) for each in allowed)
    return control, marked, (isinstance(value, bool), value)


def _controls(setting: Setting) -> list[str]:
    """The settings any alternative of a setting's rule names, in order."""
    alternatives = setting["applies_when"] or ()
    return list(dict.fromkeys(name for each in alternatives for name in each))


def _value(level: _Level, name: str) -> Value | _Unknown:
    """A setting's value as plain JSON data, as its level reads it.

    After validation, the value the built model holds. Before it, the value
    given, else the default, read once: a setting is judged before any setting
    whose rule names it, so one dropped by then reads as its default.
    """
    if level.built is not None:
        return _jsonable(getattr(level.built, name))
    if name not in level.read:
        key = _given_key(level.settings[name], level.kept)
        level.read[name] = (
            _fallback(level.model, name)
            if key is None
            else _read(level.model, name, level.kept[key])
        )
    return level.read[name]


def _fallback(model: type[BaseModel], name: str) -> Value | _Unknown:
    """A field's default as plain JSON data, validated where the field asks for it."""
    field = model.model_fields[name]
    if (
        (field.validate_default or model.model_config.get("validate_default"))
        and not field.is_required()
        and field.default_factory is None
    ):
        return _read(model, name, field.default)
    return _default(field)


def _read(model: type[BaseModel], name: str, raw: object) -> Value | _Unknown:
    """One field's value read leniently and alone; unknown where it cannot be.

    It is read by the field's type with the validators of its own metadata;
    where those cannot run alone (one that reads the other fields finds none),
    by its type without them.
    """
    value = _lenient(_reader(model, name, own=True), raw)
    if value is _UNKNOWN and model.model_fields[name].metadata:
        value = _lenient(_reader(model, name, own=False), raw)
    return value


def _lenient(reader: TypeAdapter[Any], raw: object) -> Value | _Unknown:
    """A value as a reader takes it leniently; unknown where it does not."""
    try:
        validated = reader.validate_python(raw, strict=False)
    except Exception:  # noqa: BLE001 - a validator run alone may fail in any way
        return _UNKNOWN
    return _jsonable(validated)


def _jsonable(value: object) -> Value | _Unknown:
    """A value as plain JSON data; unknown where it has no JSON form."""
    try:
        plain: Value = to_jsonable_python(value)
    except ValueError:
        return _UNKNOWN
    return plain


def _default(field: FieldInfo) -> Value | _Unknown:
    """A field's default as plain JSON data; unknown where it has none to state.

    A required field has none, and neither has a factory nor a default with no
    JSON form.
    """
    if field.is_required() or field.default_factory is not None:
        return _UNKNOWN
    return _jsonable(field.default)


@functools.cache
def _reader(model: type[BaseModel], name: str, *, own: bool) -> TypeAdapter[Any]:
    """The reading pydantic gives a field's type; with ``own``, with its metadata.

    The metadata is what ``Annotated`` holds for the field: its constraints and
    its own validators. No validator of the model is among it.
    """
    field = model.model_fields[name]
    annotation: Any = field.annotation
    if own and field.metadata:
        annotation = Annotated[annotation, *field.metadata]
    return TypeAdapter(annotation)


def _given_key(setting: Setting, given: Mapping[str, object]) -> str | None:
    return next((k for k in setting["keys"] if isinstance(k, str) and k in given), None)


def _problems(
    model: type[BaseModel],
    settings: dict[str, Setting],
    node: Node,
    defs: Node,
    prefix: str,
) -> Iterator[str]:
    for name, setting in settings.items():
        for reason in _reasons(model, name, setting, settings, node, defs):
            yield f"{prefix}{name}: {reason}"
        nested = setting["settings"]
        if nested is not None:
            annotation = model.model_fields[name].annotation
            cls = typing.cast("type[BaseModel]", one_model_class(annotation))
            inner = model_node(property_node(node, name, setting["keys"]) or {}, defs)
            yield from _problems(cls, nested, inner or {}, defs, f"{prefix}{name}.")
    circle = _circle(settings)
    if circle is not None:
        yield (
            f"{prefix}{circle[0]}: its rule depends on itself in a circle: "
            f"{' -> '.join(circle)}"
        )


def _reasons(  # noqa: PLR0913, PLR0917 - a setting by its model and name, its node
    model: type[BaseModel],
    name: str,
    setting: Setting,
    settings: dict[str, Setting],
    node: Node,
    defs: Node,
) -> Iterator[str]:
    alternatives = setting["applies_when"]
    if alternatives is None:
        return
    if setting["required"]:
        yield "it has a rule, so it needs a default"
    if _through_path(setting):
        yield "a rule cannot reach a setting read through an alias path"
    said: list[str] = []
    for conditions in alternatives:
        for control, allowed in conditions.items():
            other = settings.get(control) if control != name else None
            if not allowed:
                said.append(f"its conditions on {control!r} never hold together")
            if other is None:
                said.append(
                    f"its rule names {control!r}, which is no other setting of its "
                    "model",
                )
            else:
                reasons = _control_reasons(model, control, other, allowed, node, defs)
                said += (f"its rule names {control!r}, which {r}" for r in reasons)
    yield from dict.fromkeys(said)


def _control_reasons(  # noqa: PLR0913, PLR0917 - a setting by its model and name, its node
    model: type[BaseModel],
    name: str,
    setting: Setting,
    allowed: list[Value],
    node: Node,
    defs: Node,
) -> Iterator[str]:
    """Why a setting a condition names cannot decide it.

    Its default is read from its field, since a secret setting elsewhere that
    holds its class leaves it out of the schema. Each value its schema lists
    must be one a config file can state and the setting's type takes
    (``_takes``).
    """
    if _through_path(setting):
        yield "is read through an alias path"
        return
    if setting["secret"]:
        yield "is secret, and a rule would state its value"
        return
    prop = property_node(node, name, setting["keys"]) or {}
    values = _choices(prop, defs)
    if values is None:
        yield "has no fixed set of values (a boolean, an Enum or a Literal)"
        return
    if not all(_json_scalar(value) and _takes(model, name, value) for value in values):
        yield (
            "has values a config file cannot match (not text, a finite number, "
            "a boolean or None)"
        )
        return
    default = _default(model.model_fields[name])
    if not setting["required"] and default is _UNKNOWN:
        yield "has a default the schema cannot state (a factory, or no JSON value)"
    elif default is not _UNKNOWN and not among(default, values):
        yield f"has a default that is none of its values: {json.dumps(default)}"
    for value in allowed:
        if not among(value, values):
            taken = ", ".join(map(json.dumps, values))
            yield f"never takes {json.dumps(value)}; it takes {taken}"


def _takes(model: type[BaseModel], name: str, value: Value) -> bool:
    """Whether a setting's type takes a value its schema lists.

    The value is read by the setting's type alone. False only where an Enum
    or a Literal of the type refuses it: one of ``Decimal``, ``Path`` or
    ``bytes`` values is listed by the texts of its values and takes none of
    them. A validator that fails when it is run alone decides nothing.
    """
    try:
        _reader(model, name, own=False).validate_python(value, strict=False)
    except ValidationError as error:
        return not any(each["type"] in _NOT_A_CHOICE for each in error.errors())
    except Exception:  # noqa: BLE001 - a validator run alone may fail in any way
        return True
    return True


def _json_scalar(value: object) -> bool:
    """Whether ``value`` is text, a finite number, a boolean or None."""
    if isinstance(value, float):
        return math.isfinite(value)
    return value is None or isinstance(value, str | int)


def _choices(node: Node, defs: Node) -> list[Value] | None:
    """The values a node allows, where it lists them all; None otherwise."""
    values: list[Value] = []
    for branch in branches(node, defs):
        if "enum" in branch:
            values += branch["enum"]
        elif "const" in branch:
            values.append(branch["const"])
        else:
            raw = branch.get("type")
            kinds = raw if isinstance(raw, list) else [raw]
            if not kinds:
                return None
            for kind in kinds:
                if not isinstance(kind, str) or kind not in _FIXED:
                    return None
                values += _FIXED[kind]
    return values or None


def _circle(settings: dict[str, Setting]) -> list[str] | None:
    """A circle of rules, each setting followed by the one its rule names; or None."""
    edges = {
        name: [c for c in _controls(setting) if c in settings and c != name]
        for name, setting in settings.items()
    }
    try:
        TopologicalSorter(edges).prepare()
    except CycleError as error:
        # graphlib lists each setting before the ones whose rules name it.
        return list(reversed(error.args[1]))
    return None


def _through_path(setting: Setting) -> bool:
    return any(not isinstance(key, str) for key in setting["keys"])


def _dotted(path: Path) -> str:
    return ".".join(map(str, path))
