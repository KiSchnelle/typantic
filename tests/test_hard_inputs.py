"""The hard command lines, run through the command line."""

import enum
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Any

import pytest
from harness import invoke
from pydantic import (
    AliasChoices,
    BaseModel,
    Field,
    Json,
    RootModel,
    SecretBytes,
    SecretStr,
    field_validator,
)

from typantic.app import App
from typantic.command import AppError
from typantic.markers import Hint


class Color(enum.Enum):
    RED = "red"
    BLUE = "blue"


class Window(BaseModel):
    low: int = 0
    high: float = 1.0


class Main(BaseModel):
    """A command with one setting of each kind of option."""

    name: str = "n"
    count: int = 1
    ratio: float = 0.5
    either: int | str = 0
    maybe: str | None = "x"
    flag: Annotated[bool, Hint(short="-f")] = False
    tri: bool | None = None
    color: Color = Color.RED
    tags: list[str] = ["a"]
    ids: list[int] | None = None
    size: tuple[int, int] = (2, 2)
    opt_size: tuple[int, int] | None = (1, 1)
    doc: dict[str, int] = {}
    window: Window | None = None
    out: Annotated[Path, Hint(short="-o", envvar="MAIN_OUT")] = Path("out")
    files: Annotated[list[Path], Hint(positional=True)] = []
    token: Annotated[SecretStr | None, Hint(envvar="MAIN_TOKEN")] = None


def record(settings):
    return None


def go(model, *argv, function=record, **keywords):
    app = App("imgtool")
    app.add(model, function, name="go")
    return invoke(app, ["go", *argv], **keywords)


# Tokens, the reading of a text, booleans, repeated options, tuples, JSON values
# and nested models: each line builds these values.
@pytest.mark.parametrize(
    ("argv", "values"),
    [
        (["--name", "v"], {"name": "v"}),
        (["--name=v=w"], {"name": "v=w"}),
        (["--name="], {"name": ""}),
        (["--name", ""], {"name": ""}),
        (["--count", "-5"], {"count": -5}),
        (["--name=-x"], {"name": "-x"}),
        (["a.txt", "--count", "3", "b.txt"], {"files": [Path("a.txt"), Path("b.txt")]}),
        (["--", "-a.txt", "--count"], {"files": [Path("-a.txt"), Path("--count")]}),
        (["-", "x"], {"files": [Path("-"), Path("x")]}),
        (["-o", "x", "-f"], {"out": Path("x"), "flag": True}),
        (["--count", "1", "--count", "2"], {"count": 2}),
        (["--flag", "--no-flag"], {"flag": False}),
        (["--either", "7"], {"either": 7}),
        (["--either", '"7"'], {"either": "7"}),
        (["--either", "abc"], {"either": "abc"}),
        (["--name", '"q"'], {"name": '"q"'}),
        (["--name", "007"], {"name": "007"}),
        (["--maybe", "null"], {"maybe": None}),
        (["--maybe", '"null"'], {"maybe": "null"}),
        (["--ratio", "1e3"], {"ratio": 1000.0}),
        (["--color", "blue"], {"color": Color.BLUE}),
        (["--tri=null"], {"tri": None}),
        (["--tri=yes"], {"tri": True}),
        ([], {"tags": ["a"], "window": None, "ids": None}),
        (["--tags", "[]"], {"tags": []}),
        (["--ids", "null"], {"ids": None}),
        (["--ids", "1", "--ids", "2"], {"ids": [1, 2]}),
        (["--size", "3", "4"], {"size": (3, 4)}),
        (["--opt-size=null"], {"opt_size": None}),
        (["--doc", '{"a": 1}'], {"doc": {"a": 1}}),
        (["--window-low", "3"], {"window": Window(low=3)}),
    ],
)
def test_a_line_builds_its_values(argv, values):
    ran = go(Main, *argv)

    assert ran.exit_code == 0, ran.stderr
    assert {name: getattr(ran.settings, name) for name in values} == values


@pytest.mark.parametrize(
    ("argv", "said"),
    [
        (["--name", "-x"], "--name: needs a value (a value that starts with a dash"),
        (["--name", "--count", "3"], "--name: needs a value"),
        (["-fo", "x"], "-fo: not an option (short flags are not combined"),
        (["--colour", "red"], "--colour: no such option; did you mean --color?"),
        (["--cou", "3"], "--cou: no such option"),
        (["--count", "1" * 5000], "--count: a whole number of more than 4300 digits"),
        (["--no-tri=1"], "--no-tri: takes no value"),
        (
            ["a.txt", "--flag", "false"],
            "--flag: takes no value as the next word; write --flag=false or --no-flag",
        ),
        (["--ids", "1", "--ids", "[]"], "--ids: [] and null stand alone"),
        (["--size", "3"], "--size: needs 2 values"),
        (["--size=3"], "--size: takes 2 values"),
        (["--doc", "{secret-ish text"], "--doc: not JSON: Expecting property name"),
        (["--doc", "@/no/such/file.json"], "--doc: the file cannot be read"),
        (["--doc", "[" * 100_000 + "]" * 100_000], "--doc: a document nested deeper"),
        (["--doc", '{"a": NaN}'], "--doc: NaN and Infinity are not JSON"),
        (["--nope"], "--nope: no such option"),
    ],
)
def test_a_line_is_refused_with_its_reason(argv, said):
    ran = go(Main, *argv)

    assert ran.exit_code == 2
    assert f"error: {said}" in ran.stderr
    assert "secret-ish" not in ran.stderr


