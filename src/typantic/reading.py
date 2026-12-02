"""Reading a text: the JSON value a flag's text stands for at the place it goes to.

A flag's value, a positional value and an environment variable are texts. Each
is read into the JSON value pydantic is handed, by the kinds of JSON value its
place takes (a setting, a list item, a tuple slot), and pydantic validates what
was given once, afterwards. The first rule that applies decides:

- The place takes only text: the text as it is (``007`` stays ``"007"``).
- It takes null, and the text is ``null``, ``Null`` or ``NULL``: None.
- It takes a boolean, and the text is ``true`` or ``false`` (or ``True``,
  ``TRUE``, ``False``, ``FALSE``): that boolean.
- It takes a whole number, and the text spells one in decimal (``-7``,
  ``+007``), octal (``0o17``) or hexadecimal (``0x1F``): that integer.
- It takes a number and no text, and the text spells a number as YAML 1.2
  does (``1.5``, ``-.5``, ``1e3``, ``.inf``, ``-.Inf``, ``.nan``): that float,
  ``-0`` the negative zero.
- It takes text, and the text is a JSON string (``"7"`` in quotes): its content.
- Otherwise the text as it is, which pydantic reads (``1.50`` at a decimal).

A whole number of more digits than the interpreter converts, and a number
spelling that is not infinity but would become it, are refused.

A plain scalar of a YAML settings file is read by the same spellings, as YAML
1.2's core schema has them, whatever its place takes (``core``): ``~`` and the
empty text are null too.
"""

import json
import math
import re
import sys

from .description import MARK, Node, branches

type Kinds = frozenset[str]
"""The kinds of JSON value a place takes: string, integer, number, boolean, null."""

ALL_KINDS: Kinds = frozenset({"string", "integer", "number", "boolean", "null"})
"""What a place takes that the schema does not restrict (``Any``)."""

TEXT: Kinds = frozenset({"string"})
"""The kinds of a place that takes only text."""

NULL = frozenset({"null", "Null", "NULL"})
"""The spellings of null."""

_CORE_NULL = NULL | {"~", ""}

_TRUE = frozenset({"true", "True", "TRUE"})
_FALSE = frozenset({"false", "False", "FALSE"})
_WHOLE = re.compile(r"[-+]?[0-9]+")
_BASED = re.compile(r"0o[0-7]+|0x[0-9a-fA-F]+")
_DECIMAL = re.compile(r"[-+]?(\.[0-9]+|[0-9]+(\.[0-9]*)?)([eE][-+]?[0-9]+)?")
_INFINITY = re.compile(r"([-+]?)\.(inf|Inf|INF)")
_NAN = re.compile(r"\.(nan|NaN|NAN)")
_SHAPED = frozenset(
    {
        "properties",
        "additionalProperties",
        "patternProperties",
        "propertyNames",
        "items",
        "prefixItems",
        "contains",
        "allOf",
        "not",
    },
)
"""The keywords of a node for a structure, or for a type the kinds cannot state."""

SURROGATE = re.compile("[\ud800-\udfff]")
"""A surrogate code point, which UTF-8 cannot encode."""

LONE_SURROGATE = "a lone surrogate is no character, and is not read"
"""Why a text that holds a lone surrogate is refused."""


class ReadError(ValueError):
    """A text that is not read; the message never quotes it."""


def read(text: str, node: Node, defs: Node) -> object:  # noqa: PLR0911 - one per rule
    """The JSON value a text stands for at a place.

    Args:
        text: The text, as given.
        node: The schema node of the place it goes to.
        defs: The schema's definitions, which ``$ref`` points into.

    Raises:
        ReadError: A whole number of more digits than the interpreter converts,
            a number spelling that would become infinity without spelling it, or
            a JSON string that holds a lone surrogate.
    """
    taken = kinds(node, defs)
    if taken == TEXT:
        return text
    if "null" in taken and text in NULL:
        return None
    if "boolean" in taken and text in _TRUE | _FALSE:
        return text in _TRUE
    if "integer" in taken and (_WHOLE.fullmatch(text) or _BASED.fullmatch(text)):
        return whole(text)
    if taken & {"integer", "number"} and "string" not in taken:
        number = _number(text)
        if number is not None:
            return number
    if "string" in taken:
        quoted = _quoted(text)
        if quoted is not None:
            return quoted
    return text


def core(text: str) -> object:
    """The value a plain scalar of a YAML file stands for, by YAML 1.2's core schema.

    Raises:
        ReadError: A whole number of more digits than the interpreter converts,
            or a number spelling that would become infinity without spelling it.
    """
    if text in _CORE_NULL:
        return None
    if text in _TRUE | _FALSE:
        return text in _TRUE
    if _WHOLE.fullmatch(text) or _BASED.fullmatch(text):
        return whole(text)
    number = _number(text)
    return text if number is None else number


def kinds(node: Node, defs: Node) -> Kinds:
    """The kinds of the scalar values a place takes.

    Its members that pydantic cannot describe, and those that take a structure,
    add none.
    """
    found: set[str] = set()
    for member in branches(node, defs):
        found |= member_kinds(member) or frozenset()
    return frozenset(found)


def member_kinds(member: Node) -> Kinds | None:
    """The kinds one member of a place takes; None where it takes a structure.

    A member pydantic cannot describe takes none.
    """
    if MARK in member:
        return frozenset()
    if "enum" in member or "const" in member:
        values = member["enum"] if "enum" in member else [member["const"]]
        named = frozenset(map(_kind, values))
    elif "type" in member:
        written = member["type"]
        named = frozenset(written if isinstance(written, list) else [written])
    else:
        return None if _SHAPED & member.keys() else ALL_KINDS
    return named if named <= ALL_KINDS else None


def _kind(value: object) -> str:
    """The kind of a JSON value; a list and a mapping are a structure."""
    match value:
        case None:
            return "null"
        case bool():
            return "boolean"
        case int():
            return "integer"
        case float():
            return "number"
        case str():
            return "string"
    return "structure"


def whole(text: str) -> int:
    """The integer a whole number spells: decimal, or octal or hexadecimal.

    Raises:
        ReadError: It has more digits than the interpreter converts.
    """
    if _BASED.fullmatch(text):
        return int(text, 0)
    try:
        return int(text)
    except ValueError:
        limit = sys.get_int_max_str_digits()
        msg = f"a whole number of more than {limit} digits is not read"
        raise ReadError(msg) from None


def _number(text: str) -> float | None:
    """The float a number spelling stands for; None for any other text."""
    if _NAN.fullmatch(text):
        return math.nan
    infinity = _INFINITY.fullmatch(text)
    if infinity:
        return -math.inf if infinity[1] == "-" else math.inf
    if not _DECIMAL.fullmatch(text):
        return None
    number = float(text)
    if math.isinf(number):
        msg = "a number too large for a float is not read; .inf spells infinity"
        raise ReadError(msg)
    return number


def _quoted(text: str) -> str | None:
    """The content of a JSON string; None for any other text.

    Raises:
        ReadError: The JSON string holds a lone surrogate.
    """
    if not (text.startswith('"') and text.endswith('"')):
        return None
    try:
        content: str = json.loads(text)
    except ValueError:
        return None
    if SURROGATE.search(content):
        raise ReadError(LONE_SURROGATE)
    return content
