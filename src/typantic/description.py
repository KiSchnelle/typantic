"""The description of a settings model: pydantic's JSON Schema and its settings.

The schema is pydantic's own, in validation mode whatever the model's
configuration asks, with three changes: a type pydantic cannot describe is a node
marked ``x-not-settable`` that holds the reason, the node of every secret setting
is marked ``writeOnly``, and no default holds a secret or a number JSON cannot
write (infinity, NaN). A setting is secret when pydantic's schema marks its node,
or a node below it, ``writeOnly``, as pydantic does for ``SecretStr`` and
``SecretBytes`` wherever they sit, or when its own type is ``Secret[...]``. A
secret setting states no default, and neither does anything its node reaches:
where a class it holds is also used by another setting, the secret setting points
to its own default-free copy in ``$defs`` so that other settings keep their
defaults. A nested model it goes into is described setting by setting, so only
its secret settings drop their defaults. Beside the schema, each setting records
what the schema does not say: the keys validation reads it under, whether it is
required, secret or settable, the author's markers, and the group it is shown in.

The module also holds the shapes of a description, whose nodes are the plain
dicts ``model_json_schema`` returns, and the helpers that read them.
"""

import copy
import functools
import importlib
import inspect
import json
import sys
import types
import typing
import warnings
from collections.abc import Iterable, Iterator, Mapping, Sequence
from typing import Any, NamedTuple, Self, TypedDict

from pydantic import AliasChoices, AliasPath, BaseModel, RootModel, Secret
from pydantic.fields import FieldInfo
from pydantic.json_schema import GenerateJsonSchema, JsonSchemaMode, JsonSchemaValue

from .markers import GROUP, AppliesWhen, Hint, Output, Value

FORMAT = 1
"""The version of the description's format."""

MARK = "x-not-settable"
"""The key of a node for a type pydantic cannot describe; it holds the reason."""

_UNEVALUATED: dict[str, Any] = (
    {"format": importlib.import_module("annotationlib").Format.FORWARDREF}
    if sys.version_info >= (3, 14)
    else {}
)
"""How a class's annotations are read without evaluating those Python defers."""


type Node = dict[str, Any]
"""A node of a JSON Schema."""

type Key = str | list[str | int]
"""An input key: a name, or the steps of an alias path."""


class Setting(TypedDict):
    """What the schema does not say about one setting.

    Attributes:
        keys: The input keys validation reads it under; interfaces write the
            first. A root model's one setting has none: its input is the value.
        required: It has no default.
        secret: pydantic's schema marks its node, or a node below it,
            ``writeOnly``, or its own type is ``Secret[...]``.
        settable: An interface can give it a value.
        why: Why it cannot be set; None when it can.
        applies_when: The alternatives under which it counts, each the values
            other settings of its model must all have; None when it always
            counts.
        output: It is the folder, or the file, the command writes to.
        hint: Its ``Hint``, or None.
        group: The help group and form section it is shown in: its ``Hint``'s
            group, else the ``group`` of the nearest class that declares it
            and is marked with one; None for none.
        settings: The settings of the nested model it is gone into, or None.
        whole: Why a setting typed as one model is one value; None otherwise.
    """

    keys: list[Key]
    required: bool
    secret: bool
    settable: bool
    why: str | None
    applies_when: list[dict[str, list[Value]]] | None
    output: bool
    hint: "Hinted | None"
    group: str | None
    settings: "dict[str, Setting] | None"
    whole: str | None


class Hinted(TypedDict):
    """A setting's ``Hint`` as plain data: the marker's arguments."""

    positional: bool
    short: str | None
    flag: str | None
    envvar: str | None
    group: str | None


class Description(TypedDict):
    """One settings model as plain data.

    Attributes:
        version: The version of this format.
        root: The model is a root model, whose input is its root value.
        schema: pydantic's JSON Schema, changed as ``describe`` states.
        settings: Each setting by its field name.
    """

    version: int
    root: bool
    schema: Node
    settings: dict[str, Setting]


