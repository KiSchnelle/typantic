"""A project's usual values, filled into what an AI program gives, as the page does.

The page fills a form's box from a project's usual value under the setting's
first key, where the setting has a box: it can be set and is not secret. It
sends only the settings that count, reads a setting's control from its entry
when that control itself counts or else its default, and sends a required
nested model it goes into as ``{}`` where nothing in it is set. ``filled``
makes of what an AI program gave what the page sends for a form of that
project in which those values were typed.
"""

import json
import math
from collections.abc import Mapping
from graphlib import TopologicalSorter

from pydantic import JsonValue

from ..description import (
    Description,
    Key,
    Node,
    Setting,
    among,
    at_path,
    branches,
    model_node,
    property_node,
    resolve,
)
from ..markers import Value

_UNKNOWN = object()
"""A control's value that is neither given nor stated as a default."""

_TRUES: frozenset[str] = frozenset({"1", "true", "t", "y", "yes", "on"})
_FALSES: frozenset[str] = frozenset({"0", "false", "f", "n", "no", "off"})


def usual_values(
    description: Description, usual: Mapping[str, JsonValue]
) -> dict[str, JsonValue]:
    """A project's usual values for a command that a check or a launch may fill.

    Each is the usual value of a setting at the top that can be set and is not
    secret, under its first key, in the settings' order; whether it is filled
    depends on what is given, as ``filled`` says. Settings that are one value
    have none.
    """
    if description["root"]:
        return {}
    found: dict[str, JsonValue] = {}
    for setting in description["settings"].values():
        first = _usual_key(setting)
        if first is not None and first in usual:
            found[first] = usual[first]
    return found


def filled(
    description: Description,
    usual: Mapping[str, JsonValue],
    given: JsonValue,
) -> tuple[JsonValue, list[str]]:
    """What was given, with a project's usual values for a command filled in.

    ``usual`` is the project's ``defaults`` for the command. A usual value is
    filled at a setting at the top that can be set and is not secret, under
    its first key, which is a text, where nothing was given for the setting
    under any of its keys (alias paths included) or its field's name where no
    setting reads that name: what was given always wins. A usual value filled
    at a setting that does not count is taken out again; a value that was
    given never is, since the tool drops it with its notice. A required nested
    model gone into that counts and is given under none of its keys is sent as
    ``{}`` under its first key, at the top and inside each nested model that
    is given or filled and counts, as the page sends it; that ``{}`` is no
    usual value. Nothing is filled where the settings are one value, or what
    was given is no object.

    Returns:
        What was given with the usual values filled, and the first keys filled.
    """
    if description["root"] or not isinstance(given, dict):
        return given, []
    settings = description["settings"]
    found: dict[str, JsonValue] = dict(given)
    keys: dict[str, str] = {}
    for name, setting in settings.items():
        first = _usual_key(setting)
        if (
            first is None
            or first not in usual
            or _given(name, setting, given, settings) is not _UNKNOWN
        ):
            continue
        found[first] = usual[first]
        keys[name] = first
    schema = description["schema"]
    defs: Node = schema.get("$defs", {})
    node = resolve(schema, defs)
    counting = _counting(settings, found, node, defs)
    sent = _framed(settings, found, counting, node, defs)
    for name, first in keys.items():
        if name not in counting:
            del sent[first]
    return sent, [first for name, first in keys.items() if name in counting]


def _usual_key(setting: Setting) -> str | None:
    """The first key a usual value fills a setting under; None where it fills none.

    It fills a setting that can be set and is not secret, by its first key,
    which is a text.
    """
    first = setting["keys"][0] if setting["keys"] else None
    if setting["secret"] or not setting["settable"] or not isinstance(first, str):
        return None
    return first


def _looked_under(
    name: str, setting: Setting, settings: Mapping[str, Setting]
) -> list[Key]:
    """A setting's input keys, plus its field name where no setting reads it."""
    if any(
        (key if isinstance(key, str) else key[0]) == name
        for each in settings.values()
        for key in each["keys"]
    ):
        return setting["keys"]
    return [*setting["keys"], name]


def _key(
    name: str,
    setting: Setting,
    given: Mapping[str, JsonValue],
    settings: Mapping[str, Setting],
) -> str | None:
    """The top-level text key a setting is given under, if any."""
    for key in _looked_under(name, setting, settings):
        if isinstance(key, str) and key in given:
            return key
    return None


def _given(
    name: str,
    setting: Setting,
    given: Mapping[str, JsonValue],
    settings: Mapping[str, Setting],
) -> object:
    """A setting's value as given under any of its keys, alias paths included."""
    for key in _looked_under(name, setting, settings):
        if isinstance(key, str):
            if key in given:
                return given[key]
        else:
            found = at_path(given, key, _UNKNOWN)
            if found is not _UNKNOWN:
                return found
    return _UNKNOWN


def _controls(setting: Setting) -> set[str]:
    """The control settings named by any alternative of a setting's rule."""
    alternatives = setting["applies_when"]
    if alternatives is None:
        return set()
    return {control for conditions in alternatives for control in conditions}


def _counting(
    settings: dict[str, Setting],
    found: Mapping[str, JsonValue],
    node: Node,
    defs: Node,
) -> set[str]:
    """The names of a model's settings that count, evaluated in dependency order."""
    graph = {name: _controls(setting) for name, setting in settings.items()}
    counting: set[str] = set()
    for name in TopologicalSorter(graph).static_order():
        if _counts(settings, name, found, node, defs, counting):
            counting.add(name)
    return counting


