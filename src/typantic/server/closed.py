"""What is closed to AI programs: the places no tool of theirs lists, reads or writes.

A place is closed by what it is, its device and inode, never by how a path
spells it: a link, ``..``, another spelling or another letter case of a closed
folder is that folder. The places' identities are taken when the rule is made,
at the server's start, and each place is looked up again at each call, so that
a key folder made later is closed and one renamed keeps its identity; a place
that is not there is passed over.

What a call asks for is walked one part at a time (``walk``), without
following a link inside a closed place or climbing out of one with ``..``, and
then judged on what was opened (``opened``): its real path's folder is opened,
each folder above it is reached from that one by ``..`` up to the machine's
root, and the name is opened inside the opened folder without following a link
and without blocking. Where any of them is a closed place, it is refused,
unless a place the rule opens (``Rule.opening``) lies between it and the
closed place: ``/run/media`` inside ``/run``, and a job's own folder inside
the store for the tools that read a job's files. A dangling link at a closed
path keeps its own identity as closed. Where the path is not there or cannot
be opened, the nearest entry on it that is there is judged so first
(``below``): a path below a closed place answers as closed whether its name is
there or not. A folder that may be passed through but not read is opened for
its path alone where the system offers that (``O_PATH``); else it, and each
folder above it, is taken by the status of its path. An entry of a folder
listed that is a link is walked to where it leads and judged there
(``reached``).

Closed always: ``/proc``, ``/sys``, ``/dev`` and ``/run``; the server's store and
the default store; the folder of the server's private file; and a regular file
the server's standard output or standard error goes to at its start. Closed by
default: under the account's home folder, the one ``HOME`` names and the one its
entry names, the folders and files where keys and sign-ins are kept, and where
AI clients keep the addresses given to them; the same under
``XDG_CONFIG_HOME`` for those that lie in ``.config``, and under
``XDG_CACHE_HOME`` for those that lie in ``.cache``; and the files and folders
the variables of ``NAMED_BY`` name.

The rule holds for AI programs alone: the person's page lists and reads as the
account does. An AI program's launch is judged by its output paths
(``refuse_outputs``) before its tool is asked: the paths the walk of
``overwrite`` finds, and nothing it does not see.
"""

import contextlib
import errno
import os
import pwd
import stat
from collections import deque
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Final, NamedTuple

from .._names import STORE
from ..description import Description
from . import overwrite, private
from .tools import Refusal

type Identity = tuple[int, int]
"""What a file or folder is: its device and its inode."""

CLOSED: Final = "{} is closed to AI programs: {}"
"""Why what lies in a closed place is refused to an AI program: the path asked,
then where and why."""

KEYS: Final = (
    ".ssh",
    ".gnupg",
    ".aws",
    ".kube",
    ".docker",
    ".netrc",
    ".git-credentials",
    ".npmrc",
    ".pypirc",
    ".config/gh",
    ".config/gcloud",
    ".config/containers",
    ".config/rclone",
    ".config/Ultralytics",
    ".apptainer",
    ".singularity",
    ".cache/huggingface",
)
"""Where under a home folder keys and sign-ins are kept."""

CLIENTS: Final = (
    ".claude",
    ".claude.json",
    ".codex",
    ".copilot",
    ".cursor",
    ".gemini",
    ".vscode-server",
    ".config/Claude",
    ".config/Code",
    "Library/Application Support/Claude",
    "Library/Application Support/Code",
)
"""Where under a home folder AI clients keep the addresses given to them."""

NAMED_BY: Final = (
    "DOCKER_CONFIG",
    "KUBECONFIG",
    "REGISTRY_AUTH_FILE",
    "AWS_SHARED_CREDENTIALS_FILE",
    "AWS_CONFIG_FILE",
    "GNUPGHOME",
    "NETRC",
    "GOOGLE_APPLICATION_CREDENTIALS",
    "HF_HOME",
    "HF_TOKEN_PATH",
    "CLAUDE_CONFIG_DIR",
    "CODEX_HOME",
    "GH_CONFIG_DIR",
    "CLOUDSDK_CONFIG",
    "RCLONE_CONFIG",
)
"""The variables that name a file or folder of keys and sign-ins; ``KUBECONFIG``
may name several, as a path list."""