class ModelError(Exception):
    """A settings model the interfaces cannot serve, with every reason found.

    Attributes:
        model: The model.
        problems: Each problem, naming a setting and its reason.
    """

    def __init__(self, model: type[BaseModel], problems: Iterable[str]) -> None:
        """Keep the model and the problems, each naming a setting and its reason."""
        self.model = model
        self.problems = tuple(problems)
        lines = "".join(f"\n  {problem}" for problem in self.problems)
        super().__init__(f"{model.__name__} cannot be used:{lines}")

    @typing.override
    def __reduce__(self) -> tuple[type[Self], tuple[object, ...], dict[str, object]]:
        """Pickle the model and the problems, from which the error is made again.

        The model is pickled by reference, so a class defined inside a function
        cannot be.
        """
        return type(self), (self.model, self.problems), self.__dict__


class _Marking(GenerateJsonSchema):
    """pydantic's schema generator, with a mark in place of its one refusal.

    It writes the validation view, which a model's configuration cannot turn into
    the serialization view.
    """

    @property
    @typing.override
    def mode(self) -> JsonSchemaMode:
        return "validation"

    @typing.override
    def handle_invalid_for_json_schema(
        self,
        schema: object,
        error_info: str,
    ) -> JsonSchemaValue:
        return {MARK: error_info}


class _State(NamedTuple):
    """Schema nodes collected while describing a model."""

    marked: list[Node]
    secret: list[Node]
    kept: list[Node]
    kept_defs: set[str]


@functools.cache
def describe(model: type[BaseModel]) -> Description:
    """Describe a settings model, once per class.

    The description is shared: a caller reads it and never changes it.
    Describing runs nothing of the author's beyond what pydantic's own schema
    generation runs: no default factory, no validator. It lets out none of the
    warnings raised meanwhile, since pydantic's quote the default they are
    about; a default pydantic cannot write as JSON, or that holds a number JSON
    cannot write, is not stated.
    """
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        schema = model.model_json_schema(mode="validation", schema_generator=_Marking)
    defs = schema.get("$defs", {})
    state = _State([], [], [], set())
    if not issubclass(model, RootModel):
        _record_refs(schema, defs, state.kept_defs)
    settings = _settings(model, schema, defs, (model,), state)
    for node in state.marked:
        node["writeOnly"] = True
    _collect_defs(state.kept, defs, state.kept_defs)
    copies: dict[str, str] = {}
    entered: set[str] = set()
    for node in state.secret:
        _drop_defaults(node, defs, state.kept_defs, copies, entered)
    drop_defaults(schema)
    return {
        "version": FORMAT,
        "root": issubclass(model, RootModel),
        "schema": schema,
        "settings": settings,
    }


def _settings(
    model: type[BaseModel],
    node: Node,
    defs: Node,
    stack: tuple[type[BaseModel], ...],
    state: _State,
) -> dict[str, Setting]:
    """The settings of a model; secret and kept nodes are recorded in ``state``.

    The nodes are marked ``writeOnly`` once every setting is described, so that
    whether a setting is secret is read from pydantic's own marks alone.
    """
    if issubclass(model, RootModel):
        return {"root": _setting(model, "root", [], node, defs, stack, state)}
    node = resolve(node, defs)
    settings: dict[str, Setting] = {}
    for name, field in model.model_fields.items():
        keys = _input_keys(model, name, field)
        prop = property_node(node, name, keys)
        settings[name] = _setting(model, name, keys, prop, defs, stack, state)
    return settings


def _setting(  # noqa: PLR0913, PLR0917 - a field by its model and name, its node
    model: type[BaseModel],
    name: str,
    keys: list[Key],
    node: Node | None,
    defs: Node,
    stack: tuple[type[BaseModel], ...],
    state: _State,
) -> Setting:
    field = model.model_fields[name]
    nested, whole, holds_secret = _nested(field, node, defs, stack, state)
    if not keys:
        # A root model's value is never gone into: its input is the value itself.
        holds_secret = holds_secret or (nested is not None and _has_secret(nested))
        nested, whole = None, None
    secret = (
        _secret_type(field.annotation)
        or holds_secret
        or (node is not None and _holds_secret(node, defs))
    )
    if node is not None:
        if secret:
            state.marked.append(node)
        if nested is not None:
            _record_model_refs(node, defs, state.kept_defs)
        elif secret:
            state.secret.append(node)
        else:
            state.kept.append(node)
    why = _why_not(keys, node, defs)
    hint = _hint(field)
    group = hint["group"] if hint and hint["group"] else _group(model, name)
    return {
        "keys": keys,
        "required": field.is_required(),
        "secret": secret,
        "settable": why is None,
        "why": why,
        "applies_when": _conditions(field),
        "output": any(isinstance(marker, Output) for marker in field.metadata),
        "hint": hint,
        "group": group,
        "settings": nested,
        "whole": whole,
    }


