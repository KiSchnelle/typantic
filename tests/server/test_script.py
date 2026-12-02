"""The job's script: its text, and what it records under the real /bin/sh."""

import json
import os
import shlex
import shutil
import signal
import subprocess
import time
from pathlib import Path
from typing import Annotated

import imgtool
import pytest
from conftest import end, fresh_id
from pydantic import BaseModel, SecretStr

from typantic import Hint, _names
from typantic.description import describe
from typantic.entry import RESULT
from typantic.server.script import Parts, direct, script, variables
from typantic.server.states import TIME, parse

STANDIN = Path(__file__).parent / "bin" / "imgtool-standin"
EXPECTED = "imgtool 1.2"
DEADLINE = 20.0
BASH = shutil.which("bash")
SHELLS = [
    pytest.param("/bin/sh", id="sh"),
    pytest.param(
        BASH,
        id="bash as sh",
        marks=pytest.mark.skipif(BASH is None, reason="bash is not installed here"),
    ),
]
"""The shells a job's script is run by: /bin/sh, and bash called as sh."""


def test_this_machine_s_script_is_written_line_by_line():
    folder = Path(f"/home/ana/.{_names.PACKAGE}/jobs/20261117-160233-b81d")
    parts = direct(folder, "/home/ana/venv/bin/imgtool", ["resize"])

    text = script(folder, 1, parts, unset=["IMGTOOL_WIDTH"], expected=EXPECTED)

    now = '"$("$job_date" -u +%Y-%m-%dT%H:%M:%SZ)"'
    assert text.splitlines() == [
        "#!/bin/sh",
        f"cd {folder} || exit 97",
        '[ "$(cat job.run 2>/dev/null)" = 1 ] || exit 98',
        "exec </dev/null >>job.log 2>&1",
        "job_date=$(command -v date)",
        "if [ -e job.stop ]; then",
        f"  printf 'not-run 1 %s stopped before it started\\n' {now} >>job.status",
        "  exit 99",
        "fi",
        f'printf \'started 1 %s %s %s\\n\' {now} "$(uname -n)" "$$" >>job.status',
        (
            "command unset IMGTOOL_WIDTH || { printf 'not-run 1 %s a setup line "
            "made a variable of the settings read-only; see the log\\n' "
            f"{now} >>job.status; exit 99; }}"
        ),
        "if ! said=$(/home/ana/venv/bin/imgtool --version); then",
        '  [ -z "$said" ] || printf \'%s\\n\' "$said"',
        (
            "  printf 'not-run 1 %s the tool did not start here; see the log\\n' "
            f"{now} >>job.status"
        ),
        "  exit 99",
        "fi",
        "said=${said##*",
        "}",
        "if [ \"$said\" != 'imgtool 1.2' ]; then",
        (
            "  printf 'error: this job was prepared for %s; here the tool says: %s\\n' "
            "'imgtool 1.2' \"$said\""
        ),
        (
            f"  printf 'not-run 1 %s prepared for %s; here: %s\\n' {now} 'imgtool 1.2' "
            '"$said" >>job.status'
        ),
        "  exit 99",
        "fi",
        "trap : TERM INT",
        (
            f"{RESULT}={folder}/job.result.json /home/ana/venv/bin/imgtool resize "
            "--config job.settings.json"
        ),
        "s=$?",
        f"printf 'ended 1 %s %s\\n' {now} \"$s\" >>job.status",
        'exit "$s"',
    ]
    assert text.endswith('exit "$s"\n')


def test_a_scheduler_s_directives_follow_the_first_line_and_its_id_the_start():
    parts = Parts(
        directives=["#SBATCH --partition=gpu", "#SBATCH --time=120"],
        variable="SLURM_JOB_ID",
        version="imgtool --version",
        command="imgtool resize --config job.settings.json",
    )

    lines = script(Path("/s/jobs/j"), 3, parts, unset=[], expected=EXPECTED).split("\n")

    assert lines[:4] == [
        "#!/bin/sh",
        "#SBATCH --partition=gpu",
        "#SBATCH --time=120",
        "cd /s/jobs/j || exit 97",
    ]
    assert lines[11] == (
        'printf \'started 3 %s %s %s %s\\n\' "$("$job_date" -u +%Y-%m-%dT%H:%M:%SZ)" '
        '"$(uname -n)" "$$" "$SLURM_JOB_ID" >>job.status'
    )
    assert lines[12] == "if ! said=$(imgtool --version); then"
    assert "unset" not in "".join(lines)