PATH_LIST: Final = frozenset({"KUBECONFIG"})
"""The variables of ``NAMED_BY`` whose value is split on ``os.pathsep``."""

CONFIG: Final = ".config/"
"""The folder of ``KEYS`` and ``CLIENTS`` that ``XDG_CONFIG_HOME`` moves."""

CACHE: Final = ".cache/"
"""The folder of ``KEYS`` and ``CLIENTS`` that ``XDG_CACHE_HOME`` moves."""

MOVED: Final = (("XDG_CONFIG_HOME", CONFIG), ("XDG_CACHE_HOME", CACHE))
"""Each variable that moves a folder of a home, and the folder it moves."""

SYSTEM: Final = (
    ("/proc", "holds what every process holds, its environment and memory too"),
    ("/sys", "holds the kernel's own settings"),
    ("/dev", "holds the machine's devices"),
    ("/run", "holds the running system's sockets and state"),
)
"""The machine's own folders, closed always, and why."""

MEDIA: Final = Path("/run/media")
"""Where removable disks appear: open, though it lies inside ``/run``."""

JOBS: Final = (
    "holds the server's jobs; list_job_files and read_job_file read a job's files"
)
PROJECTS: Final = "holds the server's projects"
STORED: Final = "is the server's store"
DEFAULT: Final = "is the default store"
PRIVATE: Final = "holds the server's private file"
OUTPUT: Final = (
    "it is the file the server's output goes to, which holds the login address "
    "and every AI program's address"
)
KEPT: Final = "holds the account's keys and sign-ins"
ADDRESSES: Final = "holds an AI client's addresses, each with its program's key"

CLIMBS: Final = "climbs out of the job's folder"
"""Why a relative output path that climbs out of the job's folder is refused."""

ITSELF: Final = "is the job's folder itself, which holds the job's own record"
"""Why an output path that comes to the job's folder itself is refused."""

OWN: Final = "is one of the job's own files"
"""Why an output path that names ``job.*`` at the top of the job's folder, in
either letter case, is refused."""

OWN_FILES: Final = "job."
"""How the job's own files' names begin, compared in either letter case."""

UNFOLLOWED: Final = "cannot be followed to where it lies"
"""Why an output path whose links cannot be followed is refused."""

UNREAD: Final = (
    "the server cannot read this output's value as a path, so it cannot tell "
    "where the job would write"
)
"""Why an output setting whose value is neither a text nor a list of texts is
refused to an AI program."""

BEHIND: Final = (
    "holds $PWD behind the path's start, which a tool reads as the job's "
    "folder; write the path out"
)
"""Why an output path that holds ``$PWD`` anywhere but at its start is refused."""

READ: Final = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
"""How a file or folder is opened to be read: no link at its name followed, and
no wait for a pipe's writer."""

_PASSED: int | None = getattr(os, "O_PATH", None)
"""How a folder is opened for its path alone, to pass through it, where the
system offers that; None where it does not."""

LINKS: Final = 40
"""The most symbolic links a walk follows before refusing the path as a loop."""


class Place(NamedTuple):
    """A place closed to AI programs.

    Attributes:
        path: Where it is, looked up at each call; None for a place known by
            its identity alone.
        why: What it is, as a refusal says it after its path.
        identity: What it was when the rule was made; None where it was not
            there.
    """

    path: Path | None
    why: str
    identity: Identity | None = None

    def said(self) -> str:
        """Where and why, as a refusal says it after the path asked."""
        return self.why if self.path is None else f"{self.path} {self.why}"


