"""The AI programs: ``ai.json``, its one lock, and ``ai add``, ``list``, ``remove``."""

import base64
import contextlib
import errno
import getpass
import hashlib
import hmac
import json
import os
import pwd
import re
import select
import shlex
import stat
import subprocess
import sys
import threading
import time
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from conftest import (
    CLOSED,
    LEFT,
    NAMELESS,
    OPENED,
    REPLACEABLE,
    closed,
    gone,
    nameless,
    replaceable,
    taken_away,
)
from pydantic import ValidationError

from typantic import _names
from typantic.app import registry
from typantic.console import invoke
from typantic.server import AiAdd, AiList, AiRemove, app, private
from typantic.server import ai as ai_module
from typantic.server.ai import (
    Program,
    Unreadable,
    add,
    add_command,
    added_line,
    console_script,
    given_lines,
    key,
    known,
    limit,
    list_command,
    listing,
    not_ended,
    problem,
    read_programs,
    remove,
    remove_command,
    removed_line,
)
from typantic.server.store import Store, joined
from typantic.server.tools import Refusal

TODAY = date(2026, 11, 22)
TAG = "3f9c2a7d1e5b8046"
NOW = datetime(2026, 11, 22, 8, 30, tzinfo=UTC)
"""09:30 in Berlin, an hour ahead of UTC in November."""


@pytest.fixture(autouse=True)
def zone(monkeypatch):
    """The machine's own time zone is Berlin's."""
    monkeypatch.setenv("TZ", "Europe/Berlin")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


EXECUTABLE = sys.executable
"""The interpreter running the tests, beside which the console script lies."""

HOST = "login1.cluster.example"
SSH = "ssh -T -o BatchMode=yes -o ConnectTimeout=10 -o ServerAliveInterval=30"
CLAUDE = f"claude mcp add --scope user {_names.SCRIPT} --"
VENV = "/home/ana/venv/bin"


@pytest.fixture(autouse=True)
def machine(monkeypatch):
    """This machine as the lines name it: ana on login1, the package in a venv.

    The interpreter is ``/home/ana/venv/bin/python3``, and the process was
    started by a program of another name than the console script's.
    """
    monkeypatch.setattr(private, "host_name", lambda: HOST)
    monkeypatch.setattr(getpass, "getuser", lambda: "ana")
    monkeypatch.setattr(sys, "executable", f"{VENV}/python3")
    monkeypatch.setattr(sys, "argv", ["/usr/bin/pytest-of-another-name"])


ABLE_PRINTED = (
    "An AI program lists the commands and the projects and checks settings; it\n"
    "launches jobs, sees what a run location has free and may ask a scheduler for\n"
    "other resources for one job; it sees every job with its settings, log and\n"
    "files, renames any job and stops only its own, and a job it runs again becomes\n"
    "its own; it lists and reads the files this account reads and makes folders, but\n"
    "not in the usual folders of keys, the system's own folders or the server's own\n"
    "files; and the jobs it launches read and write as this account does.\n"
    "It deletes no job and no project and changes no project, no run location's\n"
    "command lines and no AI program; and only in a project that allows it does it\n"
    "run a command marked destructive, run a job again or replace what a launch\n"
    "would write over.\n"
)
"""What ``ai add`` prints after its sentence: what an AI program does and may not."""


def block(name, more="", user="ana"):
    """What ``ai add`` prints after its sentence, the console script in the venv."""
    line = f"{VENV}/{_names.SCRIPT} mcp {name}{more}"
    return (
        f"{ABLE_PRINTED}"
        "\n"
        f"Give {name} this line as its MCP server.\n"
        "  On this machine:\n"
        f"    {line}\n"
        "  From another machine:\n"
        f"    {SSH} {user}@{HOST} {line}\n"
        "In Claude Code, for example, one command gives it the line.\n"
        "  On this machine:\n"
        f"    {CLAUDE} {line}\n"
        "  From another machine:\n"
        f"    {CLAUDE} {SSH} {user}@{HOST} {line}\n"
        f"Or give {name} its own address: the page's Tools shows it while the "
        "server runs.\n"
    )


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "home" / "ana" / ".store")


def added(store, name, per_minute=6, at_once=4, today=TODAY, *, tag=TAG):
    return add(
        store, name, per_minute=per_minute, at_once=at_once, today=today, tag=tag
    )


def refusal(call, *arguments, **keywords):
    with pytest.raises(Refusal) as refused:
        call(*arguments, **keywords)
    return refused.value.status, refused.value.message


def written(store, text):
    store.root.mkdir(parents=True, exist_ok=True)
    (store.root / "ai.json").write_text(text, encoding="utf-8")


def record(store, job_id, *, by, launched, state=None, run=1):
    """A job's folder whose record names who launched it, and when."""
    folder = store.jobs / job_id
    folder.mkdir(parents=True)
    held = {
        "format": 1,
        "id": job_id,
        "run": run,
        "key": f"key-{job_id}",
        "by": by,
        "name": None,
        "project": "default",
        "app": "imgtool",
        "words": ["wait"],
        "version": "1.2",
        "marks": ["service"],
        "location": {"name": "here", "kind": "local"},
        "outputs": {},
        "launched": launched,
        "scheduler_id": None,
        "state": state,
    }
    (folder / "job.json").write_text(json.dumps(held), encoding="utf-8")
    return folder


ENDED = {"name": "done", "message": "exit status 0", "at": "2026-11-22T08:00:00Z"}


def test_an_add_makes_the_store_and_writes_the_program_whole_for_the_owner_alone(
    store,
):
    entry = added(store, "helper")

    assert entry == Program(per_minute=6, at_once=4, added=TODAY, tag=TAG)
    assert (store.root / "ai.json").read_text(encoding="utf-8") == (
        "{\n"
        '  "format": 1,\n'
        '  "programs": {\n'
        '    "helper": {\n'
        '      "per_minute": 6,\n'
        '      "at_once": 4,\n'
        '      "added": "2026-11-22",\n'
        '      "tag": "3f9c2a7d1e5b8046"\n'
        "    }\n"
        "  }\n"
        "}\n"
    )
    for folder in (store.root, store.root.parent, store.root.parent.parent):
        assert stat.S_IMODE(folder.stat().st_mode) == 0o700
    for name in ("ai.json", "ai.lock"):
        assert stat.S_IMODE((store.root / name).stat().st_mode) == 0o600
    assert sorted(path.name for path in store.root.iterdir()) == ["ai.json", "ai.lock"]