def _hint(field: FieldInfo) -> Hinted | None:
    """A field's ``Hint`` as plain data; the first, where it has several."""
    hint = next((m for m in field.metadata if isinstance(m, Hint)), None)
    if hint is None:
        return None
    return {
        "positional": hint.positional,
        "short": hint.short,
        "flag": hint.flag,
        "envvar": hint.envvar,
        "group": hint.group,
    }


def _group(model: type[BaseModel], name: str) -> str | None:
    """The group of the nearest class of a model that declares a field and has one.

    A ``Hint`` of a declaration in a class above does not count.
    """
    for cls in model.__mro__:
        found = vars(cls).get(GROUP)
        if found is not None and name in _annotations(cls):
            return str(found)
    return None


def _input_keys(model: type[BaseModel], name: str, field: FieldInfo) -> list[Key]:
    """The keys validation reads a field under: names first, then alias paths.

    A choice of one step that is text is a name, as pydantic's schema takes it;
    a bare ``AliasPath`` is a path whatever its length.
    """
    config = model.model_config
    names: list[str] = []
    paths: list[Key] = []
    if config.get("validate_by_alias", True):
        alias = field.validation_alias or field.alias
        choices = alias.choices if isinstance(alias, AliasChoices) else [alias]
        for choice in choices:
            if isinstance(choice, str):
                names.append(choice)
            elif isinstance(choice, AliasPath):
                steps = choice.path
                one = len(steps) == 1 and isinstance(steps[0], str)
                if one and isinstance(alias, AliasChoices):
                    names.append(str(steps[0]))
                else:
                    paths.append(list(steps))
    by_name = config.get("validate_by_name") or config.get("populate_by_name")
    if by_name or not (names or paths):
        names.append(name)
    return [*dict.fromkeys(names), *paths]


_SECRET_WRAPPERS = 32
"""How many wrappers deep a type is read on the way to what it names."""


def _named(annotation: object) -> Iterator[object]:
    """The types a setting's type names once its wrappers are read through.

    The type is read below ``Annotated``, through every member of a union,
    through a type alias and a ``NewType``, and into a root model's value. A
    type inside another type, such as a list's item, is not reached. A
    wrapper is read once, so a type that names itself ends.
    """
    waiting = [(annotation, 0)]
    read: list[object] = []
    while waiting:
        current, depth = waiting.pop()
        if any(current is before for before in read):
            continue
        below = _below(current) if depth < _SECRET_WRAPPERS else ()
        if below is None:
            yield current
        else:
            read.append(current)
            waiting.extend((inner, depth + 1) for inner in below)


def _secret_type(annotation: object) -> bool:
    """Whether a setting's own type is ``Secret[...]``.

    Read through its wrappers (:func:`_named`), so that ``Secret[int] | None``,
    ``type Pin = Secret[int]`` and a field of ``RootModel[Secret[int]]`` are
    each one; a ``Secret[...]`` inside another type, such as a list of them,
    is not.
    """
    for named in _named(annotation):
        cls = typing.get_origin(named) or named
        if isinstance(cls, type) and issubclass(cls, Secret):
            return True
    return False


def _models_named(annotation: object) -> list[type[BaseModel]]:
    """The models a setting's type names once its wrappers are read through."""
    return [
        named
        for named in _named(annotation)
        if isinstance(named, type) and issubclass(named, BaseModel)
    ]


