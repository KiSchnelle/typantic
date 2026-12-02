"""A project's usual values filled into what an AI program gives, as the page fills.

Each case is what the page sends for a form of the project in which the AI's
values were typed: it fills a box from a usual value under the setting's first
key where the setting has a box, sends only what counts, reads a control from
its entry where that control itself counts, else from its default, and sends
a required nested model it goes into as ``{}`` where nothing in it is set.
"""

from enum import IntEnum
from typing import Annotated, Literal

import formtool
import imgtool
import pytest
from pydantic import AliasChoices, AliasPath, BaseModel, Field, Secret

from typantic import AppliesWhen
from typantic.description import describe
from typantic.server.usual import filled, usual_values


class Aliased(BaseModel):
    """Read under two names, the first the one a project's usual value is kept by."""

    width: Annotated[int, Field(validation_alias=AliasChoices("w", "width"))] = 800
    height: Annotated[int, Field(alias="h")] = 600


class Pathed(BaseModel):
    """Settings reached through alias paths alongside text keys."""

    width: Annotated[
        int, Field(validation_alias=AliasChoices("width", AliasPath("size", "width")))
    ] = 800
    tail: Annotated[
        int, Field(validation_alias=AliasChoices("tail", AliasPath("items", -1)))
    ] = 0
    mode: Annotated[
        Literal["a", "b"], Field(validation_alias=AliasPath("cfg", "mode"))
    ] = "a"
    extra: Annotated[int, AppliesWhen(mode="a")] = 1


class Swapped(BaseModel):
    """Field aliases swapped with another field's name."""

    a: Annotated[int, Field(alias="x")] = 1
    b: Annotated[int, Field(alias="a")] = 2


class PathSwapped(BaseModel):
    """Another setting reads a field's Python name as an AliasPath first step."""

    a: Annotated[Literal["p", "q"], Field(alias="x")] = "p"
    b: Annotated[int, Field(validation_alias=AliasPath("a", "b"))] = 2
    c: Annotated[int, AppliesWhen(a="p")] = 3


class Chained(BaseModel):
    """Chained AppliesWhen rules where an inactive control falls back to its default."""

    fmt: Literal["png", "svg"] = "png"
    compress: Annotated[bool, AppliesWhen(fmt="png")] = True
    c_on: Annotated[int, AppliesWhen(compress=False)] = 1
    c_off: Annotated[int, AppliesWhen(compress=True)] = 2


class Ruled(BaseModel):
    """A setting that counts only with a control that is required."""

    mode: Literal["a", "b"]
    extra: Annotated[int, AppliesWhen(mode="a")] = 1


class Host(BaseModel):
    """A host, by default the machine itself."""

    host: str = "127.0.0.1"


class Link(BaseModel):
    """A link to a host it needs, and a note."""

    to: Host
    note: str = ""


class Linked(BaseModel):
    """Links the form goes into: one needed, two that may be nothing, one ruled."""

    link: Link
    spare: Link | None = None
    either: Link | None
    mode: Literal["a", "b"] = "b"
    ruled: Annotated[Link | None, AppliesWhen(mode="a")] = None


class Level(IntEnum):
    """Numeric enum control."""

    ONE = 1
    TWO = 2


class Coerced(BaseModel):
    """Rules controlled by bool, IntEnum, Literal, and non-finite fallback."""

    flag: bool = False
    on_flag: Annotated[int, AppliesWhen(flag=True)] = 1
    off_flag: Annotated[int, AppliesWhen(flag=False)] = 2
    level: Level = Level.ONE
    at_two: Annotated[int, AppliesWhen(level=2)] = 3
    at_one: Annotated[int, AppliesWhen(level=1)] = 4
    exact_bool: Literal[True, False] = False
    when_true: Annotated[int, AppliesWhen(exact_bool=True)] = 5
    maybe: bool | None = None
    when_null: Annotated[int, AppliesWhen(maybe=None)] = 6
    when_maybe: Annotated[int, AppliesWhen(maybe=True)] = 7
    only: Literal["only"] = "only"
    when_only: Annotated[int, AppliesWhen(only="only")] = 8
    choice: Literal["a", "b"] = "a"
    when_b: Annotated[int, AppliesWhen(choice="b")] = 9
    count: int = 1
    when_count: Annotated[int, AppliesWhen(count=2)] = 10


