"""A config file is one more source of what was given, below variables and flags."""

from pathlib import Path
from typing import Annotated, Literal

import pytest
from harness import invoke
from pydantic import (
    AliasChoices,
    AliasPath,
    BaseModel,
    ConfigDict,
    Field,
    RootModel,
    SecretStr,
    model_validator,
)

from typantic.app import App
from typantic.markers import AppliesWhen, Hint
from typantic.validation import NOT_ACCEPTED

NOT_AN_INTEGER = "Input should be a valid integer, unable to parse string as an integer"


class Window(BaseModel):
    low: int = 0
    high: int = 1

    @model_validator(mode="after")
    def ordered(self):
        if self.low > self.high:
            msg = "low must not exceed high"
            raise ValueError(msg)
        return self


class Export(BaseModel):
    """Export every image in a folder."""

    source: Annotated[Path, Hint(positional=True)]
    count: Annotated[int, Hint(envvar="EXPORT_COUNT")] = 1
    format: Literal["png", "jpeg"] = "png"
    level: Annotated[int, AppliesWhen(format="jpeg")] = 5
    window: Window | None = Field(None, validation_alias=AliasChoices("window", "win"))
    tags: list[str] = []
    labels: dict[str, int] = {}
    token: SecretStr | None = None

    @model_validator(mode="after")
    def enough(self):
        if self.count > 99:
            msg = "at most 99 images"
            raise ValueError(msg)
        return self


class Level(RootModel[Annotated[int, Hint(envvar="LEVEL")]]):
    root: Annotated[int, Hint(envvar="LEVEL")] = 3


class Sizes(RootModel[list[int]]):
    pass


def nothing(settings):
    return None


def make_app():
    app = App("imgtool")
    app.add(Export, nothing, name="export")
    app.add(Export, nothing, name="batch", file_only=True)
    app.add(Level, nothing, name="level")
    app.add(Sizes, nothing, name="sizes")
    return app


APP = make_app()


@pytest.fixture
def written(tmp_path, monkeypatch):
    """Write a config file into the working directory, and name it."""
    monkeypatch.chdir(tmp_path)

    def write(text, name="c.yaml"):
        Path(name).write_text(text, encoding="utf-8")
        return name

    return write


# The file is below the variables and the line.
def test_a_file_gives_settings_below_the_variables_and_the_line(written):
    path = written("source: photos\ncount: 3\ntags: [a, b]\nformat: jpeg\n")

    ran = invoke(APP, ["export", "--config", path, "--tags", "x"])
    env = invoke(APP, ["export", "--config", path], env={"EXPORT_COUNT": "4"})

    assert ran.exit_code == 0
    assert ran.given == {
        "source": "photos",
        "count": 3,
        "tags": ["x"],
        "format": "jpeg",
    }
    assert ran.settings.source == Path("photos")
    assert env.settings.count == 4


def test_a_nested_model_is_merged_per_inner_key_under_any_of_its_keys(written):
    path = written("win:\n  low: 1\n  high: 9\n")

    ran = invoke(APP, ["export", "a", "--config", path, "--window-low", "2"])

    assert ran.given == {"source": "a", "window": {"low": 2, "high": 9}}
    assert ran.settings.window == Window(low=2, high=9)


def test_none_for_an_optional_nested_model_is_given_in_the_file(written):
    path = written("window: null\n")

    ran = invoke(APP, ["export", "a", "--config", path])

    assert (ran.exit_code, ran.settings.window) == (0, None)


def test_a_root_models_file_holds_its_value(written):
    sizes = invoke(APP, ["sizes", "--config", written("[3, 4]\n")])
    level = invoke(APP, ["level", "--config", written("5\n", "l.yaml")])
    over = invoke(APP, ["level", "--config", "l.yaml", "--value", "6"])

    bad = invoke(APP, ["sizes", "--config", written("[3, x]\n", "s.yaml")])
    wrong = invoke(APP, ["level", "--config", written("x\n", "w.yaml")])

    assert sizes.settings.root == [3, 4]
    assert level.settings.root == 5
    assert over.settings.root == 6
    assert bad.stderr == f"error: s.yaml: [1]: {NOT_AN_INTEGER}\n"
    assert wrong.stderr == f"error: w.yaml: {NOT_AN_INTEGER}\n"


