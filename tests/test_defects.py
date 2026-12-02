"""Cases a generated command line has got wrong before, each held to its rule."""

import enum
import io
import sys
from collections.abc import Callable, Hashable
from typing import Annotated, Any, Literal, NamedTuple

import pytest
from harness import check, command, invoke
from pydantic import (
    AliasChoices,
    AliasPath,
    BaseModel,
    BeforeValidator,
    Field,
    RootModel,
    Secret,
    SecretBytes,
    SecretStr,
)
from pydantic.json_schema import SkipJsonSchema

from typantic.app import App
from typantic.command import AppError
from typantic.entry import VARIABLE
from typantic.markers import Hint
from typantic.options import Default
from typantic.validation import NOT_ACCEPTED


def record(settings):
    return None


def one(model, **keywords):
    app = App("imgtool")
    app.add(model, record, name="run", **keywords)
    return app


def run(model, *argv, **keywords):
    return invoke(one(model), ["run", *argv], **keywords)


def options_of(model):
    return {option.name: option for option in command(one(model), "run").options()}


def refusal(model):
    with pytest.raises(AppError) as refused:
        check(one(model))
    return refused.value.problems


# A flag's text read at items and slots.
class Angles(BaseModel):
    levels: list[Literal[1, 2, 3]] = []
    pair: tuple[Literal[0, 90], int] = (0, 0)


def test_an_item_or_a_slot_of_a_literal_of_numbers_is_read_as_its_number():
    ran = run(Angles, "--levels", "2", "--pair", "90", "1")

    assert ran.settings == Angles(levels=[2], pair=(90, 1))


# A validator in front of a type reads the text.
def kibibytes(value):
    if isinstance(value, str) and value.endswith("k"):
        return int(value[:-1]) * 1024
    return value


def lower(value):
    return value.lower() if isinstance(value, str) else value


class Shade(enum.Enum):
    RED = "red"
    BLUE = "blue"


class Sized(BaseModel):
    size: Annotated[int, BeforeValidator(kibibytes)] = 0
    sizes: list[Annotated[int, BeforeValidator(kibibytes)]] = []
    shade: Annotated[Shade, BeforeValidator(lower)] = Shade.RED


def test_a_validator_in_front_of_a_type_reads_the_flags_text():
    ran = run(Sized, "--size", "4k", "--sizes", "2k", "--shade", "BLUE")

    assert ran.settings == Sized(size=4096, sizes=[2048], shade=Shade.BLUE)


# A nested default made by a factory is one value.
class Holder(BaseModel):
    weights: dict[str, int] = {"class": 1}
    level: int = 1


class Made(BaseModel):
    part: Holder = Field(default_factory=lambda: Holder(weights={"made": 3}, level=3))


def test_a_nested_default_made_by_a_factory_is_one_value_and_builds_it():
    options = options_of(Made)

    assert list(options) == ["part"]
    assert options["part"].kind == "json"
    assert run(Made).settings.part == Holder(weights={"made": 3}, level=3)
    assert run(Made, "--part", '{"level": 5}').settings.part == Holder(level=5)


def test_a_nested_default_made_by_a_factory_shows_no_class_default():
    option = options_of(Made)["part"]

    assert option.default == Default("computed")


# A setting typed as a root model is one value, with its required mark.
class AllDefaults(BaseModel):
    size: int = 1


class Rooted(RootModel[AllDefaults]):
    pass


class HoldsRooted(BaseModel):
    wrapped: Rooted


def test_a_required_root_model_setting_is_required_and_one_value():
    option = options_of(HoldsRooted)["wrapped"]

    assert (option.kind, option.required) == ("json", True)
    assert (
        run(HoldsRooted).stderr
        == "error: --wrapped or wrapped in the config file: required\n"
    )
    assert run(HoldsRooted, "--wrapped", "{}").settings == HoldsRooted(
        wrapped=Rooted(AllDefaults()),
    )


# A list of booleans is a repeated option, never a pair.
class Checks(BaseModel):
    checks: Annotated[list[bool], Hint(flag="--check")] = []
    no_check: int = 0


def test_a_list_of_booleans_takes_its_items_by_rule_t():
    ran = run(Checks, "--check", "true", "--check", "false", "--no-check", "5")

    assert ran.settings == Checks(checks=[True, False], no_check=5)


# A choice of members spelled alike.
class Alike(BaseModel):
    mixed: Literal[1, "1"] = 1


def test_a_choice_of_members_spelled_alike_is_told_apart_by_quotes():
    assert run(Alike, "--mixed", "1").settings.mixed == 1
    assert run(Alike, "--mixed", '"1"').settings.mixed == "1"


# A secret of its own type, and one pydantic marks inside a tuple.
class Generic(BaseModel):
    pin: Secret[int]
    login: tuple[str, SecretStr] = ("guest", SecretStr("-"))


