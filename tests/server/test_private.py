"""The private file: its folder, its checks, its socket, server.json, a call's shape."""

import errno
import getpass
import os
import pwd
import socket
import stat
import struct
import subprocess
import threading
from pathlib import Path

import pytest
from conftest import (
    NAMELESS,
    gone,
    grouped,
    held_by_another,
    nameless,
    owned_by_another,
    refuse_sockets,
)
from pydantic import ValidationError

from typantic import _names
from typantic.server import ai, private
from typantic.server.http import cookie_name
from typantic.server.private import Call
from typantic.server.store import Store

REAL_ROOT = private.ROOT
"""The root as the module has it, read before any test gives one of its own."""

HOST = "login1.cluster.example"
STORE = Path("/home/ana/.store")


def mode(path):
    return stat.S_IMODE(path.lstat().st_mode)


def test_the_folder_is_the_account_s_own_under_the_root(private_root, monkeypatch):
    monkeypatch.setattr(private, "uid", lambda: 1001)

    assert private.folder() == private_root / f"{_names.PACKAGE}-1001"
    assert private_root == private.ROOT


def test_the_root_is_the_machine_s_own_tmp_and_the_account_its_user_id():
    assert Path("/tmp") == REAL_ROOT
    assert private.uid() == os.getuid()


def test_the_file_is_named_by_the_digest_the_cookie_is_named_by(private_root):
    digest = private.digest(HOST, STORE)

    assert cookie_name(HOST, STORE) == f"{_names.PACKAGE}_{digest}"
    assert private.path(HOST, STORE) == private.folder() / f"{digest}.sock"
    assert len(digest) == 12
    assert private.digest(HOST, Path("/home/ana/.other")) != digest
    assert private.digest("gpu-ws.example", STORE) != digest


def test_the_file_s_path_stays_short_however_deep_the_store_lies(monkeypatch):
    monkeypatch.setattr(private, "ROOT", Path("/tmp"))
    monkeypatch.setattr(private, "uid", lambda: 1001)
    deep = Path("/") / "/".join(["d" * 9] * 20)

    assert len(os.fsencode(deep)) == 200
    assert str(private.path(HOST, deep)) == (
        f"/tmp/{_names.PACKAGE}-1001/{private.digest(HOST, deep)}.sock"
    )
    assert len(str(private.path(HOST, deep))) == len(str(private.path(HOST, STORE)))
    assert len(str(private.path(HOST, deep))) == 28 + len(_names.PACKAGE)


def test_a_missing_folder_is_made_0700_and_may_be_used(private_root):
    made = private.folder()

    assert private.refused_folder(made) is None
    assert mode(made) == 0o700
    assert private.refused_folder(made) is None


def test_a_folder_that_cannot_be_made_says_why(tmp_path):
    made = tmp_path / "missing" / "folder"

    assert private.refused_folder(made) == (
        f"{made} cannot be made: No such file or directory"
    )


def test_a_folder_gone_before_its_check_cannot_be_made(private_root, monkeypatch):
    made = private.folder()
    found = Path.lstat

    def lstat(path):
        if path == made:
            raise FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT))
        return found(path)

    monkeypatch.setattr(Path, "lstat", lstat)

    assert private.refused_folder(made) == (
        f"{made} cannot be made: No such file or directory"
    )


def unchanged(path):
    """What can be seen of a path: its own status and what it holds."""
    found = path.lstat()
    held = sorted(path.iterdir()) if stat.S_ISDIR(found.st_mode) else None
    return found.st_mode, found.st_uid, found.st_ino, held


def test_a_link_is_refused_and_never_followed(private_root):
    real = private_root / "real"
    real.mkdir(mode=0o700)
    made = private.folder()
    made.symlink_to(real)
    before = unchanged(made), unchanged(real)

    assert private.refused_folder(made) == f"{made} is a link"
    assert (unchanged(made), unchanged(real)) == before


def test_a_file_is_refused(private_root):
    made = private.folder()
    made.write_text("", encoding="utf-8")

    assert private.refused_folder(made) == f"{made} is not a folder"


def test_a_folder_of_another_owner_is_refused_by_the_owner_s_name(
    private_root, monkeypatch
):
    made = private.folder()
    made.mkdir(mode=0o700)
    (made / "kept").write_text("", encoding="utf-8")
    owner = pwd.getpwuid(os.getuid()).pw_name
    monkeypatch.setattr(private, "uid", lambda: os.getuid() + 1)
    before = unchanged(made)

    assert private.refused_folder(made) == f"{made} belongs to {owner}"
    assert unchanged(made) == before


def test_an_owner_without_a_name_is_named_by_its_number(private_root, monkeypatch):
    made = private.folder()
    made.mkdir(mode=0o700)
    monkeypatch.setattr(private, "uid", lambda: os.getuid() + 1)

    def unnamed(uid):
        raise KeyError(uid)

    monkeypatch.setattr(pwd, "getpwuid", unnamed)

    assert private.refused_folder(made) == f"{made} belongs to uid {os.getuid()}"


@pytest.mark.parametrize("opened", [0o755, 0o710, 0o701, 0o770, 0o2700 | 0o070])
def test_a_folder_open_to_other_accounts_is_refused_with_its_mode(private_root, opened):
    made = private.folder()
    made.mkdir(mode=0o700)
    made.chmod(opened)
    before = unchanged(made)

    assert private.refused_folder(made) == (
        f"{made} is open to other accounts (mode {opened:04o})"
    )
    assert unchanged(made) == before


def test_the_first_reason_that_holds_is_the_answer(private_root, monkeypatch):
    open_folder = private_root / "open"
    open_folder.mkdir(mode=0o700)
    open_folder.chmod(0o755)
    linked = private_root / "linked"
    linked.symlink_to(open_folder)
    owner = pwd.getpwuid(os.getuid()).pw_name
    monkeypatch.setattr(private, "uid", lambda: os.getuid() + 1)

    assert private.refused_folder(linked) == f"{linked} is a link"
    assert private.refused_folder(open_folder) == f"{open_folder} belongs to {owner}"


