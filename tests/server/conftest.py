"""Made for a test: distributions, job folders, AI programs, a clock, a location.

``fresh_id`` makes a job's id that no other test run on this machine makes;
``end`` ends a process a test started, with the processes under it, within a
deadline; ``programs`` adds AI programs to a store. Every test of the server
has a root of its own for the private folder, in place of the machine's /tmp
(``private_root``), so that no test makes, changes or leaves anything in the
folder the account's real servers use, and runs under the usual umask
(``umask``).
"""

import contextlib
import errno
import getpass
import grp
import hashlib
import itertools
import json
import os
import pwd
import shutil
import signal
import socket
import subprocess
import tempfile
import textwrap
import types
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

from typantic.server import ai, private
from typantic.server import jobs as jobs_module
from typantic.server.locations import Accepted
from typantic.server.script import direct
from typantic.server.states import Gone, Listed

GROUP = "tests.server.apps"
"""The entry-point group the made distributions register in."""

RECORD = {
    "format": 1,
    "id": "20261117-140509-3fa2",
    "run": 1,
    "key": "c41b6a0e-5d2f-4c8e-9a37-0f1d2e3b4a59",
    "by": None,
    "name": "holiday day 16",
    "project": "lab",
    "app": "imgtool",
    "words": ["resize"],
    "version": "1.2",
    "marks": [],
    "location": {
        "name": "gpu",
        "kind": "slurm",
        "partition": "gpu",
        "cpus": 8,
        "gpus": 1,
        "mem": "32G",
        "time_minutes": 120,
        "extra": ["--account=lab"],
    },
    "outputs": {"out": "/data/lab/2026-11-16/resized"},
    "launched": "2026-11-17T14:05:09Z",
    "scheduler_id": "98765",
    "state": {
        "name": "done",
        "message": "exit status 0; Slurm: COMPLETED",
        "at": "2026-11-17T14:21:38Z",
    },
}
"""The example job's record."""


@pytest.fixture(autouse=True)
def private_root():
    """A root of the test's own, in place of /tmp, for the private folder.

    It is made under /tmp, with a short name, so that a socket's path in it
    stays within the 107 bytes Linux takes; it is removed after the test, once
    what the test itself stood in for is put back. A server a test starts as a
    process of its own is handed it by the code the process runs.
    """
    root = Path(tempfile.mkdtemp(prefix="p", dir="/tmp"))
    with pytest.MonkeyPatch.context() as patched:
        patched.setattr(private, "ROOT", root)
        yield root
    shutil.rmtree(root, ignore_errors=True)


@pytest.fixture(autouse=True)
def umask():
    """The usual umask, 022, while a test of the server runs.

    A folder a test makes is then closed to other accounts' writes, as a
    store's folder must be, whatever umask the tests are run under.
    """
    before = os.umask(0o022)
    yield
    os.umask(before)


def grouped(patched, folder, name, *members, primary=True, account=True):
    """The lookups of the account and of a folder's group stood in; its group's id.

    The account is ``ana``, and its primary group is the folder's where
    ``primary``, else another. The folder's group is named ``name`` and lists
    ``members``; it cannot be looked up where ``name`` is None, nor can any
    other group. Without ``account`` the account cannot be looked up.
    """
    gid = folder.stat().st_gid

    def getpwuid(uid):
        if not account:
            raise KeyError(uid)
        primary_gid = gid if primary else gid + 1
        return pwd.struct_passwd(
            ("ana", "x", uid, primary_gid, "", "/home/ana", "/bin/sh")
        )

    def getgrgid(asked):
        if name is None or asked != gid:
            raise KeyError(asked)
        return grp.struct_group((name, "x", gid, list(members)))

    patched.setattr(pwd, "getpwuid", getpwuid)
    patched.setattr(grp, "getgrgid", getgrgid)
    return gid