def test_a_json_file_is_a_config_file_too(written):
    path = written('{"source": "a", "count": 2}', "c.json")

    assert invoke(APP, ["export", "--config", path]).settings.count == 2


def test_a_secret_written_in_a_file_is_read_and_never_shown(written):
    path = written("source: a\ntoken: s3cret\n")
    bad = written("source: a\ntoken: [s3cret]\n", "bad.yaml")

    ran = invoke(APP, ["export", "--config", path])
    refused = invoke(APP, ["export", "--config", bad])

    assert ran.settings.token.get_secret_value() == "s3cret"
    assert ran.stderr == ""
    assert refused.stderr == f"error: bad.yaml: token: {NOT_ACCEPTED}\n"


# A problem names the file and the key path of a value the file gave.
@pytest.mark.parametrize(
    ("text", "argv", "said"),
    [
        ("count: x\n", [], [f"bad.yaml: count: {NOT_AN_INTEGER}"]),
        ("count: x\n", ["--count", "y"], [f"--count: {NOT_AN_INTEGER}"]),
        ("labels: {a: x}\n", [], [f"bad.yaml: labels.a: {NOT_AN_INTEGER}"]),
        ("window: {low: x}\n", [], [f"bad.yaml: window.low: {NOT_AN_INTEGER}"]),
        (
            "window: {low: 5}\n",
            [],
            ["bad.yaml: window: Value error, low must not exceed high"],
        ),
        (
            "window: {low: 0, high: 9}\n",
            ["--window-low", "5", "--window-high", "1"],
            ["--window-*: Value error, low must not exceed high"],
        ),
        (
            "window: {high: 3}\n",
            ["--window-low", "5"],
            ["--window-*: Value error, low must not exceed high"],
        ),
        ("win:\n  low: x\n", [], [f"bad.yaml: window.low: {NOT_AN_INTEGER}"]),
        (
            "count: 100\n",
            [],
            ["the settings (with bad.yaml): Value error, at most 99 images"],
        ),
        (
            "cuont: 2\n",
            [],
            ["bad.yaml: cuont: no setting is read under this key; did you mean count?"],
        ),
        (
            "window: {hihg: 2}\n",
            [],
            [
                (
                    "bad.yaml: window.hihg: no setting is read under this key; did "
                    "you mean high?"
                ),
            ],
        ),
        ("zzz: 2\n", [], ["bad.yaml: zzz: no setting is read under this key"]),
        (
            "window: {low: 1}\nwin: {low: 2}\n",
            [],
            ["bad.yaml: win: given twice: also as window"],
        ),
    ],
)
def test_a_problem_names_the_file_and_the_key_path(written, text, argv, said):
    path = written(text, "bad.yaml")

    ran = invoke(APP, ["export", "a", "--config", path, *argv])

    assert ran.exit_code == 2
    assert ran.stderr == "".join(f"error: {line}\n" for line in said)


class AliasedWindow(BaseModel):
    low: int = Field(0, validation_alias=AliasChoices("low", "lo"))
    high: int = 1


class WholeAndNested(BaseModel):
    window: AliasedWindow | None = None
    crop: Window = Window(high=5)


