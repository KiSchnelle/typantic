"""The machine entry describes an app and checks values, and answers nothing else."""

import enum
import importlib
import io
import json
import math
import os
import subprocess
import sys
import textwrap
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Literal

import pytest
from harness import entry
from pydantic import BaseModel, ConfigDict, Field, WithJsonSchema, field_validator

from typantic import _names
from typantic.app import App
from typantic.description import describe
from typantic.entry import ANSWER, FORMAT, VARIABLE, _notice
from typantic.markers import AppliesWhen
from typantic.rules import Notice

GONE = "no_such_module_anywhere"
NO_JSON = {"error": "standard input holds no JSON document"}


class Resize(BaseModel):
    """Resize every image in a folder."""

    source: str
    width: int = Field(800, ge=1)
    format: Literal["png", "jpeg"] = "png"
    quality: Annotated[int, AppliesWhen(format="jpeg")] = 90


class Failing(BaseModel):
    """Resize every image in a folder."""

    source: str

    @field_validator("source")
    @classmethod
    def broken(cls, value):
        msg = "the validator broke"
        raise RuntimeError(msg)


class Broken(BaseModel):
    level: Annotated[int, AppliesWhen(format="parquet")] = 5


class Later(BaseModel):
    later: "Missing" = None  # noqa: F821


class Clashing(BaseModel):
    width: int = Field(0, alias="height")
    height: int = 0


def made():
    app = App("imgtool", version="1.2.0")
    app.add(Resize, f"{GONE}:resize", name="resize")
    app.add(Resize, f"{GONE}:clean", name="clean", destructive=True, hidden=True)
    app.add(Broken, f"{GONE}:broken", name="broken")
    app.add(Later, f"{GONE}:later", name="later")
    app.add(Failing, f"{GONE}:fail", name="fail", service=True, file_only=True)
    app.add(Clashing, f"{GONE}:sizes", name="sizes")
    return app


def strict(text):
    """A JSON document read as a browser reads it: no infinity, no NaN."""

    def refuse(constant):
        msg = f"not strict JSON: {constant}"
        raise ValueError(msg)

    return json.loads(text, parse_constant=refuse)


def entered(value, argv=(), given="", app=None):
    stdout = io.StringIO()
    app = made() if app is None else app
    status = entry(app, value, list(argv), io.StringIO(given), stdout)
    lines = stdout.getvalue().splitlines()
    assert len(lines) == 1
    return status, strict(lines[0])


def test_the_variables_are_the_package_prefix_and_entry_then_answer():
    assert f"{_names.ENV_PREFIX}ENTRY" == VARIABLE
    assert f"{_names.ENV_PREFIX}ENTRY_ANSWER" == ANSWER


# describe.
def test_describe_prints_the_app_and_every_command():
    status, document = entered("describe")

    resize = json.loads(json.dumps(describe(Resize)))
    assert status == 0
    assert document == {
        "format": FORMAT,
        "name": "imgtool",
        "version": "1.2.0",
        "commands": [
            {
                "words": ["resize"],
                "help": "Resize every image in a folder.",
                "marks": [],
                "description": resize,
            },
            {
                "words": ["clean"],
                "help": "Resize every image in a folder.",
                "marks": ["destructive", "hidden"],
                "description": resize,
            },
            {
                "words": ["broken"],
                "help": "",
                "marks": [],
                "error": (
                    "ModelError: Broken cannot be used:\n  level: its rule names "
                    "'format', which is no other setting of its model"
                ),
            },
            {
                "words": ["later"],
                "help": "",
                "marks": [],
                "error": document["commands"][3]["error"],
            },
            {
                "words": ["fail"],
                "help": "Resize every image in a folder.",
                "marks": ["file_only", "service"],
                "description": json.loads(json.dumps(describe(Failing))),
            },
            {
                "words": ["sizes"],
                "help": "",
                "marks": [],
                "error": (
                    "ModelError: Clashing cannot be used:\n  width, height: each is "
                    "read under the key 'height'"
                ),
            },
        ],
    }
    assert document["commands"][3]["error"].startswith(
        "PydanticUserError: `Later` is not fully defined",
    )


def test_describe_takes_no_arguments():
    assert entered("describe", ["resize"]) == (
        2,
        {"error": "describe takes no arguments: 'resize'"},
    )