def owned_by_another(patched, *paths):
    """Make paths another account's, as their own status shows them; its name.

    The tests run as one account: ``os.lstat`` is stood in, so that each path
    named shows the account's number plus one as its owner, and is otherwise as
    it is. What follows a link, as ``os.stat``, sees the paths as they are.
    """
    real = os.lstat
    other = os.getuid() + 1
    named = {os.fspath(path) for path in paths}

    def lstat(path, *arguments, **keywords):
        found = real(path, *arguments, **keywords)
        if os.fspath(path) not in named:
            return found
        return os.stat_result((*found[:4], other, *found[5:10]))

    patched.setattr(os, "lstat", lstat)
    try:
        return pwd.getpwuid(other).pw_name
    except KeyError:
        return f"uid {other}"


def held_by_another(patched, *files):
    """Make files another account's, as a descriptor of them shows; its name.

    The tests run as one account: ``os.fstat`` is stood in, so that a
    descriptor of one of the files named (known by its device and number)
    shows the account's number plus one as its owner, and is otherwise as it
    is.
    """
    real = os.fstat
    other = os.getuid() + 1
    named = {(found.st_dev, found.st_ino) for found in map(os.stat, files)}

    def fstat(descriptor):
        found = real(descriptor)
        if (found.st_dev, found.st_ino) not in named:
            return found
        return os.stat_result((*found[:4], other, *found[5:10]))

    patched.setattr(os, "fstat", fstat)
    try:
        return pwd.getpwuid(other).pw_name
    except KeyError:
        return f"uid {other}"


def unreadable(patched, folder, mode):
    """Make a folder unreadable to the account, as ``mode`` makes it to one not root.

    Root reads and passes through every folder whatever its mode, so the calls
    the system would refuse are stood in, each refusal ``EACCES`` as the
    system's. Without the owner's bit to read (0400) the folder is not opened
    but for its path alone (``O_PATH``); without the owner's bit to pass
    through (0100) nothing in it is looked up or opened either, by a descriptor
    of the folder or by a path below it (``os.stat``, ``os.lstat``,
    ``os.open``).
    """
    refusing = _Refusing(folder, mode)
    patched.setattr(os, "open", refusing.open)
    patched.setattr(os, "stat", refusing.stat)
    patched.setattr(os, "lstat", refusing.lstat)


class _Refusing:
    """The system's calls, refusing what a folder's mode refuses (``unreadable``)."""

    def __init__(self, folder, mode):
        self.folder = Path(folder)
        self.mode = mode
        self.real = types.SimpleNamespace(open=os.open, stat=os.stat, lstat=os.lstat)
        self.own = self.folder.stat()

    def inside(self, path, at):
        """Whether a lookup reaches into the folder, which it may not pass through."""
        if self.mode & 0o100 or isinstance(path, int):
            return False
        if at is not None and not Path(path).is_absolute():
            return os.path.samestat(os.fstat(at), self.own)
        named = Path(os.path.normpath(Path(path).absolute()))
        return self.folder in named.parents

    def itself(self, path, flags, at):
        """Whether an open opens the folder for reading, which it may not read."""
        if self.mode & 0o400 or flags & getattr(os, "O_PATH", 0):
            return False
        follow = not flags & os.O_NOFOLLOW
        try:
            found = self.real.stat(path, dir_fd=at, follow_symlinks=follow)
        except OSError:
            return False
        return os.path.samestat(found, self.own)

    def open(self, path, flags, *rest, dir_fd=None, **keywords):
        if self.inside(path, dir_fd) or self.itself(path, flags, dir_fd):
            raise _refused()
        return self.real.open(path, flags, *rest, dir_fd=dir_fd, **keywords)

    def stat(self, path, *, dir_fd=None, **keywords):
        if self.inside(path, dir_fd):
            raise _refused()
        return self.real.stat(path, dir_fd=dir_fd, **keywords)

    def lstat(self, path, *, dir_fd=None):
        if self.inside(path, dir_fd):
            raise _refused()
        return self.real.lstat(path, dir_fd=dir_fd)


