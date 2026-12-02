"""A brand an installed package registers for the page, read as files.

A package that presents the page as its own registers one entry point in
``BRAND_GROUP``, whose value names a package that holds ``brand.json`` and,
optionally, ``mark.svg``. The folder is found with ``find_spec`` of the value's
first part, the rest walked as folders; nothing of the package is imported or
run. The entries are read in order of their names at the server's start: the
first one that holds is used, and a line says why each other is not.
"""

import base64
from collections.abc import Sequence
from importlib import metadata
from importlib.util import find_spec
from pathlib import Path
from typing import Annotated, Final, NamedTuple

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .._names import BRAND_GROUP
from .answers import Brand
from .store import joined

ONE_LINE: Final = (
    r"^[^\s\x00-\x1f\x7f-\x9f\u2028\u2029]"
    r"(?:[^\x00-\x1f\x7f-\x9f\u2028\u2029]*[^\s\x00-\x1f\x7f-\x9f\u2028\u2029])?$"
)
"""A brand's name: one line without leading/trailing whitespace or control chars."""

MARK_LIMIT: Final = 64 * 1024
"""The most bytes ``mark.svg`` holds."""


class Branded(BaseModel):
    """What ``brand.json`` holds: the name the page shows, and its accent."""

    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, Field(min_length=1, max_length=40, pattern=ONE_LINE)]
    accent: Annotated[str, Field(pattern=r"^#[0-9a-fA-F]{6}$")] | None = None


class Branding(NamedTuple):
    """The brand the page shows, its mark, and why each other brand is not used.

    ``mark`` is ``mark.svg`` as a ``data:`` address, None where the brand has
    none; ``lines`` are what the start prints of the brands not used.
    """

    brand: Brand | None
    mark: str | None
    lines: list[str]


class _Broken(Exception):  # noqa: N818 - a brand that does not hold
    """Why a brand's files do not hold."""


def read_brands(group: str = BRAND_GROUP) -> Branding:
    """The first brand of the group that holds, by entry name; why each other not."""
    entries: Sequence[metadata.EntryPoint] = sorted(
        metadata.entry_points(group=group), key=lambda entry: entry.name
    )
    used: tuple[str, Brand, str | None] | None = None
    lines: list[str] = []
    for entry in entries:
        if used is not None:
            why = f"brand {used[0]} comes first by name"
        else:
            try:
                used = (entry.name, *_read(entry.value))
            except _Broken as broken:
                why = str(broken)
            else:
                continue
        lines.append(f"Brand {entry.name} not used: {why}")
    if used is None:
        return Branding(None, None, lines)
    return Branding(used[1], used[2], lines)


def _read(value: str) -> tuple[Brand, str | None]:
    """The brand and the mark of the package an entry's value names.

    Raises:
        _Broken: The package, its folder or its files do not hold.
    """
    folder = _folder(value)
    try:
        text = (folder / "brand.json").read_bytes()
    except OSError as error:
        msg = f"brand.json cannot be read: {error.strerror}"
        raise _Broken(msg) from None
    try:
        branded = Branded.model_validate_json(text)
    except ValidationError as error:
        msg = f"brand.json: {joined(error)}"
        raise _Broken(msg) from None
    brand: Brand = {"name": branded.name, "accent": branded.accent}
    return brand, _mark(folder / "mark.svg")


def _folder(value: str) -> Path:
    """The folder of the package an entry's value names, nothing imported.

    Raises:
        _Broken: No package is named so, or no folder.
    """
    first, *rest = value.split(".")
    if not first.isidentifier() or any(not part.isidentifier() for part in rest):
        msg = f"no package is named {value}"
        raise _Broken(msg)
    try:
        spec = find_spec(first)
    except (ImportError, ValueError):
        spec = None
    if spec is None or not spec.submodule_search_locations:
        msg = f"no package is named {first}"
        raise _Broken(msg)
    folder = Path(next(iter(spec.submodule_search_locations)), *rest)
    if not folder.is_dir():
        msg = f"the package {first} has no folder {'/'.join(rest)}"
        raise _Broken(msg)
    return folder


def _mark(file: Path) -> str | None:
    """``mark.svg`` as a ``data:`` address; None where there is none.

    Raises:
        _Broken: It is over ``MARK_LIMIT`` bytes, or cannot be read.
    """
    try:
        with file.open("rb") as stream:
            held = stream.read(MARK_LIMIT + 1)
    except FileNotFoundError:
        return None
    except OSError as error:
        msg = f"mark.svg cannot be read: {error.strerror}"
        raise _Broken(msg) from None
    if len(held) > MARK_LIMIT:
        msg = f"mark.svg is over {MARK_LIMIT // 1024} KiB"
        raise _Broken(msg)
    return f"data:image/svg+xml;base64,{base64.b64encode(held).decode()}"
