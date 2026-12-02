"""job.status's grammar, and the table that derives a job's state."""

import os
import threading
import time
from datetime import UTC, datetime

import pytest
from conftest import RECORD

from typantic.server.states import (
    STARTING,
    Elsewhere,
    Ended,
    Facts,
    Gone,
    Listed,
    NotRun,
    Run,
    Shown,
    Silent,
    Started,
    clock,
    derive,
    moment,
    parse,
    read,
)
from typantic.server.store import Record

S = "started 1 2026-11-17T14:07:51Z node12 30211"
NOW = datetime(2026, 11, 17, 14, 30, tzinfo=UTC)


@pytest.fixture(autouse=True)
def zone(monkeypatch):
    """Messages show times in Berlin, an hour ahead of UTC in November."""
    monkeypatch.setenv("TZ", "Europe/Berlin")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def test_the_lines_of_a_run_are_its_start_its_end_and_every_one_that_parses():
    text = (
        "started 1 2026-11-17T14:07:51Z node12 30211 98765\n"
        "ended 1 2026-11-17T14:21:38Z 0\n"
    )

    assert parse(text, 1) == Run(
        Started("2026-11-17T14:07:51Z", "node12", 30211, "98765"),
        Ended("2026-11-17T14:21:38Z", 0),
        text.splitlines(),
    )


def test_a_run_s_first_start_and_first_end_count_and_other_runs_are_skipped():
    lines = [
        "started 2 2026-11-17T14:00:00Z old 1",
        "ended 2 2026-11-17T14:01:00Z 1",
        "started 3 2026-11-17T14:07:51Z node12 30211   ",
        "started 3 2026-11-17T14:08:00Z node13 30212",
        "not-run 3 2026-11-17T14:09:00Z stopped before it started",
        "ended 3 2026-11-17T14:10:00Z 0",
        "",
    ]

    run = parse("\n".join(lines), 3)

    assert run.started == ("2026-11-17T14:07:51Z", "node12", 30211, None)
    assert run.end == NotRun("2026-11-17T14:09:00Z", "stopped before it started")
    assert run.lines == [
        "started 3 2026-11-17T14:07:51Z node12 30211",
        "started 3 2026-11-17T14:08:00Z node13 30212",
        "not-run 3 2026-11-17T14:09:00Z stopped before it started",
        "ended 3 2026-11-17T14:10:00Z 0",
    ]


def test_a_not_run_line_can_stand_without_a_start():
    run = parse("not-run 1 2026-11-17T14:09:00Z stopped before it started\n", 1)

    assert (run.started, run.end) == (
        None,
        NotRun("2026-11-17T14:09:00Z", "stopped before it started"),
    )


@pytest.mark.parametrize(
    "line",
    [
        "started 0 2026-11-17T14:07:51Z node12 30211",
        "started 01 2026-11-17T14:07:51Z node12 30211",
        "started 1 2026-11-17 14:07:51 node12 30211",
        "started 1 2026-13-17T14:07:51Z node12 30211",
        "started 1 2026-11-17T14:07:51Z node12",
        "started 1 2026-11-17T14:07:51Z node12 pid",
        "started 1 2026-11-17T14:07:51Z node12 30211 98765 more",
        "ended 1 2026-11-17T14:21:38Z 256",
        "ended 1 2026-11-17T14:21:38Z -1",
        "ended 1 2026-11-17T14:21:38Z",
        "not-run 1 2026-11-17T14:21:38Z",
        "Started 1 2026-11-17T14:07:51Z node12 30211",
        " ended 1 2026-11-17T14:21:38Z 0",
        "the tool printed this",
    ],
)
def test_a_line_that_matches_none_of_the_three_is_skipped(line):
    assert parse(f"{line}\n", 1) == Run(None, None, [])


@pytest.mark.parametrize(
    "line",
    [
        f"started 1 2026-11-17T14:07:51Z node12 {'9' * 5000}",
        f"started {'9' * 5000} 2026-11-17T14:07:51Z node12 30211",
        f"ended {'9' * 5000} 2026-11-17T14:21:38Z 0",
        f"not-run {'9' * 5000} 2026-11-17T14:21:38Z reason",
    ],
    ids=["huge pid", "huge started run", "huge ended run", "huge not-run run"],
)
def test_lines_with_oversized_pid_or_run_digits_are_skipped(line):
    assert parse(f"{line}\n", 1) == Run(None, None, [])