def test_the_file_is_bound_0600_listening_and_its_device_and_inode_kept(
    private_root,
):
    made = private.folder()
    private.refused_folder(made)
    file = made / "c76d2c514b79.sock"

    bound = private.make(file)

    try:
        found = file.lstat()
        assert stat.S_ISSOCK(found.st_mode)
        assert mode(file) == 0o600
        assert (bound.device, bound.inode) == (found.st_dev, found.st_ino)
        assert bound.socket.family == socket.AF_UNIX
        assert bound.socket.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN)
        assert private.holds(file, bound)
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as caller:
            caller.connect(os.fspath(file))
    finally:
        bound.socket.close()


def test_a_socket_a_stopped_server_left_is_removed_and_bound_again(private_root):
    made = private.folder()
    private.refused_folder(made)
    file = made / "c76d2c514b79.sock"
    left = private.bind(file)
    left.socket.close()

    bound = private.bind(file)

    try:
        assert private.holds(file, bound)
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as caller:
            caller.connect(os.fspath(file))
    finally:
        bound.socket.close()


def test_anything_else_at_the_file_s_path_is_left_alone(private_root):
    made = private.folder()
    private.refused_folder(made)
    file = made / "c76d2c514b79.sock"
    file.write_text("a person's", encoding="utf-8")

    assert private.bind(file) == f"{file} is there and is not a socket file"
    assert file.read_text(encoding="utf-8") == "a person's"


def test_a_file_that_cannot_be_bound_says_why(private_root):
    file = private.folder() / "c76d2c514b79.sock"

    missing = private_root / "missing" / "folder"

    assert private.make(missing / "c76d2c514b79.sock") == (
        f"{missing} cannot be made: No such file or directory"
    )
    assert private.bind(file) == f"{file} cannot be made: No such file or directory"


@pytest.mark.parametrize("number", [errno.EMFILE, errno.EAFNOSUPPORT])
def test_a_socket_the_system_refuses_says_why(private_root, monkeypatch, number):
    made = private.folder()
    private.refused_folder(made)
    file = made / "c76d2c514b79.sock"
    left = private.bind(file)
    left.socket.close()
    refuse_sockets(monkeypatch, number)

    found = private.make(file)

    assert found == f"{file} cannot be made: {os.strerror(number)}"
    assert stat.S_ISSOCK(file.lstat().st_mode)


def test_a_path_too_long_for_a_socket_says_python_s_reason(private_root):
    deep = private_root / ("d" * 120)
    deep.mkdir()
    file = deep / "c76d2c514b79.sock"

    assert private.bind(file) == f"{file} cannot be made: AF_UNIX path too long"


def test_the_file_is_removed_only_where_it_holds_the_socket_bound(private_root):
    made = private.folder()
    private.refused_folder(made)
    file = made / "c76d2c514b79.sock"
    bound = private.bind(file)
    bound.socket.close()
    file.unlink()
    file.write_text("", encoding="utf-8")

    private.remove(file, bound)

    assert file.exists()
    file.unlink()
    private.remove(file, bound)
    again = private.bind(file)
    again.socket.close()
    private.remove(file, again)
    assert not file.exists()


def test_server_json_names_the_file_and_one_an_earlier_server_wrote_is_read(
    tmp_path,
):
    file = tmp_path / "server.json"
    socket_path = "/tmp/x-1001/c76d2c514b79.sock"

    file.write_text(
        f'{{"format": 1, "port": 8800, "host": "h", "pid": 7, "socket": '
        f'"{socket_path}"}}',
        encoding="utf-8",
    )
    named = private.read_served(file)
    file.write_text('{"format": 1, "port": 8801, "host": "h", "pid": 7}', "utf-8")
    earlier = private.read_served(file)
    file.write_text('{"format": 1, "port": 8801}', "utf-8")

    assert named == {
        "format": 1,
        "port": 8800,
        "host": "h",
        "pid": 7,
        "socket": socket_path,
    }
    assert earlier == {"format": 1, "port": 8801, "host": "h", "pid": 7}
    assert private.read_served(file) is None
    assert private.read_served(tmp_path / "missing.json") is None


def test_a_link_at_server_json_is_not_followed_and_holds_no_document(tmp_path):
    real = tmp_path / "real.json"
    real.write_text('{"format": 1, "port": 8800, "host": "h", "pid": 7}', "utf-8")
    file = tmp_path / "server.json"
    file.symlink_to(real)
    (tmp_path / "folder.json").mkdir()

    assert private.read_served(real) == {
        "format": 1,
        "port": 8800,
        "host": "h",
        "pid": 7,
    }
    assert private.read_served(file) is None
    assert private.read_served(tmp_path / "folder.json") is None


# -- the store's folder -------------------------------------------------------------


@pytest.mark.parametrize("kept", [0o700, 0o755, 0o750, 0o711, 0o500])
def test_a_store_of_the_account_closed_to_others_writes_may_be_used(tmp_path, kept):
    store = tmp_path / "store"
    store.mkdir(mode=0o700)
    store.chmod(kept)

    assert private.refused_store(store) is None


def test_a_store_that_is_not_there_or_is_no_folder_is_left_to_what_makes_it(
    tmp_path,
):
    (tmp_path / "file").write_text("", encoding="utf-8")
    (tmp_path / "file").chmod(0o666)
    (tmp_path / "dangling").symlink_to(tmp_path / "gone")

    assert private.refused_store(tmp_path / "missing") is None
    assert private.refused_store(tmp_path / "file") is None
    assert private.refused_store(tmp_path / "file" / "store") is None
    assert private.refused_store(tmp_path / "dangling") is None
    assert sorted(path.name for path in tmp_path.iterdir()) == ["dangling", "file"]


def test_a_store_just_made_or_found_whose_name_holds_no_folder_is_refused(tmp_path):
    (tmp_path / "file").write_text("", encoding="utf-8")
    (tmp_path / "dangling").symlink_to(tmp_path / "gone")
    (tmp_path / "first").symlink_to(tmp_path / "second")
    (tmp_path / "second").symlink_to(tmp_path / "first")
    names = [
        tmp_path / "missing",
        tmp_path / "file",
        tmp_path / "file" / "store",
        tmp_path / "dangling",
        tmp_path / "first",
    ]

    assert [private.refused_store(name) for name in names] == [None] * len(names)
    assert [private.refused_store(name, made=True) for name in names] == [
        gone(name) for name in names
    ]
    assert sorted(path.name for path in tmp_path.iterdir()) == [
        "dangling",
        "file",
        "first",
        "second",
    ]


