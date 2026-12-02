"""A command line's words are read into what was given, every problem collected."""

import io
import json
import math
import sys
from decimal import Decimal
from typing import Annotated, Literal

import pytest
from pydantic import BaseModel, RootModel

from typantic.description import describe
from typantic.documents import DEPTH, document
from typantic.line import NOTHING, Given, Misread, named, read_line
from typantic.markers import Hint
from typantic.options import assign
from typantic.reading import ReadError

DIGITS = sys.get_int_max_str_digits()
DASH_VALUE = "a value that starts with a dash is written"


class Window(BaseModel):
    low: int = 0
    high: int = 1


class Resize(BaseModel):
    source: Annotated[str, Hint(positional=True)] = "."
    files: Annotated[list[str], Hint(positional=True)] = []
    host: Annotated[str, Hint(short="-o")] = "localhost"
    color: str = "red"
    count: int = 0
    ratio: float = 0.5
    either: int | str = 0
    price: Decimal = Decimal(0)
    fast: Annotated[bool, Hint(short="-f")] = False
    tri: bool | None = None
    verbose: Annotated[bool, Hint(short="-v")] = False
    quiet: Annotated[bool, Hint(short="-q")] = False
    tags: list[str] = []
    ids: list[int] | None = None
    size: tuple[int, int] = (1, 1)
    maybe_size: tuple[int, int] | None = None
    one: tuple[int] | None = None
    doc: dict[str, int] = {}
    window: Window | None = None
    mode: Literal["fast", "exact"] = "fast"


def line(*words, model=Resize, stdin=""):
    options = assign(model)
    defs = describe(model)["schema"].get("$defs", {})
    stream = None if stdin is None else io.StringIO(stdin)
    return read_line(options, defs, words, stream)


def given(*words, **keywords):
    found = line(*words, **keywords)
    assert found.problems == []
    return found.mapping


def problems(*words, **keywords):
    return [tuple(problem) for problem in line(*words, **keywords).problems]


# Positionals, the end of the options, empty values.
def test_options_and_positionals_mix_in_any_order():
    assert given("a.png", "--count", "3", "b.png", "c.png") == {
        "source": "a.png",
        "files": ["b.png", "c.png"],
        "count": 3,
    }


def test_after_two_dashes_every_word_is_positional():
    assert given("--", "-a.png", "--count", "-h", "--") == {
        "source": "-a.png",
        "files": ["--count", "-h", "--"],
    }


def test_an_empty_value_is_the_empty_text():
    assert given("--host", "", "--color=") == {"host": "", "color": ""}


def test_positional_values_beyond_what_the_command_takes_are_refused():
    class Copy(BaseModel):
        source: Annotated[str, Hint(positional=True)] = "."

    class Plain(BaseModel):
        size: int = 0

    assert problems("a", "b", "c", model=Copy) == [
        ("arguments", "2 more than the command takes (it takes SOURCE)"),
    ]
    assert problems("s3cret", model=Plain) == [
        ("arguments", "1 more than the command takes (it takes none)"),
    ]


# Long options.
def test_everything_after_the_first_equals_sign_is_the_value():
    assert given("--host=a=b") == {"host": "a=b"}


# Short options.
def test_a_short_flag_takes_its_value_from_the_next_word():
    assert given("-o", "out", "-f") == {"host": "out", "fast": True}


def test_short_flags_are_not_combined():
    assert problems("-vq") == [
        ("-vq", "not an option (short flags are not combined; write -v -q)"),
    ]


@pytest.mark.parametrize("word", ["-oout", "-o=out", "-o5"])
def test_a_short_flag_does_not_take_a_value_in_its_own_word(word):
    assert problems(word) == [
        ("-o", "a short flag takes its value from the next word"),
    ]


def test_an_unknown_short_flag_is_refused():
    assert problems("-x", "-X=yes") == [("-x", "no such option")]


@pytest.mark.parametrize("word", ["-f=yes", "-f=", "-f5"])
def test_a_switchs_short_flag_takes_no_value_in_its_own_word(word):
    assert problems(word) == [("-f", "takes no value")]


