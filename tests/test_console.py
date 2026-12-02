"""An app runs from its command line: words, help, sources, messages, exit status."""

import contextlib
import io
import json
import os
import sys
import uuid
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Annotated, Any, Literal

import pytest
from harness import invoke, run
from pydantic import (
    BaseModel,
    Field,
    RootModel,
    Secret,
    SecretStr,
    field_validator,
    model_validator,
)

from typantic.app import App
from typantic.command import AppError
from typantic.console import Invocation
from typantic.entry import ANSWER, VARIABLE
from typantic.line import NOTHING
from typantic.markers import AppliesWhen, Hint
from typantic.validation import NOT_ACCEPTED

PROMPT = " (secret, not shown): "


class Window(BaseModel):
    low: int = 0
    high: int = 1

    @model_validator(mode="after")
    def ordered(self):
        if self.low > self.high:
            msg = "low must not exceed high"
            raise ValueError(msg)
        return self


class Resize(BaseModel):
    """Resize every image in a folder."""

    source: Annotated[Path, Hint(positional=True)]
    width: Annotated[int, Field(ge=1), Hint(envvar="RESIZE_WIDTH")] = 800
    format: Literal["png", "jpeg"] = "png"
    quality: Annotated[int, AppliesWhen(format="jpeg")] = 90
    window: Window | None = None
    crop: Window = Window(high=5)
    ids: list[int] = []
    size: tuple[int, int] = (640, 480)
    fast: bool = False


class Resized(BaseModel):
    images: int
    source: str


class Serve(BaseModel):
    """Serve the images.

    It runs until it is stopped.
    """

    host: str = "localhost"
    port: int = Field(8080, ge=1, le=65535)
    token: Annotated[SecretStr | None, Hint(envvar="IMGTOOL_TOKEN")] = None

    @model_validator(mode="after")
    def public(self):
        if self.host == "public" and self.port < 1024:
            msg = "a public host takes a port above 1023"
            raise ValueError(msg)
        return self


class Copy(BaseModel):
    source: Annotated[str, Hint(positional=True)]
    count: Annotated[int, Hint(positional=True)] = 1
    files: Annotated[list[str], Hint(positional=True)] = []


class Vault(BaseModel):
    token: Annotated[SecretStr, Hint(envvar="VAULT_TOKEN")]
    needed: Window
    count: int = 0

    @field_validator("token")
    @classmethod
    def no_space(cls, value):
        if " " in value.get_secret_value():
            msg = f"no spaces allowed in {value.get_secret_value()!r}"
            raise ValueError(msg)
        return value


def resize(settings: Resize) -> Resized:
    return Resized(images=settings.width, source=str(settings.source))


def serve(settings: Serve) -> None:
    return None


def copy(settings: Copy) -> None:
    return None


def vault(settings: Vault) -> None:
    return None


def make_app():
    app = App("imgtool", version="1.0")
    app.add(Resize, resize)
    app.add(Serve, serve)
    app.add(Copy, copy)
    app.add(Vault, vault)
    app.add(Serve, serve, name="import images")
    app.add(Serve, serve, name="import labels", hidden=True)
    return app


APP = make_app()


def errors(invocation):
    return [line for line in invocation.stderr.splitlines() if line]


# Words, the app alone, app options.
def test_an_app_called_alone_writes_its_page_to_standard_error_and_exits_2():
    ran = invoke(APP, [])

    assert ran.exit_code == 2
    assert ran.stdout == ""
    assert ran.stderr == (
        "USAGE " + "─" * 74 + "\n"
        "  imgtool [OPTIONS] COMMAND\n"
        "\n"
        "COMMANDS " + "─" * 71 + "\n"
        "  resize                      Resize every image in a folder.\n"
        "  serve                       Serve the images.\n"
        "  copy\n"
        "  vault\n"
        "  import\n"
        "\n"
        "OPTIONS " + "─" * 72 + "\n"
        "  --version                   Show the version.\n"
        "  --completion <shell>        Print a completion script for bash, zsh or "
        "fish.\n"
        "\n"
        "HELP " + "─" * 75 + "\n"
        "  -h, --help                  Show this page.\n"
    )


@pytest.mark.parametrize("flag", ["-h", "--help"])
def test_the_apps_page_asked_for_is_written_to_standard_output(flag):
    ran = invoke(APP, [flag, "resize"])

    assert (ran.exit_code, ran.stderr) == (0, "")
    assert ran.stdout == invoke(APP, []).stderr


def test_a_group_alone_writes_its_page_and_lists_no_hidden_command():
    alone = invoke(APP, ["import"])
    asked = invoke(APP, ["import", "--help"])

    assert (alone.exit_code, alone.stderr) == (
        2,
        "USAGE " + "─" * 74 + "\n"
        "  imgtool import [OPTIONS] COMMAND\n"
        "\n"
        "COMMANDS " + "─" * 71 + "\n"
        "  images                      Serve the images.\n"
        "\n"
        "HELP " + "─" * 75 + "\n"
        "  -h, --help                  Show this page.\n",
    )
    assert (asked.exit_code, asked.stdout) == (0, alone.stderr)


def test_a_hidden_command_still_runs():
    assert invoke(APP, ["import", "labels"]).exit_code == 0


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        (
            ["rezise"],
            (
                "rezise: no such command; the commands are resize, serve, copy, "
                "vault, import"
            ),
        ),
        (["import", "lables"], "lables: no such command; the commands are images"),
        (
            ["--width"],
            (
                "--width: no such command; the commands are resize, serve, "
                "copy, vault, import"
            ),
        ),
    ],
)
def test_an_unknown_word_is_refused_with_the_commands(argv, message):
    ran = invoke(APP, argv)

    assert (ran.exit_code, errors(ran)) == (2, [f"error: {message}"])


def test_an_app_without_commands_has_none_to_list():
    ran = invoke(App("imgtool"), ["resize"])

    assert errors(ran) == ["error: resize: no such command"]


def test_the_version_is_the_apps_or_said_to_be_unknown():
    assert invoke(APP, ["--version"]).stdout == "imgtool 1.0\n"
    unknown = invoke(App("imgtool-without-a-distribution"), ["--version"])
    assert (unknown.exit_code, unknown.stdout) == (
        0,
        "imgtool-without-a-distribution: no version is known\n",
    )