@pytest.mark.parametrize("status", [0, 9, 10, 99, 100, 199, 200, 249, 250, 255])
def test_an_exit_status_is_a_whole_number_from_0_to_255(status):
    assert parse(f"ended 1 2026-11-17T14:21:38Z {status}", 1).end == (
        "2026-11-17T14:21:38Z",
        status,
    )


def test_a_folder_s_status_is_read_and_one_that_cannot_be_is_none(tmp_path):
    ended = "ended 1 2026-11-17T14:21:38Z 0\xff"
    (tmp_path / "job.status").write_bytes(f"{S}\n{ended}\n".encode("latin-1"))
    missing = tmp_path / "missing"
    folder = tmp_path / "folder"
    (folder / "job.status").mkdir(parents=True)

    assert read(tmp_path, 1).started is not None
    assert read(tmp_path, 1).end is None
    assert read(missing, 1) == Run(None, None, [])
    assert read(folder, 1) == Run(None, None, [])


def test_a_link_or_a_pipe_at_job_status_reads_as_none_and_holds_no_reader(tmp_path):
    plain = tmp_path / "plain"
    plain.mkdir()
    (plain / "job.status").write_text(f"{S}\n", encoding="utf-8")
    linked = tmp_path / "linked"
    linked.mkdir()
    (linked / "job.status").symlink_to(plain / "job.status")
    piped = tmp_path / "piped"
    piped.mkdir()
    os.mkfifo(piped / "job.status")
    found = []
    reader = threading.Thread(target=lambda: found.append(read(piped, 1)), daemon=True)

    reader.start()
    reader.join(2.0)

    assert not reader.is_alive()
    assert found == [Run(None, None, [])]
    assert read(linked, 1) == Run(None, None, [])
    assert read(plain, 1).started is not None


def test_times_are_read_in_utc_and_shown_in_the_local_zone():
    at = moment("2026-11-17T14:07:51Z")

    assert at == datetime(2026, 11, 17, 14, 7, 51, tzinfo=UTC)
    assert clock(at) == "15:07"


def record(kind="local", **fields):
    location = {
        "local": {"name": "here", "kind": "local"},
        "ssh": {"name": "far", "kind": "ssh", "host": "gpu1"},
        "container": {
            "name": "boxed",
            "kind": "container",
            "engine": "docker",
            "image": "example/imgtool:1.2",
        },
        "slurm": RECORD["location"],
        "pbs": {"name": "batch", "kind": "pbs", "partition": "workq"},
    }[kind]
    scheduler_id = {"slurm": "98765", "pbs": "1234.pbs01"}.get(kind)
    return Record.model_validate(
        {
            **RECORD,
            "location": location,
            "scheduler_id": scheduler_id,
            "state": None,
            **fields,
        }
    )


START = Started("2026-11-17T14:07:51Z", "node12", 30211, None)
DONE = Ended("2026-11-17T14:21:38Z", 0)
FAILED = Ended("2026-11-17T14:21:38Z", 1)
TERMED = Ended("2026-11-17T14:21:38Z", 143)
BEFORE = NotRun("2026-11-17T14:21:38Z", "stopped before it started")
OTHER = NotRun("2026-11-17T14:21:38Z", "prepared for imgtool 1.2; here: imgtool 1.3")
LISTED = Listed(30211, "node12", None)
GONE = Gone(None)
SILENT = Silent(datetime(2026, 11, 17, 14, 12, tzinfo=UTC))
RUNNING = Shown("running", "on node12 since 15:07")
SERVICE = ["service"]


def facts(
    *,
    kind="local",
    started=None,
    end=None,
    stop=False,
    presence=GONE,
    waited=False,
    word=None,
    unstarted=False,
    last=STARTING,
    **fields,
):
    return Facts(
        record=record(kind, **fields),
        run=Run(started, end, []),
        stop=stop,
        presence=presence,
        waited=waited,
        word=word,
        unstarted=unstarted,
        last=last,
    )