def test_the_programs_are_written_by_name_and_read_back(store):
    added(store, "other", per_minute=2, at_once=1, today=date(2026, 11, 20))
    added(store, "helper")
    added(store, "Zeta")

    held = read_programs(store)

    assert list(held) == ["Zeta", "helper", "other"]
    assert held["other"] == Program(
        per_minute=2, at_once=1, added=date(2026, 11, 20), tag=TAG
    )
    assert list(json.loads((store.root / "ai.json").read_text())["programs"]) == [
        "Zeta",
        "helper",
        "other",
    ]


def test_a_name_that_is_added_is_refused_and_its_entry_stays(store):
    added(store, "helper")
    before = (store.root / "ai.json").read_bytes()

    assert refusal(added, store, "helper", per_minute=20) == (
        409,
        "the AI program helper is added already; its limits are changed in the page",
    )
    assert (store.root / "ai.json").read_bytes() == before


def test_a_remove_takes_the_program_out_and_one_not_there_is_refused(store):
    added(store, "helper")
    added(store, "other")

    remove(store, "other")

    assert list(read_programs(store)) == ["helper"]
    assert refusal(remove, store, "other") == (404, "no AI program is named 'other'")
    assert list(read_programs(store)) == ["helper"]


def test_a_remove_and_a_limit_in_a_store_not_there_make_nothing(store):
    assert refusal(remove, store, "helper") == (404, "no AI program is named 'helper'")
    assert refusal(limit, store, "helper", per_minute=1, at_once=1)[0] == 404
    assert not store.root.parent.parent.exists()


def test_a_limit_replaces_both_limits_and_keeps_the_day(store):
    added(store, "helper", today=date(2026, 11, 20))
    added(store, "other")

    entry = limit(store, "helper", per_minute=20, at_once=20)

    assert entry == Program(
        per_minute=20, at_once=20, added=date(2026, 11, 20), tag=TAG
    )
    assert read_programs(store) == {
        "helper": entry,
        "other": Program(per_minute=6, at_once=4, added=TODAY, tag=TAG),
    }
    assert refusal(limit, store, "nobody", per_minute=1, at_once=1) == (
        404,
        "no AI program is named 'nobody'",
    )


def test_a_limit_keeps_the_tag_byte_for_byte(store):
    added(store, "helper", tag="0123456789abcdef")

    limit(store, "helper", per_minute=20, at_once=20)

    assert read_programs(store)["helper"].tag == "0123456789abcdef"
    assert '"tag": "0123456789abcdef"' in (store.root / "ai.json").read_text("utf-8")


def test_a_key_is_24_url_safe_characters_of_the_secret_the_name_and_the_tag():
    secret = bytes(range(32))
    made = key(secret, "helper", TAG)
    mac = hmac.new(secret, f"helper\0{TAG}".encode(), hashlib.sha256).digest()

    assert made == base64.urlsafe_b64encode(mac[:18]).decode()
    assert re.fullmatch("[A-Za-z0-9_-]{24}", made)
    assert key(bytes(range(32)), "helper", TAG) == made
    assert len({made, key(bytes(32), "helper", TAG)}) == 2
    assert len({made, key(secret, "other", TAG)}) == 2
    assert len({made, key(secret, "helper", "0123456789abcdef")}) == 2


@pytest.mark.parametrize(
    ("entry", "why"),
    [
        (
            '{"per_minute": 6, "at_once": 4, "added": "2026-11-22"}',
            "programs.helper.tag: Field required",
        ),
        (
            '{"per_minute": 6, "at_once": 4, "added": "2026-11-22", "tag": "3F9C"}',
            "programs.helper.tag: String should match pattern '^[0-9a-f]{16}$'",
        ),
    ],
    ids=["without a tag", "a tag of another shape"],
)
def test_an_entry_without_its_tag_cannot_be_read_as_one_without_a_limit_cannot(
    store, capsys, entry, why
):
    written(store, f'{{"format": 1, "programs": {{"helper": {entry}}}}}')

    with pytest.raises(SystemExit) as exited:
        list_command(AiList(store=store.root))

    assert problem(store) == why
    assert known(store) == {}
    assert (exited.value.code, capsys.readouterr()) == (
        1,
        ("", f"error: {store.root / 'ai.json'} cannot be read: {why}\n"),
    )


def test_a_program_s_limits_are_whole_numbers_from_1_to_1_000_000():
    highest = Program(per_minute=1_000_000, at_once=1_000_000, added=TODAY, tag=TAG)
    with pytest.raises(ValidationError) as above:
        Program(per_minute=1_000_001, at_once=1_000_001, added=TODAY, tag=TAG)

    assert (highest.per_minute, highest.at_once) == (1_000_000, 1_000_000)
    assert joined(above.value) == (
        "per_minute: Input should be less than or equal to 1000000; "
        "at_once: Input should be less than or equal to 1000000"
    )


def test_a_limit_of_1_000_000_is_written(store):
    added(store, "helper")

    entry = limit(store, "helper", per_minute=1_000_000, at_once=1_000_000)

    assert read_programs(store)["helper"] == entry
    assert (entry.per_minute, entry.at_once) == (1_000_000, 1_000_000)


@pytest.mark.parametrize(
    ("per_minute", "at_once", "why"),
    [
        (0, 4, "per_minute: Input should be greater than or equal to 1"),
        (6, -1, "at_once: Input should be greater than or equal to 1"),
        (1_000_001, 4, "per_minute: Input should be less than or equal to 1000000"),
        (6, 2_000_000, "at_once: Input should be less than or equal to 1000000"),
    ],
)
def test_a_limit_below_1_or_above_1_000_000_is_refused_and_the_file_is_left_as_it_was(
    store, per_minute, at_once, why
):
    added(store, "helper")
    before = (store.root / "ai.json").read_bytes()

    refused = refusal(limit, store, "helper", per_minute=per_minute, at_once=at_once)

    assert refused == (400, why)
    assert (store.root / "ai.json").read_bytes() == before
    assert known(store) == {
        "helper": Program(per_minute=6, at_once=4, added=TODAY, tag=TAG)
    }


def test_no_file_holds_no_program(store):
    store.root.mkdir(parents=True)

    assert read_programs(store) == {}
    assert known(store) == {}
    assert problem(store) is None