def test_each_setup_line_follows_the_start_quoted_and_looked_at():
    folder = Path("/s/jobs/j")
    setup = [". /etc/profile.d/modules.sh", "module load 'cuda/12' # the GPU"]
    parts = direct(folder, "/home/ana/venv/bin/imgtool", ["resize"], setup)

    lines = script(folder, 2, parts, unset=["IMGTOOL_WIDTH"], expected=EXPECTED)
    bare = script(
        folder, 2, parts._replace(setup=()), unset=["IMGTOOL_WIDTH"], expected=EXPECTED
    )

    now = '"$("$job_date" -u +%Y-%m-%dT%H:%M:%SZ)"'
    failed = (
        "set +e; printf 'not-run 2 %s setup line %s failed; see the log\\n' "
        f'{now} "$job_setup_line" >>/s/jobs/j/job.status'
    )
    at_exit = f'[ -z "$job_setup_line" ] || {{ {failed}; exit 99; }}'
    looked_at = f"[ $? -eq 0 ] || {{ {failed}; job_setup_line=; exit 99; }}"
    assert lines.splitlines()[9:26] == [
        f'printf \'started 2 %s %s %s\\n\' {now} "$(uname -n)" "$$" >>job.status',
        "job_setup_line=",
        f"trap {shlex.quote(at_exit)} EXIT",
        "trap 'job_setup_line=; trap - TERM; kill -s TERM \"$$\"' TERM",
        "trap 'job_setup_line=; trap - INT; kill -s INT \"$$\"' INT",
        "trap 'job_setup_line=; trap - HUP; kill -s HUP \"$$\"' HUP",
        "job_setup_line=1",
        "command eval '. /etc/profile.d/modules.sh'",
        looked_at,
        "job_setup_line=2",
        "command eval 'module load '\"'\"'cuda/12'\"'\"' # the GPU'",
        looked_at,
        "job_setup_line=",
        "trap - TERM INT HUP",
        "set +eu",
        "cd /s/jobs/j || exit 97",
        (
            "command unset IMGTOOL_WIDTH || { printf 'not-run 2 %s a setup line "
            "made a variable of the settings read-only; see the log\\n' "
            f"{now} >>job.status; exit 99; }}"
        ),
    ]
    assert lines.splitlines()[:10] + lines.splitlines()[25:] == bare.splitlines()
    assert bare == script(
        folder,
        2,
        direct(folder, "/home/ana/venv/bin/imgtool", ["resize"]),
        unset=["IMGTOOL_WIDTH"],
        expected=EXPECTED,
    )


def test_every_text_that_varies_is_quoted():
    folder = Path("/data/my jobs/j'1")
    parts = direct(folder, "/opt/my tools/imgtool", ["resize", "two words"])

    text = script(folder, 1, parts, unset=["A", "B"], expected="it's 1.2")

    assert "cd '/data/my jobs/j'\"'\"'1' || exit 97\n" in text
    assert "if ! said=$('/opt/my tools/imgtool' --version); then\n" in text
    assert "command unset A B || {" in text
    assert "[ \"$said\" != 'it'\"'\"'s 1.2' ]" in text
    assert (
        f"{RESULT}='/data/my jobs/j'\"'\"'1/job.result.json' '/opt/my tools/imgtool' "
        "resize 'two words' --config job.settings.json\n"
    ) in text


class Delivery(BaseModel):
    folder: Path = Path()
    host: Annotated[str, Hint(envvar="DELIVERY_HOST")] = "example.org"


class Export(BaseModel):
    level: Annotated[int, Hint(envvar="EXPORT_LEVEL")] = 1
    format: Annotated[str, Hint(envvar="EXPORT_FORMAT")] = "png"
    again: Annotated[int, Hint(envvar="EXPORT_LEVEL")] = 1
    token: Annotated[SecretStr, Hint(envvar="EXPORT_TOKEN")]
    delivery: Delivery
    plain: int = 1