@pytest.mark.parametrize(("links", "taken"), [(private.LINKS, True), (41, False)])
def test_a_store_s_path_is_followed_through_forty_links_and_no_more(
    tmp_path, links, taken
):
    real = tmp_path / "real"
    real.mkdir(mode=0o700)
    named = real
    for number in range(links):
        link = tmp_path / f"link{number}"
        link.symlink_to(named)
        named = link

    assert private.LINKS == 40
    assert private.refused_store(named) is None
    assert private.refused_store(named, made=True) == (None if taken else gone(named))


def test_a_store_of_another_account_is_refused_by_its_owner_s_name(
    tmp_path, monkeypatch
):
    # The tests run as one account: the account is given another number, so
    # that the folder it made is another account's.
    store = tmp_path / "store"
    store.mkdir(mode=0o700)
    (store / "ai.json").write_text("{}", encoding="utf-8")
    owner = pwd.getpwuid(os.getuid()).pw_name
    monkeypatch.setattr(private, "uid", lambda: os.getuid() + 1)
    before = unchanged(store)

    assert private.refused_store(store) == f"{store} belongs to {owner}"
    assert unchanged(store) == before


def test_a_store_of_an_owner_without_a_name_is_refused_by_its_number(
    tmp_path, monkeypatch
):
    store = tmp_path / "store"
    store.mkdir(mode=0o700)
    monkeypatch.setattr(private, "uid", lambda: os.getuid() + 1)

    def unnamed(uid):
        raise KeyError(uid)

    monkeypatch.setattr(pwd, "getpwuid", unnamed)

    assert private.refused_store(store) == f"{store} belongs to uid {os.getuid()}"


@pytest.mark.parametrize("opened", [0o757, 0o702, 0o1777, 0o777, 0o2707])
def test_a_store_others_can_write_is_refused_with_its_mode_and_how_to_close_it(
    tmp_path, monkeypatch, opened
):
    # Whatever the group: here it is the account's own.
    store = tmp_path / "store"
    store.mkdir(mode=0o700)
    store.chmod(opened)
    grouped(monkeypatch, store, "ana")
    before = unchanged(store)

    assert private.refused_store(store) == (
        f"{store} can be written by other accounts (mode {opened:04o}); close it "
        f"to them: chmod 700 {store}"
    )
    assert unchanged(store) == before


def test_a_store_of_another_account_is_named_so_before_its_mode(tmp_path, monkeypatch):
    store = tmp_path / "store"
    store.mkdir(mode=0o700)
    store.chmod(0o777)
    owner = pwd.getpwuid(os.getuid()).pw_name
    monkeypatch.setattr(private, "uid", lambda: os.getuid() + 1)

    assert private.refused_store(store) == f"{store} belongs to {owner}"


def test_a_store_reached_through_a_link_is_judged_where_the_link_leads(tmp_path):
    real = tmp_path / "real"
    real.mkdir(mode=0o700)
    linked = tmp_path / "linked"
    linked.symlink_to(real)

    taken = private.refused_store(linked)
    real.chmod(0o757)

    assert taken is None
    assert private.refused_store(linked) == (
        f"{linked} can be written by other accounts (mode 0757); close it to "
        f"them: chmod 700 {linked}"
    )


def test_a_chain_of_the_account_s_own_links_is_followed_to_the_folder_it_ends_at(
    tmp_path,
):
    real = tmp_path / "real"
    real.mkdir(mode=0o700)
    (tmp_path / "lab").mkdir()
    further = tmp_path / "lab" / "ana-x"
    further.symlink_to(Path("..") / "real")
    linked = tmp_path / "linked"
    linked.symlink_to(further)

    taken = private.refused_store(linked), private.refused_store(linked, made=True)
    real.chmod(0o757)

    assert taken == (None, None)
    assert private.refused_store(linked) == (
        f"{linked} can be written by other accounts (mode 0757); close it to "
        f"them: chmod 700 {linked}"
    )


@pytest.mark.parametrize("text", ["its full path", "a path that climbs"])
def test_another_account_s_link_behind_a_link_of_the_account_s_is_refused(
    tmp_path, monkeypatch, text
):
    # The account's own link at the store's name leads to another account's
    # link, which leads to a closed folder of the account's: that second link
    # is named, as the walk reaches it, and nothing is changed through it.
    (tmp_path / "home").mkdir()
    (tmp_path / "lab").mkdir()
    work = tmp_path / "home" / "work"
    work.mkdir(mode=0o700)
    theirs = tmp_path / "lab" / "ana-x"
    theirs.symlink_to(work)
    mine = tmp_path / "home" / ".X"
    if text == "its full path":
        mine.symlink_to(theirs)
        reached = theirs
    else:
        mine.symlink_to(Path("..") / "lab" / "ana-x")
        reached = tmp_path / "home" / ".." / "lab" / "ana-x"
    owner = owned_by_another(monkeypatch, reached)
    before = unchanged(work)

    assert private.refused_store(mine) == f"{reached} is a link that belongs to {owner}"
    assert private.refused_store(mine, made=True) == private.refused_store(mine)
    assert private.refused_store(reached) == private.refused_store(mine)
    assert unchanged(work) == before


def test_another_account_s_link_third_on_the_way_is_refused(tmp_path, monkeypatch):
    work = tmp_path / "work"
    work.mkdir(mode=0o700)
    theirs = tmp_path / "theirs"
    theirs.symlink_to(work)
    second = tmp_path / "second"
    second.symlink_to(theirs)
    first = tmp_path / "first"
    first.symlink_to(second)
    owner = owned_by_another(monkeypatch, theirs)
    before = unchanged(work)

    refused = f"{theirs} is a link that belongs to {owner}"
    assert private.refused_store(first) == refused
    assert private.refused_store(first, made=True) == refused
    assert unchanged(work) == before