def test_a_generic_secret_and_a_secret_slot_are_secret_and_asked_for():
    typed = run(Generic, "--pin", "987654", "--login", '["bob", "hidden-text"]')
    asked = run(Generic, terminal=True, answers=["1234"])

    assert typed.settings.pin.get_secret_value() == 987654
    assert typed.stderr.count("warning: ") == 2
    assert "987654" not in typed.stderr
    assert "hidden-text" not in typed.stderr
    assert asked.settings.pin.get_secret_value() == 1234


# A default that is one value is stated whole.
class Tag(BaseModel):
    color: str = "black"


class First(BaseModel):
    kind: Literal["first"] = "first"
    name: str = "x"
    tag: Tag = Tag()


class Second(BaseModel):
    kind: Literal["second"] = "second"


class Tagged(BaseModel):
    pick: Annotated[First | Second, Field(discriminator="kind")] = First(
        name="y",
        tag=Tag(color="red"),
    )


def test_a_default_that_is_one_value_is_stated_whole():
    option = options_of(Tagged)["pick"]

    assert option.default == Default(
        "stated",
        {"kind": "first", "name": "y", "tag": {"color": "red"}},
    )


# A document that cannot be read is refused without a quote.
class Logins(BaseModel):
    login: dict[str, SecretStr] = {}


@pytest.mark.parametrize(
    "text",
    [
        "password: !!float sample-text-123\n",
        '{"password": "sample-text-123\n',
        '{"password": "sample-text-123" "x"}',
    ],
)
def test_a_document_that_cannot_be_read_is_refused_without_a_quote(tmp_path, text):
    path = tmp_path / "login.yaml"
    path.write_text(text, encoding="utf-8")

    ran = run(Logins, "--login", f"@{path}")

    assert ran.exit_code == 2
    assert "sample-text-123" not in ran.stderr
    assert " line " in ran.stderr


# A type pydantic cannot describe.
class NeedsHook(BaseModel):
    hook: Callable[[], None] | None


class SkipsHook(BaseModel):
    hook: SkipJsonSchema[Callable[[], None]] = print
    size: int = 0


class NeedsSkipped(BaseModel):
    hook: SkipJsonSchema[Callable[[], None]]


def test_a_required_setting_no_input_can_set_is_refused():
    assert refusal(NeedsHook) == (
        (
            "command 'run': hook: required, but cannot be set: pydantic cannot "
            "describe its type: core_schema.CallableSchema"
        ),
    )
    assert refusal(NeedsSkipped) == (
        (
            "command 'run': hook: required, but cannot be set: pydantic's schema "
            "leaves it out"
        ),
    )


def test_a_setting_the_schema_leaves_out_has_no_option():
    ran = run(SkipsHook, "--hook=null")

    assert options_of(SkipsHook)["hook"].kind == "none"
    assert ran.stderr == "error: --hook: no such option\n"


# A NamedTuple with a defaulted slot is one JSON value.
class Pair(NamedTuple):
    x: int
    y: int = 0


class Points(BaseModel):
    one: Pair | None = None
    many: list[Pair] = []


def test_a_named_tuple_takes_one_document():
    ran = run(Points, "--one", "[1, 2]", "--many", '[[1, 2], {"x": 3}]')

    assert ran.settings == Points(one=Pair(1, 2), many=[Pair(1, 2), Pair(3, 0)])


# A list of values no input satisfies.
class Hooks(BaseModel):
    hooks: list[Callable[[], None]] = []


def test_a_list_of_values_no_input_satisfies_is_one_json_value():
    assert options_of(Hooks)["hooks"].kind == "json"
    assert run(Hooks, "--hooks", "[]").settings == Hooks()


# A type whose schema is empty takes one text.
class Keyed(BaseModel):
    key: Hashable = "k"


def test_a_setting_whose_schema_takes_anything_takes_its_text():
    assert run(Keyed, "--key", "abc").settings == Keyed(key="abc")


# A document nested too deep.
class Rows(BaseModel):
    rows: list[dict[str, int]] = []


def test_a_document_nested_too_deep_is_a_usage_error():
    ran = run(Rows, "--rows", "[" * 100_000 + "]" * 100_000)

    assert (ran.exit_code, ran.stderr) == (
        2,
        "error: --rows: a document nested deeper than 100 levels is not read\n",
    )


# A fixed default without a JSON form is not called computed.
class Callbacks(BaseModel):
    hooks: dict[str, Any] = {"cb": print}


def test_a_fixed_default_without_a_json_form_is_not_a_factorys():
    assert options_of(Callbacks)["hooks"].default == Default("unstated")


# A secret that is no text is never shown.
class Keys(BaseModel):
    key: Annotated[SecretBytes, Hint(envvar="APP_KEY")] = SecretBytes(b"k")
    keys: list[SecretBytes] = []