def _refused():
    """What the system raises for a lookup or an open the account may not make."""
    return PermissionError(errno.EACCES, os.strerror(errno.EACCES))


OPENED = ("another account's", "open to others", "open to another group")
"""The ways a store's folder itself is one another account can replace."""

FURTHER = (
    "another account's link further on",
    "another account's link, named relatively",
)
"""The ways another account's link stands behind a link of the account's own."""

REPLACEABLE = (*OPENED, "another account's link", *FURTHER, "another account's entry")
"""The ways a store is one another account can replace, or has written."""


def replaceable(patched, folder, why):
    """Make a store one another account can replace, or has written; why it is refused.

    The tests run as one account: for a folder of another account, the account
    is given another number. A folder open to another group has mode 0775 and
    a group ``lab`` that is not the account's own. Another account's link
    stands at the store's name, and leads to the folder, moved beside it; or
    it stands beside the folder too, and a link of the account's own at the
    store's name leads to it, by its full path or by a text that climbs out of
    the folder above and back (``FURTHER``). Another account's entry is the
    store's ``ai.json``, written where it is missing.
    """
    if why in {"another account's link", *FURTHER}:
        moved = folder.with_name(f"{folder.name}-real")
        folder.rename(moved)
        if why == "another account's link":
            folder.symlink_to(moved)
            owner = owned_by_another(patched, folder)
            return f"{folder} is a link that belongs to {owner}"
        theirs = folder.with_name(f"{folder.name}-link")
        theirs.symlink_to(moved)
        if why == FURTHER[0]:
            folder.symlink_to(theirs)
            reached = theirs
        else:
            climbed = Path("..") / folder.parent.name / theirs.name
            folder.symlink_to(climbed)
            reached = folder.parent / climbed
        owner = owned_by_another(patched, reached)
        return f"{reached} is a link that belongs to {owner}"
    if why == "another account's entry":
        entry = folder / "ai.json"
        if not entry.exists():
            entry.write_text("{}", encoding="utf-8")
        owner = owned_by_another(patched, entry)
        return f"{entry} belongs to {owner}; move it away"
    if why == "another account's":
        owner = pwd.getpwuid(os.getuid()).pw_name
        patched.setattr(private, "uid", lambda: os.getuid() + 1)
        return f"{folder} belongs to {owner}"
    if why == "open to others":
        folder.chmod(0o777)
        opened = "mode 0777"
    else:
        folder.chmod(0o775)
        grouped(patched, folder, "lab")
        opened = "mode 0775, group lab"
    return (
        f"{folder} can be written by other accounts ({opened}); close it to them: "
        f"chmod 700 {folder}"
    )


LEFT = ("nothing", "a file", "a link of the account's own that leads nowhere")
"""What can stand at a store's name once the folder just made there is gone."""


def taken_away(folder, left):
    """Remove a folder just made, and leave ``left`` at its name (``LEFT``)."""
    folder.rmdir()
    if left == "a file":
        folder.write_text("", encoding="utf-8")
    elif left != "nothing":
        folder.symlink_to(folder.with_name(f"{folder.name}-gone"))


def gone(store):
    """The sentence of a store whose name holds no folder once it was made."""
    return (
        f"{store} was removed or replaced while it was being made; run the command "
        "again"
    )


NAMELESS = (
    OSError("No username set in the environment"),
    KeyError("getpwuid(): uid not found: 4242"),
)
"""What ``getpass.getuser`` raises for an account without a name, as Python 3.13
and newer raise it, and as 3.12 does."""


def nameless(patched, raised):
    """The account given no name: ``getpass.getuser`` raises one of ``NAMELESS``."""

    def getuser():
        raise raised

    patched.setattr(getpass, "getuser", getuser)


CLOSED = (0o700, 0o755, 0o775)
"""Modes of a store's folder that is taken; at 0775 its group is the account's."""


def closed(patched, folder, mode):
    """Give a store's folder a mode it is taken with, its group the account's own."""
    folder.chmod(mode)
    if mode & 0o020:
        grouped(patched, folder, "ana")