def test_an_app_without_a_version_given_states_none():
    stdout = io.StringIO()
    entry(App("imgtool-cli"), "describe", [], io.StringIO(), stdout)

    document = json.loads(stdout.getvalue())
    assert document["version"] is None
    assert document["commands"] == []


def test_describe_states_the_version_of_the_distribution_named_like_the_app(
    tmp_path, monkeypatch
):
    info = tmp_path / "imgtool-1.2.3.dist-info"
    info.mkdir()
    (info / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: imgtool\nVersion: 1.2.3\n",
        encoding="utf-8",
    )
    monkeypatch.syspath_prepend(tmp_path)
    importlib.invalidate_caches()

    status, document = entered("describe", app=App("imgtool"))

    assert (status, document["version"]) == (0, "1.2.3")


class Timeout(float, enum.Enum):
    SHORT = 5.0
    NEVER = math.inf


class Server(BaseModel):
    host: str = "localhost"
    timeout: Timeout = Timeout.SHORT


class ServerRuled(BaseModel):
    host: str = "localhost"
    timeout: Timeout = Timeout.SHORT
    keepalive: Annotated[int, AppliesWhen(timeout=Timeout.SHORT)] = 60


class Export(BaseModel):
    level: float = Field(1.0, examples=[math.inf, math.nan])


def with_a_path(schema):
    schema["examples"] = [{"folder": Path("data/in")}]


class Folder(BaseModel):
    model_config = ConfigDict(json_schema_extra=with_a_path)

    folder: Path = Path("out")


class Stepped(BaseModel):
    step: Annotated[float, WithJsonSchema({"minimum": Decimal("0.5")})] = 1.0


def unwritable():
    app = App("imgtool")
    app.add(Server, f"{GONE}:serve", name="serve")
    app.add(Export, f"{GONE}:export", name="export")
    app.add(Folder, f"{GONE}:folder", name="folder")
    app.add(Stepped, f"{GONE}:step", name="step")
    app.add(Resize, f"{GONE}:resize", name="resize")
    return app


def test_a_description_json_cannot_write_is_listed_as_its_commands_error():
    status, document = entered("describe", app=unwritable())

    non_finite = "ValueError: Out of range float values are not JSON compliant"
    rows = document["commands"]
    assert status == 0
    assert [row["words"] for row in rows] == [
        ["serve"],
        ["export"],
        ["folder"],
        ["step"],
        ["resize"],
    ]
    assert rows[0]["error"].startswith(non_finite)
    assert rows[1]["error"].startswith(non_finite)
    assert rows[2]["error"].startswith("TypeError: Object of type ")
    assert rows[3]["error"] == (
        "TypeError: Object of type Decimal is not JSON serializable"
    )
    assert not any("description" in row for row in rows[:4])
    assert rows[4]["description"] == strict(json.dumps(describe(Resize)))


def test_check_answers_in_strict_json_where_a_value_is_infinite():
    app = App("imgtool")
    app.add(ServerRuled, f"{GONE}:serve", name="serve")
    status, document = entered("check", ["serve"], '{"keepalive": 10}', app)

    assert status == 2
    assert "cannot match" in str(document["error"])
    assert strict(json.dumps(document)) == document

    notice = _notice(Notice(("keepalive",), ("timeout",), (math.inf,), 5.0))
    assert strict(json.dumps(notice)) == {
        "path": ["keepalive"],
        "control": ["timeout"],
        "message": (
            "keepalive is dropped: it counts only when timeout is Infinity, "
            "and timeout is 5.0"
        ),
    }


@pytest.mark.parametrize(
    ("words", "given"),
    [("export", '{"level": 2}'), ("folder", '{"folder": "in"}')],
)
def test_check_of_a_description_json_cannot_write_still_builds(words, given):
    status, document = entered("check", [words], given, unwritable())

    assert (status, document) == (0, {"ok": True, "notices": []})


# check.
def test_check_accepts_what_builds_and_says_what_was_dropped():
    given = json.dumps({"source": "photos", "quality": 50})

    assert entered("check", ["resize"], given) == (
        0,
        {
            "ok": True,
            "notices": [
                {
                    "path": ["quality"],
                    "control": ["format"],
                    "message": (
                        'quality is dropped: it counts only when format is "jpeg", '
                        'and format is "png"'
                    ),
                },
            ],
        },
    )


