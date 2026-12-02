"""This machine: a job's script started, followed by its path, signalled, reaped."""

import contextlib
import errno
import json
import os
import signal
import subprocess
import time
from pathlib import Path

import pytest
from conftest import RECORD, alive, descendants, end, fresh_id

from typantic.entry import RESULT
from typantic.server import locations
from typantic.server._subprocess import run_tool
from typantic.server.locations import (
    TIMEOUT,
    Accepted,
    Container,
    Here,
    Kind,
    Refused,
    run_location,
)
from typantic.server.script import direct, script
from typantic.server.states import Elsewhere, Gone, Listed, parse
from typantic.server.store import Local, Record
from typantic.server.tools import Tool

STANDIN = Path(__file__).parent / "bin" / "imgtool-standin"
DEADLINE = 20.0
HOST = os.uname().nodename
LOCAL = Local(kind="local")
TOOL = Tool("imgtool", "imgtool", str(STANDIN), "1.2", None)


def record(job_id=None, **fields):
    """A job's record at this machine; a fresh id where none is given."""
    return Record.model_validate(
        {
            **RECORD,
            "id": fresh_id() if job_id is None else job_id,
            "location": {"name": "here", "kind": "local"},
            "scheduler_id": None,
            "state": None,
            **fields,
        }
    )


def until(condition):
    """Wait until a condition holds, at most DEADLINE seconds."""
    deadline = time.monotonic() + DEADLINE
    while not condition():
        assert time.monotonic() < deadline, "the condition did not come to hold"
        time.sleep(0.01)


@pytest.fixture
def here(tmp_path, monkeypatch):
    """This machine over a store's jobs; every script it started ends with the test."""
    monkeypatch.setenv("STANDIN_RESULT", RESULT)
    made = Here(tmp_path / "jobs")
    made.jobs.mkdir()
    yield made
    for process in made._started:
        end(process)


def prepared(here, mode):
    """A job's folder with its files, as a launch writes them, under a fresh id."""
    job = record()
    folder = here.jobs / job.id
    folder.mkdir()
    parts = here.parts(job, LOCAL, TOOL, [])
    text = script(folder, 1, parts, unset=[], expected="imgtool 1.2")
    (folder / "job.sh").write_text(text, encoding="utf-8")
    (folder / "job.run").write_text("1\n", encoding="utf-8")
    settings = json.dumps({"mode": mode}, indent=2)
    (folder / "job.settings.json").write_text(f"{settings}\n", "utf-8")
    return job, folder


def logged(folder, line):
    log = folder / "job.log"
    return lambda: log.exists() and line in log.read_text(encoding="utf-8").split("\n")


def ended(folder):
    status = folder / "job.status"
    return lambda: status.exists() and parse(status.read_text("utf-8"), 1).end


class Unsignalled(Kind):
    """A kind that starts and observes, and has no way to stop a job."""

    def start(self, folder, record):
        return Accepted(None)

    def observe(self, records):
        return {}


def test_a_kind_is_made_only_with_its_start_observe_and_signal(tmp_path):
    with pytest.raises(TypeError, match="abstract") as bare:
        Kind(tmp_path)
    with pytest.raises(TypeError, match="abstract") as unsignalled:
        Unsignalled(tmp_path)

    assert all(name in str(bare.value) for name in ("start", "observe", "signal"))
    assert "signal" in str(unsignalled.value)
    assert "observe" not in str(unsignalled.value)


def test_this_machine_s_parts_run_the_tool_s_program_itself(here):
    job = record()

    parts = here.parts(job, LOCAL, TOOL, ["/data"])

    assert parts == direct(here.jobs / job.id, str(STANDIN), ["resize"])


def test_this_machine_s_parts_hold_its_setup_lines_in_their_order(here):
    job = record()
    setup = [". /etc/profile.d/modules.sh", "module load cuda"]

    parts = here.parts(job, Local(kind="local", setup=setup), TOOL, [])

    assert parts == direct(here.jobs / job.id, str(STANDIN), ["resize"], setup)
    assert parts.setup == tuple(setup)


