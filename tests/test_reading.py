"""A flag's text is read into the JSON value its place takes."""

import itertools
import json
import math
import sys
from decimal import Decimal
from typing import Any

import pytest
from catalogue import ALL, FILESYSTEM_ROOT, model_for, same
from pydantic import BaseModel, ValidationError

from typantic.description import MARK, branches, describe
from typantic.reading import (
    ALL_KINDS,
    TEXT,
    ReadError,
    kinds,
    member_kinds,
    read,
)

DIGITS = sys.get_int_max_str_digits()


def node_of(annotation):
    """The schema node of a model's one setting, and the schema's definitions."""

    class Holder(BaseModel):
        value: annotation

    schema = describe(Holder)["schema"]
    return schema["properties"]["value"], schema.get("$defs", {})


def read_at(annotation, text):
    return read(text, *node_of(annotation))


# The rules, each with its examples.
def test_r0_a_place_that_takes_only_text_keeps_the_text():
    assert read_at(str, "007") == "007"
    assert read_at(str, '"q"') == '"q"'
    assert read_at(str, "null") == "null"
    assert read_at(str, "true") == "true"


@pytest.mark.parametrize("text", ["null", "Null", "NULL"])
def test_r1_null_is_read_where_the_place_takes_null(text):
    assert read_at(str | None, text) is None
    assert read_at(int | None, text) is None


@pytest.mark.parametrize("text", ["~", "", "none", "None", "nULL"])
def test_r1_no_other_spelling_is_null(text):
    assert read_at(str | None, text) == text


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("true", True),
        ("True", True),
        ("TRUE", True),
        ("false", False),
        ("False", False),
        ("FALSE", False),
    ],
)
def test_r2_a_boolean_is_read_where_the_place_takes_one(text, value):
    assert read_at(bool | int, text) is value
    assert read_at(bool | str, text) is value


@pytest.mark.parametrize("text", ["yes", "on", "1.0", "tRUE"])
def test_r2_no_other_spelling_is_a_boolean(text):
    assert read_at(bool | str, text) == text


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("7", 7),
        ("-7", -7),
        ("+007", 7),
        ("0", 0),
        ("-0", 0),
        ("0o17", 15),
        ("0x1F", 31),
        ("0x1f", 31),
    ],
)
def test_r3_a_whole_number_is_read_where_the_place_takes_integers(text, value):
    got = read_at(int | str, text)

    assert got == value
    assert type(got) is int


@pytest.mark.parametrize("text", ["-0x10", "+0x10", "-0o17", "0X10", "0b11"])
def test_r3_no_other_spelling_is_a_whole_number(text):
    assert read_at(int, text) == text


def test_r3_a_whole_number_at_a_boolean_or_integer_is_the_integer():
    got = read_at(bool | int, "1")

    assert got == 1
    assert got is not True


def test_r3_a_whole_number_as_long_as_the_interpreter_converts_is_read():
    text = "9" * DIGITS

    assert read_at(int, text) == int(text)
    assert read_at(int | str, f"-{text}") == -int(text)


@pytest.mark.parametrize("annotation", [int, int | str, int | float])
def test_r3_a_longer_whole_number_is_refused_without_quoting_it(annotation):
    text = "9" * (DIGITS + 1)

    with pytest.raises(ReadError) as refused:
        read_at(annotation, text)

    assert str(refused.value) == (
        f"a whole number of more than {DIGITS} digits is not read"
    )
    assert text not in str(refused.value)


def test_r3_a_long_hexadecimal_number_is_read():
    text = "0x" + "f" * 5000

    assert read_at(int, text) == int(text, 16)