def test_the_variables_are_those_of_every_hint_at_any_depth_secret_ones_apart():
    assert variables(describe(imgtool.Resize)["settings"]) == (["IMGTOOL_WIDTH"], [])
    assert variables(describe(imgtool.Upload)["settings"]) == ([], ["IMGTOOL_TOKEN"])
    assert variables(describe(Export)["settings"]) == (
        ["DELIVERY_HOST", "EXPORT_FORMAT", "EXPORT_LEVEL"],
        ["EXPORT_TOKEN"],
    )


@pytest.fixture
def job(tmp_path):
    """A job's folder with its script, its run and its settings, ready to run.

    The job has a fresh id.
    """
    folder = tmp_path / "jobs" / fresh_id()
    folder.mkdir(parents=True)

    def make(mode="ok", *, run=1, held="1", unset=("IMGTOOL_WIDTH",), setup=()):
        parts = direct(folder, str(STANDIN), ["resize"], setup)
        text = script(folder, run, parts, unset=list(unset), expected=EXPECTED)
        (folder / "job.sh").write_text(text, encoding="utf-8")
        if held is not None:
            (folder / "job.run").write_text(f"{held}\n", encoding="utf-8")
        settings = json.dumps({"mode": mode}, indent=2)
        (folder / "job.settings.json").write_text(f"{settings}\n", encoding="utf-8")
        return folder

    return make


@pytest.fixture
def runs():
    """Start job scripts as a server does; their process groups end with the test."""
    started = []

    def start(folder, shell="/bin/sh", **environment):
        env = {
            **os.environ,
            "STANDIN_RESULT": RESULT,
            "IMGTOOL_WIDTH": "1600",
            **environment,
        }
        # The shell, at its full path, is called as sh, as /bin/sh is.
        process = subprocess.Popen(  # noqa: S603 - the job's script, as a server runs it
            ["sh", str(folder / "job.sh")],  # noqa: S607 - executable names the shell
            executable=shell,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
            env=env,
        )
        started.append(process)
        return process

    yield start
    for process in started:
        end(process)


def until(condition):
    """Wait until a condition holds, at most DEADLINE seconds."""
    deadline = time.monotonic() + DEADLINE
    while not condition():
        assert time.monotonic() < deadline, "the condition did not come to hold"
        time.sleep(0.01)


def text(folder, name):
    path = folder / name
    return path.read_text(encoding="utf-8") if path.exists() else None


def logged(folder, line):
    return lambda: line in (text(folder, "job.log") or "").splitlines()


def status_lines(folder):
    return (text(folder, "job.status") or "").splitlines()


def test_a_run_that_ends_records_its_start_its_end_and_its_result(job, runs):
    folder = job("ok")

    process = runs(folder)

    assert process.wait(timeout=DEADLINE) == 0
    started, ended = status_lines(folder)
    run = parse(text(folder, "job.status"), 1)
    assert run.started is not None
    assert run.end is not None
    assert started.startswith("started 1 ")
    assert (run.started.host, run.started.pid) == (os.uname().nodename, process.pid)
    assert run.started.scheduler_id is None
    assert ended.startswith("ended 1 ")
    assert run.end == (ended.split()[2], 0)
    assert time.strptime(run.end.at, TIME)
    assert text(folder, "job.log") == "a.png: 800 px wide\n"
    assert json.loads(text(folder, "job.result.json")) == {"images": 1}


def test_a_run_whose_tool_fails_records_its_status(job, runs):
    folder = job("fail")

    assert runs(folder).wait(timeout=DEADLINE) == 1

    assert parse(text(folder, "job.status"), 1).end[1] == 1
    assert text(folder, "job.log") == "RuntimeError: the disk is full\n"
    assert not (folder / "job.result.json").exists()


def test_a_variable_beats_the_settings_file_unless_the_script_unsets_it(job, runs):
    kept = job("ok", unset=())

    assert runs(kept).wait(timeout=DEADLINE) == 0

    assert text(kept, "job.log") == "a.png: 1600 px wide\n"


def test_a_stop_ends_the_tool_and_the_script_records_its_status(job, runs):
    folder = job("sleep")
    process = runs(folder)
    until(logged(folder, "waiting"))

    os.killpg(process.pid, signal.SIGTERM)

    assert process.wait(timeout=DEADLINE) == 143
    assert parse(text(folder, "job.status"), 1).end[1] == 143


