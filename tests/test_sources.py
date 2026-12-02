"""Environment variables give values too, and every source is merged by precedence."""

import io
import sys
from typing import Annotated

import pytest
from pydantic import AliasChoices, AliasPath, BaseModel, ConfigDict, Field, RootModel

from typantic.description import describe
from typantic.line import NOTHING, Misread, read_line
from typantic.markers import Hint
from typantic.options import assign
from typantic.sources import merged, normalized, variables

DIGITS = sys.get_int_max_str_digits()


class Window(BaseModel):
    low: int = Field(0, validation_alias=AliasChoices("low", "lo"))
    high: int = 1


class Serve(BaseModel):
    host: Annotated[str, Hint(envvar="SERVE_HOST")] = "localhost"
    port: Annotated[int, Hint(envvar="SERVE_PORT")] = 8080
    fast: Annotated[bool, Hint(envvar="SERVE_FAST")] = False
    tags: Annotated[list[str], Hint(envvar="SERVE_TAGS")] = []
    size: Annotated[tuple[int, int], Hint(envvar="SERVE_SIZE")] = (1, 1)
    doc: Annotated[dict[str, int], Hint(envvar="SERVE_DOC")] = {}
    label: str = "x"
    window: Window | None = Field(None, validation_alias=AliasChoices("window", "win"))
    target: Annotated[str, Hint(positional=True, envvar="SERVE_TARGET")] = "."


class Deep(BaseModel):
    first: int = Field(0, validation_alias=AliasPath("a", 0))
    inner: Window | None = Field(None, validation_alias=AliasPath("b", "c"))
    window: Window | None = None


class Level(RootModel[Annotated[int, Hint(envvar="LEVEL")]]):
    pass


def environment(model, **env):
    options = assign(model)
    defs = describe(model)["schema"].get("$defs", {})
    return variables(options, defs, env)


def words(model, *line):
    options = assign(model)
    defs = describe(model)["schema"].get("$defs", {})
    return read_line(options, defs, line, io.StringIO()).mapping


def merge(model, *sources):
    return merged(describe(model), sources)


# Environment variables.
def test_a_variable_is_read_only_where_a_hint_names_it():
    found = environment(Serve, SERVE_HOST="h", LABEL="y", label="y", SERVE_LABEL="y")

    assert found.mapping == {"host": "h"}
    assert found.origins == {("host",): "$SERVE_HOST"}


def test_a_boolean_pair_or_one_value_is_read_as_a_flags_text():
    found = environment(Serve, SERVE_PORT="0x10", SERVE_FAST="false", SERVE_TARGET="7")

    assert found.mapping == {"port": 16, "fast": False, "target": "7"}


def test_a_switchs_variable_reaches_pydantic_as_text_where_rule_t_leaves_it():
    assert environment(Serve, SERVE_FAST="yes").mapping == {"fast": "yes"}


def test_any_other_variable_holds_one_json_document():
    found = environment(
        Serve,
        SERVE_TAGS='["a", "b"]',
        SERVE_SIZE="[1, 2]",
        SERVE_DOC='{"a": 1}',
    )

    assert found.mapping == {"tags": ["a", "b"], "size": [1, 2], "doc": {"a": 1}}


def test_a_variable_is_never_read_as_a_path():
    found = environment(Serve, SERVE_DOC="@/etc/hostname", SERVE_HOST="@x")

    assert found.mapping == {"host": "@x"}
    assert found.problems == [
        Misread("$SERVE_DOC", "not JSON: Expecting value at line 1 column 1"),
    ]


def test_an_empty_variable_is_not_given():
    assert environment(Serve, SERVE_HOST="", SERVE_TAGS="").mapping == {}


def test_a_variable_that_cannot_be_read_is_a_problem_of_the_variable():
    found = environment(Serve, SERVE_PORT="9" * (DIGITS + 1))

    assert found.problems == [
        Misread(
            "$SERVE_PORT",
            f"a whole number of more than {DIGITS} digits is not read",
        ),
    ]
    assert found.mapping == {}