ROWS = [
    pytest.param(
        facts(state={"name": "done", "message": "exit status 0", "at": "x"}),
        (1, "done", "exit status 0"),
        id="1 a final state",
    ),
    pytest.param(
        facts(state={"name": "stopped", "message": "m", "at": "x"}, presence=LISTED),
        (1, "stopped", "m"),
        id="1 whatever the location says",
    ),
    pytest.param(
        facts(end=BEFORE, stop=True),
        (2, "stopped", "stopped before it started"),
        id="2 stopped before it started",
    ),
    pytest.param(
        facts(kind="slurm", end=BEFORE, word="CANCELLED"),
        (2, "stopped", "stopped before it started; Slurm: CANCELLED"),
        id="2 with Slurm's word",
    ),
    pytest.param(
        facts(started=START, end=DONE, stop=True, marks=SERVICE),
        (3, "stopped", "stopped on request; exit status 0"),
        id="3 a service stopped that exits 0",
    ),
    pytest.param(
        facts(started=START, end=DONE),
        (4, "done", "exit status 0"),
        id="4 done",
    ),
    pytest.param(
        facts(started=START, end=DONE, stop=True),
        (4, "done", "exit status 0"),
        id="4 done although stopped",
    ),
    pytest.param(
        facts(kind="slurm", started=START, end=DONE, word="COMPLETED"),
        (4, "done", "exit status 0; Slurm: COMPLETED"),
        id="4 with Slurm's word",
    ),
    pytest.param(
        facts(
            kind="pbs", started=START, end=DONE, presence=SILENT, word="Exit_status 0"
        ),
        (4, "done", "exit status 0; PBS: Exit_status 0"),
        id="4 with PBS's word while it does not answer",
    ),
    pytest.param(
        facts(kind="slurm", started=START, end=DONE, word="TIMEOUT"),
        (4, "done", "exit status 0; Slurm: TIMEOUT"),
        id="4 not a service at its time limit",
    ),
    pytest.param(
        facts(started=START, end=TERMED, stop=True, presence=Elsewhere("node13")),
        (5, "stopped", "stopped on request; exit status 143"),
        id="5 stopped on request",
    ),
    pytest.param(
        facts(
            kind="slurm",
            started=START,
            end=TERMED,
            stop=True,
            marks=SERVICE,
            word="TIMEOUT",
        ),
        (5, "stopped", "stopped on request; exit status 143; Slurm: TIMEOUT"),
        id="5 a service stopped on request that its time limit also ended",
    ),
    pytest.param(
        facts(end=OTHER, stop=True),
        (
            6,
            "stopped",
            "stopped on request; not run: prepared for imgtool 1.2; here: imgtool 1.3",
        ),
        id="6 stopped and not run",
    ),
    pytest.param(
        facts(kind="slurm", started=START, end=DONE, marks=SERVICE, word="TIMEOUT"),
        (7, "stopped", "exit status 0; Slurm: TIMEOUT"),
        id="7 a service at its time limit, status 0",
    ),
    pytest.param(
        facts(kind="slurm", started=START, end=TERMED, marks=SERVICE, word="TIMEOUT"),
        (7, "stopped", "exit status 143; Slurm: TIMEOUT"),
        id="7 a service at its time limit",
    ),
    pytest.param(
        facts(started=START, end=FAILED),
        (8, "failed", "exit status 1"),
        id="8 failed",
    ),
    pytest.param(
        facts(started=START, end=FAILED, presence=LISTED),
        (8, "failed", "exit status 1"),
        id="8 its end line while this machine still lists it",
    ),
    pytest.param(
        facts(kind="ssh", started=START, end=FAILED, presence=LISTED),
        (8, "failed", "exit status 1"),
        id="8 its end line while its host still lists it",
    ),
    pytest.param(
        facts(kind="slurm", started=START, end=TERMED, word="TIMEOUT"),
        (8, "failed", "exit status 143; Slurm: TIMEOUT"),
        id="8 not a service at its time limit",
    ),
    pytest.param(
        facts(kind="pbs", started=START, end=TERMED, marks=SERVICE, word="X"),
        (8, "failed", "exit status 143; PBS: X"),
        id="8 a service at PBS",
    ),
    pytest.param(
        facts(end=OTHER),
        (9, "failed", "not run: prepared for imgtool 1.2; here: imgtool 1.3"),
        id="9 not run",
    ),
    pytest.param(
        facts(unstarted=True),
        (10, "failed", "not started; the server stopped during the launch"),
        id="10 left mid-launch",
    ),
    pytest.param(
        facts(kind="slurm", scheduler_id=None, unstarted=True, presence=SILENT),
        (10, "failed", "not started; the server stopped during the launch"),
        id="10 at Slurm without an id",
    ),
    pytest.param(
        facts(kind="pbs", scheduler_id=None, unstarted=True, presence=LISTED),
        (10, "failed", "not started; the server stopped during the launch"),
        id="10 at PBS without an id",
    ),
    pytest.param(
        facts(started=START, stop=True, waited=True),
        (11, "stopped", "stopped on request; ended without a status"),
        id="11 stopped, without an end line",
    ),
    pytest.param(
        facts(started=START, stop=True),
        (11, "stopped", "stopped on request; ended without a status"),
        id="11 stopped, gone less than the wait",
    ),
    pytest.param(
        facts(kind="slurm", started=START, stop=True, word="CANCELLED"),
        (11, "stopped", "stopped on request; ended without a status; Slurm: CANCELLED"),
        id="11 with Slurm's word",
    ),
    pytest.param(
        facts(stop=True, waited=True),
        (12, "stopped", "stopped before it started"),
        id="12 stopped before the start line",
    ),
    pytest.param(
        facts(kind="slurm", stop=True, word="CANCELLED"),
        (12, "stopped", "stopped before it started; Slurm: CANCELLED"),
        id="12 stopped in the queue, gone less than the wait",
    ),
    pytest.param(
        facts(kind="slurm", marks=SERVICE, waited=True, word="TIMEOUT"),
        (13, "stopped", "ended without a status; Slurm: TIMEOUT"),
        id="13 a service at its time limit, without an end line",
    ),
    pytest.param(
        facts(started=START, waited=True, unstarted=True),
        (14, "failed", "ended without a status"),
        id="14 ended without a status",
    ),
    pytest.param(
        facts(kind="slurm", started=START, waited=True, word="NODE_FAIL"),
        (14, "failed", "ended without a status; Slurm: NODE_FAIL"),
        id="14 with Slurm's word",
    ),
    pytest.param(
        facts(kind="slurm", started=START, waited=True, word="TIMEOUT"),
        (14, "failed", "ended without a status; Slurm: TIMEOUT"),
        id="14 not a service at its time limit",
    ),
    pytest.param(
        facts(waited=True),
        (
            15,
            "failed",
            (
                "ended without a status line; its folder may be missing or not "
                "writable where it ran"
            ),
        ),
        id="15 ended without a status line",
    ),
    pytest.param(
        facts(kind="slurm", unstarted=True, waited=True),
        (
            15,
            "failed",
            (
                "ended without a status line; its folder may be missing or not "
                "writable where it ran"
            ),
        ),
        id="15 read at the start, with its scheduler's id",
    ),
    pytest.param(
        facts(kind="pbs", waited=True, word="Exit_status 1"),
        (
            15,
            "failed",
            (
                "ended without a status line; its folder may be missing or not "
                "writable where it ran; PBS: Exit_status 1"
            ),
        ),
        id="15 with PBS's word",
    ),
    pytest.param(
        facts(started=START, presence=LISTED, unstarted=True),
        (16, "running", "on node12 since 15:07"),
        id="16 running",
    ),
    pytest.param(
        facts(
            kind="slurm",
            started=START,
            end=DONE,
            presence=Listed(None, None, "COMPLETING"),
        ),
        (16, "running", "on node12 since 15:07"),
        id="16 its end line while Slurm still lists it",
    ),
    pytest.param(
        facts(kind="pbs", started=START, end=DONE, presence=Listed(None, None, "E")),
        (16, "running", "on node12 since 15:07"),
        id="16 its end line while PBS still lists it",
    ),
    pytest.param(
        facts(presence=LISTED, unstarted=True),
        (17, "queued", "starting"),
        id="17 starting",
    ),
    pytest.param(
        facts(kind="container", presence=LISTED, stop=True),
        (17, "queued", "starting"),
        id="17 in a container",
    ),
    pytest.param(
        facts(kind="slurm", presence=Listed(None, None, "PENDING")),
        (18, "queued", "Slurm job 98765: PENDING"),
        id="18 in Slurm's queue",
    ),
    pytest.param(
        facts(kind="pbs", presence=Listed(None, None, "Q")),
        (19, "queued", "PBS job 1234.pbs01: Q"),
        id="19 in PBS's queue",
    ),
    pytest.param(
        facts(presence=SILENT),
        (20, "queued", "starting; ps has not answered since 15:12"),
        id="20 ps silent before any answer",
    ),
    pytest.param(
        facts(presence=SILENT, unstarted=True),
        (20, "queued", "starting; ps has not answered since 15:12"),
        id="20 ps silent at the first question since the server's start",
    ),
    pytest.param(
        facts(kind="ssh", presence=SILENT, unstarted=True),
        (20, "queued", "starting; gpu1 has not answered since 15:12"),
        id="20 a host silent at the first question since the server's start",
    ),
    pytest.param(
        facts(started=START, presence=SILENT, unstarted=True),
        (20, "running", "on node12 since 15:07; ps has not answered since 15:12"),
        id="20 ps silent before any answer, with its start line",
    ),
    pytest.param(
        facts(
            kind="slurm",
            started=START,
            presence=SILENT,
            last=Shown("queued", "Slurm job 98765: PENDING"),
        ),
        (20, "running", "on node12 since 15:07; Slurm has not answered since 15:12"),
        id="20 Slurm silent since it was queued, with its start line",
    ),
    pytest.param(
        facts(kind="ssh", started=START, presence=SILENT, last=RUNNING),
        (20, "running", "on node12 since 15:07; gpu1 has not answered since 15:12"),
        id="20 a host silent",
    ),
    pytest.param(
        facts(kind="slurm", presence=SILENT, last=Shown("queued", "Slurm job 1: X")),
        (20, "queued", "Slurm job 1: X; Slurm has not answered since 15:12"),
        id="20 Slurm silent",
    ),
    pytest.param(
        facts(kind="pbs", presence=SILENT, unstarted=True, waited=True),
        (20, "queued", "starting; PBS has not answered since 15:12"),
        id="20 PBS silent",
    ),
    pytest.param(
        facts(kind="container", presence=SILENT),
        (20, "queued", "starting; ps has not answered since 15:12"),
        id="20 ps silent for a container",
    ),
    pytest.param(
        facts(started=START, stop=True, presence=SILENT),
        (20, "running", "on node12 since 15:07; ps has not answered since 15:12"),
        id="20 stopped while ps is silent",
    ),
    pytest.param(
        facts(kind="ssh", started=START, presence=Elsewhere("twin-b")),
        (21, "running", "on node12 since 15:07"),
        id="21 elsewhere",
    ),
    pytest.param(
        facts(kind="ssh", started=START, stop=True, presence=Elsewhere("twin-b")),
        (21, "running", "on node12 since 15:07"),
        id="21 stopped while elsewhere",
    ),
    pytest.param(
        facts(started=START, presence=GONE, last=RUNNING),
        (22, "running", "on node12 since 15:07"),
        id="22 gone less than the wait",
    ),
    pytest.param(
        facts(presence=GONE),
        (22, "queued", "starting"),
        id="22 gone less than the wait, before any answer listed it",
    ),
    pytest.param(
        facts(started=START, presence=GONE, unstarted=True),
        (22, "running", "on node12 since 15:07"),
        id="22 gone less than the wait, its start line before any answer listed it",
    ),
    pytest.param(
        facts(
            kind="slurm",
            started=START,
            presence=GONE,
            last=Shown("queued", "Slurm job 98765: PENDING"),
        ),
        (22, "running", "on node12 since 15:07"),
        id="22 gone less than the wait, its start line after it was queued",
    ),
    pytest.param(
        facts(kind="ssh", presence=Elsewhere("twin-b")),
        (22, "queued", "starting"),
        id="22 elsewhere before its start line",
    ),
]


@pytest.mark.parametrize(("given", "derived"), ROWS)
def test_the_first_row_of_the_table_that_matches_gives_the_state(given, derived):
    assert derive(given) == derived