@pytest.mark.parametrize(
    ("annotation", "text", "value"),
    [
        (float, "1e3", 1000.0),
        (float, "1E+3", 1000.0),
        (float, "1.5", 1.5),
        (float, "1.", 1.0),
        (float, ".5", 0.5),
        (float, "-.5", -0.5),
        (float, "5", 5.0),
        (float, "+5", 5.0),
        (int, "1e3", 1000.0),
        (int, "1.5", 1.5),
        (float | int, "1.5", 1.5),
        (float, ".inf", math.inf),
        (float, "+.Inf", math.inf),
        (float, "-.INF", -math.inf),
        (float | None, ".inf", math.inf),
    ],
)
def test_r4_a_number_is_read_where_the_place_takes_numbers_and_no_text(
    annotation,
    text,
    value,
):
    got = read_at(annotation, text)

    assert got == value
    assert type(got) is float


@pytest.mark.parametrize("text", [".nan", ".NaN", ".NAN"])
def test_r4_nan_is_read_by_its_spellings(text):
    assert math.isnan(read_at(float, text))


def test_r4_minus_zero_keeps_its_sign_at_a_float():
    got = read_at(float, "-0")

    assert got == 0.0
    assert math.copysign(1, got) == -1
    assert read_at(float, "-0.0") == 0.0
    assert math.copysign(1, read_at(float, "-0.0")) == -1


@pytest.mark.parametrize(
    "text",
    ["1e400", "-1e400", "9" * 400, "9" * (DIGITS + 1), "1" + "0" * 309 + ".5"],
)
def test_r4_a_number_that_would_become_infinity_is_refused(text):
    with pytest.raises(ReadError) as refused:
        read_at(float, text)

    assert str(refused.value) == (
        "a number too large for a float is not read; .inf spells infinity"
    )


def test_r4_a_whole_number_at_an_integer_place_does_not_overflow():
    assert read_at(int | float, "9" * 400) == int("9" * 400)


@pytest.mark.parametrize(
    "text",
    ["inf", "-inf", "nan", "-.nan", "+.nan", "1_000", " 5 ", "0b11", "e3"],
)
def test_r4_no_other_spelling_is_a_number(text):
    assert read_at(float, text) == text


@pytest.mark.parametrize(
    ("annotation", "text", "value"),
    [
        (int | str, '"7"', "7"),
        (str | None, '"null"', "null"),
        (bool | str, '"true"', "true"),
        (int | str, '"a\\nb"', "a\nb"),
        (int | str, '""', ""),
        (Decimal, '"1.50"', "1.50"),
    ],
)
def test_r5_a_json_string_is_its_content_where_the_place_takes_text(
    annotation,
    text,
    value,
):
    assert read_at(annotation, text) == value


@pytest.mark.parametrize("text", ['"unclosed', '"a" "b"', '"', '"\\x"'])
def test_r5_text_that_is_no_json_string_stays_as_it_is(text):
    assert read_at(int | str, text) == text


def test_r5_quotes_are_kept_where_the_place_takes_no_text():
    assert read_at(int, '"7"') == '"7"'


def test_r5_a_quoted_json_string_decodes_a_valid_surrogate_pair():
    assert read_at(int | str, '"a\\ud83d\\ude00b"') == "a\U0001f600b"


@pytest.mark.parametrize("annotation", [int | str, str | None])
@pytest.mark.parametrize("text", ['"\\ud83d"', '"a\\udc00b"', '"\ud83d\ude00"'])
def test_r5_a_quoted_json_string_with_a_lone_or_raw_surrogate_is_refused(
    annotation, text
):
    with pytest.raises(ReadError) as refused:
        read_at(annotation, text)

    assert str(refused.value) == "a lone surrogate is no character, and is not read"
    assert text not in str(refused.value)


@pytest.mark.parametrize(
    ("annotation", "text"),
    [(int, " 5 "), (int, "1_000"), (int, "five"), (Decimal, "1.50"), (Decimal, "5")],
)
def test_r6_any_other_text_reaches_pydantic_as_it_is(annotation, text):
    assert read_at(annotation, text) == text