def test_a_json_value_is_read_from_a_file_or_standard_input(tmp_path):
    path = tmp_path / "d.json"
    path.write_text('{"b": 2}', encoding="utf-8")

    assert go(Main, "--doc", f"@{path}").settings.doc == {"b": 2}
    assert go(Main, "--doc", "@-", stdin='{"z": 3}').settings.doc == {"z": 3}


# Reading a text beside booleans and decimals.
class BoolNum(BaseModel):
    workers: bool | int = 0
    share: bool | float = 0.0
    price: Annotated[Any, Field()] = None


class Money(BaseModel):
    price: Decimal = Decimal(0)


def test_a_whole_number_beside_a_boolean_is_the_number():
    workers = go(BoolNum, "--workers", "1", "--share", "1").settings

    assert type(workers.workers) is int
    assert workers.share == 1
    assert workers.share is not True
    assert go(BoolNum, "--workers", "true").settings.workers is True


@pytest.mark.parametrize("text", ["0.10000000000000000001", "1.50"])
def test_a_decimal_keeps_every_digit(text):
    assert str(go(Money, "--price", text).settings.price) == text


# Environment variables and precedence.
def test_the_environment_wins_over_the_default_and_the_line_over_both():
    env = {"MAIN_OUT": "from-env"}

    assert go(Main, env=env).settings.out == Path("from-env")
    assert go(Main, "-o", "flag", env=env).settings.out == Path("flag")
    assert go(Main, env={"MAIN_OUT": ""}).settings.out == Path("out")


# Secrets.
class Needs(BaseModel):
    user: str = "u"
    token: SecretStr
    pin: Annotated[SecretBytes, Field(min_length=3)] = SecretBytes(b"xyz")

    @field_validator("token")
    @classmethod
    def _no_space(cls, value):
        if " " in value.get_secret_value():
            msg = f"no spaces allowed in {value.get_secret_value()!r}"
            raise ValueError(msg)
        return value


class Aliased(BaseModel):
    token: SecretStr = Field(validation_alias=AliasChoices("tok", "token"))


class RootSecret(RootModel[SecretStr]):
    pass


def test_a_secret_flag_works_and_warns_without_a_quote(tmp_path):
    path = tmp_path / "tok"
    path.write_text("from-file\n", encoding="utf-8")

    typed = go(Main, "--token", "abc")
    filed = go(Main, "--token", f"@{path}")
    piped = go(Main, "--token", "@-", stdin="from-stdin\n")
    varied = go(Main, env={"MAIN_TOKEN": "from-env"})

    assert typed.settings.token.get_secret_value() == "abc"
    assert "warning" in typed.stderr
    assert "abc" not in typed.stderr
    assert filed.settings.token.get_secret_value() == "from-file"
    assert piped.settings.token.get_secret_value() == "from-stdin"
    assert varied.settings.token.get_secret_value() == "from-env"
    assert (filed.stderr, piped.stderr, varied.stderr) == ("", "", "")


class Inside(BaseModel):
    token: Json[SecretStr] = '"default-s3cret"'


def test_a_secret_inside_a_json_text_is_warned_about_and_never_shown():
    typed = go(Inside, "--token", '"typed-s3cret"')
    refused = go(Inside, "--token", "not-json-s3cret")

    assert typed.settings.token.get_secret_value() == "typed-s3cret"
    assert typed.stderr.startswith("warning: --token: a secret given on the command")
    assert "s3cret" not in typed.stderr
    assert refused.stderr.endswith("error: --token: the value is not accepted\n")


def test_a_required_secret_is_asked_for_only_at_a_terminal():
    asked = go(Needs, terminal=True, answers=["typed"])
    refused = go(Needs)

    assert asked.settings.token.get_secret_value() == "typed"
    assert (refused.exit_code, refused.stderr) == (
        2,
        "error: --token or token in the config file: required\n",
    )