def test_a_nested_unknown_or_duplicate_key_keeps_its_file_beside_a_sibling_flag(
    written,
):
    app = App("imgtool")
    app.add(WholeAndNested, nothing, name="frame")
    app.add(Framed, nothing, name="edged")

    typo = written("window:\n  hihg: 2\n", "typo.yaml")
    dupe = written("window:\n  low: 1\n  lo: 2\n", "dupe.yaml")
    edged = written("edge:\n  hihg: 2\n", "edged.yaml")
    whole = written("crop:\n  low: 1\n", "whole.yaml")

    cli_typo = invoke(app, ["frame", "--config", typo, "--window-low", "1"])
    cli_dupe = invoke(app, ["frame", "--config", dupe, "--window-high", "3"])
    env_typo = invoke(app, ["edged", "--config", edged], env={"EDGE_LOW": "1"})
    cli_whole = invoke(app, ["frame", "--config", whole, "--crop", '{"hihg": 2}'])

    assert cli_typo.stderr == (
        "error: typo.yaml: window.hihg: no setting is read under this key; "
        "did you mean high?\n"
    )
    assert cli_dupe.stderr == "error: dupe.yaml: window.lo: given twice: also as low\n"
    assert env_typo.stderr == (
        "error: edged.yaml: edge.hihg: no setting is read under this key; "
        "did you mean high?\n"
    )
    assert (
        cli_whole.stderr == "error: --crop: hihg: no setting is read under this key\n"
    )


def test_a_value_the_file_gave_that_a_rule_drops_is_named_by_the_file(written):
    path = written("level: 7\n")

    ran = invoke(APP, ["export", "a", "--config", path])

    assert ran.exit_code == 0
    assert ran.stderr == (
        'warning: c.yaml: level is dropped: it counts only when format is "jpeg", '
        'and format is "png"\n'
    )


class Edge(Window):
    low: Annotated[int, Hint(envvar="EDGE_LOW")] = 0


class Framed(BaseModel):
    format: Literal["png", "jpeg"] = "png"
    crop: Annotated[Window | None, AppliesWhen(format="jpeg")] = None
    edge: Edge | None = None


def test_a_nested_model_a_flag_or_a_variable_gave_is_named_by_its_flags(written):
    app = App("imgtool")
    app.add(Framed, nothing, name="frame")
    path = written("crop: {low: 0}\nedge: {high: 1}\n")

    dropped = invoke(app, ["frame", "--config", path, "--crop-low", "3"])
    varied = invoke(app, ["frame", "--config", path], env={"EDGE_LOW": "5"})
    filed = invoke(app, ["frame", "--config", written("edge: {low: 5}\n", "e.yaml")])

    assert dropped.exit_code == 0
    assert dropped.stderr == (
        'warning: --crop-* is dropped: it counts only when format is "jpeg", and '
        'format is "png"\n'
    )
    assert varied.stderr == "error: --edge-*: Value error, low must not exceed high\n"
    assert filed.stderr == (
        "error: e.yaml: edge: Value error, low must not exceed high\n"
    )


class Deep(BaseModel):
    deep: int = Field(0, validation_alias=AliasPath("a", "b"))
    depth: int = 1


def test_an_unknown_key_is_never_told_to_try_itself(written):
    app = App("imgtool")
    app.add(Deep, nothing, name="dig")

    ran = invoke(app, ["dig", "--config", written("deep: 4\ndepht: 2\n")])

    assert ran.stderr.splitlines() == [
        "error: c.yaml: deep: no setting is read under this key; did you mean depth?",
        "error: c.yaml: depht: no setting is read under this key; did you mean depth?",
    ]


class ClosedWindow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    low: int = 0
    high: int = 1


class Listen(BaseModel):
    model_config = ConfigDict(extra="forbid")

    port: int = 8080
    window: ClosedWindow | None = None
    windows: list[ClosedWindow] = []


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("prot: 5\n", "prot: no setting is read under this key; did you mean port?"),
        (
            "window: {hihg: 3}\n",
            "window.hihg: no setting is read under this key; did you mean high?",
        ),
        (
            "windows: [{hihg: 3}]\n",
            "windows[0].hihg: no setting is read under this key",
        ),
    ],
)
def test_a_model_that_forbids_unknown_keys_is_told_the_nearest_known_key(
    written, text, said
):
    app = App("imgtool")
    app.add(Listen, nothing, name="listen")

    ran = invoke(app, ["listen", "--config", written(text)])

    assert ran.exit_code == 2
    assert ran.stderr == f"error: c.yaml: {said}\n"


