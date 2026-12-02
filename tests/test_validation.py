"""One validation builds the model; what nobody reads is refused."""

import enum
import json
import sys
import warnings
from collections import Counter, OrderedDict, defaultdict, deque
from collections.abc import Callable, Mapping
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from ipaddress import IPv4Address, IPv4Interface, IPv4Network, IPv6Address, IPv6Network
from pathlib import Path
from typing import Annotated, Any, Literal, NewType, TypeVar
from uuid import UUID

import pytest
import typing_extensions
from catalogue import ALL, FILESYSTEM_ROOT, UNSET, given_for, model_for, same, value_of
from ordinary import MODELS, SAMPLES, Client, Credentials, Retry, Server
from pydantic import (
    AliasChoices,
    AliasPath,
    AnyUrl,
    BaseModel,
    ConfigDict,
    Field,
    FilePath,
    RootModel,
    Secret,
    SecretBytes,
    SecretStr,
    Strict,
    StrictInt,
    ValidationError,
    WithJsonSchema,
)
from pydantic.json_schema import SkipJsonSchema

from typantic import validation
from typantic.description import ModelError
from typantic.markers import AppliesWhen, Hint
from typantic.rules import Notice
from typantic.validation import (
    NOT_ACCEPTED,
    TOO_DEEP,
    Built,
    InputError,
    Problem,
    build,
    check,
)

IDS = [entry.id for entry in ALL]
SECRET = "hunter2-given"

every_entry = pytest.mark.parametrize("entry", ALL, ids=IDS)

# The valid samples whose keys nobody reads, or that give a setting twice:
# pydantic ignores the key, so a misspelt setting would silently do nothing. And
# the samples a strict field refuses, since its own strictness holds: the
# catalogue states what the call with strict=False takes.
REFUSED = {
    ("typed-dict", 1): [(("value", "z"), "unknown_key")],
    ("dataclass-stdlib", 1): [(("value", "z"), "unknown_key")],
    ("alias", 1): [(("user_name",), "unknown_key")],
    ("alias-choices", 2): [(("user",), "given_twice")],
    ("alias-populate-by-name", 2): [(("user_name",), "given_twice")],
    ("alias-path", 0): [(("user",), "unknown_key")],
    ("strict-int", 1): [(("value",), "int_type")],
    ("int-strict-annotation", 1): [(("value",), "int_type")],
    ("int-field-strict", 1): [(("value",), "int_type")],
    ("complex-strict", 0): [(("value",), "is_instance_of")],
    ("complex-strict", 1): [(("value",), "is_instance_of")],
}


@pytest.fixture(autouse=True)
def _in_the_filesystem_root(monkeypatch):
    monkeypatch.chdir(FILESYSTEM_ROOT)


def quietly(model, given):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return build(model, given)


def problems_of(model, given):
    with pytest.raises(InputError) as refused:
        quietly(model, given)
    return [(problem.path, problem.kind) for problem in refused.value.problems]


# The catalogue.
@every_entry
def test_every_valid_sample_builds_what_is_stated(entry):
    model = model_for(entry)
    for index, sample in enumerate(entry.valid):
        given = given_for(entry, sample)
        if (entry.id, index) in REFUSED:
            assert problems_of(model, given) == REFUSED[entry.id, index]
            continue
        built = quietly(model, given)
        assert built.notices == ()
        if sample.expect is not UNSET:
            got = value_of(entry, built.settings)
            assert same(got, sample.expect), f"{given!r} became {got!r}"


@every_entry
def test_every_rejected_input_is_refused_with_plain_problems(entry):
    model = model_for(entry)
    for bad in entry.invalid:
        with pytest.raises(InputError) as refused:
            quietly(model, given_for(entry, bad))
        problems = refused.value.problems
        assert problems
        assert all(type(problem) is Problem for problem in problems)
        assert json.loads(json.dumps(problems)) == [
            list(map(list_of, p)) for p in problems
        ]


def list_of(part):
    return list(part) if isinstance(part, tuple) else part


def test_the_ordinary_samples_build_what_is_stated():
    for model in MODELS:
        given, holds = SAMPLES[model]
        built = build(model, given)
        assert {name: getattr(built.settings, name) for name in holds} == holds


# Keys nobody reads.
class Item(BaseModel):
    name: str
    size: int = 1


class Open(BaseModel):
    model_config = ConfigDict(extra="allow")

    x: int = 0


class Closed(BaseModel):
    model_config = ConfigDict(extra="forbid")

    x: int = 0


class Counted(BaseModel):
    model_config = ConfigDict(extra="allow")
    __pydantic_extra__: dict[str, Item] = Field(init=False)


class Places(BaseModel):
    retry: Retry = Retry()
    authored: Retry = Retry(attempts=9)
    items: list[Item] = []
    pair: tuple[Item, int] | None = None
    named: dict[str, Item] = {}
    choice: Item | Retry | None = None
    open: Open = Open()
    closed: Closed = Closed()
    counted: Counted = Counted()
    anything: dict = {}
    deep: str = Field("", validation_alias=AliasPath("deep", "er", 0))
    hidden: SkipJsonSchema[int] = 3


@pytest.mark.parametrize(
    ("given", "path"),
    [
        ({"retrys": {}}, ("retrys",)),
        ({"retry": {"attemps": 1}}, ("retry", "attemps")),
        ({"authored": {"delay": 1, "x": 2}}, ("authored", "x")),
        ({"items": [{"name": "a"}, {"name": "b", "sise": 2}]}, ("items", 1, "sise")),
        ({"pair": [{"name": "a", "x": 1}, 2]}, ("pair", 0, "x")),
        ({"named": {"a": {"name": "a", "x": 1}}}, ("named", "a", "x")),
        ({"counted": {"a": {"name": "a", "x": 1}}}, ("counted", "a", "x")),
    ],
)
def test_a_key_nobody_reads_is_refused(given, path):
    assert problems_of(Places, given) == [(path, "unknown_key")]


def test_a_model_that_allows_other_keys_keeps_them():
    built = build(Places, {"open": {"x": 1, "other": "k"}, "anything": {"a": 1}})

    assert built.settings.open.model_extra == {"other": "k"}
    assert built.settings.anything == {"a": 1}


def test_a_model_that_forbids_other_keys_refuses_them_once_as_unknown():
    assert problems_of(Places, {"closed": {"x": 1, "other": "k"}}) == [
        (("closed", "other"), "unknown_key"),
    ]
    assert problems_of(Closed, {"x": "y", "z": 1}) == [
        (("z",), "unknown_key"),
        (("x",), "int_parsing"),
    ]


class Shared(BaseModel):
    model_config = ConfigDict(extra="ignore")

    x: int = 0
    retry: Retry = Retry()


class Inherited(Shared):
    pass


class HoldsShared(BaseModel):
    shared: Shared = Shared()
    listed: list[Shared] = []


def test_a_model_that_asks_for_unknown_keys_to_be_ignored_is_obeyed():
    assert build(Shared, {"x": 1, "other": "k"}).settings == Shared(x=1)
    assert build(Inherited, {"other": "k"}).settings == Inherited()
    built = build(HoldsShared, {"shared": {"x": 2, "other": "k"}})

    assert built.settings.shared == Shared(x=2)


@pytest.mark.parametrize(
    ("model", "given", "path"),
    [
        (HoldsShared, {"other": "k"}, ("other",)),
        (Shared, {"retry": {"attemps": 1}}, ("retry", "attemps")),
        (HoldsShared, {"listed": [{"x": 1, "other": "k"}]}, ("listed", 0, "other")),
    ],
)
def test_where_a_model_does_not_ask_an_unknown_key_is_refused(model, given, path):
    assert problems_of(model, given) == [(path, "unknown_key")]


def test_inside_a_choice_between_shapes_pydantic_decides():
    built = build(Places, {"choice": {"name": "a", "other": "k"}})

    assert built.settings.choice == Item(name="a")


def test_a_key_the_schema_leaves_out_is_known():
    assert build(Places, {"hidden": 4}).settings.hidden == 4


def test_a_root_model_is_given_its_root_value():
    class Items(RootModel[list[Item]]):
        pass

    assert build(Items, [{"name": "a"}]).settings.root == [Item(name="a")]
    assert problems_of(Items, [{"name": "a", "x": 1}]) == [((0, "x"), "unknown_key")]
    assert problems_of(Items, {"name": "a"}) == [((), "list_type")]


