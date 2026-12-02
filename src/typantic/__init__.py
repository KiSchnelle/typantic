"""Interfaces generated from a pydantic settings model and a function.

An author imports what they write from the package itself: ``App``, to which
each command is added as a settings model and the function that takes it; the
markers ``AppliesWhen``, ``Hint`` and ``Output``; and ``group``, which names the
group of a model class's settings. Each name is loaded when it is first used, so
that importing the package, or a model that imports the markers, loads nothing
else.
"""

import importlib
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # pragma: no cover - read by type checkers, never run
    from .app import App
    from .markers import AppliesWhen, Hint, Output, group

__all__ = ["App", "AppliesWhen", "Hint", "Output", "group"]

_HOMES = {
    "App": "app",
    "AppliesWhen": "markers",
    "Hint": "markers",
    "Output": "markers",
    "group": "markers",
}
"""The module that holds each name an author imports from the package."""


def __getattr__(name: str) -> object:
    """Load a name an author imports from the package, the first time it is used.

    Raises:
        AttributeError: The package has no such name.
    """
    home = _HOMES.get(name)
    if home is None:
        msg = f"module {__name__!r} has no attribute {name!r}"
        raise AttributeError(msg)
    found: object = getattr(importlib.import_module(f".{home}", __name__), name)
    globals()[name] = found
    return found
