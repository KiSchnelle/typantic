"""Files: a job's folder and outputs listed and read, and the machine's for AI.

A request names a place: a job's folder (``job``) or one of its ``Output()``
paths (``output:<key>``). What it asks for there must lie inside the place once
every symbolic link is followed; it is then opened once, without following a
link at its name and without blocking, and listed or read from what was opened.
A request of an AI program is judged by what is closed to AI programs
(``closed``) on what was opened; the person's lists and reads as the account
does. A file is answered in a sandbox that loads nothing, so that a page a job
made neither runs in the server's origin with the person's cookie nor asks any
address for what it names, and only to a request that opens it, shows it as a
picture or reads it, so that no page of the server's origin loads it as its
script, its style or its worker.

Any folder of the machine the server's account reads is browsed for the person
alone (``browse``): its folders and files, so that the page picks a path; and a
folder is made in one (``make_folder``), never inside a place it is told is
closed. Nothing of a file is read there. An AI program's folder is made the
same way (``new_folder``), with what is closed to AI programs.

An AI program lists and reads a path of the machine with its own tools
(``listed``, ``read_path``): absolute, resolved, and judged as a job's place
is, by what is closed to AI programs. In what an AI program lists, a link is
listed with the status of what it leads to only where that is open to it,
else by its name alone.
"""

import codecs
import contextlib
import errno
import mimetypes
import os
import stat
import unicodedata
from collections.abc import Callable, Iterator, Mapping
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, BinaryIO, Final, Literal, NamedTuple
from urllib.parse import quote

from starlette.responses import StreamingResponse

from .answers import Entry, Listing, MachineListing
from .closed import (
    Identity,
    Opened,
    Place,
    Rule,
    Walked,
    ancestors,
    folder_flags,
    opened,
    passing,
    reached,
    refusal,
    walk,
)
from .states import TIME
from .tools import Refusal

if TYPE_CHECKING:  # pragma: no cover - read by type checkers, never run
    from .jobs import Jobs

READ: Final = 200_000
"""The most entries a listing reads from a folder."""

ANSWER: Final = 50_000
"""The most entries a listing answers."""

SHAPE: Final = "give job and place"
"""Why a request that names no place is refused."""

RELATIVE: Final = "path: takes a relative path inside the place, without '..'"
"""Why a path that could leave its place is refused."""

ABSOLUTE: Final = "path: takes an absolute path"
"""Why a folder of the machine named by a path that is not absolute is refused."""

NAMED: Final = (
    "name: takes one folder's name: not empty, not '.' or '..', "
    "without '/', '\\' or a control character"
)
"""Why the name of a folder to make is refused."""

UNMADE: Final = {
    errno.EACCES: (403, "{folder} does not let the server's account make a folder"),
    errno.EPERM: (403, "{folder} does not let the server's account make a folder"),
    errno.EROFS: (403, "{folder} lies on a file system that is read only"),
    errno.ENAMETOOLONG: (400, "{name} is too long a name for a folder"),
    errno.ENOSPC: (507, "{folder} has no space left for a folder"),
    errno.EDQUOT: (507, "{folder} has no space left for a folder"),
}
"""What the system refuses to a folder's making, as a status and a sentence."""

SHOWN: Final = frozenset({"document", "image", "empty"})
"""The values of ``Sec-Fetch-Dest`` a file is answered at: a browser sends
``document`` for a file opened alone or downloaded, ``image`` for an ``<img>``
and ``empty`` for a page's ``fetch``."""

LOADED: Final = (
    "a job's file is opened, shown as a picture or read, never loaded otherwise"
)
"""Why a file asked for as a script, a style, a worker or a frame is refused."""

SANDBOX: Final = {
    "Content-Security-Policy": "sandbox; default-src 'none'",
    "X-Content-Type-Options": "nosniff",
}
"""The headers of a file's answer: a page a job made runs in no origin of ours,
and loads no script, style, picture or other file it names."""

PIECE: Final = 64 * 1024
"""The most bytes of a file read at a time for its answer."""

SNIFFED: Final = 8192
"""The bytes at a file's start that tell whether it is a text."""


class TextRead(NamedTuple):
    """A file read as text: its path, kind and size, where it ends, its text.

    ``text`` is None for a file that is no text; ``end`` is the byte after the
    text, which the next read starts from.
    """

    path: str
    kind: str
    size: int
    end: int
    text: str | None