@pytest.mark.parametrize(
    ("words", "named", "advice"),
    [
        (["-count", "3"], "-count", "; did you mean --count?"),
        (["-host=example.org"], "-host", "; did you mean --host?"),
        (["-zzz", "a.png"], "-zzz", " (a long option starts with --)"),
    ],
)
def test_a_one_dash_word_of_several_letters_is_told_its_long_flag(words, named, advice):
    found = line(*words)

    assert [tuple(p) for p in found.problems] == [(named, f"not an option{advice}")]
    assert found.mapping == {}


# Words that start with a dash.
def test_a_dash_and_a_digit_or_a_dot_starts_a_value():
    assert given("--count", "-5", "--ratio", "-.5", "-") == {
        "count": -5,
        "ratio": -0.5,
        "source": "-",
    }


@pytest.mark.parametrize(
    ("word", "named"),
    [
        ("--5", "--5"),
        ("---x", "---x"),
        ("-/x", "-/x"),
        ("-é", "-é"),
        ("--=x", "--"),
        ("---x=s3cret", "---x"),
        ("-/=s3cret", "-/"),
    ],
)
def test_a_word_of_no_known_shape_is_refused_by_what_precedes_its_value(word, named):
    assert problems(word) == [
        (named, f"not an option ({DASH_VALUE} --name=VALUE)"),
    ]


@pytest.mark.parametrize(
    ("words", "named", "said"),
    [
        (["\u2013count", "3", "a.png"], "\u2013count", "the en dash U+2013"),
        (["\u2014count=3"], "\u2014count", "the em dash U+2014"),
        (["\u2212\u2212fast"], "\u2212\u2212fast", "the minus sign U+2212"),
        (["\u2010"], "\u2010", "the hyphen U+2010"),
        (["\uff0d5"], "\uff0d5", "the fullwidth hyphen-minus U+FF0D"),
    ],
)
def test_a_word_that_starts_with_a_look_alike_dash_is_refused(words, named, said):
    found = line(*words)

    assert [tuple(p) for p in found.problems] == [
        (named, f"not an option (it starts with {said}; an option starts with --)"),
    ]
    assert "count" not in found.mapping


def test_a_look_alike_dash_is_kept_where_a_value_is_written_after_equals():
    assert given("--color=\u2013x", "--", "\u2013y") == {
        "color": "\u2013x",
        "source": "\u2013y",
    }
    assert problems("--color", "\u2013x")[0] == (
        "--color",
        f"needs a value ({DASH_VALUE} --color=VALUE)",
    )


# An option that takes a value.
def test_a_value_that_starts_like_an_option_is_refused():
    assert problems("--host", "-x") == [
        ("--host", f"needs a value ({DASH_VALUE} --host=VALUE)"),
        ("-x", "no such option"),
    ]
    assert given("--host=-x") == {"host": "-x"}


def test_the_next_option_is_never_taken_as_a_value():
    found = line("--host", "--count", "3")

    assert found.problems == [
        Misread("--host", f"needs a value ({DASH_VALUE} --host=VALUE)"),
    ]
    assert found.mapping == {"count": 3}


def test_a_value_missing_at_the_end_is_refused():
    assert problems("-o") == [("-o", "needs a value")]


def test_a_short_flags_remedy_names_its_long_flag():
    assert problems("-o", "--") == [
        ("-o", f"needs a value ({DASH_VALUE} --host=VALUE)"),
    ]


# Names match exactly.
def test_an_unknown_option_is_refused_with_the_nearest_name():
    assert problems("--colour", "red", "--zzz") == [
        ("--colour", "no such option; did you mean --color?"),
        ("--zzz", "no such option"),
    ]


SECRET = "-Zx81kQvR2mT0aLs"
"""A token that starts with a dash, as one in 64 base64url tokens does."""


@pytest.mark.parametrize("flag", ["--tokne", "-t", "-tokne", "--bogus"])
@pytest.mark.parametrize("word", [SECRET, "s3cret", f"{SECRET}=="])
def test_the_word_after_an_unknown_option_is_passed_over_unnamed(flag, word):
    found = line(flag, word, "--count", "3")

    assert [where for where, _ in found.problems] == [flag]
    assert word.partition("=")[0] not in str(found.problems)
    assert found.mapping == {"count": 3}


