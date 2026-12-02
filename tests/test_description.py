"""The description says what pydantic's schema says, and what it does not."""

import json
import math
import sys
import warnings
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING, Annotated, Literal, NewType, TypeVar

import pytest
import typing_extensions
from catalogue import (
    ALL,
    FILESYSTEM_ROOT,
    UNSET,
    given_for,
    model_for,
    same,
    value_of,
)
from ordinary import CALLS, MODELS, Client, Credentials, Retry, Span
from pydantic import (
    AliasChoices,
    AliasPath,
    BaseModel,
    ConfigDict,
    Field,
    Json,
    RootModel,
    Secret,
    SecretBytes,
    SecretStr,
    WithJsonSchema,
    create_model,
    field_validator,
    model_validator,
)
from pydantic.errors import PydanticInvalidForJsonSchema
from pydantic.json_schema import SkipJsonSchema

from typantic import options
from typantic.description import (
    FORMAT,
    MARK,
    ModelError,
    among,
    at_path,
    branches,
    describe,
    one_model_class,
    resolve,
    secret_value,
)
from typantic.markers import AppliesWhen, Hint, Output, group
from typantic.validation import check

if TYPE_CHECKING:
    # Read only by the tests that run where Python defers annotations.
    from fractions import Fraction  # noqa: TC004

IDS = [entry.id for entry in ALL]
PLANTED = "planted-secret"
MASK = "**********"

every_entry = pytest.mark.parametrize("entry", ALL, ids=IDS)


@pytest.fixture(autouse=True)
def _in_the_filesystem_root(monkeypatch):
    monkeypatch.chdir(FILESYSTEM_ROOT)


def settings_of(model):
    return describe(model)["settings"]


def cannot_describe(model):
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            model.model_json_schema()
    except PydanticInvalidForJsonSchema:
        return True
    return False


def under_first_keys(description, given):
    """The input with each setting given under the first of its keys."""
    if description["root"] or not isinstance(given, dict):
        return given
    renamed = {}
    for setting in description["settings"].values():
        first = setting["keys"][0]
        present = [k for k in setting["keys"] if isinstance(k, str) and k in given]
        if isinstance(first, str) and len(present) == 1:
            renamed[present[0]] = first
    return {renamed.get(key, key): value for key, value in given.items()}


# The catalogue.
@every_entry
def test_every_entry_is_described(entry):
    model = model_for(entry)
    description = describe(model)

    assert description["version"] == FORMAT
    assert description["root"] == issubclass(model, RootModel)
    assert list(description["settings"]) == list(model.model_fields)


@every_entry
def test_exactly_what_pydantic_cannot_describe_carries_the_mark(entry):
    model = model_for(entry)
    marked = MARK in json.dumps(describe(model)["schema"])

    assert marked == cannot_describe(model)
    if entry.build is None:
        assert settings_of(model)["value"]["settable"] != marked


@every_entry
def test_a_valid_sample_under_the_first_key_builds_what_is_stated(entry):
    model = model_for(entry)
    for sample in entry.valid:
        given = under_first_keys(describe(model), given_for(entry, sample))
        got = value_of(entry, model.model_validate(given, strict=False))
        if sample.expect is not UNSET:
            assert same(got, sample.expect), f"{given!r} became {got!r}"


@every_entry
def test_describing_lets_no_warning_out(entry):
    model = model_for(entry)

    with warnings.catch_warnings():
        warnings.simplefilter("error")
        describe.__wrapped__(model)


@every_entry
def test_no_catalogue_description_holds_a_secret_default(entry):
    text = json.dumps(describe(model_for(entry)))

    assert "hunter2" not in text
    assert MASK not in text


def test_check_refuses_the_entries_with_a_required_setting_none_can_set():
    refused = {}
    for entry in ALL:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            try:
                check(model_for(entry))
            except ModelError as error:
                refused[entry.id] = [
                    problem.partition(":")[0] for problem in error.problems
                ]

    assert refused == {
        "alias-path": ["first"],
        "custom-type": ["value"],
        "callable": ["value"],
        "arbitrary-class": ["value"],
        "abstract-number": ["value"],
        "runtime-protocol": ["value"],
        "skip-validation": ["value"],
        "complex-strict": ["value"],
    }


@pytest.mark.parametrize(
    "model",
    [*(model_for(entry) for entry in ALL), *MODELS],
    ids=[*IDS, *(model.__name__ for model in MODELS)],
)
def test_the_description_survives_strict_json_unchanged(model):
    description = describe(model)

    assert same(json.loads(json.dumps(description, allow_nan=False)), description)


def test_a_model_is_described_once():
    assert describe(Client) is describe(Client)


def test_describing_runs_none_of_the_authors_functions():
    CALLS.clear()
    for model in MODELS:
        describe.__wrapped__(model)

    assert CALLS == []


def test_the_ordinary_models_are_described_as_they_are_declared():
    assert settings_of(Credentials)["user_name"]["keys"] == ["userName", "user_name"]
    assert settings_of(Credentials)["endpoint"]["keys"] == ["url", "endpoint"]
    assert settings_of(Credentials)["token"]["secret"]
    assert settings_of(Client)["retry"]["settings"] == settings_of(Retry)
    assert settings_of(Client)["limits"]["settings"] == settings_of(Span)
    for model in MODELS:
        check(model)