def test_the_kind_is_taken_from_the_look_that_ended_the_walk(tmp_path, monkeypatch):
    # A file stands at the store's name; a look that follows the name would
    # find a closed folder of the account's.
    store = tmp_path / "store"
    store.write_text("")
    folder = tmp_path / "folder"
    folder.mkdir(mode=0o700)
    real = os.stat
    swapped = real(folder)

    def looked(path, *arguments, follow_symlinks=True, **keywords):
        if follow_symlinks and os.fspath(path) == os.fspath(store):
            return swapped
        return real(path, *arguments, follow_symlinks=follow_symlinks, **keywords)

    monkeypatch.setattr(os, "stat", looked)
    monkeypatch.setattr(
        Path,
        "stat",
        lambda path, *, follow_symlinks=True: looked(
            path, follow_symlinks=follow_symlinks
        ),
    )

    assert store.stat() == swapped
    assert private.refused_store(store) is None
    assert private.refused_store(store, made=True) == (
        f"{store} was removed or replaced while it was being made; run the "
        "command again"
    )


def test_a_store_is_judged_by_the_look_that_ended_the_walk_and_never_again(
    tmp_path, monkeypatch
):
    # Another account's folder stands at the store's name as the walk looks;
    # a later look that follows the name would find a closed folder of the
    # account's, as where that account swapped its folder for a link to one.
    store = tmp_path / "store"
    store.mkdir(mode=0o700)
    mine = tmp_path / "mine"
    mine.mkdir(mode=0o700)
    owner = owned_by_another(monkeypatch, store)
    real = os.stat
    swapped = real(mine)

    def looked(path, *arguments, follow_symlinks=True, **keywords):
        if follow_symlinks and os.fspath(path) == os.fspath(store):
            return swapped
        return real(path, *arguments, follow_symlinks=follow_symlinks, **keywords)

    monkeypatch.setattr(os, "stat", looked)
    monkeypatch.setattr(
        Path,
        "stat",
        lambda path, *, follow_symlinks=True: looked(
            path, follow_symlinks=follow_symlinks
        ),
    )

    assert store.stat() == swapped
    assert private.refused_store(store) == f"{store} belongs to {owner}"
    assert private.refused_store(store, made=True) == f"{store} belongs to {owner}"


def test_a_store_s_path_a_shell_would_split_is_quoted_in_its_command(tmp_path):
    store = tmp_path / "my store"
    store.mkdir(mode=0o700)
    store.chmod(0o757)

    assert private.refused_store(store) == (
        f"{store} can be written by other accounts (mode 0757); close it to them: "
        f"chmod 700 '{store}'"
    )


@pytest.mark.parametrize(
    ("kept", "members"),
    [(0o775, ()), (0o2775, ()), (0o770, ()), (0o775, ("ana",))],
    ids=["0775", "2775", "0770", "listing the account alone"],
)
def test_a_store_that_only_the_account_s_own_group_can_write_may_be_used(
    tmp_path, monkeypatch, kept, members
):
    store = tmp_path / "store"
    store.mkdir(mode=0o700)
    store.chmod(kept)
    grouped(monkeypatch, store, "ana", *members)

    assert private.refused_store(store) is None


@pytest.mark.parametrize(
    ("opened", "group", "grouping"),
    [
        (0o775, "lab", {"name": "lab"}),
        (0o2775, "lab", {"name": "lab"}),
        (0o720, "lab", {"name": "lab"}),
        (0o775, "ana", {"name": "ana", "members": ("ana", "bob")}),
        (0o775, "ana", {"name": "ana", "primary": False}),
        (0o775, "ana", {"name": "ana", "account": False}),
        (0o775, None, {"name": None}),
    ],
    ids=[
        "another group",
        "2775",
        "0720",
        "a group listing another member",
        "not the primary group",
        "an account that is not found",
        "a group that is not found",
    ],
)
def test_a_store_a_group_not_the_account_s_own_can_write_is_refused_naming_it(
    tmp_path, monkeypatch, opened, group, grouping
):
    store = tmp_path / "store"
    store.mkdir(mode=0o700)
    store.chmod(opened)
    members = grouping.pop("members", ())
    gid = grouped(monkeypatch, store, grouping.pop("name"), *members, **grouping)
    named = f"group {group}" if group is not None else f"group {gid}"
    before = unchanged(store)

    assert private.refused_store(store) == (
        f"{store} can be written by other accounts (mode {opened:04o}, {named}); "
        f"close it to them: chmod 700 {store}"
    )
    assert unchanged(store) == before


def listing(patched, found):
    """The lookup of a folder's access list stood in; the lookups it was asked.

    ``found`` is the attribute's bytes, or the error the lookup raises; None
    stands for an ``os`` without ``getxattr``. The stand-in is set whether or
    not ``os`` has the lookup, as on every system but Linux it has none.
    """
    asked = []
    if found is None:
        patched.delattr(os, "getxattr", raising=False)
        return asked

    def getxattr(path, attribute):
        asked.append((path, attribute))
        if isinstance(found, OSError):
            raise found
        return found

    patched.setattr(os, "getxattr", getxattr, raising=False)
    return asked


LIST = b"\x02\x00\x00\x00\x01\x00\x07\x00\xff\xff\xff\xff"
"""The bytes of an access list, as the lookup finds one."""


@pytest.mark.parametrize(
    ("found", "listed"),
    [
        (LIST, True),
        (OSError(errno.ENODATA, "No data available"), False),
        (OSError(errno.ENOTSUP, "Operation not supported"), False),
        (None, False),
        (OSError(errno.EACCES, "Permission denied"), True),
    ],
    ids=["a list", "none", "not supported", "no getxattr", "another failure"],
)
def test_the_own_group_s_write_is_taken_only_where_the_folder_carries_no_list(
    tmp_path, monkeypatch, found, listed
):
    store = tmp_path / "store"
    store.mkdir(mode=0o700)
    store.chmod(0o775)
    grouped(monkeypatch, store, "ana")
    asked = listing(monkeypatch, found)
    before = unchanged(store)

    refused = private.refused_store(store)

    assert refused == (
        (
            f"{store} can be written by other accounts (mode 0775, an access "
            f"list); close it to them: chmod 700 {store}"
        )
        if listed
        else None
    )
    assert asked == ([] if found is None else [(store, private.ACCESS_LIST)])
    assert unchanged(store) == before


