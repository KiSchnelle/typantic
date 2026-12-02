"""Each setting gets its option on the command line, or the model is refused."""

import collections
import dataclasses
import math
import warnings
from collections.abc import Callable, Sequence
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Any, Literal, NamedTuple, TypedDict

import pytest
from catalogue import ALL, model_for
from pydantic import (
    AliasPath,
    BaseModel,
    ConfigDict,
    Field,
    RootModel,
    Secret,
    SecretStr,
    WithJsonSchema,
)
from pydantic.json_schema import SkipJsonSchema

from typantic.description import ModelError
from typantic.markers import AppliesWhen, Hint, group
from typantic.options import Default, Option, assign


def options_of(model, **keywords):
    return {option.name: option for option in assign(model, **keywords)}


def kinds_of(model):
    return {name: option.kind for name, option in options_of(model).items()}


def one(annotation, default=..., **field):
    """The option of a model's one setting ``value``."""

    class Holder(BaseModel):
        value: annotation = Field(default, **field)

    return options_of(Holder)["value"]


def refusals(model, **keywords):
    with pytest.raises(ModelError) as refused:
        assign(model, **keywords)
    return refused.value.problems


class Window(BaseModel):
    low: int = 0
    high: int = 1


# The catalogue.
def test_every_catalogue_entry_gets_its_options_or_is_refused():
    entries, options, refused = collections.Counter(), collections.Counter(), {}
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        for entry in ALL:
            try:
                found = assign(model_for(entry))
            except ModelError as error:
                refused[entry.id] = [p.partition(":")[0] for p in error.problems]
                continue
            kinds = {option.kind for option in found}
            options.update(option.kind for option in found)
            if "none" in kinds:
                entries["not settable"] += 1
            elif "json" in kinds:
                entries["one JSON option"] += 1
            else:
                entries["flags"] += 1

    assert entries == {"flags": 261, "one JSON option": 133, "not settable": 1}
    assert options == {
        "text": 200,
        "json": 137,
        "repeated": 52,
        "nested": 28,
        "tuple": 18,
        "switch": 6,
        "none": 1,
    }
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


# Not settable.
def hook():
    return None


@pytest.mark.parametrize(
    ("annotation", "default", "why"),
    [
        (Callable[[], None], hook, "pydantic cannot describe its type"),
        (Callable[[], None] | None, None, "pydantic cannot describe its type"),
        (SkipJsonSchema[int], 1, "pydantic's schema leaves it out"),
    ],
)
def test_a_setting_that_cannot_be_set_has_no_option(annotation, default, why):
    option = one(annotation, default)

    assert option.kind == "none"
    assert option.flag is None
    assert option.places == ()
    assert option.why.startswith(why)


def test_a_setting_read_only_through_an_alias_path_has_no_option():
    option = one(int, 0, validation_alias=AliasPath("deep", 0))

    assert option.kind == "none"
    assert option.why == "it is read only through an alias path"


def test_a_member_that_cannot_be_described_is_left_out_of_a_union():
    option = one(Callable[[], None] | int, 1)

    assert option.kind == "text"
    assert option.places == (option.node,)


# Nested models.
class Fit(BaseModel):
    window: Window | None = None
    crop: Window = Window()
    made: Window = Field(default_factory=Window)
    needed: Window
    fixed: Window = Window(high=5)
    factory: Window = Field(default_factory=lambda: Window(high=5))


def test_a_nested_model_whose_default_sets_nothing_gets_a_flag_per_field():
    options = options_of(Fit)

    assert [(name, o.kind, o.flag, o.path) for name, o in options.items()] == [
        ("window", "nested", "--window", ("window",)),
        ("window.low", "text", "--window-low", ("window", "low")),
        ("window.high", "text", "--window-high", ("window", "high")),
        ("crop", "nested", "--crop", ("crop",)),
        ("crop.low", "text", "--crop-low", ("crop", "low")),
        ("crop.high", "text", "--crop-high", ("crop", "high")),
        ("made", "nested", "--made", ("made",)),
        ("made.low", "text", "--made-low", ("made", "low")),
        ("made.high", "text", "--made-high", ("made", "high")),
        ("needed", "nested", "--needed", ("needed",)),
        ("needed.low", "text", "--needed-low", ("needed", "low")),
        ("needed.high", "text", "--needed-high", ("needed", "high")),
        ("fixed", "json", "--fixed", ("fixed",)),
        ("factory", "json", "--factory", ("factory",)),
    ]
    assert options["window"].default == Default("stated", None)
    assert options["made"].default == Default("computed")
    assert options["needed"].required
    assert options["needed"].default == Default("none")
    assert options["needed.low"].default == Default("stated", 0)