def test_after_an_unknown_option_the_end_of_options_and_a_flag_are_read():
    assert line("--bogus", "--", "-a").mapping == {"source": "-a"}
    assert line("--bogus", "--count=3").mapping == {"count": 3}
    assert line("-x", "-o", "h").mapping == {"host": "h"}
    assert line("-xy", "--config", "c.yaml").config == "c.yaml"


def test_no_option_is_abbreviated():
    assert problems("--cou", "3")[0] == (
        "--cou",
        "no such option; did you mean --count?",
    )


def test_a_nested_models_prefix_is_no_option():
    assert problems("--window", "3")[0] == (
        "--window",
        "no such option; did you mean --window-low?",
    )


# The last use counts.
def test_an_option_given_twice_takes_the_last():
    assert given("--count", "1", "--count", "2") == {"count": 2}
    assert given("--fast", "--no-fast") == {"fast": False}
    assert given("-o", "a", "--host", "b") == {"host": "b"}
    assert given("--size", "1", "2", "--size", "3", "4") == {"size": [3, 4]}
    assert given("--doc", '{"a": 1}', "--doc", '{"b": 2}') == {"doc": {"b": 2}}


# Help.
@pytest.mark.parametrize(
    "words",
    [
        ["-h"],
        ["--help"],
        ["--help=x"],
        ["--nope", "-5x", "--count", "--help", "--"],
        ["--host", "-h"],
    ],
)
def test_help_anywhere_before_two_dashes_is_asked_for_whatever_else(words):
    found = line(*words)

    assert found.help
    assert found.problems == []
    assert found.mapping == {}


# Boolean pairs.
def test_a_boolean_pair_sets_true_and_false():
    assert given("--fast") == {"fast": True}
    assert given("-f") == {"fast": True}
    assert given("--no-fast") == {"fast": False}


def test_a_booleans_text_after_equals_is_read_by_rule_t():
    assert given("--fast=false", "--tri=null", "--verbose=yes") == {
        "fast": False,
        "tri": None,
        "verbose": "yes",
    }


def test_the_negative_flag_takes_no_value():
    assert problems("--no-fast=1") == [("--no-fast", "takes no value")]


@pytest.mark.parametrize(
    ("words", "flag", "said"),
    [
        (["--fast", "false"], "--fast", "--fast=false or --no-fast"),
        (["--fast", "FALSE", "a.png"], "--fast", "--fast=false or --no-fast"),
        (["-f", "True"], "-f", "--fast=true or --fast"),
        (["--no-fast", "true"], "--no-fast", "--fast=false or --no-fast"),
        (["--no-fast", "false"], "--no-fast", "--fast=true or --fast"),
        (["--tri", "null"], "--tri", "--tri=null"),
    ],
)
def test_a_switch_refuses_a_word_that_reads_as_its_value(words, flag, said):
    found = line(*words)

    assert [tuple(p) for p in found.problems] == [
        (flag, f"takes no value as the next word; write {said}"),
    ]
    assert found.mapping == ({"source": "a.png"} if "a.png" in words else {})


def test_a_switch_leaves_any_other_word_to_the_positionals():
    assert given("--fast", "yes", "--tri", "null.png") == {
        "fast": True,
        "tri": True,
        "source": "yes",
        "files": ["null.png"],
    }
    assert given("--fast", "--", "false") == {"fast": True, "source": "false"}
    assert given("false", "--fast") == {"fast": True, "source": "false"}
    assert given("--verbose", "null") == {"verbose": True, "source": "null"}


# One value, read into what its place takes.
def test_one_value_is_read_by_rule_t():
    assert given(
        "--color",
        "007",
        "--count",
        "0x1F",
        "--either",
        '"7"',
        "--price",
        "1.50",
        "--mode",
        "exact",
    ) == {"color": "007", "count": 31, "either": "7", "price": "1.50", "mode": "exact"}


def test_a_text_rule_t_refuses_is_a_problem_of_its_option():
    found = line("--count", "9" * (DIGITS + 1), "--ratio", "1e400")

    assert found.problems == [
        Misread("--count", f"a whole number of more than {DIGITS} digits is not read"),
        Misread(
            "--ratio",
            "a number too large for a float is not read; .inf spells infinity",
        ),
    ]
    assert found.mapping == {}