def _below(annotation: object) -> tuple[object, ...] | None:
    """The types one wrapper around a setting's type holds; None for no wrapper."""
    origin = typing.get_origin(annotation)
    if origin is typing.Annotated:
        return typing.get_args(annotation)[:1]
    if origin in (typing.Union, types.UnionType):
        return typing.get_args(annotation)
    aliased = unwrap_alias(annotation)
    if aliased is not annotation:
        return (aliased,)
    if isinstance(annotation, typing.NewType):
        return (annotation.__supertype__,)
    if isinstance(annotation, type) and issubclass(annotation, RootModel):
        return (annotation.model_fields["root"].annotation,)
    return None


def _annotations(cls: type) -> dict[str, object]:
    """A class's own annotations, read without evaluating them.

    From Python 3.14 an annotation is evaluated when it is read, and one that
    names an import made only for type checkers would raise ``NameError``; it
    is read as a forward reference instead.
    """
    return inspect.get_annotations(cls, **_UNEVALUATED)


def _nested(
    field: FieldInfo,
    node: Node | None,
    defs: Node,
    stack: tuple[type[BaseModel], ...],
    state: _State,
) -> tuple[dict[str, Setting] | None, str | None, bool]:
    """The settings of a nested model gone into, or why it is one value."""
    cls = one_model_class(field.annotation)
    if cls is None or node is None:
        # A model behind a ``NewType``, a root model or a union of several is
        # one value, and a secret among its fields makes that value secret.
        held = _models_named(field.annotation)
        return None, None, any(_model_has_secret(model) for model in held)
    if cls in stack:
        return None, "its model holds itself", _model_has_secret(cls)
    target = model_node(node, defs)
    if target is None:
        return (
            None,
            "pydantic's schema shows its model as no object",
            _model_has_secret(cls),
        )
    # Described even when the field is one value, so that the secrets of its
    # model are marked in the schema.
    settings = _settings(cls, target, defs, (*stack, cls), state)
    whole = _whole(field, cls)
    return (None, whole, _has_secret(settings)) if whole else (settings, None, False)


def _has_secret(settings: dict[str, Setting]) -> bool:
    """Whether any setting of a model, or of a nested model gone into, is secret."""
    return any(
        setting["secret"]
        or (setting["settings"] is not None and _has_secret(setting["settings"]))
        for setting in settings.values()
    )


def _model_has_secret(
    cls: type[BaseModel],
    seen: frozenset[type[BaseModel]] = frozenset(),
) -> bool:
    """Whether a field of ``cls`` or its nested models has a ``Secret`` type."""
    if cls in seen:
        return False
    seen = seen | {cls}
    for field in cls.model_fields.values():
        if _secret_type(field.annotation):
            return True
        held = _models_named(field.annotation)
        if any(_model_has_secret(inner, seen) for inner in held):
            return True
    return False


def _whole(field: FieldInfo, cls: type[BaseModel]) -> str | None:
    """Why a field typed as a model is one value; None to go into it.

    It is gone into where it has no default, the default None, its own class as
    the factory, or an instance of exactly its class that set nothing.
    """
    if field.default_factory is cls:
        return None
    if field.default_factory is not None:
        return "its default is made by a factory"
    default = field.default
    if field.is_required() or default is None:
        return None
    if type(default) is not cls:
        return "its default is an instance of another class"
    if default.model_fields_set:
        return "its default holds values its author set"
    return None


def _why_not(keys: list[Key], node: Node | None, defs: Node) -> str | None:
    if node is None:
        return "pydantic's schema leaves it out"
    members = [
        branch for branch in branches(node, defs) if branch.get("type") != "null"
    ]
    if members and all(MARK in branch for branch in members):
        return f"pydantic cannot describe its type: {members[0][MARK]}"
    if keys and not any(isinstance(key, str) for key in keys):
        return "it is read only through an alias path"
    return None