def test_a_nested_model_whose_default_sets_a_value_is_one_value():
    options = options_of(Fit)

    assert options["fixed"].why == "its default holds values its author set"
    assert options["fixed"].default == Default("stated", {"low": 0, "high": 5})
    assert options["factory"].why == "its default is made by a factory"
    assert options["factory"].default == Default("computed")


class Branch(BaseModel):
    size: int = 1
    child: "Branch | None" = None


def test_a_model_that_holds_itself_is_one_value():
    option = options_of(Branch)["child"]

    assert (option.kind, option.why) == ("json", "its model holds itself")


# Boolean pairs, one value, repeated options, tuples and JSON values.
class Mode(BaseModel):
    pass


@pytest.mark.parametrize(
    ("annotation", "default", "kind"),
    [
        (bool, False, "switch"),
        (bool | None, None, "switch"),
        (Literal[True], True, "text"),
        (str, "", "text"),
        (int | None, None, "text"),
        (Literal["png", "jpeg"], "png", "text"),
        (Decimal, Decimal(1), "text"),
        (Path, Path(), "text"),
        (Any, None, "text"),
        (int | str, 0, "text"),
        (list[bool], [], "repeated"),
        (list[int], [], "repeated"),
        (list[int] | None, None, "repeated"),
        (set[str], set(), "repeated"),
        (frozenset[int], frozenset(), "repeated"),
        (collections.deque[int], collections.deque(), "repeated"),
        (Sequence[str], (), "repeated"),
        (tuple[int, ...], (), "repeated"),
        (list[Any], [], "repeated"),
        (tuple[int, int], (0, 0), "tuple"),
        (tuple[int, str] | None, None, "tuple"),
        (tuple[int], (0,), "tuple"),
        (tuple[()], (), "json"),
        (tuple[int, list[int]], (0, []), "json"),
        (list[list[int]], [], "json"),
        (list[Window], [], "json"),
        (list[int] | int, 0, "json"),
        (dict[str, int], {}, "json"),
        (Window | int, 0, "json"),
    ],
)
def test_a_setting_gets_the_option_its_values_take(annotation, default, kind):
    assert one(annotation, default).kind == kind


class Pair(NamedTuple):
    first: int
    second: int = 0


@dataclasses.dataclass
class Point:
    x: int = 0


class Shape(TypedDict):
    sides: int


@pytest.mark.parametrize(
    ("annotation", "default"),
    [
        (Pair, Pair(1)),
        (Point, Point()),
        (Shape, {"sides": 3}),
        (
            Annotated[
                list[Any],
                WithJsonSchema(
                    {
                        "type": "array",
                        "prefixItems": [{"type": "integer"}],
                        "items": {"type": "string"},
                    },
                ),
            ],
            [],
        ),
    ],
)
def test_any_other_shape_is_one_json_value(annotation, default):
    assert one(annotation, default).kind == "json"


def test_values_are_read_at_the_places_of_the_setting_its_item_or_its_slots():
    text = one(int | None, None)
    tags = one(list[str], [])
    size = one(tuple[int, str], (0, ""))
    switch = one(bool, default=False)

    assert text.places == (text.node,)
    assert switch.places == (switch.node,)
    assert tags.places == ({"type": "string"},)
    assert size.places == ({"type": "integer"}, {"type": "string"})
    assert one(dict[str, int], {}).places == ()


def test_only_a_switch_has_a_negative_flag():
    assert one(bool, default=False).negative == "--no-value"
    assert one(int, 0).negative is None
    assert one(Callable[[], None], hook).negative is None


# Secrets.
@pytest.mark.parametrize(
    ("annotation", "kind"),
    [
        (SecretStr, "text"),
        (Secret[int], "text"),
        (Secret[bool], "text"),
        (SecretStr | None, "text"),
        (list[SecretStr], "json"),
        (set[SecretStr], "json"),
        (tuple[str, SecretStr], "json"),
        (tuple[SecretStr, ...], "json"),
        (dict[str, SecretStr], "json"),
    ],
)
def test_a_secret_that_is_one_scalar_is_text_and_any_other_one_value(
    annotation,
    kind,
):
    option = one(annotation)

    assert option.secret
    assert option.kind == kind
    assert option.default == Default("none")