def test_a_tool_that_ignores_term_is_ended_by_kill_without_an_end_line(job, runs):
    folder = job("ignore")
    process = runs(folder)
    until(logged(folder, "waiting"))

    os.killpg(process.pid, signal.SIGTERM)
    seen = len(text(folder, "job.log"))
    until(lambda: len(text(folder, "job.log")) > seen)
    still = process.poll()
    os.killpg(process.pid, signal.SIGKILL)

    assert still is None
    assert process.wait(timeout=DEADLINE) == -signal.SIGKILL
    run = parse(text(folder, "job.status"), 1)
    assert run.started is not None
    assert run.end is None


@pytest.mark.parametrize("held", ["2", None])
def test_a_script_whose_run_job_run_does_not_hold_writes_nothing(job, runs, held):
    folder = job("ok", held=held)
    before = sorted(path.name for path in folder.iterdir())

    assert runs(folder).wait(timeout=DEADLINE) == 98

    assert sorted(path.name for path in folder.iterdir()) == before


def test_a_later_run_s_script_runs_where_job_run_holds_its_number(job, runs):
    folder = job("ok", run=2, held="2")

    assert runs(folder).wait(timeout=DEADLINE) == 0

    assert [line.split()[:2] for line in status_lines(folder)] == [
        ["started", "2"],
        ["ended", "2"],
    ]


def test_a_script_beside_job_stop_runs_nothing_of_the_tool(job, runs):
    folder = job("ok")
    (folder / "job.stop").write_text("2026-11-17T14:12:03Z\n", encoding="utf-8")

    assert runs(folder).wait(timeout=DEADLINE) == 99

    [line] = status_lines(folder)
    assert line.startswith("not-run 1 ")
    assert line.endswith(" stopped before it started")
    assert text(folder, "job.log") == ""
    assert not (folder / "job.result.json").exists()


def test_another_version_of_the_tool_is_not_run(job, runs):
    folder = job("ok")

    assert runs(folder, STANDIN_VERSION="1.3").wait(timeout=DEADLINE) == 99

    started, not_run = status_lines(folder)
    assert started.startswith("started 1 ")
    assert parse(text(folder, "job.status"), 1).end[1] == (
        "prepared for imgtool 1.2; here: imgtool 1.3"
    )
    assert not_run.startswith("not-run 1 ")
    assert text(folder, "job.log") == (
        "error: this job was prepared for imgtool 1.2; here the tool says: "
        "imgtool 1.3\n"
    )


def test_a_tool_that_does_not_start_here_is_not_run(job, runs):
    folder = job("ok")

    assert runs(folder, STANDIN_BROKEN="1").wait(timeout=DEADLINE) == 99

    run = parse(text(folder, "job.status"), 1)
    assert run.started is not None
    assert run.end[1] == "the tool did not start here; see the log"
    assert "No module named 'pixels'" in text(folder, "job.log")


@pytest.mark.parametrize("shell", SHELLS)
def test_the_setup_lines_run_in_their_order_in_the_script_s_own_shell(job, runs, shell):
    setup = [
        "echo first",
        "width=1234",
        "IMGTOOL_WIDTH=$width; export IMGTOOL_WIDTH",
        "echo second >&2",
    ]
    folder = job("ok", unset=(), setup=setup)

    assert runs(folder, shell).wait(timeout=DEADLINE) == 0

    assert text(folder, "job.log") == "first\nsecond\na.png: 1234 px wide\n"
    assert parse(text(folder, "job.status"), 1).end[1] == 0


def test_a_setting_s_variable_a_setup_line_exports_is_unset_before_the_tool(job, runs):
    folder = job("ok", setup=["export IMGTOOL_WIDTH=1234"])

    assert runs(folder).wait(timeout=DEADLINE) == 0

    assert text(folder, "job.log") == "a.png: 800 px wide\n"


@pytest.mark.parametrize("shell", SHELLS)
def test_a_setup_line_that_fails_ends_the_run_as_not_run_before_the_tool(
    job, runs, shell
):
    setup = [
        "echo loading",
        "echo 'module: cuda is not known' >&2; false",
        "echo never",
    ]
    folder = job("ok", setup=setup)

    # The tool, broken, would print a traceback had it been asked its version.
    assert runs(folder, shell, STANDIN_BROKEN="1").wait(timeout=DEADLINE) == 99

    started, not_run = status_lines(folder)
    assert started.startswith("started 1 ")
    assert not_run.startswith("not-run 1 ")
    assert parse(text(folder, "job.status"), 1).end[1] == (
        "setup line 2 failed; see the log"
    )
    assert text(folder, "job.log") == "loading\nmodule: cuda is not known\n"
    assert not (folder / "job.result.json").exists()