@pytest.mark.parametrize(
    ("text", "why"),
    [
        pytest.param("{", "no JSON document", id="no JSON"),
        pytest.param('{"format": NaN}', "no JSON document", id="NaN"),
        pytest.param("[" * 100_000, "no JSON document", id="too deep"),
        pytest.param(
            '{"format": 1, "programs": {"a b": {"per_minute": 0, "at_once": 4, '
            '"added": "2026-11-22", "tag": "3f9c2a7d1e5b8046"}}, "extra": 1}',
            "programs.a b.[key]: String should match pattern "
            "'^[A-Za-z0-9_][A-Za-z0-9_-]{0,63}$'; "
            "programs.a b.per_minute: Input should be greater than or equal to 1; "
            "extra: Extra inputs are not permitted",
            id="another shape",
        ),
        pytest.param(
            '{"format": 1, "programs": {"helper": {"per_minute": 6, '
            '"at_once": 1000001, "added": "2026-11-22", '
            '"tag": "3f9c2a7d1e5b8046"}}}',
            "programs.helper.at_once: Input should be less than or equal to 1000000",
            id="a limit above 1,000,000",
        ),
        pytest.param("{}", "format: Field required; programs: Field required"),
    ],
)
def test_a_file_that_does_not_hold_the_shape_says_why(store, text, why):
    written(store, text)

    with pytest.raises(Unreadable) as unreadable:
        read_programs(store)

    assert str(unreadable.value) == why
    assert problem(store) == why
    assert known(store) == {}


def test_a_file_that_is_not_utf_8_or_cannot_be_read_says_why(store):
    store.root.mkdir(parents=True)
    (store.root / "ai.json").write_bytes(b'{"format": 1, "programs": {"\xff": 1}}')
    not_text = problem(store)
    (store.root / "ai.json").unlink()
    (store.root / "ai.json").mkdir()

    assert (not_text, problem(store)) == ("no JSON document", "Is a directory")


def test_a_file_that_cannot_be_read_refuses_every_change_and_is_left_as_it_is(
    store,
):
    written(store, "{")
    file = store.root / "ai.json"
    said = f"{file} cannot be read: no JSON document"

    assert refusal(added, store, "helper") == (409, said)
    assert refusal(remove, store, "helper") == (409, said)
    assert refusal(limit, store, "helper", per_minute=1, at_once=1) == (409, said)
    assert refusal(listing, store, NOW) == (409, said)
    assert file.read_text(encoding="utf-8") == "{"


def test_a_store_another_add_makes_meanwhile_is_taken_as_made(store, monkeypatch):
    real = Path.mkdir
    meanwhile = []

    def mkdir(path, *arguments, **keywords):
        if path == store.root and not meanwhile:
            meanwhile.append(path)
            added(store, "other")
        real(path, *arguments, **keywords)

    with monkeypatch.context() as patched:
        patched.setattr(Path, "mkdir", mkdir)
        added(store, "helper")

    assert meanwhile == [store.root]
    assert list(read_programs(store)) == ["helper", "other"]
    assert stat.S_IMODE(store.root.stat().st_mode) == 0o700


@pytest.mark.parametrize("why", OPENED)
def test_a_store_another_account_makes_after_the_check_refuses_the_add(
    store, capsys, now, monkeypatch, why
):
    # The store is not there at the first check; the folder another account
    # makes at its name stands there once the add's own make finds it.
    real = Path.mkdir
    said = []

    def mkdir(path, *arguments, **keywords):
        if path == store.root and not said:
            real(path, mode=0o700)
            said.append(replaceable(monkeypatch, path, why))
        real(path, *arguments, **keywords)

    monkeypatch.setattr(Path, "mkdir", mkdir)
    with pytest.raises(SystemExit) as exited:
        add_command(AiAdd(store=store.root, name="helper"))

    assert (exited.value.code, capsys.readouterr()) == (1, ("", f"error: {said[0]}\n"))
    assert list(store.root.iterdir()) == []


@pytest.mark.parametrize("left", LEFT)
def test_a_store_gone_once_made_refuses_the_add_which_says_nothing_was_added(
    store, capsys, now, monkeypatch, left
):
    # The folder the add makes at the store's name is removed at that moment,
    # and something else, or nothing, stands there in its place.
    real = Path.mkdir

    def mkdir(path, *arguments, **keywords):
        real(path, *arguments, **keywords)
        if path == store.root:
            taken_away(path, left)

    monkeypatch.setattr(Path, "mkdir", mkdir)
    with pytest.raises(SystemExit) as exited:
        add_command(AiAdd(store=store.root, name="helper"))

    assert (exited.value.code, capsys.readouterr()) == (
        1,
        ("", f"error: {gone(store.root)}\n"),
    )
    assert sorted(path.name for path in store.root.parent.iterdir()) == (
        [] if left == "nothing" else [store.root.name]
    )
    assert left != "a file" or store.root.read_bytes() == b""
    assert not store.root.with_name(f"{store.root.name}-gone").exists()


def test_a_folder_that_cannot_be_made_refuses_the_add(tmp_path):
    (tmp_path / "file").write_text("", encoding="utf-8")
    store = Store(tmp_path / "file" / "store")

    assert refusal(added, store, "helper") == (
        500,
        f"{tmp_path / 'file'} cannot be made: File exists",
    )


def test_a_lock_that_cannot_be_opened_or_taken_refuses_the_change(store, monkeypatch):
    store.root.mkdir(parents=True)
    (store.root / "ai.lock").mkdir()
    opened = refusal(added, store, "helper")
    (store.root / "ai.lock").rmdir()

    def refused(descriptor, operation):
        raise OSError(errno.ENOLCK, os.strerror(errno.ENOLCK))

    monkeypatch.setattr(ai_module.fcntl, "flock", refused)

    assert opened == (
        500,
        f"{store.root / 'ai.lock'} cannot be opened: Is a directory",
    )
    assert refusal(added, store, "helper") == (
        500,
        f"{store.root / 'ai.lock'} cannot be locked: No locks available",
    )
    assert not (store.root / "ai.json").exists()


