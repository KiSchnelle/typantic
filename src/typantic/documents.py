"""Documents and settings files, read into plain values.

A plain value is null, a boolean, a whole number, a float, a text, a list, or a
mapping with text keys. ``document`` reads one JSON document, the value of a
JSON option or of a variable, as RFC 8259 has it: there is no NaN or Infinity.
``read_file`` reads a settings file, which ``@PATH`` at a JSON option names
too. A file named ``.json`` is read by Python's JSON reader, where ``NaN``,
``Infinity`` and ``-Infinity`` are their text, as a flag gives them to pydantic.
Any other file is parsed by PyYAML, whose syntax is YAML 1.1's, and its plain
scalars are read by YAML 1.2's core schema: ``1e3`` is a number, ``yes``,
``on`` and ``2026-01-01`` are text, ``010`` is 10, ``0x10`` is 16, and ``~``
and an empty value are null. U+0085, U+2028 and U+2029, which YAML 1.1 takes
for line breaks and YAML 1.2 for text, are refused in a YAML file. A key that is
not text is its text as written: ``1: a`` gives the key ``"1"``. A file that
holds nothing but white space or comments holds no document.

Every text is one a program can write: two escapes that make a pair of
surrogates are its character, and a lone surrogate is refused. Refused as well,
each with the line and column where the reader gives them, and never with a
quote of the file, since a line of a settings file can hold a secret: a file
that cannot be opened or is not UTF-8 (a byte-order mark is fine), a syntax
error, an explicit tag, an anchor or an alias, a key given twice in one mapping,
a key that is a list or a mapping, lists and mappings nested deeper than
``DEPTH``, a whole number of more digits than the interpreter converts, a number
too large for a float, and a second document.
"""

import codecs
import json
import math
import re
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple, NoReturn, Protocol

import yaml
from yaml.events import AliasEvent, CollectionStartEvent
from yaml.nodes import MappingNode, Node, ScalarNode
from yaml.reader import ReaderError

from .reading import LONE_SURROGATE, SURROGATE, ReadError, core, whole

DEPTH = 100
"""How deep the lists and mappings of a document may lie inside one another."""

DEEPER = f"a document nested deeper than {DEPTH} levels is not read"
"""Why a document nested too deeply is refused."""

_BREAKS = re.compile("[\x85\u2028\u2029]")
"""The characters the YAML reader, whose syntax is YAML 1.1's, takes for line
breaks, which YAML 1.2 reads as text."""

_QUOTED = re.compile(r"'(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\"")
"""A fragment a reader's message quotes, which can be part of the file."""

_KEPT = re.compile(r"'(?:<[a-z ]+>|\\t|[,:?\[\]{}-])'")
"""A quoted fragment that is the reader's own word or a mark of YAML's syntax."""


class _Mark(Protocol):
    """A place in a YAML file, as PyYAML's reader marks it: both counted from 0."""

    line: int
    column: int


class Contents(NamedTuple):
    """What a settings file holds.

    Attributes:
        value: Its one document as plain values; None where it holds none.
        empty: Why it holds no document, as a clause (``it is empty``); None
            where it holds one.
    """

    value: object
    empty: str | None = None


def document(text: str) -> object:
    """One JSON document, as plain values.

    It is refused when it is no JSON (RFC 8259, which has no NaN or Infinity), and
    where it holds a lone surrogate, a number too large for a float, a whole
    number of more digits than the interpreter converts, a key given twice in one
    object, or lists and mappings nested deeper than ``DEPTH``. No message quotes
    the document.

    Raises:
        ReadError: It is refused; the message says where, where the reader can.
    """
    try:
        return _json(text, _constant)
    except json.JSONDecodeError as error:
        msg = f"not JSON: {error.msg} at line {error.lineno} column {error.colno}"
        raise ReadError(msg) from None


def read_as_json(path: str) -> bool:
    """Whether a settings file is read as JSON: it is named ``.json``, in any case."""
    return Path(path).suffix.lower() == ".json"


def read_file(path: str) -> Contents:
    """What a settings file holds, as plain values.

    Raises:
        ReadError: It cannot be read, or what it holds is refused; the message
            names the line and column where the reader gives them.
    """
    try:
        data = Path(path).read_bytes()
    except OSError as error:
        msg = f"the file cannot be read: {error.strerror or type(error).__name__}"
        raise ReadError(msg) from None
    text = _decoded(data.removeprefix(codecs.BOM_UTF8))
    if not text.strip(" \t\r\n"):
        return Contents(None, "it is empty")
    if read_as_json(path):
        try:
            value = _json(text, str)
        except json.JSONDecodeError as error:
            msg = f"line {error.lineno} column {error.colno}: not JSON: {error.msg}"
            raise ReadError(msg) from None
        return Contents(value)
    return _yaml(text)


def _decoded(data: bytes) -> str:
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as error:
        before = data[: error.start].decode("utf-8")
        msg = f"{_where(before, len(before))}: not UTF-8 text"
        raise ReadError(msg) from None


def _json(text: str, constant: Callable[[str], object]) -> object:
    """A JSON text's value, every number, key and text checked.

    Raises:
        json.JSONDecodeError: It is no JSON.
        ReadError: It holds what is refused.
    """
    try:
        value = json.loads(
            text,
            object_pairs_hook=_object,
            parse_float=_float,
            parse_int=whole,
            parse_constant=constant,
        )
    except RecursionError:
        raise ReadError(DEEPER) from None
    if _depth(value) > DEPTH:
        raise ReadError(DEEPER)
    _texts(value)
    return value