def refuse_sockets(patched, number):
    """The private file's sockets refused by the system, with an error's number.

    Only the module of the private file is handed the stand-in, so that every
    other socket of the process is made as before.
    """

    def made(*_arguments):
        raise OSError(number, os.strerror(number))

    stood_in = types.SimpleNamespace(
        AF_UNIX=socket.AF_UNIX, SOCK_STREAM=socket.SOCK_STREAM, socket=made
    )
    patched.setattr(private, "socket", stood_in)


def programs(store, *names, per_minute=100, at_once=100):
    """Add AI programs to a store, by default with limits no test meets by chance.

    Each name has a tag of its own, the same at every add (``tag_of``).
    """
    for name in names:
        ai.add(
            store,
            name,
            per_minute=per_minute,
            at_once=at_once,
            today=date(2026, 11, 17),
            tag=tag_of(name),
        )


def tag_of(name):
    """The tag ``programs`` gives a name: 16 hex digits of its SHA-256."""
    return hashlib.sha256(name.encode()).hexdigest()[:16]


FRESH = datetime(2001, 1, 1, tzinfo=UTC)
"""The time the dates and times of fresh ids count from."""

_fresh = itertools.count(1)


def fresh_id():
    """A job's id that no other test run on this machine makes, new at each call.

    A run location finds a job's script in ``ps`` by its id, whatever folder it
    is in, so a test whose job's script runs, or whose job a real location looks
    for, takes its id from here. It has the form of a job's id,
    ``YYYYMMDD-HHMMSS-xxxx``: the date and time are as many seconds after
    ``FRESH`` as this process's id, and the last part counts the ids it made. A
    server stamps an id with the time of its launch, never one in 2001.
    """
    stamp = FRESH + timedelta(seconds=os.getpid())
    return f"{stamp:%Y%m%d-%H%M%S}-{next(_fresh):04x}"


def end(process, seconds=30.0):
    """End a process a test started, with its process group, and reap it.

    KILL goes to the group the process leads, to the process itself, and to
    every process ``ps`` lists under it while it runs, so a process that leads no
    group ends with what it started. Waiting for it raises
    ``subprocess.TimeoutExpired`` after the seconds given.
    """
    under = descendants(process.pid) if process.poll() is None else []
    with contextlib.suppress(ProcessLookupError):
        os.killpg(process.pid, signal.SIGKILL)
    process.kill()
    for pid in under:
        with contextlib.suppress(ProcessLookupError):
            os.kill(pid, signal.SIGKILL)
    process.wait(timeout=seconds)


def descendants(pid):
    """The pids of the processes under a process, at any depth, as ``ps`` lists."""
    listed = subprocess.run(
        ["ps", "-A", "-o", "pid=,ppid="],  # noqa: S607 - the system's ps, no shell
        capture_output=True,
        text=True,
        check=True,
    )
    children = {}
    for line in listed.stdout.splitlines():
        child, parent = (int(number) for number in line.split())
        children.setdefault(parent, []).append(child)
    found = []
    waiting = [pid]
    while waiting:
        under = children.get(waiting.pop(), [])
        found += under
        waiting += under
    return found


def alive(pid):
    """Whether a process runs: it is there, and has not ended unreaped."""
    seen = subprocess.run(  # noqa: S603 - the system's ps, no shell
        ["ps", "-o", "stat=", "-p", str(pid)],  # noqa: S607
        capture_output=True,
        text=True,
        check=False,
    ).stdout.strip()
    return bool(seen) and not seen.startswith("Z")


@pytest.fixture
def job():
    """Make a job's folder by hand, as a launch would leave it.

    ``job(jobs, id, **fields)`` makes ``jobs/<id>/`` with a ``job.json`` that
    holds ``RECORD`` with that id, the key ``key-<id>`` and the fields given,
    and returns the folder.
    """

    def make(jobs, job_id, **fields):
        folder = jobs / job_id
        folder.mkdir(parents=True)
        record = {**RECORD, "id": job_id, "key": f"key-{job_id}", **fields}
        (folder / "job.json").write_text(json.dumps(record), encoding="utf-8")
        return folder

    return make