class Rule:
    """The places closed to AI programs, and the places open inside them."""

    def __init__(self, places: Sequence[Place], *, opened: Sequence[Path] = ()) -> None:
        """Take each place's identity now, where it is there, and the open places."""
        self.places = tuple(
            place
            if place.path is None
            else place._replace(identity=_place_identity(place.path))
            for place in places
        )
        self.opened = tuple(opened)

    def opening(self, folder: Path) -> "Rule":
        """This rule, with one more folder open inside its closed places."""
        made = Rule([])
        made.places = self.places
        made.opened = (*self.opened, folder)
        return made

    def _shut(self) -> dict[Identity, Place]:
        """The currently closed places by identity."""
        shut: dict[Identity, Place] = {}
        for place in self.places:
            now = None if place.path is None else _place_identity(place.path)
            for here in (place.identity, now):
                if here is not None:
                    shut.setdefault(here, place)
        return shut

    def closing(self, chain: Sequence[Identity]) -> Place | None:
        """The closed place that what a chain of identities names lies in.

        ``chain`` holds it, then each folder above it, the nearest first. None
        where it lies in none, or where an open place comes first.
        """
        shut = self._shut()
        opened = {here for path in self.opened if (here := _identity(path))}
        for here in chain:
            if here in shut:
                return shut[here]
            if here in opened:
                return None
        return None

    def closed_identities(self) -> frozenset[Identity]:
        """The identities currently closed by this rule, for a folder listing."""
        return frozenset(self._shut())

    def naming(self, folder: Identity, parts: Sequence[str]) -> Place | None:
        """The closed place that parts not there yet inside a folder would be.

        Each place is taken from the nearest folder above it that is there, by
        the names below that folder, in either letter case. None where the
        parts would be none.
        """
        folded = tuple(part.casefold() for part in parts)
        for place in self.places:
            if place.path is None:
                continue
            unmade = _unmade(place.path)
            if unmade[0] == folder and folded[: len(unmade[1])] == unmade[1]:
                return place
        return None


class Opened(NamedTuple):
    """What lies at a path, opened: its descriptor and its status.

    ``descriptor`` is None for what is neither a folder nor a regular file,
    which is not opened; whoever is handed one closes it.
    """

    descriptor: int | None
    info: os.stat_result


class Walked(NamedTuple):
    """What walking an absolute path one part at a time reached.

    Attributes:
        real: The resolved real path of the nearest existing entry on the path.
        chain: The identities of ``real`` and of each folder above it, the
            nearest first.
        missing: Names below ``real`` that are not there yet.
    """

    real: Path
    chain: list[Identity]
    missing: list[str]


def at_start(store: Path, *, streams: Sequence[int] = (1, 2)) -> Rule:
    """The places closed to AI programs for a server of a store, taken now.

    ``streams`` are the descriptors whose regular file, where one is, holds
    what the server prints. An account whose home folder cannot be told has
    no default store. The store's ``jobs`` and ``projects`` are places of
    their own, so that each is closed where it lies, also as a link of the
    account's own to a folder outside the store.
    """
    homes = _homes()
    places = [
        *(Place(Path(path), why) for path, why in SYSTEM),
        Place(store / "jobs", JOBS),
        Place(store / "projects", PROJECTS),
        Place(store, STORED),
        *(Place(home / STORE, DEFAULT) for home in homes),
        Place(private.folder(), PRIVATE),
        *_streams(streams),
        *_kept(homes),
    ]
    return Rule(places, opened=[MEDIA])


def _streams(streams: Sequence[int]) -> Iterator[Place]:
    """The regular files the descriptors write into, by their identity."""
    for stream in streams:
        try:
            info = os.fstat(stream)
        except OSError:
            continue
        if stat.S_ISREG(info.st_mode):
            yield Place(None, OUTPUT, (info.st_dev, info.st_ino))


def _normal(path: Path) -> Path:
    """An absolute, lexically normalised path, without following links."""
    return Path(os.path.normpath(path.absolute()))