class Shut(NamedTuple):
    """What is closed where a folder is made.

    Attributes:
        rule: The places closed, and those open inside them.
        refusal: How a refusal says a path lies in a closed place.
        named: Whether a folder that would be a closed place, by its name in
            either letter case, is refused too.
    """

    rule: Rule
    refusal: Callable[[str, Place], Refusal]
    named: bool = False


type _Shut = tuple[Rule, Path, frozenset[Identity]]
"""What closes a listing's entries: the rule, the folder's real path, and closed ids."""


class PathListing(NamedTuple):
    """A path of the machine listed: resolved, and what it holds.

    ``folder`` tells a folder's entries from what is there alone, the one entry
    under its own name; ``total`` is how many entries were read, and ``cut``
    whether the folder holds more than were answered.
    """

    path: str
    folder: bool
    entries: list[Entry]
    total: int
    cut: bool


class _Asked(NamedTuple):
    """The place a request names: a job's id and its place."""

    owner: str
    which: str


class _Place(NamedTuple):
    """A place: its name, its path, and how a refusal names it where it is not there."""

    name: str
    path: str
    label: str


class _Found(NamedTuple):
    """What a request asks for, found inside its place.

    ``top`` is the place's path as its job names it. ``real`` is the
    real path of what is asked for, every link followed; ``shown`` names it in
    a refusal: the path asked, else the place. ``within`` is the place's own
    identity, verified again once opened.
    """

    place: str
    top: str
    path: str
    real: Path
    name: str
    shown: str
    within: Identity


class PlaceFiles(NamedTuple):
    """A job place's listing with its top path from the same snapshot."""

    listing: Listing
    top: str


def files(
    query: Mapping[str, str],
    jobs: "Jobs",
    *,
    rule: Rule | None = None,
    read: int = READ,
    answer: int = ANSWER,
) -> Listing:
    """What a place holds at a path: a folder's entries, else what is there alone.

    What is there is opened once and judged by ``rule`` on what was opened
    (``closed.opened``); without one, nothing is closed. ``read`` and
    ``answer`` cap the entries read from a folder and answered.

    Raises:
        Refusal: Why the request is refused.
    """
    return files_with_top(query, jobs, rule=rule, read=read, answer=answer).listing


def files_with_top(
    query: Mapping[str, str],
    jobs: "Jobs",
    *,
    rule: Rule | None = None,
    read: int = READ,
    answer: int = ANSWER,
) -> PlaceFiles:
    """What a place holds at a path, with the place's top path from one snapshot."""
    found = _found(_asked(query), query, jobs, rule)
    descriptor, info = opened(found.real, found.shown, rule, within=found.within)
    try:
        if descriptor is not None and stat.S_ISDIR(info.st_mode):
            shut = (
                None if rule is None else (rule, found.real, rule.closed_identities())
            )
            entries, total, cut = _listing(found, descriptor, read, answer, shut)
            folder = True
        else:
            entries, total, cut = [_entry(found.name, info)], 1, False
            folder = False
    finally:
        if descriptor is not None:
            os.close(descriptor)
    listing: Listing = {
        "place": found.place,
        "path": found.path,
        "folder": folder,
        "entries": entries,
        "total": total,
        "cut": cut,
    }
    return PlaceFiles(listing, found.top)


def listed(
    path: str, rule: Rule | None, *, read: int = READ, answer: int = ANSWER
) -> PathListing:
    """What a path of the machine holds: a folder's entries, else what is there alone.

    ``path`` is absolute; it is resolved, opened once and judged by ``rule``
    on what was opened, as ``files`` judges a place's, and named in the
    listing by its resolved path. ``read`` and ``answer`` cap the entries
    read from a folder and answered.

    Raises:
        Refusal: Why the request is refused.
    """
    shown, real = _machine(path, rule)
    descriptor, info = opened(real, shown, rule)
    try:
        if descriptor is None or not stat.S_ISDIR(info.st_mode):
            entry = _entry(PurePosixPath(shown).name, info)
            return PathListing(shown, folder=False, entries=[entry], total=1, cut=False)
        try:
            shut = None if rule is None else (rule, real, rule.closed_identities())
            entries, total, cut = _entries(descriptor, read, answer, shut)
        except OSError as error:
            raise _unreadable(shown, error) from None
        return PathListing(shown, folder=True, entries=entries, total=total, cut=cut)
    finally:
        if descriptor is not None:
            os.close(descriptor)