@pytest.mark.parametrize("text", ["1.50", "0.10", "1E+2", "5", "-0"])
def test_a_decimal_keeps_its_digits(text):
    class Price(BaseModel):
        value: Decimal

    node, defs = node_of(Decimal)

    built = Price.model_validate({"value": read(text, node, defs)}).value

    assert str(built) == str(Decimal(text))


# The kinds of a place.
def test_the_kinds_of_a_place_follow_its_schema():
    class Mode(BaseModel):
        level: int = 0

    assert kinds(*node_of(str)) == TEXT
    assert kinds(*node_of(int | None)) == {"integer", "null"}
    assert kinds(*node_of(Any)) == ALL_KINDS
    assert kinds(*node_of(list[int] | int)) == {"integer"}
    assert kinds(*node_of(Mode | None)) == {"null"}


def test_the_kinds_of_a_member_are_those_of_its_type_or_values():
    assert member_kinds({"type": "string", "format": "date"}) == TEXT
    assert member_kinds({"type": ["integer", "null"]}) == {"integer", "null"}
    assert member_kinds({"enum": ["a", 1, 1.5, True, None]}) == ALL_KINDS
    assert member_kinds({"const": 2, "type": "integer"}) == {"integer"}
    assert member_kinds({}) == ALL_KINDS
    assert member_kinds({"description": "anything"}) == ALL_KINDS
    assert member_kinds({MARK: "a callable"}) == frozenset()


@pytest.mark.parametrize(
    "member",
    [
        {"type": "object"},
        {"type": "array", "items": {}},
        {"type": ["string", "array"]},
        {"enum": [[1, 2]]},
        {"const": {"a": 1}},
        {"items": {}},
        {"properties": {}},
        {"allOf": [{"type": "string"}]},
        {"not": {}},
    ],
)
def test_a_member_that_takes_a_structure_has_no_scalar_kinds(member):
    assert member_kinds(member) is None


def test_a_member_pydantic_cannot_describe_adds_no_kind():
    assert read("null", {"anyOf": [{MARK: "a callable"}, {"type": "null"}]}, {}) is None
    assert read("7", {MARK: "a callable"}, {}) == "7"


def test_a_place_reached_through_a_reference_is_read_by_its_target():
    defs = {"Level": {"enum": [1, 2], "type": "integer"}}

    assert read("2", {"$ref": "#/$defs/Level"}, defs) == 2


# Each combination of kinds.
def expected(taken, text):
    """What a text is read as at a place with these kinds, rule by rule."""
    numbers = taken & {"integer", "number"}
    if taken == TEXT:
        found = text
    elif text == "null":
        found = None if "null" in taken else text
    elif text == "true":
        found = True if "boolean" in taken else text
    elif text == "7" and "integer" in taken:
        found = 7
    elif text in {"7", "1.5"} and numbers and "string" not in taken:
        found = float(text)
    elif text == '"7"' and "string" in taken:
        found = "7"
    else:
        found = text
    return found


COMBINATIONS = [
    frozenset(combination)
    for size in range(1, 6)
    for combination in itertools.combinations(sorted(ALL_KINDS), size)
]


def test_every_combination_of_kinds_is_tried():
    assert len(set(COMBINATIONS)) == 2**5 - 1


@pytest.mark.parametrize(
    "taken",
    COMBINATIONS,
    ids=lambda taken: "|".join(sorted(taken)),
)
@pytest.mark.parametrize("text", ["null", "true", "7", "1.5", '"7"', "x"])
def test_each_combination_of_kinds_reads_each_kind_of_text(taken, text):
    node = {"anyOf": [{"type": kind} for kind in sorted(taken)]}

    got = read(text, node, {})

    assert got == expected(taken, text)
    assert type(got) is type(expected(taken, text))


# The catalogue's scalar samples, typed as a user types them.
def scalar_place(node, defs):
    members = branches(node, defs)
    found = [member_kinds(member) for member in members]
    return all(k is not None for k in found) and any(found)