def _homes() -> list[Path]:
    """The account's home folders: ``HOME`` where set, and its entry's."""
    homes: list[Path] = []
    if named_home := os.environ.get("HOME"):
        homes.append(_normal(Path(named_home)))
    with contextlib.suppress(KeyError):
        if pw_dir := pwd.getpwuid(os.getuid()).pw_dir:
            homes.append(_normal(Path(pw_dir)))
    return list(dict.fromkeys(homes))


def _kept(homes: Sequence[Path]) -> Iterator[Place]:
    """Where the account keeps keys, sign-ins and AI clients' addresses."""
    for home in homes:
        yield from (Place(home / name, KEPT) for name in KEYS)
        yield from (Place(home / name, ADDRESSES) for name in CLIENTS)
    for variable, moved in MOVED:
        if not (base := os.environ.get(variable)):
            continue
        root = _normal(Path(base))
        for names, why in ((KEYS, KEPT), (CLIENTS, ADDRESSES)):
            yield from (
                Place(root / name.removeprefix(moved), why)
                for name in names
                if name.startswith(moved)
            )
    for variable in NAMED_BY:
        raw = os.environ.get(variable, "")
        values = raw.split(os.pathsep) if variable in PATH_LIST else [raw]
        for named in values:
            if named:
                yield Place(
                    _normal(Path(os.path.expanduser(named))),  # noqa: PTH111 - an unknown account's ~ is left as it is
                    f"{KEPT}, as {variable} names it",
                )


def refusal(shown: str, place: Place) -> Refusal:
    """The refusal of what lies in a closed place, named as asked (403)."""
    return Refusal(403, CLOSED.format(shown, place.said()))


def opened(
    real: Path,
    shown: str,
    rule: Rule | None,
    *,
    within: Identity | None = None,
) -> Opened:
    """What lies at a real path, opened, and judged by a rule on what was opened.

    Each ancestor folder and the leaf are opened without following a link, and
    without blocking; anything that is neither a folder nor a regular file is
    not opened. A link found on the way or at the name is refused as a loop of
    links is. What is not there, or cannot be opened, is judged by the nearest
    entry on its path that is there (``below``) first. Without a rule nothing
    is closed. With ``within``, the opened entry must still lie at or under
    that place's identity.

    Raises:
        Refusal: It is not there (404), outside ``within`` (404), cannot be
            opened (403), or lies in a place the rule closes (403).
    """
    try:
        descriptor, info, chain = _opened(real)
    except OSError as error:
        place = None if rule is None else below(rule, real)
        if place is not None:
            raise refusal(shown, place) from None
        if isinstance(error, (FileNotFoundError, NotADirectoryError)):
            raise Refusal(404, f"{shown} is not there") from None
        raise Refusal(403, f"{shown} cannot be read: {error.strerror}") from None
    refused: Refusal | None = None
    place = None if rule is None else rule.closing(chain)
    if place is not None:
        refused = refusal(shown, place)
    elif within is not None and within not in chain:
        refused = Refusal(404, f"{shown} is outside the place")
    if refused is not None:
        if descriptor is not None:
            os.close(descriptor)
        raise refused
    return Opened(descriptor, info)


def below(rule: Rule, real: Path) -> Place | None:
    """The closed place the nearest entry on a real path that is there lies in.

    The entry nearest to the path's end that is there, a link at it not
    followed, is judged by the identities of it and of each folder above it.
    None where it lies in none, and where it cannot be looked at.
    """
    entry, _ = _nearest(real)
    try:
        return rule.closing(_located(entry))
    except OSError:
        return None