def _conditions(field: FieldInfo) -> list[dict[str, list[Value]]] | None:
    """The alternatives of a field's rules; None where it has no ``AppliesWhen``.

    Its markers must all hold, so each alternative of one is joined with each of
    every other, and a setting both name keeps the values both allow. An
    alternative equal to one before it is left out.
    """
    markers = [marker for marker in field.metadata if isinstance(marker, AppliesWhen)]
    if not markers:
        return None
    joined: list[dict[str, list[Value]]] = [{}]
    for marker in markers:
        joined = [
            _both(before, conditions)
            for before in joined
            for conditions in marker.alternatives
        ]
    alternatives: list[dict[str, list[Value]]] = []
    for alternative in joined:
        if not any(_alike(alternative, other) for other in alternatives):
            alternatives.append(alternative)
    return alternatives


def _both(
    before: dict[str, list[Value]],
    conditions: tuple[tuple[str, tuple[Value, ...]], ...],
) -> dict[str, list[Value]]:
    """An alternative joined with one of a marker's: both must hold."""
    both = {name: list(values) for name, values in before.items()}
    for name, values in conditions:
        known = before.get(name)
        both[name] = [value for value in values if known is None or among(value, known)]
    return both


def _alike(one: dict[str, list[Value]], other: dict[str, list[Value]]) -> bool:
    """Whether two alternatives name the same values; a boolean is no number."""
    return _typed(one) == _typed(other)


def _typed(alternative: dict[str, list[Value]]) -> dict[str, list[tuple[bool, Value]]]:
    return {
        name: [(isinstance(value, bool), value) for value in values]
        for name, values in alternative.items()
    }


def _def_name(node: Node, defs: Node) -> str | None:
    """The ``$defs`` key ``node`` points to, or None."""
    ref = node.get("$ref")
    if isinstance(ref, str) and ref.startswith("#/$defs/"):
        name = ref.removeprefix("#/$defs/")
        if name in defs:
            return name
    return None


def resolve(node: Node, defs: Node) -> Node:
    """The node a ``$ref`` points to, followed to the end."""
    seen: set[str] = set()
    while (name := _def_name(node, defs)) is not None and name not in seen:
        seen.add(name)
        node = defs[name]
    return node


def branches(node: Node, defs: Node) -> list[Node]:
    """The members of a choice, flattened and resolved; the node itself otherwise."""
    return _branches(node, defs, frozenset())


def _branches(node: Node, defs: Node, seen: frozenset[int]) -> list[Node]:
    node = resolve(node, defs)
    members = node.get("anyOf") or node.get("oneOf")
    if members is None:
        return [node]
    ident = id(node)
    if ident in seen:
        return []
    next_seen = seen | {ident}
    return [leaf for member in members for leaf in _branches(member, defs, next_seen)]


def model_node(node: Node, defs: Node) -> Node | None:
    """The one object with properties a node allows besides null, if it is one."""
    found = [branch for branch in branches(node, defs) if branch.get("type") != "null"]
    return found[0] if len(found) == 1 and "properties" in found[0] else None


def secret_value(node: Node, defs: Node) -> bool:
    """Whether the value a secret setting's node allows besides null is the secret.

    It is where the node allows one value besides null and no secret lies below
    that value's own node: a model, a list, a mapping or a choice that holds a
    secret in a part is not.
    """
    found = [branch for branch in branches(node, defs) if branch.get("type") != "null"]
    return len(found) == 1 and not any(
        _holds_secret(child, defs) for child in _children(found[0])
    )


def property_node(node: Node, name: str, keys: list[Key]) -> Node | None:
    """The node of a field among the properties of its model's node."""
    written = keys[0] if isinstance(keys[0], str) else name
    found: Node | None = node.get("properties", {}).get(written)
    return found


def among(value: object, values: Iterable[object]) -> bool:
    """Whether a value is one of several; a boolean is never equal to a number."""
    return any(
        value == other and isinstance(value, bool) == isinstance(other, bool)
        for other in values
    )


def at_path(given: object, path: Sequence[object], missing: object) -> object:
    """Follow ``path`` through mappings and lists; ``missing`` if a step is absent."""
    found = given
    for step in path:
        if isinstance(step, str) and isinstance(found, Mapping):
            found = found.get(step, missing)
            if found is missing:
                return missing
        elif (
            isinstance(step, int)
            and not isinstance(step, bool)
            and isinstance(found, list)
            and -len(found) <= step < len(found)
        ):
            found = found[step]
        else:
            return missing
    return found


