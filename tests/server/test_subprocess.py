"""A short-lived program run to its end: no terminal, lenient decoding, one group."""

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from typantic.server import _subprocess


def python(code):
    return [sys.executable, "-c", code]


def test_output_that_is_not_utf8_is_decoded_with_replacement():
    result = _subprocess.run_tool(
        python("import sys; sys.stdout.buffer.write(b'caf\\xe9')"),
        timeout=30,
    )

    assert result.returncode == 0
    assert result.stdout == "caf\N{REPLACEMENT CHARACTER}"


def test_the_exit_status_and_standard_error_are_passed_through():
    result = _subprocess.run_tool(
        python("import sys; sys.stderr.write('broke'); raise SystemExit(4)"),
        timeout=30,
    )

    assert (result.returncode, result.stderr) == (4, "broke")


def test_standard_input_is_empty_without_input():
    result = _subprocess.run_tool(
        python("import sys; print(repr(sys.stdin.read()))"), timeout=30
    )

    assert result.stdout == "''\n"


def test_standard_input_holds_the_input_given():
    result = _subprocess.run_tool(
        python("import sys; print(sys.stdin.read()[::-1])"),
        timeout=30,
        input="gnicéts",
    )

    assert result.stdout == "stécing\n"


def test_the_environment_and_the_folder_are_the_ones_given(tmp_path):
    code = "import os; print(os.getcwd(), os.environ['ONLY'], 'PATH' in os.environ)"
    result = _subprocess.run_tool(
        python(code), timeout=30, env={"ONLY": "this"}, cwd=tmp_path
    )

    assert result.stdout == f"{tmp_path} this False\n"


def test_a_timeout_kills_the_whole_process_group(monkeypatch):
    killed = []
    real_killpg = _subprocess.os.killpg

    def spy(pid, sig):
        killed.append(sig)
        real_killpg(pid, sig)

    monkeypatch.setattr(_subprocess.os, "killpg", spy)
    with pytest.raises(subprocess.TimeoutExpired):
        _subprocess.run_tool(python("import time; time.sleep(30)"), timeout=0.2)

    assert killed == [signal.SIGKILL]


def test_a_missing_program_raises_oserror(tmp_path):
    with pytest.raises(FileNotFoundError):
        _subprocess.run_tool([str(tmp_path / "missing")], timeout=30)


@pytest.mark.parametrize(
    "interruption",
    [KeyboardInterrupt(), SystemExit(1)],
    ids=["KeyboardInterrupt", "SystemExit"],
)
def test_any_base_exception_kills_process_group_reaps_and_closes_pipes(
    tmp_path, monkeypatch, interruption
):
    child_pid_file = tmp_path / "grandchild.pid"
    code = (
        "import pathlib, subprocess, sys, time; "
        "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)']); "
        f"pathlib.Path({str(child_pid_file)!r}).write_text(str(p.pid), 'utf-8'); "
        "time.sleep(30)"
    )
    real_communicate = subprocess.Popen.communicate
    seen_pid = []

    def interrupted(self, *args, **kwargs):
        seen_pid.append(self.pid)
        deadline = time.monotonic() + 10.0
        while not child_pid_file.exists() or not child_pid_file.read_text("utf-8"):
            assert time.monotonic() < deadline
            time.sleep(0.01)
        raise interruption

    fd_dir = Path("/proc/self/fd")
    before_fds = len(list(fd_dir.iterdir())) if fd_dir.is_dir() else None
    monkeypatch.setattr(subprocess.Popen, "communicate", interrupted)
    start = time.monotonic()
    with pytest.raises(type(interruption)):
        _subprocess.run_tool(python(code), timeout=30, input="hello")
    elapsed = time.monotonic() - start
    monkeypatch.setattr(subprocess.Popen, "communicate", real_communicate)

    assert elapsed < 5.0
    grandchild = int(child_pid_file.read_text("utf-8"))
    deadline = time.monotonic() + 5.0
    for pid in (seen_pid[0], grandchild):
        while True:
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                break
            assert time.monotonic() < deadline, f"pid {pid} still alive"
            time.sleep(0.01)
    if before_fds is not None:
        assert len(list(fd_dir.iterdir())) == before_fds


def test_unencodable_input_raises_without_spawning_or_hanging(monkeypatch):
    spawned = []
    real_popen = subprocess.Popen

    def spy(*args, **kwargs):
        spawned.append(args)
        return real_popen(*args, **kwargs)

    monkeypatch.setattr(subprocess, "Popen", spy)
    with pytest.raises(UnicodeEncodeError):
        _subprocess.run_tool(
            python("import time; time.sleep(30)"), timeout=0.5, input="\ud800"
        )
    assert spawned == []