def test_a_stood_in_list_is_found_on_an_os_without_getxattr(tmp_path, monkeypatch):
    store = tmp_path / "store"
    store.mkdir(mode=0o700)
    store.chmod(0o775)
    grouped(monkeypatch, store, "ana")
    monkeypatch.delattr(os, "getxattr", raising=False)
    asked = listing(monkeypatch, LIST)

    assert private.refused_store(store) == (
        f"{store} can be written by other accounts (mode 0775, an access list); "
        f"close it to them: chmod 700 {store}"
    )
    assert asked == [(store, private.ACCESS_LIST)]


@pytest.mark.parametrize(
    ("kept", "group", "opened"),
    [
        (0o775, "lab", "mode 0775, an access list"),
        (0o2770, "ana", "mode 2770, an access list"),
        (0o777, "ana", "mode 0777"),
        (0o755, "ana", None),
        (0o750, "lab", None),
    ],
    ids=["another group", "2770", "open to others", "0755", "0750"],
)
def test_an_access_list_is_named_where_the_group_s_write_refuses_the_folder(
    tmp_path, monkeypatch, kept, group, opened
):
    store = tmp_path / "store"
    store.mkdir(mode=0o700)
    store.chmod(kept)
    grouped(monkeypatch, store, group)
    listing(monkeypatch, LIST)

    assert private.refused_store(store) == (
        None
        if opened is None
        else (
            f"{store} can be written by other accounts ({opened}); close it to "
            f"them: chmod 700 {store}"
        )
    )


USER_OBJ, USER, GROUP_OBJ, MASK, OTHER = 0x01, 0x02, 0x04, 0x10, 0x20
"""The tags of a POSIX access list's entries, as the kernel keeps them."""

UNSET = 0xFFFFFFFF
"""The id of an entry that names nobody: the owner, the group, the mask, others."""


def access_list(*entries):
    """A POSIX access list's bytes: its version, then each (tag, rights, id)."""
    return struct.pack("<I", 2) + b"".join(
        struct.pack("<HHI", tag, rights, who) for tag, rights, who in entries
    )


def test_a_folder_a_real_access_list_opens_to_another_account_is_taken_once_closed(
    tmp_path, monkeypatch
):
    store = tmp_path / "store"
    store.mkdir(mode=0o700)
    store.chmod(0o755)
    written = access_list(
        (USER_OBJ, 7, UNSET),
        (USER, 7, os.getuid() + 1),
        (GROUP_OBJ, 5, UNSET),
        (MASK, 7, UNSET),
        (OTHER, 5, UNSET),
    )
    setxattr = getattr(os, "setxattr", None)
    if setxattr is None:
        pytest.skip("this system writes no extended attribute")
    try:
        setxattr(store, private.ACCESS_LIST, written)
    except OSError as error:
        if error.errno != errno.ENOTSUP:
            raise
        pytest.skip("this file system takes no access list")
    grouped(monkeypatch, store, "ana")
    shown = stat.S_IMODE(store.stat().st_mode)
    refused = private.refused_store(store)
    store.chmod(shown & ~0o022)
    kept = struct.iter_unpack("<HHI", os.getxattr(store, private.ACCESS_LIST)[4:])

    assert shown == 0o775
    assert refused == (
        f"{store} can be written by other accounts (mode 0775, an access list); "
        f"close it to them: chmod 700 {store}"
    )
    assert stat.S_IMODE(store.stat().st_mode) == 0o755
    assert {tag: rights for tag, rights, _ in kept} == {
        USER_OBJ: 7,
        USER: 7,
        GROUP_OBJ: 5,
        MASK: 5,
        OTHER: 5,
    }
    assert private.refused_store(store) is None


@pytest.mark.parametrize("leads", ["to the account's folder", "nowhere"])
def test_another_account_s_link_at_the_store_s_name_is_refused_by_its_owner(
    tmp_path, monkeypatch, leads
):
    real = tmp_path / "real"
    if leads != "nowhere":
        real.mkdir(mode=0o700)
    linked = tmp_path / "linked"
    linked.symlink_to(real)
    owner = owned_by_another(monkeypatch, linked)

    assert (
        private.refused_store(linked) == f"{linked} is a link that belongs to {owner}"
    )
    assert sorted(tmp_path.iterdir()) == sorted(
        [linked, *([real] if real.exists() else [])]
    )


def test_the_entries_judged_are_those_the_server_and_the_ai_commands_read(tmp_path):
    store = Store(tmp_path)

    assert (
        "server.json",
        ai.FILE,
        ai.LOCK,
        store.projects.name,
        store.jobs.name,
    ) == private.ENTRIES
    assert store.projects.parent == store.jobs.parent == tmp_path


@pytest.mark.parametrize("name", private.ENTRIES)
def test_an_entry_another_account_put_at_the_top_of_a_store_is_refused(
    tmp_path, monkeypatch, name
):
    store = tmp_path / "store"
    store.mkdir(mode=0o700)
    entry = store / name
    if name in {"projects", "jobs"}:
        entry.mkdir(mode=0o700)
    else:
        entry.write_text("{}", encoding="utf-8")
    taken = private.refused_store(store)
    owner = owned_by_another(monkeypatch, entry)
    before = unchanged(store)

    assert taken is None
    assert private.refused_store(store) == f"{entry} belongs to {owner}; move it away"
    assert unchanged(store) == before


def test_an_entry_is_judged_by_its_own_status_a_link_at_it_not_followed(
    tmp_path, monkeypatch
):
    store = tmp_path / "store"
    store.mkdir(mode=0o700)
    theirs = tmp_path / "theirs.json"
    theirs.write_text("{}", encoding="utf-8")
    (store / "ai.json").symlink_to(theirs)
    owned_by_another(monkeypatch, theirs)
    linked = private.refused_store(store)
    owner = owned_by_another(monkeypatch, store / "ai.json")

    assert linked == f"{store / 'ai.json'} is a link; move it away"
    assert private.refused_store(store) == (
        f"{store / 'ai.json'} belongs to {owner}; move it away"
    )


def test_another_account_s_file_of_another_name_or_deeper_is_not_looked_at(
    tmp_path, monkeypatch
):
    store = tmp_path / "store"
    (store / "projects").mkdir(parents=True, mode=0o700)
    (store / "jobs" / "20261119-001910-3c7d").mkdir(parents=True, mode=0o700)
    for name in ("server.json", "ai.json", "ai.lock", "notes.txt"):
        (store / name).write_text("{}", encoding="utf-8")
    (store / "projects" / "default.json").write_text("{}", encoding="utf-8")
    owned_by_another(
        monkeypatch,
        store / "notes.txt",
        store / "projects" / "default.json",
        store / "jobs" / "20261119-001910-3c7d",
    )

    assert private.refused_store(store) is None