def read_path(path: str, offset: int, most: int, *, rule: Rule | None) -> TextRead:
    """A file of the machine read as text, as ``read_text`` reads a job's.

    ``path`` is absolute; it is resolved, opened once and judged by ``rule``
    on what was opened, and named in the answer by its resolved path.

    Raises:
        Refusal: Why the request is refused.
    """
    shown, real = _machine(path, rule)
    stream = _stream(shown, opened(real, shown, rule))
    return _text(stream, shown, shown, offset, most)


def _machine(path: str, rule: Rule | None) -> tuple[str, Path]:
    """A path of the machine, resolved, for listing or reading.

    Under ``rule``, the path is walked one part at a time so no link inside or
    through a closed place is followed, and anything below a closed place
    answers as closed whether it is there or not.

    Raises:
        Refusal: It is not absolute (400), lies in or passes through a place
            the rule closes (403), cannot be read (403), or is not there (404).
    """
    if not PurePosixPath(path).is_absolute():
        raise Refusal(400, ABSOLUTE)
    shown = os.path.normpath(path)
    if rule is not None:
        found = walk(rule, Path(path))
        if isinstance(found, Place):
            raise refusal(shown, found)
        if isinstance(found, PermissionError):
            raise _unreadable(shown, found)
        if not isinstance(found, Walked) or found.missing:
            raise Refusal(404, f"{shown} is not there")
        return str(found.real), found.real
    real = _resolved(Path(path))
    if real is None or _followed(real, shown) is None:
        raise Refusal(404, f"{shown} is not there")
    return str(real), real


def _refuse_walk(rule: Rule, path: Path, shown: str) -> None:
    """Refuse a path that lies in or passes through a closed place (403)."""
    found = walk(rule, path)
    if isinstance(found, Place):
        raise refusal(shown, found)


def _unreadable(shown: str, error: OSError) -> Refusal:
    """The refusal of what the system does not let the server's account read."""
    return Refusal(403, f"{shown} cannot be read: {error.strerror}")


def browse(
    query: Mapping[str, str], *, read: int = READ, answer: int = ANSWER
) -> MachineListing:
    """What one folder of the machine holds; without a path, the home folder.

    ``path`` is absolute, and normalised as a project's root is: neither
    resolved nor with ``~`` expanded; every link is followed to tell what it
    names. A regular file's path answers its folder's listing, with ``file``
    naming the file; any other kind of file is refused. An entry whose status
    cannot be read is listed without its size. ``read`` caps the entries read
    from the folder and ``answer`` those answered.

    Raises:
        Refusal: Why the request is refused.
    """
    given = query.get("path")
    if given is None:
        try:
            given = str(Path.home())
        except (RuntimeError, KeyError):
            raise Refusal(404, "the account's home folder cannot be found") from None
    if not PurePosixPath(given).is_absolute():
        raise Refusal(400, ABSOLUTE)
    path = os.path.normpath(given)
    try:
        info = Path(path).stat()
    except (FileNotFoundError, NotADirectoryError, ValueError):
        raise Refusal(404, f"{path} is not there") from None
    except OSError as error:
        raise _unreadable(path, error) from None
    chosen = None
    if not stat.S_ISDIR(info.st_mode):
        if not stat.S_ISREG(info.st_mode):
            raise Refusal(400, f"{path} is neither a file nor a folder")
        chosen = PurePosixPath(path).name
        path = str(PurePosixPath(path).parent)
    try:
        entries, total, cut = _entries(Path(path), read, answer)
    except OSError as error:
        raise _unreadable(path, error) from None
    above = str(PurePosixPath(path).parent)
    return {
        "path": path,
        "parent": None if above == path else above,
        "file": chosen,
        "entries": entries,
        "total": total,
        "cut": cut,
    }


def make_folder(path: str, name: str, shut: Shut) -> MachineListing:
    """Make one folder inside an existing folder, and answer the new folder's listing.

    It is made as ``new_folder`` makes it; the listing is ``browse``'s.

    Raises:
        Refusal: Why no folder is made.
    """
    target, _ = new_folder(path, name, shut)
    return browse({"path": target})