def _opened(real: Path) -> tuple[int | None, os.stat_result, list[Identity]]:
    """What lies at a real path, opened, and the identities of it and above it.

    Raises:
        OSError: What the system refuses.
    """
    if real.parent == real:
        descriptor = os.open(real, READ | os.O_DIRECTORY)
        try:
            return descriptor, os.fstat(descriptor), ancestors(descriptor, real)
        except BaseException:
            os.close(descriptor)
            raise
    folder = _folder(real.parent)
    try:
        chain = ancestors(folder, real.parent)
        named = real if folder is None else real.name
        info = os.stat(named, dir_fd=folder, follow_symlinks=False)
        if stat.S_ISLNK(info.st_mode):
            raise OSError(errno.ELOOP, os.strerror(errno.ELOOP))
        if not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)):
            return None, info, [_own(info), *chain]
        descriptor = os.open(named, READ, dir_fd=folder)
        try:
            info = os.fstat(descriptor)
        except BaseException:
            os.close(descriptor)
            raise
        return descriptor, info, [_own(info), *chain]
    finally:
        if folder is not None:
            os.close(folder)


def _folder(parent: Path) -> int | None:
    """Open ``parent`` from the machine's root without following any link."""
    current = Path("/")
    fd = passing(current)
    try:
        for part in parent.parts[1:]:
            current = current / part
            try:
                child = (
                    passing(current, follow=False)
                    if fd is None
                    else passing(part, fd, follow=False)
                )
            except NotADirectoryError:
                _refuse_link(current if fd is None else part, fd)
                raise
            if fd is not None:
                os.close(fd)
                fd = None
            fd = child
    except BaseException:
        if fd is not None:
            os.close(fd)
        raise
    return fd


def _refuse_link(target: Path | str, at: int | None) -> None:
    """Raise ``ELOOP`` when ``target`` is a symbolic link."""
    if stat.S_ISLNK(os.stat(target, dir_fd=at, follow_symlinks=False).st_mode):
        raise OSError(errno.ELOOP, os.strerror(errno.ELOOP))


def walk(
    rule: Rule, path: Path, *, named: bool = False
) -> Walked | Place | OSError | ValueError:
    """Walk an absolute path one part at a time, judged by a rule at each step.

    No link inside a closed place, nor one that is a dangling closed place or
    would name one where ``named`` is true, is followed; nor does ``..`` climb
    out of a closed place. A missing or unreadable entry inside a closed place
    answers as closed. At most ``LINKS`` links are followed.
    """
    walker = _Walker(rule, named=named)
    try:
        return walker.run(path)
    finally:
        walker.close()


def reached(rule: Rule, link: Path, info: os.stat_result) -> bool:
    """Whether what a link leads to is open to a rule.

    ``info`` is the status taken through the link. The link is walked one part
    at a time without passing through a closed place, and what lies there must
    exist, be what ``info`` names and lie in no place the rule closes; a link
    that cannot be followed is not reached.
    """
    found = walk(rule, link)
    return (
        isinstance(found, Walked) and not found.missing and found.chain[0] == _own(info)
    )


def _parts(raw: str) -> list[str]:
    """The meaningful parts of a slash-separated path, without empty parts or ``.``."""
    return [part for part in raw.split("/") if part and part != "."]


def _collapsed(parts: Sequence[str]) -> list[str]:
    """Collapse ``name/..`` pairs inside remaining relative parts."""
    kept: list[str] = []
    for part in parts:
        if part == ".." and kept and kept[-1] != "..":
            kept.pop()
        else:
            kept.append(part)
    return kept


