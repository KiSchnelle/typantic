"""Markers an author puts beside a setting's type in ``Annotated[...]``, and on a class.

>>> from typing import Annotated, Literal
>>> from pathlib import Path
>>> from pydantic import BaseModel
>>> @group("Output")
... class Export(BaseModel):
...     format: Literal["csv", "parquet"] = "csv"
...     compress: bool = False
...     level: Annotated[int, AppliesWhen(format="parquet")] = 5
...     index: Annotated[
...         bool, AppliesWhen(format="parquet") | AppliesWhen(compress=True)
...     ] = True
...     folder: Annotated[Path, Output(), Hint(short="-o")] = Path("out")
...     files: Annotated[list[Path], Hint(positional=True, group="Input")] = []
"""

import enum
import math
import re
from collections.abc import Callable
from dataclasses import dataclass, field

type Value = str | int | float | bool | None
"""A value a condition names: the value a config file writes for a choice."""

type _Conditions = tuple[tuple[str, tuple[Value, ...]], ...]
"""The conditions of one alternative: each setting named, with its values."""

type _Given = Value | enum.Enum | tuple[Value | enum.Enum, ...]
"""The value or values an author names for a setting."""

_FLAG = re.compile(r"--[a-z][a-z0-9]*(-[a-z0-9]+)*")
_SHORT = re.compile(r"-[A-Za-z]")
_VARIABLE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")

GROUP = "__settings_group__"
"""The attribute of a class that ``group`` names a group in."""


@dataclass(frozen=True, init=False)
class AppliesWhen:
    """The setting counts only while other settings of its model have given values.

    ``AppliesWhen(format="parquet")`` names one value, ``AppliesWhen(mode=("fast",
    "exact"))`` one of several, and several keywords are conditions that must all
    hold. An Enum member stands for its value. ``|`` joins markers into one whose
    alternatives each let the setting count: ``AppliesWhen(format="parquet") |
    AppliesWhen(compress=True)``, which ``AppliesWhen.any(format="parquet",
    compress=True)`` writes in short. Several markers on one setting must all hold.

    Attributes:
        alternatives: The conditions of each alternative: each setting named,
            with the values it may have.
    """

    alternatives: tuple[_Conditions, ...]
    # Which values are booleans: True equals 1 and hashes alike, and typing's
    # cache of Annotated would otherwise hand one marker out for the other.
    _booleans: tuple[tuple[tuple[bool, ...], ...], ...] = field(repr=False)

    def __init__(self, **conditions: _Given) -> None:
        """Take each condition as a setting's name and its value or values.

        Raises:
            TypeError: No condition is given, or a value is not text, a number,
                a boolean, None or an Enum member whose value is one of these.
            ValueError: A condition names no value, or a non-finite number.
        """
        if not conditions:
            msg = "AppliesWhen needs a condition, such as AppliesWhen(format='csv')"
            raise TypeError(msg)
        _hold(self, (_checked(conditions),))

    @classmethod
    def any(cls, **conditions: _Given) -> "AppliesWhen":
        """A marker with each condition as an alternative of its own.

        ``AppliesWhen.any(compress=True, format="parquet")`` is
        ``AppliesWhen(compress=True) | AppliesWhen(format="parquet")``.

        Raises:
            TypeError: No condition is given, or a value is not text, a number,
                a boolean, None or an Enum member whose value is one of these.
            ValueError: A condition names no value, or a non-finite number.
        """
        if not conditions:
            msg = (
                "AppliesWhen.any needs a condition, such as "
                "AppliesWhen.any(format='csv')"
            )
            raise TypeError(msg)
        return _joined(tuple((condition,) for condition in _checked(conditions)))

    def __or__(self, other: object) -> "AppliesWhen":
        """The marker whose alternatives are this one's, then the other's."""
        if not isinstance(other, AppliesWhen):
            return NotImplemented
        return _joined((*self.alternatives, *other.alternatives))

    def __repr__(self) -> str:
        """Spell the marker as an author writes it, its alternatives joined by |."""
        spelled = (f"AppliesWhen({_spelled(each)})" for each in self.alternatives)
        return " | ".join(spelled)


def _spelled(conditions: _Conditions) -> str:
    return ", ".join(
        f"{name}={values[0]!r}" if len(values) == 1 else f"{name}={values!r}"
        for name, values in conditions
    )