_UNWRAP_LIMIT = 100


def unwrap_alias(annotation: object) -> object:
    """Unwrap one ``TypeAliasType`` (plain or parameterized), or return unchanged."""
    if type(annotation).__name__ == "TypeAliasType":
        return typing.cast("typing.TypeAliasType", annotation).__value__
    origin = typing.get_origin(annotation)
    if type(origin).__name__ == "TypeAliasType":
        alias = typing.cast("typing.TypeAliasType", origin)
        args = typing.get_args(annotation)
        params: dict[object, object] = dict(
            zip(alias.__type_params__, args, strict=False)
        )
        return _substitute(alias.__value__, params)
    return annotation


def _generic_parts(annotation: object) -> tuple[Any, tuple[object, ...]]:
    """The generic origin and type arguments of ``annotation``, or ``(None, ())``."""
    origin = typing.get_origin(annotation)
    if origin is not None and (
        (args := typing.get_args(annotation)) or hasattr(annotation, "__args__")
    ):
        return origin, args
    meta = getattr(annotation, "__pydantic_generic_metadata__", None)
    if isinstance(meta, Mapping) and meta.get("origin") and meta.get("args"):
        return meta["origin"], tuple(meta["args"])
    return None, ()


def type_key(annotation: object) -> object:
    """Hashable structural key for a type annotation without calling ``__eq__``."""
    if isinstance(annotation, list):
        return (list, tuple(type_key(item) for item in annotation))
    origin, args = _generic_parts(annotation)
    if origin is None:
        return id(annotation)
    if origin is typing.Annotated:
        return (
            id(typing.Annotated),
            type_key(args[0]),
            tuple(id(meta) for meta in args[1:]),
        )
    key_origin = typing.Union if origin is types.UnionType else origin
    return (id(key_origin), tuple(type_key(arg) for arg in args))


def _substitute(annotation: object, mapping: Mapping[object, object]) -> object:
    """Replace type variables in ``annotation`` according to ``mapping``."""
    if isinstance(annotation, typing.TypeVar) and annotation in mapping:
        return mapping[annotation]
    if isinstance(annotation, list):
        replaced = [_substitute(item, mapping) for item in annotation]
        return (
            annotation
            if all(a is b for a, b in zip(replaced, annotation, strict=True))
            else replaced
        )
    origin, args = _generic_parts(annotation)
    if origin is None:
        return annotation
    if origin is typing.Annotated:
        inner = _substitute(args[0], mapping)
        return annotation if inner is args[0] else typing.Annotated[(inner, *args[1:])]
    new_args = tuple(_substitute(arg, mapping) for arg in args)
    if all(a is b for a, b in zip(new_args, args, strict=True)):
        return annotation
    target = typing.Union if origin in (typing.Union, types.UnionType) else origin
    return target[new_args[0]] if len(new_args) == 1 else target[new_args]


def one_model_class(
    annotation: object,
    *,
    root: bool = False,
) -> type[BaseModel] | None:
    """The model class a field is typed as, possibly optional; None otherwise.

    It is a model that is no root model, or with ``root`` a root model.
    """
    for _ in range(_UNWRAP_LIMIT):
        origin = typing.get_origin(annotation)
        if origin in (typing.Union, types.UnionType):
            members = [
                arg for arg in typing.get_args(annotation) if arg is not type(None)
            ]
            if len(members) != 1:
                return None
            annotation = members[0]
        elif origin is typing.Annotated:
            annotation = typing.get_args(annotation)[0]
        else:
            unwrapped = unwrap_alias(annotation)
            if unwrapped is annotation:
                break
            annotation = unwrapped
    else:
        return None
    if not isinstance(annotation, type) or not issubclass(annotation, BaseModel):
        return None
    return annotation if issubclass(annotation, RootModel) == root else None