@pytest.fixture
def site(tmp_path, monkeypatch):
    """Install a distribution into a folder put first on ``sys.path``.

    ``site(dist, {name: script})`` writes ``<dist>-<version>.dist-info`` with
    its METADATA, an entry point per name in ``GROUP``, and a RECORD naming
    ``../bin/<name>`` for each script that is not None; each script is written
    there, executable, from its text. ``record=False`` writes no RECORD.
    """
    root = tmp_path / "site"
    root.mkdir()
    bin_folder = tmp_path / "bin"
    bin_folder.mkdir(exist_ok=True)
    monkeypatch.syspath_prepend(str(root))

    def install(dist, scripts, *, version="1.0", record=True, mode=0o755):
        info = root / f"{dist}-{version}.dist-info"
        info.mkdir()
        (info / "METADATA").write_text(
            f"Metadata-Version: 2.1\nName: {dist}\nVersion: {version}\n",
            encoding="utf-8",
        )
        lines = "".join(f"{name} = {dist}:app\n" for name in scripts)
        (info / "entry_points.txt").write_text(f"[{GROUP}]\n{lines}", encoding="utf-8")
        listed = []
        for name, text in scripts.items():
            if text is None:
                continue
            program = bin_folder / name
            program.write_text(textwrap.dedent(text).lstrip(), encoding="utf-8")
            program.chmod(mode)
            listed.append(f"../bin/{name},,\n")
        if record:
            (info / "RECORD").write_text("".join(listed), encoding="utf-8")
        return bin_folder

    return install


NOTICE = {
    "path": ["quality"],
    "control": ["format"],
    "message": (
        'quality is dropped: it counts only when format is "jpeg", and format is "png"'
    ),
}
"""A notice of a tool's check: a value dropped by the setting it depends on."""


@pytest.fixture
def noticing(monkeypatch):
    """The tool's check takes what was given, with one notice."""

    def check(program, words, given):
        return {"ok": True, "notices": [NOTICE]}

    monkeypatch.setattr(jobs_module, "check", check)


START = datetime(2026, 11, 17, 14, 5, 9, tzinfo=UTC)
"""When a test's clock starts: the first launch of the example job."""


class Clock:
    """A clock a test moves by hand."""

    def __init__(self):
        self.now = START

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += timedelta(seconds=seconds)


class Fake:
    """A run location that runs nothing: it answers what the test sets.

    As the real kinds do, it fails a stop sent to a job it does not list and a
    word asked of a job without a scheduler's id.
    """

    def __init__(self, jobs, *, interval=0.0, wait=2.0):
        self.jobs = jobs
        self.interval = interval
        self.wait = wait
        self.outcome = Accepted(None)
        self.started = []
        self.asked = []
        self.present = {}
        self.silent = False
        self.signals = []
        self.taken = True
        self.said = None
        self.reaped = 0
        self.during = None

    def parts(self, record, settings, tool, roots):
        return direct(self.jobs / record.id, tool.program, record.words)

    def start(self, folder, record):
        self.started.append((folder, record))
        return self.outcome

    def observe(self, records):
        self.asked.append([record.id for record in records])
        if self.during is not None:
            self.during()
        if self.silent:
            return {"fake": None}
        return {
            "fake": {
                record.id: self.present.get(record.id, Gone(None)) for record in records
            }
        }

    def signal(self, record, listed, name):
        if not isinstance(listed, Listed):
            raise TypeError(f"{name} sent to a job that is not listed: {listed}")
        self.signals.append((record.id, name))
        return self.taken

    def word(self, record):
        if record.scheduler_id is None:
            raise TypeError(f"a word asked of {record.id}, which has no scheduler id")
        return self.said

    def reap(self):
        self.reaped += 1
