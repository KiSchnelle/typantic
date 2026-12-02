"""Write the catalogue's entries for the page's tests: ``web/test/catalogue.json``.

Each entry of ``tests/catalogue.py`` is written with the description of its
model and its valid samples, so that the page's tests read every description
and set every sample through the form. A sample that gives a mapping is written
as its keys, each with the JSON text of its value as Python writes it, a number
as its literal (``NaN`` and ``Infinity`` among them); a root model's sample as
the JSON text of its value; any other sample as None.
Run from the repository's root::

    uv run python scripts/gen_catalogue.py          # write the file
    uv run python scripts/gen_catalogue.py --check  # exit 1 where it is stale
"""

import importlib
import json
import sys
from pathlib import Path
from typing import Any

from typantic.description import describe

ROOT = Path(__file__).parents[1]
"""The repository's root."""

TARGET = ROOT / "web" / "test" / "catalogue.json"
"""The file written."""


def _catalogue() -> Any:  # noqa: ANN401 - the tests' own module, untyped
    """The tests' catalogue, imported from its folder."""
    tests = str(ROOT / "tests")
    if tests not in sys.path:
        sys.path.insert(0, tests)
    return importlib.import_module("catalogue")


def _sample(given: object, *, root: bool) -> list[list[str]] | str | None:
    """A sample's keys with the JSON text of their values.

    A root model's sample is the JSON text of its value; another that gives no
    mapping is None.
    """
    if root:
        return json.dumps(given, ensure_ascii=False)
    if not isinstance(given, dict):
        return None
    return [
        [key, json.dumps(value, ensure_ascii=False)] for key, value in given.items()
    ]


def render() -> str:
    """The whole of ``catalogue.json``."""
    catalogue = _catalogue()
    entries = []
    for entry in catalogue.ALL:
        description = describe(catalogue.model_for(entry))
        samples = [
            _sample(catalogue.given_for(entry, sample), root=description["root"])
            for sample in entry.valid
        ]
        entries.append({"id": entry.id, "description": description, "samples": samples})
    text = json.dumps({"entries": entries}, ensure_ascii=False, allow_nan=False)
    return f"{text}\n"


def main(arguments: list[str]) -> int:
    """Write the file, or with ``--check`` say whether it is stale; the status."""
    text = render()
    if arguments == ["--check"]:
        if TARGET.read_text(encoding="utf-8") == text:
            return 0
        sys.stderr.write(f"{TARGET} is stale: run python scripts/gen_catalogue.py\n")
        return 1
    TARGET.write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