def test_an_app_option_is_one_only_before_the_first_word():
    ran = invoke(APP, ["serve", "--version"])

    assert errors(ran) == ["error: --version: no such option"]


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        (["--version=1"], "takes no value"),
        (["--version="], "takes no value"),
        (["--version=1", "extra"], "takes no value"),
        (["--version", "extra"], "takes no arguments"),
        (["--version", "--help"], "takes no arguments"),
        (["--version", "SECRETVALUE"], "takes no arguments"),
    ],
)
def test_version_refuses_an_attached_value_and_extra_arguments(argv, message):
    root = App("imgtool", version="2.0")
    root.add(Serve, serve, name="")

    for app in (APP, root):
        ran = invoke(app, argv)
        assert (ran.exit_code, ran.stdout, errors(ran)) == (
            2,
            "",
            [f"error: --version: {message}"],
        )
        assert "SECRETVALUE" not in ran.stderr


def test_a_root_command_takes_the_whole_line_but_the_app_options():
    app = App("imgtool", version="2.0")
    app.add(Serve, serve, name="")

    assert invoke(app, []).settings == Serve()
    assert invoke(app, ["--port", "9"]).settings == Serve(port=9)
    assert invoke(app, ["--version"]).stdout == "imgtool 2.0\n"
    page = invoke(app, ["--help"]).stdout
    assert "\n  imgtool [OPTIONS]\n" in page
    assert "\n  --port <int>\n" in page
    assert page.endswith(
        "  --version                   Show the version.\n"
        "  --completion <shell>        Print a completion script for bash, zsh or "
        "fish.\n"
        "\n"
        "HELP " + "─" * 75 + "\n"
        "  -h, --help                  Show this page.\n"
        "  --config <file>             Read the settings from a YAML or JSON file.\n"
        "  --generate-config <file>    Write a config template (- for standard "
        "output).\n",
    )


# The machine entry.
def test_the_machine_entry_answers_when_its_variable_is_set():
    described = invoke(APP, ["--port", "x"], env={VARIABLE: "describe"})
    refused = invoke(APP, ["serve"], env={VARIABLE: "check"}, stdin='{"port": 0}')
    closed = invoke(APP, ["serve"], env={VARIABLE: "check"}, stdin=None)

    assert described.exit_code == 2
    assert json.loads(described.stdout) == {
        "error": "describe takes no arguments: '--port x'",
    }
    assert refused.exit_code == 2
    assert json.loads(refused.stdout)["problems"][0]["path"] == ["port"]
    assert json.loads(closed.stdout) == {
        "error": "standard input holds no JSON document"
    }


def test_the_machine_entry_answers_into_the_file_its_second_variable_names(
    tmp_path,
):
    file = tmp_path / "answer.json"

    asked = {VARIABLE: "check", ANSWER: str(file)}
    ran = invoke(APP, ["serve"], env=asked, stdin="{}")
    unnamed = invoke(APP, ["serve"], env={**asked, ANSWER: ""}, stdin="{}")

    assert (ran.exit_code, ran.stdout) == (0, "")
    assert json.loads(file.read_text(encoding="utf-8")) == {
        "ok": True,
        "notices": [],
    }
    assert json.loads(unnamed.stdout) == {"ok": True, "notices": []}


def test_an_empty_entry_variable_asks_nothing_of_the_entry():
    assert invoke(APP, ["serve"], env={VARIABLE: ""}).stdout == ""


# Help.
def test_help_is_the_commands_page_whatever_else_the_line_holds():
    ran = invoke(APP, ["serve", "--port", "x", "--nope", "-h"])

    assert (ran.exit_code, ran.stderr) == (0, "")
    assert ran.stdout.startswith("Serve the images.\n\nUSAGE ─")
    assert "\n  imgtool serve [OPTIONS]\n" in ran.stdout
    assert "\n  --port <int>\n" in ran.stdout


def test_the_usage_line_names_the_positional_settings():
    app = App("imgtool")
    app.add(Copy, copy, help="")

    assert invoke(app, ["copy", "--help"]).stdout.startswith(
        "USAGE ─",
    )
    assert "\n  imgtool copy [OPTIONS] SOURCE [COUNT] [FILES ...]\n" in (
        invoke(app, ["copy", "--help"]).stdout
    )


# A run.
def test_a_command_runs_and_writes_its_typed_result_as_json():
    ran = invoke(APP, ["resize", "photos", "--width", "640"])

    assert ran == Invocation(
        0,
        '{\n  "images": 640,\n  "source": "photos"\n}\n',
        "",
        {"source": "photos", "width": 640},
        Resize(source=Path("photos"), width=640),
        Resized(images=640, source="photos"),
    )


def test_a_function_that_returns_nothing_writes_nothing():
    ran = invoke(APP, ["serve", "--host", "h"])

    assert (ran.exit_code, ran.stdout, ran.stderr) == (0, "", "")
    assert ran.settings == Serve(host="h")
    assert ran.result is None


def broken(settings):
    return 1 / 0


def interrupted(settings):
    raise KeyboardInterrupt


class Typed(BaseModel):
    size: int = 0

    @field_validator("size")
    @classmethod
    def odd(cls, value):
        raise TypeError(value)


@pytest.mark.parametrize(
    ("model", "function", "code", "said"),
    [
        (Serve, broken, 1, "ZeroDivisionError: division by zero"),
        (Serve, interrupted, 130, ""),
        (Typed, serve, 1, "TypeError: 5"),
    ],
)
def test_the_applications_code_that_raises_ends_the_run(model, function, code, said):
    app = App("imgtool")
    app.add(model, function, name="run")

    ran = invoke(app, ["run", *(["--size", "5"] if model is Typed else [])])

    assert ran.exit_code == code
    assert ran.stderr.startswith("Traceback" if said else "")
    assert ran.stderr.rstrip().endswith(said)


def test_an_around_that_handles_an_error_ends_the_run_with_1_and_nothing_more():
    logged = []

    @contextlib.contextmanager
    def logging_set_up():
        try:
            yield
        except ZeroDivisionError as error:
            logged.append(f"the run failed: {error}")

    app = App("imgtool", around=logging_set_up)
    app.add(Serve, broken, name="run")

    ran = invoke(app, ["run", "--port", "9000"])

    assert (ran.exit_code, ran.stdout, ran.stderr) == (1, "", "")
    assert ran.settings == Serve(port=9000)
    assert logged == ["the run failed: division by zero"]


def test_an_error_an_around_lets_through_ends_the_run_with_its_traceback():
    logged = []

    @contextlib.contextmanager
    def logging_set_up():
        try:
            yield
        except ZeroDivisionError:
            logged.append("the run failed")
            raise

    app = App("imgtool", around=logging_set_up)
    app.add(Serve, broken, name="run")

    ran = invoke(app, ["run"])

    assert ran.exit_code == 1
    assert ran.stderr.startswith("Traceback")
    assert ran.stderr.rstrip().endswith("ZeroDivisionError: division by zero")
    assert logged == ["the run failed"]