class Login(BaseModel):
    user: str = "guest"
    password: SecretStr = SecretStr("planted")


class Account(BaseModel):
    login: Login | None = None


def test_a_nested_model_that_holds_a_secret_has_a_flag_per_field():
    options = options_of(Account)

    assert [(n, o.kind, o.secret) for n, o in options.items()] == [
        ("login", "nested", True),
        ("login.user", "text", False),
        ("login.password", "text", True),
    ]
    assert options["login.password"].default == Default("none")


# Positionals.
class Copy(BaseModel):
    source: Annotated[str, Hint(positional=True)]
    target: Annotated[str, Hint(positional=True, envvar="TARGET")] = "."
    files: Annotated[list[str], Hint(positional=True)] = []


def test_positional_settings_fill_in_the_order_they_are_declared():
    options = options_of(Copy)

    assert [(n, o.kind, o.positional, o.flag) for n, o in options.items()] == [
        ("source", "text", True, None),
        ("target", "text", True, None),
        ("files", "repeated", True, None),
    ]
    assert options["target"].envvar == "TARGET"


class BadPositionals(BaseModel):
    first: Annotated[str, Hint(positional=True)] = ""
    second: Annotated[int, Hint(positional=True)]
    flags: Annotated[bool, Hint(positional=True)] = False
    mapping: Annotated[dict[str, int], Hint(positional=True)] = {}
    token: Annotated[SecretStr, Hint(positional=True)] = SecretStr("x")
    many: Annotated[list[int], Hint(positional=True)] = []
    more: Annotated[list[str], Hint(positional=True)] = []
    last: Annotated[str, Hint(positional=True)] = ""


class Inner(BaseModel):
    name: Annotated[str, Hint(positional=True)] = ""


class Outer(BaseModel):
    inner: Inner | None = None
    hook: Annotated[Callable[[], None], Hint(positional=True)] = hook


def test_a_positional_that_cannot_be_one_is_refused():
    assert refusals(BadPositionals) == (
        "flags: it cannot be positional; only one value or a list of values can",
        "mapping: it cannot be positional; only one value or a list of values can",
        "token: it holds a secret, which a positional would show",
        "many, more: only the last positional setting can take several values",
        (
            "second: a required positional setting cannot follow first, which has a "
            "default"
        ),
    )
    assert refusals(Outer) == (
        "inner.name: a setting of a nested model cannot be positional",
        (
            "hook: it cannot be set (pydantic cannot describe its type: "
            "core_schema.CallableSchema), so it takes no positional, short flag or "
            "variable"
        ),
    )


class Unsettable(BaseModel):
    hook: Annotated[Callable[[], None] | None, Hint(short="-k")] = None
    level: Annotated[SkipJsonSchema[int], Hint(envvar="EXPORT_LEVEL")] = 0
    deep: Annotated[
        int, Hint(short="-d"), Field(validation_alias=AliasPath("opts", "deep"))
    ] = 1
    group_only: Annotated[SkipJsonSchema[int], Hint(group="Tuning", flag="--x")] = 0


def test_a_hint_that_gives_a_setting_that_cannot_be_set_a_way_in_is_refused():
    takes = "so it takes no positional, short flag or variable"

    assert refusals(Unsettable) == (
        (
            "hook: it cannot be set (pydantic cannot describe its type: "
            f"core_schema.CallableSchema), {takes}"
        ),
        f"level: it cannot be set (pydantic's schema leaves it out), {takes}",
        f"deep: it cannot be set (it is read only through an alias path), {takes}",
    )


def test_one_positional_list_that_is_not_last_is_refused():
    class Listed(BaseModel):
        files: Annotated[list[str], Hint(positional=True)] = []
        target: Annotated[str, Hint(positional=True)] = "."

    assert refusals(Listed) == (
        "files: only the last positional setting can take several values",
    )


