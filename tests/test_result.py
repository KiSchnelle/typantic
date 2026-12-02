"""A returned model goes to the file the result variable names, and nowhere else."""

import io
import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest
from harness import invoke
from pydantic import BaseModel

from typantic import _names
from typantic.app import App
from typantic.entry import ANSWER, RESULT, VARIABLE

PRINTED = '{\n  "images": 2\n}\n'


class Resize(BaseModel):
    """Resize every image in a folder."""

    count: int = 2


class Resized(BaseModel):
    images: int


class Rename(BaseModel):
    source: Path


def resize(settings):
    return Resized(images=settings.count)


def clean(settings):
    return None


def rename(settings):
    return Rename(source=settings.source)


def made():
    app = App("imgtool", version="1.0")
    app.add(Resize, resize)
    app.add(Resize, clean)
    app.add(Rename, rename)
    return app


def test_the_variable_is_the_package_prefix_and_result():
    assert f"{_names.ENV_PREFIX}RESULT" == RESULT


# Through the harness.
def test_the_file_holds_what_would_have_been_printed_and_nothing_is_printed(tmp_path):
    file = tmp_path / "result.json"
    file.write_text("a result from before", encoding="utf-8")

    printed = invoke(made(), ["resize", "--count", "3"])
    ran = invoke(made(), ["resize", "--count", "3"], env={RESULT: str(file)})

    assert (ran.exit_code, ran.stdout, ran.stderr) == (0, "", "")
    assert file.read_text(encoding="utf-8") == printed.stdout
    assert printed.stdout == '{\n  "images": 3\n}\n'
    assert ran.result == Resized(images=3)
    assert list(tmp_path.iterdir()) == [file]


def test_a_function_that_returns_nothing_writes_no_file(tmp_path):
    kept = tmp_path / "kept.json"
    kept.write_text("a result from before", encoding="utf-8")
    absent = tmp_path / "absent.json"

    ran = invoke(made(), ["clean"], env={RESULT: str(kept)})
    invoke(made(), ["clean"], env={RESULT: str(absent)})

    assert (ran.exit_code, ran.stdout, ran.stderr) == (0, "", "")
    assert kept.read_text(encoding="utf-8") == "a result from before"
    assert list(tmp_path.iterdir()) == [kept]


