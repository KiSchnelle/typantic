"""A brand an installed package registers: read as files, the first by name used."""

import base64
import json
import sys
import types
from importlib import metadata

import pytest

from typantic import _names
from typantic.server import brand
from typantic.server.brand import MARK_LIMIT, Branding, read_brands

MARK = b'<svg xmlns="http://www.w3.org/2000/svg"><circle r="4"/></svg>'


@pytest.fixture
def entries(monkeypatch, tmp_path):
    """The group's entries, set by each test; packages made under ``tmp_path``."""
    made = []

    def listed(*, group):
        return [entry for entry in made if entry.group == group]

    monkeypatch.setattr(brand.metadata, "entry_points", listed)
    monkeypatch.syspath_prepend(str(tmp_path))
    return made


def register(entries, name, value, group=_names.BRAND_GROUP):
    entries.append(metadata.EntryPoint(name=name, value=value, group=group))


def package(tmp_path, name, document=None, mark=None, folder=""):
    """A package whose import fails, holding ``brand.json`` and ``mark.svg``."""
    root = tmp_path / name
    root.mkdir()
    (root / "__init__.py").write_text("raise ImportError('imported')\n", "utf-8")
    held = root / folder
    held.mkdir(parents=True, exist_ok=True)
    if document is not None:
        text = document if isinstance(document, str) else json.dumps(document)
        (held / "brand.json").write_text(text, encoding="utf-8")
    if mark is not None:
        (held / "mark.svg").write_bytes(mark)
    return held


def address(mark):
    return f"data:image/svg+xml;base64,{base64.b64encode(mark).decode()}"


def test_without_a_brand_none_is_used(entries):
    assert read_brands() == Branding(None, None, [])


def test_one_brand_is_used_with_its_mark_and_nothing_of_it_is_imported(
    entries, tmp_path
):
    package(tmp_path, "acme", {"name": "Acme", "accent": "#0F766E"}, MARK)
    register(entries, "acme", "acme")

    found = read_brands()

    assert found == Branding({"name": "Acme", "accent": "#0F766E"}, address(MARK), [])
    assert "acme" not in sys.modules


def test_a_brand_without_a_mark_or_an_accent_has_none(entries, tmp_path):
    package(tmp_path, "acme", {"name": "Acme"})
    register(entries, "acme", "acme")

    assert read_brands() == Branding({"name": "Acme", "accent": None}, None, [])


def test_the_value_s_further_parts_are_walked_as_folders(entries, tmp_path):
    package(tmp_path, "acme", {"name": "Acme"}, folder="assets/brand")
    register(entries, "acme", "acme.assets.brand")

    assert read_brands().brand == {"name": "Acme", "accent": None}


def test_of_two_brands_the_first_by_entry_name_is_used(entries, tmp_path):
    package(tmp_path, "zeta", {"name": "Zeta"})
    package(tmp_path, "acme", {"name": "Acme"})
    register(entries, "zeta", "zeta")
    register(entries, "acme", "acme")
    register(entries, "other", "acme", group="elsewhere")

    found = read_brands()

    assert found.brand == {"name": "Acme", "accent": None}
    assert found.lines == ["Brand zeta not used: brand acme comes first by name"]


@pytest.mark.parametrize(
    ("document", "mark", "folder", "value", "why"),
    [
        pytest.param(
            {"name": "Acme", "accent": "blue"},
            None,
            "",
            "acme",
            "brand.json: accent: String should match pattern '^#[0-9a-fA-F]{6}$'",
            id="an accent",
        ),
        pytest.param(
            {"name": "A" * 41},
            None,
            "",
            "acme",
            "brand.json: name: String should have at most 40 characters",
            id="a long name",
        ),
        pytest.param(
            {"name": ""},
            None,
            "",
            "acme",
            "brand.json: name: String should have at least 1 character",
            id="an empty name",
        ),
        pytest.param(
            {"name": "Ac\nme"},
            None,
            "",
            "acme",
            f"brand.json: name: String should match pattern '{brand.ONE_LINE}'",
            id="two lines",
        ),
        pytest.param(
            {"name": "Acme", "colour": "#000000"},
            None,
            "",
            "acme",
            "brand.json: colour: Extra inputs are not permitted",
            id="another key",
        ),
        pytest.param(
            "{not json",
            None,
            "",
            "acme",
            "brand.json: Invalid JSON: key must be a string at line 1 column 2",
            id="no JSON",
        ),
        pytest.param(
            None,
            None,
            "",
            "acme",
            "brand.json cannot be read: No such file or directory",
            id="no brand.json",
        ),
        pytest.param(
            {"name": "Acme"},
            b"<" * (MARK_LIMIT + 1),
            "",
            "acme",
            "mark.svg is over 64 KiB",
            id="a large mark",
        ),
        pytest.param(
            {"name": "Acme"},
            None,
            "",
            "acme.assets",
            "the package acme has no folder assets",
            id="no folder",
        ),
        pytest.param(
            {"name": "Acme"},
            None,
            "",
            "nosuchpackage",
            "no package is named nosuchpackage",
            id="no package",
        ),
        pytest.param(
            {"name": "Acme"}, None, "", "", "no package is named ", id="no name"
        ),
    ],
)
def test_a_brand_that_does_not_hold_is_not_used_and_says_why(  # noqa: PLR0917
    entries, tmp_path, document, mark, folder, value, why
):
    package(tmp_path, "acme", document, mark, folder)
    register(entries, "acme", value)

    assert read_brands() == Branding(None, None, [f"Brand acme not used: {why}"])