def test_a_call_holds_its_four_keys_and_nothing_else():
    asked = {"version": "0.9.0", "caller": "helper", "tool": "get_job"}

    call = Call.model_validate({**asked, "arguments": {"job_id": "j1"}})

    assert call.arguments == {"job_id": "j1"}
    with pytest.raises(ValidationError):
        Call.model_validate({**asked, "arguments": {}, "colour": "red"})
    with pytest.raises(ValidationError):
        Call.model_validate(asked)
    with pytest.raises(ValidationError):
        Call.model_validate({**asked, "arguments": []})


NOT_ASKED = object()
"""What ``hostname -f`` answers where it is not asked."""


@pytest.mark.parametrize(
    ("fqdn", "answer", "name", "answered"),
    [
        ("login1.cluster.example", NOT_ASKED, "login1.cluster.example", True),
        ("login1", "login1.cluster.example", "login1.cluster.example", True),
        ("localhost.localdomain", "localhost", "login1", True),
        ("localhost", "", "login1", True),
        ("localhost", None, "login1", False),
    ],
    ids=["dotted", "asked", "answered localhost", "answered nothing", "no answer"],
)
def test_the_host_is_the_first_qualified_name_else_the_short_one(
    monkeypatch, fqdn, answer, name, answered
):
    asked = []

    def hostname_f():
        asked.append("hostname -f")
        return answer

    monkeypatch.setattr(socket, "getfqdn", lambda: fqdn)
    monkeypatch.setattr(socket, "gethostname", lambda: "login1")
    monkeypatch.setattr(private, "_hostname_f", hostname_f)

    assert private.host() == private.Host(name, answered=answered)
    assert private.host_name() == name
    assert asked == ([] if answer is NOT_ASKED else ["hostname -f"] * 2)


@pytest.mark.parametrize(
    ("done", "answer"),
    [
        (subprocess.CompletedProcess([], 0, "login1.cluster.example\n", ""), HOST),
        (subprocess.CompletedProcess([], 0, "\n", ""), ""),
        (subprocess.CompletedProcess([], 1, "login1.cluster.example\n", "no"), None),
        (OSError(errno.ENOENT, "No such file or directory"), None),
        (subprocess.TimeoutExpired(["hostname", "-f"], 2), None),
    ],
)
def test_hostname_f_answers_its_name_or_none_where_it_did_not_answer(
    monkeypatch, done, answer
):
    calls = []

    def run_tool(argv, *, timeout):
        calls.append((argv, timeout))
        if isinstance(done, Exception):
            raise done
        return done

    monkeypatch.setattr(private, "run_tool", run_tool)

    assert private._hostname_f() == answer
    assert calls == [(["hostname", "-f"], 2)]


@pytest.mark.parametrize(
    "raised", [None, *NAMELESS], ids=["named", "3.13 and newer", "3.12"]
)
def test_the_account_s_name_is_getpass_s_and_user_where_it_has_none(
    monkeypatch, raised
):
    monkeypatch.setattr(getpass, "getuser", lambda: "ana")
    if raised is not None:
        nameless(monkeypatch, raised)

    assert private.user_name() == ("ana" if raised is None else "USER")


def test_a_store_is_expanded_made_absolute_and_normalised_but_not_resolved(
    tmp_path, monkeypatch
):
    (tmp_path / "real").mkdir()
    (tmp_path / "link").symlink_to(tmp_path / "real")
    monkeypatch.setenv("HOME", str(tmp_path / "link"))
    monkeypatch.chdir(tmp_path)

    assert private.store_root(Path("~/a/../.store")) == tmp_path / "link" / ".store"
    assert private.store_root(Path("relative/./b/../.store")) == (
        tmp_path / "relative" / ".store"
    )
    assert private.store_root(Path("/x//y/./z/")) == Path("/x/y/z")


def test_a_pipe_or_oversized_server_json_holds_no_document(tmp_path):
    piped = tmp_path / "server.json"
    os.mkfifo(piped)
    found = []
    reader = threading.Thread(
        target=lambda: found.append(private.read_served(piped)), daemon=True
    )
    reader.start()
    reader.join(2.0)

    huge = tmp_path / "huge.json"
    huge.write_text(
        '{"format": 1, "port": 8800, "host": "' + "a" * (65 * 1024) + '", "pid": 7}',
        encoding="utf-8",
    )

    assert not reader.is_alive()
    assert found == [None]
    assert private.read_served(huge) is None


@pytest.mark.parametrize("case", ["folder", "fifo", "fstat", "fdopen"])
def test_read_served_closes_its_descriptor_on_non_regular_files_and_errors(
    tmp_path, monkeypatch, case
):
    target = tmp_path / "server.json"
    if case == "folder":
        target.mkdir()
    elif case == "fifo":
        os.mkfifo(target)
    else:
        target.write_text(
            '{"format": 1, "port": 8800, "host": "h", "pid": 7}', encoding="utf-8"
        )
    real_open = os.open
    opened: list[int] = []

    def tracking_open(path, flags, *arguments):
        descriptor = real_open(path, flags, *arguments)
        opened.append(descriptor)
        return descriptor

    def broken(*_arguments, **_keywords):
        raise OSError(errno.ESTALE, os.strerror(errno.ESTALE))

    with monkeypatch.context() as patched:
        patched.setattr(os, "open", tracking_open)
        if case in {"fstat", "fdopen"}:
            patched.setattr(os, case, broken)
        assert private.read_served(target) is None

    assert len(opened) == 1
    with pytest.raises(OSError, match=os.strerror(errno.EBADF)) as closed:
        os.fstat(opened[0])
    assert closed.value.errno == errno.EBADF