# Repeated options.
def test_a_repeated_option_collects_its_items_in_order():
    assert given("--tags", "a", "--tags=b", "--ids", "1", "--ids", "0x2") == {
        "tags": ["a", "b"],
        "ids": [1, 2],
    }


def test_the_empty_list_and_null_stand_alone():
    assert given("--tags", "[]", "--ids", "NULL") == {"tags": [], "ids": None}


def test_null_is_an_item_where_the_setting_takes_no_null():
    assert given("--tags", "null") == {"tags": ["null"]}


def test_braces_alone_are_an_item():
    assert given("--tags", "{}") == {"tags": ["{}"]}


@pytest.mark.parametrize(
    "words",
    [
        ["--tags", "[]", "--tags", "a"],
        ["--ids", "1", "--ids", "null"],
        ["--ids", "null", "--ids", "1"],
        ["--ids", "null", "--ids", "null"],
    ],
)
def test_the_empty_list_or_null_beside_items_is_refused(words):
    assert problems(*words) == [
        (words[0], "[] and null stand alone; they are not given beside items"),
    ]


class OptionalItems(BaseModel):
    nums: list[int | None] | None = None
    words: list[str] | None = None
    maybe_words: list[str | None] | None = None


@pytest.mark.parametrize(
    ("words", "expected"),
    [
        (["--nums", "null"], {"nums": None}),
        (["--nums", "[]"], {"nums": []}),
        (["--nums", "1", "--nums", "null"], {"nums": [1, None]}),
        (["--nums", "null", "--nums", "1"], {"nums": [None, 1]}),
        (["--nums", "null", "--nums", "null"], {"nums": [None, None]}),
        (["--words", "null"], {"words": None}),
        (["--words", "a", "--words", "null"], {"words": ["a", "null"]}),
        (["--words", "null", "--words", "a"], {"words": ["null", "a"]}),
        (["--words", "null", "--words", "null"], {"words": ["null", "null"]}),
        (["--maybe-words", "a", "--maybe-words", "null"], {"maybe_words": ["a", None]}),
        (
            ["--maybe-words", "a", "--maybe-words", '"null"'],
            {"maybe_words": ["a", "null"]},
        ),
    ],
)
def test_null_beside_items_is_an_item_when_elements_take_null_or_text(words, expected):
    assert given(*words, model=OptionalItems) == expected


@pytest.mark.parametrize(
    "words",
    [
        ["--nums", "[]", "--nums", "null"],
        ["--words", "[]", "--words", "a"],
    ],
)
def test_empty_list_still_stands_alone_when_elements_take_null_or_text(words):
    assert problems(*words, model=OptionalItems) == [
        (words[0], "[] and null stand alone; they are not given beside items"),
    ]


# Fixed tuples.
def test_a_fixed_tuple_takes_its_values_after_one_flag():
    assert given("--size", "640", "-480", "--one", "3") == {
        "size": [640, -480],
        "one": [3],
    }


def test_a_tuple_of_one_slot_takes_its_value_after_equals():
    assert given("--one=4") == {"one": [4]}


def test_null_after_equals_is_none_where_the_tuple_takes_null():
    assert given("--maybe-size=null", "--one=Null") == {
        "maybe_size": None,
        "one": None,
    }


def test_null_as_a_word_is_a_slots_value():
    assert given("--maybe-size", "null", "2") == {"maybe_size": ["null", 2]}


class Order(BaseModel):
    price: tuple[Decimal, float] = (Decimal(0), 0.0)
    code: tuple[str, int] = ("", 0)
    label: tuple[str] = ("",)


def test_each_value_of_a_tuple_is_read_at_its_own_slot():
    assert given("--price", "1.50", "2.5", "--code", "007", "5", model=Order) == {
        "price": ["1.50", 2.5],
        "code": ["007", 5],
    }


def test_null_after_equals_is_text_where_the_tuple_takes_no_null():
    assert given("--label=null", model=Order) == {"label": ["null"]}


def test_a_tuple_given_too_few_values_is_refused():
    assert problems("--size", "1") == [("--size", "needs 2 values")]
    assert problems("--size", "1", "-x") == [
        ("--size", "needs 2 values"),
        ("-x", "no such option"),
    ]
    assert problems("--one", "--fast") == [
        ("--one", f"needs a value ({DASH_VALUE} --one=VALUE)"),
    ]