def new_folder(path: str, name: str, shut: Shut) -> tuple[str, bool]:
    """Make one folder inside an existing folder: its path, and whether it was there.

    ``path`` is absolute, normalised as ``browse`` normalises it; ``name`` is one
    part of a path. The folder at ``path`` is opened once, and the name made
    on what was opened. A folder already there under the name is answered as
    it is; anything else there is refused. Nothing is made where the folder,
    or the folder already there, lies in a place ``shut`` closes: told by what
    each folder is, its links followed, not by how a path spells it; where
    ``shut`` names it, nor where the name would be a closed place. A folder
    that is not there, or cannot be opened, is judged by walking its path first
    (``closed.walk``). What the system refuses is refused with one sentence.

    Raises:
        Refusal: Why no folder is made.
    """
    if name in {"", ".", ".."} or any(
        character in "/\\" or unicodedata.category(character) == "Cc"
        for character in name
    ):
        raise Refusal(400, NAMED)
    if not PurePosixPath(path).is_absolute():
        raise Refusal(400, ABSOLUTE)
    folder = os.path.normpath(path)
    target = str(PurePosixPath(folder, name))
    _refuse_folder(path, folder, shut)
    try:
        opened = os.open(folder, folder_flags())
    except (OSError, ValueError) as error:
        if isinstance(error, (FileNotFoundError, ValueError)):
            raise Refusal(404, f"{folder} is not there") from None
        if isinstance(error, NotADirectoryError):
            raise Refusal(400, f"{folder} is not a folder") from None
        raise _unreadable(folder, error) from None
    try:
        chain = _outside(opened, ".", folder, shut)
        place = shut.rule.naming(chain[0], [name]) if shut.named else None
        if place is not None:
            raise shut.refusal(target, place)
        try:
            os.mkdir(name, dir_fd=opened)
        except FileExistsError:
            _existing(opened, folder, name, target, shut)
            return target, True
        except OSError as error:
            raise _unmade(folder, name, error) from None
    finally:
        os.close(opened)
    return target, False


def _refuse_folder(path: str, folder: str, shut: Shut) -> None:
    """Refuse a folder's raw or normalised path where either hits a closed place."""
    candidates = (Path(path),) if folder == path else (Path(path), Path(folder))
    for candidate in candidates:
        walked = walk(shut.rule, candidate, named=shut.named)
        if isinstance(walked, Place):
            raise shut.refusal(folder, walked)


def lies_inside(shown: str, place: Place) -> Refusal:
    """The person's refusal of a folder made in a place closed to it (403)."""
    return Refusal(403, f"{shown} lies inside {place.why}, where no folder is made")


def _outside(opened: int, first: str, shown: str, shut: Shut) -> list[Identity]:
    """Refuse where a folder, or one it lies inside, is closed; else its chain.

    The folder is ``first`` inside the open folder ``opened``; each folder
    above is reached one ``..`` step at a time from its descriptor, up to the
    machine's root, and the identities of all of them, the nearest first, are
    judged by ``shut``.

    Raises:
        Refusal: The folder lies inside a closed place, or cannot be read.
    """
    child: int | None = None
    try:
        if first == ".":
            chain = ancestors(opened, Path(shown))
        else:
            child = passing(first, opened)
            chain = ancestors(child, Path(shown))
    except OSError as error:
        raise _unreadable(shown, error) from None
    finally:
        if child is not None:
            os.close(child)
    place = shut.rule.closing(chain)
    if place is not None:
        raise shut.refusal(shown, place)
    return chain


def _existing(opened: int, folder: str, name: str, target: str, shut: Shut) -> None:
    """Accept a folder already there under a name; refuse anything else there.

    A name that lies in or leads through a closed place is refused as closed
    first, even where it is no folder or its target is gone.

    Raises:
        Refusal: What is there lies inside a closed place (403) or is no folder
            (409).
    """
    found = walk(shut.rule, Path(folder, name), named=shut.named)
    if isinstance(found, Place):
        raise shut.refusal(target, found)
    try:
        info = os.stat(name, dir_fd=opened)
    except OSError:
        info = None
    if info is None or not stat.S_ISDIR(info.st_mode):
        raise Refusal(409, f"{target} is there and is not a folder")
    _outside(opened, name, target, shut)