def scalar_samples():
    """Valid samples of one-setting entries at a scalar place, given a scalar."""
    for entry in ALL:
        if entry.build is not None:
            continue
        model = model_for(entry)
        description = describe(model)
        setting = description["settings"]["value"]
        node = description["schema"]["properties"].get("value")
        defs = description["schema"].get("$defs", {})
        whole = setting["settings"] is not None or setting["whole"] is not None
        if not setting["settable"] or whole or not scalar_place(node, defs):
            continue
        for sample in entry.valid:
            given = sample.given
            if given is None or isinstance(given, bool | int | float | str):
                yield entry, model, given, node, defs


def typed(value, node, defs, *, quoted):
    """The text a user types for a value.

    With ``quoted``, a text the place would read as another value is typed as a
    JSON string.
    """
    if value is None:
        return "null"
    if isinstance(value, bool):
        return json.dumps(value)
    if not isinstance(value, str):
        return repr(value)
    taken = kinds(node, defs)
    if quoted and "string" in taken and taken != TEXT:
        try:
            plain = read(value, node, defs) == value
        except ReadError:
            plain = False
        if not plain or (value.startswith('"') and value.endswith('"')):
            return json.dumps(value)
    return value


def differences(*, quoted):
    """How many samples build pydantic's value, and every one that does not."""
    alike, differ = 0, {}
    for entry, model, given, node, defs in scalar_samples():
        want = model.model_validate({"value": given}, strict=False).value
        text = typed(given, node, defs, quoted=quoted)
        try:
            got = model.model_validate({"value": read(text, node, defs)}, strict=False)
        except (ReadError, ValidationError):
            differ[entry.id, text] = "refused"
            continue
        if same(got.value, want):
            alike += 1
        else:
            differ[entry.id, text] = got.value
    return alike, differ


# Every sample that differs is a known limit: a duration, time or address as a
# bare number, ``true`` at a place that takes no boolean, a fraction or a whole
# number at a place that takes text and numbers, a number spelling that would
# become infinity, a hidden null.
DIFFER_EITHER_WAY = {
    ("int", "true"): "refused",
    ("float-non-finite", "1e400"): "refused",
    ("time", "3600"): "refused",
    ("timedelta", "90"): "refused",
    ("timedelta", "1.5"): "refused",
    ("timedelta", "true"): "refused",
    ("ipv4-address", "1"): "refused",
    ("enum-int", "true"): "refused",
    ("literal-mixed", "5.0"): "refused",
    ("timedelta-gt-le", "60"): "refused",
    ("union-int-str", "1.0"): "1.0",
    ("union-int-str", "true"): "true",
    ("union-float-int", "1"): 1,
    ("union-float-int", "true"): "refused",
    ("skip-json-schema", "null"): "refused",
    ("optional/int", "true"): "refused",
    ("union/int", "true"): "refused",
    ("optional/union-int-str", "1.0"): "1.0",
    ("optional/union-int-str", "true"): "true",
    ("union/union-int-str", "1.0"): "1.0",
    ("union/union-int-str", "true"): "true",
}

DIFFER_UNQUOTED = {
    ("union-int-str", "1"): 1,
    ("union-default-smart", "7"): 7,
    ("optional/union-int-str", "1"): 1,
    ("union/union-int-str", "1"): 1,
}


@pytest.fixture
def _in_the_filesystem_root(monkeypatch):
    monkeypatch.chdir(FILESYSTEM_ROOT)


@pytest.mark.usefixtures("_in_the_filesystem_root")
def test_the_catalogue_typed_plainly_builds_pydantics_value_but_for_stated_limits():
    alike, differ = differences(quoted=False)

    assert len(list(scalar_samples())) == 354
    assert alike == 329
    assert differ == {**DIFFER_EITHER_WAY, **DIFFER_UNQUOTED}


@pytest.mark.usefixtures("_in_the_filesystem_root")
def test_the_catalogue_typed_with_quotes_builds_pydantics_value_but_for_limits():
    alike, differ = differences(quoted=True)

    assert alike == 333
    assert differ == DIFFER_EITHER_WAY