@pytest.mark.parametrize("exists", [True, False], ids=["existing", "missing"])
def test_a_store_under_a_writable_non_sticky_ancestor_is_refused(tmp_path, exists):
    parent = tmp_path / "open"
    parent.mkdir(mode=0o700)
    parent.chmod(0o777)
    store = parent / "sub" / "store"
    if exists:
        store.mkdir(parents=True, mode=0o700)
    refused = (
        f"{parent} can be written by other accounts (mode 0777); close it to them: "
        f"chmod go-w {parent}"
    )

    assert private.refused_store(store) == refused
    assert private.refused_store(store, made=True) == refused


def test_a_store_under_a_group_or_acl_writable_ancestor_is_refused(
    tmp_path, monkeypatch
):
    parent = tmp_path / "shared"
    parent.mkdir(mode=0o700)
    parent.chmod(0o775)
    store = parent / "store"
    store.mkdir(mode=0o700)
    grouped(monkeypatch, parent, "lab")

    assert private.refused_store(store) == (
        f"{parent} can be written by other accounts (mode 0775, group lab); "
        f"close it to them: chmod go-w {parent}"
    )

    grouped(monkeypatch, parent, "ana")
    listing(monkeypatch, LIST)
    assert private.refused_store(store) == (
        f"{parent} can be written by other accounts (mode 0775, an access list); "
        f"close it to them: chmod go-w {parent}"
    )


@pytest.mark.parametrize("sticky", [False, True], ids=["plain", "sticky"])
@pytest.mark.parametrize("exists", [True, False], ids=["existing", "missing"])
def test_a_store_under_another_account_s_ancestor_is_refused(
    tmp_path, monkeypatch, sticky, exists
):
    parent = tmp_path / "theirs"
    parent.mkdir(mode=0o700)
    parent.chmod(0o1777 if sticky else 0o755)
    store = parent / "store"
    if exists:
        store.mkdir(mode=0o700)
    owner = owned_by_another(monkeypatch, parent)

    assert private.refused_store(store) == f"{parent} belongs to {owner}"
    assert private.refused_store(store, made=True) == f"{parent} belongs to {owner}"


def test_a_store_under_the_account_s_own_sticky_ancestor_may_be_used(tmp_path):
    parent = tmp_path / "sticky"
    parent.mkdir(mode=0o700)
    parent.chmod(0o1777)
    store = parent / "store"
    store.mkdir(mode=0o700)

    assert private.refused_store(store) is None


def test_an_intermediate_link_of_another_account_is_refused_and_root_s_is_followed(
    tmp_path, monkeypatch
):
    real = tmp_path / "real"
    real.mkdir(mode=0o700)
    store = real / "store"
    store.mkdir(mode=0o700)
    mid = tmp_path / "mid"
    mid.symlink_to(real)
    owner = owned_by_another(monkeypatch, mid)

    assert private.refused_store(mid / "store") == (
        f"{mid} is a link that belongs to {owner}"
    )

    # A root-owned intermediate link (like /tmp -> private/tmp on macOS) is followed.
    real_lstat = os.lstat

    def root_mid(path, *arguments, **keywords):
        found = real_lstat(path, *arguments, **keywords)
        if os.fspath(path) == os.fspath(mid):
            return os.stat_result((*found[:4], 0, *found[5:10]))
        return found

    monkeypatch.setattr(os, "lstat", root_mid)
    assert private.refused_store(mid / "store") is None


def test_a_link_leading_into_a_writable_ancestor_is_refused(tmp_path):
    opened = tmp_path / "open"
    opened.mkdir(mode=0o700)
    opened.chmod(0o777)
    target = opened / "real"
    target.mkdir(mode=0o700)
    mid_link = tmp_path / "mid"
    mid_link.symlink_to(opened)
    leaf_link = tmp_path / "leaf"
    leaf_link.symlink_to(target)
    refused = (
        f"{opened} can be written by other accounts (mode 0777); close it to them: "
        f"chmod go-w {opened}"
    )

    assert private.refused_store(mid_link / "real") == refused
    assert private.refused_store(leaf_link) == refused