@pytest.mark.parametrize(
    "hint",
    [Hint(positional=True), Hint(short="-w"), Hint(envvar="WINDOW")],
)
def test_a_nested_model_with_a_flag_per_field_takes_no_such_hint(hint):
    class Hinted(BaseModel):
        window: Annotated[Window | None, hint] = None

    assert refusals(Hinted) == (
        (
            "window: a nested model with a flag per field takes no positional, short "
            "flag or variable"
        ),
    )


# Root models.
class Box(RootModel[Window]):
    pass


class Sizes(RootModel[list[int]]):
    root: list[int] = [1, 2]


class Level(RootModel[Annotated[int, Hint(flag="--level", envvar="LEVEL")]]):
    pass


def test_a_setting_typed_as_a_root_model_takes_its_roots_option():
    class Cropped(BaseModel):
        crop: Box | None = None
        sizes: Sizes = Sizes()

    assert kinds_of(Cropped) == {"crop": "json", "sizes": "repeated"}


@pytest.mark.parametrize(
    ("model", "kind", "flag"),
    [
        (RootModel[int], "text", "--value"),
        (RootModel[SecretStr], "text", "--value"),
        (Box, "json", "--value"),
        (Sizes, "repeated", "--value"),
        (Level, "text", "--level"),
    ],
)
def test_a_root_model_has_the_one_option_value(model, kind, flag):
    [option] = assign(model)

    assert (option.name, option.path, option.kind, option.flag) == (
        "root",
        (),
        kind,
        flag,
    )


def test_a_root_models_option_states_its_default_and_variable():
    [sizes] = assign(Sizes)
    [level] = assign(Level)

    assert sizes.default == Default("stated", [1, 2])
    assert not sizes.required
    assert level.required
    assert level.envvar == "LEVEL"