@pytest.mark.parametrize("shell", SHELLS)
@pytest.mark.parametrize(
    "line",
    ["false &&", "false |", 'echo "hi', "false \\"],
    ids=["and", "pipe", "open quote", "backslash"],
)
def test_an_unfinished_setup_line_fails_by_itself_and_the_tool_is_not_run(
    job, runs, shell, line
):
    folder = job("ok", setup=[line, "echo never"])

    assert runs(folder, shell).wait(timeout=DEADLINE) == 99

    started, not_run = status_lines(folder)
    assert started.startswith("started 1 ")
    assert not_run.startswith("not-run 1 ")
    assert parse(text(folder, "job.status"), 1).end[1] == (
        "setup line 1 failed; see the log"
    )
    assert "never" not in text(folder, "job.log")
    assert "a.png" not in text(folder, "job.log")
    assert not (folder / "job.result.json").exists()


@pytest.mark.parametrize("shell", SHELLS)
def test_a_setup_line_that_replaces_path_leaves_the_script_its_clock(
    job, runs, shell, tmp_path
):
    # The stand-in tool needs sed; date and tail are not on the new PATH.
    only = tmp_path / "only"
    only.mkdir()
    (only / "sed").symlink_to(shutil.which("sed"))
    folder = job("ok", setup=[f"export PATH={only}"])

    assert runs(folder, shell, STANDIN_IMPORT_PRINT="1").wait(timeout=DEADLINE) == 0

    assert text(folder, "job.log") == "a.png: 800 px wide\n"
    assert parse(text(folder, "job.status"), 1).end[1] == 0
    assert json.loads(text(folder, "job.result.json")) == {"images": 1}


@pytest.mark.parametrize("shell", SHELLS)
def test_a_setting_s_variable_made_read_only_by_the_setup_ends_the_run_as_not_run(
    job, runs, shell
):
    # The variable would beat the settings file, and it cannot be unset.
    folder = job("ok", setup=["readonly IMGTOOL_WIDTH=1234"])

    assert runs(folder, shell).wait(timeout=DEADLINE) == 99

    assert parse(text(folder, "job.status"), 1).end[1] == (
        "a setup line made a variable of the settings read-only; see the log"
    )
    assert "px wide" not in text(folder, "job.log")
    assert not (folder / "job.result.json").exists()


@pytest.mark.parametrize("shell", SHELLS)
def test_the_tool_runs_in_the_job_s_folder_whatever_a_setup_line_enters(
    job, runs, shell, tmp_path
):
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    folder = job("ok", setup=[f"cd {elsewhere}", "pwd"])

    assert runs(folder, shell).wait(timeout=DEADLINE) == 0

    assert text(folder, "job.log") == f"{elsewhere}\na.png: 800 px wide\n"
    assert parse(text(folder, "job.status"), 1).end[1] == 0
    assert status_lines(folder)[-1].startswith("ended 1 ")
    assert json.loads(text(folder, "job.result.json")) == {"images": 1}
    assert list(elsewhere.iterdir()) == []


