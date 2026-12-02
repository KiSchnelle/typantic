"""The private file: the socket through which the command's calls reach the server.

While a server runs, it keeps a socket file beside the page's port, in a folder
of the account's own on the machine's own disk, ``/tmp/<PACKAGE>-<uid>``: the
same for every kind of session on a machine, on Linux and macOS, whatever
``TMPDIR`` names, and never in the store, which a shared file system shows on
other machines. The folder is checked by ``lstat``, never following a link,
and is used only where it is a folder of the account's own that no other
account may enter; one that fails is left as it is. The file is named by the
same digest of the host's name and the store's path as the page's cookie, so
its path stays short however deep the store lies.

``server.json`` names the file; this module reads it without the rest of the
server, as a program that calls the server does, never through a link at its
name. Both take a store's folder and the machine's name as this module gives
them (``store_root``, ``host_name``), so that a command finds the server of
the store it names on the machine it runs on. Both use a store's folder only
where it is the account's own and closed to other accounts' writes, and what
they read at its top is the account's own (``refused_store``).
"""

import errno
import getpass
import grp
import hashlib
import os
import pwd
import shlex
import socket
import stat
import subprocess
from pathlib import Path
from typing import (
    Annotated,
    BinaryIO,
    Final,
    Literal,
    NamedTuple,
    NotRequired,
    TypedDict,
)

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    TypeAdapter,
    ValidationError,
)

from .._names import PACKAGE
from ._subprocess import run_tool

ROOT: Path = Path("/tmp")  # noqa: S108 - the machine's own /tmp, never TMPDIR
"""The folder the private folder is made in; a test gives one of its own."""

HOSTNAME_TIMEOUT: Final = 2.0
"""The seconds ``hostname -f`` may take."""

ACCESS_LIST: Final = "system.posix_acl_access"
"""The extended attribute that holds a file's POSIX access list, where it has one."""

ENTRIES: Final = ("server.json", "ai.json", "ai.lock", "projects", "jobs")
"""What the server and the ``ai`` commands read at the top of a store."""

LINKS: Final = 40
"""The links a store's path is followed through at most, as Linux follows them."""

MAX_SERVED: Final = 64 * 1024
"""The bytes ``server.json`` may hold at most."""

LOCK_ENTRIES: Final = frozenset({"server.json", "ai.lock"})
"""The entries opened through ``opened_without_link``, never followed as links."""

FOLDER_ENTRIES: Final = frozenset({"projects", "jobs"})
"""The entries that are folders, where the account's own link is followed."""


class _Walked(NamedTuple):
    """Where a store's walk ended: its leaf status (or None) and its ancestor dirs."""

    found: os.stat_result | None
    ancestors: dict[Path, os.stat_result]


class Served(TypedDict):
    """What ``server.json`` holds: who serves the store, where, and its private file.

    A file an earlier server wrote holds no ``socket``.
    """

    format: Literal[1]
    port: Annotated[int, Field(ge=1, le=65535)]
    host: str
    pid: int
    socket: NotRequired[str]


_SERVED: Final = TypeAdapter(Served)


class Call(BaseModel):
    """One call of a tool, as an AI program's command sends it to the private file.

    ``version`` is the version of the package the command runs, ``caller`` the
    AI program's name, and ``arguments`` the tool's, ``{}`` for none.
    """

    model_config = ConfigDict(extra="forbid")

    version: str
    caller: str
    tool: str
    arguments: dict[str, JsonValue]


class Bound(NamedTuple):
    """The private file a server bound: its listening socket, device and inode."""

    socket: socket.socket
    device: int
    inode: int


def uid() -> int:
    """The account's user id."""
    return os.getuid()


def folder() -> Path:
    """The account's private folder: ``/tmp/<PACKAGE>-<uid>``."""
    return ROOT / f"{PACKAGE}-{uid()}"


def digest(host: str, store: Path) -> str:
    """The first 12 hex digits of the SHA-256 of a host's name, NUL and a store.

    Each is taken as ``os.fsencode`` gives it.
    """
    named = hashlib.sha256(os.fsencode(host) + b"\0" + os.fsencode(store))
    return named.hexdigest()[:12]


def path(host: str, store: Path) -> Path:
    """The private file of the server of a store on a host."""
    return folder() / f"{digest(host, store)}.sock"