def drop_defaults(schema: Node) -> None:
    """Leave out every default that holds a secret or is not strict JSON.

    A default holds a secret where a write-only node lies at or below its node; it
    is not strict JSON where it holds infinity or NaN.
    """
    defs = schema.get("$defs", {})
    pending = [schema, *defs.values()]
    while pending:
        node = pending.pop()
        pending.extend(_children(node))
        if "default" in node and (
            _holds_secret(node, defs) or not _strict_json(node["default"])
        ):
            del node["default"]


def _strict_json(value: object) -> bool:
    """Whether a value pydantic wrote as JSON holds no infinity and no NaN."""
    try:
        json.dumps(value, allow_nan=False)
    except ValueError:
        return False
    return True


_ONE = frozenset(
    {
        "items",
        "additionalProperties",
        "propertyNames",
        "contains",
        "not",
        "contentSchema",
    },
)
_MANY = frozenset({"anyOf", "oneOf", "allOf", "prefixItems"})
_NAMED = frozenset({"properties", "patternProperties"})


def _children(node: Node) -> Iterator[Node]:
    """The schema nodes directly below a node, outside ``$defs``."""
    for key, value in node.items():
        if key in _ONE:
            found = [value]
        elif key in _MANY:
            found = value
        elif key in _NAMED:
            found = list(value.values())
        else:
            continue
        yield from (part for part in found if isinstance(part, dict))


def _holds_secret(node: Node, defs: Node, seen: frozenset[str] = frozenset()) -> bool:
    """Whether a write-only node lies at or below a node."""
    if node.get("writeOnly"):
        return True
    ref = node.get("$ref")
    if ref is not None:
        return ref not in seen and _holds_secret(
            resolve(node, defs), defs, seen | {ref}
        )
    return any(_holds_secret(child, defs, seen) for child in _children(node))


def _record_refs(node: Node, defs: Node, found: set[str]) -> Node:
    """Follow ``$ref`` from ``node``, recording each ``$defs`` key visited."""
    seen: set[str] = set()
    while (name := _def_name(node, defs)) is not None and name not in seen:
        seen.add(name)
        found.add(name)
        node = defs[name]
    return node


def _record_model_refs(node: Node, defs: Node, found: set[str]) -> None:
    """Record ``$defs`` keys leading from a gone-into nested field to its model."""
    pending = [node]
    while pending:
        part = _record_refs(pending.pop(), defs, found)
        members = part.get("anyOf") or part.get("oneOf")
        if members is not None:
            pending.extend(member for member in members if isinstance(member, dict))


def _collect_defs(nodes: list[Node], defs: Node, found: set[str]) -> None:
    """Record every ``$defs`` key reachable from ``nodes``."""
    pending = list(nodes)
    while pending:
        part = pending.pop()
        pending.extend(_children(part))
        name = _def_name(part, defs)
        if name is not None and name not in found:
            found.add(name)
            pending.append(defs[name])


def _unique_def(defs: Node, base: str) -> str:
    """A ``$defs`` key derived from ``base`` that does not exist in ``defs``."""
    candidate = f"{base}__secret"
    index = 2
    while candidate in defs:
        candidate = f"{base}__secret_{index}"
        index += 1
    return candidate


def _drop_defaults(
    node: Node,
    defs: Node,
    kept_defs: set[str],
    copies: dict[str, str],
    entered: set[str],
) -> None:
    """Leave out every default at or below a node without altering shared defs.

    pydantic marks only ``SecretStr`` and ``SecretBytes`` as write-only, so the
    defaults of a class a secret setting holds would otherwise stay in ``$defs``.
    Where another setting also uses that definition, the secret setting is
    redirected to a default-free copy in ``$defs``.
    """
    pending = [node]
    while pending:
        part = pending.pop()
        part.pop("default", None)
        pending.extend(_children(part))
        name = _def_name(part, defs)
        if name is None:
            continue
        if name in kept_defs:
            copy_name = copies.get(name)
            if copy_name is None:
                copy_name = _unique_def(defs, name)
                copies[name] = copy_name
                defs[copy_name] = copy.deepcopy(defs[name])
                entered.add(copy_name)
                pending.append(defs[copy_name])
            part["$ref"] = f"#/$defs/{copy_name}"
        elif name not in entered:
            entered.add(name)
            pending.append(defs[name])