class _Walker:
    """One walk of an absolute path, holding an open descriptor for its folder."""

    def __init__(self, rule: Rule, *, named: bool) -> None:
        """Start at no folder; ``run`` moves to the machine's root."""
        self.rule = rule
        self.named = named
        self.fd: int | None = None
        self.current = Path("/")
        self.chain: list[Identity] = []
        self.missing: list[str] = []
        self.pending: deque[str] = deque()
        self.links = 0

    def close(self) -> None:
        """Close the open folder descriptor, if any."""
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None

    def run(self, path: Path) -> Walked | Place | OSError | ValueError:
        """Walk ``path`` from the machine's root to its end."""
        try:
            self._root()
            self.pending = deque(_parts(str(path)))
            while self.pending:
                stop = self._step(self.pending.popleft())
                if stop is not None:
                    return stop
        except OSError as error:
            if (place := self.rule.closing(self.chain)) is not None:
                return place
            return error
        place = self.rule.closing(self.chain)
        if place is None and self.named and self.missing:
            place = self.rule.naming(self.chain[0], self.missing)
        if place is not None:
            return place
        return Walked(self.current, self.chain, self.missing)

    def _root(self) -> None:
        """Move to the machine's root."""
        self.close()
        self.current = Path("/")
        self.fd = passing(self.current)
        self.chain = ancestors(self.fd, self.current)

    def _stat(self, part: str, *, follow: bool = False) -> os.stat_result:
        """Status of one entry in the current folder."""
        if self.fd is None:
            return (self.current / part).stat(follow_symlinks=follow)
        return os.stat(part, dir_fd=self.fd, follow_symlinks=follow)

    def _dangling(self, part: str) -> bool:
        """Whether a link in the current folder cannot be followed to a target."""
        try:
            self._stat(part, follow=True)
        except OSError:
            return True
        return False

    def _readlink(self, part: str) -> str:
        """Target of a symbolic link in the current folder."""
        if self.fd is None:
            return str((self.current / part).readlink())
        return os.readlink(part, dir_fd=self.fd)

    def _step(self, part: str) -> Place | ValueError | None:
        """Advance one path part; return a place or error to stop early."""
        if "\x00" in part:
            msg = "embedded null byte"
            return self.rule.closing(self.chain) or ValueError(msg)
        if self.missing:
            if part == "..":
                self.missing.pop()
            else:
                self.missing.append(part)
            return None
        if part == "..":
            return self._up()
        return self._visit(part)

    def _up(self) -> Place | None:
        """Climb one folder up; refuse to climb out of a closed place."""
        if (place := self.rule.closing(self.chain)) is not None:
            return place
        if self.current.parent == self.current:
            return None
        above = self.current.parent
        opened_up = passing(above) if self.fd is None else passing("..", self.fd)
        self.close()
        self.fd = opened_up
        self.current = above
        self.chain = ancestors(self.fd, self.current)
        return None

    def _visit(self, part: str) -> Place | None:
        """Look up one entry in the current folder and follow, enter or finish it."""
        try:
            info = self._stat(part)
        except FileNotFoundError:
            if (place := self.rule.closing(self.chain)) is not None:
                return place
            self.missing.append(part)
            return None
        if stat.S_ISLNK(info.st_mode):
            return self._follow(part, info)
        if stat.S_ISDIR(info.st_mode) and self.pending:
            self._enter(part, info)
            return None
        self.current = self.current / part
        self.chain = [_own(info), *self.chain]
        if self.pending:
            raise NotADirectoryError(errno.ENOTDIR, os.strerror(errno.ENOTDIR))
        return None

    def _enter(self, part: str, info: os.stat_result) -> None:
        """Step into a directory entry without following a link."""
        self.chain = [_own(info), *self.chain]
        self.current = self.current / part
        child = (
            passing(self.current, follow=False)
            if self.fd is None
            else passing(part, self.fd, follow=False)
        )
        self.close()
        self.fd = child
        if child is not None:
            self.chain[0] = _own(os.fstat(child))

    def _follow(self, part: str, info: os.stat_result) -> Place | None:
        """Follow a link where it is open and within ``LINKS``; else its place."""
        place = self.rule.closing([_own(info), *self.chain])
        if place is None and self.named and self._dangling(part):
            place = self.rule.naming(self.chain[0], _collapsed([part, *self.pending]))
        if place is not None:
            return place
        self.links += 1
        if self.links > LINKS:
            raise OSError(errno.ELOOP, os.strerror(errno.ELOOP))
        target = self._readlink(part)
        if target.startswith("/"):
            self._root()
        self.pending.extendleft(reversed(_parts(target)))
        return None


