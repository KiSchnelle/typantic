"""The package imports, and its name is spelled in one module only."""

import importlib
import re
from pathlib import Path

import pytest

import typantic
from typantic import _names

SRC = Path(__file__).parents[1] / "src"


def spellings_of(name):
    """A pattern for a name in any case, its words joined by any separator."""
    words = map(re.escape, re.split(r"[-_.]", name))
    return re.compile(r"[-_. ]?".join(words), re.IGNORECASE)


def source_files():
    return [
        path
        for path in sorted(SRC.rglob("*"))
        if path.is_file() and "__pycache__" not in path.parts
    ]


def test_the_package_imports_under_its_name():
    assert importlib.import_module(_names.PACKAGE) is typantic


def test_the_names_are_the_package_s_name_in_each_form():
    assert _names.PACKAGE == "typantic"
    assert _names.ENV_PREFIX == "TYPANTIC_"
    assert _names.APPS_GROUP == "typantic.apps"
    assert _names.BRAND_GROUP == "typantic.brand"
    assert _names.SCRIPT == "typantic"
    assert _names.STORE == ".typantic"


@pytest.mark.parametrize(
    "text",
    [
        "typantic",
        "typantic.apps",
        "TYPANTIC_LEVEL",
        "Typantic",
        "~/.typantic/jobs",
    ],
)
def test_the_pattern_finds_the_name_in_any_spelling(text):
    assert spellings_of(_names.PACKAGE).search(text)


@pytest.mark.parametrize("text", ["typan", "antic", "typ_antic", "typ antic"])
def test_the_pattern_takes_no_part_for_the_name(text):
    assert not spellings_of(_names.PACKAGE).search(text)


def test_only_the_names_module_spells_the_name():
    """Every file under src: the modules, and the page where it is built."""
    pattern = spellings_of(_names.PACKAGE)
    spelling = [
        path.relative_to(SRC).as_posix()
        for path in source_files()
        if pattern.search(path.read_bytes().decode("utf-8", errors="replace"))
    ]
    assert spelling == ["typantic/_names.py"]