@pytest.mark.parametrize("points", ["a file", "nothing"])
def test_a_link_at_ai_lock_is_replaced_and_what_it_points_to_is_left(
    store, tmp_path, points
):
    added(store, "helper")
    kept = tmp_path / "kept.txt"
    if points == "a file":
        kept.write_text("a file of the person's own\n", encoding="utf-8")
    lock = store.root / "ai.lock"
    lock.unlink()
    lock.symlink_to(kept)

    added(store, "other")

    if points == "a file":
        assert kept.read_text(encoding="utf-8") == "a file of the person's own\n"
    else:
        assert not kept.exists()
    assert not lock.is_symlink()
    assert stat.S_IMODE(lock.lstat().st_mode) == 0o600
    assert list(read_programs(store)) == ["helper", "other"]


def test_a_link_at_ai_lock_that_cannot_be_removed_refuses_the_change(
    store, tmp_path, monkeypatch
):
    added(store, "helper")
    lock = store.root / "ai.lock"
    lock.unlink()
    lock.symlink_to(tmp_path / "kept.txt")

    def unlink(path, *, missing_ok=False):
        raise OSError(errno.EBUSY, os.strerror(errno.EBUSY))

    monkeypatch.setattr(Path, "unlink", unlink)

    assert refusal(added, store, "other") == (
        500,
        f"{lock} cannot be opened: Device or resource busy",
    )
    assert lock.is_symlink()
    assert list(read_programs(store)) == ["helper"]


def test_a_file_that_cannot_be_written_refuses_the_change(store, monkeypatch):
    added(store, "helper")

    def full(text, file):
        raise OSError(errno.EDQUOT, os.strerror(errno.EDQUOT))

    monkeypatch.setattr(ai_module, "write_whole", full)

    assert refusal(added, store, "other") == (
        500,
        f"{store.root / 'ai.json'} cannot be written: Disk quota exceeded",
    )
    assert list(read_programs(store)) == ["helper"]


def test_writers_at_the_same_moment_lose_no_change(store, monkeypatch):
    added(store, "first")
    real = ai_module.read_programs
    reading = threading.Barrier(2, timeout=5)

    def slow(held):
        found = real(held)
        # Two writers that read before either wrote would each lose the other's.
        with contextlib.suppress(threading.BrokenBarrierError):
            reading.wait(timeout=0.2)
        return found

    monkeypatch.setattr(ai_module, "read_programs", slow)
    names = [f"p{number}" for number in range(12)]
    threads = [threading.Thread(target=added, args=(store, name)) for name in names]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    assert sorted(real(store)) == sorted(["first", *names])


def test_a_list_names_each_program_in_columns_with_when_it_last_launched_a_job(
    store,
):
    added(store, "other", today=date(2026, 11, 20))
    added(store, "helper")
    record(store, "20261122-081207-a442", by="helper", launched="2026-11-22T08:12:07Z")
    record(store, "20261121-220000-0001", by="helper", launched="2026-11-21T22:00:00Z")
    record(store, "20261122-082000-0002", by=None, launched="2026-11-22T08:20:00Z")

    assert listing(store, NOW) == [
        (
            "helper   6 a minute, 4 not ended   added 22 Nov   "
            "last launched a job today 09:12"
        ),
        "other    6 a minute, 4 not ended   added 20 Nov   never launched a job",
    ]


def test_a_launch_of_another_day_or_year_is_told_by_its_day_in_the_machine_s_zone(
    store,
):
    added(store, "a-long-name", per_minute=12, at_once=20, today=date(2025, 3, 2))
    added(store, "b")
    record(store, "20261121-230500-0001", by="b", launched="2026-11-21T23:05:00Z")
    record(store, "20261121-225900-0002", by="b", launched="2026-11-21T22:59:00Z")
    record(
        store, "20251231-230000-0003", by="a-long-name", launched="2025-12-31T22:00:00Z"
    )
    record(store, "20261122-080000-0004", by="a-long-name", launched="not a time")

    assert listing(store, NOW) == [
        (
            "a-long-name   12 a minute, 20 not ended   added 2 Mar 2025   "
            "last launched a job 31 Dec 2025"
        ),
        (
            "b             6 a minute, 4 not ended     added 22 Nov       "
            "last launched a job today 00:05"
        ),
    ]


def test_a_list_is_by_name_whatever_the_order_of_the_file(store):
    entry = (
        '{"per_minute": 6, "at_once": 4, "added": "2026-11-20", '
        '"tag": "3f9c2a7d1e5b8046"}'
    )
    written(
        store,
        f'{{"format": 1, "programs": {{"other": {entry}, "helper": {entry}, '
        f'"Zeta": {entry}}}}}',
    )

    assert list(read_programs(store)) == ["other", "helper", "Zeta"]
    assert [line.split()[0] for line in listing(store, NOW)] == [
        "Zeta",
        "helper",
        "other",
    ]


def test_a_launch_across_a_change_of_summer_time_is_told_by_the_zone_s_rules(store):
    added(store, "helper", today=date(2026, 10, 1))
    record(store, "20261020-223000-0001", by="helper", launched="2026-10-20T22:30:00Z")
    in_november = listing(store, NOW)
    record(store, "20261025-003000-0002", by="helper", launched="2026-10-25T00:30:00Z")
    after_the_change = listing(store, datetime(2026, 10, 25, 12, tzinfo=UTC))

    columns = "helper   6 a minute, 4 not ended   added 1 Oct   "
    assert in_november == [f"{columns}last launched a job 21 Oct"]
    assert after_the_change == [f"{columns}last launched a job today 02:30"]


def test_a_list_without_programs_says_how_to_add_one(store):
    expected = [f"No AI program is added; add one with {_names.SCRIPT} ai add NAME."]

    assert listing(store, NOW) == expected
    assert not store.root.exists()
    store.root.mkdir(parents=True)
    (store.root / "ai.json").write_text('{"format": 1, "programs": {}}', "utf-8")
    assert listing(store, NOW) == expected


def test_a_list_whose_jobs_cannot_be_read_says_so(store, monkeypatch):
    added(store, "helper")
    store.jobs.mkdir()

    def unreadable(self):
        raise PermissionError(errno.EACCES, os.strerror(errno.EACCES))

    monkeypatch.setattr(Store, "read_jobs", unreadable)

    assert refusal(listing, store, NOW) == (
        409,
        f"{store.jobs} cannot be read: Permission denied",
    )