def _unmade(folder: str, name: str, error: OSError) -> Refusal:
    """What the system refused to a folder's making, as one sentence."""
    known = UNMADE.get(error.errno or 0)
    if known is None:
        return Refusal(409, f"no folder {name} is made in {folder}: {error.strerror}")
    status, sentence = known
    return Refusal(status, sentence.format(folder=folder, name=name))


def file(query: Mapping[str, str], jobs: "Jobs") -> StreamingResponse:
    """A file of a job's place, as its answer: its bytes, typed by its name.

    It is the person's: nothing is closed to it.

    The answer holds the bytes the file had when it was opened, as its
    ``Content-Length`` says, whatever is written to it meanwhile. ``download=1``
    answers it as an attachment.

    Raises:
        Refusal: Why the request is refused.
    """
    found, stream = _regular(query, jobs, None)
    size = os.fstat(stream.fileno()).st_size
    media = mimetypes.guess_type(found.name)[0] or "application/octet-stream"
    headers = {**SANDBOX, "Content-Length": str(size)}
    if query.get("download") == "1":
        headers["Content-Disposition"] = _attachment(found.name)
    return StreamingResponse(_read(stream, size), media_type=media, headers=headers)


def read_text(
    query: Mapping[str, str],
    jobs: "Jobs",
    offset: int,
    most: int,
    *,
    rule: Rule | None = None,
) -> TextRead:
    """A file of a job's place read as text, at most ``most`` characters from a byte.

    It is found as ``file`` finds it, and judged by ``rule`` as ``files``
    judges what it lists. It is a text where its first
    ``SNIFFED`` bytes hold no NUL byte and are UTF-8, a character cut at their
    end aside; its kind is named by its name, else ``text/plain`` for a text and
    ``application/octet-stream`` for the rest. A text is read from ``offset``,
    ending on whole characters: a character cut at the end is left for the next
    read, unless the file ends there. Bytes that are no UTF-8 are read as the
    replacement character, each counted where it lies. An offset at or past the
    file's size reads nothing, without a seek, however large it is.

    Raises:
        Refusal: Why the request is refused.
    """
    found, stream = _regular(query, jobs, rule)
    path = str(PurePosixPath(found.top, found.path))
    return _text(stream, path, found.shown, offset, most)


def _text(stream: BinaryIO, path: str, shown: str, offset: int, most: int) -> TextRead:
    """An open file read as text, as ``read_text`` reads one; it is closed after.

    Its kind is named by the last part of ``path``; ``shown`` names it in a
    refusal.

    Raises:
        Refusal: It cannot be read (403).
    """
    named = mimetypes.guess_type(PurePosixPath(path).name)[0]
    try:
        with stream:
            size = os.fstat(stream.fileno()).st_size
            head = stream.read(SNIFFED)
            if not _texts(head):
                kind = named or "application/octet-stream"
                return TextRead(path, kind, size, offset, None)
            piece = b""
            if offset < size:
                stream.seek(offset)
                piece = stream.read(most * 4)
    except OSError as error:
        raise _unreadable(shown, error) from None
    decoder = codecs.getincrementaldecoder("utf-8")(errors="surrogateescape")
    read = decoder.decode(piece, final=offset + len(piece) >= size)[:most]
    raw = read.encode("utf-8", "surrogateescape")
    text = raw.decode("utf-8", "replace")
    return TextRead(path, named or "text/plain", size, offset + len(raw), text)


def _texts(head: bytes) -> bool:
    """Whether a file's first bytes are a text's: no NUL, UTF-8 but for a cut end."""
    if b"\0" in head:
        return False
    try:
        codecs.getincrementaldecoder("utf-8")().decode(head, final=False)
    except UnicodeDecodeError:
        return False
    return True


def _regular(
    query: Mapping[str, str], jobs: "Jobs", rule: Rule | None
) -> tuple[_Found, BinaryIO]:
    """A regular file of a job's place, found as ``files`` finds it, and opened.

    It is opened once, without blocking and without following a link at its
    name, and decided on what was opened, so that a path swapped for a pipe or
    a link after it was found neither holds a worker nor is read.

    Raises:
        Refusal: A folder and another kind of file are refused (400), and what
            ``closed.opened`` refuses.
    """
    found = _found(_asked(query), query, jobs, rule)
    return found, _stream(
        found.shown, opened(found.real, found.shown, rule, within=found.within)
    )