def _located(entry: Path) -> list[Identity]:
    """The identities of what lies at a real path and of each folder above it.

    Nothing is opened but the folders passed through.

    Raises:
        OSError: What the system refuses.
    """
    if entry.parent == entry:
        return [_own(entry.stat())]
    folder = passing(entry.parent)
    try:
        chain = ancestors(folder, entry.parent)
        named = entry if folder is None else entry.name
        return [_own(os.stat(named, dir_fd=folder, follow_symlinks=False)), *chain]
    finally:
        if folder is not None:
            os.close(folder)


def folder_flags() -> int:
    """Flags to open a folder for path operations, using ``O_PATH`` where offered."""
    mode = _PASSED if _PASSED is not None else os.O_RDONLY
    return mode | os.O_DIRECTORY | os.O_CLOEXEC


def passing(
    path: Path | str, at: int | None = None, *, follow: bool = True
) -> int | None:
    """A folder opened to pass through it; None where it may not be read.

    It is opened for its path alone where the system offers that; else for
    reading, which a folder that may be passed through but not read refuses.
    With ``follow`` false, a link at ``path`` is refused rather than followed.

    Raises:
        OSError: What the system refuses, but that.
    """
    extra = 0 if follow else os.O_NOFOLLOW
    if _PASSED is not None:
        return os.open(path, _PASSED | os.O_DIRECTORY | os.O_CLOEXEC | extra, dir_fd=at)
    try:
        return os.open(
            path, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC | extra, dir_fd=at
        )
    except PermissionError:
        return None


def ancestors(folder: int | None, path: Path) -> list[Identity]:
    """The identities of an opened folder and of each folder above it.

    Each folder above is opened from the one below by ``..``, up to the
    machine's root. From a folder that could not be opened (None) on, each is
    taken by the status of its path.

    Raises:
        OSError: What the system refuses.
    """
    if folder is None:
        return [_own(each.stat()) for each in (path, *path.parents)]
    found = [_own(os.fstat(folder))]
    current = folder
    try:
        while True:
            above = passing("..", current)
            if above is None:
                return [*found, *(_own(each.stat()) for each in path.parents)]
            if current != folder:
                os.close(current)
            current = above
            here = _own(os.fstat(current))
            if here == found[-1]:
                return found
            found.append(here)
            path = path.parent
    finally:
        if current != folder:
            os.close(current)


def refuse_outputs(
    rule: Rule, description: Description, given: object, folder: Path | None
) -> None:
    """Refuse an AI program's launch whose output paths it may not write.

    Each output path the walk of ``overwrite`` finds is judged: a relative
    path, at a launch (``folder`` None), by its text; at a run again, in the
    job's ``folder``, and an absolute one, by the identities of what is there
    on it and above it; each also where a tool may read it otherwise
    (``overwrite.readings``): where the home folder puts a ``~`` and where the
    server's environment puts a variable. An output setting whose value is
    neither a text nor a list of texts is refused.

    Raises:
        Refusal: Each refused path with why, in one sentence (403).
    """
    found, unread = overwrite.walked(description, given)
    told = [f"{key}: {UNREAD}" for key in unread]
    for output in found:
        why = _written(rule, output.value, folder)
        if why is not None:
            told.append(f"{output.key}: {output.value} {why}")
    if told:
        raise Refusal(403, "; ".join(told))


def _written(rule: Rule, value: str, folder: Path | None) -> str | None:
    """Why an AI program's job may not write at an output path; None where it may.

    A path is judged as it is, then also as each of its other readings
    (``overwrite.readings``). One that holds ``$PWD`` behind its start is
    refused: a tool that expands it puts the job's folder there, which no
    reading made with the server's own value tells.
    """
    if overwrite.WORKING.search(overwrite.from_folder(value)):
        return BEHIND
    why = _lies(rule, value, folder)
    for reading in overwrite.readings(value):
        if why is None:
            why = _lies(rule, reading, folder)
    return why