@pytest.mark.parametrize(
    ("argv", "hidden"),
    [
        (["--token", "has space-SECRETVALUE"], "SECRETVALUE"),
        (["--token", "ok", "--pin", "k3y-\udcff\udcfe"], "k3y"),
        (["--tokenSECRETVALUE"], "SECRETVALUE"),
        (["--token:SECRETVALUE"], "SECRETVALUE"),
        (["-token=SECRETVALUE"], "SECRETVALUE"),
        (["-tokenSECRETVALUE"], "SECRETVALUE"),
        (["---token=SECRETVALUE"], "SECRETVALUE"),
        (["--tokne", "SECRETVALUE"], "SECRETVALUE"),
    ],
)
def test_a_problem_at_a_secret_never_shows_it(argv, hidden):
    ran = go(Needs, *argv)

    assert ran.exit_code == 2
    assert hidden not in ran.stderr


class Upload(BaseModel):
    folder: Annotated[Path, Hint(positional=True)]
    token: SecretStr | None = None

    @field_validator("folder")
    @classmethod
    def exists(cls, folder: Path) -> Path:
        if not folder.is_dir():
            msg = f"{folder} is no folder"
            raise ValueError(msg)
        return folder


def test_the_word_after_a_mistyped_flag_is_neither_counted_nor_validated(tmp_path):
    mistyped = go(Upload, "--tokn", "s3cr3t", str(tmp_path))
    colour = go(Main, "--colour", "blue")

    assert (mistyped.exit_code, mistyped.stderr) == (
        2,
        "error: --tokn: no such option; did you mean --token?\n",
    )
    assert (colour.exit_code, colour.stderr) == (
        2,
        "error: --colour: no such option; did you mean --color?\n",
    )


def test_a_secret_behind_choices_and_a_root_secret_are_asked_for():
    aliased = go(Aliased, terminal=True, answers=["typed"])
    rooted = App("imgtool")
    rooted.add(RootSecret, record, name="go")

    assert aliased.settings.token.get_secret_value() == "typed"
    asked = invoke(rooted, ["go"], terminal=True, answers=["typed"])
    assert asked.settings.root.get_secret_value() == "typed"
    assert (
        invoke(rooted, ["go"]).stderr == "error: --value or the config file: required\n"
    )


# Root models.
class RootWindow(RootModel[Window]):
    pass


class RootList(RootModel[list[int]]):
    pass


def test_a_root_model_takes_its_value_as_one_option():
    window = go(RootWindow, "--value", '{"low": 5}')
    listed = go(RootList, "--value", "1", "--value", "2")

    assert window.settings.root == Window(low=5)
    assert listed.settings.root == [1, 2]


# Errors and exit codes.
def broken(settings):
    return 1 / 0


def interrupted(settings):
    raise KeyboardInterrupt


def test_every_problem_is_reported_and_each_names_its_flag():
    misread = go(Main, "--ratio", "y", "--zzz", "--size", "1")
    ran = go(Main, "--ratio", "y", "--count", "z", env={"MAIN_OUT": ""})

    assert (misread.exit_code, ran.exit_code) == (2, 2)
    assert misread.stderr.splitlines() == [
        "error: --zzz: no such option",
        "error: --size: needs 2 values",
    ]
    assert ran.stderr.splitlines() == [
        (
            "error: --count: Input should be a valid integer, unable to parse string "
            "as an integer"
        ),
        (
            "error: --ratio: Input should be a valid number, unable to parse string as "
            "a number"
        ),
    ]


@pytest.mark.parametrize(
    ("argv", "function", "code"),
    [
        ([], broken, 1),
        ([], interrupted, 130),
        (["--nope"], record, 2),
        (["--nope", "--help"], record, 0),
    ],
)
def test_each_way_a_run_ends_has_its_exit_status(argv, function, code):
    assert go(Main, *argv, function=function).exit_code == code


# Models the command line refuses when the command is built.
class Inner(BaseModel):
    b: int = 0


class Collide(BaseModel):
    a_b: int = 0
    a: Inner | None = None


class Reserved(BaseModel):
    config: str = "x"
    help: str = "y"


class NoX(BaseModel):
    x: bool = False
    no_x: int = 0


class SecretPos(BaseModel):
    pair: Annotated[tuple[SecretStr, int], Hint(positional=True)]


class Version(BaseModel):
    version: str = "1"


@pytest.mark.parametrize(
    ("model", "said"),
    [
        (Collide, "a_b, a.b: each takes --a-b"),
        (Reserved, "config: it would take --config"),
        (Reserved, "help: it would take --help"),
        (NoX, "x, no_x: each takes --no-x"),
        (SecretPos, "pair: it holds a secret, which a positional would show"),
    ],
)
def test_a_model_the_command_line_cannot_serve_is_refused(model, said):
    with pytest.raises(AppError) as refused:
        go(model)

    assert any(said in problem for problem in refused.value.problems)


def test_a_setting_named_like_an_app_option_is_free_in_a_command():
    assert go(Version, "--version", "2").settings == Version(version="2")