def test_a_started_script_is_listed_by_its_path_until_it_ends(here):
    job, folder = prepared(here, "sleep")

    started = here.start(folder, job)
    until(logged(folder, "waiting"))
    [process] = here._started
    listed = here.observe([job])
    taken = here.signal(job, listed["ps"][job.id], "TERM")
    until(ended(folder))
    process.wait(timeout=DEADLINE)
    gone = here.observe([job])
    here.reap()

    assert started == Accepted(None)
    assert listed == {"ps": {job.id: Listed(process.pid, HOST, None)}}
    assert taken is True
    assert parse((folder / "job.status").read_text("utf-8"), 1).end[1] == 143
    assert gone == {"ps": {job.id: Gone(None)}}
    assert here._started == []


@pytest.mark.parametrize(
    ("place", "locale"),
    [
        pytest.param("Données", {"LC_ALL": "C"}, id="a letter ps cannot print"),
        pytest.param("T\tab", {}, id="a control character"),
    ],
)
def test_a_script_is_listed_whatever_ps_prints_of_its_store_s_path(
    tmp_path, monkeypatch, place, locale
):
    monkeypatch.setenv("STANDIN_RESULT", RESULT)

    def runner(argv):
        return run_tool(argv, timeout=TIMEOUT, env={**os.environ, **locale})

    here = Here(tmp_path / place / "jobs", runner=runner)
    here.jobs.mkdir(parents=True)
    job, folder = prepared(here, "sleep")
    here.start(folder, job)
    [process] = here._started
    try:
        until(logged(folder, "waiting"))
        printed = runner(["ps", "-ww", "-o", "args=", "-p", str(process.pid)]).stdout
        listed = here.observe([job])
        contained = Container(here.jobs, runner=runner).observe([job])
        taken = here.signal(job, Listed(process.pid, HOST, None), "TERM")
        until(ended(folder))
    finally:
        end(process)

    assert printed.endswith(f"?{place[-2:]}/jobs/{job.id}/job.sh\n")
    assert str(folder) not in printed
    assert listed == contained == {"ps": {job.id: Listed(process.pid, HOST, None)}}
    assert taken is True
    assert parse((folder / "job.status").read_text("utf-8"), 1).end[1] == 143


