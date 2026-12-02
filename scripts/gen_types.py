"""Write the page's ``web/src/types.ts`` from the server's typed answers.

Every type the server's ``answers`` module exports becomes a TypeScript type of
the same name, with each type it refers to, a command's description and its
settings among them: a ``TypedDict`` an object type (a key that is not required
is optional), a pydantic model the object its JSON holds (every field, as the
server writes them all), a type alias a type of its own, a ``Literal`` a union
of its values; in a union, types that TypeScript writes alike are written once.
The job's states and the command's marks also become ``as const`` tuples,
``STATES`` and ``MARKS``, for maps that name every one. Run from the
repository's root::

    uv run python scripts/gen_types.py          # write the file
    uv run python scripts/gen_types.py --check  # exit 1 where it is stale
"""

import sys
import types
import typing
from pathlib import Path
from typing import Any, Literal, TypeAliasType, get_args, get_origin, is_typeddict

from pydantic import BaseModel, JsonValue

from typantic.command import Mark
from typantic.server import answers
from typantic.server.states import State

TARGET = Path(__file__).parents[1] / "web" / "src" / "types.ts"
"""The file written."""

RENAMED = {"Record": "JobRecord", "State": "FinalState", "Node": "SchemaNode"}
"""Types whose TypeScript name differs from their Python name, which TypeScript,
the browser's own types or the job's state already take."""

HEAD = """\
// Written by scripts/gen_types.py from the server's typed answers; do not edit.
// After a change to an answer, run: uv run python scripts/gen_types.py

export type JsonValue =
  | string
  | number
  | boolean
  | null
  | JsonValue[]
  | { [key: string]: JsonValue };
"""


class Writer:
    """The TypeScript of each named type, written once, in the order first met."""

    def __init__(self) -> None:
        """Begin with no type written."""
        self.written: dict[object, str] = {}
        self.blocks: list[str] = []

    def named(self, kind: object, name: str) -> str:
        """The name of a type, writing its declaration the first time."""
        if kind not in self.written:
            self.written[kind] = name
            self.blocks.append(self.declaration(kind, name))
        return self.written[kind]

    def declaration(self, kind: object, name: str) -> str:
        """``export type <name> = …;`` for a typed dictionary, a model or an alias."""
        if isinstance(kind, TypeAliasType):
            return f"export type {name} = {self.ts(kind.__value__)};\n"
        if is_typeddict(kind):
            hints = typing.get_type_hints(kind).items()
            optional: frozenset[str] = kind.__optional_keys__
            fields = [(key, self.ts(hint), key in optional) for key, hint in hints]
        else:
            model = typing.cast("type[BaseModel]", kind)
            fields = [
                (key, self.ts(field.annotation), False)
                for key, field in model.model_fields.items()
            ]
        lines = [f"  {key}{'?' * loose}: {text};" for key, text, loose in fields]
        return f"export type {name} = {{\n" + "\n".join(lines) + "\n};\n"

    def ts(self, kind: Any) -> str:  # noqa: ANN401, PLR0911 - one case per kind
        """The TypeScript of a Python type."""
        origin = get_origin(kind)
        if kind is JsonValue:
            return "JsonValue"
        if isinstance(kind, TypeAliasType):
            return self.named(kind, RENAMED.get(kind.__name__, kind.__name__))
        if origin is typing.Annotated:
            return self.ts(get_args(kind)[0])
        if origin is Literal:
            return " | ".join(_literal(value) for value in get_args(kind))
        if origin in {typing.Union, types.UnionType}:
            members = (self.ts(member) for member in get_args(kind))
            return " | ".join(dict.fromkeys(members))
        if origin in {list, tuple}:
            inner = self.ts(get_args(kind)[0])
            return f"({inner})[]" if " | " in inner else f"{inner}[]"
        if origin is dict:
            return f"{{ [key: string]: {self.ts(get_args(kind)[1])} }}"
        if is_typeddict(kind) or (
            isinstance(kind, type) and issubclass(kind, BaseModel)
        ):
            return self.named(kind, RENAMED.get(kind.__name__, kind.__name__))
        return SCALARS[kind]


SCALARS: dict[object, str] = {
    str: "string",
    int: "number",
    float: "number",
    bool: "boolean",
    type(None): "null",
    Any: "unknown",
}
"""The TypeScript of each plain type."""


def _literal(value: object) -> str:
    """A literal value as TypeScript writes it."""
    if isinstance(value, str):
        return f'"{value}"'
    return str(value).lower() if isinstance(value, bool) else str(value)


def _tuple(name: str, alias: TypeAliasType) -> str:
    """A literal type alias as an ``as const`` tuple and the type of its members."""
    values = ", ".join(_literal(value) for value in get_args(alias.__value__))
    every = f"{name.upper()}S"
    return (
        f"export const {every} = [{values}] as const;\n"
        f"export type {name} = (typeof {every})[number];\n"
    )


def render() -> str:
    """The whole of ``types.ts``."""
    writer = Writer()
    writer.written[State] = "State"
    writer.written[Mark] = "Mark"
    for name in answers.__all__:
        kind = getattr(answers, name)
        if is_typeddict(kind) or isinstance(kind, TypeAliasType):
            writer.named(kind, name)
    blocks = [HEAD, _tuple("State", State), _tuple("Mark", Mark), *writer.blocks]
    return "\n".join(blocks)


def main(arguments: list[str]) -> int:
    """Write the file, or with ``--check`` say whether it is stale; the status."""
    text = render()
    if arguments == ["--check"]:
        if TARGET.read_text(encoding="utf-8") == text:
            return 0
        sys.stderr.write(f"{TARGET} is stale: run python scripts/gen_types.py\n")
        return 1
    TARGET.write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