class Login(BaseModel):
    login: tuple[str, SecretStr] | None = None


def test_a_secret_given_without_a_part_it_requires_is_named_where_it_was_given(
    written,
):
    app = App("imgtool")
    app.add(Login, nothing, name="login")

    flagged = invoke(app, ["login", "--login", '["alice"]'])
    filed = invoke(app, ["login", "--config", written("login: [alice]\n")])

    assert flagged.stderr.splitlines()[-1] == "error: --login: required"
    assert filed.stderr == "error: c.yaml: login: required\n"


# A missing setting is told every way to give it.
def test_a_missing_setting_names_the_file_among_the_ways_to_give_it():
    assert invoke(APP, ["export"]).stderr == (
        "error: argument SOURCE or source in the config file: required\n"
    )
    assert invoke(APP, ["sizes"]).stderr == (
        "error: --value or the config file: required\n"
    )


# A file that cannot be read is the one problem.
@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("count: [1\n", "line 2 column 1: expected ',' or ']', but got '<stream end>'"),
        ("- a\n- b\n", "its top level is no mapping of settings (key: value)"),
    ],
)
def test_a_file_that_cannot_be_read_is_the_one_problem(written, text, said):
    path = written(text)

    ran = invoke(APP, ["export", "--config", path, "--qqqq"], terminal=True)

    assert ran.exit_code == 2
    assert ran.stderr == f"error: c.yaml: {said}\nerror: --qqqq: no such option\n"


def test_an_unreadable_file_is_the_one_problem_of_a_root_model(written):
    ran = invoke(APP, ["sizes", "--config", "absent.yaml"])

    assert (ran.exit_code, ran.stderr) == (
        2,
        "error: absent.yaml: the file cannot be read: No such file or directory\n",
    )


def test_a_missing_file_is_named_with_the_systems_reason(written):
    ran = invoke(APP, ["export", "a", "--config", "gone.yaml"])

    assert ran.stderr == (
        "error: gone.yaml: the file cannot be read: No such file or directory\n"
    )


# Rule 10: a file that sets nothing.
@pytest.mark.parametrize(
    ("text", "why"),
    [("", "it is empty"), ("## notes\n#count: 1\n", "every line in it is a comment")],
)
def test_a_file_that_sets_nothing_is_warned_about_and_the_run_goes_on(
    written, text, why
):
    path = written(text, "job.yaml")

    ran = invoke(APP, ["export", "a", "--config", path])
    root = invoke(APP, ["level", "--config", path])

    assert (ran.exit_code, ran.settings.count) == (0, 1)
    assert ran.stderr == f"warning: job.yaml sets nothing; {why}\n"
    assert root.settings.root == 3


# Nothing is asked for that the file gives.
def test_a_secret_the_file_gives_is_not_asked_for(written):
    class Locked(BaseModel):
        token: SecretStr

    app = App("imgtool")
    app.add(Locked, nothing, name="locked")
    path = written("token: s3cret\n")

    ran = invoke(app, ["locked", "--config", path], terminal=True, answers=["typed"])

    assert (ran.exit_code, ran.stderr) == (0, "")
    assert ran.settings.token.get_secret_value() == "s3cret"


# A command whose settings are given in a config file only.
def test_a_file_only_command_takes_its_settings_from_the_file(written):
    path = written("source: a\ncount: 2\n")

    ran = invoke(APP, ["batch", "--config", path], env={"EXPORT_COUNT": "7"})

    assert (ran.exit_code, ran.settings.count) == (0, 2)