# Input keys.
class Keys(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    plain: int = 0
    aliased: int = Field(0, alias="Aliased")
    same: int = Field(0, alias="same")
    validated: int = Field(0, alias="shown", validation_alias="read")
    choices: int = Field(0, validation_alias=AliasChoices(AliasPath("p", 0), "c2"))
    one_step: int = Field(0, validation_alias=AliasPath("step"))
    one_choice: int = Field(0, validation_alias=AliasChoices(AliasPath("one"), "two"))
    path_only: int = Field(0, validation_alias=AliasPath("deep", "er"))


class NameOnly(BaseModel):
    model_config = ConfigDict(validate_by_name=True, validate_by_alias=False)

    user_name: str = Field(alias="userName")


def test_keys_are_the_names_validation_reads_then_the_alias_paths():
    keys = {name: setting["keys"] for name, setting in settings_of(Keys).items()}

    assert keys == {
        "plain": ["plain"],
        "aliased": ["Aliased", "aliased"],
        "same": ["same"],
        "validated": ["read", "validated"],
        "choices": ["c2", "choices", ["p", 0]],
        "one_step": ["one_step", ["step"]],
        "one_choice": ["one", "two", "one_choice"],
        "path_only": ["path_only", ["deep", "er"]],
    }
    assert settings_of(NameOnly)["user_name"]["keys"] == ["user_name"]


def test_the_first_key_is_the_one_the_schema_lists():
    description = describe(Keys)
    properties = description["schema"]["properties"]

    assert [s["keys"][0] for s in description["settings"].values()] == list(properties)
    assert Keys.model_validate({"c2": 1}).choices == 1
    assert Keys.model_validate({"p": [2]}).choices == 2
    assert Keys.model_validate({"step": 3}).one_step == 3
    assert Keys.model_validate({"one": 4}).one_choice == 4


def test_a_field_read_only_through_an_alias_path_cannot_be_set():
    class Deep(BaseModel):
        first: str = Field(validation_alias=AliasPath("user", "names", 0))

    setting = settings_of(Deep)["first"]

    assert setting["keys"] == [["user", "names", 0]]
    assert not setting["settable"]
    assert setting["why"] == "it is read only through an alias path"


class Reused(BaseModel):
    file_size: int = Field(0, validation_alias=AliasChoices("file_size", "size"))
    size: int = 0


class Swapped(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    a: int = Field(0, alias="b")
    b: int = Field(0, alias="a")


class HoldsReused(BaseModel):
    reused: Reused = Reused()


@pytest.mark.parametrize(
    ("model", "problems"),
    [
        (Reused, ["file_size, size: each is read under the key 'size'"]),
        (
            Swapped,
            [
                "a, b: each is read under the key 'b'",
                "a, b: each is read under the key 'a'",
            ],
        ),
        (
            HoldsReused,
            ["reused.file_size, reused.size: each is read under the key 'size'"],
        ),
    ],
)
def test_check_refuses_a_key_two_settings_are_read_under(model, problems):
    with pytest.raises(ModelError) as refused:
        check(model)

    assert list(refused.value.problems) == problems


# What can be set.
class Opaque(BaseModel):
    call: Callable[[int], int]
    maybe_call: Callable[[int], int] | None = None
    calls: list[Callable[[int], int]] = []
    hidden: SkipJsonSchema[int] = 3
    nothing: None = None
    partly: int | Callable[[int], int] = 0


def test_a_type_pydantic_cannot_describe_cannot_be_set():
    settings = settings_of(Opaque)

    assert not settings["call"]["settable"]
    assert settings["call"]["why"] == (
        "pydantic cannot describe its type: core_schema.CallableSchema"
    )
    assert not settings["maybe_call"]["settable"]
    assert settings["calls"]["settable"]
    assert settings["nothing"]["settable"]
    assert settings["partly"]["settable"]


def test_a_field_left_out_of_the_schema_cannot_be_set():
    setting = settings_of(Opaque)["hidden"]

    assert not setting["settable"]
    assert setting["why"] == "pydantic's schema leaves it out"
    assert setting["keys"] == ["hidden"]


def test_check_refuses_a_required_setting_that_cannot_be_set():
    with pytest.raises(ModelError) as refused:
        check(Opaque)

    reason = "pydantic cannot describe its type: core_schema.CallableSchema"
    assert refused.value.problems == (f"call: required, but cannot be set: {reason}",)
    assert str(refused.value) == (
        f"Opaque cannot be used:\n  call: required, but cannot be set: {reason}"
    )


class Holder(BaseModel):
    opaque: Opaque
    optional: Opaque | None = None


def test_check_names_a_nested_setting_by_its_path():
    with pytest.raises(ModelError) as refused:
        check(Holder)

    reason = "pydantic cannot describe its type: core_schema.CallableSchema"
    assert refused.value.problems == (
        f"opaque.call: required, but cannot be set: {reason}",
    )


# Nested models.
class Window(BaseModel):
    low: float = 0.0
    high: float = 1.0


class WideWindow(Window):
    width: float = 2.0


class Scaled(BaseModel):
    factor: int = Field(default_factory=lambda: 2)
    window: Window = Window()
    model_config = ConfigDict(extra="allow")


def wide():
    return Window(high=5)


class Nests(BaseModel):
    required: Window
    optional: Window | None = None
    plain: Window = Window()
    by_class: Window = Field(default_factory=Window)
    restated: Window = Window(high=1.0)
    authored: Window = Window(high=5)
    subclass: Window = WideWindow()
    made: Window = Field(default_factory=wide)
    raw: Window = {"low": 1.0}  # type: ignore[assignment]
    factory_set: Scaled = Scaled(factor=2)
    extra_set: Scaled = Scaled(other=1)
    deep: Scaled = Scaled()
    choice: Window | WideWindow = Window()
    listed: list[Window] = []
    root: RootModel[Window] = RootModel[Window](Window())


class Tree(BaseModel):
    name: str
    parent: "Tree | None" = None


class Custom(BaseModel):
    x: int = 1

    @classmethod
    def __get_pydantic_json_schema__(cls, core_schema, handler):
        """Describe the model as text, as a custom type may."""
        return {"type": "string"}


class HoldsCustom(BaseModel):
    custom: Custom = Custom()


def test_a_nested_model_is_gone_into_while_its_default_sets_nothing():
    settings = settings_of(Nests)
    window = settings_of(Window)

    for name in ("required", "optional", "plain", "by_class"):
        assert settings[name]["settings"] == window, name
        assert settings[name]["whole"] is None
    assert settings["deep"]["settings"]["window"]["settings"] == window


@pytest.mark.parametrize(
    ("name", "why"),
    [
        ("authored", "its default holds values its author set"),
        ("restated", "its default holds values its author set"),
        ("subclass", "its default is an instance of another class"),
        ("made", "its default is made by a factory"),
        ("raw", "its default is an instance of another class"),
        ("factory_set", "its default holds values its author set"),
        ("extra_set", "its default holds values its author set"),
    ],
)
def test_a_nested_default_its_author_set_makes_one_value(name, why):
    setting = settings_of(Nests)[name]

    assert setting["settings"] is None
    assert setting["whole"] == why


EQUALS: list[str] = []


class Camera(BaseModel):
    name: str = "main"
    exposure: float = 1.0

    def __eq__(self, other):
        """Compare by name alone, as an author may."""
        EQUALS.append("Camera.__eq__")
        return isinstance(other, Camera) and self.name == other.name

    __hash__ = None


class Rig(BaseModel):
    camera: Camera = Camera()
    label: str = ""


class Digits(BaseModel):
    value: Decimal = Decimal("1.5")
    flag: bool | int = 1
    other: int = 0


class Restates(BaseModel):
    rig: Rig = Rig(camera=Camera(exposure=5.0))
    digits: Digits = Digits(value=Decimal("1.50"))
    flag: Digits = Digits(flag=True)


@pytest.mark.parametrize("name", ["rig", "digits", "flag"])
def test_a_default_that_sets_a_value_is_one_value_whatever_it_equals(name):
    EQUALS.clear()
    setting = describe.__wrapped__(Restates)["settings"][name]

    assert setting["settings"] is None
    assert setting["whole"] == "its default holds values its author set"
    assert EQUALS == []


def test_a_default_an_author_set_holds_its_values_in_the_schema():
    properties = describe(Nests)["schema"]["properties"]

    assert properties["authored"]["default"] == {"low": 0.0, "high": 5.0}
    assert "default" not in properties["made"]


@pytest.mark.parametrize("name", ["choice", "listed", "root"])
def test_a_model_inside_another_type_is_neither_gone_into_nor_marked(name):
    setting = settings_of(Nests)[name]

    assert setting["settings"] is None
    assert setting["whole"] is None


def test_a_model_that_holds_itself_is_one_value():
    setting = settings_of(Tree)["parent"]

    assert setting["settings"] is None
    assert setting["whole"] == "its model holds itself"


def test_a_model_the_schema_shows_as_no_object_is_one_value():
    setting = settings_of(HoldsCustom)["custom"]

    assert setting["settings"] is None
    assert setting["whole"] == "pydantic's schema shows its model as no object"


def test_a_root_model_has_one_setting_without_keys():
    class Windows(RootModel[Window]):
        pass

    description = describe(Windows)

    assert description["root"]
    assert description["settings"]["root"]["keys"] == []
    assert description["settings"]["root"]["settings"] is None
    check(Windows)


# Markers.
class Marked(BaseModel):
    format: Literal["csv", "parquet"] = "csv"
    level: Annotated[int, AppliesWhen(format="parquet")] = 5
    both: Annotated[
        int,
        AppliesWhen(format=("csv", "parquet")),
        AppliesWhen(format="parquet", level=(1, 2)),
    ] = 0
    folder: Annotated[str, Output()] = "out"


def test_the_markers_of_a_setting_are_recorded():
    settings = settings_of(Marked)

    assert settings["format"]["applies_when"] is None
    assert settings["level"]["applies_when"] == [{"format": ["parquet"]}]
    assert settings["both"]["applies_when"] == [
        {"format": ["parquet"], "level": [1, 2]},
    ]
    assert settings["folder"]["output"]
    assert not settings["level"]["output"]


Either = Annotated[int, AppliesWhen(format="parquet") | AppliesWhen(fast=True)]


class Alternatives(BaseModel):
    format: Literal["csv", "parquet"] = "csv"
    fast: bool = False
    mode: Literal[0, 1, True] = 0
    either: Annotated[
        int, AppliesWhen(format="parquet") | AppliesWhen(fast=True, mode=1)
    ] = 0
    short: Annotated[int, AppliesWhen.any(format="parquet", fast=True)] = 0
    stacked: Annotated[
        int,
        AppliesWhen(format="parquet") | AppliesWhen(fast=True),
        AppliesWhen(mode=(0, 1)),
    ] = 0
    aliased: Annotated[Either, AppliesWhen(mode=0)] = 0
    twice: Annotated[
        int,
        AppliesWhen(mode=1) | AppliesWhen(mode=True) | AppliesWhen(mode=1),
        AppliesWhen(fast=False) | AppliesWhen(fast=False),
    ] = 0
    narrowed: Annotated[
        int,
        AppliesWhen(mode=(0, 1)) | AppliesWhen(mode=0),
        AppliesWhen(mode=0),
    ] = 0


def test_each_alternative_of_a_marker_is_recorded_in_its_order():
    settings = settings_of(Alternatives)

    assert settings["either"]["applies_when"] == [
        {"format": ["parquet"]},
        {"fast": [True], "mode": [1]},
    ]
    assert settings["short"]["applies_when"] == [
        {"format": ["parquet"]},
        {"fast": [True]},
    ]
    check(Alternatives)


def test_stacked_markers_join_each_alternative_of_one_with_each_of_the_other():
    settings = settings_of(Alternatives)

    assert settings["stacked"]["applies_when"] == [
        {"format": ["parquet"], "mode": [0, 1]},
        {"fast": [True], "mode": [0, 1]},
    ]
    assert settings["aliased"]["applies_when"] == [
        {"format": ["parquet"], "mode": [0]},
        {"fast": [True], "mode": [0]},
    ]


def test_an_alternative_equal_to_one_before_it_is_listed_once():
    settings = settings_of(Alternatives)

    assert settings["twice"]["applies_when"] == [
        {"mode": [1], "fast": [False]},
        {"mode": [True], "fast": [False]},
    ]
    assert settings["narrowed"]["applies_when"] == [{"mode": [0]}]


class Ruling(BaseModel):
    level: Annotated[
        int, AppliesWhen(format="parquet") | AppliesWhen(compress=True)
    ] = 5


class Formatting(BaseModel):
    format: Literal["csv", "parquet"] = "csv"
    compress: bool = False


class Composed(Ruling, Formatting):
    pass


def test_a_rule_names_a_setting_another_class_of_the_composed_model_declares():
    assert settings_of(Composed)["level"]["applies_when"] == [
        {"format": ["parquet"]},
        {"compress": [True]},
    ]
    check(Composed)
    with pytest.raises(ModelError, match="'format', which is no other setting"):
        check(Ruling)


class Parent(BaseModel):
    format: Literal["csv", "parquet"] = "csv"
    compress: bool = False
    level: Annotated[
        int, AppliesWhen(format="parquet") | AppliesWhen(compress=True)
    ] = 5


class Child(Parent):
    fast: bool = False
    level: Annotated[int, Parent.model_fields["level"], AppliesWhen(fast=True)]


def test_a_field_declared_again_with_its_parents_and_another_marker_needs_both():
    description = describe(Child)

    assert description["settings"]["level"]["applies_when"] == [
        {"format": ["parquet"], "fast": [True]},
        {"compress": [True], "fast": [True]},
    ]
    assert description["schema"]["properties"]["level"]["default"] == 5
    assert not description["settings"]["level"]["required"]
    check(Child)


type Gated = Annotated[int, AppliesWhen(flag=True)]


class Folders(BaseModel):
    flag: bool = False
    folders: list[Annotated[str, Output()]] = []


class Misplaced(BaseModel):
    flag: bool = False
    optional: Annotated[int, AppliesWhen(flag=True)] | None = None
    aliased: Gated = 0
    top: Annotated[int | None, AppliesWhen(flag=True), Output()] = None
    nested: Folders = Folders()
    listed: list[Folders] = []


def test_check_refuses_a_marker_inside_a_settings_type():
    with pytest.raises(ModelError) as refused:
        check(Misplaced)

    def inside(name, marker):
        return (
            f"{name}: {marker} inside its type does nothing; it belongs at the top, "
            f"as in Annotated[..., {marker}]"
        )

    when = "AppliesWhen(flag=True)"
    assert settings_of(Misplaced)["optional"]["applies_when"] is None
    assert refused.value.problems == (
        inside("optional", when),
        inside("aliased", when),
        inside("nested.folders", "Output()"),
    )


# Hints and groups.
class Limits(BaseModel):
    low: int = 0
    high: Annotated[int, Hint(group="Range")] = 1


@group("Output")
class Export(BaseModel):
    format: Annotated[str, Hint(short="-f", envvar="EXPORT_FORMAT")] = "csv"
    level: Annotated[int, Hint(group="Tuning")] = 5
    folder: str = "out"
    limits: Limits = Limits()


class Plain(Export):
    folder: str = "elsewhere"
    note: str = ""


@group("Extra")
class Extended(Export):
    level: int = 3
    note: str = ""


class Files(RootModel[Annotated[list[str], Hint(positional=True)]]):
    pass


def test_a_hint_is_recorded_as_its_arguments():
    settings = settings_of(Export)

    assert settings["format"]["hint"] == {
        "positional": False,
        "short": "-f",
        "flag": None,
        "envvar": "EXPORT_FORMAT",
        "group": None,
    }
    assert settings["folder"]["hint"] is None
    assert settings_of(Files)["root"]["hint"] == {
        "positional": True,
        "short": None,
        "flag": None,
        "envvar": None,
        "group": None,
    }


def test_a_setting_is_in_its_class_group_unless_its_hint_names_one():
    groups = {name: s["group"] for name, s in settings_of(Export).items()}

    assert groups == {
        "format": "Output",
        "level": "Tuning",
        "folder": "Output",
        "limits": "Output",
    }
    limits = settings_of(Export)["limits"]["settings"]
    assert {name: s["group"] for name, s in limits.items()} == {
        "low": None,
        "high": "Range",
    }


def test_a_setting_declared_again_keeps_the_nearest_group_above():
    plain = {name: s["group"] for name, s in settings_of(Plain).items()}
    extended = {name: s["group"] for name, s in settings_of(Extended).items()}

    assert plain == {
        "format": "Output",
        "level": "Tuning",
        "folder": "Output",
        "limits": "Output",
        "note": None,
    }
    assert extended == {
        "format": "Output",
        "level": "Extra",
        "folder": "Output",
        "limits": "Output",
        "note": "Extra",
    }


type Hinted = Annotated[int, Hint(short="-l")]


class MisplacedHints(BaseModel):
    optional: Annotated[int, Hint(short="-o")] | None = None
    aliased: Hinted = 0
    listed: list[Annotated[str, Hint(group="Input")]] = []
    twice: Annotated[int, Hint(short="-t"), Hint(group="Tuning")] = 0
    top: Annotated[int, Hint(short="-p")] = 0


def test_check_refuses_a_hint_inside_a_type_and_a_second_hint():
    with pytest.raises(ModelError) as refused:
        check(MisplacedHints)

    def inside(name, marker):
        return (
            f"{name}: {marker} inside its type does nothing; it belongs at the top, "
            f"as in Annotated[..., {marker}]"
        )

    assert refused.value.problems == (
        inside("optional", "Hint(short='-o')"),
        inside("aliased", "Hint(short='-l')"),
        inside("listed", "Hint(group='Input')"),
        "twice: it has 2 Hints; give it one",
    )
    assert settings_of(MisplacedHints)["twice"]["hint"]["short"] == "-t"


type FromVariable[T] = Annotated[T, Hint(envvar="EXPORT_LEVEL")]
# The form pydantic's documentation shows for Python before 3.12.
Backported = typing_extensions.TypeAliasType(  # noqa: UP040
    "Backported", Annotated[int, AppliesWhen(flag=True)]
)


class AliasedMarkers(BaseModel):
    flag: bool = False
    generic: FromVariable[int] = 0
    backported: Backported = 0


def test_check_refuses_a_marker_behind_a_generic_or_a_backported_alias():
    with pytest.raises(ModelError) as refused:
        check(AliasedMarkers)

    assert refused.value.problems == (
        (
            "generic: Hint(envvar='EXPORT_LEVEL') inside its type does nothing; it "
            "belongs at the top, as in Annotated[..., Hint(envvar='EXPORT_LEVEL')]"
        ),
        (
            "backported: AppliesWhen(flag=True) inside its type does nothing; it "
            "belongs at the top, as in Annotated[..., AppliesWhen(flag=True)]"
        ),
    )


class Margin(BaseModel):
    size: Annotated[int, Hint(short="-m")] = 0


class Frame(BaseModel):
    low: Annotated[int, Hint(envvar="FRAME_LOW")] = 0
    high: int = 1
    margin: Margin | None = None


class FrameBox(RootModel[Frame]):
    pass


class Framed(BaseModel):
    whole: Frame = Frame(high=5)
    boxed: FrameBox = FrameBox(Frame())
    fresh: Frame | None = None


class RootFrame(RootModel[Frame]):
    pass


def test_check_refuses_a_hint_inside_a_model_held_as_one_value():
    def nothing(path, hint, whole):
        return (
            f"{path}: {hint} does nothing inside {whole}, which is one value and not "
            "a flag per field"
        )

    with pytest.raises(ModelError) as framed:
        check(Framed)
    with pytest.raises(ModelError) as rooted:
        check(RootFrame)

    assert framed.value.problems == (
        nothing("whole.low", "Hint(envvar='FRAME_LOW')", "whole"),
        nothing("whole.margin.size", "Hint(short='-m')", "whole"),
        nothing("boxed.low", "Hint(envvar='FRAME_LOW')", "boxed"),
        nothing("boxed.margin.size", "Hint(short='-m')", "boxed"),
    )
    assert rooted.value.problems == (
        nothing("root.low", "Hint(envvar='FRAME_LOW')", "root"),
        nothing("root.margin.size", "Hint(short='-m')", "root"),
    )


# Secrets.
class Credentials2(BaseModel):
    user: str = "guest"
    password: SecretStr = SecretStr(PLANTED)
    pin: Secret[int] = Secret[int](1234)


class Cred(BaseModel):
    user_name: str = Field("x", alias="userName")
    token: Secret[str]


def planted_cred():
    return Cred(token=Secret[str](PLANTED))


class Login(BaseModel):
    user: str = "guest"
    password: SecretStr = SecretStr(PLANTED)


class Team(BaseModel):
    lead: Login = Login(user="bob")
    keys: list[SecretStr] = [SecretStr(PLANTED)]
    creds: list[Cred] = [planted_cred()]
    raw: Secret[str] = PLANTED  # type: ignore[assignment]


@dataclass
class Crew:
    team: Team | None = None


class Code(Secret[str]):
    """A secret of a class of its own."""


class Vault(BaseModel):
    text: SecretStr = SecretStr(PLANTED)
    raw: SecretStr = PLANTED  # type: ignore[assignment]
    data: SecretBytes = SecretBytes(PLANTED.encode())
    wrapped: Secret[str] = Secret[str](PLANTED)
    wrapped_raw: Secret[str] = PLANTED  # type: ignore[assignment]
    optional: Secret[str] | None = Secret[str](PLANTED)
    noted: Annotated[Secret[str], "a note"] | None = Secret[str](PLANTED)
    coded: Code = Code(PLANTED)
    listed: list[SecretStr] = [SecretStr(PLANTED)]
    keyed: dict[str, SecretStr] = {"a": SecretStr(PLANTED)}
    nested: Credentials2 = Credentials2()
    authored: Credentials2 = Credentials2(user="bob", password=PLANTED, pin=5)
    constructed: Credentials2 = Credentials2.model_construct(pin=PLANTED)
    many: list[Credentials2] = [Credentials2.model_construct(password=PLANTED)]
    teams: list[Team] = []


def test_a_secret_planted_as_a_default_appears_in_no_description():
    text = json.dumps(describe(Vault))

    assert PLANTED not in text
    assert "1234" not in text
    assert MASK not in text


def test_every_secret_setting_is_marked_and_says_no_default():
    description = describe(Vault)
    properties = description["schema"]["properties"]
    nested = description["schema"]["$defs"]["Credentials2"]["properties"]

    for name, setting in description["settings"].items():
        assert setting["secret"], name
        assert properties[name]["writeOnly"], name
        assert "default" not in properties[name], name
    assert description["settings"]["nested"]["settings"]["pin"]["secret"]
    assert nested["pin"]["writeOnly"]
    assert "default" not in nested["pin"]


def stated_defaults(node, path=()):
    """The place of every default stated in a schema."""
    if isinstance(node, list):
        parts = enumerate(node)
    elif isinstance(node, dict):
        parts = node.items()
    else:
        return []
    found = [path] if isinstance(node, dict) and "default" in node else []
    for key, value in parts:
        found += stated_defaults(value, (*path, key))
    return found


@pytest.mark.parametrize(
    ("annotation", "default"),
    [
        (list[Team], []),
        (dict[str, Team], {}),
        (tuple[Team, int] | None, None),
        (int | Team, 0),
        (Crew | None, None),
        (Json[SecretStr], f'"{PLANTED}"'),
        (Json[list[SecretStr]], f'["{PLANTED}"]'),
    ],
    ids=["list", "dict", "tuple", "union", "dataclass", "json", "json-list"],
)
def test_no_default_is_stated_below_a_secret_setting(annotation, default):
    description = describe(create_model("Teams", teams=(annotation, default)))
    text = json.dumps(description)

    assert stated_defaults(description["schema"]) == []
    assert PLANTED not in text
    assert MASK not in text


class Service(BaseModel):
    login: Credentials2 = Credentials2()
    backup: Credentials2 | None = None


def test_the_settings_of_a_secret_nested_model_keep_their_own_defaults():
    description = describe(Service)
    nested = description["schema"]["$defs"]["Credentials2"]["properties"]

    assert not description["settings"]["login"]["settings"]["user"]["secret"]
    assert nested["user"]["default"] == "guest"


def test_a_secret_setting_keeps_shared_class_defaults_for_other_settings():
    description = describe(Vault)
    defs = description["schema"]["$defs"]
    properties = description["schema"]["properties"]
    nested = defs["Credentials2"]["properties"]

    assert description["settings"]["nested"]["settings"] is not None
    assert nested["user"]["default"] == "guest"
    assert "default" not in nested["password"]
    assert "default" not in nested["pin"]
    for name in ("authored", "constructed", "many"):
        assert properties[name]["writeOnly"]
        ref_target = (
            properties[name]["$ref"]
            if "$ref" in properties[name]
            else properties[name]["items"]["$ref"]
        )
        assert ref_target != "#/$defs/Credentials2"
        secret_def = defs[ref_target.removeprefix("#/$defs/")]
        assert stated_defaults(secret_def) == []


def test_secret_wrapper_leaves_shared_model_defaults_intact_for_non_secret_fields():
    class Shared(BaseModel):
        mode: Literal["a", "b"] = "a"
        extra: Annotated[int, AppliesWhen(mode="b")] = 1

    class Shared__secret(BaseModel):  # noqa: N801 - tests $defs collision avoidance
        keep: str = "still-here"

    class Combined(BaseModel):
        public: Shared = Shared()
        listed: list[Shared] = []
        whole: Shared = Shared(mode="b")
        collide: Shared__secret = Shared__secret()
        hidden: Secret[Shared] | None = None

    description = describe(Combined)
    defs = description["schema"]["$defs"]
    props = description["schema"]["properties"]

    assert defs["Shared"]["properties"]["mode"]["default"] == "a"
    assert defs["Shared"]["properties"]["extra"]["default"] == 1
    assert defs["Shared__secret"]["properties"]["keep"]["default"] == "still-here"
    assert props["hidden"]["writeOnly"]
    assert "default" not in props["hidden"]
    hidden_ref = next(
        branch["$ref"] for branch in props["hidden"]["anyOf"] if "$ref" in branch
    )
    assert hidden_ref not in {"#/$defs/Shared", "#/$defs/Shared__secret"}
    assert stated_defaults(defs[hidden_ref.removeprefix("#/$defs/")]) == []


def test_secret_self_reference_keeps_top_level_model_defaults():
    class SelfHeld(BaseModel):
        mode: Literal["a", "b"] = "a"
        extra: Annotated[int, AppliesWhen(mode="b")] = 1
        hidden: Secret["SelfHeld"] | None = None

    SelfHeld.model_rebuild()
    description = describe(SelfHeld)
    defs = description["schema"]["$defs"]
    top = defs["SelfHeld"]

    assert top["properties"]["mode"]["default"] == "a"
    assert top["properties"]["extra"]["default"] == 1
    hidden = top["properties"]["hidden"]
    assert hidden["writeOnly"]
    hidden_ref = next(branch["$ref"] for branch in hidden["anyOf"] if "$ref" in branch)
    assert hidden_ref != "#/$defs/SelfHeld"
    secret_def = defs[hidden_ref.removeprefix("#/$defs/")]
    assert stated_defaults(secret_def) == []
    nested_ref = next(
        branch["$ref"]
        for branch in secret_def["properties"]["hidden"]["anyOf"]
        if "$ref" in branch
    )
    assert nested_ref == hidden_ref


type Token = SecretStr
type Tokens = list[Token] | None
type Nested = int | list["Nested"]


class Named(BaseModel):
    token: Token
    tokens: Tokens = None
    within: Json[SecretStr]
    annotated: Annotated[SecretStr, Field(min_length=3)]
    keys: dict[SecretStr, int] = {}
    holder: list[Credentials2] = []
    crew: Crew | None = None
    shared: Login | None = None
    nested: Nested = 1
    plain: str = ""


def test_a_setting_is_secret_where_pydantic_marks_a_node_at_or_below_it():
    secret = {name: s["secret"] for name, s in settings_of(Named).items()}

    assert secret == {
        "token": True,
        "tokens": True,
        "within": True,
        "annotated": True,
        "keys": True,
        "holder": True,
        "crew": True,
        "shared": True,
        "nested": False,
        "plain": False,
    }


class Owned(BaseModel):
    pin: Secret[int]
    optional: Secret[str] | None = None
    noted: Annotated[Secret[str], "a note"] | None = None
    described: Annotated[Secret[int], Field(description="A pin.")] = Secret[int](0)
    coded: Code | None = None


def test_a_setting_is_secret_where_its_own_type_is_a_secret():
    assert all(setting["secret"] for setting in settings_of(Owned).values())
    assert settings_of(RootModel[Secret[int]])["root"]["secret"]


type Hidden = Secret[str]
Handle = NewType("Handle", Secret[str])


class Inside(BaseModel):
    listed: list[Secret[str]] = [Secret[str]("x")]
    mapped: dict[str, Secret[int]] = {}
    creds: list[Cred] = []
    aliases: list[Hidden] = []
    handles: dict[str, Handle] = {}


def test_a_secret_that_is_not_a_settings_own_type_is_not_secret():
    description = describe(Inside)

    assert not any(s["secret"] for s in description["settings"].values())
    assert description["schema"]["properties"]["listed"]["default"] == [MASK]


class HeldFirst(BaseModel):
    many: list[Cred] = []
    one: Cred | None = None


class HeldLast(BaseModel):
    one: Cred | None = None
    many: list[Cred] = []


@pytest.mark.parametrize("model", [HeldFirst, HeldLast])
def test_whether_a_setting_is_secret_is_read_from_pydantic_s_marks_alone(model):
    settings = settings_of(model)

    assert settings["one"]["settings"]["token"]["secret"]
    assert not settings["one"]["secret"]
    assert not settings["many"]["secret"]


class Shielded(BaseModel):
    model_config = ConfigDict(extra="allow")

    user: str = "guest"
    word: str = Field(PLANTED, json_schema_extra={"writeOnly": True})


class HoldsShielded(BaseModel):
    one: Shielded = Shielded(user="bob", other=1)
    many: list[Shielded] = [Shielded()]


def test_a_setting_whose_schema_its_author_marks_write_only_is_secret():
    description = describe(HoldsShielded)
    properties = description["schema"]["properties"]

    assert description["settings"]["one"]["secret"]
    assert description["settings"]["many"]["secret"]
    assert "default" not in properties["one"]
    assert "default" not in properties["many"]
    assert PLANTED not in json.dumps(description)


class ExtrasAndHost(BaseModel):
    model_config = ConfigDict(extra="allow")
    __pydantic_extra__: dict[str, SecretStr]

    host: str = "h"


class OnlyExtras(BaseModel):
    model_config = ConfigDict(extra="allow")
    __pydantic_extra__: dict[str, SecretStr]


class HoldsRawExtras(BaseModel):
    plain: ExtrasAndHost = {"host": "h", "token": PLANTED}  # type: ignore[assignment]
    empty: OnlyExtras = {"token": PLANTED}  # type: ignore[assignment]


def test_no_default_is_stated_for_a_model_whose_extra_values_are_secret():
    description = describe(HoldsRawExtras)
    properties = description["schema"]["properties"]

    assert PLANTED not in json.dumps(description)
    assert "default" not in properties["plain"]
    assert "default" not in properties["empty"]


@pytest.mark.skipif(
    sys.version_info < (3, 14),
    reason="Python evaluates annotations when they are read from 3.14",
)
def test_a_class_whose_annotations_name_an_import_for_type_checkers_is_described():
    @group("Output")
    class Options(BaseModel):
        name: str = "x"
        _cache: Fraction | None = None

    class HoldsOptions(BaseModel):
        options: Options = Options()

    nested = settings_of(HoldsOptions)["options"]["settings"]

    assert nested is not None
    assert nested["name"]["group"] == "Output"


def test_a_root_model_of_a_secret_states_no_default():
    class Key(RootModel[SecretStr]):
        root: SecretStr = SecretStr(PLANTED)

    class Pin(RootModel[Secret[int]]):
        root: Secret[int] = Secret[int](1234)

    for model in (Key, Pin):
        description = describe(model)

        assert description["settings"]["root"]["secret"]
        assert "default" not in description["schema"]
        assert PLANTED not in json.dumps(description)
        assert "1234" not in json.dumps(description)
        assert MASK not in json.dumps(description)


class Unwritable(BaseModel):
    login: Login = Login.model_construct(password=PLANTED)
    raw: bytes = b"\xff"
    window: Window = Window.model_construct(low="x")


def test_a_default_pydantic_cannot_write_is_not_stated_and_not_warned_about():
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        properties = describe.__wrapped__(Unwritable)["schema"]["properties"]

    assert caught == []
    assert "default" not in properties["login"]
    assert "default" not in properties["raw"]
    assert properties["window"]["default"] == {"low": "x", "high": 1.0}


class Limitless(BaseModel):
    seconds: float = math.inf
    ratio: float = -math.nan
    window: Window = Window(high=-math.inf)
    finite: float = 1.5


def test_a_default_that_holds_a_number_json_cannot_write_is_not_stated():
    description = describe(Limitless)
    properties = description["schema"]["properties"]

    json.dumps(description, allow_nan=False)
    for name in ("seconds", "ratio", "window"):
        assert "default" not in properties[name], name
    assert properties["finite"]["default"] == 1.5


class Overridden(BaseModel):
    model_config = ConfigDict(json_schema_mode_override="serialization")

    name: str = Field(validation_alias="n")
    options: Json[dict[str, int]] = '{"a": 1}'


class HoldsOverridden(BaseModel):
    inner: Overridden


def test_a_model_that_asks_for_another_schema_mode_is_described_for_validation():
    properties = describe(Overridden)["schema"]["properties"]
    inner = settings_of(HoldsOverridden)["inner"]["settings"]

    assert list(properties) == ["n", "options"]
    assert properties["options"]["type"] == "string"
    assert inner is not None
    assert inner["name"]["settable"]
    check(Overridden)
    check(HoldsOverridden)


def test_describing_runs_no_factory_and_no_validator():
    def refuse():
        raise AssertionError

    class Guarded(BaseModel):
        made: int = Field(default_factory=refuse)
        window: Window = Field(default_factory=refuse)

        @field_validator("made")
        @classmethod
        def never(cls, value):
            raise AssertionError

        @model_validator(mode="after")
        def nor_this(self):
            raise AssertionError

    assert settings_of(Guarded)["window"]["whole"] == "its default is made by a factory"


def test_a_boolean_is_never_among_numbers():
    assert among(1, [1.0, "a"])
    assert among(None, [None])
    assert among(value=True, values=[True])
    assert not among(value=True, values=[1])
    assert not among(1, [True])
    assert not among("1", [1])


class PinOnly(BaseModel):
    user: str = "guest"
    pin: Secret[int] = Secret[int](1234)


class HoldsPin(BaseModel):
    label: str = "a"
    inner: PinOnly = PinOnly()


class WholeSecretModel(BaseModel):
    login: PinOnly = PinOnly(user="bob")
    outer: HoldsPin = HoldsPin(label="custom")


class RootPin(RootModel[PinOnly]):
    pass


class RecursiveDirectPin(BaseModel):
    child: "RecursiveDirectPin | None" = None
    pin: Secret[int] = Secret[int](1234)


class RecursiveNestedPin(BaseModel):
    child: "RecursiveNestedPin | None" = None
    box: PinOnly = PinOnly()


def test_a_whole_nested_model_holding_only_secret_generic_is_marked_secret():
    description = describe(WholeSecretModel)
    settings = description["settings"]
    properties = description["schema"]["properties"]

    for name in ("login", "outer"):
        assert settings[name]["settings"] is None
        assert settings[name]["secret"], name
        assert properties[name]["writeOnly"], name
        assert "default" not in properties[name], name

    root = describe(RootPin)
    assert root["settings"]["root"]["secret"]
    assert root["schema"]["writeOnly"]
    pin_node = root["schema"]["$defs"]["PinOnly"]["properties"]["pin"]
    assert pin_node["writeOnly"]
    assert "default" not in pin_node

    for recursive in (RecursiveDirectPin, RecursiveNestedPin):
        rec = describe(recursive)
        assert rec["settings"]["child"]["secret"], recursive.__name__
        node = rec["schema"]["$defs"][recursive.__name__]
        assert node["properties"]["child"]["writeOnly"]


class RecA(RootModel["RecB"]):
    pass


class RecB(RootModel["RecA"]):
    pass


RecA.model_rebuild()


class SelfUnionRoot(RootModel["int | SelfUnionRoot"]):
    pass


SelfUnionRoot.model_rebuild()


class MutUnionA(RootModel["int | MutUnionB"]):
    pass


class MutUnionB(RootModel["str | MutUnionA"]):
    pass


MutUnionA.model_rebuild()

type CyclicUnionAlias = int | CyclicUnionAlias


def test_resolve_and_branches_terminate_on_cycles_root_and_missing_refs():
    assert resolve({"$ref": "#"}, {}) == {"$ref": "#"}
    assert resolve({"$ref": "#/$defs/Missing"}, {}) == {"$ref": "#/$defs/Missing"}
    assert resolve({"$ref": "https://example.com/item"}, {}) == {
        "$ref": "https://example.com/item"
    }

    class ExternalRefHost(BaseModel):
        item: Annotated[int, WithJsonSchema({"$ref": "https://example.com/item"})] = 1

    ext_desc = describe(ExternalRefHost)
    assert ext_desc["settings"]["item"]["settable"]

    rec_desc = describe(RecA)
    assert rec_desc["root"]
    assert not rec_desc["settings"]["root"]["secret"]

    self_desc = describe(SelfUnionRoot)
    assert branches(self_desc["schema"], self_desc["schema"].get("$defs", {})) == [
        {"type": "integer"}
    ]

    mut_desc = describe(MutUnionA)
    assert branches(mut_desc["schema"], mut_desc["schema"].get("$defs", {})) == [
        {"type": "integer"},
        {"type": "string"},
    ]

    class AliasUnionHost(BaseModel):
        value: CyclicUnionAlias | None = None

    alias_desc = describe(AliasUnionHost)
    alias_node = alias_desc["schema"]["properties"]["value"]
    assert branches(alias_node, alias_desc["schema"].get("$defs", {})) == [
        {"type": "integer"},
        {"type": "null"},
    ]
    assert (
        branches(
            {"$ref": "#/$defs/Pure"},
            {"Pure": {"anyOf": [{"$ref": "#/$defs/Pure"}]}},
        )
        == []
    )


class GenericSub[T](BaseModel):
    value: T


type SubAlias = Window
type OptSubAlias = Window | None
type ParamOptAlias[T] = T | None
type ParamGenericSub[T] = GenericSub[T]
type PinAlias = PinOnly
type HintAlias = Frame
type RootHintAlias = FrameBox
type LoopAlias = LoopAlias
type GrowModelAlias[T] = GrowModelAlias[list[T]]

_TV = TypeVar("_TV")
_TEWindow = typing_extensions.TypeAliasType(  # noqa: UP040
    "_TEWindow", Window
)
_TEOptWindow = typing_extensions.TypeAliasType(  # noqa: UP040
    "_TEOptWindow", _TV | None, type_params=(_TV,)
)


def test_one_model_class_unwraps_type_aliases_for_nested_secrets_and_held_hints():
    assert one_model_class(SubAlias) is Window
    assert one_model_class(SubAlias | None) is Window
    assert one_model_class(OptSubAlias) is Window
    assert one_model_class(ParamOptAlias[Window]) is Window
    assert one_model_class(Annotated[SubAlias, "note"] | None) is Window
    assert one_model_class(_TEWindow) is Window
    assert one_model_class(_TEOptWindow[Window]) is Window
    assert one_model_class(ParamGenericSub[int]) is GenericSub[int]
    assert one_model_class(RootHintAlias, root=True) is FrameBox
    assert one_model_class(LoopAlias) is None
    assert one_model_class(GrowModelAlias[Window]) is None
    assert one_model_class(Hidden) is None

    class AliasedModels(BaseModel):
        direct: SubAlias = Window()
        optional: SubAlias | None = None
        param_opt: ParamOptAlias[Window] = None
        te_direct: _TEWindow = Window()
        te_opt: _TEOptWindow[Window] = None
        generic: ParamGenericSub[int] | None = None
        whole_pin: PinAlias = PinOnly(user="bob")

    desc = describe(AliasedModels)
    settings = desc["settings"]
    props = desc["schema"]["properties"]

    for name in ("direct", "optional", "param_opt", "te_direct", "te_opt", "generic"):
        assert settings[name]["settings"] is not None, name

    assigned = {o.name: o.kind for o in options.assign(AliasedModels)}
    assert assigned["direct"] == "nested"
    assert assigned["optional"] == "nested"
    assert assigned["param_opt"] == "nested"
    assert assigned["te_direct"] == "nested"
    assert assigned["te_opt"] == "nested"
    assert assigned["generic"] == "nested"

    assert settings["whole_pin"]["settings"] is None
    assert settings["whole_pin"]["secret"]
    assert props["whole_pin"]["writeOnly"]
    assert "default" not in props["whole_pin"]

    class AliasedWholeHints(BaseModel):
        whole: HintAlias = Frame(high=5)
        boxed: RootHintAlias = FrameBox(Frame())

    with pytest.raises(ModelError) as refused:
        check(AliasedWholeHints)
    assert any(
        "whole.low: Hint(envvar='FRAME_LOW')" in p for p in refused.value.problems
    )
    assert any(
        "boxed.low: Hint(envvar='FRAME_LOW')" in p for p in refused.value.problems
    )


def test_secret_value_and_at_path_cover_scalar_composite_and_step_edges():
    vault = describe(Vault)
    props = vault["schema"]["properties"]
    defs = vault["schema"].get("$defs", {})

    assert secret_value(props["text"], defs)
    assert not secret_value(props["listed"], defs)

    missing = object()
    data = {"a": [{"b": 7}]}
    assert at_path(data, ["a", 0, "b"], missing) == 7
    assert at_path(data, ["a", -1, "b"], missing) == 7
    assert at_path(data, ["missing"], missing) is missing
    assert at_path(data, ["a", 5], missing) is missing
    assert at_path(data, ["a", True], missing) is missing
    assert at_path(data, [0], missing) is missing