def refused_folder(made: Path, *, create: bool = True) -> str | None:
    """Why the private folder may not be used; None where it may.

    With ``create``, it is made with mode 0700 where nothing is there; else an
    absent folder is left absent and refused. In either case it is then checked
    as it is found, by its own status: a link is never followed. A folder that
    fails is not used, changed or emptied.
    """
    found = _made(made) if create else _looked(made)
    if isinstance(found, str):
        return found
    if stat.S_ISLNK(found.st_mode):
        return f"{made} is a link"
    if not stat.S_ISDIR(found.st_mode):
        return f"{made} is not a folder"
    if found.st_uid != uid():
        return f"{made} belongs to {owner(found.st_uid)}"
    mode = stat.S_IMODE(found.st_mode)
    if mode & 0o077:
        return f"{made} is open to other accounts (mode {mode:04o})"
    return None


def refused_store(root: Path, *, made: bool = False) -> str | None:
    """Why a store's folder may not be used; None where it may, or is not there.

    The path is walked component by component, following links one at a time
    (``_walked``): each link on the way must be the account's own (or root's
    for an intermediate link), since another account can point its link
    elsewhere at any time, and the first that is not refuses. Every ancestor
    folder on the way must belong to root or the account and, unless sticky,
    give no write to other accounts. A chain of the account's own links is
    followed, so that a store reached through them stays usable, and the
    folder it ends at is judged by the kind, owner and mode that the walk's
    last look found, not by a second look that follows the name, so that what
    stands at the name cannot be swapped between the look and the judging; its
    access list and its entries are looked up by the store's path. That folder
    must be the account's own and give no write to others, nor to its group
    unless that group is the account's own (``_private_group``) and the folder
    carries no access list (``_listed``): an account that can write it can put
    a store of its own in its place, with the AI programs, limits and folders
    the server acts on. A folder others may only read is taken. Once the
    folder passes, what is read at its top must be the account's own, closed
    to other accounts' writes, and no link where it would be followed
    (``_held``). A path that cannot be looked at, or whose walk ends at no
    folder, is left to what makes or reads the store once its existing
    ancestors pass; with ``made``, given once the store was just made or
    found, it refuses, since what was there is gone. Where the group's write
    alone refuses it, the sentence names the access list, else the group; the
    path in the command that closes the folder is quoted for a shell.
    """
    walked = _walked(root)
    if isinstance(walked, str):
        return walked
    if walked.found is not None and stat.S_ISDIR(walked.found.st_mode):
        return _judged(root, walked.found, walked.ancestors)
    refused = _refused_ancestors(walked.ancestors)
    if refused is not None:
        return refused
    if made:
        return (
            f"{root} was removed or replaced while it was being made; run the "
            "command again"
        )
    return None


def _walked(root: Path) -> _Walked | str:
    """The status a store's path ends at and its ancestor folders; or why refused.

    Each component from the root to the store is looked at by its own status
    (``os.lstat``). A link on the way is checked before its text is read
    against the link's own folder, a ``..`` in it kept as it is, and walked
    on. A path that cannot be looked at, passes ``LINKS`` links, or hits a
    non-folder before the leaf ends with ``found=None`` and the ancestors
    reached so far.
    """
    ancestors: dict[Path, os.stat_result] = {}
    hops = 0
    try:
        at = root.absolute()
        while True:
            step = _step(at, ancestors)
            if isinstance(step, str):
                return step
            if isinstance(step, os.stat_result) or step is None:
                return _Walked(step, ancestors)
            if hops == LINKS:
                return _Walked(None, ancestors)
            hops += 1
            at = step
    except OSError:
        return _Walked(None, ancestors)


def _step(
    at: Path, ancestors: dict[Path, os.stat_result]
) -> os.stat_result | Path | str | None:
    """Walk one expansion of ``at`` from root to leaf."""
    parts = at.parts
    cur = Path(parts[0])
    for index in range(len(parts) - 1):
        if index:
            cur = cur / parts[index]
        found = os.lstat(cur)
        if stat.S_ISLNK(found.st_mode):
            if found.st_uid not in {0, uid()}:
                return f"{cur} is a link that belongs to {owner(found.st_uid)}"
            return (cur.parent / cur.readlink()).joinpath(*parts[index + 1 :])
        if not stat.S_ISDIR(found.st_mode):
            return None
        ancestors.setdefault(cur, found)
    leaf = cur / parts[-1] if len(parts) > 1 else cur
    found = os.lstat(leaf)
    if not stat.S_ISLNK(found.st_mode):
        return found
    if found.st_uid != uid():
        return f"{leaf} is a link that belongs to {owner(found.st_uid)}"
    return leaf.parent / leaf.readlink()


