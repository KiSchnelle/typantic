"""An author imports from the package itself, which loads each name on first use."""

import json
import subprocess
import sys

import pytest

import typantic
from typantic import _names, app, markers


def loaded_by(statement):
    """The top-level modules outside the standard library a statement loads."""
    code = (
        "import json, sys\n"
        "before = set(sys.modules)\n"
        f"{statement}\n"
        "names = {name.partition('.')[0] for name in set(sys.modules) - before}\n"
        "print(json.dumps(sorted(names - sys.stdlib_module_names)))\n"
    )
    found = subprocess.run(  # noqa: S603 - the interpreter running these tests
        [sys.executable, "-I", "-c", code],
        capture_output=True,
        check=True,
        text=True,
    ).stdout
    return json.loads(found)


def test_an_author_imports_every_name_from_the_package():
    assert typantic.__all__ == [
        "App",
        "AppliesWhen",
        "Hint",
        "Output",
        "group",
    ]
    assert typantic.App is app.App
    assert typantic.AppliesWhen is markers.AppliesWhen
    assert typantic.Hint is markers.Hint
    assert typantic.Output is markers.Output
    assert typantic.group is markers.group


def test_a_name_the_package_does_not_have_is_refused():
    with pytest.raises(AttributeError, match="has no attribute 'Missing'"):
        _ = typantic.Missing


@pytest.mark.parametrize(
    "names",
    ["", "AppliesWhen, Hint, Output, group"],
    ids=["the package", "the markers"],
)
def test_importing_the_package_or_its_markers_loads_nothing_else(names):
    statement = f"from {_names.PACKAGE} import {names}" if names else ""

    assert loaded_by(f"import {_names.PACKAGE}\n{statement}") == [_names.PACKAGE]


def test_a_name_is_loaded_when_it_is_first_used():
    loaded = loaded_by(f"from {_names.PACKAGE} import App")

    assert _names.PACKAGE in loaded
    assert "pydantic" in loaded