def _framed(
    settings: dict[str, Setting],
    given: Mapping[str, JsonValue],
    counting: set[str],
    node: Node,
    defs: Node,
) -> dict[str, JsonValue]:
    """A model's object as the page sends its nested models, at any depth.

    A nested model gone into that counts, as a framed box and not a choice
    with nothing, that is required and is given under none of its keys, is
    put as ``{}`` under its first key. Inside each nested model gone into that
    counts and is given or put as an object, the same is done for its own
    settings, their controls read from that object.
    """
    found: dict[str, JsonValue] = dict(given)
    for name, setting in settings.items():
        inner = setting["settings"]
        if inner is None or not setting["settable"] or name not in counting:
            continue
        prop = property_node(node, name, setting["keys"]) or {}
        key = _key(name, setting, given, settings)
        if key is None:
            first = setting["keys"][0]
            if (
                _given(name, setting, given, settings) is not _UNKNOWN
                or not setting["required"]
                or _nullable(prop, defs)
                or not isinstance(first, str)
            ):
                continue
            key = first
            found[key] = {}
        value = found[key]
        if isinstance(value, dict):
            model = model_node(prop, defs) or {}
            within = _counting(inner, value, model, defs)
            found[key] = _framed(inner, value, within, model, defs)
    return found


def _nullable(prop: Node, defs: Node) -> bool:
    """Whether a setting's node allows null, so that the page offers nothing."""
    return any(branch.get("type") == "null" for branch in branches(prop, defs))


def _counts(  # noqa: PLR0913, PLR0917 - model state, schema, and resolved set
    settings: dict[str, Setting],
    name: str,
    found: Mapping[str, JsonValue],
    node: Node,
    defs: Node,
    counting: set[str],
) -> bool:
    """Whether a setting counts, its active controls read from what is filled.

    It counts where it has no rule, or where one alternative of its rule names
    no control whose value is known and not among the values allowed. A
    control's value is read from what is filled only when that control itself
    counts, else from its schema node's default; a control with neither
    decides nothing.
    """
    alternatives = settings[name]["applies_when"]
    return alternatives is None or any(
        all(
            _holds(
                settings,
                control,
                allowed,
                found,
                node,
                defs,
                active=control in counting,
            )
            for control, allowed in conditions.items()
        )
        for conditions in alternatives
    )


def _holds(  # noqa: PLR0913, PLR0917 - one condition check against filled values
    settings: dict[str, Setting],
    control: str,
    allowed: list[Value],
    found: Mapping[str, JsonValue],
    node: Node,
    defs: Node,
    *,
    active: bool,
) -> bool:
    """Whether a control's value is among those allowed, or is not known."""
    setting = settings[control]
    prop = property_node(node, control, setting["keys"]) or {}
    value = _given(control, setting, found, settings) if active else _UNKNOWN
    if value is _UNKNOWN:
        value = prop.get("default", _UNKNOWN)
    if value is _UNKNOWN:
        return True
    coerced = _control_value(prop, defs, value)
    return coerced is _UNKNOWN or among(coerced, allowed)


def _control_value(prop: Node, defs: Node, value: object) -> object:
    """Coerce a control value against its schema branches; ``_UNKNOWN`` if invalid."""
    allowed: list[object] = []
    has_bool = False
    has_null = False
    for branch in branches(prop, defs):
        if "enum" in branch:
            allowed.extend(branch["enum"])
        elif "const" in branch:
            allowed.append(branch["const"])
        elif branch.get("type") == "boolean":
            has_bool = True
        elif branch.get("type") == "null":
            has_null = True
        else:
            return value
    return _matched(value, allowed, has_bool=has_bool, has_null=has_null)


def _matched(
    value: object,
    allowed: list[object],
    *,
    has_bool: bool,
    has_null: bool,
) -> object:
    """Match ``value`` exactly or by Pydantic's lenient control coercion."""
    if (
        (has_null and value is None)
        or (has_bool and isinstance(value, bool))
        or among(value, allowed)
    ):
        return value
    if has_bool:
        coerced = _as_bool(value)
        if coerced is not _UNKNOWN:
            return coerced
    if allowed:
        return _as_choice(value, allowed)
    return _UNKNOWN


def _as_bool(value: object) -> object:
    """Leniently coerce a non-bool value to bool as Pydantic does, else ``_UNKNOWN``."""
    if isinstance(value, int | float) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        lower = value.lower()
        if lower in _TRUES:
            return True
        if lower in _FALSES:
            return False
    return _UNKNOWN


def _as_choice(value: object, allowed: list[object]) -> object:
    """Leniently coerce a value to an enum/const member, else ``_UNKNOWN``."""
    if isinstance(value, bool):
        number = int(value)
        if among(number, allowed):
            return number
        return _UNKNOWN
    if isinstance(value, int | float) and value in (0, 1):
        flag = bool(value)
        if among(flag, allowed):
            return flag
        return _UNKNOWN
    if isinstance(value, str):
        parsed = _number(value.strip())
        if parsed is not _UNKNOWN and among(parsed, allowed):
            return parsed
    return _UNKNOWN


def _number(text: str) -> object:
    """A finite JSON number parsed from ``text``, or ``_UNKNOWN``."""
    if not text:
        return _UNKNOWN
    try:
        parsed = json.loads(text)
    except ValueError:
        return _UNKNOWN
    if (
        isinstance(parsed, int | float)
        and not isinstance(parsed, bool)
        and math.isfinite(parsed)
    ):
        return parsed
    return _UNKNOWN