def _refused_ancestors(ancestors: dict[Path, os.stat_result]) -> str | None:
    """Why an ancestor folder of a store refuses it; None where all pass."""
    for folder, found in ancestors.items():
        if found.st_uid not in {0, uid()}:
            return f"{folder} belongs to {owner(found.st_uid)}"
        if stat.S_IMODE(found.st_mode) & stat.S_ISVTX:
            continue
        opened = _writable(folder, found)
        if opened is not None:
            return (
                f"{folder} can be written by other accounts ({opened}); close it "
                f"to them: chmod go-w {shlex.quote(str(folder))}"
            )
    return None


def _writable(path: Path, found: os.stat_result) -> str | None:
    """How other accounts can write a path; None where they cannot."""
    mode = stat.S_IMODE(found.st_mode)
    if mode & 0o002:
        return f"mode {mode:04o}"
    if mode & 0o020 and _listed(path):
        return f"mode {mode:04o}, an access list"
    if mode & 0o020 and not _private_group(found.st_gid):
        return f"mode {mode:04o}, {_group(found.st_gid)}"
    return None


def _judged(
    root: Path,
    found: os.stat_result,
    ancestors: dict[Path, os.stat_result],
) -> str | None:
    """Why the folder a store's walk ended at may not be used, as ``refused_store``.

    ``found`` is the status that ended the walk; the sentences name the store
    by its path as given.
    """
    if found.st_uid != uid():
        return f"{root} belongs to {owner(found.st_uid)}"
    refused = _refused_ancestors(ancestors)
    if refused is not None:
        return refused
    opened = _writable(root, found)
    if opened is not None:
        return (
            f"{root} can be written by other accounts ({opened}); close it to them: "
            f"chmod 700 {shlex.quote(str(root))}"
        )
    return _held(root)


def _held(root: Path) -> str | None:
    """Why what is at the top of a store refuses it; None where nothing does.

    Each of ``ENTRIES`` that is there must be the account's own, by its own
    status, a link at its name not followed: what another account put there
    while the folder was open to it stays its own once the folder is closed.
    A link at one of ``LOCK_ENTRIES`` is never followed, so it is not judged.
    The account's own link at one of ``FOLDER_ENTRIES`` is followed, and the
    folder it leads to is judged as a store's folder is (``_linked``): a
    person may keep jobs or projects on another disk. A link at any other
    entry is refused, and every non-link entry must give no write to other
    accounts. Nothing else in the folder, and nothing deeper, is looked at.
    """
    for name in ENTRIES:
        entry = root / name
        try:
            found = os.lstat(entry)
        except OSError:
            continue
        if found.st_uid != uid():
            return f"{entry} belongs to {owner(found.st_uid)}; move it away"
        if stat.S_ISLNK(found.st_mode):
            if name in LOCK_ENTRIES:
                continue
            if name not in FOLDER_ENTRIES:
                return f"{entry} is a link; move it away"
            refused = _linked(entry)
            if refused is not None:
                return refused
            continue
        opened = _writable(entry, found)
        if opened is not None:
            closed = "700" if stat.S_ISDIR(found.st_mode) else "600"
            return (
                f"{entry} can be written by other accounts ({opened}); close it "
                f"to them: chmod {closed} {shlex.quote(str(entry))}"
            )
    return None


def _linked(entry: Path) -> str | None:
    """Why the folder an entry's link leads to refuses the store; None where it serves.

    The link is walked as a store's path is (``_walked``): every link on the
    way must be the account's own, every folder above the target root's or
    the account's and closed to other accounts' writes. The target must be a
    folder, the account's own, and give no write to others. It must be a
    folder of its own: not the store's folder, nor one inside or above it,
    where the store's own files would be taken for projects or jobs; and not
    the account's home folder or one above it, which would be closed to AI
    programs as a whole.
    """
    walked = _walked(entry)
    if isinstance(walked, str):
        return walked
    target = entry.parent / entry.readlink()
    found = walked.found
    if found is None or not stat.S_ISDIR(found.st_mode):
        return f"{entry} is a link to {target}, which is not a folder; move it away"
    shared = _shared(entry, target)
    if shared is not None:
        return shared
    if found.st_uid != uid():
        return f"{entry} is a link to {target}, which belongs to {owner(found.st_uid)}"
    refused = _refused_ancestors(walked.ancestors)
    opened = _writable(target, found)
    if refused is None and opened is not None:
        refused = (
            f"{entry} is a link to {target}, which can be written by other "
            f"accounts ({opened}); close it to them: "
            f"chmod 700 {shlex.quote(str(target))}"
        )
    return refused