def test_check_says_what_cannot_build_the_settings():
    status, document = entered("check", ["resize"], '{"width": 0}')

    assert status == 2
    assert document == {
        "ok": False,
        "problems": [
            {"path": ["source"], "kind": "missing", "message": "Field required"},
            {
                "path": ["width"],
                "kind": "greater_than_equal",
                "message": "Input should be greater than or equal to 1",
            },
        ],
    }


@pytest.mark.parametrize(
    ("argv", "error"),
    [
        (["rezise"], "no command is named 'rezise'"),
        (["resize", "all"], "no command is named 'resize all'"),
        ([], "no command is named ''"),
    ],
)
def test_words_that_select_no_command_are_refused(argv, error):
    assert entered("check", argv, "{}") == (2, {"error": error})


@pytest.mark.parametrize(
    "given",
    [
        "",
        "{",
        "nope",
        "{'source': 'photos'}",
        "[" * 100_000,
        "[" * 101 + "]" * 101,
        "1" * 5000,
        '{"source": "photos", "width": NaN}',
        '{"source": "photos", "width": Infinity}',
        '{"source": "photos", "width": -Infinity}',
        '{"source": "photos", "width": 0, "width": 5}',
        '{"source": "\\ud83d"}',
        '{"\\udc00": 1}',
    ],
)
def test_input_that_is_no_json_is_refused(given):
    assert entered("check", ["resize"], given) == (2, NO_JSON)


def test_input_that_cannot_be_decoded_is_refused():
    stdin = io.TextIOWrapper(io.BytesIO(b"\xff\xfe{"), encoding="utf-8")
    stdout = io.StringIO()

    status = entry(made(), "check", ["resize"], stdin, stdout)

    assert (status, json.loads(stdout.getvalue())) == (2, NO_JSON)


def test_a_model_no_interface_can_serve_is_refused():
    status, document = entered("check", ["broken"], "{}")

    assert status == 2
    assert document == {
        "error": (
            "ModelError: Broken cannot be used:\n  level: its rule names 'format', "
            "which is no other setting of its model"
        ),
    }


def test_a_model_only_the_core_s_check_refuses_is_refused():
    status, document = entered("check", ["sizes"], '{"height": 5}')

    assert status == 2
    assert document == {
        "error": (
            "ModelError: Clashing cannot be used:\n  width, height: each is read "
            "under the key 'height'"
        ),
    }


def test_a_model_that_cannot_be_described_is_refused_as_describe_tells_it():
    status, document = entered("check", ["later"], "{}")

    assert status == 2
    assert document["error"].startswith(
        "PydanticUserError: `Later` is not fully defined",
    )


@pytest.mark.parametrize("value", ["run", "", "DESCRIBE", "check "])
def test_anything_else_asked_is_refused(value):
    assert entered(value, ["resize"], '{"source": "photos"}') == (
        2,
        {"error": f"{VARIABLE} is {value!r}; it asks for describe or check"},
    )


def test_an_exception_of_the_application_passes_through(tmp_path):
    stdout = io.StringIO()
    file = tmp_path / "answer.json"

    with pytest.raises(RuntimeError, match="the validator broke"):
        entry(
            made(),
            "check",
            ["fail"],
            io.StringIO('{"source": "photos"}'),
            stdout,
            file=str(file),
        )

    assert stdout.getvalue() == ""
    assert list(tmp_path.iterdir()) == []


def test_errors_and_answers_are_printed_one_line_each():
    stdout = io.StringIO()
    entry(made(), "describe", [], io.StringIO(), stdout)

    assert stdout.getvalue().count("\n") == 1
    assert stdout.getvalue().endswith("\n")


# The answer's file.
def test_the_answer_is_written_whole_to_the_file_named_and_nothing_else_there(
    tmp_path,
):
    file = tmp_path / "answer.json"
    file.write_text("an answer from before", encoding="utf-8")
    stdout = io.StringIO()

    status = entry(made(), "describe", [], io.StringIO(), stdout, file=str(file))

    assert status == 0
    assert stdout.getvalue() == ""
    assert strict(file.read_text(encoding="utf-8"))["name"] == "imgtool"
    assert list(tmp_path.iterdir()) == [file]


def test_an_answer_that_cannot_be_put_in_place_leaves_nothing_beside_it(tmp_path):
    folder = tmp_path / "answer.json"
    folder.mkdir()

    with pytest.raises(OSError, match=r"answer\.json"):
        entry(made(), "describe", [], io.StringIO(), io.StringIO(), file=str(folder))

    assert list(tmp_path.iterdir()) == [folder]
    assert list(folder.iterdir()) == []