def test_a_tuple_of_several_slots_takes_no_value_after_equals():
    assert problems("--size=1") == [
        ("--size", "takes 2 values, as the words after it"),
    ]


# One JSON value.
def test_a_json_option_takes_one_document():
    assert given("--doc", '{"a": 1, "b": [2]}') == {"doc": {"a": 1, "b": [2]}}


def test_a_json_option_reads_a_file_or_standard_input(tmp_path):
    path = tmp_path / "doc.json"
    path.write_text('{"b": 2}', encoding="utf-8")

    assert given("--doc", f"@{path}") == {"doc": {"b": 2}}
    assert given("--doc", "@-", stdin='{"c": 3}') == {"doc": {"c": 3}}


def test_a_json_options_file_is_read_as_a_settings_file_is(tmp_path):
    path = tmp_path / "doc.yaml"
    path.write_text("b: 0x10\nc: 1e3\n", encoding="utf-8")

    assert given("--doc", f"@{path}") == {"doc": {"b": 16, "c": 1000.0}}


@pytest.mark.parametrize(
    ("text", "said"),
    [("", "it is empty"), ("# none yet\n", "every line in it is a comment")],
)
def test_a_json_options_file_that_holds_no_value_is_a_problem(tmp_path, text, said):
    path = tmp_path / "doc.yaml"
    path.write_text(text, encoding="utf-8")

    assert problems("--doc", f"@{path}") == [
        ("--doc", f"the file holds no value; {said}"),
    ]


def test_standard_input_is_read_once():
    class Two(BaseModel):
        first: dict[str, int] = {}
        second: dict[str, int] = {}

    found = line("--first", "@-", "--second", "@-", model=Two, stdin="{}")

    assert found.problems == [
        Misread("--second", "standard input is read once, and --first reads it"),
    ]
    assert found.mapping == {"first": {}}


def test_a_closed_standard_input_is_a_problem():
    assert problems("--doc", "@-", stdin=None) == [
        ("--doc", "standard input is closed"),
    ]


def test_a_closed_standard_input_is_said_to_each_option_that_reads_it():
    class Two(BaseModel):
        first: dict[str, int] = {}
        second: dict[str, int] = {}

    found = line("--first", "@-", "--second", "@-", model=Two, stdin=None)

    assert found.problems == [
        Misread("--first", "standard input is closed"),
        Misread("--second", "standard input is closed"),
    ]


def test_an_at_sign_alone_names_no_file():
    assert problems("--doc", "@") == [
        ("--doc", "no file is named after @ (@PATH reads a file, @- standard input)"),
    ]


class Unreadable(io.StringIO):
    def read(self, size=-1):
        raise OSError(5, "Input/output error")


def test_standard_input_that_cannot_be_read_is_a_problem():
    found = read_line(assign(Resize), {}, ["--doc", "@-"], Unreadable())

    assert found.problems == [
        Misread("--doc", "standard input cannot be read as text"),
    ]


def test_a_file_that_cannot_be_read_is_a_problem_naming_no_path(tmp_path):
    binary = tmp_path / "s3cret.json"
    binary.write_bytes(b"\xff\xfe")

    assert problems("--doc", f"@{tmp_path / 's3cret'}") == [
        ("--doc", "the file cannot be read: No such file or directory"),
    ]
    assert problems("--doc", f"@{binary}") == [
        ("--doc", "line 1 column 1: not UTF-8 text"),
    ]


def test_a_document_that_is_no_json_is_refused_without_a_quote():
    found = problems("--doc", '{"pw": "hunter2" "x"}')

    assert found == [
        ("--doc", "not JSON: Expecting ',' delimiter at line 1 column 18"),
    ]


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("NaN", "NaN and Infinity are not JSON"),
        ('{"a": -Infinity}', "NaN and Infinity are not JSON"),
        ("[1e400]", "a number too large for a float is not read"),
        (
            "9" * (DIGITS + 1),
            f"a whole number of more than {DIGITS} digits is not read",
        ),
        ('{"a": 1, "a": 2}', "a key is given twice in one object"),
        (
            "[" * 100_000 + "]" * 100_000,
            "a document nested deeper than 100 levels is not read",
        ),
        (
            "[" * (DEPTH + 1) + "]" * (DEPTH + 1),
            "a document nested deeper than 100 levels is not read",
        ),
    ],
)
def test_a_document_json_cannot_hold_or_too_deep_is_refused(text, message):
    with pytest.raises(ReadError) as refused:
        document(text)

    assert str(refused.value) == message


