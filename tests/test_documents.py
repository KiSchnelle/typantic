"""A settings file is read into plain values, or refused without a quote of it."""

import json
import math
import sys
from types import SimpleNamespace

import pytest

from typantic import documents
from typantic.documents import DEPTH, Contents, read_file
from typantic.reading import ReadError, core

DIGITS = sys.get_int_max_str_digits()


def held(tmp_path, text, name="c.yaml"):
    path = tmp_path / name
    path.write_text(text, encoding="utf-8", errors="surrogatepass")
    return read_file(str(path))


def refused(tmp_path, text, name="c.yaml"):
    with pytest.raises(ReadError) as refusal:
        held(tmp_path, text, name)
    return str(refusal.value)


# YAML 1.2's core schema.
@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("1e3", 1000.0),
        ("yes", "yes"),
        ("on", "on"),
        ("No", "No"),
        ("2026-01-01", "2026-01-01"),
        ("010", 10),
        ("0x10", 16),
        ("0o17", 15),
        ("-0", 0),
        ("+7", 7),
        (".5", 0.5),
        ("1.", 1.0),
        ("-.Inf", -math.inf),
        ("~", None),
        ("", None),
        ("Null", None),
        ("TRUE", True),
        ("false", False),
        ("1_000", "1_000"),
        ("0b11", "0b11"),
        ("1:30", "1:30"),
        ("-0x10", "-0x10"),
        ("-.nan", "-.nan"),
        ("inf", "inf"),
    ],
)
def test_a_plain_scalar_is_read_by_yaml_12s_core_schema(tmp_path, text, value):
    assert held(tmp_path, f"value: {text}\n") == Contents({"value": value})
    assert core(text) == value


def test_nan_is_read_by_its_spellings(tmp_path):
    found = held(tmp_path, "a: .nan\nb: .NaN\nc: .NAN\n").value

    assert all(math.isnan(number) for number in found.values())


@pytest.mark.parametrize("text", ["'1'", '"true"', '"~"', "|\n  010\n", ">-\n  0x10\n"])
def test_a_quoted_or_block_scalar_is_text(tmp_path, text):
    found = held(tmp_path, f"value: {text}").value["value"]

    assert isinstance(found, str)


def test_lists_and_mappings_are_read_in_block_and_flow_style(tmp_path):
    text = "tags:\n  - a\n  - 2\nsize: [640, 480]\nwindow: {low: 1, high: null}\n"

    assert held(tmp_path, text) == Contents(
        {"tags": ["a", 2], "size": [640, 480], "window": {"low": 1, "high": None}},
    )


@pytest.mark.parametrize(
    ("text", "key"),
    [("1: a", "1"), ("true: a", "true"), ("~: a", "~"), ("1.50: a", "1.50")],
)
def test_a_key_that_is_not_text_is_its_text_as_written(tmp_path, text, key):
    assert held(tmp_path, f"{text}\n") == Contents({key: "a"})


def test_a_top_level_that_is_not_a_mapping_is_read(tmp_path):
    assert held(tmp_path, "- 1\n- 2\n") == Contents([1, 2])
    assert held(tmp_path, "---\n") == Contents(None)


def test_a_byte_order_mark_is_fine(tmp_path):
    path = tmp_path / "c.yaml"
    path.write_bytes(b"\xef\xbb\xbfport: 1\n")
    json_path = tmp_path / "c.json"
    json_path.write_bytes(b'\xef\xbb\xbf{"port": 2}')

    assert read_file(str(path)) == Contents({"port": 1})
    assert read_file(str(json_path)) == Contents({"port": 2})


def test_two_escapes_that_make_a_pair_of_surrogates_are_its_character(tmp_path):
    text = '"\\ud83d\\ude00": "a\\ud83d\\ude00b"\n'

    assert held(tmp_path, text) == Contents({"\U0001f600": "a\U0001f600b"})


