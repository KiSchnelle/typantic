"""The page's tests read the catalogue's entries from a file kept current."""

import importlib.util
import json
from pathlib import Path

import catalogue
import pytest

from typantic.description import describe

SCRIPT = Path(__file__).parents[2] / "scripts" / "gen_catalogue.py"


@pytest.fixture(scope="module")
def gen_catalogue():
    """The generator, loaded from its script."""
    spec = importlib.util.spec_from_file_location("gen_catalogue", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_page_s_catalogue_is_the_catalogue(gen_catalogue, capsys):
    status = gen_catalogue.main(["--check"])

    assert capsys.readouterr().err == ""
    assert status == 0


def test_a_stale_file_is_named_and_written_anew(
    gen_catalogue, tmp_path, monkeypatch, capsys
):
    target = tmp_path / "catalogue.json"
    target.write_text("{}\n", encoding="utf-8")
    monkeypatch.setattr(gen_catalogue, "TARGET", target)

    stale = gen_catalogue.main(["--check"])
    written = gen_catalogue.main([])

    assert stale == 1
    assert capsys.readouterr().err == (
        f"{target} is stale: run python scripts/gen_catalogue.py\n"
    )
    assert written == 0
    assert target.read_text(encoding="utf-8") == gen_catalogue.render()


def test_each_entry_holds_its_description_and_its_samples(gen_catalogue):
    written = json.loads(gen_catalogue.render())["entries"]
    by_id = {entry["id"]: entry for entry in written}

    assert [entry["id"] for entry in written] == [each.id for each in catalogue.ALL]
    for entry in catalogue.ALL:
        found = by_id[entry.id]
        model = catalogue.model_for(entry)
        assert found["description"] == json.loads(json.dumps(describe(model)))
        assert len(found["samples"]) == len(entry.valid)


@pytest.mark.parametrize(
    ("given", "written"),
    [
        ({"value": 1.0, "b": "x"}, [["value", "1.0"], ["b", '"x"']]),
        ({"value": float("nan")}, [["value", "NaN"]]),
        ({"value": [1, {"é": None}]}, [["value", '[1, {"é": null}]']]),
        ("text", None),
        ([1, 2], None),
    ],
)
def test_a_sample_is_its_keys_with_the_json_of_their_values(
    gen_catalogue, given, written
):
    assert gen_catalogue._sample(given, root=False) == written


@pytest.mark.parametrize(
    ("given", "written"),
    [([1, "2"], '[1, "2"]'), ({"é": 1.0}, '{"é": 1.0}'), (None, "null")],
)
def test_a_root_model_s_sample_is_the_json_of_its_value(gen_catalogue, given, written):
    assert gen_catalogue._sample(given, root=True) == written
