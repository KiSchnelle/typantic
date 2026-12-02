"""The markers check their arguments when they are made, and stay as made."""

import dataclasses
import enum
import json
import re
import subprocess
import sys
import typing
from pathlib import Path
from typing import Annotated, Literal

import pytest
from pydantic import BaseModel

from typantic.markers import GROUP, AppliesWhen, Hint, Output, group


class Mode(enum.Enum):
    FAST = "fast"
    EXACT = "exact"


class Arity(enum.Enum):
    BOTH = (1, 2)


class Export(BaseModel):
    format: Literal["csv", "parquet"] = "csv"
    level: Annotated[int, AppliesWhen(format="parquet")] = 5
    folder: Annotated[Path, Output()] = Path("out")


def test_a_condition_names_a_setting_and_its_value():
    assert AppliesWhen(format="parquet").alternatives == ((("format", ("parquet",)),),)


def test_a_condition_names_one_of_several_values():
    marker = AppliesWhen(mode=("fast", "exact"))

    assert marker.alternatives == ((("mode", ("fast", "exact")),),)


def test_several_conditions_keep_their_order():
    marker = AppliesWhen(format="parquet", compressed=True, level=None)

    assert marker.alternatives == (
        (
            ("format", ("parquet",)),
            ("compressed", (True,)),
            ("level", (None,)),
        ),
    )


def test_an_enum_member_stands_for_its_value():
    marker = AppliesWhen(mode=Mode.FAST, again=(Mode.EXACT, 3, 1.5))

    assert marker.alternatives == ((("mode", ("fast",)), ("again", ("exact", 3, 1.5))),)


def test_a_marker_without_a_condition_is_refused():
    with pytest.raises(TypeError, match="needs a condition"):
        AppliesWhen()


def test_a_condition_without_a_value_is_refused():
    with pytest.raises(ValueError, match=r"AppliesWhen\(mode=\(\)\) names no value"):
        AppliesWhen(mode=())


@pytest.mark.parametrize("value", [["fast"], {"a": 1}, b"x", Arity.BOTH, Mode])
def test_a_value_a_config_file_cannot_write_is_refused(value):
    with pytest.raises(TypeError, match=r"AppliesWhen\(mode=\.\.\.\) takes text"):
        AppliesWhen(mode=value)


def test_a_value_inside_several_is_checked_too():
    with pytest.raises(TypeError, match="not \\['x'\\]"):
        AppliesWhen(mode=("fast", ["x"]))


def test_the_markers_are_frozen():
    marker = AppliesWhen(format="parquet")

    with pytest.raises(dataclasses.FrozenInstanceError):
        marker.alternatives = ()  # type: ignore[misc]
    with pytest.raises(dataclasses.FrozenInstanceError):
        (marker | marker).alternatives = ()  # type: ignore[misc]
    with pytest.raises(dataclasses.FrozenInstanceError):
        Output().folder = True  # type: ignore[attr-defined]


def test_equal_markers_are_equal_and_hash_alike():
    assert AppliesWhen(mode=Mode.FAST) == AppliesWhen(mode="fast")
    assert hash(AppliesWhen(mode="fast")) == hash(AppliesWhen(mode="fast"))
    assert AppliesWhen(mode="fast") != AppliesWhen(mode="exact")
    assert Output() == Output()


def test_a_marker_naming_true_is_not_equal_to_one_naming_one():
    assert AppliesWhen(switch=True) != AppliesWhen(switch=1)
    assert AppliesWhen(switch=(0, False)) != AppliesWhen(switch=(0, 0))


def test_two_models_keep_markers_that_differ_only_in_true_and_one():
    class NumberSwitch(BaseModel):
        switch: Literal[0, 1] = 0
        extra: Annotated[int, AppliesWhen(switch=1)] = 0

    class BoolSwitch(BaseModel):
        switch: bool = False
        extra: Annotated[int, AppliesWhen(switch=True)] = 0

    [number] = NumberSwitch.model_fields["extra"].metadata
    [boolean] = BoolSwitch.model_fields["extra"].metadata
    assert number.alternatives[0][0][1][0] is not True
    assert boolean.alternatives[0][0][1][0] is True


def test_a_marker_is_spelled_as_an_author_writes_it():
    assert repr(AppliesWhen(format="parquet", mode=("fast", "exact"))) == (
        "AppliesWhen(format='parquet', mode=('fast', 'exact'))"
    )
    assert repr(Output()) == "Output()"


# Alternatives.
def test_markers_joined_by_or_are_one_marker_with_each_alternative():
    two = AppliesWhen(format="parquet") | AppliesWhen(compressed=True, level=None)
    three = two | AppliesWhen(mode=("fast", "exact"))

    assert two.alternatives == (
        (("format", ("parquet",)),),
        (("compressed", (True,)), ("level", (None,))),
    )
    assert three.alternatives == (*two.alternatives, (("mode", ("fast", "exact")),))
    assert three == AppliesWhen(format="parquet") | (
        AppliesWhen(compressed=True, level=None) | AppliesWhen(mode=("fast", "exact"))
    )