def test_a_root_models_variable_gives_its_value():
    assert environment(Level, LEVEL="3").mapping == 3
    assert environment(Level).mapping is NOTHING


# Precedence.
def test_the_command_line_wins_over_the_environment_per_key():
    env = environment(Serve, SERVE_PORT="1", SERVE_HOST="h").mapping
    line = words(Serve, "--port", "2")

    assert merge(Serve, env, line) == {"port": 2, "host": "h"}


def test_inside_a_nested_model_with_a_flag_per_field_a_source_wins_per_inner_key():
    below = {"window": {"low": 1, "high": 9}}
    line = words(Serve, "--window-low", "2")

    assert merge(Serve, below, line) == {"window": {"low": 2, "high": 9}}


class Deepest(BaseModel):
    a: int = 0
    b: int = 0


class Middle(BaseModel):
    inner: Deepest | None = None


class Top(BaseModel):
    outer: Middle | None = None


def test_two_nested_models_down_a_source_still_wins_per_inner_key():
    below = {"outer": {"inner": {"b": 7}}}
    line = words(Top, "--outer-inner-a", "5")

    assert merge(Top, below, line) == {"outer": {"inner": {"a": 5, "b": 7}}}


def test_a_list_a_tuple_or_a_json_value_replaces_the_one_below_whole():
    below = {"tags": ["a"], "size": [3, 4], "doc": {"a": 1, "b": 2}}
    line = words(Serve, "--tags", "x", "--size", "5", "6", "--doc", '{"c": 3}')

    assert merge(Serve, below, line) == {"tags": ["x"], "size": [5, 6], "doc": {"c": 3}}


def test_a_nested_model_given_as_no_mapping_below_is_replaced():
    line = words(Serve, "--window-high", "3")

    assert merge(Serve, {"window": None}, line) == {"window": {"high": 3}}
    assert merge(Serve, {"window": {"low": 1}}, {"window": None}) == {"window": None}


def test_the_defaults_are_never_placed():
    assert merge(Serve, {}, words(Serve)) == {}


def test_every_key_is_brought_to_its_first_input_key_before_sources_meet():
    below = {"win": {"high": 9, "lo": 5}}
    line = words(Serve, "--window-low", "2")

    assert merge(Serve, below, line) == {"window": {"high": 9, "low": 2}}


def test_a_setting_given_under_two_of_its_keys_keeps_both_for_validation_to_refuse():
    given = {"win": {"high": 9}, "window": {"lo": 1, "low": 2}}

    assert merge(Serve, given) == given


def test_a_key_no_setting_reads_is_kept_for_validation_to_refuse():
    given = {"a": [7], "b": {"c": {"lo": 1}}, "colour": "red"}

    assert merge(Deep, given) == given
    assert merge(Deep, {"window": {"lo": 1}}, {"window": {"high": 2}}) == {
        "window": {"low": 1, "high": 2},
    }


def test_a_value_inside_a_one_value_mapping_is_not_renamed():
    settings = describe(Serve)["settings"]

    assert normalized(settings, {"doc": {"lo": 1}, "win": 3}) == {
        "doc": {"lo": 1},
        "window": 3,
    }


@pytest.mark.parametrize(
    ("sources", "value"),
    [
        ((NOTHING, 3, NOTHING), 3),
        ((1, 2), 2),
        ((NOTHING,), NOTHING),
        ((), NOTHING),
    ],
)
def test_a_root_model_takes_the_value_of_the_highest_source_that_gives_one(
    sources,
    value,
):
    assert merge(Level, *sources) == value


def test_a_model_that_allows_extra_values_keeps_them():
    class Open(BaseModel):
        model_config = ConfigDict(extra="allow")

        size: int = 0

    assert merge(Open, {"size": 1, "other": [1]}, {"other": [2]}) == {
        "size": 1,
        "other": [2],
    }