def _shared(entry: Path, target: Path) -> str | None:
    """Why the folder an entry's link leads to is not a folder of its own.

    None where it is one. The home folder is the one ``~`` names; where the
    account has none, ``~`` names no folder and nothing is refused by it.
    """
    real = Path(os.path.realpath(entry))
    store = Path(os.path.realpath(entry.parent))
    if store.is_relative_to(real) or real.is_relative_to(store):
        return (
            f"{entry} is a link to {target}, which holds the store or lies in it; "
            "link it to a folder of its own"
        )
    home = os.path.expanduser("~")  # noqa: PTH111 - no error without a home
    if Path(os.path.realpath(home)).is_relative_to(real):
        return (
            f"{entry} is a link to {target}, which holds your home folder; "
            "link it to a folder of its own"
        )
    return None


def _listed(folder: Path) -> bool:
    """Whether a folder carries a POSIX access list, whose mask its group bits are.

    ``ENODATA`` and ``ENOTSUP`` say it carries none, and so does an ``os``
    without ``getxattr``; any other failure counts as a list.
    """
    if not hasattr(os, "getxattr"):
        return False
    try:
        os.getxattr(folder, ACCESS_LIST)
    except OSError as error:
        return error.errno not in {errno.ENODATA, errno.ENOTSUP}
    return True


def _private_group(gid: int) -> bool:
    """Whether a group is the account's own: its primary group, named as the account.

    That name test is the one by which machines that give each account a
    group of its own choose a umask of 002. That the group lists no member
    but the account is this package's own addition, so that a group shared
    with another account is not the account's own. Where the account or the
    group cannot be looked up, it is not.
    """
    try:
        account = pwd.getpwuid(uid())
        group = grp.getgrgid(gid)
    except KeyError:
        return False
    return (
        account.pw_gid == gid
        and group.gr_name == account.pw_name
        and set(group.gr_mem) <= {account.pw_name}
    )


def _group(gid: int) -> str:
    """A group by its name, else by its number."""
    try:
        return f"group {grp.getgrgid(gid).gr_name}"
    except KeyError:
        return f"group {gid}"


def _made(made: Path) -> os.stat_result | str:
    """A folder's own status, the folder made where nothing is there; else why not."""
    try:
        made.mkdir(mode=0o700)
    except FileExistsError:
        pass
    except OSError as error:
        return f"{made} cannot be made: {_why(error)}"
    try:
        return made.lstat()
    except OSError as error:
        return f"{made} cannot be made: {_why(error)}"


def _looked(made: Path) -> os.stat_result | str:
    """A folder's own status without creating it; else why not."""
    try:
        return made.lstat()
    except FileNotFoundError:
        return f"{made} is not there"
    except OSError as error:
        return f"{made} cannot be read: {_why(error)}"


def owner(owner: int) -> str:
    """An account by its name, else by its number."""
    try:
        return pwd.getpwuid(owner).pw_name
    except KeyError:
        return f"uid {owner}"


def _why(error: OSError) -> str:
    """Why an operation on a file failed: the system's sentence, else Python's."""
    return error.strerror or str(error)


def bind(file: Path) -> Bound | str:
    """Bind the private file and listen on it; why it cannot be, where it cannot.

    A socket left at its path, by a server of this store that ended without its
    stop, is removed first: the store's lock, which the caller holds, says no
    server of the store runs. Anything else there is left alone. The file is
    made readable and writable by its owner alone. A socket the system
    refuses to make, as at the limit of open files or under a policy that
    forbids such sockets, is told as any other failure.
    """
    try:
        found = file.lstat()
    except OSError:
        found = None
    if found is not None and not stat.S_ISSOCK(found.st_mode):
        return f"{file} is there and is not a socket file"
    try:
        listening = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    except OSError as error:
        return f"{file} cannot be made: {_why(error)}"
    try:
        if found is not None:
            file.unlink()
        listening.bind(os.fspath(file))
        file.chmod(0o600)
        listening.listen()
        made = file.lstat()
    except OSError as error:
        listening.close()
        return f"{file} cannot be made: {_why(error)}"
    return Bound(listening, made.st_dev, made.st_ino)


