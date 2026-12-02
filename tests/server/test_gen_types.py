"""The page's types are written from the server's typed answers, and kept current."""

import importlib.util
import typing
from pathlib import Path

import pytest

from typantic.command import Mark
from typantic.server import answers
from typantic.server.states import State

SCRIPT = Path(__file__).parents[2] / "scripts" / "gen_types.py"


@pytest.fixture(scope="module")
def gen_types():
    """The generator, loaded from its script."""
    spec = importlib.util.spec_from_file_location("gen_types", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_page_s_types_are_those_the_answers_give(gen_types, capsys):
    status = gen_types.main(["--check"])

    assert capsys.readouterr().err == ""
    assert status == 0


def test_a_stale_file_is_named_and_written_anew(
    gen_types, tmp_path, monkeypatch, capsys
):
    target = tmp_path / "types.ts"
    target.write_text("export type Old = {};\n", encoding="utf-8")
    monkeypatch.setattr(gen_types, "TARGET", target)

    stale = gen_types.main(["--check"])
    written = gen_types.main([])

    assert stale == 1
    assert capsys.readouterr().err == (
        f"{target} is stale: run python scripts/gen_types.py\n"
    )
    assert written == 0
    assert target.read_text(encoding="utf-8") == gen_types.render()


def test_every_answer_is_declared_once_under_its_name(gen_types):
    text = gen_types.render()
    declared = [
        name for name in answers.__all__ if typing.is_typeddict(getattr(answers, name))
    ]

    assert declared
    for name in declared:
        assert text.count(f"export type {name} = {{\n") == 1
    assert "export type JobRecord = {\n" in text
    assert "export type FinalState = {\n" in text
    assert "export type Location = Local | Ssh | Container | Slurm | Pbs;\n" in text


def test_the_states_and_the_marks_are_tuples_for_maps_that_name_each(gen_types):
    text = gen_types.render()
    states = ", ".join(f'"{state}"' for state in typing.get_args(State.__value__))
    marks = ", ".join(f'"{mark}"' for mark in typing.get_args(Mark.__value__))

    assert f"export const STATES = [{states}] as const;\n" in text
    assert "export type State = (typeof STATES)[number];\n" in text
    assert f"export const MARKS = [{marks}] as const;\n" in text
    assert "export type Mark = (typeof MARKS)[number];\n" in text


@pytest.mark.parametrize(
    ("kind", "written"),
    [
        (str | None, "string | null"),
        (list[str | int], "(string | number)[]"),
        (tuple[int, ...], "number[]"),
        (dict[str, bool], "{ [key: string]: boolean }"),
        (typing.Literal["a", 1, True], '"a" | 1 | true'),
        (typing.Annotated[float, "a mark"], "number"),
        (typing.Any, "unknown"),
        (int | float | None, "number | null"),
    ],
)
def test_each_kind_of_type_is_written_as_typescript_writes_it(gen_types, kind, written):
    assert gen_types.Writer().ts(kind) == written


def test_a_key_that_is_not_required_is_optional(gen_types):
    text = gen_types.render()

    assert "  problems?: Problem[];\n" in text
    assert "  description?: Description;\n" in text
    assert "  from: number;\n" in text


def test_a_command_s_description_and_its_settings_are_typed(gen_types):
    text = gen_types.render()

    assert "export type Description = {\n" in text
    assert "  schema: SchemaNode;\n  settings: { [key: string]: Setting };\n" in text
    assert "export type SchemaNode = { [key: string]: unknown };\n" in text
    assert "  settings: { [key: string]: Setting } | null;\n" in text
    assert "  hint: Hinted | null;\n" in text
    assert "export type Key = string | (string | number)[];\n" in text
    assert "export type Value = string | number | boolean | null;\n" in text