# Names.
class Named(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    listen_port: int = 8080
    port_number: int = Field(1, alias="portNumber")
    host: Annotated[str, Hint(flag="--address", short="-a")] = "localhost"
    window: Annotated[Window, Hint(flag="--win")] = Window()
    crop: Window = Field(Window(), alias="cropArea")


def test_a_flag_is_the_first_key_in_kebab_case():
    options = options_of(Named)

    assert {name: o.flag for name, o in options.items()} == {
        "listen_port": "--listen-port",
        "port_number": "--port-number",
        "host": "--address",
        "window": "--win",
        "window.low": "--win-low",
        "window.high": "--win-high",
        "crop": "--crop-area",
        "crop.low": "--crop-area-low",
        "crop.high": "--crop-area-high",
    }
    assert options["host"].short == "-a"
    assert options["crop.low"].path == ("cropArea", "low")


class Lowered(BaseModel):
    low: Annotated[int, Hint(flag="--floor")] = 0


class Framed(BaseModel):
    frame: Lowered = Lowered()


def test_a_flag_hint_replaces_a_nested_settings_whole_flag():
    assert options_of(Framed)["frame.low"].flag == "--floor"


@pytest.mark.parametrize(
    ("alias", "flag"),
    [("c.d", "--c.d"), ("größe", "--größe"), ("1st", "--1st"), ("a__b", "--a--b")],
)
def test_a_key_that_makes_no_flag_is_refused_with_the_remedy(alias, flag):
    class Odd(BaseModel):
        value: int = Field(0, alias=alias)

    assert refusals(Odd) == (
        f"value: its key makes no flag ({flag!r}); give it Hint(flag=...)",
    )


def test_a_key_that_makes_no_flag_is_refused_once_where_it_is_made():
    class Odd(BaseModel):
        window: Window = Field(Window(), alias="w.x")
        fine: Annotated[int, Hint(flag="--fine")] = Field(0, alias="f.x")
        listed: Annotated[str, Hint(positional=True)] = Field("", alias="l.x")

    assert refusals(Odd) == (
        "window: its key makes no flag ('--w.x'); give it Hint(flag=...)",
    )


class Clashing(BaseModel):
    window: Window | None = None
    window_low: int = 0
    fast: bool = False
    no_fast: int = 0
    out: Annotated[str, Hint(short="-o", envvar="OUT")] = ""
    output: Annotated[str, Hint(short="-o", envvar="OUT")] = ""


def test_collisions_are_refused_all_at_once():
    assert refusals(Clashing) == (
        "window.low, window_low: each takes --window-low",
        "fast, no_fast: each takes --no-fast",
        "out, output: each takes -o",
        "out, output: each is read from $OUT",
    )


class Reserving(BaseModel):
    config: int = 0
    generate_config: bool = False
    help: str = ""
    verbose: Annotated[bool, Hint(short="-h")] = False
    version: str = ""
    completion: str = ""


def test_a_reserved_flag_is_refused_with_the_remedy():
    reserved = (
        (
            "config: it would take --config, which is reserved for the config file; "
            "give it Hint(flag=...)"
        ),
        (
            "generate_config: it would take --generate-config, which is reserved for "
            "the config template; give it Hint(flag=...)"
        ),
        (
            "help: it would take --help, which is reserved for help; give it "
            "Hint(flag=...)"
        ),
        (
            "verbose: it would take -h, which is reserved for help; give it another "
            "short"
        ),
    )

    assert refusals(Reserving) == reserved
    assert refusals(Reserving, root_command=True) == (
        *reserved,
        (
            "version: it would take --version, which is reserved for the app's "
            "version; give it Hint(flag=...)"
        ),
        (
            "completion: it would take --completion, which is reserved for "
            "completion; give it Hint(flag=...)"
        ),
    )


def test_a_nested_models_own_name_takes_no_flag_so_a_reserved_one_is_free():
    class Loading(BaseModel):
        config: Window | None = None

    assert kinds_of(Loading) == {
        "config": "nested",
        "config.low": "text",
        "config.high": "text",
    }


def test_the_app_options_are_free_in_a_command_that_is_not_the_root():
    class Released(BaseModel):
        version: str = ""
        completion: str = ""

    assert kinds_of(Released) == {"version": "text", "completion": "text"}
    assert refusals(Released, root_command=True)


def test_the_cores_problems_and_the_command_lines_come_together():
    class Broken(BaseModel):
        first: str = Field(validation_alias=AliasPath("user", 0))
        config: int = 0

    assert refusals(Broken) == (
        "first: required, but cannot be set: it is read only through an alias path",
        (
            "config: it would take --config, which is reserved for the config file; "
            "give it Hint(flag=...)"
        ),
    )


# Groups and defaults.
@group("Output")
class Export(BaseModel):
    format: str = "csv"
    level: Annotated[int, Hint(group="Tuning")] = 5
    window: Window | None = None


def test_an_option_is_in_its_settings_group():
    options = options_of(Export)

    assert {name: o.group for name, o in options.items()} == {
        "format": "Output",
        "level": "Tuning",
        "window": "Output",
        "window.low": None,
        "window.high": None,
    }


class Defaults(BaseModel):
    plain: int = 3
    made: list[int] = Field(default_factory=list)
    stated: list[int] = Field(
        default_factory=list,
        json_schema_extra={"default": []},
    )
    endless: float = math.inf
    hook: Callable[[], None] = hook
    token: SecretStr = SecretStr("planted")
    needed: int


def test_an_option_shows_the_default_the_description_states():
    options = options_of(Defaults)

    assert {name: o.default for name, o in options.items()} == {
        "plain": Default("stated", 3),
        "made": Default("computed"),
        "stated": Default("stated", []),
        "endless": Default("unstated"),
        "hook": Default("unstated"),
        "token": Default("none"),
        "needed": Default("none"),
    }
    assert [name for name, o in options.items() if o.required] == ["needed"]


def test_an_option_is_plain_data():
    option = one(int, 3)

    assert option == Option(
        name="value",
        path=("value",),
        kind="text",
        flag="--value",
        short=None,
        envvar=None,
        positional=False,
        group=None,
        required=False,
        secret=False,
        default=Default("stated", 3),
        node={"default": 3, "title": "Value", "type": "integer"},
        places=({"default": 3, "title": "Value", "type": "integer"},),
        why=None,
        applies_when=None,
    )


class Ruled(BaseModel):
    format: Literal["png", "jpeg"] = "png"
    fast: bool = False
    quality: Annotated[int, AppliesWhen(format="jpeg")] = 90
    strip: Annotated[bool, AppliesWhen(format="jpeg") | AppliesWhen(fast=True)] = False


def test_an_option_carries_the_conditions_of_its_rule():
    options = options_of(Ruled)

    assert options["quality"].applies_when == [{"format": ["jpeg"]}]
    assert options["strip"].applies_when == [{"format": ["jpeg"]}, {"fast": [True]}]
    assert options["format"].applies_when is None