# Settings refused inside the app's around.
def ending_logged(events):
    """A hook that logs how a run ended: finished, or failed with its error."""

    @contextlib.contextmanager
    def logged():
        events.append("enter")
        try:
            yield
        except Exception as error:  # noqa: BLE001 - it logs every failure of a run
            events.append(f"failed: {type(error).__name__}")
        else:
            events.append("finished")
        finally:
            events.append("exit")

    return logged


def exiting(settings):
    raise SystemExit(3)


def ended(app, argv):
    """The exit status of a line and its last line of standard error."""
    try:
        ran = invoke(app, argv)
    except SystemExit as exited:
        return exited.code, "the exit passed through"
    return ran.exit_code, (ran.stderr.splitlines() or [""])[-1]


class Count(BaseModel):
    n: int = Field(1, ge=1)


def count(settings: Count) -> None:
    return None


def test_settings_refused_inside_an_around_are_reported_as_without_one():
    events = []
    hooked = App("imgtool", around=ending_logged(events))
    hooked.add(Serve, serve)
    plain = App("imgtool")
    plain.add(Serve, serve)

    ran = invoke(hooked, ["serve", "--port", "0"])
    outcome = run(hooked, "serve", {"port": 0})

    assert ran == invoke(plain, ["serve", "--port", "0"])
    assert (ran.exit_code, ran.stdout, ran.settings) == (2, "", None)
    assert errors(ran) == ["error: --port: Input should be greater than or equal to 1"]
    assert (outcome.settings, outcome.handled) == (None, False)
    assert [problem.path for problem in outcome.problems] == [("port",)]
    assert events == ["enter", "exit", "enter", "exit"]


def test_settings_refused_inside_an_around_are_no_finished_run_and_no_error():
    events = []
    app = App("imgtool", around=ending_logged(events))
    app.add(Serve, serve)
    app.add(Serve, broken, name="fail")

    refused = invoke(app, ["serve", "--port", "0"])
    refused_events = events[:]
    events.clear()
    invoke(app, ["serve"])
    invoke(app, ["fail"])

    assert refused.exit_code == 2
    assert refused_events == ["enter", "exit"]
    assert events == [
        "enter",
        "finished",
        "exit",
        "enter",
        "failed: ZeroDivisionError",
        "exit",
    ]


def test_an_around_that_swallows_the_exit_of_refused_settings_changes_nothing():
    swallowed = []

    @contextlib.contextmanager
    def swallowing():
        try:
            yield
        except BaseException as error:  # noqa: BLE001 - it swallows even an exit
            swallowed.append(error)

    app = App("imgtool", around=swallowing)
    app.add(Serve, serve)

    ran = invoke(app, ["serve", "--port", "0"])

    assert (ran.exit_code, ran.stdout, ran.settings) == (2, "", None)
    assert errors(ran) == ["error: --port: Input should be greater than or equal to 1"]
    assert [type(error) for error in swallowed] == [SystemExit]
    assert swallowed[0].code == 2


@pytest.mark.parametrize(
    ("function", "hooked", "status", "said", "logged"),
    [
        (exiting, True, 3, "the exit passed through", ["enter", "exit"]),
        (exiting, False, 3, "the exit passed through", []),
        (interrupted, True, 130, "", ["enter", "exit"]),
        (interrupted, False, 130, "", []),
        (broken, True, 1, "", ["enter", "failed: ZeroDivisionError", "exit"]),
        (broken, False, 1, "ZeroDivisionError: division by zero", []),
    ],
    ids=[
        "exit, around",
        "exit",
        "interrupt, around",
        "interrupt",
        "error, around",
        "error",
    ],
)
def test_the_functions_own_exit_interrupt_and_error_end_the_run_as_before(
    function, hooked, status, said, logged
):
    events = []
    app = App("imgtool", around=ending_logged(events) if hooked else None)
    app.add(Serve, function, name="run")

    assert ended(app, ["run"]) == (status, said)
    assert events == logged


def test_the_entrys_check_builds_outside_an_around_and_a_misread_line_builds_nothing():
    events = []

    class Port(BaseModel):
        port: int = 8080

        @field_validator("port")
        @classmethod
        def positive(cls, value):
            events.append("validated")
            if value < 1:
                msg = "a port is at least 1"
                raise ValueError(msg)
            return value

    app = App("imgtool", around=ending_logged(events))
    app.add(Port, serve, name="serve")

    checked = invoke(app, ["serve"], env={VARIABLE: "check"}, stdin='{"port": 0}')
    misread = invoke(app, ["serve", "--port", "0", "--colour"])
    read = invoke(app, ["serve", "--port", "0"])

    assert (checked.exit_code, misread.exit_code, read.exit_code) == (2, 2, 2)
    assert errors(misread) == ["error: --colour: no such option"]
    assert errors(read) == ["error: --port: Value error, a port is at least 1"]
    assert events == ["validated", "enter", "validated", "exit"]


def test_a_line_that_cannot_be_read_runs_no_validator_that_could_hide_its_problems():
    events = []

    class Loaded(BaseModel):
        n: int = 1

        @field_validator("n")
        @classmethod
        def load(cls, value):
            events.append("validated")
            msg = "the model file cannot be loaded"
            raise RuntimeError(msg)

    app = App("imgtool", around=ending_logged(events))
    app.add(Loaded, count, name="count")

    misread = invoke(app, ["count", "--colour", "--n", "0", "--size"])
    read = invoke(app, ["count", "--n", "0"])

    assert (misread.exit_code, misread.stdout, misread.settings) == (2, "", None)
    assert misread.stderr == (
        "error: --colour: no such option\nerror: --size: no such option\n"
    )
    assert read.exit_code == 1
    assert events == ["enter", "validated", "failed: RuntimeError", "exit"]


def test_settings_refused_inside_an_around_are_not_logged_as_a_finished_run():
    said = []

    @contextlib.contextmanager
    def around():
        try:
            yield
        except Exception:  # noqa: BLE001 - it logs every failure of a run
            said.append("around: the run raised")
        else:
            said.append("around: the run finished")

    app = App("t", around=around)
    app.add(Count, count)

    ran = invoke(app, ["count", "--n", "0"])

    assert said == []
    assert (ran.exit_code, ran.stdout) == (2, "")
    assert errors(ran) == ["error: --n: Input should be greater than or equal to 1"]