@pytest.mark.parametrize(
    ("text", "where"),
    [('a: "\\ud83d"\n', "line 1 column 4"), ('"x\\udc00": 1\n', "line 1 column 1")],
)
def test_a_lone_surrogate_is_refused(tmp_path, text, where):
    assert refused(tmp_path, text) == (
        f"{where}: a lone surrogate is no character, and is not read"
    )


# Rule 10: a file that holds no document.
@pytest.mark.parametrize(
    ("text", "why"),
    [
        ("", "it is empty"),
        (" \n\n\t\n", "it is empty"),
        ("# a note\n  # another\n", "every line in it is a comment"),
    ],
)
def test_a_file_without_a_document_says_why(tmp_path, text, why):
    assert held(tmp_path, text) == Contents(None, why)


# Refused, each with its line and column and without a quote.
@pytest.mark.parametrize(
    ("text", "message"),
    [
        (
            'port: 1\ntoken: "s3cr3t\n',
            "line 3 column 1: found unexpected end of stream",
        ),
        (
            "token: s3cr3t: again\n",
            "line 1 column 14: mapping values are not allowed here",
        ),
        (
            "token: @s3cr3t\n",
            (
                "line 1 column 8: found character (text left out) that cannot "
                "start any token"
            ),
        ),
        (
            "token: [s3cr3t\n",
            "line 2 column 1: expected ',' or ']', but got '<stream end>'",
        ),
        (
            "tags:\n\t- s3cr3t\n",
            "line 2 column 1: found character '\\t' that cannot start any token",
        ),
        (
            'token: "s3cr3t\\q"\n',
            "line 1 column 16: found unknown escape character (text left out)",
        ),
        ("token: !!float s3cr3t\n", "line 1 column 8: a tag (!name) is not read"),
        ("token: !s3cr3t x\n", "line 1 column 8: a tag (!name) is not read"),
        ("token: &s3cr3t x\n", "line 1 column 8: an anchor (&name) is not read"),
        ("token: *s3cr3t\n", "line 1 column 8: an alias (*name) is not read"),
        ("a: 1\nb: 2\na: 3\n", "line 3 column 1: a key is given twice in one mapping"),
        ("1: a\n'1': b\n", "line 2 column 1: a key is given twice in one mapping"),
        (
            "? [s3cr3t]\n: b\n",
            "line 1 column 3: a key that is a list or a mapping is not read",
        ),
        (
            "a: " + "9" * (DIGITS + 1) + "\n",
            f"line 1 column 4: a whole number of more than {DIGITS} digits is not read",
        ),
        (
            "a: 1e400\n",
            (
                "line 1 column 4: a number too large for a float is not read; "
                ".inf spells infinity"
            ),
        ),
        (
            "a: 1\n---\nb: 2\n",
            "line 2 column 1: a second document starts here; a file holds one",
        ),
        (
            "a: x\nb: s3cr\x01t\n",
            "line 2 column 8: a character a YAML file may not hold",
        ),
        (
            "a: " + "[" * DEPTH + "]" * DEPTH + "\n",
            (
                f"line 1 column {DEPTH + 3}: a document nested deeper than {DEPTH} "
                "levels is not read"
            ),
        ),
    ],
)
def test_a_file_that_cannot_be_read_is_refused_without_a_quote(tmp_path, text, message):
    assert refused(tmp_path, text) == message


def test_a_document_as_deep_as_allowed_is_read(tmp_path):
    inner = DEPTH - 1
    found = held(tmp_path, "a: " + "[" * inner + "]" * inner + "\n").value

    assert found["a"] is not None


def test_many_lists_and_mappings_side_by_side_are_not_nested(tmp_path):
    rows = "".join(f"  - {{x: {n}, y: [{n}]}}\n" for n in range(DEPTH + 20))

    found = held(tmp_path, "areas:\n" + rows).value

    assert len(found["areas"]) == DEPTH + 20


def test_a_file_that_is_not_utf_8_is_refused_at_its_first_bad_byte(tmp_path):
    path = tmp_path / "c.yaml"
    path.write_bytes("a: 1\nb: é".encode() + b"\xff")

    with pytest.raises(ReadError) as refusal:
        read_file(str(path))

    assert str(refusal.value) == "line 2 column 5: not UTF-8 text"