def test_the_jobs_that_have_not_ended_are_those_without_a_final_state_or_end_line(
    store,
):
    assert not_ended(store, "helper") == 0
    record(store, "20261122-081207-a442", by="helper", launched="2026-11-22T08:12:07Z")
    record(store, "20261122-081208-0001", by="helper", launched="x", run=2)
    ended = record(
        store, "20261122-081209-0002", by="helper", launched="2026-11-22T08:12:09Z"
    )
    (ended / "job.status").write_text(
        "started 1 2026-11-22T08:12:10Z login1 4242\nended 1 2026-11-22T08:13:10Z 0\n",
        encoding="utf-8",
    )
    record(store, "20261122-081210-0003", by="helper", launched="x", state=ENDED)
    record(store, "20261122-081211-0004", by="other", launched="x")
    record(store, "20261122-081212-0005", by=None, launched="x")

    assert not_ended(store, "helper") == 2
    assert not_ended(store, "nobody") == 0


@pytest.mark.parametrize(
    ("per_minute", "at_once", "said"),
    [
        (6, 4, "at most 6 launches a minute, 4 jobs not yet ended"),
        (1, 1, "at most 1 launch a minute, 1 job not yet ended"),
    ],
)
def test_what_an_add_says(per_minute, at_once, said):
    entry = Program(per_minute=per_minute, at_once=at_once, added=TODAY, tag=TAG)

    assert added_line("helper", entry) == f"Added the AI program helper: {said}."


@pytest.mark.parametrize(
    ("running", "said"),
    [
        (0, "Removed the AI program other."),
        (
            1,
            (
                "Removed the AI program other. Its 1 job that has not ended goes on; "
                "stop it on Jobs."
            ),
        ),
        (
            2,
            (
                "Removed the AI program other. Its 2 jobs that have not ended go on; "
                "stop them on Jobs."
            ),
        ),
    ],
)
def test_what_a_remove_says(running, said):
    assert removed_line("other", running) == said


@pytest.fixture
def now(monkeypatch):
    """The commands' clock: 09:30 in Berlin on 22 November."""
    monkeypatch.setattr(ai_module, "_now", lambda: NOW)


def test_the_three_commands_print_what_they_did(store, capsys, now):
    add_command(AiAdd(store=store.root, name="helper"))
    add_command(AiAdd(store=store.root, name="other"))
    record(store, "20261122-081207-a442", by="helper", launched="2026-11-22T08:12:07Z")
    record(store, "20261122-081455-0c1e", by="other", launched="2026-11-22T08:14:55Z")
    record(store, "20261122-081500-0d2f", by="other", launched="2026-11-22T08:15:00Z")
    list_command(AiList(store=store.root))
    remove_command(AiRemove(store=store.root, name="other"))
    remove_command(AiRemove(store=store.root, name="helper"))
    list_command(AiList(store=store.root))

    assert capsys.readouterr() == (
        (
            "Added the AI program helper: at most 6 launches a minute, 4 jobs not yet "
            "ended.\n"
            f"{block('helper', f' --store {store.root}')}"
            "Added the AI program other: at most 6 launches a minute, 4 jobs not yet "
            "ended.\n"
            f"{block('other', f' --store {store.root}')}"
            "helper   6 a minute, 4 not ended   added 22 Nov   "
            "last launched a job today 09:12\n"
            "other    6 a minute, 4 not ended   added 22 Nov   "
            "last launched a job today 09:15\n"
            "Removed the AI program other. Its 2 jobs that have not ended go on; stop "
            "them on Jobs.\n"
            "Removed the AI program helper. Its 1 job that has not ended goes on; stop "
            "it on Jobs.\n"
            f"No AI program is added; add one with {_names.SCRIPT} ai add NAME.\n"
        ),
        "",
    )


def test_a_command_refused_writes_one_line_and_exits_1(store, capsys, now):
    add_command(AiAdd(store=store.root, name="helper"))
    capsys.readouterr()
    file = store.root / "ai.json"
    refused = []
    for command, settings in [
        (add_command, AiAdd(store=store.root, name="helper")),
        (remove_command, AiRemove(store=store.root, name="other")),
    ]:
        with pytest.raises(SystemExit) as exited:
            command(settings)
        refused.append((exited.value.code, capsys.readouterr()))
    file.write_text("[]", encoding="utf-8")
    with pytest.raises(SystemExit) as exited:
        list_command(AiList(store=store.root))
    refused.append((exited.value.code, capsys.readouterr()))

    assert refused == [
        (
            1,
            (
                "",
                (
                    "error: the AI program helper is added already; its limits are "
                    "changed in the page\n"
                ),
            ),
        ),
        (1, ("", "error: no AI program is named 'other'\n")),
        (
            1,
            (
                "",
                (
                    f"error: {file} cannot be read: Input should be a valid dictionary "
                    "or instance of Programs\n"
                ),
            ),
        ),
    ]


def seen(folder):
    """What a folder holds, by path: each one's mode, and each file's bytes."""
    return {
        path: (path.lstat().st_mode, path.read_bytes() if path.is_file() else None)
        for path in sorted([folder, *folder.rglob("*")])
    }


@pytest.mark.parametrize("why", REPLACEABLE)
def test_each_command_refuses_a_store_another_account_can_replace_and_writes_nothing(
    store, capsys, now, monkeypatch, why
):
    add_command(AiAdd(store=store.root, name="helper"))
    capsys.readouterr()
    # An ai.json that cannot be read: a command that reads before it checks
    # says so in place of the store's refusal.
    (store.root / "ai.json").write_text("[]", encoding="utf-8")
    said = replaceable(monkeypatch, store.root, why)
    before = seen(store.root)
    refused = []
    for command, settings in [
        (add_command, AiAdd(store=store.root, name="other")),
        (list_command, AiList(store=store.root)),
        (remove_command, AiRemove(store=store.root, name="helper")),
    ]:
        with pytest.raises(SystemExit) as exited:
            command(settings)
        refused.append((exited.value.code, capsys.readouterr()))

    assert refused == [(1, ("", f"error: {said}\n"))] * 3
    assert seen(store.root) == before


@pytest.mark.parametrize("kept", CLOSED)
def test_the_commands_take_a_store_closed_to_other_accounts_writes(
    store, capsys, now, monkeypatch, kept
):
    store.root.mkdir(parents=True)
    closed(monkeypatch, store.root, kept)

    add_command(AiAdd(store=store.root, name="helper"))
    list_command(AiList(store=store.root))
    remove_command(AiRemove(store=store.root, name="helper"))

    printed = capsys.readouterr()
    assert printed.err == ""
    assert printed.out.splitlines()[-1] == "Removed the AI program helper."
    assert stat.S_IMODE(store.root.stat().st_mode) == kept