# Every problem, named where its value came from.
@pytest.mark.parametrize(
    ("argv", "env", "message"),
    [
        (
            ["serve", "--port", "70000"],
            {},
            "--port: Input should be less than or equal to 65535",
        ),
        (
            ["resize", "a"],
            {"RESIZE_WIDTH": "0"},
            "$RESIZE_WIDTH: Input should be greater than or equal to 1",
        ),
        (
            ["copy", "a", "x"],
            {},
            (
                "argument COUNT: Input should be a valid integer, unable to parse "
                "string as an integer"
            ),
        ),
        (
            ["resize", "a", "--ids", "1", "--ids", "x"],
            {},
            (
                "--ids: [1]: Input should be a valid integer, unable to parse string "
                "as an integer"
            ),
        ),
        (
            ["resize", "a", "--crop", '{"low": "x"}'],
            {},
            (
                "--crop: low: Input should be a valid integer, unable to parse string "
                "as an integer"
            ),
        ),
        (
            ["resize", "a", "--window-low", "5"],
            {},
            "--window-*: Value error, low must not exceed high",
        ),
        (
            ["serve", "--host", "public", "--port", "80"],
            {},
            "the settings: Value error, a public host takes a port above 1023",
        ),
        (["resize"], {}, "argument SOURCE or source in the config file: required"),
        (
            ["vault", "--token", "t"],
            {},
            "--needed-* or needed in the config file: required",
        ),
        (
            ["vault", "--needed-low", "1"],
            {},
            "--token or $VAULT_TOKEN or token in the config file: required",
        ),
        (
            ["vault", "--token", "a b", "--needed-low", "1"],
            {},
            f"--token: {NOT_ACCEPTED}",
        ),
    ],
)
def test_a_problem_names_where_its_value_came_from(argv, env, message):
    ran = invoke(APP, argv, env=env)

    assert ran.exit_code == 2
    assert f"error: {message}" in errors(ran)


NOT_AN_INTEGER = "Input should be a valid integer, unable to parse string as an integer"


class Span(BaseModel):
    low: Annotated[int, Hint(envvar="SPAN_LOW")] = 0
    high: int = 1


class Square(BaseModel):
    side: int


class Sized(BaseModel):
    width: Annotated[int, Field(ge=1), Hint(envvar="SIZED_WIDTH")] = 800
    span: Span | None = None
    square: Square = Square(side=1)


SIZING = App("imgtool")
SIZING.add(Sized, lambda settings: None, name="resize")


@pytest.mark.parametrize(
    ("argv", "env", "said"),
    [
        (
            ["--width", "0"],
            {"SIZED_WIDTH": "5"},
            "error: --width: Input should be greater than or equal to 1\n",
        ),
        (["--span-low", "x"], {}, f"error: --span-low: {NOT_AN_INTEGER}\n"),
        (
            ["--span-high", "2"],
            {"SPAN_LOW": "x"},
            f"error: $SPAN_LOW: {NOT_AN_INTEGER}\n",
        ),
        (["--square", "{}"], {}, "error: --square: side: Field required\n"),
    ],
)
def test_a_problem_names_the_source_and_the_option_its_value_came_from(
    argv,
    env,
    said,
):
    ran = invoke(SIZING, ["resize", *argv], env=env)

    assert (ran.exit_code, ran.stderr) == (2, said)


def test_a_secrets_value_is_never_quoted():
    ran = invoke(APP, ["vault", "--token", "a b-SECRETVALUE", "--needed-low", "1"])

    assert "SECRETVALUE" not in ran.stderr


def test_every_problem_of_reading_is_reported_alone_and_once_it_reads_the_values():
    misread = invoke(
        APP,
        ["resize", "--width", "0", "--zzz", "--size", "1", "--ids", "1e400"],
    )
    read = invoke(APP, ["resize", "--width", "0", "--size", "1", "2"])

    assert errors(misread) == [
        "error: --zzz: no such option",
        "error: --size: needs 2 values",
        (
            "error: --ids: a number too large for a float is not read; .inf spells "
            "infinity"
        ),
    ]
    assert errors(read) == [
        "error: argument SOURCE or source in the config file: required",
        "error: --width: Input should be greater than or equal to 1",
    ]


def test_a_setting_whose_reading_failed_is_not_reported_again():
    class Counted(BaseModel):
        count: int

    app = App("imgtool")
    app.add(Counted, serve, name="count")

    ran = invoke(app, ["count", "--count", "1e400"])

    assert errors(ran) == [
        (
            "error: --count: a number too large for a float is not read; .inf spells "
            "infinity"
        ),
    ]


class Cropped(BaseModel):
    source: str
    size: tuple[int, int]
    window: Window
    width: Annotated[int, Hint(short="-w")]
    strict: bool
    token: SecretStr


GIVEN = {
    "source": ["--source", "a"],
    "size": ["--size", "1", "2"],
    "window": ["--window-low", "1"],
    "width": ["-w", "5"],
    "strict": ["--strict"],
    "token": ["--token", "@-"],
}


@pytest.mark.parametrize(
    ("setting", "typed", "said"),
    [
        ("source", ["--source"], "--source: needs a value"),
        ("size", ["--size", "640"], "--size: needs 2 values"),
        ("size", ["--size=640"], "--size: takes 2 values, as the words after it"),
        (
            "window",
            ["--window-low", "1e400"],
            (
                "--window-low: a number too large for a float is not read; .inf "
                "spells infinity"
            ),
        ),
        ("width", ["-w=5"], "-w: a short flag takes its value from the next word"),
        ("strict", ["--no-strict=1"], "--no-strict: takes no value"),
        (
            "strict",
            ["--strict", "false"],
            (
                "--strict: takes no value as the next word; write --strict=false "
                "or --no-strict"
            ),
        ),
        (
            "token",
            ["--token", "-x9"],
            (
                "--token: needs a value (a value that starts with a dash is written "
                "--token=VALUE)"
            ),
        ),
    ],
)
def test_a_flag_typed_but_not_read_is_not_also_required(setting, typed, said):
    app = App("imgtool")
    app.add(Cropped, serve, name="crop")
    others = [
        word for name, words in GIVEN.items() if name != setting for word in words
    ]

    ran = invoke(app, ["crop", *others, *typed], stdin="t")

    assert errors(ran) == [f"error: {said}"]