class SharedControl(BaseModel):
    """Nested model shared between a non-secret field and a Secret wrapper."""

    mode: Literal["a", "b"] = "a"
    nested: Annotated[Host, AppliesWhen(mode="b")] = Field(default_factory=Host)
    gated: Annotated[Host, AppliesWhen(mode="b")]


class WithSecretShare(BaseModel):
    """Holds SharedControl both openly and wrapped in Secret."""

    public: SharedControl
    hidden: Secret[SharedControl] | None = None


RESIZE = describe(imgtool.Resize)
EXPORT = describe(formtool.Export)
LINKED = describe(Linked)
COERCED = describe(Coerced)
SHARED_SECRET = describe(WithSecretShare)


@pytest.mark.parametrize(
    ("description", "usual", "given", "expected", "keys"),
    [
        pytest.param(
            RESIZE,
            {"width": 1024},
            {"folder": "/data/holiday"},
            {"folder": "/data/holiday", "width": 1024},
            ["width"],
            id="a usual value filled",
        ),
        pytest.param(
            RESIZE,
            {"width": 1024},
            {"folder": "/data/holiday", "width": 640},
            {"folder": "/data/holiday", "width": 640},
            [],
            id="the AI's value under the first key wins",
        ),
        pytest.param(
            describe(Aliased),
            {"w": 1024, "h": 768},
            {"width": 640},
            {"width": 640, "h": 768},
            ["h"],
            id="the AI's value under another key wins",
        ),
        pytest.param(
            describe(Aliased),
            {"h": 768},
            {"height": 480},
            {"height": 480},
            [],
            id="the AI's value under the field's name wins",
        ),
        pytest.param(
            describe(imgtool.Upload),
            {"token": "s3cret", "folder": "/data/holiday"},
            {},
            {"folder": "/data/holiday"},
            ["folder"],
            id="a secret is never filled",
        ),
        pytest.param(
            EXPORT,
            {"quality": 80},
            {"picture": "/p.png", "format": "png"},
            {"picture": "/p.png", "format": "png"},
            [],
            id="a usual value that does not count, by the control given",
        ),
        pytest.param(
            EXPORT,
            {"quality": 80},
            {"picture": "/p.png", "format": "jpeg"},
            {"picture": "/p.png", "format": "jpeg", "quality": 80},
            ["quality"],
            id="a usual value that counts, by the control given",
        ),
        pytest.param(
            EXPORT,
            {"format": "svg", "compress": False},
            {"picture": "/p.png"},
            {"picture": "/p.png", "format": "svg"},
            ["format"],
            id="a usual value that does not count, by another usual value",
        ),
        pytest.param(
            EXPORT,
            {"quality": 80},
            {"picture": "/p.png"},
            {"picture": "/p.png"},
            [],
            id="a usual value that does not count, by the control's default",
        ),
        pytest.param(
            EXPORT,
            {"compress": False, "level": 3},
            {"picture": "/p.png", "format": "svg"},
            {"picture": "/p.png", "format": "svg", "level": 3},
            ["level"],
            id="a chain: inactive control falls back to its default",
        ),
        pytest.param(
            describe(Chained),
            {"compress": False, "c_on": 10, "c_off": 20},
            {"fmt": "svg"},
            {"fmt": "svg", "c_off": 20},
            ["c_off"],
            id="inactive control drops phantom dependent and keeps active one",
        ),
        pytest.param(
            describe(Pathed),
            {"width": 100, "tail": 9, "extra": 5},
            {"size": {"width": 500}, "items": [1, 2], "cfg": {"mode": "b"}},
            {"size": {"width": 500}, "items": [1, 2], "cfg": {"mode": "b"}},
            [],
            id="alias path values win over usual values and control AppliesWhen",
        ),
        pytest.param(
            describe(Pathed),
            {"width": 100, "tail": 9, "extra": 5},
            {"size": {}, "items": []},
            {"size": {}, "items": [], "width": 100, "tail": 9, "extra": 5},
            ["width", "tail", "extra"],
            id="absent alias path steps still fill usual values",
        ),
        pytest.param(
            describe(Swapped),
            {"x": 100},
            {"a": 20},
            {"a": 20, "x": 100},
            ["x"],
            id="another setting's alias matching a field name does not shadow usual",
        ),
        pytest.param(
            describe(PathSwapped),
            {"x": "q", "c": 99},
            {"a": {"b": 20}},
            {"a": {"b": 20}, "x": "q"},
            ["x"],
            id="another setting's alias path root does not shadow usual",
        ),
        pytest.param(
            describe(PathSwapped),
            {"c": 99},
            {"a": {"b": 20}},
            {"a": {"b": 20}, "c": 99},
            ["c"],
            id="another setting's alias path root does not confuse AppliesWhen",
        ),
        pytest.param(
            EXPORT,
            {"compress": False, "level": 3},
            {"picture": "/p.png"},
            {"picture": "/p.png", "compress": False},
            ["compress"],
            id="a chain: the first counts, the second does not",
        ),
        pytest.param(
            EXPORT,
            {"quality": 80},
            {"picture": "/p.png", "format": "svg", "quality": 70},
            {"picture": "/p.png", "format": "svg", "quality": 70},
            [],
            id="a value given is never taken out",
        ),
        pytest.param(
            EXPORT,
            {"strip": True},
            {"picture": "/p.png", "format": "svg", "compress": False},
            {"picture": "/p.png", "format": "svg", "compress": False, "strip": True},
            ["strip"],
            id="a usual value that counts by the first of two alternatives",
        ),
        pytest.param(
            EXPORT,
            {"strip": True},
            {"picture": "/p.png", "format": "jpeg"},
            {"picture": "/p.png", "format": "jpeg", "strip": True},
            ["strip"],
            id="a usual value that counts by the second, its control's default",
        ),
        pytest.param(
            EXPORT,
            {"strip": True},
            {"picture": "/p.png", "format": "jpeg", "compress": False},
            {"picture": "/p.png", "format": "jpeg", "compress": False},
            [],
            id="a usual value that counts by neither alternative",
        ),
        pytest.param(
            EXPORT,
            {"effort": 2},
            {"picture": "/p.png"},
            {"picture": "/p.png", "effort": 2},
            ["effort"],
            id="a usual value whose stacked rules both hold",
        ),
        pytest.param(
            EXPORT,
            {"effort": 2},
            {"picture": "/p.png", "compress": False},
            {"picture": "/p.png", "compress": False},
            [],
            id="a usual value whose stacked rules do not both hold",
        ),
        pytest.param(
            describe(Ruled),
            {"extra": 2},
            {},
            {"extra": 2},
            ["extra"],
            id="a control with neither a value nor a default decides nothing",
        ),
        pytest.param(
            describe(formtool.Order),
            {"words": ["b", "a"]},
            {},
            {"words": ["b", "a"]},
            ["words"],
            id="a setting read only through an alias path is never filled",
        ),
        pytest.param(
            describe(formtool.Order),
            {"rule": "upper", "words": ["b", "a"]},
            {},
            {"words": ["b", "a"]},
            ["words"],
            id="a setting that cannot be set is never filled",
        ),
        pytest.param(
            describe(formtool.Fetch),
            {},
            {},
            {"store": {}},
            [],
            id="a required nested model in which nothing is set is sent as {}",
        ),
        pytest.param(
            describe(formtool.Fetch),
            {},
            {"store": {"host": "h"}},
            {"store": {"host": "h"}},
            [],
            id="a required nested model given is sent as given",
        ),
        pytest.param(
            LINKED,
            {},
            {},
            {"link": {"to": {}}},
            [],
            id="a required nested model put as {} is gone into in turn",
        ),
        pytest.param(
            LINKED,
            {},
            {"link": {"note": "n"}},
            {"link": {"note": "n", "to": {}}},
            [],
            id="a required nested model inside one given",
        ),
        pytest.param(
            LINKED,
            {"link": {"note": "u"}},
            {},
            {"link": {"note": "u", "to": {}}},
            ["link"],
            id="a required nested model inside one filled from a usual value",
        ),
        pytest.param(
            LINKED,
            {},
            {"link": {}, "spare": {}, "either": None},
            {"link": {"to": {}}, "spare": {"to": {}}, "either": None},
            [],
            id="inside a nested model that may be nothing, given as an object",
        ),
        pytest.param(
            LINKED,
            {},
            {"link": {"to": {}}, "ruled": {}},
            {"link": {"to": {}}, "ruled": {}},
            [],
            id="nothing inside a nested model that does not count",
        ),
        pytest.param(
            LINKED,
            {},
            {"link": {"to": {}}, "ruled": {}, "mode": "a"},
            {"link": {"to": {}}, "ruled": {"to": {}}, "mode": "a"},
            [],
            id="inside a nested model that counts by its control",
        ),
        pytest.param(
            describe(formtool.Total),
            {},
            [3, 4],
            [3, 4],
            [],
            id="settings that are one value",
        ),
        pytest.param(
            RESIZE,
            {"width": 1024},
            ["/data/holiday"],
            ["/data/holiday"],
            [],
            id="settings that are not an object",
        ),
        pytest.param(
            SHARED_SECRET,
            {},
            {"public": {}},
            {"public": {}},
            [],
            id="shared Secret[Model] preserves default on non-secret nested control",
        ),
        pytest.param(
            COERCED,
            {"on_flag": 10, "off_flag": 20},
            {"flag": "true"},
            {"flag": "true", "on_flag": 10},
            ["on_flag"],
            id="coercible true string on bool control activates matching usual",
        ),
        pytest.param(
            COERCED,
            {"on_flag": 10, "off_flag": 20},
            {"flag": "no"},
            {"flag": "no", "off_flag": 20},
            ["off_flag"],
            id="coercible false string on bool control activates matching usual",
        ),
        pytest.param(
            COERCED,
            {"on_flag": 10, "off_flag": 20},
            {"flag": 1},
            {"flag": 1, "on_flag": 10},
            ["on_flag"],
            id="coercible numeric bool on bool control activates matching usual",
        ),
        pytest.param(
            COERCED,
            {"on_flag": 10, "off_flag": 20},
            {"flag": "typo"},
            {"flag": "typo", "on_flag": 10, "off_flag": 20},
            ["on_flag", "off_flag"],
            id="invalid bool control value decides nothing and keeps usuals",
        ),
        pytest.param(
            COERCED,
            {"at_one": 10, "at_two": 20},
            {"level": "2"},
            {"level": "2", "at_two": 20},
            ["at_two"],
            id="coercible numeric string on IntEnum control evaluates to integer",
        ),
        pytest.param(
            COERCED,
            {"at_one": 10, "at_two": 20},
            {"level": True},
            {"level": True, "at_one": 10},
            ["at_one"],
            id="coercible boolean on numeric enum control evaluates to integer",
        ),
        pytest.param(
            COERCED,
            {"at_one": 10, "at_two": 20},
            {"level": "typo"},
            {"level": "typo", "at_two": 20, "at_one": 10},
            ["at_two", "at_one"],
            id="invalid enum control value decides nothing",
        ),
        pytest.param(
            COERCED,
            {"on_flag": 10, "off_flag": 20},
            {"flag": 2},
            {"flag": 2, "on_flag": 10, "off_flag": 20},
            ["on_flag", "off_flag"],
            id="non-boolean number on bool control decides nothing",
        ),
        pytest.param(
            COERCED,
            {"at_one": 10, "at_two": 20},
            {"level": False},
            {"level": False, "at_two": 20, "at_one": 10},
            ["at_two", "at_one"],
            id="out-of-range bool on numeric enum control decides nothing",
        ),
        pytest.param(
            COERCED,
            {"at_one": 10, "at_two": 20},
            {"level": ""},
            {"level": "", "at_two": 20, "at_one": 10},
            ["at_two", "at_one"],
            id="empty string on numeric enum control decides nothing",
        ),
        pytest.param(
            COERCED,
            {"at_one": 10, "at_two": 20},
            {"level": "true"},
            {"level": "true", "at_two": 20, "at_one": 10},
            ["at_two", "at_one"],
            id="non-numeric JSON string on numeric enum control decides nothing",
        ),
        pytest.param(
            COERCED,
            {"at_one": 10, "at_two": 20},
            {"level": 99},
            {"level": 99, "at_two": 20, "at_one": 10},
            ["at_two", "at_one"],
            id="out-of-range integer on numeric enum control decides nothing",
        ),
        pytest.param(
            COERCED,
            {"when_b": 10},
            {"choice": 0},
            {"choice": 0, "when_b": 10},
            ["when_b"],
            id="zero on string choice control decides nothing",
        ),
        pytest.param(
            COERCED,
            {"when_only": 10},
            {"only": "only"},
            {"only": "only", "when_only": 10},
            ["when_only"],
            id="single-value const control matches its constant",
        ),
        pytest.param(
            COERCED,
            {"when_count": 10},
            {"count": 1},
            {"count": 1},
            [],
            id="non-finite control schema compares given value directly",
        ),
        pytest.param(
            COERCED,
            {"when_true": 10},
            {"exact_bool": 1},
            {"exact_bool": 1, "when_true": 10},
            ["when_true"],
            id="coercible integer on boolean Literal control evaluates to bool",
        ),
        pytest.param(
            COERCED,
            {"when_null": 10, "when_maybe": 20},
            {"maybe": "yes"},
            {"maybe": "yes", "when_maybe": 20},
            ["when_maybe"],
            id="coercible string on optional bool control evaluates to bool",
        ),
        pytest.param(
            COERCED,
            {"when_null": 10, "when_maybe": 20},
            {"maybe": None},
            {"maybe": None, "when_null": 10},
            ["when_null"],
            id="null on optional bool control matches null branch",
        ),
    ],
)
def test_usual_values_fill_what_the_page_would_send(
    description, usual, given, expected, keys
):
    before = repr(given)

    found, filled_keys = filled(description, usual, given)

    assert (found, filled_keys) == (expected, keys)
    assert repr(given) == before


@pytest.mark.parametrize(
    ("description", "usual", "expected"),
    [
        pytest.param(
            EXPORT,
            {"quality": 80, "format": "svg"},
            {"format": "svg", "quality": 80},
            id="every usual value, whether it counts with the defaults or not",
        ),
        pytest.param(
            describe(imgtool.Upload),
            {"token": "s3cret", "folder": "/data/holiday"},
            {"folder": "/data/holiday"},
            id="none at a secret",
        ),
        pytest.param(
            describe(formtool.Order),
            {"rule": "upper", "words": ["b", "a"]},
            {"words": ["b", "a"]},
            id="none at a setting that cannot be set",
        ),
        pytest.param(
            RESIZE,
            {"width": 1024, "colour": "red"},
            {"width": 1024},
            id="none under a key that is no setting's first",
        ),
        pytest.param(
            describe(formtool.Total),
            {"root": [1]},
            {},
            id="none where the settings are one value",
        ),
    ],
)
def test_the_usual_values_a_check_may_fill_are_those_at_settings_with_a_box(
    description, usual, expected
):
    assert usual_values(description, usual) == expected