def test_the_commands_take_a_store_reached_through_a_link(tmp_path, capsys, now):
    real = tmp_path / "real"
    real.mkdir(mode=0o700)
    linked = tmp_path / "linked"
    linked.symlink_to(real)

    add_command(AiAdd(store=linked, name="helper"))
    list_command(AiList(store=linked))
    remove_command(AiRemove(store=linked, name="helper"))

    lines = capsys.readouterr().out.splitlines()
    assert lines[-2].startswith("helper   6 a minute, 4 not ended   added 22 Nov")
    assert lines[-1] == "Removed the AI program helper."
    assert linked.is_symlink()
    assert read_programs(Store(real)) == {}


def test_a_remove_whose_jobs_cannot_be_counted_says_it_removed_then_why(
    store, capsys, now, monkeypatch
):
    add_command(AiAdd(store=store.root, name="helper"))
    store.jobs.mkdir()
    capsys.readouterr()

    def unreadable(self):
        raise PermissionError(errno.EACCES, os.strerror(errno.EACCES))

    monkeypatch.setattr(Store, "read_jobs", unreadable)
    with pytest.raises(SystemExit) as exited:
        remove_command(AiRemove(store=store.root, name="helper"))

    assert (exited.value.code, capsys.readouterr()) == (
        1,
        (
            "Removed the AI program helper.\n",
            f"error: {store.jobs} cannot be read: Permission denied\n",
        ),
    )
    assert read_programs(store) == {}


def test_each_add_gives_a_tag_of_16_hex_digits_and_a_name_added_again_a_new_one(
    store, capsys, now
):
    add_command(AiAdd(store=store.root, name="helper"))
    first = read_programs(store)["helper"].tag
    remove_command(AiRemove(store=store.root, name="helper"))
    add_command(AiAdd(store=store.root, name="helper"))
    second = read_programs(store)["helper"].tag
    capsys.readouterr()

    assert re.fullmatch("[0-9a-f]{16}", first)
    assert re.fullmatch("[0-9a-f]{16}", second)
    assert first != second


def test_the_store_is_read_as_given_its_home_expanded(tmp_path, monkeypatch, now):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.chdir(tmp_path)

    add_command(AiAdd(store=Path("~/a/../store"), name="helper"))
    add_command(AiAdd(store=Path("relative"), name="other"))

    assert list(read_programs(Store(tmp_path / "store"))) == ["helper"]
    assert list(read_programs(Store(tmp_path / "relative"))) == ["other"]


def test_the_server_s_help_lists_serve_and_the_ai_commands_one_line_each():
    alone = invoke(registry(app), ["--help"])
    group = invoke(registry(app), ["ai", "--help"])

    assert alone.exit_code == 0
    assert "  serve                       Serve the installed tools" in alone.stdout
    assert (
        "  ai                          Add, list and remove the AI programs that "
        "may use\n"
    ) in alone.stdout
    assert group.exit_code == 0
    commands = group.stdout.split("COMMANDS")[1].split("HELP")[0].splitlines()[1:]
    assert [line for line in commands if line.strip()] == [
        "  add                         Add an AI program by name, with its two limits.",
        (
            "  list                        List the AI programs, their limits, and "
            "when each"
        ),
        "                              last launched a job.",
        "  remove                      Remove an AI program by name; its jobs go on.",
    ]


def test_an_add_takes_its_name_without_a_flag_and_its_two_limits(tmp_path):
    folder = tmp_path / "store"
    done = invoke(
        registry(app),
        [
            "ai",
            "add",
            "--store",
            str(folder),
            "--per-minute",
            "20",
            "--at-once",
            "2",
            "h-1_",
        ],
    )
    malformed = [
        invoke(registry(app), ["ai", "add", "--store", str(folder), "--", name])
        for name in ("a.b", "", "a" * 65)
    ]
    zero = invoke(
        registry(app), ["ai", "add", "--store", str(folder), "x", "--at-once", "0"]
    )
    none_a_minute = invoke(
        registry(app), ["ai", "add", "--store", str(folder), "y", "--per-minute", "0"]
    )

    assert (done.exit_code, zero.exit_code, none_a_minute.exit_code) == (0, 2, 2)
    assert [(each.exit_code, each.stdout, each.stderr) for each in malformed] == [
        (2, "", f"error: argument NAME: {SHAPE}\n")
    ] * 3
    held = read_programs(Store(folder))["h-1_"]
    assert re.fullmatch("[0-9a-f]{16}", held.tag)
    assert held.model_dump() == {
        "per_minute": 20,
        "at_once": 2,
        "added": datetime.now(UTC).date(),
        "tag": held.tag,
    }
    assert list(read_programs(Store(folder))) == ["h-1_"]


def test_an_add_takes_limits_up_to_1_000_000_and_its_command_line_refuses_more(
    tmp_path,
):
    folder = tmp_path / "store"
    highest = invoke(
        registry(app),
        [
            "ai",
            "add",
            "--store",
            str(folder),
            "--per-minute",
            "1000000",
            "--at-once",
            "1000000",
            "helper",
        ],
    )
    refused = [
        invoke(
            registry(app), ["ai", "add", "--store", str(folder), flag, "2000000", "x"]
        )
        for flag in ("--per-minute", "--at-once")
    ]

    assert highest.exit_code == 0, highest.stderr
    assert [(each.exit_code, each.stdout, each.stderr) for each in refused] == [
        (2, "", "error: --per-minute: Input should be less than or equal to 1000000\n"),
        (2, "", "error: --at-once: Input should be less than or equal to 1000000\n"),
    ]
    held = read_programs(Store(folder))["helper"]
    assert re.fullmatch("[0-9a-f]{16}", held.tag)
    assert held.model_dump() == {
        "per_minute": 1_000_000,
        "at_once": 1_000_000,
        "added": datetime.now(UTC).date(),
        "tag": held.tag,
    }
    assert list(read_programs(Store(folder))) == ["helper"]


PATTERN = "'^[A-Za-z0-9_][A-Za-z0-9_-]{0,63}$'"
SHAPE = (
    "an AI program's name is 1 to 64 letters, digits, '_' or '-', and does not "
    "start with '-'"
)


@pytest.mark.parametrize("name", ["-x", "--help", "-"])
def test_a_name_that_starts_with_a_dash_is_refused_by_ai_add(tmp_path, name):
    folder = tmp_path / "store"

    done = invoke(registry(app), ["ai", "add", "--store", str(folder), "--", name])

    assert (done.exit_code, done.stdout, done.stderr) == (
        2,
        "",
        f"error: argument NAME: {SHAPE}\n",
    )
    assert not folder.exists()