def test_a_value_a_rule_drops_is_a_warning_naming_its_flag():
    ran = invoke(APP, ["resize", "a", "--quality", "50"])

    assert ran.exit_code == 0
    assert errors(ran) == [
        (
            'warning: --quality is dropped: it counts only when format is "jpeg", and '
            'format is "png"'
        ),
    ]


class Export(BaseModel):
    format: Literal["csv", "parquet"] = "csv"
    level: Annotated[int, AppliesWhen(format="parquet")] = 5
    window: Annotated[Window | None, AppliesWhen(format="parquet")] = None
    framed: Annotated[
        Window | None, AppliesWhen(format="parquet"), Hint(flag="--frame")
    ] = None


def stopped(settings):
    raise KeyboardInterrupt


def failing(settings):
    msg = "the disk is full"
    raise OSError(msg)


@pytest.mark.parametrize(
    ("function", "status"),
    [(stopped, 130), (failing, 1)],
    ids=["interrupted", "raised"],
)
def test_a_dropped_value_is_warned_about_before_the_function_runs(function, status):
    app = App("tool")
    app.add(Export, function, name="export", service=True)

    ran = invoke(app, ["export", "--level", "9"])

    assert ran.exit_code == status
    assert ran.stderr.startswith(
        'warning: --level is dropped: it counts only when format is "parquet", and '
        'format is "csv"\n',
    )


def test_a_dropped_nested_model_is_named_by_its_flags():
    app = App("tool")
    app.add(Export, serve, name="export")

    ran = invoke(app, ["export", "--window-low", "3", "--frame-high", "4"])

    assert ran.exit_code == 0
    assert errors(ran) == [
        (
            'warning: --window-* is dropped: it counts only when format is "parquet", '
            'and format is "csv"'
        ),
        (
            'warning: --frame-* is dropped: it counts only when format is "parquet", '
            'and format is "csv"'
        ),
    ]


class EitherExport(BaseModel):
    format: Literal["csv", "parquet"] = "csv"
    compress: bool = False
    level: Annotated[int, AppliesWhen.any(format="parquet", compress=True)] = 5


def test_a_dropped_value_is_warned_about_with_each_alternative_of_its_rule():
    app = App("tool")
    app.add(EitherExport, serve, name="export")

    ran = invoke(app, ["export", "--level", "9"])

    assert ran.exit_code == 0
    assert errors(ran) == [
        (
            'warning: --level is dropped: it counts only when format is "parquet", '
            'or when compress is true; format is "csv", and compress is false'
        ),
    ]
    assert invoke(app, ["export", "--level", "9", "--compress"]).stderr == ""


# Root models.
class Level(RootModel[Annotated[int, Hint(envvar="LEVEL")]]):
    pass


class Sizes(RootModel[list[int]]):
    root: list[int] = [1, 2]


def root_app(model):
    app = App("imgtool")
    app.add(model, serve, name="")
    return app


def test_a_root_model_left_out_names_its_option():
    ran = invoke(root_app(Level), [])

    assert (ran.exit_code, errors(ran)) == (
        2,
        ["error: --value or $LEVEL or the config file: required"],
    )
    assert ran.given is NOTHING


def test_a_root_model_left_out_takes_its_default():
    ran = invoke(root_app(Sizes), [])

    assert ran.settings == Sizes([1, 2])
    assert ran.given is NOTHING


def test_a_root_models_problems_are_named_by_its_option():
    failed = invoke(root_app(Level), ["--value", "9" * 5000])
    refused = invoke(root_app(Sizes), ["--value", "x"])

    assert len(errors(failed)) == 1
    assert errors(refused) == [
        (
            "error: --value: [0]: Input should be a valid integer, unable to parse "
            "string as an integer"
        ),
    ]


def test_a_missing_required_root_model_enters_around():
    class AnyRoot(RootModel[Any]):
        pass

    events = []
    app = App("imgtool", around=ending_logged(events))
    app.add(Level, serve, name="level")
    app.add(AnyRoot, serve, name="any")
    app.add(Sizes, serve, name="sizes")

    missing_level = invoke(app, ["level"])
    missing_any = invoke(app, ["any"])
    defaulted = invoke(app, ["sizes"])

    assert (missing_level.exit_code, missing_level.given, missing_level.settings) == (
        2,
        NOTHING,
        None,
    )
    assert errors(missing_level) == [
        "error: --value or $LEVEL or the config file: required"
    ]
    assert (missing_any.exit_code, errors(missing_any)) == (
        2,
        ["error: --value or the config file: required"],
    )
    assert defaulted.settings == Sizes([1, 2])
    assert events == ["enter", "exit", "enter", "exit", "enter", "finished", "exit"]


# Secrets.
def test_a_missing_secret_is_asked_for_at_a_terminal():
    ran = invoke(
        APP,
        ["vault", "--needed-low", "1"],
        terminal=True,
        answers=["typed"],
    )

    assert ran.exit_code == 0
    assert ran.settings.token.get_secret_value() == "typed"
    assert ran.stderr == f"--token{PROMPT}\n"


def test_input_ending_at_the_prompt_leaves_the_secret_required():
    ran = invoke(APP, ["vault", "--needed-low", "1"], terminal=True)

    assert errors(ran) == [
        f"--token{PROMPT}",
        "error: --token or $VAULT_TOKEN or token in the config file: required",
    ]


def test_nothing_is_asked_for_when_the_line_has_a_problem():
    ran = invoke(APP, ["vault", "--nope"], terminal=True, answers=["typed"])

    assert PROMPT not in ran.stderr


class Signin(BaseModel):
    user: str = "guest"
    password: SecretStr


class Extra(BaseModel):
    low: int = 0


class Locked(BaseModel):
    token: Annotated[SecretStr, Hint(envvar="LOCKED_TOKEN")]
    count: Annotated[int, Hint(envvar="LOCKED_COUNT")] = 0


class Pin(BaseModel):
    code: Secret[int]


class Account(BaseModel):
    signin: Signin
    extra: Extra | None = None


ASKING = App("imgtool")
ASKING.add(Locked, lambda settings: None, name="locked")
ASKING.add(Pin, lambda settings: None, name="pin")
ASKING.add(Account, lambda settings: None, name="account")


def test_a_secret_its_variable_gives_is_not_asked_for():
    ran = invoke(
        ASKING,
        ["locked"],
        env={"LOCKED_TOKEN": "from-env"},
        terminal=True,
        answers=["typed"],
    )

    assert (ran.exit_code, ran.stderr) == (0, "")
    assert ran.settings.token.get_secret_value() == "from-env"