def _checked(conditions: dict[str, _Given]) -> _Conditions:
    return tuple((name, _values(name, wanted)) for name, wanted in conditions.items())


def _joined(alternatives: tuple[_Conditions, ...]) -> AppliesWhen:
    """A marker with these alternatives."""
    marker = object.__new__(AppliesWhen)
    _hold(marker, alternatives)
    return marker


def _hold(marker: AppliesWhen, alternatives: tuple[_Conditions, ...]) -> None:
    """Set a marker's alternatives, with which of their values are booleans."""
    object.__setattr__(marker, "alternatives", alternatives)
    booleans = tuple(
        tuple(tuple(isinstance(value, bool) for value in values) for _, values in each)
        for each in alternatives
    )
    object.__setattr__(marker, "_booleans", booleans)


@dataclass(frozen=True)
class Output:
    """The setting is the folder, or the file, the command writes its results to."""


@dataclass(frozen=True, kw_only=True, repr=False)
class Hint:
    """How the command line presents a setting, and where help and the form show it.

    Attributes:
        positional: It is given as a positional argument, not as a flag.
        short: Its short flag: a dash and one ASCII letter, such as ``-o``.
        flag: Its long flag, in place of the one its key makes, such as
            ``--out``; for a nested model also the start of its settings' flags.
        envvar: The environment variable it is read from, such as ``EXPORT_LEVEL``.
        group: The help group and form section it is shown in.
    """

    positional: bool = False
    short: str | None = None
    flag: str | None = None
    envvar: str | None = None
    group: str | None = None

    def __post_init__(self) -> None:
        """Check every argument.

        Raises:
            TypeError: ``positional`` is not True or False.
            ValueError: A flag, short flag, variable or group is malformed, or a
                positional setting is given a flag or a short flag.
        """
        if not isinstance(self.positional, bool):
            msg = f"Hint(positional={self.positional!r}) takes True or False"
            raise TypeError(msg)
        wanted = (
            ("short", self.short, _SHORT, "a dash and one letter, such as '-o'"),
            ("flag", self.flag, _FLAG, "'--' and lowercase words joined by '-'"),
            ("envvar", self.envvar, _VARIABLE, "a variable name, such as 'LEVEL'"),
        )
        for name, value, form, said in wanted:
            if value is not None and not (
                isinstance(value, str) and form.fullmatch(value)
            ):
                msg = f"Hint({name}={value!r}) takes {said}"
                raise ValueError(msg)
        if self.group is not None:
            _title(f"Hint(group={self.group!r})", self.group)
        if self.positional and (self.flag or self.short):
            msg = "Hint(positional=True) takes no flag and no short flag"
            raise ValueError(msg)

    def __repr__(self) -> str:
        """Spell the marker as an author writes it."""
        given = [
            f"{name}={value!r}"
            for name, value in vars(self).items()
            if value not in (None, False)
        ]
        return f"Hint({', '.join(given)})"


def group[C: type](title: str) -> Callable[[C], C]:
    """Name the help group and form section of the settings a class declares.

    A setting's own ``Hint(group=...)`` wins. A setting a subclass declares again
    without a ``Hint`` takes the group of the nearest class that declares it and
    is marked so, its own included; the ``Hint`` of a declaration above does
    not carry over.

    Raises:
        ValueError: The title is empty or not text.
    """
    _title(f"group({title!r})", title)

    def named(cls: C) -> C:
        setattr(cls, GROUP, title)
        return cls

    return named


def _title(written: str, title: object) -> None:
    if not isinstance(title, str) or not title.strip():
        msg = f"{written} takes a title, such as 'Output'"
        raise ValueError(msg)


def _values(name: str, wanted: object) -> tuple[Value, ...]:
    values = wanted if isinstance(wanted, tuple) else (wanted,)
    if not values:
        msg = f"AppliesWhen({name}=()) names no value"
        raise ValueError(msg)
    return tuple(_value(name, value) for value in values)


def _value(name: str, value: object) -> Value:
    plain = value.value if isinstance(value, enum.Enum) else value
    if isinstance(plain, float) and not math.isfinite(plain):
        msg = f"AppliesWhen({name}=...) takes a finite number, not {value!r}"
        raise ValueError(msg)
    if plain is None or isinstance(plain, str | int | float):
        return plain
    msg = (
        f"AppliesWhen({name}=...) takes text, a number, a boolean, None or an "
        f"Enum member with such a value, not {value!r}"
    )
    raise TypeError(msg)