@pytest.mark.parametrize("name", ["a-b", "_a", "a" * 64])
def test_a_name_that_starts_with_another_of_its_characters_is_taken(tmp_path, name):
    folder = tmp_path / "store"

    done = invoke(registry(app), ["ai", "add", "--store", str(folder), "--", name])

    assert done.exit_code == 0, done.stderr
    assert list(read_programs(Store(folder))) == [name]


def test_an_ai_json_that_holds_a_name_starting_with_a_dash_cannot_be_read(store):
    written(
        store,
        '{"format": 1, "programs": {"-x": {"per_minute": 6, "at_once": 4, '
        '"added": "2026-11-22", "tag": "3f9c2a7d1e5b8046"}}}',
    )
    why = f"programs.-x.[key]: String should match pattern {PATTERN}"

    with pytest.raises(Unreadable) as unreadable:
        read_programs(store)

    assert str(unreadable.value) == why
    assert problem(store) == why
    assert known(store) == {}


def test_ai_add_prints_the_line_to_give_the_ai_program_letter_for_letter(
    tmp_path, monkeypatch, capsys, now
):
    monkeypatch.setenv("HOME", str(tmp_path / "home" / "ana"))

    add_command(AiAdd(name="helper"))

    assert capsys.readouterr() == (
        (
            "Added the AI program helper: at most 6 launches a minute, 4 jobs not yet "
            "ended.\n"
            f"{ABLE_PRINTED}"
            "\n"
            "Give helper this line as its MCP server.\n"
            "  On this machine:\n"
            f"    /home/ana/venv/bin/{_names.SCRIPT} mcp helper\n"
            "  From another machine:\n"
            "    ssh -T -o BatchMode=yes -o ConnectTimeout=10 -o "
            "ServerAliveInterval=30 ana@login1.cluster.example "
            f"/home/ana/venv/bin/{_names.SCRIPT} mcp helper\n"
            "In Claude Code, for example, one command gives it the line.\n"
            "  On this machine:\n"
            f"    claude mcp add --scope user {_names.SCRIPT} -- "
            f"/home/ana/venv/bin/{_names.SCRIPT} mcp helper\n"
            "  From another machine:\n"
            f"    claude mcp add --scope user {_names.SCRIPT} -- "
            "ssh -T -o BatchMode=yes -o ConnectTimeout=10 -o "
            "ServerAliveInterval=30 ana@login1.cluster.example "
            f"/home/ana/venv/bin/{_names.SCRIPT} mcp helper\n"
            "Or give helper its own address: the page's Tools shows it while the "
            "server runs.\n"
        ),
        "",
    )
    assert list(read_programs(Store(tmp_path / "home" / "ana" / _names.STORE))) == [
        "helper"
    ]


@pytest.mark.parametrize("raised", NAMELESS, ids=["3.13 and newer", "3.12"])
def test_an_account_without_a_name_adds_and_its_line_over_ssh_says_user(
    tmp_path, monkeypatch, capsys, now, raised
):
    monkeypatch.setenv("HOME", str(tmp_path / "home" / "ana"))
    nameless(monkeypatch, raised)

    add_command(AiAdd(name="helper"))

    assert capsys.readouterr() == (
        (
            "Added the AI program helper: at most 6 launches a minute, 4 jobs not "
            f"yet ended.\n{block('helper', user='USER')}"
        ),
        "",
    )
    assert list(read_programs(Store(tmp_path / "home" / "ana" / _names.STORE))) == [
        "helper"
    ]


def test_another_store_is_named_after_the_name_as_store_root_gives_it(
    tmp_path, monkeypatch, capsys, now
):
    monkeypatch.setenv("HOME", str(tmp_path / "home" / "ana"))
    monkeypatch.chdir(tmp_path)

    add_command(AiAdd(name="helper", store=Path(f"~/x/../{_names.STORE}")))
    add_command(AiAdd(name="other", store=Path("stores/./holiday")))

    printed = capsys.readouterr().out
    assert printed == (
        "Added the AI program helper: at most 6 launches a minute, 4 jobs not yet "
        f"ended.\n{block('helper')}"
        "Added the AI program other: at most 6 launches a minute, 4 jobs not yet "
        f"ended.\n{block('other', f' --store {tmp_path}/stores/holiday')}"
    )


def test_a_path_that_holds_a_space_is_quoted_in_both_lines(
    tmp_path, monkeypatch, capsys, now
):
    monkeypatch.setattr(sys, "executable", "/home/ana/my venv/bin/python3")
    store = tmp_path / "my store"

    add_command(AiAdd(name="helper", store=store))

    line = f"'/home/ana/my venv/bin/{_names.SCRIPT}' mcp helper --store '{store}'"
    far = (
        f"''\"'\"'/home/ana/my venv/bin/{_names.SCRIPT}'\"'\"' mcp helper --store "
        f"'\"'\"'{store}'\"'\"''"
    )
    assert capsys.readouterr().out == (
        "Added the AI program helper: at most 6 launches a minute, 4 jobs not yet "
        "ended.\n"
        f"{ABLE_PRINTED}"
        "\n"
        "Give helper this line as its MCP server.\n"
        "  On this machine:\n"
        f"    {line}\n"
        "  From another machine:\n"
        f"    {SSH} ana@{HOST} {far}\n"
        "In Claude Code, for example, one command gives it the line.\n"
        "  On this machine:\n"
        f"    claude mcp add --scope user {_names.SCRIPT} -- {line}\n"
        "  From another machine:\n"
        f"    claude mcp add --scope user {_names.SCRIPT} -- {SSH} ana@{HOST} {far}\n"
        "Or give helper its own address: the page's Tools shows it while the "
        "server runs.\n"
    )


def test_the_console_script_is_the_program_started_made_absolute_not_resolved(
    tmp_path, monkeypatch
):
    real = tmp_path / "real"
    real.write_text("", encoding="utf-8")
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / _names.SCRIPT).symlink_to(real)
    monkeypatch.chdir(tmp_path)
    found = []
    for started in [
        f"bin/{_names.SCRIPT}",
        f"bin/../bin/{_names.SCRIPT}",
        f"missing/{_names.SCRIPT}",
        str(real),
        "-c",
    ]:
        monkeypatch.setattr(sys, "argv", [started])
        found.append(console_script())

    assert found == [
        tmp_path / "bin" / _names.SCRIPT,
        tmp_path / "bin" / ".." / "bin" / _names.SCRIPT,
        Path(f"{VENV}/{_names.SCRIPT}"),
        Path(f"{VENV}/{_names.SCRIPT}"),
        Path(f"{VENV}/{_names.SCRIPT}"),
    ]