def test_nothing_is_asked_for_when_a_variable_cannot_be_read():
    ran = invoke(
        ASKING,
        ["locked"],
        env={"LOCKED_COUNT": "9" * 5000},
        terminal=True,
        answers=["typed"],
    )

    assert ran.exit_code == 2
    assert ran.stderr == (
        "error: $LOCKED_COUNT: a whole number of more than 4300 digits is not read\n"
    )


def test_an_answer_that_cannot_be_read_is_reported_as_such():
    ran = invoke(ASKING, ["pin"], terminal=True, answers=["1e400"])

    assert ran.exit_code == 2
    assert ran.stderr == (
        f"--code{PROMPT}\n"
        "error: --code: a number too large for a float is not read; .inf spells "
        "infinity\n"
    )


def test_a_required_nested_models_secret_is_asked_for_beside_an_optional_one():
    ran = invoke(ASKING, ["account"], terminal=True, answers=["pw"])

    assert (ran.exit_code, ran.stderr) == (0, f"--signin-password{PROMPT}\n")
    assert ran.settings.signin.password.get_secret_value() == "pw"


def test_a_secret_under_an_inactive_rule_is_not_asked_for():
    class Sync(BaseModel):
        mode: Literal["local", "remote"] = "local"
        signin: Annotated[Signin | None, AppliesWhen(mode="remote")] = None

    class Chained(BaseModel):
        enabled: bool = False
        remote: Annotated[bool, AppliesWhen(enabled=True)] = False
        signin: Annotated[Signin | None, AppliesWhen(remote=True)] = None
        api_key: SecretStr

    app = App("imgtool")
    app.add(Sync, serve, name="sync")
    app.add(Chained, serve, name="chain")

    inactive = invoke(
        app,
        ["sync", "--signin-user", "alice"],
        terminal=True,
        answers=["unused"],
    )
    active = invoke(
        app,
        ["sync", "--mode", "remote", "--signin-user", "alice"],
        terminal=True,
        answers=["typed"],
    )
    chained = invoke(
        app,
        ["chain", "--remote", "--signin-user", "alice"],
        terminal=True,
        answers=["key-only"],
    )

    assert inactive.exit_code == 0
    assert PROMPT not in inactive.stderr
    assert inactive.stderr == (
        'warning: --signin-* is dropped: it counts only when mode is "remote", '
        'and mode is "local"\n'
    )
    assert inactive.settings == Sync()
    assert active.exit_code == 0
    assert active.stderr == f"--signin-password{PROMPT}\n"
    assert active.settings.signin.password.get_secret_value() == "typed"
    assert chained.exit_code == 0
    assert chained.stderr.splitlines()[0] == f"--api-key{PROMPT}"
    assert "--signin-password" not in chained.stderr
    assert chained.settings.api_key.get_secret_value() == "key-only"
    assert chained.settings.signin is None


def test_a_tool_whose_validator_reads_a_secret_reaches_its_prompt():
    class Login(BaseModel):
        mode: Literal["local", "remote"] = "local"
        host: Annotated[str, AppliesWhen(mode="remote")] = "localhost"
        token: SecretStr

        @model_validator(mode="before")
        @classmethod
        def strip_token(cls, data: dict[str, object]) -> dict[str, object]:
            return {**data, "token": str(data["token"]).strip()}

    app = App("imgtool")
    app.add(Login, lambda settings: None, name="login")

    ran = invoke(
        app, ["login", "--host", "example.org"], terminal=True, answers=[" typed "]
    )

    assert ran.exit_code == 0
    assert ran.stderr == (
        f"--token{PROMPT}\n"
        'warning: --host is dropped: it counts only when mode is "remote", '
        'and mode is "local"\n'
    )
    assert ran.settings.token.get_secret_value() == "typed"


def test_a_secret_is_asked_for_by_the_rules_as_what_was_given_judges_them():
    class Sync(BaseModel):
        preset: Literal["slow", "fast"] = "slow"
        mode: Literal["local", "remote"] = "local"
        signin: Annotated[Signin | None, AppliesWhen(mode="remote")] = None

        @model_validator(mode="before")
        @classmethod
        def from_preset(cls, data: dict[str, object]) -> dict[str, object]:
            return {**data, "mode": "remote"} if data.get("preset") == "fast" else data

    app = App("imgtool")
    app.add(Sync, lambda settings: None, name="sync")

    ran = invoke(
        app,
        ["sync", "--preset", "fast", "--signin-user", "alice"],
        terminal=True,
        answers=["unused"],
    )

    assert (ran.exit_code, ran.stderr) == (
        2,
        "error: --signin-password or signin.password in the config file: required\n",
    )


class Joined(BaseModel):
    sep: str = ","
    prefix: Annotated[str, Hint(envvar="JOINED_PREFIX")] = ""
    password: SecretStr


JOINING = App("imgtool")
JOINING.add(Joined, lambda settings: None, name="join")


def test_surrounding_spaces_stay_in_a_flag_a_variable_and_an_answer():
    ran = invoke(
        JOINING,
        ["join", "--sep", " "],
        env={"JOINED_PREFIX": "img "},
        terminal=True,
        answers=[" pass phrase "],
    )

    assert ran.exit_code == 0
    assert (ran.settings.sep, ran.settings.prefix) == (" ", "img ")
    assert ran.settings.password.get_secret_value() == " pass phrase "


def test_a_variable_of_only_spaces_is_given():
    ran = invoke(
        JOINING, ["join"], env={"JOINED_PREFIX": "   "}, terminal=True, answers=["x"]
    )

    assert ran.exit_code == 0
    assert ran.settings.prefix == "   "


def test_a_secret_typed_as_a_flag_is_warned_about():
    ran = invoke(APP, ["serve", "--token", "s3cret"])

    assert ran.exit_code == 0
    assert ran.stderr.startswith("warning: --token: a secret given on the command")
    assert "s3cret" not in ran.stderr


def test_a_closed_standard_input_is_a_problem():
    ran = invoke(APP, ["resize", "a", "--crop", "@-"], stdin=None)

    assert errors(ran) == ["error: --crop: standard input is closed"]


# A field's own strictness holds: reading gives a flag's and a variable's text as
# the kind its place takes.
class Listen(BaseModel):
    port: Annotated[int, Field(strict=True), Hint(envvar="LISTEN_PORT")] = 8080
    rate: Annotated[float, Field(strict=True), Hint(envvar="LISTEN_RATE")] = 1.0
    fast: Annotated[bool, Field(strict=True), Hint(envvar="LISTEN_FAST")] = False
    name: Annotated[str, Field(strict=True), Hint(envvar="LISTEN_NAME")] = "x"