def _yaml(text: str) -> Contents:
    found = _BREAKS.search(text)
    if found:
        said = f"U+{ord(found[0]):04X}, which the YAML reader takes for a line break"
        msg = f"{_where(text, found.start())}: {said}, is not read"
        raise ReadError(msg)
    try:
        loader = _Loader(text)
    except ReaderError as error:
        where = _where(text, int(error.position))
        msg = f"{where}: a character a YAML file may not hold"
        raise ReadError(msg) from None
    try:
        node = loader.get_node() if loader.check_node() else None
        _single(loader)
        value = None if node is None else _plain(node)
    except yaml.MarkedYAMLError as error:
        problem = _QUOTED.sub(_left_out, error.problem or "not YAML")
        mark = error.problem_mark or error.context_mark
        raise ReadError(_at(mark, problem)) from None
    finally:
        loader.dispose()
    if node is None:
        return Contents(None, "every line in it is a comment")
    return Contents(value)


class _Loader(yaml.BaseLoader):
    """PyYAML's parser and composer, refusing what a settings file does not hold.

    It resolves nothing: ``_plain`` reads each scalar by YAML 1.2's core schema.
    """

    def __init__(self, text: str) -> None:
        super().__init__(text)
        self.depth = 0

    def compose_node(self, parent: Node | None, index: int) -> Node | None:
        self.check_event()
        event = self.current_event
        if isinstance(event, AliasEvent):
            raise ReadError(_at(event.start_mark, "an alias (*name) is not read"))
        if event.anchor is not None:
            raise ReadError(_at(event.start_mark, "an anchor (&name) is not read"))
        if event.tag is not None:
            raise ReadError(_at(event.start_mark, "a tag (!name) is not read"))
        collection = isinstance(event, CollectionStartEvent)
        self.depth += collection
        if self.depth > DEPTH:
            raise ReadError(_at(event.start_mark, DEEPER))
        node = super().compose_node(parent, index)
        self.depth -= collection
        return node


def _single(loader: _Loader) -> None:
    """Refuse a second document, once the first is read."""
    if loader.check_node():
        mark = loader.current_event.start_mark
        msg = _at(mark, "a second document starts here; a file holds one")
        raise ReadError(msg)


def _plain(node: Node) -> object:
    """A node's plain value: a plain scalar read by YAML 1.2's core schema."""
    if isinstance(node, ScalarNode):
        text = _text_at(node)
        if node.style is not None:
            return text
        try:
            return core(text)
        except ReadError as error:
            raise ReadError(_at(node.start_mark, str(error))) from None
    if not isinstance(node, MappingNode):
        return [_plain(item) for item in node.value]
    mapping: dict[str, object] = {}
    for key, value in node.value:
        if not isinstance(key, ScalarNode):
            msg = "a key that is a list or a mapping is not read"
            raise ReadError(_at(key.start_mark, msg))
        text = _text_at(key)
        if text in mapping:
            msg = "a key is given twice in one mapping"
            raise ReadError(_at(key.start_mark, msg))
        mapping[text] = _plain(value)
    return mapping


def _text_at(node: ScalarNode) -> str:
    text: str = node.value
    try:
        return _text(text)
    except ReadError as error:
        raise ReadError(_at(node.start_mark, str(error))) from None


def _text(text: str) -> str:
    """A text with each pair of surrogates as its character.

    Raises:
        ReadError: It holds a lone surrogate.
    """
    if not SURROGATE.search(text):
        return text
    try:
        return text.encode("utf-16", "surrogatepass").decode("utf-16")
    except UnicodeDecodeError:
        raise ReadError(LONE_SURROGATE) from None


def _texts(value: object) -> None:
    """Refuse a lone surrogate in any key or text of a JSON value."""
    if isinstance(value, str):
        if SURROGATE.search(value):
            raise ReadError(LONE_SURROGATE)
    elif isinstance(value, dict):
        for key, item in value.items():
            _texts(key)
            _texts(item)
    elif isinstance(value, list):
        for item in value:
            _texts(item)


def _left_out(found: re.Match[str]) -> str:
    return found[0] if _KEPT.fullmatch(found[0]) else "(text left out)"


def _where(text: str, position: int) -> str:
    """The line and column of a position in a text, both counted from 1."""
    before = text[:position]
    line, column = before.count("\n") + 1, position - before.rfind("\n")
    return f"line {line} column {column}"


def _at(mark: _Mark | None, problem: str) -> str:
    """A problem at the place a mark of YAML's reader names, where it names one."""
    where = "" if mark is None else f"line {mark.line + 1} column {mark.column + 1}: "
    return f"{where}{problem}"


def _object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    found = dict(pairs)
    if len(found) < len(pairs):
        msg = "a key is given twice in one object"
        raise ReadError(msg)
    return found


def _float(text: str) -> float:
    number = float(text)
    if math.isinf(number):
        msg = "a number too large for a float is not read"
        raise ReadError(msg)
    return number


def _constant(_spelled: str) -> NoReturn:
    msg = "NaN and Infinity are not JSON"
    raise ReadError(msg)


def _depth(value: object) -> int:
    """How many lists and mappings lie inside one another, at the deepest."""
    depth, level = 0, [value]
    while containers := [part for part in level if isinstance(part, list | dict)]:
        depth += 1
        level = [
            child
            for part in containers
            for child in (part.values() if isinstance(part, dict) else part)
        ]
    return depth