class Twice(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    user_name: str = Field("", alias="userName")
    first: str = Field(
        "", validation_alias=AliasChoices("first", AliasPath("names", 0))
    )
    nested: Retry = Retry()


def test_a_setting_given_under_two_of_its_keys_is_refused():
    given = {"userName": "a", "user_name": "b"}

    assert problems_of(Twice, given) == [(("user_name",), "given_twice")]


class ThroughPaths(BaseModel):
    level: int = Field(1, validation_alias=AliasPath("server", "level"))
    last: str = Field("", validation_alias=AliasChoices("last", AliasPath("names", -1)))


@pytest.mark.parametrize(
    ("model", "given", "path"),
    [
        (Places, {"deep": {"er": ["x"]}}, ("deep",)),
        (Twice, {"first": "a", "names": ["b"]}, ("names",)),
        (ThroughPaths, {"server": {"level": 3}}, ("server",)),
        (ThroughPaths, {"server": {"levle": 3}}, ("server",)),
        (ThroughPaths, {"names": []}, ("names",)),
    ],
)
def test_a_key_read_only_through_an_alias_path_is_refused(model, given, path):
    assert problems_of(model, given) == [(path, "unknown_key")]


def test_a_setting_with_a_text_key_and_an_alias_path_is_set_by_the_text_key():
    assert build(ThroughPaths, {"last": "x"}).settings.last == "x"


# Problems.
def test_every_problem_of_the_run_is_held_at_once():
    with pytest.raises(InputError) as refused:
        build(Client, {"retry": {"attemps": 1, "delay": -1}, "timeout": "x"})

    assert refused.value.problems == (
        Problem(
            ("retry", "attemps"), "unknown_key", "no setting is read under this key"
        ),
        Problem(
            ("retry", "delay"),
            "greater_than_equal",
            "Input should be greater than or equal to 0",
        ),
        Problem(
            ("timeout",),
            "float_parsing",
            "Input should be a valid number, unable to parse string as a number",
        ),
    )
    assert str(refused.value).splitlines() == [
        "retry.attemps: no setting is read under this key",
        "retry.delay: Input should be greater than or equal to 0",
        "timeout: Input should be a valid number, unable to parse string as a number",
    ]
    assert refused.value.__cause__ is None
    assert refused.value.__context__ is None


class Node(BaseModel):
    name: str = ""
    children: list["Node"] = []


class HoldsNode(BaseModel):
    tree: Node


def nested(levels):
    tree = {"name": "leaf"}
    for _ in range(levels):
        tree = {"children": [tree]}
    return tree


@pytest.mark.parametrize(
    ("model", "given"),
    [
        (HoldsNode, {"tree": nested(sys.getrecursionlimit())}),
        (RootModel[Node], nested(sys.getrecursionlimit())),
    ],
    ids=["model", "root"],
)
def test_input_nested_too_deep_to_be_checked_is_refused_with_one_problem(model, given):
    with pytest.raises(InputError) as refused:
        build(model, given)

    assert refused.value.problems == (
        Problem((), "recursion_depth_exceeded", TOO_DEEP),
    )


def test_an_unknown_key_is_refused_at_a_root_model_that_holds_itself():
    assert problems_of(Node, {"nmae": "x"}) == [(("nmae",), "unknown_key")]


def test_a_problem_of_the_whole_input_is_said_so():
    with pytest.raises(InputError, match=r"^the input: Input should be a valid list"):
        build(RootModel[list[int]], {"a": 1})


def test_a_problem_that_is_ours_alone_refuses_too():
    with pytest.raises(InputError, match="given twice: also as userName"):
        build(Twice, {"userName": "a", "user_name": "a"})


class Login(BaseModel):
    user: str = "guest"
    pin: Secret[UUID] = Secret[UUID](UUID(int=0))


class Vault(BaseModel):
    text: Annotated[SecretStr, Field(min_length=20)] = SecretStr("x" * 20)
    data: SecretBytes = SecretBytes(b"")
    number: Secret[int] = Secret[int](0)
    choice: Secret[Literal["a", "b"]] = Secret[Literal["a", "b"]]("a")
    uuid: Secret[UUID] = Field(Secret[UUID](UUID(int=0)), alias="id")
    login: Login = Login()
    deep: Secret[UUID] = Field(
        Secret[UUID](UUID(int=0)), validation_alias=AliasPath("deep", 0)
    )


class Unaliased(BaseModel):
    model_config = ConfigDict(loc_by_alias=False)

    uuid: Secret[UUID] = Field(Secret[UUID](UUID(int=0)), alias="id")


class Keyed(BaseModel):
    keys: dict[SecretStr, int] = {}
    items: dict[SecretStr, Item] = {}


class Inside(BaseModel):
    listed: list[Secret[UUID]] = []
    login: Login = Login()


@pytest.mark.parametrize(
    ("model", "given", "where"),
    [
        (Vault, {"text": SECRET}, ("text",)),
        (Vault, {"text": [SECRET]}, ("text",)),
        (Vault, {"text": {SECRET: 1}}, ("text",)),
        (Vault, {"data": {"a": SECRET}}, ("data",)),
        (Vault, {"number": SECRET}, ("number",)),
        (Vault, {"choice": SECRET}, ("choice",)),
        (Vault, {"id": SECRET}, ("id",)),
        (Vault, {"login": {"pin": SECRET}}, ("login", "pin")),
        (Unaliased, {"id": SECRET}, ("uuid",)),
        (RootModel[Secret[UUID]], SECRET, ()),
        (Keyed, {"keys": {SECRET: "x"}}, ("keys",)),
    ],
)
def test_a_problem_at_a_secret_says_only_that_the_value_is_not_accepted(
    model, given, where
):
    with pytest.raises(ValidationError) as raw:
        model.model_validate(given)
    with pytest.raises(InputError) as refused:
        build(model, given)

    problems = refused.value.problems
    assert [p.kind for p in problems] == [line["type"] for line in raw.value.errors()]
    assert {p.path for p in problems} == {where}
    assert {p.message for p in problems} == {NOT_ACCEPTED}
    assert SECRET not in str(refused.value)


@pytest.mark.parametrize(
    ("given", "where"),
    [({"listed": [SECRET]}, ("listed", 0)), ({"login": SECRET}, ("login",))],
)
def test_a_problem_at_a_secret_that_is_not_a_settings_own_type_is_told(given, where):
    with pytest.raises(InputError) as refused:
        build(Inside, given)

    [problem] = refused.value.problems
    assert problem.path == where
    assert problem.message != NOT_ACCEPTED


def test_a_problem_at_a_secret_read_through_an_alias_path_is_not_told():
    with pytest.raises(InputError) as refused:
        build(Vault, {"deep": [SECRET]})

    assert refused.value.problems == (
        Problem(("deep",), "unknown_key", "no setting is read under this key"),
        Problem(("deep", 0), "uuid_parsing", NOT_ACCEPTED),
    )
    assert SECRET not in str(refused.value)


def test_a_problem_of_ours_below_a_secret_ends_at_the_secret_setting():
    with pytest.raises(InputError) as refused:
        build(Keyed, {"items": {SECRET: {"name": "a", "x": 1}}})

    assert refused.value.problems == (Problem(("items",), "unknown_key", NOT_ACCEPTED),)


def test_a_problem_below_a_secret_at_a_setting_that_is_not_secret_is_told():
    with pytest.raises(InputError) as refused:
        build(Vault, {"login": {"user": 5}})

    assert refused.value.problems == (
        Problem(("login", "user"), "string_type", "Input should be a valid string"),
    )


class Required(BaseModel):
    token: SecretStr
    login: Login
    items: dict[SecretStr, Item] = {}


def test_a_secret_missing_at_its_setting_is_said_to_be_required():
    with pytest.raises(InputError) as refused:
        build(Required, {"items": {SECRET: {}}})

    assert refused.value.problems == (
        Problem(("token",), "missing", "Field required"),
        Problem(("login",), "missing", "Field required"),
        Problem(("items",), "missing", NOT_ACCEPTED),
    )
    assert SECRET not in str(refused.value)


# Rules.
class Export(BaseModel):
    format: Literal["csv", "parquet"] = "csv"
    level: Annotated[int, AppliesWhen(format="parquet")] = 5


class Broken(BaseModel):
    level: Annotated[int, AppliesWhen(format="parquet")] = 5


def test_what_does_not_count_is_dropped_and_said_before_validation():
    built = build(Export, {"level": "not a number"})

    assert built == Built(
        Export(),
        (Notice(("level",), ("format",), ("parquet",), "csv"),),
    )
    assert built.settings.model_fields_set == set()


def test_what_counts_is_validated():
    assert build(Export, {"format": "parquet", "level": "3"}).settings.level == 3


def test_a_model_whose_rule_cannot_be_followed_is_refused():
    with pytest.raises(ModelError, match="its rule names 'format'"):
        build(Broken, {})


class MisplacedRule(BaseModel):
    format: Literal["csv", "parquet"] = "csv"
    level: Annotated[int, AppliesWhen(format="parquet")] | None = None


def test_a_model_with_a_marker_inside_a_settings_type_is_refused():
    with pytest.raises(ModelError, match="inside its type does nothing"):
        build(MisplacedRule, {"format": "csv", "level": 3})


class MisplacedHint(BaseModel):
    files: list[Annotated[str, Hint(positional=True)]] = []


class TwoHints(BaseModel):
    level: Annotated[int, Hint(short="-l"), Hint(envvar="LEVEL")] = 0


def test_a_model_with_a_misplaced_or_second_hint_is_refused():
    with pytest.raises(ModelError, match="inside its type does nothing"):
        build(MisplacedHint, {"files": ["a"]})
    with pytest.raises(ModelError, match="level: it has 2 Hints; give it one"):
        build(TwoHints, {"level": 1})


class Reversed(BaseModel):
    c: Annotated[int, AppliesWhen(b=True)] = 0
    b: Annotated[bool, AppliesWhen(a=True)] = False
    a: bool = False


def test_rules_are_judged_in_dependency_order_not_declaration_order():
    built = build(Reversed, {"b": True, "c": 3})

    assert built.settings == Reversed()
    assert sorted(notice.path for notice in built.notices) == [("b",), ("c",)]


type StrictFlag = Annotated[bool, Strict()]


class ViaAlias(BaseModel):
    model_config = ConfigDict(strict=True)

    flag: StrictFlag = False
    level: Annotated[int, AppliesWhen(flag=True)] = 0


def test_a_rule_reads_a_strict_setting_it_names_leniently_as_a_lenient_build_does():
    built = build(ViaAlias, {"flag": "false", "level": 3})

    assert built.settings.level == 0
    assert [notice.path for notice in built.notices] == [("level",)]


def test_what_was_given_is_not_changed():
    given = {"retry": {"attempts": 1}, "timeout": 2}
    dropped = {"level": 1}
    build(Client, given)
    build(Export, dropped)

    assert given == {"retry": {"attempts": 1}, "timeout": 2}
    assert dropped == {"level": 1}


# Strictness: a field's own holds, a strict model is lenient.
class Listen(BaseModel):
    port: int = Field(8080, strict=True)
    rate: float = Field(1.0, strict=True)
    count: int = 0


@pytest.mark.parametrize("given", [True, "5005", 5005.0])
def test_a_strict_integer_refuses_what_is_not_an_integer(given):
    assert problems_of(Listen, {"port": given}) == [(("port",), "int_type")]


def test_a_strict_float_takes_a_whole_number_and_a_field_not_strict_stays_lenient():
    built = build(Listen, {"port": 5005, "rate": 10, "count": "5"})

    assert built.settings == Listen(port=5005, rate=10.0, count=5)


class StrictInner(BaseModel):
    model_config = ConfigDict(strict=True)

    x: int = 0


class StrictlyConfigured(BaseModel):
    model_config = ConfigDict(strict=True)

    port: int = Field(0, strict=True)
    folder: Path = Field(Path("out"), strict=True)


class HoldsStrictInner(BaseModel):
    port: int = Field(0, strict=True)
    inner: StrictInner | None = None


class ListsStrictInner(BaseModel):
    inners: list[StrictInner] = []


def test_a_strict_model_is_lenient_here_too_its_fields_own_strictness_set_aside():
    check(StrictlyConfigured)

    built = build(StrictlyConfigured, {"port": "5", "folder": "photos"})

    assert built.settings == StrictlyConfigured(port=5, folder=Path("photos"))


def test_a_strict_nested_model_with_a_flag_per_field_makes_the_build_lenient():
    built = build(HoldsStrictInner, {"port": "5", "inner": {"x": "1"}})

    assert built.settings == HoldsStrictInner(port=5, inner=StrictInner(x=1))


def test_a_strict_model_inside_a_value_that_is_one_unit_keeps_its_strictness():
    given = {"inners": [{"x": "1"}]}

    assert problems_of(ListsStrictInner, given) == [(("inners", 0, "x"), "int_type")]


class Color(enum.Enum):
    RED = "red"


OBJECT_KINDS = [
    (Path, "Path"),
    (date, "date"),
    (datetime, "datetime"),
    (time, "time"),
    (timedelta, "timedelta"),
    (Color, "Color"),
    (Decimal, "Decimal"),
    (bytes, "bytes"),
    (SecretBytes, "SecretBytes"),
    (tuple[int, int], "tuple"),
    (set[int], "set"),
    (frozenset[int], "frozenset"),
    (deque[int], "deque"),
    (Counter[str], "Counter"),
    (OrderedDict[str, int], "OrderedDict"),
    (defaultdict[str, int], "defaultdict"),
    (UUID, "UUID"),
    (IPv4Address, "IPv4Address"),
    (IPv6Address, "IPv6Address"),
    (IPv4Interface, "IPv4Interface"),
    (IPv4Network, "IPv4Network"),
    (IPv6Network, "IPv6Network"),
    (complex, "complex"),
]


def unmet(name, kind):
    return (
        f"{name}: strict=True cannot be met there; a file or a flag gives no {kind} "
        "object"
    )


def refusal_of(model):
    with pytest.raises(ModelError) as refused:
        check(model)
    return refused.value.problems


@pytest.mark.parametrize(("annotation", "kind"), OBJECT_KINDS, ids=str)
def test_a_strict_setting_that_takes_only_an_object_is_refused(annotation, kind):
    class Holder(BaseModel):
        value: annotation = Field(strict=True)

    assert refusal_of(Holder) == (unmet("value", kind),)


@pytest.mark.parametrize(("annotation", "kind"), OBJECT_KINDS, ids=str)
def test_each_such_kind_refuses_the_json_value_a_file_gives(annotation, kind):
    class Holder(BaseModel):
        value: annotation = Field(strict=True)

    json_value = {
        "Color": "red",
        "tuple": [1, 2],
        "set": [1],
        "frozenset": [1],
        "deque": [1],
        "Counter": {"a": 1},
        "OrderedDict": {"a": 1},
        "defaultdict": {"a": 1},
    }.get(kind, "1")
    with pytest.raises(ValidationError):
        Holder.model_validate({"value": json_value})


type StrictDay = Annotated[date, Strict()]
type Day = date
Stamp = NewType("Stamp", datetime)


@pytest.mark.parametrize(
    ("annotation", "field", "kind"),
    [
        (Annotated[Path, Strict()], {}, "Path"),
        (Annotated[date, Strict()] | None, {"default": None}, "date"),
        (list[Annotated[Path, Strict()]], {"default": []}, "Path"),
        (dict[str, Annotated[UUID, Field(strict=True)]], {"default": {}}, "UUID"),
        (StrictDay, {}, "date"),
        (Day, {"strict": True}, "date"),
        (FilePath | None, {"default": None, "strict": True}, "Path"),
        (Annotated[Stamp, Strict()], {}, "datetime"),
    ],
    ids=[
        "annotated",
        "optional",
        "item",
        "field-inside",
        "alias",
        "plain-alias",
        "file-path",
        "new-type",
    ],
)
def test_a_strict_place_is_found_wherever_strictness_reaches(annotation, field, kind):
    class Holder(BaseModel):
        value: annotation = Field(**field)

    assert refusal_of(Holder) == (unmet("value", kind),)


@pytest.mark.parametrize(
    "annotation",
    [
        Annotated[int, Strict()],
        Annotated[float, Strict()],
        Annotated[bool, Strict()],
        Annotated[str, Strict()],
        Annotated[int | None, Strict()],
        Annotated[list[Path], Strict()],
        Annotated[dict[str, Path], Strict()],
        Annotated[Mapping[str, int], Strict()],
        Annotated[Retry, Strict()],
        Annotated[SecretStr, Strict()],
        Annotated[AnyUrl, Strict()],
        tuple[StrictInt, StrictInt],
        Annotated[Path, Strict(), Strict(strict=False)],
    ],
    ids=str,
)
def test_a_strict_setting_a_file_or_a_flag_can_meet_is_kept(annotation):
    class Holder(BaseModel):
        value: annotation

    check(Holder)


class Planned(BaseModel):
    start: date = Field(strict=True)


class Hidden(BaseModel):
    when: Annotated[date, Strict(), SkipJsonSchema()] = date(2026, 1, 1)
    plan: Planned | None = None


def test_a_nested_setting_is_named_and_one_that_cannot_be_set_is_left_alone():
    assert refusal_of(Hidden) == (unmet("plan.start", "date"),)


def test_a_model_validated_from_text_is_given_the_text():
    built = build(Server, {"host": "h"})

    assert built.settings.host == "h"
    assert problems_of(Credentials, "user") == [((), "model_type")]


class PinBox(BaseModel):
    user: str = "guest"
    pin: Secret[UUID] = Secret[UUID](UUID("00000000-0000-0000-0000-000000000000"))


class HoldsWholePin(BaseModel):
    login: PinBox = PinBox(user="bob")


def test_errors_inside_a_whole_model_with_secret_generic_are_redacted():
    with pytest.raises(InputError) as refused:
        build(HoldsWholePin, {"login": {"user": "bob", "pin": "not-a-uuid"}})

    assert refused.value.problems[0].message == NOT_ACCEPTED


class PetKind(enum.StrEnum):
    CAT = "cat"
    DOG = "dog"
    BIRD = "bird"


class Cat(BaseModel):
    kind: Literal[PetKind.CAT] = PetKind.CAT
    meows: int = 1


class Dog(BaseModel):
    kind: Literal[PetKind.DOG] = PetKind.DOG
    barks: int = 1


class Bird(BaseModel):
    model_config = ConfigDict(extra="allow")

    kind: Literal[PetKind.BIRD] = PetKind.BIRD
    chirps: int = 1


class Kennel(BaseModel):
    pet: Annotated[Cat | Dog | Bird, Field(discriminator="kind")]
    opt: Annotated[Cat | Dog, Field(discriminator="kind")] | None = None
    pets: list[Annotated[Cat | Dog, Field(discriminator="kind")]] = []


class FlagTrue(BaseModel):
    flag: Literal[True] = True
    yes: int = 1


class FlagFalse(BaseModel):
    flag: Literal[False] = False
    no: int = 2


class NestedLeafA(BaseModel):
    kind: Literal["group"] = "group"
    sub: Literal["a"] = "a"
    a: int = 1


class NestedLeafB(BaseModel):
    kind: Literal["group"] = "group"
    sub: Literal["b"] = "b"
    b: int = 2


class NestedOther(BaseModel):
    kind: Literal["other"] = "other"
    other: int = 1


class TwoLevelUnion(BaseModel):
    item: Annotated[
        Annotated[NestedLeafA | NestedLeafB, Field(discriminator="sub")] | NestedOther,
        Field(discriminator="kind"),
    ]
    flag: Annotated[FlagTrue | FlagFalse, Field(discriminator="flag")] | None = None
    nothing: None = None


class RootPet(RootModel[Annotated[Cat | Dog, Field(discriminator="kind")]]):
    pass


def test_discriminated_union_refuses_unknown_keys_on_selected_branch():
    assert problems_of(Kennel, {"pet": {"kind": "cat", "mewos": 9}}) == [
        (("pet", "mewos"), "unknown_key"),
    ]
    assert problems_of(Kennel, {"pet": {"kind": PetKind.DOG, "bakrs": 2}}) == [
        (("pet", "bakrs"), "unknown_key"),
    ]
    assert problems_of(
        Kennel, {"pet": {"kind": "cat"}, "opt": {"kind": "dog", "bakrs": 2}}
    ) == [(("opt", "bakrs"), "unknown_key")]
    assert problems_of(
        Kennel, {"pet": {"kind": "cat"}, "pets": [{"kind": "cat", "mewos": 1}]}
    ) == [(("pets", 0, "mewos"), "unknown_key")]
    built = build(
        Kennel,
        {"pet": {"kind": "bird", "wingspan": 10}, "opt": None},
    )
    assert isinstance(built.settings.pet, Bird)
    assert built.settings.opt is None
    assert problems_of(Kennel, {"pet": {"kind": "fish", "fins": 2}}) == [
        (("pet",), "union_tag_invalid"),
    ]
    assert problems_of(Kennel, {"pet": {"kind": None, "fins": 2}}) == [
        (("pet",), "union_tag_invalid"),
    ]
    assert problems_of(Kennel, {"pet": {"meows": 1}}) == [
        (("pet",), "union_tag_not_found"),
    ]
    assert problems_of(Kennel, {"pet": "cat"}) == [(("pet",), "model_attributes_type")]
    assert problems_of(RootPet, {"kind": "cat", "mewos": 1}) == [
        (("mewos",), "unknown_key"),
    ]
    assert problems_of(
        TwoLevelUnion,
        {
            "item": {"kind": "group", "sub": "a", "typo": 1},
            "flag": {"flag": True, "yess": 2},
        },
    ) == [
        (("item", "typo"), "unknown_key"),
        (("flag", "yess"), "unknown_key"),
    ]
    assert problems_of(
        TwoLevelUnion,
        {
            "item": {"kind": "other"},
            "flag": {"flag": False, "noo": 2},
            "nothing": {},
        },
    ) == [
        (("flag", "noo"), "unknown_key"),
        (("nothing",), "none_required"),
    ]


class ForbidSub(BaseModel):
    model_config = ConfigDict(extra="forbid")

    x: int = 1


class ForbidCat(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["cat"] = "cat"
    meows: int = 1
    sub: ForbidSub = ForbidSub()


class ForbidNone(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal[None] = None  # noqa: PYI061 - pydantic discriminator needs Literal
    val: int = 1


class ForbidBytes(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal[b"raw"] = b"raw"
    val: int = 1


class ForbidInt0(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal[0] = 0
    a: int = 1


class ForbidInt1(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal[1] = 1
    b: int = 2


class ForbidInt2(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal[2] = 2
    c: int = 3


class StrTrue(BaseModel):
    kind: Literal["true"] = "true"
    x: int = 1


class StrBracket(BaseModel):
    kind: Literal["[]"] = "[]"
    y: int = 2


class ForbidUnionHost(BaseModel):
    pet: Annotated[ForbidCat | ForbidNone | ForbidBytes, Field(discriminator="kind")]
    num: (
        Annotated[ForbidInt0 | ForbidInt1 | ForbidInt2, Field(discriminator="kind")]
        | None
    ) = None
    flag: Annotated[FlagTrue | FlagFalse, Field(discriminator="flag")] | None = None
    text: Annotated[StrTrue | StrBracket, Field(discriminator="kind")] | None = None
    custom: (
        Annotated[
            Cat | Dog,
            WithJsonSchema(
                {
                    "oneOf": [
                        {"type": "object", "properties": {"kind": {"const": "cat"}}},
                        {"type": "object", "properties": {"kind": {"const": "dog"}}},
                    ],
                    "discriminator": {"propertyName": "kind"},
                }
            ),
        ]
        | None
    ) = None


def test_discriminated_union_deduplicates_forbid_and_handles_tag_coercion():
    assert problems_of(ForbidUnionHost, {"pet": {"kind": "cat", "mewos": 1}}) == [
        (("pet", "mewos"), "unknown_key"),
    ]
    assert problems_of(
        ForbidUnionHost, {"pet": {"kind": "cat", "sub": {"typo": 1}}}
    ) == [(("pet", "sub", "typo"), "unknown_key")]
    assert problems_of(ForbidUnionHost, {"pet": {"kind": None, "typo": 1}}) == [
        (("pet", "typo"), "unknown_key"),
    ]
    assert problems_of(ForbidUnionHost, {"pet": {"kind": b"raw", "typo": 1}}) == [
        (("pet", "typo"), "unknown_key"),
    ]
    assert problems_of(
        ForbidUnionHost,
        {"pet": {"kind": "cat"}, "num": {"kind": True, "typo": 1}},
    ) == [(("num", "typo"), "unknown_key")]
    assert problems_of(
        ForbidUnionHost,
        {"pet": {"kind": "cat"}, "num": {"kind": False, "typo": 1}},
    ) == [(("num", "typo"), "unknown_key")]
    assert problems_of(
        ForbidUnionHost,
        {"pet": {"kind": "cat"}, "num": {"kind": 2, "typo": 1}},
    ) == [(("num", "typo"), "unknown_key")]
    assert problems_of(
        ForbidUnionHost,
        {"pet": {"kind": "cat"}, "flag": {"flag": 1, "typo": 1}},
    ) == [(("flag", "typo"), "unknown_key")]
    assert problems_of(
        ForbidUnionHost,
        {"pet": {"kind": "cat"}, "flag": {"flag": 0, "typo": 1}},
    ) == [(("flag", "typo"), "unknown_key")]
    assert problems_of(
        ForbidUnionHost,
        {"pet": {"kind": "cat"}, "flag": {"flag": "true", "typo": 1}},
    ) == [(("flag",), "union_tag_invalid")]
    assert problems_of(
        ForbidUnionHost,
        {"pet": {"kind": "cat"}, "text": {"kind": True, "typo": 1}},
    ) == [(("text",), "union_tag_invalid")]
    assert problems_of(
        ForbidUnionHost,
        {"pet": {"kind": "cat"}, "text": {"kind": [], "typo": 1}},
    ) == [(("text",), "union_tag_invalid")]
    built = build(
        ForbidUnionHost,
        {"pet": {"kind": "cat"}, "custom": {"kind": "cat"}},
    )
    assert isinstance(built.settings.custom, Cat)


class StrBytesRepr(BaseModel):
    kind: Literal["b'raw'"] = "b'raw'"
    x: int = 1


class MultiTagCat(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["cat", "kitten"] = "cat"
    meows: int = 1


class TwoLevelStrA(BaseModel):
    kind: Literal["true"] = "true"
    sub: Literal["a"] = "a"
    a: int = 1


class TwoLevelStrB(BaseModel):
    kind: Literal["true"] = "true"
    sub: Literal["b"] = "b"
    b: int = 2


class StrOne(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["1"] = "1"
    s: int = 1


class DiscriminatorEdgeHost(BaseModel):
    num: (
        Annotated[ForbidInt0 | ForbidInt1 | ForbidInt2, Field(discriminator="kind")]
        | None
    ) = None
    flag: Annotated[FlagTrue | FlagFalse, Field(discriminator="flag")] | None = None
    str_bytes_repr: (
        Annotated[StrBytesRepr | Cat, Field(discriminator="kind")] | None
    ) = None
    multi: Annotated[MultiTagCat | ForbidNone, Field(discriminator="kind")] | None = (
        None
    )
    nested_str: (
        Annotated[
            Annotated[TwoLevelStrA | TwoLevelStrB, Field(discriminator="sub")]
            | NestedOther,
            Field(discriminator="kind"),
        ]
        | None
    ) = None
    mixed: Annotated[ForbidInt1 | StrOne, Field(discriminator="kind")] | None = None
    bad_ref: (
        Annotated[
            Cat | Dog,
            WithJsonSchema(
                {
                    "oneOf": [{"type": "object"}, {"type": "object"}],
                    "discriminator": {
                        "propertyName": "kind",
                        "mapping": {"cat": "#/$defs/DoesNotExist"},
                    },
                }
            ),
        ]
        | None
    ) = None
    bad_prop: (
        Annotated[
            Cat | Dog,
            WithJsonSchema(
                {
                    "oneOf": [{"type": "object"}, {"type": "object"}],
                    "discriminator": {
                        "propertyName": "kind",
                        "mapping": {
                            "cat": {
                                "type": "object",
                                "properties": {"kind": "not-a-dict"},
                            },
                            "dog": {
                                "type": "object",
                                "properties": {"kind": {"type": "string"}},
                            },
                        },
                    },
                }
            ),
        ]
        | None
    ) = None
    non_map_props: (
        Annotated[
            Cat | Dog,
            WithJsonSchema(
                {
                    "oneOf": [{"type": "object"}, {"type": "object"}],
                    "discriminator": {
                        "propertyName": "kind",
                        "mapping": {
                            "cat": {"type": "object", "properties": "not-a-dict"},
                            "dog": {"type": "object", "properties": 123},
                        },
                    },
                }
            ),
        ]
        | None
    ) = None


def test_discriminated_union_handles_float_bytes_multi_and_malformed_schemas():
    assert problems_of(DiscriminatorEdgeHost, {"num": {"kind": 1.0, "typo": 1}}) == [
        (("num", "typo"), "unknown_key")
    ]
    assert problems_of(DiscriminatorEdgeHost, {"num": {"kind": 2.0, "typo": 1}}) == [
        (("num", "typo"), "unknown_key")
    ]
    assert problems_of(DiscriminatorEdgeHost, {"num": {"kind": 1.5, "typo": 1}}) == [
        (("num",), "union_tag_invalid")
    ]
    assert problems_of(DiscriminatorEdgeHost, {"flag": {"flag": 0.0, "typo": 1}}) == [
        (("flag", "typo"), "unknown_key")
    ]
    assert problems_of(
        DiscriminatorEdgeHost, {"str_bytes_repr": {"kind": b"raw", "typo": 1}}
    ) == [(("str_bytes_repr",), "union_tag_invalid")]
    assert problems_of(
        DiscriminatorEdgeHost, {"str_bytes_repr": {"kind": "b'raw'", "typo": 1}}
    ) == [(("str_bytes_repr", "typo"), "unknown_key")]
    assert problems_of(ForbidUnionHost, {"pet": {"kind": "b'raw'", "typo": 1}}) == [
        (("pet",), "union_tag_invalid")
    ]
    assert problems_of(
        DiscriminatorEdgeHost, {"multi": {"kind": "kitten", "typo": 1}}
    ) == [(("multi", "typo"), "unknown_key")]
    assert problems_of(
        DiscriminatorEdgeHost,
        {"nested_str": {"kind": True, "sub": "a", "typo": 1}},
    ) == [(("nested_str",), "union_tag_invalid")]
    assert problems_of(DiscriminatorEdgeHost, {"mixed": {"kind": "1", "typo": 1}}) == [
        (("mixed", "typo"), "unknown_key")
    ]
    assert (
        build(DiscriminatorEdgeHost, {"bad_ref": {"kind": "cat"}}).settings.bad_ref
        == Cat()
    )
    assert problems_of(
        DiscriminatorEdgeHost, {"bad_prop": {"kind": "cat", "typo": 1}}
    ) == [(("bad_prop", "typo"), "unknown_key")]
    assert problems_of(
        DiscriminatorEdgeHost, {"bad_prop": {"kind": "dog", "typo": 1}}
    ) == [(("bad_prop", "typo"), "unknown_key")]
    assert (
        build(
            DiscriminatorEdgeHost, {"non_map_props": {"kind": "cat", "not": 1}}
        ).settings.non_map_props
        == Cat()
    )
    assert (
        build(
            DiscriminatorEdgeHost, {"non_map_props": {"kind": "dog", "typo": 1}}
        ).settings.non_map_props
        == Dog()
    )


class AliasedUnit(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    user_name: str = Field("", alias="userName")
    tag: str = Field("", validation_alias=AliasChoices("tag", "label"))
    hidden: SkipJsonSchema[int] = 0


class ValidatedByNameUnit(BaseModel):
    model_config = ConfigDict(validate_by_name=True)

    full_name: str = Field("", alias="fullName")


class AliasedNestedOuter(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    inner_box: AliasedUnit = Field(default_factory=AliasedUnit, alias="innerBox")


class AliasedIgnoreUnit(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    user_name: str = Field("", alias="userName")


class AliasedCounted(BaseModel):
    model_config = ConfigDict(extra="allow")
    __pydantic_extra__: dict[str, AliasedUnit] = Field(init=False)


class AliasedCat(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    kind: Literal["cat"] = "cat"
    meow_count: int = Field(1, alias="meowCount")
    tag: str = Field("", validation_alias=AliasChoices("tag", "label"))


class AliasedRootWrap(RootModel[AliasedUnit]):
    pass


type AliasedType = AliasedUnit
AliasedNew = NewType("AliasedNew", AliasedUnit)


class AliasedContainers(BaseModel):
    whole: AliasedUnit = AliasedUnit(userName="default")
    by_name: ValidatedByNameUnit = ValidatedByNameUnit(fullName="default")
    listed: list[AliasedUnit] = []
    mapped: dict[str, AliasedUnit] = {}
    pair: tuple[AliasedUnit, int] | None = None
    many: tuple[AliasedUnit, ...] = ()
    nested: list[AliasedNestedOuter] = []
    ignored: list[AliasedIgnoreUnit] = []
    counted: AliasedCounted = AliasedCounted()
    wrapped: AliasedRootWrap | None = None
    aliased: AliasedType = AliasedUnit(userName="default")
    new_typed: AliasedNew | None = None
    pet: Annotated[AliasedCat | Dog, Field(discriminator="kind")] | None = None


def test_populate_by_name_and_alias_choices_work_inside_whole_models_and_containers():
    built = build(
        AliasedContainers,
        {
            "whole": {"user_name": "ada", "label": "lead", "hidden": 3},
            "by_name": {"full_name": "Ada Lovelace"},
            "listed": [{"user_name": "bob", "label": "ops"}],
            "mapped": {"k": {"user_name": "cat", "label": "dev"}},
            "pair": [{"user_name": "dan", "label": "qa"}, 7],
            "many": [{"user_name": "eve", "label": "sec"}],
            "nested": [{"inner_box": {"user_name": "fay", "label": "ml"}}],
            "ignored": [{"user_name": "gus"}],
            "counted": {"a": {"user_name": "hal", "label": "ai"}},
            "wrapped": {"user_name": "ivy", "label": "ux"},
            "aliased": {"user_name": "jay", "label": "db"},
            "new_typed": {"user_name": "kay", "label": "net"},
            "pet": {"kind": "cat", "meow_count": 4, "label": "tabby"},
        },
    )

    assert built.settings.whole == AliasedUnit(userName="ada", tag="lead", hidden=3)
    assert built.settings.by_name == ValidatedByNameUnit(fullName="Ada Lovelace")
    assert built.settings.listed == [AliasedUnit(userName="bob", tag="ops")]
    assert built.settings.mapped == {"k": AliasedUnit(userName="cat", tag="dev")}
    assert built.settings.pair == (AliasedUnit(userName="dan", tag="qa"), 7)
    assert built.settings.many == (AliasedUnit(userName="eve", tag="sec"),)
    assert built.settings.nested == [
        AliasedNestedOuter(innerBox=AliasedUnit(userName="fay", tag="ml"))
    ]
    assert built.settings.ignored == [AliasedIgnoreUnit(userName="gus")]
    assert built.settings.counted.model_extra == {
        "a": AliasedUnit(userName="hal", tag="ai")
    }
    assert built.settings.wrapped == AliasedRootWrap(
        AliasedUnit(userName="ivy", tag="ux")
    )
    assert built.settings.aliased == AliasedUnit(userName="jay", tag="db")
    assert built.settings.new_typed == AliasedUnit(userName="kay", tag="net")
    assert built.settings.pet == AliasedCat(meowCount=4, tag="tabby")


def test_populate_by_name_and_alias_choices_work_in_root_models():
    class RootUnit(RootModel[AliasedUnit]):
        pass

    class RootList(RootModel[list[AliasedUnit]]):
        pass

    assert build(RootUnit, {"user_name": "ada", "label": "lead"}).settings.root == (
        AliasedUnit(userName="ada", tag="lead")
    )
    assert build(RootList, [{"user_name": "bob", "label": "ops"}]).settings.root == [
        AliasedUnit(userName="bob", tag="ops")
    ]
    assert problems_of(RootUnit, {"user_name": "ada", "typo": 1}) == [
        (("typo",), "unknown_key")
    ]
    assert problems_of(RootUnit, {"userName": "a", "user_name": "b"}) == [
        (("user_name",), "given_twice")
    ]


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        (
            {"whole": {"user_name": "ada", "typo": 1}},
            [(("whole", "typo"), "unknown_key")],
        ),
        (
            {"whole": {"userName": "a", "user_name": "b"}},
            [(("whole", "user_name"), "given_twice")],
        ),
        (
            {"listed": [{"tag": "a", "label": "b"}]},
            [(("listed", 0, "label"), "given_twice")],
        ),
        (
            {"nested": [{"inner_box": {"typo": 1}}]},
            [(("nested", 0, "inner_box", "typo"), "unknown_key")],
        ),
        (
            {"ignored": [{"user_name": "gus", "extra_key": 1}]},
            [(("ignored", 0, "extra_key"), "unknown_key")],
        ),
        (
            {"counted": {"a": {"typo": 1}}},
            [(("counted", "a", "typo"), "unknown_key")],
        ),
        (
            {"pet": {"kind": "cat", "meow_count": 3, "typo": 1}},
            [(("pet", "typo"), "unknown_key")],
        ),
        (
            {"pet": {"kind": "cat", "meowCount": 1, "meow_count": 2}},
            [(("pet", "meow_count"), "given_twice")],
        ),
    ],
)
def test_unknown_keys_and_given_twice_remain_refused_inside_aliased_units(
    given, expected
):
    assert problems_of(AliasedContainers, given) == expected


class CyclicRoot(RootModel["CyclicRoot | None"]):
    pass


class RawSchemaEdges(BaseModel):
    cyclic: Annotated[
        CyclicRoot | None,
        WithJsonSchema({"type": "object", "properties": {}}),
    ] = None
    non_union_disc: Annotated[
        dict[str, object] | None,
        WithJsonSchema(
            {
                "oneOf": [
                    {
                        "type": "object",
                        "properties": {
                            "kind": {"const": "a", "type": "string"},
                            "x": {"type": "integer"},
                        },
                    },
                ],
                "discriminator": {
                    "propertyName": "kind",
                    "mapping": {
                        "a": {
                            "type": "object",
                            "properties": {
                                "kind": {"const": "a", "type": "string"},
                                "x": {"type": "integer"},
                            },
                        },
                    },
                },
            }
        ),
    ] = None
    mixed_member: (
        Annotated[
            AliasedCat | dict[str, object],
            WithJsonSchema(
                {
                    "oneOf": [
                        {
                            "type": "object",
                            "properties": {
                                "kind": {"const": "cat", "type": "string"},
                                "meowCount": {"type": "integer"},
                            },
                        },
                        {"type": "object"},
                    ],
                    "discriminator": {
                        "propertyName": "kind",
                        "mapping": {
                            "cat": {
                                "type": "object",
                                "properties": {
                                    "kind": {"const": "cat", "type": "string"},
                                    "meowCount": {"type": "integer"},
                                },
                            },
                        },
                    },
                }
            ),
        ]
        | None
    ) = None


def test_annotation_unwrapping_handles_cycles_non_unions_and_non_model_branches():
    assert problems_of(RawSchemaEdges, {"cyclic": {"typo": 1}}) == [
        (("cyclic", "typo"), "unknown_key"),
        (("cyclic",), "recursion_loop"),
    ]
    assert problems_of(
        RawSchemaEdges, {"non_union_disc": {"kind": "a", "typo": 1}}
    ) == [(("non_union_disc", "typo"), "unknown_key")]
    built = build(
        RawSchemaEdges,
        {"mixed_member": {"kind": "cat", "meow_count": 3, "label": "ok"}},
    )
    assert built.settings.mixed_member == AliasedCat(meowCount=3, tag="ok")
    assert problems_of(
        RawSchemaEdges, {"mixed_member": {"kind": "cat", "typo": 1}}
    ) == [(("mixed_member", "typo"), "unknown_key")]


class CustomUnitSecret(Secret[AliasedUnit]):
    pass


class DeepUnitSecret(CustomUnitSecret):
    pass


type OptAlias[T] = T | None
type ListAlias[T] = list[T]
type PairAlias[T] = tuple[T, T]
type NestedAlias[T] = OptAlias[PairAlias[T]]
type AnnotatedAlias[T] = Annotated[T, {"meta": 1}]
type CyclicGeneric[T] = CyclicGeneric[T]


class SecretAndGenericHost(BaseModel):
    direct: Secret[AliasedUnit] | None = None
    custom: CustomUnitSecret | None = None
    deep: DeepUnitSecret | None = None
    listed: Secret[list[AliasedUnit]] | None = None
    mapped: Secret[dict[str, AliasedUnit]] | None = None
    pet: Secret[Annotated[AliasedCat | Dog, Field(discriminator="kind")]] | None = None
    token: SecretStr | None = None
    opt: OptAlias[AliasedUnit] = None
    items: ListAlias[AliasedUnit] = []
    pair: PairAlias[AliasedUnit] | None = None
    nested: NestedAlias[AliasedUnit] = None
    annotated: AnnotatedAlias[AliasedUnit] | None = None


class RootSecretUnit(RootModel[Secret[AliasedUnit]]):
    pass


def test_secret_and_generic_type_alias_unwrapping_in_whole_units():
    built = build(
        SecretAndGenericHost,
        {
            "direct": {"user_name": "ada", "label": "lead"},
            "custom": {"user_name": "bob", "label": "ops"},
            "deep": {"user_name": "cat", "label": "dev"},
            "listed": [{"user_name": "dan", "label": "qa"}],
            "mapped": {"k": {"user_name": "eva", "label": "sec"}},
            "pet": {"kind": "cat", "meow_count": 4, "label": "ok"},
            "token": "s3cr3t",
            "opt": {"user_name": "fay", "label": "pm"},
            "items": [{"user_name": "gus", "label": "eng"}],
            "pair": [
                {"user_name": "hal", "label": "a"},
                {"user_name": "ivy", "label": "b"},
            ],
            "nested": [
                {"user_name": "jon", "label": "c"},
                {"user_name": "kim", "label": "d"},
            ],
            "annotated": {"user_name": "lee", "label": "e"},
        },
    )
    assert built.settings.direct is not None
    assert built.settings.direct.get_secret_value() == AliasedUnit(
        userName="ada", tag="lead"
    )
    assert built.settings.custom is not None
    assert built.settings.custom.get_secret_value() == AliasedUnit(
        userName="bob", tag="ops"
    )
    assert built.settings.deep is not None
    assert built.settings.deep.get_secret_value() == AliasedUnit(
        userName="cat", tag="dev"
    )
    assert built.settings.opt == AliasedUnit(userName="fay", tag="pm")
    assert built.settings.items == [AliasedUnit(userName="gus", tag="eng")]
    assert built.settings.pair == (
        AliasedUnit(userName="hal", tag="a"),
        AliasedUnit(userName="ivy", tag="b"),
    )
    assert built.settings.nested == (
        AliasedUnit(userName="jon", tag="c"),
        AliasedUnit(userName="kim", tag="d"),
    )
    assert built.settings.annotated == AliasedUnit(userName="lee", tag="e")

    root_built = build(RootSecretUnit, {"user_name": "ada", "label": "lead"})
    assert root_built.settings.root.get_secret_value() == AliasedUnit(
        userName="ada", tag="lead"
    )

    assert problems_of(
        SecretAndGenericHost,
        {"direct": {"user_name": "ada", "userName": "bob"}},
    ) == [(("direct",), "given_twice")]
    assert problems_of(
        SecretAndGenericHost,
        {"direct": {"typo": 1}, "opt": {"typo": 1}},
    ) == [(("direct",), "unknown_key"), (("opt", "typo"), "unknown_key")]
    assert validation._unwrap(CyclicGeneric[AliasedUnit]) is None
    assert validation._unwrap(Secret) is Secret


class _RaisingEq:
    __hash__ = None  # type: ignore[assignment]

    def __eq__(self, other: object) -> bool:
        raise RuntimeError("boom")


class GenericBox[T](BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    entry: T = Field(alias="entryValue")


type RootAlias[T] = RootModel[T]
type BoxAlias[T] = GenericBox[T]
type ListBoxAlias[T] = list[GenericBox[T]]
type GrowAlias[T] = GrowAlias[list[T]]
type ExoticMetaAlias[T] = Annotated[ExoticMetaAlias[T], _RaisingEq()]

_TV = TypeVar("_TV")
_TEPlain = typing_extensions.TypeAliasType(  # noqa: UP040 - typing_extensions test
    "_TEPlain", AliasedUnit
)
_TEOpt = typing_extensions.TypeAliasType(  # noqa: UP040 - typing_extensions test
    "_TEOpt", _TV | None, type_params=(_TV,)
)


class GenericMetaHost(BaseModel):
    te_plain: _TEPlain | None = None
    te_opt: _TEOpt[AliasedUnit] = None
    root_alias: RootAlias[AliasedUnit] | None = None
    box_alias: BoxAlias[AliasedUnit] | None = None
    list_box: ListBoxAlias[AliasedUnit] = []


def test_generic_type_alias_extensions_pydantic_generics_and_growing_cycles():
    built = build(
        GenericMetaHost,
        {
            "te_plain": {"user_name": "ada", "label": "lead"},
            "te_opt": {"user_name": "bob", "label": "ops"},
            "root_alias": {"user_name": "cat", "label": "dev"},
            "box_alias": {"entry": {"user_name": "dan", "label": "qa"}},
            "list_box": [{"entry": {"user_name": "eva", "label": "sec"}}],
        },
    )
    assert built.settings.te_plain == AliasedUnit(userName="ada", tag="lead")
    assert built.settings.te_opt == AliasedUnit(userName="bob", tag="ops")
    assert built.settings.root_alias is not None
    assert built.settings.root_alias.root == AliasedUnit(userName="cat", tag="dev")
    assert built.settings.box_alias == GenericBox[AliasedUnit](
        entryValue=AliasedUnit(userName="dan", tag="qa")
    )
    assert built.settings.list_box == [
        GenericBox[AliasedUnit](entryValue=AliasedUnit(userName="eva", tag="sec"))
    ]
    assert validation._unwrap(GrowAlias[AliasedUnit]) is None
    assert (
        validation._unwrap(Annotated[ExoticMetaAlias[AliasedUnit], _RaisingEq()])
        is None
    )


class StrictPathField(BaseModel):
    path: Path = Field(Path("a"), strict=True)


class StrictConfigPath(BaseModel):
    model_config = ConfigDict(strict=True)

    path: Path = Path("a")


class StrictConfigListPath(BaseModel):
    model_config = ConfigDict(strict=True)

    paths: list[Path] = []


class StrictConfigRelaxed(BaseModel):
    model_config = ConfigDict(strict=True)

    path: Path = Field(Path("a"), strict=False)
    paths: list[Annotated[Path, Strict(strict=False)]] = []


class LaxPathSub(BaseModel):
    path: Path = Path("a")


class StrictConfigHoldingLax(BaseModel):
    model_config = ConfigDict(strict=True)

    lax: LaxPathSub = LaxPathSub()


class StrictRootPath(RootModel[Path]):
    model_config = ConfigDict(strict=True)


class StrictHiddenOnly(BaseModel):
    when: Annotated[date, Strict(), SkipJsonSchema()] = date(2026, 1, 1)


class SelfStrictSafe(BaseModel):
    model_config = ConfigDict(strict=True)

    x: int = 0
    child: "SelfStrictSafe | None" = None


class SecretStrictSub(Secret[StrictPathField]):
    pass


type StrictSubAlias = StrictPathField
type CyclicIntList = int | list[CyclicIntList]
type BoxAlias[T] = list[T]
type OptAlias[T] = T | None
type StrictPathAlias = Annotated[Path, Strict(strict=True)]
type LaxPathAlias = Annotated[Path, Strict(strict=False)]
type MutualSafeA = MutualSafeB | MutualSafeC
type MutualSafeB = MutualSafeA | int
type MutualSafeC = MutualSafeA | str
type CycleThenStrict = CycleThenStrict | StrictPathAlias
type GrowStrict[T] = GrowStrict[list[T]]
type GrowWithStrict[T] = GrowWithStrict[list[T]] | StrictPathAlias
type RecListStrict[T] = RecListStrict[list[int]] | StrictPathAlias
type RecAnnStrict[T] = RecAnnStrict[Annotated[int, "m"]] | StrictPathAlias
type Dag0 = int
type Dag1 = list[Dag0] | dict[str, Dag0]
type Dag2 = list[Dag1] | dict[str, Dag1]
type Dag3 = list[Dag2] | dict[str, Dag2]
type Dag4 = list[Dag3] | dict[str, Dag3]
type Dag5 = list[Dag4] | dict[str, Dag4]
type Dag6 = list[Dag5] | dict[str, Dag5]
type Dag7 = list[Dag6] | dict[str, Dag6]
type Clique1 = Clique2 | Clique3 | Clique4 | Clique5 | Clique6 | int
type Clique2 = Clique1 | Clique3 | Clique4 | Clique5 | Clique6 | int
type Clique3 = Clique1 | Clique2 | Clique4 | Clique5 | Clique6 | int
type Clique4 = Clique1 | Clique2 | Clique3 | Clique5 | Clique6 | int
type Clique5 = Clique1 | Clique2 | Clique3 | Clique4 | Clique6 | int
type Clique6 = Clique1 | Clique2 | Clique3 | Clique4 | Clique5 | int
type FnStrict[T] = Callable[[T], int]
type CallDag0[T] = T
type CallDag1[T] = CallDag0[T] | CallDag0[Callable[[int], str]]
type CallDag2[T] = CallDag1[T] | CallDag1[Callable[[str], str]]
type CallDag3[T] = CallDag2[T] | CallDag2[Callable[[int], str]]
type CallDag4[T] = CallDag3[T] | CallDag3[Callable[[str], str]]
type CallDag5[T] = CallDag4[T] | CallDag4[Callable[[int], str]]
type CallDag6[T] = CallDag5[T] | CallDag5[Callable[[str], str]]
type CallDag7[T] = CallDag6[T] | CallDag6[Callable[[int], str]]
type CallDag8[T] = CallDag7[T] | CallDag7[Callable[[str], str]]
type CallDag9[T] = CallDag8[T] | CallDag8[Callable[[int], str]]


class GenBox[T](BaseModel):
    v: T


_UNHASH_META = {"a": 1}
type GenDag0[T] = T
type GenDag1[T] = GenDag0[T] | GenDag0[GenBox[Annotated[int, _UNHASH_META]]]
type GenDag2[T] = GenDag1[T] | GenDag1[GenBox[Annotated[int, _UNHASH_META]]]
type GenDag3[T] = GenDag2[T] | GenDag2[GenBox[Annotated[int, _UNHASH_META]]]
type GenDag4[T] = GenDag3[T] | GenDag3[GenBox[Annotated[int, _UNHASH_META]]]
type GenDag5[T] = GenDag4[T] | GenDag4[GenBox[Annotated[int, _UNHASH_META]]]
type GenDag6[T] = GenDag5[T] | GenDag5[GenBox[Annotated[int, _UNHASH_META]]]
type GenDag7[T] = GenDag6[T] | GenDag6[GenBox[Annotated[int, _UNHASH_META]]]
type GenDag8[T] = GenDag7[T] | GenDag7[GenBox[Annotated[int, _UNHASH_META]]]


class _ArmedMeta:
    armed = False

    def __hash__(self) -> int:
        if self.armed:
            raise AssertionError("hash invoked")
        return 1

    def __eq__(self, other: object) -> bool:
        if self.armed:
            raise AssertionError("eq invoked")
        return self is other


_ARMED = _ArmedMeta()
type RecArmedAnn[T] = RecArmedAnn[Annotated[int, _ARMED]] | StrictPathAlias
type TupleDag0[X, Y] = X | Y
type TupleDag1[X, Y] = (
    TupleDag0[X, Y] | TupleDag0[tuple[()], Y] | TupleDag0[X, tuple[()]]
)
type TupleDag2[X, Y] = (
    TupleDag1[X, Y] | TupleDag1[tuple[()], Y] | TupleDag1[X, tuple[()]]
)
type TupleDag3[X, Y] = (
    TupleDag2[X, Y] | TupleDag2[tuple[()], Y] | TupleDag2[X, tuple[()]]
)
type TupleDag4[X, Y] = (
    TupleDag3[X, Y] | TupleDag3[tuple[()], Y] | TupleDag3[X, tuple[()]]
)
type TupleDag5[X, Y] = (
    TupleDag4[X, Y] | TupleDag4[tuple[()], Y] | TupleDag4[X, tuple[()]]
)
type TupleDag6[X, Y] = (
    TupleDag5[X, Y] | TupleDag5[tuple[()], Y] | TupleDag5[X, tuple[()]]
)
type TupleDag7[X, Y] = (
    TupleDag6[X, Y] | TupleDag6[tuple[()], Y] | TupleDag6[X, tuple[()]]
)
type TupleDag8[X, Y] = (
    TupleDag7[X, Y] | TupleDag7[tuple[()], Y] | TupleDag7[X, tuple[()]]
)
type TupleDag9[X, Y] = (
    TupleDag8[X, Y] | TupleDag8[tuple[()], Y] | TupleDag8[X, tuple[()]]
)
type TupleDag10[X, Y] = (
    TupleDag9[X, Y] | TupleDag9[tuple[()], Y] | TupleDag9[X, tuple[()]]
)


def test_check_refuses_strict_object_types_inside_whole_models_and_containers():
    class WholeField(BaseModel):
        sub: StrictPathField = StrictPathField(path=Path("b"))

    class WholeConfig(BaseModel):
        sub: StrictConfigPath = StrictConfigPath(path=Path("b"))

    class Listed(BaseModel):
        items: list[StrictConfigPath] = []

    class Mapped(BaseModel):
        items: dict[str, StrictPathField] = {}

    class Tupled(BaseModel):
        pair: tuple[StrictPathField, int] | None = None

    class ListedPaths(BaseModel):
        sub: StrictConfigListPath = StrictConfigListPath(paths=[Path("b")])

    class RootOfStrict(RootModel[StrictPathField]):
        pass

    class HoldsStrictRoot(BaseModel):
        r: StrictRootPath = StrictRootPath(Path("b"))

    class SecretWrap(BaseModel):
        direct: Secret[StrictPathField] | None = None
        custom: SecretStrictSub | None = None

    class AliasedWhole(BaseModel):
        sub: StrictSubAlias = StrictPathField(path=Path("b"))

    class NestedContainer(BaseModel):
        outer: Listed = Listed()

    assert refusal_of(WholeField) == (unmet("sub", "Path"),)
    assert refusal_of(WholeConfig) == (unmet("sub", "Path"),)
    assert refusal_of(Listed) == (unmet("items", "Path"),)
    assert refusal_of(Mapped) == (unmet("items", "Path"),)
    assert refusal_of(Tupled) == (unmet("pair", "Path"),)
    assert refusal_of(ListedPaths) == (unmet("sub", "Path"),)
    assert refusal_of(RootOfStrict) == (unmet("root", "Path"),)
    assert refusal_of(HoldsStrictRoot) == (unmet("r", "Path"),)
    assert refusal_of(SecretWrap) == (
        unmet("direct", "Path"),
        unmet("custom", "Path"),
    )
    assert refusal_of(AliasedWhole) == (unmet("sub", "Path"),)
    assert refusal_of(NestedContainer) == (unmet("outer.items", "Path"),)


def test_check_container_strict_false_and_nested_alias_precedence():
    class StrictWithLaxContainers(BaseModel):
        model_config = ConfigDict(strict=True)

        paths: list[Path] = Field([], strict=False)
        mapped: dict[str, Path] = Field({}, strict=False)
        tupled: tuple[Path, ...] = Field((), strict=False)
        opt_paths: list[Path] | None = Field(None, strict=False)
        pairs: list[tuple[int, int]] = Field([], strict=False)
        nested_lax: list[Annotated[list[Path], Strict(strict=False)]] = []

    class StrictWithLaxContainersHost(BaseModel):
        a: list[StrictWithLaxContainers] = []

    class StrictContainerElems(BaseModel):
        model_config = ConfigDict(strict=True)

        paths: list[Path] = Field([], strict=False)

    class StrictDictElems(BaseModel):
        model_config = ConfigDict(strict=True)

        mapped: dict[str, Path] = Field({}, strict=False)

    class StrictTupleElems(BaseModel):
        model_config = ConfigDict(strict=True)

        tupled: tuple[Path, ...] = Field((), strict=False)

    class StrictOptListElems(BaseModel):
        model_config = ConfigDict(strict=True)

        opt_paths: list[Path] | None = Field(None, strict=False)

    class StrictListTupleElems(BaseModel):
        model_config = ConfigDict(strict=True)

        pairs: list[tuple[int, int]] = Field([], strict=False)

    class StrictNestedLaxList(BaseModel):
        model_config = ConfigDict(strict=True)

        nested_lax: list[Annotated[list[Path], Strict(strict=False)]] = []

    class ContainerLaxCases(BaseModel):
        a: list[StrictContainerElems] = []
        b: list[StrictDictElems] = []
        c: list[StrictTupleElems] = []
        d: list[StrictOptListElems] = []
        e: list[StrictListTupleElems] = []
        f: list[StrictNestedLaxList] = []

    class NestedGenericAliases(BaseModel):
        boxed: BoxAlias[BoxAlias[StrictConfigPath]] = []
        listed_optional: list[OptAlias[OptAlias[StrictConfigPath]]] = []
        optional_path: OptAlias[OptAlias[StrictPathAlias]] = None

    class OuterOverridesInnerStrict(BaseModel):
        ann_strict: Annotated[LaxPathAlias, Strict(strict=True)] = Path("a")
        field_strict: LaxPathAlias = Field(Path("a"), strict=True)
        ann_none_after_true: Annotated[
            Path, Strict(strict=True), Strict(strict=None)
        ] = Path("a")
        field_none_after_true: Annotated[
            Path, Field(strict=True), Strict(strict=None)
        ] = Path("a")
        ann_lax: Annotated[StrictPathAlias, Strict(strict=False)] = Path("a")
        field_lax: StrictPathAlias = Field(Path("a"), strict=False)

    class CycleWithStrictHost(BaseModel):
        cyclic: CycleThenStrict = Path("a")
        diamond: list[Dag7] | StrictPathAlias = []
        clique: Clique1 | StrictPathAlias = 1

    class SafeStrictModelWithRelaxedScalars(BaseModel):
        model_config = ConfigDict(strict=True)

        opt_path: Path | None = Field(None, strict=False)
        none_after_false: Annotated[Path, Strict(strict=False), Strict(strict=None)] = (
            Path("a")
        )
        pair: tuple[int, int] = Field((1, 2), strict=False)
        paths: list[Annotated[Path, Strict(strict=False)]] = []

    class SafeRelaxedHost(BaseModel):
        sub: list[SafeStrictModelWithRelaxedScalars] = []
        ann_lax: Annotated[StrictPathAlias, Strict(strict=False)] = Path("a")
        field_lax: StrictPathAlias = Field(Path("a"), strict=False)
        mutual: MutualSafeA = 1

    assert refusal_of(StrictWithLaxContainersHost) == (unmet("a", "Path"),)
    assert refusal_of(ContainerLaxCases) == (
        unmet("a", "Path"),
        unmet("b", "Path"),
        unmet("c", "Path"),
        unmet("d", "Path"),
        unmet("e", "tuple"),
        unmet("f", "Path"),
    )
    assert refusal_of(NestedGenericAliases) == (
        unmet("boxed", "Path"),
        unmet("listed_optional", "Path"),
        unmet("optional_path", "Path"),
    )
    assert refusal_of(OuterOverridesInnerStrict) == (
        unmet("ann_strict", "Path"),
        unmet("field_strict", "Path"),
        unmet("ann_none_after_true", "Path"),
        unmet("field_none_after_true", "Path"),
    )
    assert refusal_of(CycleWithStrictHost) == (
        unmet("cyclic", "Path"),
        unmet("diamond", "Path"),
        unmet("clique", "Path"),
    )
    check(SafeRelaxedHost)
    assert (
        validation._unmet_in_type(
            GrowStrict[int], strict=False, propagate=False, seen=frozenset()
        )
        is None
    )
    assert (
        validation._unmet_in_type(
            GrowWithStrict[int], strict=None, propagate=False, seen=frozenset()
        )
        is Path
    )
    assert (
        validation._unmet_in_type(
            RecListStrict[int], strict=None, propagate=False, seen=frozenset()
        )
        is Path
    )
    assert (
        validation._unmet_in_type(
            RecAnnStrict[int], strict=None, propagate=False, seen=frozenset()
        )
        is Path
    )


def test_check_handles_callable_and_unhashable_generic_alias_diamonds():
    class CallableHost(BaseModel):
        x: CallDag9[int] | CallDag0[StrictPathAlias] = Path("a")

    class UnhashGenHost(BaseModel):
        x: GenDag8[int] | GenDag0[StrictPathAlias] = Path("a")

    assert refusal_of(CallableHost) == (unmet("x", "Path"),)
    assert refusal_of(UnhashGenHost) == (unmet("x", "Path"),)
    assert validation.type_key(Callable[[int], str]) != validation.type_key(
        Callable[[str], str]
    )
    assert validation.type_key(tuple[()]) == validation.type_key(tuple[()])
    assert validation.type_key(tuple[()]) != validation.type_key(list[()])
    assert validation.type_key(tuple[()]) != validation.type_key(
        validation.typing.Tuple
    )
    assert validation.unwrap_alias(FnStrict[int]) == Callable[[int], int]

    assert RecArmedAnn.__value__ is not None
    _ARMED.armed = True
    try:
        assert (
            validation._unmet_in_type(
                RecArmedAnn[int], strict=None, propagate=False, seen=frozenset()
            )
            is Path
        )
    finally:
        _ARMED.armed = False


def test_check_handles_empty_tuple_alias_diamond():
    class TupleDagHost(BaseModel):
        x: TupleDag10[int, str] | TupleDag0[StrictPathAlias, int] = Path("a")

    assert refusal_of(TupleDagHost) == (unmet("x", "Path"),)


def test_check_allows_relaxed_strict_containers_self_cycles_and_hidden_strict_fields():
    class SafeStrictContainers(BaseModel):
        inners: list[StrictInner] = []
        relaxed: StrictConfigRelaxed = StrictConfigRelaxed(path=Path("b"))
        holding_lax: StrictConfigHoldingLax = StrictConfigHoldingLax(
            lax=LaxPathSub(path=Path("b"))
        )
        hidden: StrictHiddenOnly = StrictHiddenOnly(when=date(2026, 2, 2))
        self_strict: list[SelfStrictSafe] = []
        cyclic_alias: CyclicIntList = 1
        secret_str: SecretStr | None = None

    check(SafeStrictContainers)
    assert (
        validation._unmet_in_type(
            Secret, strict=False, propagate=False, seen=frozenset()
        )
        is None
    )


def test_secret_redaction_respects_loc_by_alias_on_alias_name_swaps():
    class SwapAliasLoc(BaseModel):
        a: SecretStr = Field(SecretStr("init"), alias="x")
        b: int = Field(1, alias="a")

    class SwapFieldLoc(BaseModel):
        model_config = ConfigDict(loc_by_alias=False)

        a: SecretStr = Field(SecretStr("init"), alias="x")
        b: int = Field(1, alias="a")

    class SwapFieldLocNested(BaseModel):
        model_config = ConfigDict(loc_by_alias=False)

        a: dict[SecretStr, Item] = Field({}, alias="x")
        b: Item = Field(Item(name="ok"), alias="a")

    with pytest.raises(InputError) as refused_b:
        build(SwapAliasLoc, {"a": "not-an-int"})
    assert refused_b.value.problems[0].path == ("a",)
    assert refused_b.value.problems[0].kind == "int_parsing"
    assert refused_b.value.problems[0].message != NOT_ACCEPTED

    with pytest.raises(InputError) as refused_a:
        build(SwapAliasLoc, {"x": 123})
    assert refused_a.value.problems == (Problem(("x",), "string_type", NOT_ACCEPTED),)

    with pytest.raises(InputError) as refused_field_b:
        build(SwapFieldLoc, {"a": "not-an-int"})
    assert refused_field_b.value.problems[0].path == ("b",)
    assert refused_field_b.value.problems[0].message != NOT_ACCEPTED

    with pytest.raises(InputError) as refused_field_a:
        build(SwapFieldLoc, {"x": 123})
    assert refused_field_a.value.problems == (
        Problem(("a",), "string_type", NOT_ACCEPTED),
    )

    with pytest.raises(InputError) as refused_nested_b:
        build(SwapFieldLocNested, {"a": {"name": "ok", "typo": 1}})
    assert refused_nested_b.value.problems == (
        Problem(("a", "typo"), "unknown_key", "no setting is read under this key"),
    )

    with pytest.raises(InputError) as refused_nested_a:
        build(SwapFieldLocNested, {"x": {SECRET: {"name": "ok", "typo": 1}}})
    assert refused_nested_a.value.problems == (
        Problem(("x",), "unknown_key", NOT_ACCEPTED),
    )
    assert SECRET not in str(refused_nested_a.value)


def test_extra_forbid_with_loc_by_alias_false_deduplicates_unknown_keys():
    class InnerForbidPop(BaseModel):
        model_config = ConfigDict(extra="forbid", populate_by_name=True)

        user_name: str = Field("", alias="userName")

    class OuterNoAliasLoc(BaseModel):
        model_config = ConfigDict(loc_by_alias=False, extra="forbid")

        inner: ForbidSub = Field(ForbidSub(), alias="in")
        whole: ForbidSub = Field(ForbidSub(x=2), alias="wh")
        items: list[ForbidSub] = Field([], alias="it")
        pop: InnerForbidPop = Field(InnerForbidPop(), alias="p")

    assert problems_of(OuterNoAliasLoc, {"in": {"typo": 1}}) == [
        (("in", "typo"), "unknown_key"),
    ]
    assert problems_of(OuterNoAliasLoc, {"wh": {"typo": 1}}) == [
        (("wh", "typo"), "unknown_key"),
    ]
    assert problems_of(OuterNoAliasLoc, {"it": [{"typo": 1}]}) == [
        (("it", 0, "typo"), "unknown_key"),
    ]
    assert problems_of(OuterNoAliasLoc, {"p": {"userName": "a", "user_name": "b"}}) == [
        (("p", "user_name"), "given_twice")
    ]
    assert problems_of(OuterNoAliasLoc, {"typo": 1}) == [(("typo",), "unknown_key")]


def test_cyclic_optional_root_model_builds_none_without_hanging():
    assert build(CyclicRoot, None).settings.root is None


def test_required_root_model_given_undefined_is_missing():
    class RequiredInt(RootModel[int]):
        pass

    class RequiredAny(RootModel[Any]):
        pass

    class DefaultedInt(RootModel[int]):
        root: int = 5

    for model in (RequiredInt, RequiredAny):
        with pytest.raises(InputError) as refused:
            build(model, validation.PydanticUndefined)
        assert refused.value.problems == (Problem((), "missing", "Field required"),)

    assert build(DefaultedInt, validation.PydanticUndefined).settings == DefaultedInt(5)