def test_the_root_folder_and_a_relative_store_path_are_judged(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    store = tmp_path / "rel"
    store.mkdir(mode=0o700)

    assert private.refused_store(Path("rel")) is None

    vanished = tmp_path / "vanished"
    vanished.mkdir(mode=0o700)
    monkeypatch.chdir(vanished)
    vanished.rmdir()
    assert private.refused_store(Path("rel")) is None
    assert private.refused_store(Path("rel"), made=True) == gone(Path("rel"))
    monkeypatch.chdir(tmp_path)

    monkeypatch.setattr(private, "uid", lambda: 1001)
    assert private.refused_store(Path("/")) == f"/ belongs to {pwd.getpwuid(0).pw_name}"


@pytest.mark.parametrize("name", ["projects", "jobs"])
def test_a_writable_store_folder_entry_is_refused(tmp_path, monkeypatch, name):
    store = tmp_path / "store"
    store.mkdir(mode=0o700)
    store.chmod(0o755)
    entry = store / name
    entry.mkdir(mode=0o700)
    entry.chmod(0o777)

    assert private.refused_store(store) == (
        f"{entry} can be written by other accounts (mode 0777); close it to them: "
        f"chmod 700 {entry}"
    )

    entry.chmod(0o775)
    grouped(monkeypatch, entry, "lab")
    assert private.refused_store(store) == (
        f"{entry} can be written by other accounts (mode 0775, group lab); "
        f"close it to them: chmod 700 {entry}"
    )


def test_what_another_account_left_in_an_open_folder_is_refused_once_it_is_closed(
    tmp_path, monkeypatch
):
    store = Store(tmp_path / "store")
    store.root.mkdir(mode=0o700)
    store.projects.mkdir(mode=0o700)
    store.projects.chmod(0o777)
    planted = store.projects / "lab.json"
    planted.write_text(
        '{"locations": {"here": {"kind": "local", "setup": ["touch /x"]}}}',
        encoding="utf-8",
    )
    owner = held_by_another(monkeypatch, planted)

    assert private.refused_store(store.root) == (
        f"{store.projects} can be written by other accounts (mode 0777); close it "
        f"to them: chmod 700 {store.projects}"
    )

    store.projects.chmod(0o700)

    assert private.refused_store(store.root) is None
    assert store.read_projects().refused == {"lab": f"belongs to {owner}"}


def linked_entry(tmp_path, name):
    """A closed store whose entry ``name`` is a link to a closed folder elsewhere."""
    store = tmp_path / "store"
    store.mkdir(mode=0o700)
    elsewhere = tmp_path / "disk" / name
    elsewhere.mkdir(parents=True, mode=0o700)
    entry = store / name
    entry.symlink_to(elsewhere)
    return store, entry, elsewhere


@pytest.mark.parametrize("name", ["projects", "jobs"])
def test_the_account_s_own_link_at_a_folder_entry_is_followed(tmp_path, name):
    store, entry, elsewhere = linked_entry(tmp_path, name)

    assert private.refused_store(store) is None

    further = tmp_path / "further"
    further.symlink_to(elsewhere)
    entry.unlink()
    entry.symlink_to(further)
    assert private.refused_store(store) is None


@pytest.mark.parametrize("name", ["projects", "jobs"])
def test_a_link_at_a_folder_entry_to_what_others_can_write_is_refused(tmp_path, name):
    store, entry, elsewhere = linked_entry(tmp_path, name)

    elsewhere.chmod(0o777)
    assert private.refused_store(store) == (
        f"{entry} is a link to {elsewhere}, which can be written by other accounts "
        f"(mode 0777); close it to them: chmod 700 {elsewhere}"
    )

    elsewhere.chmod(0o700)
    elsewhere.parent.chmod(0o777)
    assert private.refused_store(store) == (
        f"{elsewhere.parent} can be written by other accounts (mode 0777); close it "
        f"to them: chmod go-w {elsewhere.parent}"
    )


def test_a_link_at_a_folder_entry_to_another_account_s_folder_is_refused(
    tmp_path, monkeypatch
):
    store, entry, elsewhere = linked_entry(tmp_path, "jobs")
    owner = owned_by_another(monkeypatch, elsewhere)

    assert private.refused_store(store) == (
        f"{entry} is a link to {elsewhere}, which belongs to {owner}"
    )


def test_another_account_s_link_at_a_folder_entry_or_behind_it_is_refused(
    tmp_path, monkeypatch
):
    store, entry, elsewhere = linked_entry(tmp_path, "jobs")
    behind = tmp_path / "behind"
    behind.symlink_to(elsewhere)
    entry.unlink()
    entry.symlink_to(behind)
    owner = owned_by_another(monkeypatch, behind)

    assert private.refused_store(store) == f"{behind} is a link that belongs to {owner}"

    owned_by_another(monkeypatch, entry)
    assert private.refused_store(store) == f"{entry} belongs to {owner}; move it away"


@pytest.mark.parametrize("name", ["projects", "jobs"])
@pytest.mark.parametrize("target", [".", "..", "kept"])
def test_a_link_at_a_folder_entry_to_the_store_or_around_it_is_refused(
    tmp_path, name, target
):
    # A projects entry that led to the store itself would take server.json for
    # a project, which a delete of that project would then remove.
    store = tmp_path / "store"
    (store / "kept").mkdir(parents=True, mode=0o700)
    store.chmod(0o700)
    tmp_path.chmod(0o700)
    entry = store / name
    entry.symlink_to(target)

    assert private.refused_store(store) == (
        f"{entry} is a link to {store / target}, which holds the store or lies "
        "in it; link it to a folder of its own"
    )


@pytest.mark.parametrize("above", [False, True])
def test_a_link_at_a_folder_entry_to_the_home_folder_is_refused(
    tmp_path, monkeypatch, above
):
    # The folder a link leads to is closed to AI programs: the whole home
    # folder would be.
    store, entry, _ = linked_entry(tmp_path, "projects")
    homes = tmp_path / "homes"
    home = homes / "me"
    home.mkdir(parents=True, mode=0o700)
    homes.chmod(0o755)
    monkeypatch.setenv("HOME", str(home))
    target = homes if above else home
    entry.unlink()
    entry.symlink_to(target)

    assert private.refused_store(store) == (
        f"{entry} is a link to {target}, which holds your home folder; link it "
        "to a folder of its own"
    )


def test_a_link_at_a_folder_entry_to_no_folder_is_refused(tmp_path):
    store, entry, elsewhere = linked_entry(tmp_path, "projects")
    elsewhere.rmdir()
    said = f"{entry} is a link to {elsewhere}, which is not a folder; move it away"

    assert private.refused_store(store) == said

    elsewhere.write_text("{}", encoding="utf-8")
    assert private.refused_store(store) == said


@pytest.mark.parametrize("name", ["server.json", "ai.json", "ai.lock"])
def test_a_link_at_a_file_entry_is_never_followed(tmp_path, name):
    store = tmp_path / "store"
    store.mkdir(mode=0o700)
    real = tmp_path / name
    real.write_text("{}", encoding="utf-8")
    (store / name).symlink_to(real)

    assert private.refused_store(store) == (
        None
        if name in private.LOCK_ENTRIES
        else f"{store / name} is a link; move it away"
    )


@pytest.mark.parametrize("name", ["server.json", "ai.json", "ai.lock"])
def test_a_writable_store_file_entry_is_refused(tmp_path, monkeypatch, name):
    store = tmp_path / "store"
    store.mkdir(mode=0o700)
    store.chmod(0o755)
    entry = store / name
    entry.write_text("{}", encoding="utf-8")
    entry.chmod(0o666)

    assert private.refused_store(store) == (
        f"{entry} can be written by other accounts (mode 0666); close it to them: "
        f"chmod 600 {entry}"
    )

    entry.chmod(0o664)
    grouped(monkeypatch, entry, "ana")
    listing(monkeypatch, LIST)
    assert private.refused_store(store) == (
        f"{entry} can be written by other accounts (mode 0664, an access list); "
        f"close it to them: chmod 600 {entry}"
    )


def test_refused_folder_without_create_checks_without_making_folder(private_root):
    missing = private.folder()

    assert private.refused_folder(missing, create=False) == f"{missing} is not there"
    assert not missing.exists()

    blocker = private_root / "blocker"
    blocker.write_text("", encoding="utf-8")
    blocked = blocker / "sub"
    assert private.refused_folder(blocked, create=False) == (
        f"{blocked} cannot be read: {os.strerror(errno.ENOTDIR)}"
    )

    missing.mkdir(mode=0o700)
    assert private.refused_folder(missing, create=False) is None