@pytest.mark.parametrize("shell", SHELLS)
def test_a_setup_line_does_what_it_does_typed_into_the_shell(job, runs, shell):
    line = (
        "v='it'\"'\"'s'; printf '%s|%s|%s\\n' \"$v \\\"q\\\"\" 'a\\b' \"\\$HOME\" "
        "# not printed"
    )
    typed = subprocess.run(
        ["sh"],  # noqa: S607 - executable names the shell
        executable=shell,
        input=f"{line}\n",
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    folder = job("ok", setup=[line])

    assert runs(folder, shell).wait(timeout=DEADLINE) == 0

    assert typed == 'it\'s "q"|a\\b|$HOME\n'
    assert text(folder, "job.log") == f"{typed}a.png: 800 px wide\n"


def test_a_line_the_tool_prints_before_its_version_line_is_passed_over(job, runs):
    folder = job("ok")

    assert runs(folder, STANDIN_IMPORT_PRINT="1").wait(timeout=DEADLINE) == 0

    assert parse(text(folder, "job.status"), 1).end[1] == 0


def test_a_log_that_cannot_be_opened_ends_the_script_writing_nothing(job, runs):
    folder = job("ok")
    (folder / "job.log").mkdir()

    status = runs(folder).wait(timeout=DEADLINE)

    assert status in {1, 2}
    assert not (folder / "job.status").exists()
    assert not (folder / "job.result.json").exists()


def test_a_status_file_that_cannot_be_written_leaves_the_tool_running(job, runs):
    folder = job("ok")
    (folder / "job.status").mkdir()

    assert runs(folder).wait(timeout=DEADLINE) == 0

    assert json.loads(text(folder, "job.result.json")) == {"images": 1}
    assert "job.status" in text(folder, "job.log")


@pytest.mark.parametrize("shell", SHELLS)
def test_setup_with_set_e_still_exports_and_records_failing_command_status(
    tmp_path, runs, shell
):
    wrapper = tmp_path / "env-and-exit7"
    wrapper.write_text(
        '#!/bin/sh\nif [ "$1" = "--version" ]; then printf "%s\\n" "imgtool 1.2"; '
        'exit 0; fi\nprintf "FOO=%s\\n" "$FOO"\nexit 7\n',
        encoding="utf-8",
    )
    wrapper.chmod(0o700)
    folder = tmp_path / "jobs" / fresh_id()
    folder.mkdir(parents=True)
    parts = direct(folder, str(wrapper), ["resize"], setup=["set -e", "export FOO=bar"])
    (folder / "job.sh").write_text(
        script(folder, 1, parts, unset=[], expected=EXPECTED), encoding="utf-8"
    )
    (folder / "job.run").write_text("1\n", encoding="utf-8")

    assert runs(folder, shell).wait(timeout=DEADLINE) == 7

    assert text(folder, "job.log") == "FOO=bar\n"
    assert parse(text(folder, "job.status"), 1).end[1] == 7


@pytest.mark.parametrize("shell", SHELLS)
@pytest.mark.parametrize(
    "case",
    [
        (["set -e; false; echo SHOULD_NOT_RUN"], 1, "SHOULD_NOT_RUN"),
        (["set -e", "false; echo SHOULD_NOT_RUN"], 2, "SHOULD_NOT_RUN"),
        (["set -e", "export IMGTOOL_WIDTH=1234", "false"], 3, "a.png"),
        (["exit 3"], 1, "a.png"),
        (["set -u", 'echo "$SETUP_DEFINITELY_UNSET_VAR"'], 2, "a.png"),
        (["set -e", "false \\"], 2, "a.png"),
    ],
    ids=[
        "set -e single line",
        "set -e later line",
        "set -e after export",
        "explicit exit",
        "set -u unset var",
        "set -e trailing backslash",
    ],
)
def test_setup_with_set_e_exit_or_set_u_writes_not_run_status(job, runs, shell, case):
    setup, line_number, absent = case
    folder = job("ok", setup=setup)

    assert runs(folder, shell).wait(timeout=DEADLINE) == 99

    run = parse(text(folder, "job.status"), 1)
    assert run.started is not None
    assert run.end[1] == f"setup line {line_number} failed; see the log"
    assert absent not in (text(folder, "job.log") or "")
    assert not (folder / "job.result.json").exists()


@pytest.mark.parametrize("shell", SHELLS)
def test_a_trap_a_setup_line_sets_for_exit_runs_at_the_script_s_end(job, runs, shell):
    folder = job("ok", setup=["trap 'echo cleaned up' EXIT", "echo second"])

    assert runs(folder, shell).wait(timeout=DEADLINE) == 0

    assert text(folder, "job.log").splitlines() == [
        "second",
        "a.png: 800 px wide",
        "cleaned up",
    ]
    assert parse(text(folder, "job.status"), 1).end[1] == 0


@pytest.mark.parametrize("shell", SHELLS)
@pytest.mark.parametrize(
    ("setup", "number"),
    [
        (["trap 'echo cleaned up' EXIT; false"], 1),
        (["trap 'echo cleaned up' EXIT", "false"], 2),
    ],
    ids=["in the failing line", "in an earlier line"],
)
def test_a_setup_line_that_fails_is_written_also_behind_a_trap_of_its_own(
    job, runs, shell, setup, number
):
    folder = job("ok", setup=setup)

    assert runs(folder, shell).wait(timeout=DEADLINE) == 99

    [started, not_run] = status_lines(folder)
    assert started.startswith("started 1 ")
    assert parse(text(folder, "job.status"), 1).end[1] == (
        f"setup line {number} failed; see the log"
    )
    assert not_run.startswith("not-run 1 ")
    assert text(folder, "job.log") == "cleaned up\n"


@pytest.mark.parametrize("shell", SHELLS)
@pytest.mark.parametrize("name", ["SIGTERM", "SIGHUP"])
def test_a_stop_during_a_setup_line_is_a_stop_and_no_failed_line(
    job, runs, shell, name
):
    # The line's own command says it runs, so the signal meets it running.
    folder = job("ok", setup=["sh -c 'echo waiting; exec sleep 60'"])
    process = runs(folder, shell)
    until(logged(folder, "waiting"))

    os.killpg(process.pid, getattr(signal, name))

    assert process.wait(timeout=DEADLINE) == -getattr(signal, name)
    [started] = status_lines(folder)
    assert started.startswith("started 1 ")


@pytest.mark.parametrize("shell", SHELLS)
@pytest.mark.parametrize(
    "body",
    [
        "set -e\nfalse\necho ENV_CONTINUED\n",
        "exit 4\necho ENV_CONTINUED\n",
    ],
    ids=["sourced set -e", "sourced exit"],
)
def test_sourced_setup_script_aborting_writes_not_run_status(
    job, runs, shell, tmp_path, body
):
    env_script = tmp_path / "env.sh"
    env_script.write_text(body, encoding="utf-8")
    folder = job("ok", setup=[f". {env_script}"])

    assert runs(folder, shell).wait(timeout=DEADLINE) == 99

    run = parse(text(folder, "job.status"), 1)
    assert run.started is not None
    assert run.end[1] == "setup line 1 failed; see the log"
    assert "ENV_CONTINUED" not in (text(folder, "job.log") or "")
    assert not (folder / "job.result.json").exists()


@pytest.mark.parametrize("shell", SHELLS)
def test_failing_setup_after_cd_writes_not_run_in_job_folder_even_with_quotes(
    runs, shell, tmp_path
):
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    folder = tmp_path / "my jobs" / "j'1"
    folder.mkdir(parents=True)
    parts = direct(folder, str(STANDIN), ["resize"], setup=[f"cd {elsewhere}", "false"])
    (folder / "job.sh").write_text(
        script(folder, 1, parts, unset=[], expected=EXPECTED), encoding="utf-8"
    )
    (folder / "job.run").write_text("1\n", encoding="utf-8")
    (folder / "job.settings.json").write_text('{"mode": "ok"}\n', encoding="utf-8")

    assert runs(folder, shell).wait(timeout=DEADLINE) == 99

    run = parse(text(folder, "job.status"), 1)
    assert run.started is not None
    assert run.end[1] == "setup line 2 failed; see the log"
    assert list(elsewhere.iterdir()) == []
    assert not (folder / "job.result.json").exists()


@pytest.mark.parametrize("shell", SHELLS)
def test_failing_version_stdout_is_written_to_job_log(tmp_path, runs, shell):
    wrapper = tmp_path / "broken-stdout-tool"
    wrapper.write_text(
        "#!/bin/sh\nprintf '%s\\n' 'fatal: license missing on stdout'\nexit 1\n",
        encoding="utf-8",
    )
    wrapper.chmod(0o700)
    folder = tmp_path / "jobs" / fresh_id()
    folder.mkdir(parents=True)
    parts = direct(folder, str(wrapper), ["resize"])
    (folder / "job.sh").write_text(
        script(folder, 1, parts, unset=[], expected=EXPECTED), encoding="utf-8"
    )
    (folder / "job.run").write_text("1\n", encoding="utf-8")

    assert runs(folder, shell).wait(timeout=DEADLINE) == 99

    run = parse(text(folder, "job.status"), 1)
    assert run.started is not None
    assert run.end[1] == "the tool did not start here; see the log"
    assert "fatal: license missing on stdout\n" in text(folder, "job.log")