def test_a_file_only_command_without_a_file_is_refused():
    ran = invoke(APP, ["batch"], terminal=True, answers=["typed"])

    assert ran.exit_code == 2
    assert ran.stderr == (
        "error: --config: required, since the command takes its settings from a "
        "config file only\n"
    )


def test_a_file_only_commands_line_takes_no_setting(written):
    path = written("count: 2\n")

    ran = invoke(APP, ["batch", "--config", path, "--count", "3", "photos"])
    missing = invoke(APP, ["batch", "--config", path])

    assert ran.stderr == (
        "error: --count: no such option; did you mean --config?\n"
        "error: arguments: 1 more than the command takes (it takes none)\n"
    )
    assert missing.stderr == "error: source in the config file: required\n"


def test_a_secret_after_a_flag_a_file_only_command_does_not_take_is_not_named(
    written,
):
    path = written("source: a\n")

    ran = invoke(APP, ["batch", "--config", path, "--token", "-Zx81kQvR2mT0aLs"])

    assert ran.exit_code == 2
    assert ran.stderr == "error: --token: no such option\n"


def test_a_file_only_commands_page_names_the_file_alone():
    page = invoke(APP, ["batch", "--help"]).stdout

    assert "\n  imgtool batch --config FILE\n" in page
    assert "OPTIONS" not in page
    assert "ARGUMENTS" not in page
    assert page.endswith(
        "  --config <file>             Read the settings from a YAML or JSON file.\n"
        "  --generate-config <file>    Write a config template (- for standard "
        "output).\n"
    )


class Weights(RootModel[dict[str, float]]):
    """Weights by name."""

    root: dict[str, float] = {"default": 1.0}


class Pair(BaseModel):
    a: int = 1
    b: int = 2


class Pairs(RootModel[Pair]):
    """A pair."""


class Count(RootModel[int]):
    """A count."""


def test_a_file_only_root_model_takes_the_value_in_its_file(written):
    ran = []
    app = App("imgtool")
    app.add(Weights, ran.append, name="weights", file_only=True)
    app.add(Pairs, ran.append, name="pair", file_only=True)
    app.add(Count, ran.append, name="count", file_only=True)

    results = [
        invoke(app, ["weights", "--config", written("a: 2.5\nb: 3.0\n")]),
        invoke(app, ["pair", "--config", written("a: 7\nb: 8\n", "p.yaml")]),
        invoke(app, ["count", "--config", written("5\n", "n.yaml")]),
        invoke(app, ["weights", "--config", written("# a: 2.5\n", "e.yaml")]),
    ]

    assert [(r.exit_code, r.stderr) for r in results[:3]] == [(0, "")] * 3
    assert results[3].stderr == (
        "warning: e.yaml sets nothing; every line in it is a comment\n"
    )
    assert ran == [
        Weights({"a": 2.5, "b": 3.0}),
        Pairs(Pair(a=7, b=8)),
        Count(5),
        Weights({"default": 1.0}),
    ]


class Upload(BaseModel):
    source: Annotated[str, Hint(envvar="UPLOAD_SOURCE")]
    token: SecretStr
    count: int = 1


def test_a_file_only_command_names_no_variable_and_asks_for_no_secret(written):
    app = App("imgtool")
    app.add(Upload, nothing, name="upload", file_only=True)
    path = written("count: 2\n")

    ran = invoke(
        app,
        ["upload", "--config", path],
        env={"UPLOAD_SOURCE": "a"},
        terminal=True,
        answers=["typed"],
    )

    assert ran.exit_code == 2
    assert ran.stderr.splitlines() == [
        "error: source in the config file: required",
        "error: token in the config file: required",
    ]


def test_a_file_only_command_offers_no_setting_to_complete():
    script = invoke(APP, ["--completion", "bash"]).stdout

    assert "            flags=('-h' '--help' '--config' '--generate-config')" in script
    assert "        'batch:--config') slots=(f) ;;" in script