# A real process.
APP = '''
    """An example tool, answering the machine entry from its own script."""

    from pydantic import BaseModel, field_validator

    from typantic.app import App


    class Resize(BaseModel):
        """Resize every image in a folder."""

        source: str
        width: int = 800

        @field_validator("width")
        @classmethod
        def wide_enough(cls, value):
            print("checking")
            if value < 100:
                msg = "too narrow"
                raise ValueError(msg)
            return value


    app = App("imgtool", version="1.0")
    app.add(Resize, "imgtool_jobs:resize")

    if __name__ == "__main__":
        app.main()
'''


LOUD = '''
    """An example tool that writes to standard output in every way it can."""

    import atexit
    import logging
    import subprocess
    import sys

    from pydantic import BaseModel, field_validator

    from typantic.app import App

    print("loading the tool")
    atexit.register(print, "goodbye")
    logging.basicConfig(level=logging.INFO, stream=sys.stdout, format="%(message)s")


    class Resize(BaseModel):
        """Resize every image in a folder."""

        source: str = "photos"

        @field_validator("source")
        @classmethod
        def told(cls, value):
            logging.getLogger("imgtool").info("checking %s", value)
            child = [sys.executable, "-c", "print('a child says hi')"]
            subprocess.run(child, check=True)
            return value


    app = App("imgtool", version="1.0")
    app.add(Resize, "imgtool_jobs:resize")

    if __name__ == "__main__":
        app.main()
'''


@pytest.fixture
def tool(tmp_path):
    (tmp_path / "imgtool.py").write_text(textwrap.dedent(APP), encoding="utf-8")
    (tmp_path / "loud.py").write_text(textwrap.dedent(LOUD), encoding="utf-8")

    def run(value, *words, given="", script="imgtool.py", answer=None):
        asked = (
            {VARIABLE: value} if answer is None else {VARIABLE: value, ANSWER: answer}
        )
        return subprocess.run(  # noqa: S603 - the interpreter running these tests
            [sys.executable, str(tmp_path / script), *words],
            input=given,
            env={**os.environ, **asked},
            capture_output=True,
            text=True,
            check=False,
        )

    return run


def test_a_real_process_describes_itself(tool):
    done = tool("describe")

    document = json.loads(done.stdout)
    assert done.returncode == 0
    assert [row["words"] for row in document["commands"]] == [["resize"]]
    assert document["version"] == "1.0"
    assert done.stderr == ""


def test_a_real_process_checks_what_was_given(tool, tmp_path):
    file = tmp_path / "answer.json"
    refused = tool(
        "check",
        "resize",
        given='{"source": "photos", "width": 50}',
        answer=str(file),
    )
    accepted = tool("check", "resize", given='{"source": "photos"}')

    assert (refused.returncode, json.loads(file.read_text(encoding="utf-8"))) == (
        2,
        {
            "ok": False,
            "problems": [
                {
                    "path": ["width"],
                    "kind": "value_error",
                    "message": "Value error, too narrow",
                },
            ],
        },
    )
    assert refused.stdout == "checking\n"
    assert (accepted.returncode, json.loads(accepted.stdout)) == (
        0,
        {"ok": True, "notices": []},
    )


def test_a_real_process_answers_into_the_file_whatever_else_it_writes(tool, tmp_path):
    file = tmp_path / "answer.json"

    checked = tool(
        "check",
        "resize",
        given='{"source": "x"}',
        script="loud.py",
        answer=str(file),
    )

    assert checked.returncode == 0
    assert json.loads(file.read_text(encoding="utf-8")) == {
        "ok": True,
        "notices": [],
    }
    assert checked.stdout.splitlines() == [
        "loading the tool",
        "checking x",
        "a child says hi",
        "goodbye",
    ]
    described = tool("describe", script="loud.py", answer=str(file))
    assert json.loads(file.read_text(encoding="utf-8"))["version"] == "1.0"
    assert described.stdout.splitlines() == ["loading the tool", "goodbye"]


def test_a_real_process_refuses_without_a_traceback(tool):
    done = tool("run", "resize", given="{}")

    assert done.returncode == 2
    assert json.loads(done.stdout) == {
        "error": f"{VARIABLE} is 'run'; it asks for describe or check",
    }
    assert "Traceback" not in done.stderr