def test_an_empty_variable_names_no_file(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    ran = invoke(made(), ["resize"], env={RESULT: ""})

    assert (ran.exit_code, ran.stdout, ran.stderr) == (0, PRINTED, "")
    assert list(tmp_path.iterdir()) == []


def test_a_relative_path_is_taken_from_the_folder_the_run_starts_in(
    tmp_path,
    monkeypatch,
):
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(tmp_path)

    def wander(settings):
        os.chdir(elsewhere)
        return Resized(images=settings.count)

    app = App("imgtool")
    app.add(Resize, wander)

    ran = invoke(app, ["wander"], env={RESULT: "result.json"})

    assert ran.exit_code == 0
    assert (tmp_path / "result.json").read_text(encoding="utf-8") == PRINTED
    assert list(elsewhere.iterdir()) == []


@pytest.mark.parametrize(
    ("where", "reason"),
    [
        ("gone/result.json", "No such file or directory"),
        ("result.json", "Is a directory"),
    ],
    ids=["missing folder", "a folder in its place"],
)
def test_a_file_that_cannot_be_written_is_one_error_after_the_run(
    tmp_path,
    where,
    reason,
):
    folder = tmp_path / "result.json"
    folder.mkdir()
    file = tmp_path / where

    ran = invoke(made(), ["resize"], env={RESULT: str(file)})

    assert (ran.exit_code, ran.stdout, ran.stderr) == (
        1,
        "",
        f"error: the result cannot be written to {file}: {reason}\n",
    )
    assert ran.result == Resized(images=2)
    assert list(tmp_path.iterdir()) == [folder]
    assert list(folder.iterdir()) == []


def test_a_result_with_no_json_form_is_one_error_and_no_file(tmp_path):
    file = tmp_path / "result.json"

    ran = invoke(
        made(), ["rename", "--source", "caf\udce9.png"], env={RESULT: str(file)}
    )

    assert (ran.exit_code, ran.stdout) == (1, "")
    assert ran.stderr.startswith(
        "error: the result cannot be written as JSON: Error serializing to JSON: "
    )
    assert len(ran.stderr.splitlines()) == 1
    assert list(tmp_path.iterdir()) == []


def test_the_machine_entry_ignores_the_variable(tmp_path):
    file = tmp_path / "result.json"

    ran = invoke(made(), [], env={VARIABLE: "describe", RESULT: str(file)})

    assert ran.exit_code == 0
    assert json.loads(ran.stdout)["name"] == "imgtool"
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(
    ("line", "outcome"),
    [
        ((["--version"], {}), (0, "imgtool 1.0\n")),
        ((["resize", "--help"], {}), (0, "imgtool resize [OPTIONS]")),
        (([], {}), (2, "")),
        ((["resize", "--count", "x"], {}), (2, "")),
        ((["clean"], {}), (0, "")),
        (([], {VARIABLE: "describe"}), (0, '"name": "imgtool"')),
    ],
    ids=["version", "help", "the app alone", "a refused line", "no result", "entry"],
)
def test_main_takes_the_variable_out_of_the_environment_whatever_the_line_asks(
    tmp_path,
    monkeypatch,
    capsys,
    line,
    outcome,
):
    argv, env = line
    code, shown = outcome
    file = tmp_path / "result.json"
    monkeypatch.delenv(VARIABLE, raising=False)
    monkeypatch.delenv(ANSWER, raising=False)
    monkeypatch.setenv(RESULT, str(file))
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(sys, "stdin", io.StringIO())

    with pytest.raises(SystemExit) as ended:
        made().main(argv)

    assert ended.value.code == code
    assert shown in capsys.readouterr().out
    assert RESULT not in os.environ
    assert list(tmp_path.iterdir()) == []


# Through a real process.
TOOL = '''
    """An example tool whose function prints, starts a program and returns."""

    import os
    import subprocess
    import sys

    from pydantic import BaseModel

    from typantic.app import App
    from typantic.entry import RESULT

    SAY = "import os, sys; print(os.environ.get(sys.argv[1], 'unset'))"


    class Resize(BaseModel):
        """Resize every image in a folder."""

        count: int = 2


    class Resized(BaseModel):
        images: int
        seen: str | None


    def resize(settings):
        print("resizing", flush=True)
        subprocess.run([sys.executable, "-c", SAY, RESULT], check=True)
        return Resized(images=settings.count, seen=os.environ.get(RESULT))


    def clean(settings):
        print("cleaning")


    app = App("imgtool", version="1.0")
    app.add(Resize, resize)
    app.add(Resize, clean)

    if __name__ == "__main__":
        app.main()
'''


@pytest.fixture
def tool(tmp_path):
    script = tmp_path / "imgtool.py"
    script.write_text(textwrap.dedent(TOOL), encoding="utf-8")
    asked = {RESULT, VARIABLE, ANSWER}
    outside = {name: value for name, value in os.environ.items() if name not in asked}

    def run(*words, env=None):
        return subprocess.run(  # noqa: S603 - the interpreter running these tests
            [sys.executable, str(script), *words],
            env={**outside, **(env or {})},
            cwd=tmp_path,
            capture_output=True,
            text=True,
            check=False,
        )

    return run


def test_a_real_process_writes_the_result_apart_from_what_the_tool_prints(
    tool,
    tmp_path,
):
    file = tmp_path / "result.json"

    printed = tool("resize", "--count", "3")
    ran = tool("resize", "--count", "3", env={RESULT: str(file)})

    assert (ran.returncode, ran.stdout, ran.stderr) == (0, "resizing\nunset\n", "")
    assert printed.stdout == f"resizing\nunset\n{file.read_text(encoding='utf-8')}"
    assert json.loads(file.read_text(encoding="utf-8")) == {"images": 3, "seen": None}


def test_a_real_process_whose_function_returns_nothing_leaves_the_file(
    tool,
    tmp_path,
):
    file = tmp_path / "result.json"
    file.write_text("a result from before", encoding="utf-8")

    ran = tool("clean", env={RESULT: str(file)})

    assert (ran.returncode, ran.stdout, ran.stderr) == (0, "cleaning\n", "")
    assert file.read_text(encoding="utf-8") == "a result from before"


def test_a_real_process_with_the_variable_empty_prints_the_result(tool):
    ran = tool("resize", env={RESULT: ""})

    assert ran.returncode == 0
    assert ran.stdout == 'resizing\nunset\n{\n  "images": 2,\n  "seen": null\n}\n'


def test_a_real_process_that_cannot_write_the_file_says_so_without_a_traceback(
    tool,
    tmp_path,
):
    file = tmp_path / "gone" / "result.json"

    ran = tool("resize", env={RESULT: str(file)})

    assert (ran.returncode, ran.stdout, ran.stderr) == (
        1,
        "resizing\nunset\n",
        f"error: the result cannot be written to {file}: No such file or directory\n",
    )