@pytest.mark.parametrize("other", [3, None, "format", Output(), Hint(), int])
def test_a_marker_joins_no_other_object(other):
    with pytest.raises(TypeError, match="unsupported operand"):
        AppliesWhen(format="parquet") | other
    with pytest.raises(TypeError, match="unsupported operand"):
        other | AppliesWhen(format="parquet")


def test_joined_markers_are_equal_and_hash_alike_in_the_same_order():
    joined = AppliesWhen(format="parquet") | AppliesWhen(mode=Mode.FAST)
    again = AppliesWhen(format="parquet") | AppliesWhen(mode="fast")

    assert joined == again
    assert hash(joined) == hash(again)
    assert joined != AppliesWhen(mode="fast") | AppliesWhen(format="parquet")
    assert joined != AppliesWhen(format="parquet")
    assert joined != AppliesWhen(format="parquet", mode="fast")


def test_true_and_one_differ_in_any_alternative():
    one = AppliesWhen(format="parquet") | AppliesWhen(switch=1)
    true = AppliesWhen(format="parquet") | AppliesWhen(switch=True)

    assert one != true
    assert Annotated[int, one] != Annotated[int, true]
    assert typing.get_args(Annotated[int, true])[1].alternatives[1][0][1][0] is True
    assert typing.get_args(Annotated[int, one])[1].alternatives[1][0][1][0] is not True


def test_joined_markers_are_spelled_as_an_author_writes_them():
    joined = (
        AppliesWhen(format="parquet")
        | AppliesWhen(mode=("fast", "exact"), level=None)
        | AppliesWhen(switch=True)
    )

    assert repr(joined) == (
        "AppliesWhen(format='parquet') | AppliesWhen(mode=('fast', 'exact'), "
        "level=None) | AppliesWhen(switch=True)"
    )


def test_any_makes_each_condition_an_alternative_of_its_own():
    assert AppliesWhen.any(format="parquet") == AppliesWhen(format="parquet")
    assert AppliesWhen.any(format="parquet", switch=True) == (
        AppliesWhen(format="parquet") | AppliesWhen(switch=True)
    )
    three = AppliesWhen.any(format="parquet", mode=(Mode.FAST, "exact"), level=None)
    assert three.alternatives == (
        (("format", ("parquet",)),),
        (("mode", ("fast", "exact")),),
        (("level", (None,)),),
    )
    assert three == (
        AppliesWhen(format="parquet")
        | AppliesWhen(mode=("fast", "exact"))
        | AppliesWhen(level=None)
    )
    assert hash(three) == hash(
        AppliesWhen(format="parquet")
        | AppliesWhen(mode=("fast", "exact"))
        | AppliesWhen(level=None)
    )
    assert repr(three) == (
        "AppliesWhen(format='parquet') | AppliesWhen(mode=('fast', 'exact')) | "
        "AppliesWhen(level=None)"
    )


def test_any_joins_another_marker():
    joined = AppliesWhen.any(format="parquet", switch=True) | AppliesWhen(level=3)

    assert joined == (
        AppliesWhen(format="parquet") | AppliesWhen(switch=True) | AppliesWhen(level=3)
    )
    assert AppliesWhen(level=3) | AppliesWhen.any(switch=1) != (
        AppliesWhen(level=3) | AppliesWhen.any(switch=True)
    )


def test_any_refuses_what_the_plain_form_refuses():
    with pytest.raises(TypeError, match=r"AppliesWhen\.any needs a condition"):
        AppliesWhen.any()
    with pytest.raises(ValueError, match=r"AppliesWhen\(mode=\(\)\) names no value"):
        AppliesWhen.any(format="csv", mode=())
    with pytest.raises(TypeError, match=r"AppliesWhen\(mode=\.\.\.\) takes text"):
        AppliesWhen.any(mode=["fast"])  # type: ignore[arg-type]


def test_pydantic_keeps_the_markers_beside_the_type():
    fields = Export.model_fields

    assert AppliesWhen(format="parquet") in fields["level"].metadata
    assert Output() in fields["folder"].metadata
    assert Export(format="parquet", level=3).level == 3


# Hint.
def test_a_hint_keeps_its_arguments():
    hint = Hint(short="-o", flag="--out", envvar="EXPORT_OUT", group="Output")

    assert (hint.positional, hint.short, hint.flag, hint.envvar, hint.group) == (
        False,
        "-o",
        "--out",
        "EXPORT_OUT",
        "Output",
    )
    assert Hint() == Hint(positional=False)