@pytest.mark.parametrize(
    ("argv", "env", "expected"),
    [
        (["--key", "part-of-value\udcff"], {}, NOT_ACCEPTED),
        (
            ["--keys", '["part-of-value\\udcff"]'],
            {},
            "a lone surrogate is no character, and is not read",
        ),
        ([], {"APP_KEY": "part-of-value\udcff"}, NOT_ACCEPTED),
    ],
)
def test_a_secret_that_is_not_utf8_is_never_shown(argv, env, expected):
    ran = run(Keys, *argv, env=env)

    assert ran.exit_code == 2
    assert "part-of-value" not in ran.stderr
    assert expected in ran.stderr


# A root model left out.
def test_a_root_model_left_out_is_named_by_its_option_and_a_secret_asked_for():
    def root(model):
        app = App("imgtool")
        app.add(model, record, name="")
        return app

    assert (
        invoke(root(RootModel[list[int]]), []).stderr
        == "error: --value or the config file: required\n"
    )
    assert (
        invoke(root(RootModel[int]), []).stderr
        == "error: --value or the config file: required\n"
    )
    asked = invoke(root(RootModel[SecretStr]), [], terminal=True, answers=["typed"])
    assert asked.settings.root.get_secret_value() == "typed"


# A model with a setting that cannot be set is described and runs.
class WithHook(BaseModel):
    name: str = "n"
    hook: Callable[[str], None] = print


def test_a_model_with_a_callable_setting_is_described_and_runs():
    app = one(WithHook)

    described = invoke(app, [], env={VARIABLE: "describe"}).stdout

    assert '"description"' in described
    assert '"error"' not in described
    assert invoke(app, ["run", "--name", "x"]).settings == WithHook(name="x")


# Every input key of a secret counts.
class Choices(BaseModel):
    token: SecretStr = Field(validation_alias=AliasChoices("tok", "token"))


class Pathed(BaseModel):
    token: SecretStr = Field(
        validation_alias=AliasChoices(AliasPath("auth", "token"), "token"),
    )


@pytest.mark.parametrize("model", [Choices, Pathed])
def test_a_secret_behind_alias_choices_is_asked_for(model):
    ran = run(model, terminal=True, answers=["typed"])

    assert ran.settings.token.get_secret_value() == "typed"


# A positional setting that holds a secret.
@pytest.mark.parametrize("annotation", [tuple[SecretStr, int], dict[str, SecretStr]])
def test_a_positional_setting_that_holds_a_secret_is_refused(annotation):
    class Positional(BaseModel):
        value: Annotated[annotation, Hint(positional=True)]

    problems = refusal(Positional)

    assert "command 'run': value: it holds a secret, which a positional would show" in (
        problems
    )


# No terminal, or a closed standard input.
class Token(BaseModel):
    token: SecretStr


def test_with_standard_input_closed_the_missing_secret_stands(capsys, monkeypatch):
    monkeypatch.setattr(sys, "stdin", None)

    with pytest.raises(SystemExit) as ended:
        one(Token).main(["run"])

    assert ended.value.code == 2
    assert (
        capsys.readouterr().err
        == "error: --token or token in the config file: required\n"
    )


class Terminal(io.StringIO):
    def isatty(self):
        return True


def refuse(prompt):
    msg = "the test process's terminal is never read"
    raise AssertionError(msg)


def test_the_harness_never_reads_the_test_processs_terminal(monkeypatch):
    monkeypatch.setattr(sys, "stdin", Terminal())
    monkeypatch.setattr("getpass.getpass", refuse)

    ran = run(Token)

    assert ran.stderr == "error: --token or token in the config file: required\n"


# Strictness is not kept, and a deep document is refused cleanly.
class Node(BaseModel):
    children: list["Node"] = []


class Forest(BaseModel):
    tree: list[Node] = []


def test_a_document_too_deep_for_a_recursive_model_is_refused_cleanly():
    deep = '{"children": [' * 75 + "]}" * 75

    ran = run(Forest, "--tree", f"[{deep}]")

    assert ran.exit_code == 2
    assert ran.stderr == (
        "error: --tree: a document nested deeper than 100 levels is not read\n"
    )


class Rate(BaseModel):
    rate: float = Field(1.0, strict=True)


def test_an_exponent_at_a_strict_float_builds_the_number():
    assert run(Rate, "--rate", "1e-4").settings == Rate(rate=1e-4)


# A setting read only through an alias path.
class Indexed(BaseModel):
    first: int = Field(1, validation_alias=AliasPath("a", 0))
    size: int = 2


class NeedsIndexed(BaseModel):
    first: int = Field(validation_alias=AliasPath("a", 0))


def test_a_setting_read_only_through_an_alias_path_has_no_option_beside_others():
    check(one(Indexed))

    assert run(Indexed, "--size", "3").settings == Indexed(size=3)
    assert refusal(NeedsIndexed) == (
        (
            "command 'run': first: required, but cannot be set: it is read only "
            "through an alias path"
        ),
    )
