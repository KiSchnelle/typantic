"""Rules decide which settings count; check refuses a rule that cannot be followed."""

import collections
import enum
import json
import sys
import threading
import types
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Any, Literal, NewType

import pytest
from pydantic import (
    AfterValidator,
    AliasPath,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    PlainSerializer,
    RootModel,
    Secret,
    SecretStr,
    ValidationInfo,
    WithJsonSchema,
    field_validator,
    model_validator,
)
from pydantic_core import core_schema

from typantic import rules, validation
from typantic.description import ModelError, describe
from typantic.markers import AppliesWhen
from typantic.rules import Notice
from typantic.validation import InputError, Problem, build, check


class Format(enum.Enum):
    CSV = "csv"
    PARQUET = "parquet"


class Level(enum.IntEnum):
    LOW = 1
    HIGH = 2


class Export(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    format: Format = Format.CSV
    level: Annotated[int, AppliesWhen(format="parquet")] = 5
    compressed: bool = False
    codec: Annotated[str, AppliesWhen(compressed=True, format=Format.PARQUET)] = "zstd"
    mode: Literal["fast", "exact"] | None = None
    depth: Annotated[int, AppliesWhen(mode=("fast", "exact"))] = 1
    priority: Level = Level.LOW
    urgent_note: Annotated[str, AppliesWhen(priority=Level.HIGH)] = Field(
        "", alias="urgentNote"
    )


class Kind(BaseModel):
    kind: Literal["a", "b"]
    extra: Annotated[int, AppliesWhen(kind="a")] = 0
    switch: Literal["on"] | None = None
    gated: Annotated[int, AppliesWhen(switch="on")] = 0


class Chain(BaseModel):
    a: bool = False
    b: Annotated[bool, AppliesWhen(a=True)] = True
    c: Annotated[int, AppliesWhen(b=True)] = 0


class ChainOff(BaseModel):
    a: bool = False
    b: Annotated[bool, AppliesWhen(a=True)] = False
    c: Annotated[int, AppliesWhen(b=True)] = 0


class Diamond(BaseModel):
    top: bool = True
    left: Annotated[bool, AppliesWhen(top=True)] = True
    right: Annotated[bool, AppliesWhen(top=True)] = True
    bottom: Annotated[int, AppliesWhen(left=True, right=True)] = 0


class Window(BaseModel):
    low: float = 0.0
    high: float = 1.0


class Outer(BaseModel):
    export: Export = Export()
    framed: bool = False
    window: Annotated[Window | None, AppliesWhen(framed=True)] = None
    plain: Window | None = None


def apply(model, given):
    return rules.apply(model, describe(model)["settings"], given)


@pytest.mark.parametrize("model", [Export, Kind, Chain, ChainOff, Diamond, Outer])
def test_a_model_whose_rules_can_be_followed_passes_the_check(model):
    check(model)
    assert rules.problems(model, describe(model)) == []


# Evaluation.
def test_a_value_given_for_a_setting_that_does_not_count_is_dropped():
    kept, notices = apply(Export, {"format": "csv", "level": 3})

    assert kept == {"format": "csv"}
    assert notices == [Notice(("level",), ("format",), ("parquet",), "csv")]


def test_a_setting_counts_while_its_condition_holds():
    given = {"format": "parquet", "level": 3}

    assert apply(Export, given) == (given, [])


def test_the_default_decides_when_the_setting_named_is_not_given():
    kept, notices = apply(Export, {"level": 3, "depth": 2})

    assert kept == {}
    assert notices == [
        Notice(("level",), ("format",), ("parquet",), "csv"),
        Notice(("depth",), ("mode",), ("fast", "exact"), None),
    ]


def test_every_condition_must_hold():
    given = {"format": "parquet", "codec": "lz4"}
    kept, notices = apply(Export, given)

    assert kept == {"format": "parquet"}
    assert notices == [Notice(("codec",), ("compressed",), (True,), value=False)]
    assert apply(Export, {**given, "compressed": True}) == (
        {**given, "compressed": True},
        [],
    )


@pytest.mark.parametrize(
    ("given", "counts"),
    [
        ({"compressed": "true"}, True),
        ({"compressed": 1}, True),
        ({"compressed": "off"}, False),
        ({"priority": "2"}, True),
        ({"priority": 1}, False),
        ({"format": Format.PARQUET}, True),
    ],
)
def test_the_setting_named_is_read_as_pydantic_reads_its_type(given, counts):
    others = {"compressed": True, "format": "parquet", "priority": 2}
    dependents = {"codec": "lz4", "urgentNote": "now"}
    given = {**others, **given, **dependents}

    kept, _ = apply(Export, given)

    assert (kept == given) == counts


def test_a_value_pydantic_cannot_read_decides_nothing():
    given = {"compressed": "maybe", "format": "parquet", "codec": "lz4"}

    assert apply(Export, given) == (given, [])


def test_a_setting_with_one_value_decides_too():
    assert apply(Kind, {"switch": "on", "gated": 1}) == (
        {"switch": "on", "gated": 1},
        [],
    )
    assert apply(Kind, {"gated": 1}) == (
        {},
        [Notice(("gated",), ("switch",), ("on",), None)],
    )


def test_a_required_setting_not_given_decides_nothing():
    assert apply(Kind, {"extra": 1}) == ({"extra": 1}, [])
    assert apply(Kind, {"kind": "b", "extra": 1}) == (
        {"kind": "b"},
        [Notice(("extra",), ("kind",), ("a",), "b")],
    )


def test_a_setting_that_does_not_count_decides_by_its_default():
    kept, notices = apply(Chain, {"a": False, "b": False, "c": 3})

    assert kept == {"a": False, "c": 3}
    assert notices == [Notice(("b",), ("a",), (True,), value=False)]

    kept, notices = apply(ChainOff, {"b": True, "c": 3})

    assert kept == {}
    assert notices == [
        Notice(("b",), ("a",), (True,), value=False),
        Notice(("c",), ("b",), (True,), value=False),
    ]


def test_settings_named_by_several_rules_are_decided_first():
    kept, notices = apply(Diamond, {"top": False, "left": True, "bottom": 1})

    assert kept == {"top": False, "bottom": 1}
    assert [notice.path for notice in notices] == [("left",)]


def test_a_value_is_dropped_under_each_key_it_was_given_under():
    given = {"urgentNote": "now", "urgent_note": "later"}
    kept, notices = apply(Export, given)

    assert kept == {}
    assert notices == [
        Notice(("urgentNote",), ("priority",), (2,), 1),
        Notice(("urgent_note",), ("priority",), (2,), 1),
    ]


class AliasedControl(BaseModel):
    mode: Literal["fast", "exact"] = Field("fast", alias="Mode")
    depth: Annotated[int, AppliesWhen(mode="exact")] = 1


def test_a_notice_names_the_setting_that_decided_by_its_input_key():
    _, notices = apply(AliasedControl, {"depth": 3})

    assert notices == [Notice(("depth",), ("Mode",), ("exact",), "fast")]


def test_rules_reach_a_nested_model_the_description_goes_into():
    kept, notices = apply(Outer, {"export": {"level": 3}, "plain": None})

    assert kept == {"export": {}, "plain": None}
    assert notices == [
        Notice(("export", "level"), ("export", "format"), ("parquet",), "csv"),
    ]


def test_a_nested_model_that_does_not_count_is_dropped_as_a_whole():
    kept, notices = apply(Outer, {"window": {"low": "x"}})

    assert kept == {}
    assert notices == [Notice(("window",), ("framed",), (True,), value=False)]


type Switch = Annotated[bool, PlainSerializer(lambda on: "on" if on else "off")]


class Archive(BaseModel):
    compress: Switch = False
    level: Annotated[int, AppliesWhen(compress=True)] = 1


def test_a_setting_named_is_compared_as_data_whatever_its_type_writes():
    check(Archive)
    built = build(Archive, {"compress": True, "level": 9})

    assert built.settings.level == 9
    assert built.notices == ()
    assert apply(Archive, {"level": 9}) == (
        {},
        [Notice(("level",), ("compress",), (True,), value=False)],
    )


class Endpoint(BaseModel):
    mode: Literal["plain", "secure"] = "plain"
    cert: Annotated[str, AppliesWhen(mode="secure")] = ""
    key: SecretStr | None = None


class WithReplicas(BaseModel):
    primary: Endpoint = Endpoint()
    replicas: list[Endpoint] = []


def test_a_rule_in_a_class_a_secret_setting_also_holds_is_followed():
    check(WithReplicas)
    defs = describe(WithReplicas)["schema"]["$defs"]

    assert defs["Endpoint"]["properties"]["mode"]["default"] == "plain"
    assert "default" not in defs["Endpoint__secret"]["properties"]["mode"]
    assert apply(WithReplicas, {"primary": {"cert": "c"}}) == (
        {"primary": {}},
        [Notice(("primary", "cert"), ("primary", "mode"), ("secure",), "plain")],
    )


def test_what_was_given_is_not_changed():
    given = {"export": {"level": 3}, "level": 1}
    apply(Outer, given)

    assert given == {"export": {"level": 3}, "level": 1}


def test_a_notice_is_plain_data_and_a_sentence():
    notice = Notice(("export", "level"), ("export", "format"), ("parquet",), "csv")

    assert json.loads(json.dumps(notice)) == [
        ["export", "level"],
        ["export", "format"],
        ["parquet"],
        "csv",
        [],
    ]
    assert notice.message == (
        'export.level is dropped: it counts only when export.format is "parquet", '
        'and export.format is "csv"'
    )
    assert Notice(("a",), ("b",), (True, None), value=False).message == (
        "a is dropped: it counts only when b is true or null, and b is false"
    )


# Alternatives.
class Either(BaseModel):
    format: Format = Format.CSV
    compressed: bool = False
    mode: Literal["fast", "exact"] | None = None
    level: Annotated[
        int, AppliesWhen(format="parquet") | AppliesWhen(compressed=True)
    ] = 5
    depth: Annotated[
        int, AppliesWhen.any(format="parquet", compressed=True, mode="exact")
    ] = 1
    codec: Annotated[
        str,
        AppliesWhen(format="parquet") | AppliesWhen(compressed=True),
        AppliesWhen(mode="fast"),
    ] = "zstd"
    window: Annotated[
        int, AppliesWhen(mode="fast", compressed=True) | AppliesWhen(mode="exact")
    ] = 0


def test_a_setting_counts_while_one_alternative_holds():
    assert check(Either) is None
    for given in (
        {"format": "parquet", "level": 3},
        {"compressed": True, "level": 3},
        {"format": "parquet", "compressed": True, "level": 3},
        {"mode": "exact", "depth": 2},
    ):
        assert apply(Either, given) == (given, [])


def test_a_notice_names_the_failing_condition_of_each_alternative():
    kept, notices = apply(Either, {"level": 3, "depth": 2})

    assert kept == {}
    assert notices == [
        Notice(
            ("level",),
            ("format",),
            ("parquet",),
            "csv",
            ((("compressed",), (True,), False),),
        ),
        Notice(
            ("depth",),
            ("format",),
            ("parquet",),
            "csv",
            ((("compressed",), (True,), False), (("mode",), ("exact",), None)),
        ),
    ]
    assert [notice.message for notice in notices] == [
        (
            'level is dropped: it counts only when format is "parquet", or when '
            'compressed is true; format is "csv", and compressed is false'
        ),
        (
            'depth is dropped: it counts only when format is "parquet", or when '
            'compressed is true, or when mode is "exact"; format is "csv", and '
            "compressed is false, and mode is null"
        ),
    ]


def test_a_condition_that_fails_in_several_alternatives_is_named_once():
    given = {"format": "parquet", "compressed": True, "mode": "exact", "codec": "lz4"}
    kept, notices = apply(Either, given)

    assert kept == {"format": "parquet", "compressed": True, "mode": "exact"}
    assert notices == [Notice(("codec",), ("mode",), ("fast",), "exact")]
    assert notices[0].message == (
        'codec is dropped: it counts only when mode is "fast", and mode is "exact"'
    )
    assert apply(Either, {**given, "mode": "fast"}) == ({**given, "mode": "fast"}, [])


def test_a_setting_two_alternatives_name_is_said_once_with_its_value():
    kept, notices = apply(Either, {"window": 4})

    assert kept == {}
    assert notices == [
        Notice(
            ("window",), ("mode",), ("fast",), None, ((("mode",), ("exact",), None),)
        ),
    ]
    assert notices[0].message == (
        'window is dropped: it counts only when mode is "fast", or when mode is '
        '"exact"; mode is null'
    )
    assert apply(Either, {"mode": "fast", "window": 4}) == (
        {"mode": "fast"},
        [
            Notice(
                ("window",),
                ("compressed",),
                (True,),
                value=False,
                others=((("mode",), ("exact",), "fast"),),
            )
        ],
    )


class Unread(BaseModel):
    kind: Literal["a", "b"]
    switch: bool = False
    extra: Annotated[int, AppliesWhen(switch=True) | AppliesWhen(kind="a")] = 0


def test_an_alternative_whose_setting_decides_nothing_holds():
    check(Unread)

    assert apply(Unread, {"extra": 1}) == ({"extra": 1}, [])
    assert apply(Unread, {"kind": "c", "extra": 1}) == ({"kind": "c", "extra": 1}, [])
    assert apply(Unread, {"kind": "b", "extra": 1}) == (
        {"kind": "b"},
        [
            Notice(
                ("extra",),
                ("switch",),
                (True,),
                value=False,
                others=((("kind",), ("a",), "b"),),
            ),
        ],
    )


class ChainedEither(BaseModel):
    a: bool = False
    b: Annotated[bool, AppliesWhen(a=True)] = True
    c: Annotated[int, AppliesWhen(b=False) | AppliesWhen(a=True)] = 0


def test_a_setting_an_alternative_names_that_does_not_count_decides_by_its_default():
    check(ChainedEither)

    assert apply(ChainedEither, {"b": False, "c": 3}) == (
        {},
        [
            Notice(("b",), ("a",), (True,), value=False),
            Notice(
                ("c",),
                ("b",),
                (False,),
                value=True,
                others=((("a",), (True,), False),),
            ),
        ],
    )
    given = {"a": True, "b": False, "c": 3}
    assert apply(ChainedEither, given) == (given, [])


class Backwards(BaseModel):
    c: Annotated[int, AppliesWhen(a=True) | AppliesWhen(b=True)] = 0
    b: Annotated[bool, AppliesWhen(a=True)] = False
    a: bool = False


def test_settings_any_alternative_names_are_decided_first():
    check(Backwards)

    kept, notices = apply(Backwards, {"b": True, "c": 3})

    assert kept == {}
    assert [(notice.path, notice.control) for notice in notices] == [
        (("b",), ("a",)),
        (("c",), ("a",)),
    ]
    assert notices[1].others == ((("b",), (True,), False),)


class BrokenEither(BaseModel):
    format: Literal["csv", "parquet"] = "csv"
    count: int = 0
    unknown: Annotated[int, AppliesWhen(format="csv") | AppliesWhen(nope=1)] = 0
    counted: Annotated[
        int, AppliesWhen(format="csv") | AppliesWhen(count=1) | AppliesWhen(count=2)
    ] = 0
    missing: Annotated[
        int, AppliesWhen(format="xml") | AppliesWhen(format=("parquet", "xml"))
    ] = 0
    apart: Annotated[
        int,
        AppliesWhen(format="csv") | AppliesWhen(format="parquet"),
        AppliesWhen(format="parquet"),
    ] = 0


def test_check_refuses_what_any_alternative_cannot_follow_once():
    with pytest.raises(ModelError) as refused:
        check(BrokenEither)

    finite = "has no fixed set of values (a boolean, an Enum or a Literal)"
    taken = 'never takes "xml"; it takes "csv", "parquet"'
    assert refused.value.problems == (
        "unknown: its rule names 'nope', which is no other setting of its model",
        f"counted: its rule names 'count', which {finite}",
        f"missing: its rule names 'format', which {taken}",
        "apart: its conditions on 'format' never hold together",
    )


class AroundEither(BaseModel):
    a: Annotated[bool, AppliesWhen(c=True) | AppliesWhen(b=True)] = True
    b: Annotated[bool, AppliesWhen(a=True)] = True
    c: bool = True


def test_check_refuses_a_circle_through_an_alternative():
    with pytest.raises(ModelError) as refused:
        check(AroundEither)

    assert refused.value.problems == (
        "a: its rule depends on itself in a circle: a -> b -> a",
    )


# What check refuses.
class Broken(BaseModel):
    format: Literal["csv", "parquet"] = "csv"
    count: int = 0
    made: bool = Field(default_factory=lambda: True)
    opaque: bool = object()  # type: ignore[assignment]
    raw: bytes = b"\xff"
    path_read: bool = Field(default=False, validation_alias=AliasPath("deep", "flag"))
    required: Annotated[int, AppliesWhen(format="csv")]
    unknown: Annotated[int, AppliesWhen(nope=1)] = 0
    itself: Annotated[int, AppliesWhen(itself=1)] = 0
    counted: Annotated[int, AppliesWhen(count=1)] = 0
    factory: Annotated[int, AppliesWhen(made=True)] = 0
    unwritable: Annotated[int, AppliesWhen(opaque=True)] = 0
    unwritten: Annotated[int, AppliesWhen(raw="x")] = 0
    missing: Annotated[int, AppliesWhen(format=("csv", "xml"))] = 0
    through: Annotated[int, AppliesWhen(path_read=True)] = 0
    pathed: Annotated[int, AppliesWhen(format="csv")] = Field(
        0, validation_alias=AliasPath("p", 0)
    )
    disjoint: Annotated[
        int, AppliesWhen(format="csv"), AppliesWhen(format="parquet")
    ] = 0


class SecretControls(BaseModel):
    required: Secret[bool]
    defaulted: Secret[bool] = Secret[bool](secret_value=False)
    optional: Secret[Literal["a", "b"]] | None = None
    a: Annotated[int, AppliesWhen(required=True)] = 0
    b: Annotated[int, AppliesWhen(defaulted=True)] = 0
    c: Annotated[int, AppliesWhen(optional="a")] = 0


def test_check_refuses_a_rule_that_names_a_secret_setting():
    with pytest.raises(ModelError) as refused:
        check(SecretControls)

    secret = "is secret, and a rule would state its value"
    assert refused.value.problems == (
        f"a: its rule names 'required', which {secret}",
        f"b: its rule names 'defaulted', which {secret}",
        f"c: its rule names 'optional', which {secret}",
    )


class Circle(BaseModel):
    a: Annotated[bool, AppliesWhen(b=True)] = True
    b: Annotated[bool, AppliesWhen(a=True)] = True
    c: Annotated[bool, AppliesWhen(e=True)] = True
    d: Annotated[bool, AppliesWhen(c=True)] = True
    e: Annotated[bool, AppliesWhen(d=True)] = True
    f: Annotated[bool, AppliesWhen(a=True)] = True


class HoldsCircle(BaseModel):
    circle: Circle | None = None


def test_check_refuses_each_rule_that_cannot_be_followed():
    with pytest.raises(ModelError) as refused:
        check(Broken)

    finite = "has no fixed set of values (a boolean, an Enum or a Literal)"
    unstated = "has a default the schema cannot state (a factory, or no JSON value)"
    taken = 'never takes "xml"; it takes "csv", "parquet"'
    assert refused.value.problems == (
        "required: it has a rule, so it needs a default",
        "unknown: its rule names 'nope', which is no other setting of its model",
        "itself: its rule names 'itself', which is no other setting of its model",
        f"counted: its rule names 'count', which {finite}",
        f"factory: its rule names 'made', which {unstated}",
        f"unwritable: its rule names 'opaque', which {unstated}",
        f"unwritten: its rule names 'raw', which {finite}",
        f"missing: its rule names 'format', which {taken}",
        "through: its rule names 'path_read', which is read through an alias path",
        "pathed: a rule cannot reach a setting read through an alias path",
        "disjoint: its conditions on 'format' never hold together",
    )


class Ring(BaseModel):
    c: Annotated[bool, AppliesWhen(e=True)] = True
    d: Annotated[bool, AppliesWhen(c=True)] = True
    e: Annotated[bool, AppliesWhen(d=True)] = True


@pytest.mark.parametrize(
    ("model", "problem"),
    [
        (HoldsCircle, "circle.a: its rule depends on itself in a circle: a -> b -> a"),
        (Ring, "c: its rule depends on itself in a circle: c -> e -> d -> c"),
    ],
)
def test_check_refuses_rules_that_depend_on_each_other_in_a_circle(model, problem):
    with pytest.raises(ModelError) as refused:
        check(model)

    assert refused.value.problems == (problem,)


class NumberDefault(BaseModel):
    compressed: bool = 1  # type: ignore[assignment]
    codec: Annotated[str, AppliesWhen(compressed=True)] = "zstd"


class ValidatedDefault(BaseModel):
    compressed: bool = Field("yes", validate_default=True)
    codec: Annotated[str, AppliesWhen(compressed=True)] = "zstd"


class UnlistedDefault(BaseModel):
    format: Literal["csv", "parquet"] = "xml"  # type: ignore[assignment]
    level: Annotated[int, AppliesWhen(format="parquet")] = 5


@pytest.mark.parametrize(
    ("model", "default"),
    [(NumberDefault, "1"), (ValidatedDefault, '"yes"'), (UnlistedDefault, '"xml"')],
)
def test_check_refuses_a_rule_whose_setting_has_a_default_none_of_its_values(
    model, default
):
    with pytest.raises(ModelError) as refused:
        check(model)

    [problem] = refused.value.problems
    assert problem.endswith(
        f", which has a default that is none of its values: {default}"
    )


def _lower_text(value: object) -> object:
    return value.lower() if isinstance(value, str) else value


class BeforeMetaControl(BaseModel):
    mode: Annotated[Literal["a", "b"], BeforeValidator(_lower_text)] = "a"
    b_only: Annotated[int, AppliesWhen(mode="b")] = 0


class AfterMetaControl(BaseModel):
    mode: Annotated[Literal["a", "b"], AfterValidator(lambda _v: "a")] = "a"
    b_only: Annotated[int, AppliesWhen(mode="b")] = 0


class FieldValidatorControl(BaseModel):
    mode: Literal["a", "b"] = "a"
    b_only: Annotated[int, AppliesWhen(mode="b")] = 0

    @field_validator("mode", mode="before")
    @classmethod
    def normalise(cls, value: object, info: ValidationInfo) -> object:
        assert info.field_name == "mode"
        return _lower_text(value)


class ModelBeforeControl(BaseModel):
    mode: Literal["a", "b"] = "a"
    b_only: Annotated[int, AppliesWhen(mode="b")] = 0

    @model_validator(mode="before")
    @classmethod
    def normalise(cls, data: object) -> object:
        if isinstance(data, dict) and data.get("mode") == "BOOM":
            msg = "bad mode"
            raise ValueError(msg)
        if isinstance(data, dict) and isinstance(data.get("mode"), str):
            return {**data, "mode": data["mode"].lower()}
        return data


class ModelAfterControl(BaseModel):
    mode: Literal["a", "b"] = "a"
    b_only: Annotated[int, AppliesWhen(mode="b")] = 0

    @model_validator(mode="after")
    def force_a(self) -> "ModelAfterControl":
        self.mode = "a"
        return self


class RecursiveValidatorControl(BaseModel):
    mode: Annotated[Literal["a", "b"], BeforeValidator(_lower_text)] = "a"
    b_only: Annotated[int, AppliesWhen(mode="b")] = 0
    child: "RecursiveValidatorControl | None" = None


class AliasedFieldValidatorControl(BaseModel):
    mode: Literal["a", "b"] = Field(default="a", alias="m")
    b_only: Annotated[int, AppliesWhen(mode="b")] = 0

    @field_validator("mode", mode="before")
    @classmethod
    def lower(cls, value: object) -> object:
        return value.lower() if isinstance(value, str) else value


class CrossFieldValidatorControl(BaseModel):
    prefix: Literal["a", "b"] = "a"
    mode: Literal["a", "b"] = "b"
    b_only: Annotated[int, AppliesWhen(mode="b")] = 0

    @field_validator("mode", mode="before")
    @classmethod
    def from_prefix(cls, value: object, info: ValidationInfo) -> object:
        return info.data.get("prefix", value)


class FailingAfterDropControl(BaseModel):
    mode: Literal["a", "b"] = "a"
    b_only: Annotated[int, AppliesWhen(mode="b")] = 0

    @model_validator(mode="after")
    def require_b_only(self) -> "FailingAfterDropControl":
        if self.b_only == 0:
            msg = "b_only cannot be zero"
            raise ValueError(msg)
        self.mode = "a"
        return self


class NestedAfterControl(BaseModel):
    inner: ModelAfterControl = Field(default_factory=ModelAfterControl)


@pytest.mark.parametrize(
    ("model", "given"),
    [
        (BeforeMetaControl, {"mode": "A", "b_only": 99}),
        (BeforeMetaControl, {"mode": "A", "b_only": "bad"}),
        (AfterMetaControl, {"mode": "b", "b_only": 99}),
        (FieldValidatorControl, {"mode": "A", "b_only": 99}),
        (ModelBeforeControl, {"mode": "A", "b_only": 99}),
        (ModelAfterControl, {"mode": "b", "b_only": 99}),
        (RecursiveValidatorControl, {"mode": "A", "b_only": 99}),
        (CrossFieldValidatorControl, {"prefix": "a", "mode": "b", "b_only": 99}),
    ],
)
def test_validators_on_a_control_decide_its_rules(model, given):
    built = build(model, given)

    assert built.settings.mode == "a"
    assert built.settings.b_only == 0
    assert built.notices == (Notice(("b_only",), ("mode",), ("b",), "a"),)


def test_aliased_field_validator_on_a_control_decides_its_rules():
    built = build(AliasedFieldValidatorControl, {"m": "A", "b_only": 99})

    assert built.settings.mode == "a"
    assert built.settings.b_only == 0
    assert built.notices == (Notice(("b_only",), ("m",), ("b",), "a"),)


def test_a_failing_before_model_validator_falls_through_to_input_error():
    with pytest.raises(InputError):
        build(ModelBeforeControl, {"mode": "BOOM", "b_only": 99})


def test_a_model_validator_failing_after_post_validation_drop_raises_input_error():
    with pytest.raises(InputError):
        build(FailingAfterDropControl, {"mode": "b", "b_only": 99})


def test_after_model_validator_on_nested_model_drops_disallowed_settings():
    built = build(NestedAfterControl, {"inner": {"mode": "b", "b_only": 99}})

    assert built.settings.inner.mode == "a"
    assert built.settings.inner.b_only == 0
    assert built.notices == (
        Notice(("inner", "b_only"), ("inner", "mode"), ("b",), "a"),
    )


class CrossIndexControl(BaseModel):
    prefix: Literal["a", "b"] = "a"
    mode: Literal["a", "b"] = "b"
    b_only: Annotated[int, AppliesWhen(mode="b")] = 0

    @field_validator("mode", mode="after")
    @classmethod
    def from_prefix(cls, _value: str, info: ValidationInfo) -> str:
        return str(info.data["prefix"])


class MutListBeforeNoRules(BaseModel):
    items: list[int] = []

    @model_validator(mode="before")
    @classmethod
    def append_one(cls, data: object) -> object:
        if isinstance(data, dict) and isinstance(data.get("items"), list):
            data["items"] = [*data["items"], 99]
        return data


class MutBeforeWithRules(BaseModel):
    mode: Literal["a", "b"] = "a"
    b_only: Annotated[int, AppliesWhen(mode="b")] = 0
    items: list[int] = []

    @model_validator(mode="before")
    @classmethod
    def mutate_nested(cls, data: object) -> object:
        if isinstance(data, dict):
            if isinstance(data.get("items"), list):
                data["items"].append(99)
            if isinstance(data.get("mode"), str):
                data["mode"] = data["mode"].lower()
        return data


class ClearedChild(BaseModel):
    runs: int = 0
    mode: Literal["a", "b"] = "a"
    b_only: Annotated[int, AppliesWhen(mode="b")] = 0

    @model_validator(mode="before")
    @classmethod
    def count_runs(cls, data: object) -> object:
        if isinstance(data, dict):
            return {**data, "runs": int(data.get("runs", 0)) + 1}
        return data


class OuterClearsChild(BaseModel):
    mode: Literal["a", "b"] = "b"
    b_only: Annotated[int, AppliesWhen(mode="b")] = 0
    inner: ClearedChild | None = None

    @model_validator(mode="after")
    def clear_inner(self) -> "OuterClearsChild":
        self.mode = "a"
        self.inner = None
        return self


class ValidatedDefaultControl(BaseModel):
    mode: Annotated[Literal["a", "b"], AfterValidator(lambda _: "a")] = Field(
        default="b", validate_default=True
    )
    b_only: Annotated[int, AppliesWhen(mode="b")] = 0


class JsonOrPythonControl(BaseModel):
    mode: Annotated[Literal["a", "b"], BeforeValidator(_lower_text)] = "a"
    b_only: Annotated[int, AppliesWhen(mode="b")] = 0

    @classmethod
    def __get_pydantic_core_schema__(cls, source, handler):
        """Wrap the generated schema in a json_or_python_schema."""
        inner = handler(source)
        return core_schema.json_or_python_schema(json_schema=inner, python_schema=inner)


class PlainCustomSchemaControl(BaseModel):
    mode: Literal["a", "b"] = "a"
    b_only: Annotated[int, AppliesWhen(mode="b")] = 0

    @classmethod
    def __get_pydantic_core_schema__(cls, _source, _handler):
        """Validate with a plain function lacking nested model-fields."""

        def make(value: object) -> "PlainCustomSchemaControl":
            if isinstance(value, PlainCustomSchemaControl):
                return value
            raw = value if isinstance(value, dict) else {}
            return cls.model_construct(
                mode=str(raw.get("mode", "a")).lower(),
                b_only=int(raw.get("b_only", 0)),
            )

        return core_schema.no_info_plain_validator_function(make)

    @classmethod
    def __get_pydantic_json_schema__(cls, _core_schema, _handler):
        """Return an object JSON schema for the plain-validated model."""
        return {
            "type": "object",
            "properties": {
                "mode": {"type": "string", "enum": ["a", "b"], "default": "a"},
                "b_only": {"type": "integer", "default": 0},
            },
        }


def test_cross_field_indexing_validator_and_validated_default_decide_rules():
    omitted = build(CrossIndexControl, {"prefix": "a", "mode": "b"})
    dropped = build(CrossIndexControl, {"prefix": "a", "mode": "b", "b_only": 99})
    defaulted = build(ValidatedDefaultControl, {"b_only": "bad"})

    assert omitted.settings.mode == "a"
    assert omitted.notices == ()
    assert dropped.settings.b_only == 0
    assert dropped.notices == (Notice(("b_only",), ("mode",), ("b",), "a"),)
    assert defaulted.settings.mode == "a"
    assert defaulted.settings.b_only == 0
    assert defaulted.notices == (Notice(("b_only",), ("mode",), ("b",), "a"),)


def test_before_model_validator_does_not_mutate_given_or_double_run():
    no_rules = build(MutListBeforeNoRules, {"items": [1]})
    given = {"mode": "A", "b_only": 99, "items": [1]}
    with_rules = build(MutBeforeWithRules, given)
    cleared = build(
        OuterClearsChild,
        {"mode": "b", "b_only": 99, "inner": {"mode": "a", "b_only": 1}},
    )

    assert no_rules.settings.items == [1, 99]
    assert given == {"mode": "A", "b_only": 99, "items": [1]}
    assert with_rules.settings.model_dump() == {
        "mode": "a",
        "b_only": 0,
        "items": [1, 99],
    }
    assert with_rules.notices == (Notice(("b_only",), ("mode",), ("b",), "a"),)
    assert cleared.settings.inner is None
    assert cleared.settings.b_only == 0


def test_custom_core_schemas_work_with_rules():
    wrapped = build(JsonOrPythonControl, {"mode": "A", "b_only": "bad"})
    plain = build(PlainCustomSchemaControl, {"mode": "A", "b_only": 99})

    assert wrapped.settings.mode == "a"
    assert wrapped.settings.b_only == 0
    assert plain.settings.mode == "a"
    assert plain.settings.b_only == 0
    assert plain.notices == (Notice(("b_only",), ("mode",), ("b",), "a"),)


class ChainedAfterSync(BaseModel):
    a: bool = False
    b: Annotated[bool, AppliesWhen(a=True)] = True
    c: Annotated[int, AppliesWhen(b=True)] = 1

    @model_validator(mode="after")
    def sync(self) -> "ChainedAfterSync":
        if not self.a:
            self.b = False
        return self


class CrossGetAttrControl(BaseModel):
    prefix: str = "a"
    mode: Literal["a", "b"] = "a"
    b_only: Annotated[int, AppliesWhen(mode="b")] = 1

    @field_validator("mode", mode="after")
    @classmethod
    def use_prefix(cls, value: str, info: ValidationInfo) -> str:
        prefix = info.data.get("prefix")
        assert isinstance(prefix, str)
        return "b" if prefix.upper() == "B" else value


class MutBeforeAndAfter(BaseModel):
    mode: Literal["a", "b"] = "b"
    b_only: Annotated[int, AppliesWhen(mode="b")] = 1
    items: list[int] = []

    @model_validator(mode="before")
    @classmethod
    def append_one(cls, data: object) -> object:
        if isinstance(data, dict) and isinstance(data.get("items"), list):
            data["items"].append(99)
        return data

    @model_validator(mode="after")
    def force_a(self) -> "MutBeforeAndAfter":
        self.mode = "a"
        return self


def test_chained_after_validator_drops_dependent_when_inactive_control_was_synced():
    omitted = build(ChainedAfterSync, {"a": False, "c": 5})
    given_b = build(ChainedAfterSync, {"a": False, "b": True, "c": 5})

    assert omitted.settings == ChainedAfterSync(a=False, b=False, c=1)
    assert omitted.notices == (Notice(("c",), ("b",), (True,), value=False),)
    assert given_b.settings == ChainedAfterSync(a=False, b=False, c=1)
    assert given_b.notices == (
        Notice(("b",), ("a",), (True,), value=False),
        Notice(("c",), ("b",), (True,), value=False),
    )


def test_cross_field_with_info_validator_keeps_valid_setting_and_does_not_crash():
    kept = build(CrossGetAttrControl, {"prefix": "B", "mode": "a", "b_only": 9})

    assert kept.settings == CrossGetAttrControl(prefix="B", mode="b", b_only=9)
    assert kept.notices == ()


def test_mutating_before_and_after_validators_do_not_mutate_given_or_double_apply():
    given = {"mode": "b", "b_only": 5, "items": [1]}
    built = build(MutBeforeAndAfter, given)

    assert given == {"mode": "b", "b_only": 5, "items": [1]}
    assert built.settings.mode == "a"
    assert built.settings.b_only == 1
    assert built.settings.items == [1, 99]
    assert built.notices == (Notice(("b_only",), ("mode",), ("b",), "a"),)


def _read_prefix_attr(value: object, info: ValidationInfo) -> object:
    prefix = info.data.get("prefix")
    assert isinstance(prefix, str)
    return prefix.lower() if prefix.lower() in {"a", "b"} else value


type SharedInfoMode = Annotated[Literal["a", "b"], BeforeValidator(_read_prefix_attr)]


class ReusedTypeAliasInfo(BaseModel):
    prefix: str = "a"
    mode1: SharedInfoMode = "a"
    mode2: SharedInfoMode = "a"
    b_only: Annotated[int, AppliesWhen(mode2="b")] = 1


class InfoConfigControl(BaseModel):
    model_config = ConfigDict(title="CustomTitle")

    mode: Literal["a", "b"] = "a"
    b_only: Annotated[int, AppliesWhen(mode="b")] = 0

    @model_validator(mode="before")
    @classmethod
    def check_before_config(cls, data: object, info: ValidationInfo) -> object:
        assert info.config is not None
        assert info.config["title"] == "CustomTitle"
        return data

    @field_validator("mode", mode="before")
    @classmethod
    def check_field_config(cls, value: object, info: ValidationInfo) -> object:
        assert info.config is not None
        assert info.config["title"] == "CustomTitle"
        return value.lower() if isinstance(value, str) else value


class ArbitraryLeafModel(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    lock: object = None
    mapping: dict[str, int] = {}
    items: list[int] = []
    tags: set[int] = set()
    raw: bytearray = bytearray()
    pair: tuple[list[int], int] = ([], 0)


def test_reused_type_alias_with_info_and_validator_config_work():
    reused = build(
        ReusedTypeAliasInfo, {"prefix": "B", "mode1": "a", "mode2": "a", "b_only": 7}
    )
    configured = build(InfoConfigControl, {"mode": "A", "b_only": 3})

    assert reused.settings.mode2 == "b"
    assert reused.settings.b_only == 7
    assert reused.notices == ()
    assert configured.settings.mode == "a"
    assert configured.settings.b_only == 0
    assert configured.notices == (Notice(("b_only",), ("mode",), ("b",), "a"),)


def test_clone_preserves_mapping_proxy_and_arbitrary_leaf_objects():
    lock = threading.Lock()
    shared = [1]
    given = {
        "lock": lock,
        "mapping": types.MappingProxyType({"k": 1}),
        "items": shared,
        "tags": {1, 2},
        "raw": bytearray(b"hi"),
        "pair": (shared, 2),
    }
    built = build(ArbitraryLeafModel, given)

    assert built.settings.lock is lock
    assert built.settings.mapping == {"k": 1}
    assert built.settings.items == [1]
    assert built.settings.tags == {1, 2}
    assert built.settings.raw == bytearray(b"hi")
    assert built.settings.pair == ([1], 2)
    with pytest.raises(InputError):
        build(InfoConfigControl, {"mode": lock})


class ArbitraryLeavesBesideARule(ArbitraryLeafModel):
    mode: Literal["a", "b"] = "a"
    b_only: Annotated[int, AppliesWhen(mode="b")] = 0


def test_the_copy_read_where_a_rule_is_judged_shares_what_is_no_container():
    lock = threading.Lock()
    shared = [1]
    given = {
        "lock": lock,
        "mapping": types.MappingProxyType({"k": 1}),
        "items": shared,
        "tags": {1, 2},
        "raw": bytearray(b"hi"),
        "pair": (shared, 2),
        "mode": "b",
        "b_only": 3,
    }

    built = build(ArbitraryLeavesBesideARule, given)

    assert built.settings.lock is lock
    assert built.settings.mapping == {"k": 1}
    assert built.settings.items == [1]
    assert built.settings.tags == {1, 2}
    assert built.settings.raw == bytearray(b"hi")
    assert built.settings.pair == ([1], 2)
    assert built.settings.b_only == 3
    assert given["items"] is shared


def test_list_valued_schema_type_in_control_does_not_crash():
    class ListTypeControls(BaseModel):
        str_or_null: Annotated[
            str | None, WithJsonSchema({"type": ["string", "null"]})
        ] = None
        bool_or_null: Annotated[
            bool | None, WithJsonSchema({"type": ["boolean", "null"]})
        ] = None
        empty_type: Annotated[object, WithJsonSchema({"type": []})] = None
        gated_str: Annotated[int, AppliesWhen(str_or_null="a")] = 0
        gated_bool: Annotated[int, AppliesWhen(bool_or_null=True)] = 0
        gated_empty: Annotated[int, AppliesWhen(empty_type=None)] = 0

    with pytest.raises(ModelError) as refused:
        check(ListTypeControls)

    finite = "has no fixed set of values (a boolean, an Enum or a Literal)"
    assert refused.value.problems == (
        f"gated_str: its rule names 'str_or_null', which {finite}",
        f"gated_empty: its rule names 'empty_type', which {finite}",
    )

    class BoolListControl(BaseModel):
        flag: Annotated[bool | None, WithJsonSchema({"type": ["boolean", "null"]})] = (
            None
        )
        gated: Annotated[int, AppliesWhen(flag=True)] = 0

    check(BoolListControl)
    assert apply(BoolListControl, {"flag": False, "gated": 3}) == (
        {"flag": False},
        [Notice(("gated",), ("flag",), (True,), value=False)],
    )


class DecControl(enum.Enum):
    ONE = Decimal("1.5")
    TWO = Decimal("2.5")


class PathControl(enum.Enum):
    A = Path("/a")
    B = Path("/b")


class BytesControl(enum.Enum):
    A = b"a"
    B = b"b"


class InfControl(enum.Enum):
    FINITE = 1.5
    INFINITE = float("inf")


type DecAlias = DecControl
NewDec = NewType("NewDec", DecControl)
type CyclicBoolControl = bool | CyclicBoolControl
type OptControl[T] = T | None
type MutualCtrlA = MutualCtrlB | MutualCtrlC
type MutualCtrlB = MutualCtrlA | Literal["a"]
type MutualCtrlC = MutualCtrlA | Literal["b"]
type MutualDecA = MutualDecB | MutualDecC
type MutualDecB = MutualDecA | Literal["a"]
type MutualDecC = MutualDecA | DecControl
type RuleDag0 = Literal["a"]
type RuleDag1 = RuleDag0 | Annotated[RuleDag0, "m1"]
type RuleDag2 = RuleDag1 | Annotated[RuleDag1, "m2"]
type RuleDag3 = RuleDag2 | Annotated[RuleDag2, "m3"]
type RuleDag4 = RuleDag3 | Annotated[RuleDag3, "m4"]
type RuleDag5 = RuleDag4 | Annotated[RuleDag4, "m5"]
type RuleDag6 = RuleDag5 | Annotated[RuleDag5, "m6"]
type RuleDag7 = RuleDag6 | Annotated[RuleDag6, "m7"]
type RuleClique1 = RuleClique2 | RuleClique3 | RuleClique4 | RuleClique5 | Literal["a"]
type RuleClique2 = RuleClique1 | RuleClique3 | RuleClique4 | RuleClique5 | Literal["a"]
type RuleClique3 = RuleClique1 | RuleClique2 | RuleClique4 | RuleClique5 | Literal["a"]
type RuleClique4 = RuleClique1 | RuleClique2 | RuleClique3 | RuleClique5 | Literal["a"]
type RuleClique5 = RuleClique1 | RuleClique2 | RuleClique3 | RuleClique4 | Literal["a"]


_UNHASH_META = {"a": 1}
type RootDag0[T] = T
type RootDag1[T] = (
    RootDag0[T] | RootDag0[RootModel[Annotated[Literal["a"], _UNHASH_META]]]
)
type RootDag2[T] = (
    RootDag1[T] | RootDag1[RootModel[Annotated[Literal["a"], _UNHASH_META]]]
)
type RootDag3[T] = (
    RootDag2[T] | RootDag2[RootModel[Annotated[Literal["a"], _UNHASH_META]]]
)
type RootDag4[T] = (
    RootDag3[T] | RootDag3[RootModel[Annotated[Literal["a"], _UNHASH_META]]]
)
type RootDag5[T] = (
    RootDag4[T] | RootDag4[RootModel[Annotated[Literal["a"], _UNHASH_META]]]
)
type RootDag6[T] = (
    RootDag5[T] | RootDag5[RootModel[Annotated[Literal["a"], _UNHASH_META]]]
)
type RootDag7[T] = (
    RootDag6[T] | RootDag6[RootModel[Annotated[Literal["a"], _UNHASH_META]]]
)
type RootDag8[T] = (
    RootDag7[T] | RootDag7[RootModel[Annotated[Literal["a"], _UNHASH_META]]]
)


class DecRootControl(RootModel[DecControl]):
    pass


class SelfRootControl(RootModel["SelfRootControl | Literal['a']"]):
    pass


def test_enum_and_literal_controls_with_non_json_scalar_values_are_refused():
    class BadControls(BaseModel):
        dec: DecControl = DecControl.ONE
        path: PathControl = PathControl.A
        raw: BytesControl = BytesControl.A
        inf: InfControl = InfControl.FINITE
        lit_bytes: Literal[b"a", b"b"] = b"a"
        lit_dec: Literal[DecControl.ONE] = DecControl.ONE
        opt_dec: DecControl | None = None
        alias_dec: DecAlias = DecControl.ONE
        nested_opt_dec: OptControl[OptControl[DecControl]] = None
        mutual_dec: MutualDecA = "a"
        dag_dec: RuleDag7 | DecAlias = "a"
        clique_dec: RuleClique1 | DecAlias = "a"
        root_dec: DecRootControl = DecRootControl(DecControl.ONE)
        unhash_root_dag: RootDag8[Literal["a"]] | RootDag0[DecAlias] = "a"
        new_dec: NewDec = NewDec(DecControl.ONE)
        schema_arr: Annotated[object, WithJsonSchema({"enum": [[1, 2], [3, 4]]})] = [
            1,
            2,
        ]
        a: Annotated[int, AppliesWhen(dec="2.5")] = 0
        b: Annotated[int, AppliesWhen(path="/b")] = 0
        c: Annotated[int, AppliesWhen(raw="b")] = 0
        d: Annotated[int, AppliesWhen(inf=1.5)] = 0
        e: Annotated[int, AppliesWhen(lit_bytes="b")] = 0
        f: Annotated[int, AppliesWhen(lit_dec="1.5")] = 0
        g: Annotated[int, AppliesWhen(opt_dec="1.5")] = 0
        h: Annotated[int, AppliesWhen(alias_dec="1.5")] = 0
        k: Annotated[int, AppliesWhen(nested_opt_dec="1.5")] = 0
        m: Annotated[int, AppliesWhen(mutual_dec="1.5")] = 0
        n: Annotated[int, AppliesWhen(dag_dec="1.5")] = 0
        o: Annotated[int, AppliesWhen(clique_dec="1.5")] = 0
        p: Annotated[int, AppliesWhen(root_dec="1.5")] = 0
        q: Annotated[int, AppliesWhen(unhash_root_dag="1.5")] = 0
        i: Annotated[int, AppliesWhen(new_dec="1.5")] = 0
        j: Annotated[int, AppliesWhen(schema_arr="x")] = 0

    with pytest.raises(ModelError) as refused:
        check(BadControls)

    names = [p.split(":", 1)[0] for p in refused.value.problems]
    assert names == [
        "a",
        "b",
        "c",
        "d",
        "e",
        "f",
        "g",
        "h",
        "k",
        "m",
        "n",
        "o",
        "p",
        "q",
        "i",
        "j",
    ]
    assert all("cannot match" in p for p in refused.value.problems)


def test_cyclic_bool_alias_control_passes_check():
    class CyclicCtrlHost(BaseModel):
        flag: CyclicBoolControl = False
        mutual: MutualCtrlA = "a"
        self_root: SelfRootControl = SelfRootControl("a")
        gated: Annotated[int, AppliesWhen(flag=True)] = 0
        gated_mutual: Annotated[int, AppliesWhen(mutual="b")] = 0
        gated_root: Annotated[int, AppliesWhen(self_root="a")] = 0

    check(CyclicCtrlHost)


@pytest.mark.parametrize("model", [ModelBeforeControl, InfoConfigControl])
def test_an_invalid_value_behind_a_control_only_a_validator_reads_is_refused(model):
    with pytest.raises(InputError) as refused:
        build(model, {"mode": "A", "b_only": "bad"})

    assert [(each.path, each.kind) for each in refused.value.problems] == [
        (("b_only",), "int_parsing")
    ]


RUNS: collections.Counter[str] = collections.Counter()


class PresetBefore(BaseModel):
    preset: Literal["slow", "fast"] = "slow"
    mode: Literal["a", "b"] = "a"
    b_only: Annotated[int, AppliesWhen(mode="b")] = 0

    @model_validator(mode="before")
    @classmethod
    def from_preset(cls, data: object) -> object:
        RUNS["before"] += 1
        if isinstance(data, dict) and data.get("preset") == "fast":
            return {**data, "mode": "b"}
        return data

    @field_validator("mode")
    @classmethod
    def seen(cls, value: str) -> str:
        RUNS["field"] += 1
        return value

    @model_validator(mode="after")
    def counted(self) -> "PresetBefore":
        RUNS["after"] += 1
        return self


class PresetAfter(BaseModel):
    preset: Literal["slow", "fast"] = "slow"
    mode: Literal["a", "b"] = "a"
    b_only: Annotated[int, AppliesWhen(mode="b")] = 0

    @model_validator(mode="after")
    def from_preset(self) -> "PresetAfter":
        if self.preset == "fast":
            self.mode = "b"
        return self


@pytest.mark.parametrize("model", [PresetBefore, PresetAfter])
def test_a_setting_a_validator_makes_count_is_kept(model):
    built = build(model, {"preset": "fast", "b_only": 5})

    assert (built.settings.mode, built.settings.b_only) == ("b", 5)
    assert built.notices == ()


def test_validators_run_once_where_they_change_no_setting_a_rule_reads():
    RUNS.clear()

    built = build(PresetBefore, {"mode": "a", "b_only": 5})

    assert built.notices == (Notice(("b_only",), ("mode",), ("b",), "a"),)
    assert RUNS == {"before": 1, "field": 1, "after": 1}


def _first_of(value: object, info: ValidationInfo) -> object:
    return info.data.get("prefix", value)


class InfoMetaControl(BaseModel):
    prefix: Literal["a", "b"] = "a"
    mode: Annotated[Literal["a", "b"], BeforeValidator(_first_of)] = "a"
    b_only: Annotated[int, AppliesWhen(mode="b")] = 0


def test_a_control_whose_own_validator_reads_the_other_fields_is_read_without_it():
    dropped = build(InfoMetaControl, {"prefix": "a", "mode": "a", "b_only": "bad"})
    kept = build(InfoMetaControl, {"prefix": "b", "mode": "a", "b_only": 7})

    assert dropped.settings.b_only == 0
    assert dropped.notices == (Notice(("b_only",), ("mode",), ("b",), "a"),)
    assert (kept.settings.mode, kept.settings.b_only) == ("b", 7)
    assert kept.notices == ()


class FlippedByItsDependent(BaseModel):
    mode: Literal["a", "b"] = "b"
    b_only: Annotated[int, AppliesWhen(mode="b")] = 0

    @model_validator(mode="after")
    def flip(self) -> "FlippedByItsDependent":
        self.mode = "a" if self.b_only else "b"
        return self


def test_rules_that_never_come_to_rest_are_refused():
    with pytest.raises(InputError) as refused:
        build(FlippedByItsDependent, {"b_only": 5})

    assert refused.value.problems == (
        Problem(("b_only",), "rules_unsettled", validation.UNSETTLED),
    )


class Endpoint(BaseModel):
    name: str = "localhost"


class RestoredNested(BaseModel):
    preset: Literal["slow", "fast"] = "slow"
    mode: Literal["a", "b"] = "a"
    b_only: Annotated[Endpoint, AppliesWhen(mode="b")] = Endpoint()

    @model_validator(mode="before")
    @classmethod
    def from_preset(cls, data: object) -> object:
        if isinstance(data, dict) and data.get("preset") == "fast":
            return {**data, "mode": "b"}
        return data


def test_a_setting_put_back_is_checked_against_the_description():
    with pytest.raises(InputError) as refused:
        build(RestoredNested, {"preset": "fast", "b_only": {"nmae": "x"}})

    assert [(each.path, each.kind) for each in refused.value.problems] == [
        (("b_only", "nmae"), "unknown_key")
    ]


class NeedsItsDependent(BaseModel):
    preset: Literal["slow", "fast"] = "slow"
    mode: Literal["a", "b"] = "a"
    b_only: Annotated[int, AppliesWhen(mode="b")] = 0

    @model_validator(mode="before")
    @classmethod
    def from_preset(cls, data: object) -> object:
        if isinstance(data, dict) and data.get("preset") == "fast":
            return {**data, "mode": "b"}
        return data

    @model_validator(mode="after")
    def needs(self) -> "NeedsItsDependent":
        if self.mode == "b" and self.b_only == 0:
            msg = "mode b needs b_only"
            raise ValueError(msg)
        return self


def test_a_first_validation_that_fails_is_tried_with_nothing_dropped():
    built = build(NeedsItsDependent, {"preset": "fast", "b_only": 5})

    assert (built.settings.mode, built.settings.b_only) == ("b", 5)
    assert built.notices == ()
    with pytest.raises(InputError, match="mode b needs b_only"):
        build(NeedsItsDependent, {"preset": "fast", "b_only": 0})


class AnyBesideARule(BaseModel):
    mode: Literal["a", "b"] = "a"
    b_only: Annotated[int, AppliesWhen(mode="b")] = 0
    data: Any = None


def test_a_value_too_deep_to_copy_is_refused_where_a_rule_is_judged():
    deep: list[object] = []
    for _ in range(sys.getrecursionlimit()):
        deep = [deep]

    with pytest.raises(InputError) as refused:
        build(AnyBesideARule, {"mode": "b", "b_only": 5, "data": deep})

    assert refused.value.problems == (
        Problem((), "recursion_depth_exceeded", validation.TOO_DEEP),
    )
    assert build(AnyBesideARule, {"data": [[[1]]]}).settings.data == [[[1]]]


class ImpliedByItsDependent(BaseModel):
    remote: bool = False
    port: Annotated[int, AppliesWhen(remote=True)] = 22

    @model_validator(mode="before")
    @classmethod
    def implied(cls, data: object) -> object:
        if isinstance(data, dict) and "port" in data:
            return {**data, "remote": True}
        return data


def test_a_rule_is_judged_on_the_settings_built_without_the_dropped_value():
    built = build(ImpliedByItsDependent, {"port": 2222})

    assert (built.settings.remote, built.settings.port) == (False, 22)
    dropped = Notice(("port",), ("remote",), (True,), value=False)
    assert built.notices == (dropped,)


def test_given_keeps_its_own_keys_where_no_setting_with_a_rule_is_given():
    given = {"mode": "A", "items": [1]}

    built = build(MutBeforeWithRules, given)

    assert (built.settings.mode, built.settings.items) == ("a", [1, 99])
    assert given["mode"] == "A"


class AddsAKey(BaseModel):
    kind: Literal["plain", "x"] = "plain"
    label: str = ""
    extra: Annotated[int, AppliesWhen(kind="x")] = 0

    @model_validator(mode="before")
    @classmethod
    def labelled(cls, data: object) -> object:
        if isinstance(data, dict):
            data.setdefault("label", str(data.get("kind", "")).upper())
        return data


@pytest.mark.parametrize("given", [{"kind": "plain"}, {"kind": "x", "extra": 2}])
def test_a_validator_that_adds_a_key_adds_none_to_what_was_given(given):
    before = dict(given)

    built = build(AddsAKey, given)

    assert built.settings.label == before["kind"].upper()
    assert given == before