def test_a_script_started_through_a_link_is_listed_by_the_store_s_real_path(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("STANDIN_RESULT", RESULT)
    real = tmp_path / "real"
    (real / "jobs").mkdir(parents=True)
    (tmp_path / "link").symlink_to(real)
    linked = Here(tmp_path / "link" / "jobs")
    job, folder = prepared(linked, "sleep")
    linked.start(folder, job)
    [process] = linked._started
    try:
        until(logged(folder, "waiting"))
        listed = Here(real / "jobs").observe([job])
    finally:
        end(process)

    assert listed == {"ps": {job.id: Listed(process.pid, HOST, None)}}


def test_a_script_that_has_not_ended_is_kept_until_it_has(here):
    job, folder = prepared(here, "sleep")
    here.start(folder, job)

    here.reap()

    assert len(here._started) == 1


def test_a_tool_that_ignores_term_ends_with_kill_without_an_end_line(here):
    job, folder = prepared(here, "ignore")
    here.start(folder, job)
    until(logged(folder, "waiting"))
    [process] = here._started
    listed = here.observe([job])["ps"][job.id]

    here.signal(job, listed, "TERM")
    seen = (folder / "job.log").stat().st_size
    until(lambda: (folder / "job.log").stat().st_size > seen)
    alive = process.poll()
    here.signal(job, listed, "KILL")

    assert alive is None
    assert process.wait(timeout=DEADLINE) == -signal.SIGKILL
    assert parse((folder / "job.status").read_text("utf-8"), 1).end is None


def test_a_script_that_leads_no_group_is_ended_with_its_tool(here):
    _, folder = prepared(here, "sleep")
    process = subprocess.Popen(  # noqa: S603 - the job's script, in this test's group
        ["/bin/sh", f"{folder}/job.sh"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        until(logged(folder, "waiting"))
        tool = descendants(process.pid)
    finally:
        end(process)
    try:
        until(lambda: not any(alive(pid) for pid in tool))
    except AssertionError:
        for pid in tool:
            with contextlib.suppress(ProcessLookupError):
                os.kill(pid, signal.SIGKILL)
        raise

    assert len(tool) == 1


def test_the_real_tool_runs_as_a_job_and_writes_its_result(here, tmp_path):
    images = tmp_path / "images"
    images.mkdir()
    (images / "a.png").write_bytes(b"")
    (images / "b.png").write_bytes(b"")
    tool = next(found for found in tools() if found.name == "imgtool")
    job = record()
    folder = here.jobs / job.id
    folder.mkdir()
    text = script(
        folder,
        1,
        here.parts(job, LOCAL, tool, []),
        unset=["IMGTOOL_WIDTH"],
        expected="imgtool 1.2",
    )
    (folder / "job.sh").write_text(text, encoding="utf-8")
    (folder / "job.run").write_text("1\n", encoding="utf-8")
    settings = {"folder": str(images), "width": 1024}
    (folder / "job.settings.json").write_text(json.dumps(settings), "utf-8")

    here.start(folder, job)
    until(ended(folder))

    assert parse((folder / "job.status").read_text("utf-8"), 1).end[1] == 0
    assert json.loads((folder / "job.result.json").read_text("utf-8")) == {"images": 2}
    assert (folder / "resized" / "a.png.txt").read_text("utf-8") == (
        "a.png: 1024 px wide\n"
    )
    assert (folder / "job.log").read_text("utf-8") == (
        "a.png: 1024 px wide\nb.png: 1024 px wide\n"
    )


def tools():
    from typantic.server.tools import Tools  # noqa: PLC0415

    return Tools().read()


def ps(*lines, status=0):
    def runner(argv):
        return subprocess.CompletedProcess(argv, status, "".join(lines), "")

    return runner


def test_a_job_is_listed_where_a_process_s_arguments_are_its_script_s(tmp_path):
    jobs = tmp_path / "jobs"
    here = Here(
        jobs,
        runner=ps(
            "    1 /sbin/init\n",
            f"  311 /bin/sh {jobs}/j1/job.sh\n",
            f"  312 /bin/sh {jobs}/j2/job.sh --more\n",
            f"x313 /bin/sh {jobs}/j2/job.sh\n",
            f"  314 sh {jobs}/j3/job.sh\n",
            f"  315 /bin/sh {jobs}/j1/job.sh\n",
            "\n",
        ),
    )
    for name in ("j1", "j2", "j3", "j4"):
        (jobs / name).mkdir(parents=True)
    (jobs / "j3" / "job.status").write_text(
        f"started 1 2026-11-17T14:07:51Z {HOST} 314\n", encoding="utf-8"
    )
    (jobs / "j4" / "job.status").write_text(
        "started 2 2026-11-17T14:07:51Z node12 315\n"
        "started 1 2026-11-17T14:07:51Z node13 316\n",
        encoding="utf-8",
    )
    jobs_asked = [record(name) for name in ("j1", "j2", "j3", "j4")]

    answer = here.observe(jobs_asked)

    assert answer == {
        "ps": {
            "j1": Listed(311, HOST, None),
            "j2": Gone(None),
            "j3": Gone(None),
            "j4": Elsewhere("node13"),
        }
    }


@pytest.mark.parametrize(
    "runner",
    [
        pytest.param(ps("  311 /bin/sh x\n", status=1), id="another status"),
        pytest.param(
            lambda argv: (_ for _ in ()).throw(OSError(errno.ENOENT, "No such file")),
            id="cannot run",
        ),
        pytest.param(
            lambda argv: (_ for _ in ()).throw(subprocess.TimeoutExpired(argv, 30)),
            id="no answer in time",
        ),
    ],
)
def test_a_ps_that_does_not_answer_is_no_answer(tmp_path, runner):
    assert Here(tmp_path, runner=runner).observe([record()]) == {"ps": None}


def test_a_location_s_command_runs_at_most_thirty_seconds(monkeypatch):
    seen = []

    def run_tool(argv, *, timeout):
        seen.append((argv, timeout))
        return "done"

    monkeypatch.setattr(locations, "run_tool", run_tool)

    assert run_location(["ps"]) == "done"
    assert seen == [(["ps"], TIMEOUT)]
    assert TIMEOUT == 30


def test_a_start_that_cannot_run_the_script_is_refused(here, monkeypatch):
    def popen(*arguments, **keywords):
        raise OSError(errno.EAGAIN, os.strerror(errno.EAGAIN))

    monkeypatch.setattr(subprocess, "Popen", popen)

    started = here.start(here.jobs / "j1", record("j1"))

    assert started == Refused(
        "the job could not be started: Resource temporarily unavailable"
    )
    assert here._started == []


@pytest.fixture
def signals(monkeypatch):
    """The process groups signalled, in place of signalling them."""
    sent = []
    monkeypatch.setattr(os, "killpg", lambda pid, number: sent.append((pid, number)))
    return sent


def test_a_pid_that_leads_its_group_is_signalled_term_or_kill(
    here, monkeypatch, signals
):
    job, folder = prepared(here, "sleep")
    here.start(folder, job)
    [leader] = here._started
    try:
        until(logged(folder, "waiting"))
        term = here.signal(job, Listed(leader.pid, HOST, None), "TERM")
        kill = here.signal(job, Listed(leader.pid, HOST, None), "KILL")
        recorded = list(signals)
    finally:
        monkeypatch.undo()
        end(leader)

    assert (term, kill) == (True, True)
    assert recorded == [(leader.pid, signal.SIGTERM), (leader.pid, signal.SIGKILL)]


def test_a_pid_that_no_longer_leads_its_group_is_not_signalled(here, signals):
    child = subprocess.Popen(["sleep", "60"])  # noqa: S607 - a process in this group
    try:
        taken = here.signal(record(), Listed(child.pid, HOST, None), "TERM")
    finally:
        child.kill()
        child.wait(timeout=DEADLINE)

    assert taken is True
    assert signals == []


def test_a_pid_that_is_gone_or_not_the_person_s_counts_as_sent(
    here, monkeypatch, signals
):
    ended_child = subprocess.Popen(["true"])  # noqa: S607 - a process that ends
    ended_child.wait(timeout=DEADLINE)

    def refused(pid):
        raise PermissionError(errno.EPERM, os.strerror(errno.EPERM))

    gone = here.signal(record(), Listed(ended_child.pid, HOST, None), "TERM")
    unlisted = here.signal(record(), Listed(None, HOST, None), "TERM")
    monkeypatch.setattr(os, "getpgid", refused)
    foreign = here.signal(record(), Listed(1, HOST, None), "KILL")

    assert (gone, unlisted, foreign) == (True, True, True)
    assert signals == []


def test_this_machine_has_no_word(here):
    assert here.word(record()) is None


def test_a_reused_pid_running_another_program_is_not_signalled(here, signals):
    other = subprocess.Popen(
        ["sleep", "60"],  # noqa: S607 - an unrelated session leader
        start_new_session=True,
    )
    try:
        taken = here.signal(record(), Listed(other.pid, HOST, None), "KILL")
    finally:
        other.kill()
        other.wait(timeout=DEADLINE)

    assert taken is True
    assert signals == []


def test_here_signal_handles_missing_proc_entry_and_ps_fallback(
    tmp_path, monkeypatch, signals
):
    other = subprocess.Popen(
        ["sleep", "60"],  # noqa: S607 - an unrelated session leader
        start_new_session=True,
    )
    job = record("20261117-140509-3fa2")
    listed = Listed(other.pid, HOST, None)
    try:
        monkeypatch.setattr(locations, "_PROC", tmp_path / "empty_proc")
        assert Here(tmp_path).signal(job, listed, "TERM") is True
        assert signals == []

        monkeypatch.setattr(locations, "_PROC", None)
        matching = Here(tmp_path, runner=ps(f"/bin/sh {tmp_path}/{job.id}/job.sh\n"))
        assert matching.signal(job, listed, "TERM") is True
        assert signals == [(other.pid, signal.SIGTERM)]
        signals.clear()

        mismatch = Here(tmp_path, runner=ps("sleep 60\n"))
        assert mismatch.signal(job, listed, "TERM") is True
        assert signals == []

        exited = Here(tmp_path, runner=ps("", status=1))
        assert exited.signal(job, listed, "TERM") is True
        assert signals == []

        def broken(_argv):
            raise OSError(errno.ENOENT, "No such file")

        assert Here(tmp_path, runner=broken).signal(job, listed, "TERM") is False
        assert signals == []
    finally:
        other.kill()
        other.wait(timeout=DEADLINE)


def test_scripts_handles_multiple_spaces_and_tabs_between_pid_and_args():
    parsed = locations._scripts(
        [
            "  311   /bin/sh /store/jobs/j1/job.sh\n",
            "  312\t/bin/sh /store/jobs/j2/job.sh\n",
            "  313 \t /bin/sh /store/my store/jobs/j3/job.sh  \n",
            "  314\n",
        ]
    )

    assert parsed == {"j1": 311, "j2": 312, "j3": 313}