LISTENING = App("imgtool")
LISTENING.add(Listen, lambda settings: None, name="listen")
STRICTLY = Listen(port=5005, rate=10.0, fast=True, name="007")


def test_a_strict_setting_is_met_by_a_flag_and_a_variable():
    flags = ["--port", "5005", "--rate", "10", "--fast", "--name", "007"]
    variables = {
        "LISTEN_PORT": "5005",
        "LISTEN_RATE": "10",
        "LISTEN_FAST": "true",
        "LISTEN_NAME": "007",
    }

    assert invoke(LISTENING, ["listen", *flags]).settings == STRICTLY
    assert invoke(LISTENING, ["listen"], env=variables).settings == STRICTLY


def test_a_strict_setting_is_met_by_a_file_and_refuses_another_kind_there(tmp_path):
    good = tmp_path / "good.yaml"
    good.write_text('port: 5005\nrate: 10\nfast: true\nname: "007"\n', "utf-8")
    bad = tmp_path / "bad.yaml"
    bad.write_text('port: true\nrate: "10"\n', "utf-8")

    built = invoke(LISTENING, ["listen", "--config", str(good)])
    refused = invoke(LISTENING, ["listen", "--config", str(bad)])

    assert built.settings == STRICTLY
    assert errors(refused) == [
        f"error: {bad}: port: Input should be a valid integer",
        f"error: {bad}: rate: Input should be a valid number",
    ]


class Dated(BaseModel):
    when: date = Field(strict=True)


def test_a_strict_setting_no_file_or_flag_can_meet_refuses_the_command(capsys):
    app = App("imgtool")
    app.add(Dated, serve, name="dated")

    assert run_main(app, ["dated", "--help"], capsys) == (
        1,
        "",
        (
            "error: command 'dated': when: strict=True cannot be met there; a file "
            "or a flag gives no date object\n"
        ),
    )


# The command cannot be built, or the harness refuses the app.
class Reserving(BaseModel):
    config: int = 0


def test_a_model_the_command_line_refuses_fails_the_check_of_invoke():
    app = App("imgtool")
    app.add(Reserving, serve, name="bad")

    with pytest.raises(AppError) as refused:
        invoke(app, ["bad"])

    assert refused.value.problems == (
        (
            "command 'bad': config: it would take --config, which is reserved for the "
            "config file; give it Hint(flag=...)"
        ),
    )


def run_main(app, argv, capsys):
    with pytest.raises(SystemExit) as ended:
        app.main(argv)
    out, err = capsys.readouterr()
    return ended.value.code, out, err


def test_a_group_the_app_describes_that_no_command_makes_refuses_the_app(capsys):
    app = App("imgtool", groups={"imprt": "Bring images in.", "": "Nothing."})
    app.add(Serve, serve, name="import images")
    said = [
        f"error: the app's groups= describes {key!r}, which is no group of its commands"
        for key in ("imprt", "")
    ]

    with pytest.raises(AppError) as refused:
        invoke(app, ["--version"])
    code, out, err = run_main(app, ["import", "images"], capsys)

    assert refused.value.problems == tuple(
        line.removeprefix("error: ") for line in said
    )
    assert (code, out, err.splitlines()) == (1, "", said)


def test_a_command_that_cannot_be_built_exits_1_without_a_traceback(capsys):
    app = App("imgtool")
    app.add(Reserving, serve, name="bad")
    app.add(Serve, "no_such_module_anywhere:run", name="gone")

    assert run_main(app, ["bad"], capsys) == (
        1,
        "",
        (
            "error: command 'bad': config: it would take --config, which is reserved "
            "for the config file; give it Hint(flag=...)\n"
        ),
    )
    code, _, err = run_main(app, ["gone"], capsys)
    assert code == 1
    assert err.startswith(
        "error: command 'gone': its function 'no_such_module_anywhere:run' cannot "
        "be loaded: ModuleNotFoundError",
    )


class Hooked(BaseModel):
    hook: Annotated[Callable[[], None] | None, Hint(short="-k")] = None


def test_a_short_flag_on_a_setting_that_cannot_be_set_refuses_the_command(capsys):
    app = App("imgtool")
    app.add(Hooked, serve, name="hooked")

    assert run_main(app, ["hooked", "-k", "x"], capsys) == (
        1,
        "",
        (
            "error: command 'hooked': hook: it cannot be set (pydantic cannot "
            "describe its type: core_schema.CallableSchema), so it takes no "
            "positional, short flag or variable\n"
        ),
    )


def test_help_neither_loads_the_function_nor_reads_the_rest(capsys):
    app = App("imgtool")
    app.add(Serve, "no_such_module_anywhere:run", name="gone")

    code, out, _ = run_main(app, ["gone", "--port", "x", "--help"], capsys)

    assert code == 0
    assert "\n  imgtool gone [OPTIONS]\n" in out


class Terminal(io.StringIO):
    def isatty(self):
        return True


def test_main_reads_the_process_arguments_environment_and_terminal(
    capsys,
    monkeypatch,
):
    monkeypatch.setattr(sys, "argv", ["imgtool", "vault", "--needed-low", "1"])
    monkeypatch.setattr(sys, "stdin", Terminal())
    monkeypatch.setenv("VAULT_TOKEN", "")
    monkeypatch.setattr("getpass.getpass", lambda prompt: "typed")

    assert run_main(APP, None, capsys) == (0, "", "")


class Screened(io.StringIO):
    """Standard output at a terminal, whose size is known or not."""

    def __init__(self, columns):
        super().__init__()
        self.columns = columns

    def isatty(self):
        return True

    def fileno(self):
        if self.columns is None:
            raise io.UnsupportedOperation
        return 1


@pytest.mark.parametrize(("columns", "width"), [(50, 50), (None, 80)])
def test_main_lays_a_page_out_for_the_terminal_of_standard_output(
    monkeypatch,
    columns,
    width,
):
    shown = Screened(columns)
    monkeypatch.setattr(sys, "stdout", shown)
    monkeypatch.setattr(
        "os.get_terminal_size",
        lambda fd: __import__("os").terminal_size((columns, 24)),
    )
    monkeypatch.delenv("COLUMNS", raising=False)
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.setenv("TERM", "xterm")

    with pytest.raises(SystemExit):
        APP.main(["serve", "--help"])

    first = shown.getvalue().splitlines()[2]
    assert first == f"\x1b[1mUSAGE\x1b[0m\x1b[2m {'─' * (width - 6)}\x1b[0m"