def test_the_lines_are_given_for_the_account_and_the_host_named(tmp_path):
    lines = given_lines(
        "helper", tmp_path, script=Path("/v/bin/x"), user="bob", host="gpu-ws"
    )

    assert lines == [
        "Give helper this line as its MCP server.",
        "  On this machine:",
        f"    /v/bin/x mcp helper --store {tmp_path}",
        "  From another machine:",
        f"    {SSH} bob@gpu-ws /v/bin/x mcp helper --store {tmp_path}",
        "In Claude Code, for example, one command gives it the line.",
        "  On this machine:",
        f"    {CLAUDE} /v/bin/x mcp helper --store {tmp_path}",
        "  From another machine:",
        f"    {CLAUDE} {SSH} bob@gpu-ws /v/bin/x mcp helper --store {tmp_path}",
        (
            "Or give helper its own address: the page's Tools shows it while the "
            "server runs."
        ),
    ]


STANDIN_SSH = """#!/bin/sh
# ssh stood in for: -T and each -o with its option are passed over, the next
# word is the host, and the rest is run as one command line, as the far
# side's shell runs it.
printf '%s\\n' "$@" > "$0.args"
while :; do
    case "$1" in
        -T) shift ;;
        -o) shift 2 ;;
        *) break ;;
    esac
done
shift
exec sh -c "$*"
"""


@pytest.mark.parametrize("store", [None, "my store"])
def test_the_printed_ssh_line_run_as_it_is_answers_an_initialize(
    tmp_path, monkeypatch, capsys, now, store
):
    monkeypatch.setattr(sys, "executable", EXECUTABLE)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    standins = tmp_path / "standins"
    standins.mkdir()
    (standins / "ssh").write_text(STANDIN_SSH, encoding="utf-8")
    (standins / "ssh").chmod(0o755)
    if store is None:
        add_command(AiAdd(name="helper"))
    else:
        add_command(AiAdd(name="helper", store=tmp_path / store))
    printed = capsys.readouterr().out.splitlines()
    here, ssh_line = printed[-9].strip(), printed[-7].strip()
    claude_here, claude_ssh = printed[-4].strip(), printed[-2].strip()
    asked = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {"protocolVersion": "2025-06-18", "capabilities": {}},
    }
    process = subprocess.Popen(  # noqa: S603 - the shell runs the line as printed
        ["/bin/sh", "-c", ssh_line],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env={**os.environ, "PATH": f"{standins}{os.pathsep}{os.environ['PATH']}"},
    )
    try:
        process.stdin.write(json.dumps(asked).encode() + b"\n")
        process.stdin.flush()
        ready, _, _ = select.select([process.stdout], [], [], 30)
        first = process.stdout.readline() if ready else b""
        _, errors = process.communicate(timeout=30)
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate(timeout=30)

    assert ssh_line.startswith(f"{SSH} ana@{HOST} ")
    assert shlex.split(claude_here) == [*shlex.split(CLAUDE), *shlex.split(here)]
    assert shlex.split(claude_ssh) == [*shlex.split(CLAUDE), *shlex.split(ssh_line)]
    assert (process.returncode, errors) == (0, b"")
    answer = json.loads(first)
    assert (answer["id"], answer["result"]["protocolVersion"]) == (1, "2025-06-18")
    assert answer["result"]["serverInfo"]["name"] == _names.PACKAGE
    passed = (standins / "ssh.args").read_text(encoding="utf-8").splitlines()
    assert passed[:8] == [
        "-T",
        "-o",
        "BatchMode=yes",
        "-o",
        "ConnectTimeout=10",
        "-o",
        "ServerAliveInterval=30",
        f"ana@{HOST}",
    ]
    words = [str(Path(EXECUTABLE).parent / _names.SCRIPT), "mcp", "helper"]
    assert passed[8:] == (words if store is None else [here])
    assert " ".join(passed[8:]) == here


def test_a_link_pipe_or_non_json_at_ai_json_is_unreadable_and_never_blocks(
    store, tmp_path
):
    store.root.mkdir(parents=True)
    real = tmp_path / "real.json"
    real.write_text('{"format": 1, "programs": {}}', encoding="utf-8")
    file = store.root / "ai.json"
    file.symlink_to(real)

    with pytest.raises(Unreadable):
        read_programs(store)

    file.unlink()
    os.mkfifo(file)
    raised = []

    def check():
        try:
            read_programs(store)
        except Unreadable as error:
            raised.append(str(error))

    reader = threading.Thread(target=check, daemon=True)
    reader.start()
    reader.join(2.0)

    assert not reader.is_alive()
    assert len(raised) == 1

    file.unlink()
    for text in ('{"format": 1e400}', '{"format": 1, "programs": {"\\ud800": {}}}'):
        file.write_text(text, encoding="utf-8")
        with pytest.raises(Unreadable, match="no JSON document"):
            read_programs(store)


def test_ai_add_with_explicit_store_succeeds_without_home_or_passwd_entry(
    tmp_path, monkeypatch, capsys, now
):
    def unnamed(uid):
        raise KeyError(uid)

    monkeypatch.delenv("HOME", raising=False)
    monkeypatch.setattr(pwd, "getpwuid", unnamed)
    nameless(monkeypatch, KeyError(os.getuid()))
    folder = tmp_path / "explicit"

    add_command(AiAdd(name="helper", store=folder))

    printed = capsys.readouterr().out
    assert f"mcp helper --store {folder}" in printed
    assert list(read_programs(Store(folder))) == ["helper"]


def test_add_refuses_if_store_root_vanishes_before_write(store, monkeypatch):
    real_own = ai_module._own

    def vanish(target, *, made=False):
        real_own(target, made=made)
        if made:
            target.root.rmdir()

    monkeypatch.setattr(ai_module, "_own", vanish)

    status, message = refusal(added, store, "helper")
    assert status == 500
    assert "cannot be opened" in message
    assert not (store.root / "ai.json").exists()