def _lies(rule: Rule, value: str, folder: Path | None) -> str | None:
    """Why a job may not write at a path as it is written; None where it may."""
    if value in overwrite.WRITTEN:
        return None
    if os.path.isabs(value):  # noqa: PTH117 - a path as text
        return _judged(rule, Path(value), folder)
    if folder is None:
        return _textual(value)
    return _judged(rule, folder / value, folder)


def _textual(value: str) -> str | None:
    """Why a relative output path of a job not made yet is refused, by its text."""
    relative = os.path.normpath(value)
    if relative == os.curdir:
        return ITSELF
    if relative == os.pardir or relative.startswith(f"{os.pardir}{os.sep}"):
        return CLIMBS
    if _own_file(relative.split(os.sep, 1)[0]):
        return OWN
    return None


def _judged(rule: Rule, path: Path, folder: Path | None) -> str | None:
    """Why a job may not write at a path, by what is there on it and above it.

    Inside the job's ``folder``, where there is one, what lies below it is
    written, but the folder itself and its ``job.*`` files, in either letter
    case, as a file system that ignores case reads them.
    """
    own = None if folder is None else _identity(folder)
    if folder is not None:
        rule = rule.opening(folder)
    why = _judged_one(rule, path, own)
    if why is not None:
        return why
    normal = Path(os.path.normpath(str(path)))
    if normal != path:
        return _judged_one(rule, normal, own)
    return None


def _judged_one(rule: Rule, path: Path, own: Identity | None) -> str | None:
    """Why a job may not write at one spelling of an absolute path."""
    found = walk(rule, path, named=True)
    if isinstance(found, Place):
        return f"is closed to AI programs: {found.said()}"
    if isinstance(found, (OSError, ValueError)):
        if isinstance(found, ValueError) or found.errno == errno.ELOOP:
            return UNFOLLOWED
        return f"cannot be looked at: {found.strerror}"
    return None if own is None else _own_refusal(found, own)


def _own_refusal(found: Walked, own: Identity) -> str | None:
    """Why a path inside the job's own folder is refused; None where open."""
    if own not in found.chain:
        return None
    depth = found.chain.index(own)
    if depth == 0:
        if not found.missing:
            return ITSELF
        return OWN if _own_file(found.missing[0]) else None
    top = found.real if depth == 1 else found.real.parents[depth - 2]
    return OWN if _own_file(top.name) else None


def _own_file(name: str) -> bool:
    """Whether a name in the job's folder is one of its own files, in either case."""
    return name.casefold().startswith(OWN_FILES)


def _nearest(real: Path) -> tuple[Path, list[str]]:
    """What is there nearest on a real path, and the names below it not there."""
    missing: list[str] = []
    entry = real
    while entry.parent != entry:
        try:
            os.lstat(entry)
        except OSError:
            missing.insert(0, entry.name)
            entry = entry.parent
        else:
            break
    return entry, missing


def _unmade(path: Path) -> tuple[Identity, tuple[str, ...]]:
    """The nearest folder above an absolute path that is there, and the names below it.

    The names are in their folded case; the machine's root is always there.
    """
    names = [path.name.casefold()]
    above = path.parent
    while (here := _identity(above)) is None:
        names.insert(0, above.name.casefold())
        above = above.parent
    return here, tuple(names)


def _identity(path: Path) -> Identity | None:
    """What lies at a path, its links followed; None where nothing is."""
    try:
        return _own(path.stat())
    except (OSError, ValueError):
        return None


def _place_identity(path: Path) -> Identity | None:
    """What lies at a closed path: its target, else a dangling link itself."""
    here = _identity(path)
    if here is not None:
        return here
    try:
        return _own(path.lstat())
    except (OSError, ValueError):
        return None


def _own(info: os.stat_result) -> Identity:
    """An identity, from a status."""
    return info.st_dev, info.st_ino