def test_a_positional_hint_takes_a_variable_and_a_group():
    hint = Hint(positional=True, envvar="FILES", group="Input")

    assert hint.positional
    assert hint.envvar == "FILES"


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        ({"short": "-oo"}, "Hint(short='-oo') takes a dash and one letter"),
        ({"short": "o"}, "Hint(short='o') takes a dash and one letter"),
        ({"short": "-5"}, "Hint(short='-5') takes a dash and one letter"),
        ({"short": "-é"}, "Hint(short='-é') takes a dash and one letter"),
        ({"short": 5}, "Hint(short=5) takes a dash and one letter"),
        ({"flag": "-out"}, "Hint(flag='-out') takes '--' and lowercase words"),
        ({"flag": "--Out"}, "Hint(flag='--Out') takes '--' and lowercase words"),
        ({"flag": "--out-"}, "Hint(flag='--out-') takes '--' and lowercase words"),
        ({"flag": "--a--b"}, "Hint(flag='--a--b') takes '--' and lowercase words"),
        ({"flag": "--2x"}, "Hint(flag='--2x') takes '--' and lowercase words"),
        ({"envvar": "2X"}, "Hint(envvar='2X') takes a variable name"),
        ({"envvar": "A-B"}, "Hint(envvar='A-B') takes a variable name"),
        ({"envvar": ""}, "Hint(envvar='') takes a variable name"),
        ({"group": ""}, "Hint(group='') takes a title"),
        ({"group": "  "}, "Hint(group='  ') takes a title"),
        ({"group": 3}, "Hint(group=3) takes a title"),
        ({"positional": True, "flag": "--out"}, "takes no flag and no short flag"),
        ({"positional": True, "short": "-o"}, "takes no flag and no short flag"),
    ],
)
def test_a_hint_refuses_a_malformed_argument(arguments, message):
    with pytest.raises(ValueError, match=re.escape(message)):
        Hint(**arguments)


def test_a_hint_refuses_positional_that_is_not_a_boolean():
    with pytest.raises(TypeError, match=r"Hint\(positional=1\) takes True or False"):
        Hint(positional=1)


def test_a_hint_takes_keywords_only():
    with pytest.raises(TypeError):
        Hint(True)  # type: ignore[misc]  # noqa: FBT003


def test_a_hint_is_spelled_as_an_author_writes_it():
    assert repr(Hint()) == "Hint()"
    assert repr(Hint(positional=True, group="Input")) == (
        "Hint(positional=True, group='Input')"
    )
    assert repr(Hint(short="-o", flag="--out")) == "Hint(short='-o', flag='--out')"


def test_a_hint_is_frozen_and_hashes_as_it_equals():
    with pytest.raises(dataclasses.FrozenInstanceError):
        Hint().short = "-o"  # type: ignore[misc]
    assert Hint(short="-o") == Hint(short="-o")
    assert hash(Hint(short="-o")) == hash(Hint(short="-o"))
    assert Hint(short="-o") != Hint(short="-p")


# group.
def test_group_names_the_group_of_the_class_it_is_put_on():
    @group("Output")
    class Written(BaseModel):
        folder: Path = Path("out")

    class Below(Written):
        pass

    assert vars(Written)[GROUP] == "Output"
    assert GROUP not in vars(Below)


@pytest.mark.parametrize("title", ["", " ", 3, None])
def test_group_refuses_a_title_that_is_empty_or_not_text(title):
    with pytest.raises(ValueError, match="takes a title"):
        group(title)


def test_the_markers_import_nothing_but_the_standard_library():
    code = (
        "import json, sys\n"
        "before = set(sys.modules)\n"
        "import typantic.markers\n"
        "names = {name.partition('.')[0] for name in set(sys.modules) - before}\n"
        "print(json.dumps(sorted(names - sys.stdlib_module_names)))\n"
    )
    found = subprocess.run(  # noqa: S603 - the interpreter running these tests
        [sys.executable, "-I", "-c", code],
        capture_output=True,
        check=True,
        text=True,
    ).stdout

    assert json.loads(found) == ["typantic"]


class NonFinite(enum.Enum):
    INF = float("inf")
    NAN = float("nan")


@pytest.mark.parametrize(
    "value",
    [
        float("nan"),
        float("inf"),
        float("-inf"),
        (1.0, float("inf")),
        NonFinite.INF,
        NonFinite.NAN,
    ],
)
def test_a_non_finite_number_in_a_condition_is_refused(value):
    with pytest.raises(ValueError, match=r"AppliesWhen\(ratio=\.\.\.\) takes a finite"):
        AppliesWhen(ratio=value)
    with pytest.raises(ValueError, match=r"AppliesWhen\(ratio=\.\.\.\) takes a finite"):
        AppliesWhen.any(ratio=value)