@pytest.mark.parametrize(
    ("name", "said"),
    [("missing.yaml", "No such file or directory"), ("", "Is a directory")],
)
def test_a_file_that_cannot_be_opened_is_refused_with_the_systems_reason(
    tmp_path,
    name,
    said,
):
    with pytest.raises(ReadError) as refusal:
        read_file(str(tmp_path / name))

    assert str(refusal.value) == f"the file cannot be read: {said}"


# A file named .json is read by Python's JSON reader.
def test_a_json_file_is_read_as_json(tmp_path):
    text = '{\n\t"a": 1e3,\n\t"b": "\\ud83d\\ude00",\n\t"c": [true, null]\n}'

    assert held(tmp_path, text, "c.json") == Contents(
        {"a": 1000.0, "b": "\U0001f600", "c": [True, None]},
    )
    assert held(tmp_path, text, "C.JSON") == Contents(
        {"a": 1000.0, "b": "\U0001f600", "c": [True, None]},
    )


def test_nan_and_infinity_in_a_json_file_are_their_text(tmp_path):
    text = '{"a": NaN, "b": Infinity, "c": [-Infinity]}'

    assert held(tmp_path, text, "c.json") == Contents(
        {"a": "NaN", "b": "Infinity", "c": ["-Infinity"]},
    )


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ('{"a": 1}\n{"b": 2}', "line 2 column 1: not JSON: Extra data"),
        ('{"a": 1, "a": 2}', "a key is given twice in one object"),
        ('{"a": ["\\ud83d"]}', "a lone surrogate is no character, and is not read"),
        ('{"\\udc00": 1}', "a lone surrogate is no character, and is not read"),
        ('{"a": 1e400}', "a number too large for a float is not read"),
        (
            "[" * (DEPTH + 1) + "]" * (DEPTH + 1),
            f"a document nested deeper than {DEPTH} levels is not read",
        ),
        (
            "[" * 100_000 + "]" * 100_000,
            f"a document nested deeper than {DEPTH} levels is not read",
        ),
    ],
)
def test_a_json_file_that_cannot_be_read_is_refused(tmp_path, text, message):
    assert refused(tmp_path, text, "c.json") == message


def test_a_json_file_the_parser_gives_up_on_is_refused_as_nested_too_deep(
    tmp_path, monkeypatch
):
    # How deep the parser goes before it gives up depends on the interpreter
    # and on the stack it runs on, so here it is made to give up.
    def gives_up(*_arguments, **_keywords):
        raise RecursionError

    parser = SimpleNamespace(loads=gives_up, JSONDecodeError=json.JSONDecodeError)
    monkeypatch.setattr(documents, "json", parser)

    assert refused(tmp_path, "[]", "c.json") == (
        f"a document nested deeper than {DEPTH} levels is not read"
    )


def test_a_json_file_with_a_syntax_error_names_its_line_and_column(tmp_path):
    message = refused(tmp_path, '{"pw":\n "s3cr3t" "x"}', "c.json")

    assert message == "line 2 column 11: not JSON: Expecting ',' delimiter"


def test_an_empty_json_file_holds_no_document(tmp_path):
    assert held(tmp_path, "\n", "c.json") == Contents(None, "it is empty")


def test_document_accepts_a_valid_surrogate_pair():
    assert documents.document('{"\\ud83d\\ude00": "a\\ud83d\\ude00b"}') == {
        "\U0001f600": "a\U0001f600b",
    }


@pytest.mark.parametrize(
    "text",
    [
        '"\\ud83d"',
        '{"a": ["\\ud83d"]}',
        '{"\\udc00": 1}',
        '"\ud83d\ude00"',
    ],
)
def test_document_refuses_a_lone_or_raw_surrogate(text):
    with pytest.raises(ReadError) as refusal:
        documents.document(text)

    assert str(refusal.value) == "a lone surrogate is no character, and is not read"