def _stream(shown: str, found: Opened) -> BinaryIO:
    """What was opened, as a file to read; a folder or another kind is refused.

    Raises:
        Refusal: It is a folder, or neither a file nor a folder (400).
    """
    descriptor, info = found
    if descriptor is None or not stat.S_ISREG(info.st_mode):
        if descriptor is not None:
            os.close(descriptor)
        if stat.S_ISDIR(info.st_mode):
            raise Refusal(400, f"{shown} is a folder")
        raise Refusal(400, f"{shown} is neither a file nor a folder")
    return os.fdopen(descriptor, "rb")


def _read(stream: BinaryIO, size: int) -> Iterator[bytes]:
    """The first bytes of an open file, a piece at a time; the file is closed after.

    A file cut shorter than ``size`` meanwhile ends the bytes early.
    """
    with stream:
        left = size
        while left:
            piece = stream.read(min(PIECE, left))
            if not piece:
                return
            left -= len(piece)
            yield piece


def _attachment(name: str) -> str:
    """The ``Content-Disposition`` of a file answered as an attachment, named so.

    A name that is not plain ASCII is given percent-encoded, as RFC 6266 says.
    """
    quoted = quote(name)
    if quoted != name:
        return f"attachment; filename*=utf-8''{quoted}"
    return f'attachment; filename="{name}"'


def _asked(query: Mapping[str, str]) -> _Asked:
    """The place a request names; a request that names none is refused (400)."""
    if "job" not in query or "place" not in query:
        raise Refusal(400, SHAPE)
    return _Asked(query["job"], query["place"])


def _found(
    asked: _Asked, query: Mapping[str, str], jobs: "Jobs", rule: Rule | None = None
) -> _Found:
    """What a request asks for: there, and inside its place; else a refusal.

    Under ``rule``, the path is walked one part at a time so no link inside or
    through a closed place is followed, and anything below a closed place
    answers as closed before a missing path answers 404.
    """
    path = query.get("path", "")
    pure = PurePosixPath(path)
    if pure.is_absolute() or ".." in pure.parts:
        raise Refusal(400, RELATIVE)
    place = _place(jobs, asked)
    shown = path or place.name
    home = _resolved(Path(place.path))
    try:
        home_info = (
            None if home is None else _followed(home, f"{place.label}: {place.path}")
        )
    except Refusal:
        if rule is not None:
            _refuse_walk(rule, Path(place.path, path), shown)
        raise
    if home is None or home_info is None:
        if rule is not None:
            _refuse_walk(rule, Path(place.path, path), shown)
        raise Refusal(404, f"{place.label}: {place.path} is not there")
    real = _inside(Path(place.path, path), home, shown, rule)
    name = PurePosixPath(place.path, path).name
    return _Found(
        place.name,
        place.path,
        path,
        real,
        name,
        shown,
        (home_info.st_dev, home_info.st_ino),
    )


def _inside(asked: Path, home: Path, shown: str, rule: Rule | None) -> Path:
    """Resolve ``asked`` and require it to exist inside ``home``."""
    if rule is None:
        real = _resolved(asked)
        if real is not None and not real.is_relative_to(home):
            raise Refusal(404, f"{shown} is outside the place")
        if real is None or _followed(real, shown) is None:
            raise Refusal(404, f"{shown} is not there")
        return real
    found = walk(rule, asked)
    if isinstance(found, Place):
        raise refusal(shown, found)
    if isinstance(found, PermissionError):
        raise _unreadable(shown, found)
    if not isinstance(found, Walked):
        raise Refusal(404, f"{shown} is not there")
    target = found.real.joinpath(*found.missing)
    if not target.is_relative_to(home):
        raise Refusal(404, f"{shown} is outside the place")
    if found.missing:
        raise Refusal(404, f"{shown} is not there")
    return found.real


def _place(jobs: "Jobs", asked: _Asked) -> _Place:
    """A job's place; one that is not there is refused (404)."""
    path = jobs.places(asked.owner).get(asked.which)
    if path is None:
        raise Refusal(404, f"no place {asked.which} in job {asked.owner}")
    return _Place(asked.which, path, asked.which.removeprefix("output:"))


def _listing(
    found: _Found, folder: int, read: int, answer: int, shut: _Shut | None
) -> tuple[list[Entry], int, bool]:
    """A place's folder's entries, read from its open descriptor."""
    try:
        return _entries(folder, read, answer, shut)
    except OSError as error:
        raise _unreadable(found.shown, error) from None