def test_a_document_as_deep_as_allowed_is_read():
    deepest = "[" * DEPTH + "]" * DEPTH
    mixed = '{"a": [{"b": 1.5}, 7, "x", true, null]}'

    assert document(deepest) == json.loads(deepest)
    assert document(mixed) == json.loads(mixed)
    assert math.isclose(document("2.5"), 2.5)


# Positionals.
def test_positionals_fill_in_order_and_the_last_list_takes_the_rest():
    found = line("a", "b", "c")

    assert found.mapping == {"source": "a", "files": ["b", "c"]}
    assert found.origins == {
        ("source",): "argument SOURCE",
        ("files",): "argument FILES",
    }


# Nested models and root models.
def test_a_nested_models_flags_give_its_inner_keys():
    assert given("--window-high", "3", "--window-low", "2") == {
        "window": {"high": 3, "low": 2},
    }


def test_a_root_models_value_is_the_value_itself():
    assert line("--value", "3", model=RootModel[int]).mapping == 3
    assert line(model=RootModel[int]).mapping is NOTHING
    assert line("--value", "a", model=RootModel[list[str]]).mapping == ["a"]


# The config file and the template, each named once.
@pytest.mark.parametrize("words", [["--config", "c.yaml"], ["--config=c.yaml"]])
def test_the_config_file_is_named_by_its_flag(words):
    found = line(*words, "--count", "2")

    assert (found.config, found.problems) == ("c.yaml", [])
    assert found.mapping == {"count": 2}


@pytest.mark.parametrize(
    ("words", "said"),
    [
        (["--config"], "needs a value"),
        (["--config", "-c.yaml"], f"needs a value ({DASH_VALUE} --config=VALUE)"),
        (["--config="], "names no file"),
        (
            ["--config", "a.yaml", "--config=b.yaml"],
            "is given twice; it names one file",
        ),
    ],
)
def test_the_config_file_is_named_once_by_a_path(words, said):
    assert problems(*words)[0] == ("--config", said)


def test_the_template_is_named_by_its_flag_once():
    assert line("--generate-config=t.yaml").template == "t.yaml"
    assert line("--generate-config", "-").template == "-"
    assert problems("--generate-config", "a", "--generate-config", "b") == [
        ("--generate-config", "is given twice; it names one file"),
    ]


# What a line gives.
def test_each_value_has_its_origin_and_a_failed_one_none():
    found = line("--count", "1", "-o", "x", "--doc", "{", "--window-low", "2")

    assert found.origins == {
        ("host",): "--host",
        ("count",): "--count",
        ("window", "low"): "--window-low",
    }
    assert found.warnings == []
    assert not found.help


@pytest.mark.parametrize(
    ("words", "path"),
    [
        (["--count"], ("count",)),
        (["--size", "1"], ("size",)),
        (["--size=1"], ("size",)),
        (["-o=x"], ("host",)),
        (["-f=yes"], ("fast",)),
        (["--no-fast=1"], ("fast",)),
        (["--fast", "false"], ("fast",)),
        (["--window-low"], ("window", "low")),
    ],
)
def test_an_option_whose_use_is_refused_gives_no_value(words, path):
    found = line(*words)

    assert len(found.problems) == 1
    assert path not in found.values


def test_an_empty_line_gives_nothing():
    assert line() == Given(root=False)


def test_an_option_is_named_by_its_flag_its_models_flags_or_its_argument():
    class Copy(BaseModel):
        files: Annotated[list[str], Hint(positional=True)] = []
        window: Window | None = None
        hook: Annotated[object, Hint(flag="--hook")] = None

    options = {option.name: option for option in assign(Copy)}

    assert named(options["files"]) == "argument FILES"
    assert named(options["window"]) == "--window-*"
    assert named(options["window.low"]) == "--window-low"
    assert named(options["hook"]) == "--hook"
    assert named(options["hook"]._replace(flag=None)) == "hook"