def test_main_reads_a_setting_from_the_process_environment(capsys, monkeypatch):
    monkeypatch.delenv(VARIABLE, raising=False)
    monkeypatch.delenv(ANSWER, raising=False)
    monkeypatch.setattr(sys, "stdin", io.StringIO())
    monkeypatch.setenv("RESIZE_WIDTH", "0")

    assert run_main(APP, ["resize", "a"], capsys) == (
        2,
        "",
        "error: $RESIZE_WIDTH: Input should be greater than or equal to 1\n",
    )


def test_main_without_a_terminal_asks_for_nothing(capsys, monkeypatch):
    monkeypatch.setattr(sys, "stdin", io.StringIO())
    monkeypatch.delenv("VAULT_TOKEN", raising=False)

    code, _, err = run_main(APP, ["vault", "--needed-low", "1"], capsys)

    assert (code, err) == (
        2,
        "error: --token or $VAULT_TOKEN or token in the config file: required\n",
    )


def test_main_with_standard_input_closed_reads_nothing(capsys, monkeypatch):
    monkeypatch.setattr(sys, "stdin", None)
    monkeypatch.setenv("VAULT_TOKEN", "from-the-environment")

    code, _, err = run_main(
        APP, ["vault", "--needed-low", "1", "--token", "@-"], capsys
    )

    assert (code, err) == (2, "error: --token: standard input is closed\n")


class Late(BaseModel):
    other: "Undefined"  # noqa: F821 - never defined


@pytest.mark.parametrize(
    "argv",
    [["late"], ["late", "-h"], ["--completion", "bash"]],
    ids=["run", "help", "completion"],
)
def test_a_model_pydantic_cannot_describe_is_a_command_that_cannot_be_built(
    argv, capsys
):
    app = App("imgtool")
    app.add(Late, serve, name="late")

    code, out, err = run_main(app, argv, capsys)

    assert (code, out) == (1, "")
    assert err.startswith(
        "error: command 'late': Late cannot be described: PydanticUserError: `Late` "
        "is not fully defined; you should define `Undefined`",
    )
    assert len(err.splitlines()) == 1


# Standard output closed early, and what cannot be written.
class Listing(BaseModel):
    count: int = 3


class Listed(BaseModel):
    names: list[str]


def listing(settings):
    return Listed(names=[f"image-{number}.png" for number in range(settings.count)])


def piped(*_):
    raise BrokenPipeError(32, "Broken pipe")


def listing_app():
    app = App("imgtool", version="1.0")
    app.add(Listing, listing)
    app.add(Listing, piped, name="piped")
    return app


def closed_stdout(monkeypatch):
    """Make standard output a pipe whose reader has gone, as after ``| head``.

    It is set in the test itself, since pytest's capture sets standard output
    again when the test starts.
    """
    reader, writer = os.pipe()
    os.close(reader)
    stream = os.fdopen(writer, "w", encoding="utf-8")
    monkeypatch.setattr(sys, "stdout", stream)
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))
    return stream


@pytest.mark.parametrize(
    "argv",
    [
        ["listing", "--count", "5000"],
        ["listing"],
        ["piped"],
        ["--version"],
        ["--completion", "zsh"],
        ["listing", "-h"],
    ],
    ids=["large", "small", "function", "version", "completion", "help"],
)
def test_a_reader_that_stops_early_ends_the_run_quietly(argv, monkeypatch, capsys):
    with closed_stdout(monkeypatch) as stream:
        with pytest.raises(SystemExit) as ended:
            listing_app().main(argv)
        shown = os.fstat(stream.fileno())

    assert ended.value.code == 141
    assert capsys.readouterr().err == ""
    assert os.path.samestat(shown, Path(os.devnull).stat())


def test_a_stream_that_breaks_without_a_file_ends_the_run_quietly(monkeypatch, capsys):
    class Broken(io.StringIO):
        def write(self, text):
            raise BrokenPipeError(32, "Broken pipe")

    monkeypatch.setattr(sys, "stdout", Broken())
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))

    assert run_main(listing_app(), ["listing"], capsys)[0] == 141


def test_a_broken_pipe_in_the_function_ends_the_run_quietly():
    ran = invoke(listing_app(), ["piped"])

    assert (ran.exit_code, ran.stdout, ran.stderr) == (141, "", "")


class Rename(BaseModel):
    source: Path


class Renamed(BaseModel):
    source: Path


def test_a_result_pydantic_cannot_write_as_json_is_one_error():
    app = App("imgtool")
    app.add(Rename, lambda settings: Renamed(source=settings.source), name="rename")

    ran = invoke(app, ["rename", "--source", "caf\udce9.png"])

    assert (ran.exit_code, ran.stdout) == (1, "")
    assert ran.stderr.startswith(
        "error: the result cannot be written as JSON: Error serializing to JSON: "
    )
    assert len(ran.stderr.splitlines()) == 1
    assert ran.result == Renamed(source=Path("caf\udce9.png"))


# A control character in a message is written as its escape.
class Job(BaseModel):
    id: uuid.UUID | None = None
    label: Annotated[str, Hint(envvar="JOB_LABEL")] = "x"

    @field_validator("label")
    @classmethod
    def plain(cls, value):
        if not value.isidentifier():
            msg = f"{value} is not a plain name"
            raise ValueError(msg)
        return value


@pytest.mark.parametrize(
    ("argv", "env", "said"),
    [
        (
            ["job", "--id", "\x1b[2K\rok"],
            {},
            (
                "error: --id: Input should be a valid UUID, invalid character: "
                "found `\\x1b` at 0"
            ),
        ),
        (
            ["job"],
            {"JOB_LABEL": "a\nwarning: --id: forged"},
            (
                "error: $JOB_LABEL: Value error, a\\x0awarning: --id: forged is "
                "not a plain name"
            ),
        ),
        (
            ["job", "--x\nerror: --label: forged"],
            {},
            "error: --x\\x0aerror: --label: forged: no such option",
        ),
        (
            ["jo\x1bb"],
            {},
            "error: jo\\x1bb: no such command; the commands are job",
        ),
    ],
    ids=["pydantic", "validator", "word", "command"],
)
def test_a_control_character_in_a_message_is_written_as_its_escape(argv, env, said):
    app = App("imgtool")
    app.add(Job, serve, name="job")

    ran = invoke(app, argv, env=env)

    assert ran.exit_code == 2
    assert ran.stderr == f"{said}\n"