def test_a_mark_of_64_kib_is_used(entries, tmp_path):
    mark = b"<" * MARK_LIMIT
    package(tmp_path, "acme", {"name": "Acme"}, mark)
    register(entries, "acme", "acme")

    assert read_brands().mark == address(mark)


def test_a_module_that_is_no_package_is_not_used(entries, tmp_path):
    (tmp_path / "single.py").write_text("", encoding="utf-8")
    register(entries, "single", "single")

    assert read_brands().lines == ["Brand single not used: no package is named single"]


def test_files_that_cannot_be_read_are_named(entries, tmp_path):
    folder = package(tmp_path, "acme", {"name": "Acme"})
    (folder / "mark.svg").mkdir()
    package(tmp_path, "beta")
    (tmp_path / "beta" / "brand.json").mkdir()
    register(entries, "acme", "acme")
    register(entries, "beta", "beta")

    assert read_brands().lines == [
        "Brand acme not used: mark.svg cannot be read: Is a directory",
        "Brand beta not used: brand.json cannot be read: Is a directory",
    ]


def test_after_a_brand_that_does_not_hold_the_next_is_used(entries, tmp_path):
    package(tmp_path, "acme", {"name": "Acme", "accent": "blue"})
    package(tmp_path, "beta", {"name": "Beta"})
    package(tmp_path, "gamma", {"name": "Gamma"})
    register(entries, "acme", "acme")
    register(entries, "beta", "beta")
    register(entries, "gamma", "gamma")

    found = read_brands()

    assert found.brand == {"name": "Beta", "accent": None}
    accent = "accent: String should match pattern '^#[0-9a-fA-F]{6}$'"
    assert found.lines == [
        f"Brand acme not used: brand.json: {accent}",
        "Brand gamma not used: brand beta comes first by name",
    ]


@pytest.mark.parametrize(
    "bad_name",
    [
        "   ",
        " Acme",
        "Acme ",
        "Ac\tme",
        "Ac\x1bme",
        "Ac\x7fme",
        "Ac\x85me",
        "Ac\u2028me",
        "Ac\u2029me",
    ],
)
def test_brand_name_rejects_blank_padded_and_control_characters(
    entries, tmp_path, bad_name
):
    package(tmp_path, "acme", {"name": bad_name})
    register(entries, "acme", "acme")

    found = read_brands()

    assert found.brand is None
    assert len(found.lines) == 1
    assert found.lines[0].startswith("Brand acme not used: brand.json: name:")


def test_brand_name_allows_interior_spaces(entries, tmp_path):
    package(tmp_path, "acme", {"name": "Acme Lab"})
    register(entries, "acme", "acme")

    assert read_brands().brand == {"name": "Acme Lab", "accent": None}


@pytest.mark.parametrize(
    "bad_value",
    ["acme..sub", "acme.../etc", "acme.a/b", "123bad", "acme."],
)
def test_brand_entry_value_rejects_non_identifier_segments(
    entries, tmp_path, bad_value
):
    package(tmp_path, "acme", {"name": "Acme"})
    register(entries, "acme", bad_value)

    found = read_brands()

    assert found == Branding(
        None, None, [f"Brand acme not used: no package is named {bad_value}"]
    )


def test_brand_handles_module_whose_spec_is_none(entries, monkeypatch):
    broken = types.ModuleType("broken_brand_pkg")
    broken.__spec__ = None
    monkeypatch.setitem(sys.modules, "broken_brand_pkg", broken)
    register(entries, "broken", "broken_brand_pkg")

    assert read_brands() == Branding(
        None, None, ["Brand broken not used: no package is named broken_brand_pkg"]
    )


def test_mark_enforces_size_limit_without_reading_entire_file(
    entries, tmp_path, monkeypatch
):
    folder = package(tmp_path, "acme", {"name": "Acme"}, b"<" * (MARK_LIMIT + 10_000))
    register(entries, "acme", "acme")
    sizes_read = []
    real_open = type(folder).open

    class Bounded:
        def __init__(self, wrapped):
            self._wrapped = wrapped

        def read(self, size=-1):
            data = self._wrapped.read(size)
            sizes_read.append((size, len(data)))
            return data

        def __enter__(self):
            self._wrapped.__enter__()
            return self

        def __exit__(self, *args):
            return self._wrapped.__exit__(*args)

    def tracking_open(self, mode="r", *args, **kwargs):
        handle = real_open(self, mode, *args, **kwargs)
        if self.name == "mark.svg":
            return Bounded(handle)
        return handle

    monkeypatch.setattr(type(folder), "open", tracking_open)

    found = read_brands()

    assert found == Branding(
        None, None, ["Brand acme not used: mark.svg is over 64 KiB"]
    )
    assert sizes_read == [(MARK_LIMIT + 1, MARK_LIMIT + 1)]