def make(file: Path) -> Bound | str:
    """The private folder checked, then the file bound; why not, where not."""
    return refused_folder(file.parent) or bind(file)


def holds(file: Path, bound: Bound) -> bool:
    """Whether the private file's path holds the socket a server bound."""
    try:
        found = file.lstat()
    except OSError:
        return False
    return stat.S_ISSOCK(found.st_mode) and (found.st_dev, found.st_ino) == (
        bound.device,
        bound.inode,
    )


def remove(file: Path, bound: Bound) -> None:
    """Remove the private file where its path still holds the socket bound."""
    if holds(file, bound):
        file.unlink(missing_ok=True)


def _check_regular_fd(descriptor: int) -> None:
    """Refuse an open descriptor that does not refer to a regular file."""
    if not stat.S_ISREG(os.fstat(descriptor).st_mode):
        raise OSError(errno.ELOOP, os.strerror(errno.ELOOP))


def _open_served(file: Path) -> BinaryIO:
    """Open a regular ``server.json`` without following links or blocking."""
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
    descriptor = os.open(file, flags)
    try:
        _check_regular_fd(descriptor)
        return os.fdopen(descriptor, "rb")
    except BaseException:
        os.close(descriptor)
        raise


def read_served(file: Path) -> Served | None:
    """What ``server.json`` holds; None where it holds no such document.

    A link at its name, a pipe, a folder or any other file that is not a
    regular file holds none, and opening never waits for a pipe's writer.
    """
    try:
        with _open_served(file) as opened:
            raw = opened.read(MAX_SERVED + 1)
        if len(raw) > MAX_SERVED:
            return None
        return _SERVED.validate_json(raw, strict=True)
    except (OSError, ValidationError):
        return None


def store_root(store: Path) -> Path:
    """A store's folder as given: ``~`` expanded, made absolute and normalised.

    It is not resolved: a link in its path stays as it is given.
    """
    return Path(os.path.normpath(store.expanduser().absolute()))


class Host(NamedTuple):
    """This machine's name, and whether ``hostname -f`` answered where it was asked.

    ``answered`` is false where ``hostname -f`` was asked and failed or took
    longer than ``HOSTNAME_TIMEOUT``: the name is then the short one, taken for
    want of an answer, and may not be the one the lookup gives a moment later.
    """

    name: str
    answered: bool


def host() -> Host:
    """This machine's name, as another machine reaches it, and whether it answered.

    The name is the first of ``socket.getfqdn()`` and the answer of ``hostname
    -f`` that is dotted and does not start with ``localhost``; else
    ``socket.gethostname()``.
    """
    name = socket.getfqdn()
    if _full(name):
        return Host(name, answered=True)
    answer = _hostname_f()
    if answer is not None and _full(answer):
        return Host(answer, answered=True)
    return Host(socket.gethostname(), answered=answer is not None)


def host_name() -> str:
    """This machine's name, as another machine reaches it: ``host``'s name."""
    return host().name


def user_name() -> str:
    """The account's name, as ``getpass.getuser`` gives it; ``USER`` where it has none.

    An account with no entry in the machine's password database and none of the
    variables ``getpass.getuser`` reads (``LOGNAME``, ``USER``, ``LNAME``,
    ``USERNAME``) has none: it raises ``OSError`` for it on Python 3.13 and
    newer, and ``KeyError`` on 3.12. The lines that name the account then read
    ``USER@<host>``, where the person's login name goes.
    """
    try:
        return getpass.getuser()
    except (OSError, KeyError):
        return "USER"


def _full(name: str) -> bool:
    """Whether a name is one another machine reaches: dotted, not ``localhost``'s."""
    return "." in name and not name.startswith("localhost")


def _hostname_f() -> str | None:
    """What ``hostname -f`` answers; None where it fails or takes too long."""
    try:
        done = run_tool(["hostname", "-f"], timeout=HOSTNAME_TIMEOUT)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout.strip() if done.returncode == 0 else None