def _entries(
    folder: Path | int, read: int, answer: int, shut: _Shut | None = None
) -> tuple[list[Entry], int, bool]:
    """A folder's entries, how many were read, and whether the listing stopped.

    The folder is a path, or an open descriptor its entries are read from.
    Folders come first, then the rest, each by name without case. Where
    ``shut`` gives a rule and the folder's real path, an entry that is closed
    or a link to what the rule closes, or that cannot be followed, is listed by
    its name alone, as one whose status cannot be read.

    Raises:
        OSError: The folder cannot be read.
    """
    named: list[tuple[bool, str]] = []
    stopped = False
    with os.scandir(folder) as scan:
        for count, entry in enumerate(scan):
            if count == read:
                stopped = True
                break
            # A name that is no UTF-8 does not survive JSON and a URL.
            with contextlib.suppress(UnicodeEncodeError):
                entry.name.encode()
                named.append((not _folder(entry, folder, shut), entry.name))
    named.sort(key=lambda item: (item[0], item[1].lower(), item[1]))
    entries = [_entry(name, _status(name, folder, shut)) for _, name in named[:answer]]
    return entries, len(named), stopped or len(named) > answer


def _folder(entry: os.DirEntry[str], folder: Path | int, shut: _Shut | None) -> bool:
    """Whether an entry is a folder, links followed; ``False`` where unreadable.

    Under ``shut``, a closed entry or a link to one is not listed as a folder.
    """
    try:
        if shut is not None:
            if entry.is_symlink():
                info = _status(entry.name, folder, shut)
                return info is not None and stat.S_ISDIR(info.st_mode)
            own = entry.stat(follow_symlinks=False)
            if (own.st_dev, own.st_ino) in shut[2]:
                return False
        return entry.is_dir()
    except OSError:
        return False


def _entry(name: str, info: os.stat_result | None) -> Entry:
    """An entry of a listing: its name, kind, size and time of change."""
    kind: Literal["folder", "file", "other"] = "other"
    size: int | None = None
    modified: str | None = None
    if info is not None:
        with contextlib.suppress(ValueError, OverflowError, OSError):
            modified = datetime.fromtimestamp(info.st_mtime, UTC).strftime(TIME)
        if stat.S_ISDIR(info.st_mode):
            kind = "folder"
        elif stat.S_ISREG(info.st_mode):
            kind, size = "file", info.st_size
    return {"name": name, "kind": kind, "size": size, "modified": modified}


def _status(
    name: str, folder: Path | int, shut: _Shut | None = None
) -> os.stat_result | None:
    """An entry's status, links followed; a link's own where its target is not there.

    The entry is named inside a folder's path or its open descriptor. None
    where neither can be read. Under ``shut``, a closed entry or a link to what
    the rule closes answers None.
    """
    at, named = (folder, name) if isinstance(folder, int) else (None, folder / name)
    if shut is not None:
        return _shown(name, named, at, shut)
    for follow in (True, False):
        with contextlib.suppress(OSError):
            return os.stat(named, dir_fd=at, follow_symlinks=follow)
    return None


def _shown(
    name: str, named: Path | str, at: int | None, shut: _Shut
) -> os.stat_result | None:
    """An entry's status under a rule: None when closed or linked to a closed place."""
    rule, real, hidden = shut
    try:
        own = os.stat(named, dir_fd=at, follow_symlinks=False)
        if not stat.S_ISLNK(own.st_mode):
            return None if (own.st_dev, own.st_ino) in hidden else own
        info = os.stat(named, dir_fd=at)
    except OSError:
        return None
    return info if reached(rule, real / name, info) else None


def _followed(path: Path, shown: str) -> os.stat_result | None:
    """A path's status, links followed; None where missing or a loop.

    Raises:
        Refusal: The account cannot traverse or look at the path (403).
    """
    try:
        return path.stat()
    except PermissionError as error:
        raise _unreadable(shown, error) from None
    except OSError:
        return None


def _resolved(path: Path) -> Path | None:
    """A path's real path, every symbolic link followed; None where it has none.

    Python 3.12 raises on a loop of links, and every version on a null character.
    """
    try:
        return path.resolve()
    except (OSError, RuntimeError, ValueError):
        return None
