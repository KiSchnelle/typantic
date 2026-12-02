"""``serve``: one server for one store, on 127.0.0.1 and on its private file.

A start takes a store only where its folder is the account's own and closed to
other accounts' writes, and what it reads at the folder's top is the account's
own, before anything of it is read or written, and judges the folder again once
it is made or found. The store is
locked with ``flock`` on ``server.json``, held by a descriptor that nothing
closes: the kernel releases it when the process ends, however it ends, after
all the process did with the store. The file is opened without following a
link at its name, a link there replaced by the file, and is rewritten in place
and never replaced, since a rename would leave the lock on the old file. From
the banner on, SIGINT and SIGTERM are the main thread's. Two uvicorn servers
serve, each in a thread of its own: the page's on the port, where each AI
program also has its address, and the AI programs' calls through the command on
the private file, which the keeper makes again where it goes, since uvicorn
takes its sockets only when it starts. starlette and uvicorn are imported only
once the server starts.
"""

import contextlib
import fcntl
import json
import os
import secrets
import signal
import socket
import sys
import threading
import traceback
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path
from types import FrameType
from typing import TYPE_CHECKING, Final, NamedTuple

from pydantic import JsonValue

from .._names import SCRIPT
from . import Serve, ai, private
from .brand import Branding, read_brands
from .jobs import Jobs
from .private import Served, host_name, read_served, store_root
from .store import Store, opened_without_link
from .tools import Tool, Tools

if TYPE_CHECKING:  # pragma: no cover - read by type checkers, never run
    import uvicorn

HOST: Final = "127.0.0.1"
"""The address the server listens on."""

FIRST_PORT: Final = 61000
"""The first port of the stretch tried where none is asked for."""

LAST_PORT: Final = 65535
"""The last port of the stretch."""

GRACE: Final = 2
"""The seconds uvicorn gives what is still open once the operations have ended."""

SIGNALS: Final = (signal.SIGINT, signal.SIGTERM)
"""The signals that stop the server."""

FORWARD: Final = "-o ExitOnForwardFailure=yes"
"""The tunnel line's first option: ssh ends where it cannot forward the port,
as where the laptop's port is taken, over running on without the forward, so
that the page's address and the AI programs' never go to whatever holds it."""

ALIVE: Final = "-o ServerAliveInterval=30"
"""The tunnel line's option: ssh asks the other side every 30 s and ends after
about a minute and a half without an answer, so that a dead tunnel is seen."""

KEEP: Final = 2.0
"""The seconds the keeper waits between two checks of the private file."""

UNREACHABLE: Final = "AI programs reach this server only by address: {}"
"""What is said where the private file cannot be made, and why."""

REMADE: Final = "The private file {} is made again."
"""What the keeper says once it has made the private file again."""

SHOWN: Final = 5
"""How many folders the banner names that are not jobs; the rest are counted."""

ONE: Final = (
    "  The address lets anyone who has it act as you; keep it private.",
    "  The address is valid until this server stops.",
)
"""The banner's last two lines, where it prints the page's address alone."""

SEVERAL: Final = (
    (
        "  These addresses let anyone who has one act as you or as that AI "
        "program; keep them private."
    ),
    "  They are valid until this server stops.",
)
"""The banner's last two lines, where it also prints the AI programs' addresses."""


class _Refused(Exception):  # noqa: N818 - a start that is refused
    """A start that is refused; its message is the line printed."""


def serve(settings: Serve) -> None:
    """Serve the installed tools from a store until the process is stopped.

    Raises:
        SystemExit: The start is refused (status 1), after one line
            ``error: <message>`` on standard error.
    """
    try:
        _start(settings)
    except _Refused as refused:
        sys.stderr.write(f"error: {refused}\n")
        raise SystemExit(1) from None


def _start(settings: Serve) -> None:
    store = Store(store_root(settings.store))
    refused = private.refused_store(store.root)
    if refused is not None:
        raise _Refused(refused)
    _make_folders(store)
    file = store.root / "server.json"
    held = _lock(file)
    with _listen(settings.port, _kept_port(file)) as listening:
        port: int = listening.getsockname()[1]
        host = host_name()
        door = private.path(host, store.root)
        kept = _Private(door, private.make(door))
        try:
            served = Served(
                format=1, port=port, host=host, pid=os.getpid(), socket=str(door)
            )
            _record(held, file, served)
            _write_default(store)
            tools = Tools()
            described = tools.read()
            branding = read_brands()
            jobs = Jobs(store, tools)
            jobs.follow()
            token = secrets.token_urlsafe(18)
            secret = secrets.token_bytes(32)
            with _signals() as stop:
                sys.stdout.write(
                    banner(
                        store.root,
                        host,
                        described,
                        brands=branding.lines,
                        not_jobs=jobs.not_jobs,
                        copies=jobs.copies,
                        unread=ai.problem(store),
                        states=[summary["state"] for summary in jobs.summaries()],
                        addresses=[
                            (name, ai.key(secret, name, program.tag))
                            for name, program in sorted(ai.known(store).items())
                        ],
                        unreachable=kept.said,
                        port=port,
                        token=token,
                        user=private.user_name(),
                    )
                )
                sys.stdout.flush()
                _run(
                    tools,
                    store,
                    jobs,
                    token,
                    secret,
                    (host, branding),
                    listening,
                    kept,
                    stop,
                )
        finally:
            kept.stop()
    _end(stop.signal)


class _Stop:
    """The first SIGINT or SIGTERM since the banner, and what wakes the main thread.

    The main thread waits by reading a pipe. A signal writes its number into it
    (``signal.set_wakeup_fd``), whichever thread the kernel gave it to, and the
    server's thread writes a byte when it ends, so the main thread wakes for
    either. The handler, run by the main thread, records the first signal in
    ``signal``.
    """

    def __init__(self) -> None:
        """Open the pipe; no signal has come."""
        self.signal: int | None = None
        self._woken, self.wake = os.pipe()
        os.set_blocking(self.wake, False)

    def handle(self, number: int, _frame: FrameType | None) -> None:
        """Record the first signal; a later one changes nothing."""
        if self.signal is None:
            self.signal = number

    def ended(self) -> None:
        """Wake the main thread: the server's thread has ended."""
        os.write(self.wake, b"\0")

    def wait(self) -> None:
        """Wait for a signal, or for the server's thread to end."""
        os.read(self._woken, 1)

    def close(self) -> None:
        """Close the pipe."""
        os.close(self._woken)
        os.close(self.wake)


@contextlib.contextmanager
def _signals() -> Iterator[_Stop]:
    """Take SIGINT and SIGTERM while the context lasts, whatever they were before.

    A start that inherited SIGINT ignored (a background job of a shell that is
    not interactive) is stopped by it all the same.
    """
    stop = _Stop()
    before = {number: signal.signal(number, stop.handle) for number in SIGNALS}
    woken = signal.set_wakeup_fd(stop.wake, warn_on_full_buffer=False)
    try:
        yield stop
    finally:
        signal.set_wakeup_fd(woken)
        for number, handler in before.items():
            signal.signal(number, handler)
        stop.close()


class _Serving(NamedTuple):
    """A server of the private file: uvicorn's, its thread, its ``closing``.

    ``closing`` is its application's: once set, the calls that wait end.
    """

    server: "uvicorn.Server"
    thread: threading.Thread
    closing: threading.Event


class _Private:
    """The private file, and the server of its own that serves it.

    ``said`` is why the file cannot be made, as last said; None while the
    file is served. Its keeper checks the file every ``KEEP``
    seconds and makes it again where it is not the socket bound.
    """

    def __init__(self, file: Path, found: private.Bound | str) -> None:
        """Take the file, and the socket bound at it or why it is not."""
        self.file = file
        self.bound = found if isinstance(found, private.Bound) else None
        self.said = found if isinstance(found, str) else None
        self.serving: _Serving | None = None

    def serve(self, start: Callable[[socket.socket], _Serving]) -> None:
        """Serve the socket bound, where there is one, as ``start`` serves one."""
        if self.bound is not None:
            self.serving = start(self.bound.socket)

    def keep(self, start: Callable[[socket.socket], _Serving]) -> None:
        """One check of the private file: where it is not served, it is made again.

        A path that holds the socket bound, served by a thread that runs, is
        left as it is. Otherwise the calls that wait end, the old server stops,
        the folder is checked and the file bound again, and a new server serves
        it, as ``start`` serves one. Each change is said once on standard
        error.
        """
        if (
            self.bound is not None
            and self.serving is not None
            and self.serving.thread.is_alive()
            and private.holds(self.file, self.bound)
        ):
            return
        self.end()
        self.bound = None
        found = private.make(self.file)
        if isinstance(found, str):
            if found != self.said:
                sys.stderr.write(f"{UNREACHABLE.format(found)}\n")
            self.said = found
            return
        self.bound = found
        self.serving = start(found.socket)
        self.said = None
        sys.stderr.write(f"{REMADE.format(self.file)}\n")

    def end(self) -> None:
        """End the calls that wait, stop the private server, close its socket."""
        serving, self.serving = self.serving, None
        if serving is not None:
            serving.closing.set()
            serving.server.should_exit = True
            serving.thread.join()
        if self.bound is not None:
            self.bound.socket.close()

    def stop(self) -> None:
        """End it, and remove the file where its path still holds the socket bound."""
        self.end()
        if self.bound is not None:
            private.remove(self.file, self.bound)


def _keeping(
    kept: _Private,
    start: Callable[[socket.socket], _Serving],
    stopped: threading.Event,
) -> None:
    """Check the private file every ``KEEP`` seconds until stopped.

    A check that fails is told on standard error, and the next one runs.
    """
    while not stopped.wait(KEEP):
        try:
            kept.keep(start)
        except Exception:  # noqa: BLE001 - the next check tries again
            traceback.print_exc()


def _run(  # noqa: PLR0913, PLR0917 - what the applications of one start are made of
    tools: Tools,
    store: Store,
    jobs: Jobs,
    token: str,
    secret: bytes,
    shown: tuple[str, Branding],
    listening: socket.socket,
    kept: _Private,
    stop: _Stop,
) -> None:
    """Serve the applications until a signal stops the server.

    ``token`` and ``secret`` are this start's, which live in memory only;
    ``shown`` is the host's name and the brand the page shows. The page's
    application is served on the bound port, the AI programs' on the private
    file, each by a uvicorn server in a thread of its own, and the keeper
    checks the file in a third. Both applications take one ``Calls``.

    At a signal, the keeper stops; the jobs halt (no operation begins, those
    under way end and are answered, the calls that wait end); then both servers
    stop, and the page's lifespan stops the watcher's thread. What fails once
    the page's server has started, as a thread that cannot start, is followed
    by the same steps, the keeper's where it started, and is then raised.

    Raises:
        BaseException: What ended the page's server's thread, or what failed
            once it had started, raised again.
    """
    import uvicorn  # noqa: PLC0415 - imported only once the server starts

    from .ai_calls import Calls  # noqa: PLC0415 - it imports starlette
    from .http import (  # noqa: PLC0415 - it imports starlette
        application,
        cookie_name,
        private_application,
    )

    host, branding = shown
    cookie = cookie_name(host, store.root)
    calls = Calls(tools, store, jobs, port=listening.getsockname()[1])
    made = application(
        tools,
        store,
        jobs,
        calls=calls,
        secret=secret,
        token=token,
        cookie=cookie,
        machine=host,
        branding=branding,
    )
    config = uvicorn.Config(
        made,
        log_level="warning",
        access_log=False,
        timeout_graceful_shutdown=GRACE,
    )
    server = uvicorn.Server(config)
    failed: list[BaseException] = []

    def started(bound: socket.socket) -> _Serving:
        closing = threading.Event()
        door = private_application(calls, jobs, closing=closing)
        privately = uvicorn.Server(
            uvicorn.Config(
                door,
                lifespan="off",
                log_level="warning",
                access_log=False,
                timeout_graceful_shutdown=GRACE,
            )
        )

        def serving_privately() -> None:
            try:
                privately.run(sockets=[bound])
            except BaseException:  # noqa: BLE001 - told; the keeper starts another
                traceback.print_exc()

        thread = threading.Thread(target=serving_privately, name="private")
        thread.start()
        return _Serving(privately, thread, closing)

    def serving() -> None:
        try:
            server.run(sockets=[listening])
        except BaseException as error:  # noqa: BLE001 - raised in the main thread
            failed.append(error)
        finally:
            stop.ended()

    thread = threading.Thread(target=serving, name="server")
    thread.start()
    keeping = threading.Event()
    keeper = threading.Thread(
        target=_keeping, args=(kept, started, keeping), name="keeper"
    )
    try:
        kept.serve(started)
        keeper.start()
        stop.wait()
    finally:
        keeping.set()
        if keeper.ident is not None:
            keeper.join()
        jobs.halt()
        server.should_exit = True
        kept.end()
        thread.join()
        kept.stop()
    if failed:
        raise failed[0]


def _end(number: int | None) -> None:
    """End as the signal that stopped the server asks.

    SIGINT ends as any interrupted command of the package (status 130), and SIGTERM
    by SIGTERM itself, its default.
    """
    if number == signal.SIGINT:
        raise KeyboardInterrupt
    if number == signal.SIGTERM:
        signal.signal(signal.SIGTERM, signal.SIG_DFL)
        signal.raise_signal(signal.SIGTERM)


def _make_folders(store: Store) -> None:
    """Make the store's missing parents, the store, ``projects/`` and ``jobs/``.

    A folder that another start or command made meanwhile is taken as made. The
    store's folder is judged again once it is made or found, before anything is
    made in it: a folder another account made at its name since the first
    check is refused as that check refuses it, and so is a name that then
    holds no folder.
    """
    for folder in (*reversed(store.root.parents), store.root):
        _made(folder)
    refused = private.refused_store(store.root, made=True)
    if refused is not None:
        raise _Refused(refused)
    _made(store.projects)
    _made(store.jobs)


def _made(folder: Path) -> None:
    """Make a folder, mode 0700, where none is there; a refusal names it."""
    if folder.is_dir():
        return
    try:
        folder.mkdir(mode=0o700, exist_ok=True)
    except OSError as error:
        msg = f"{folder} cannot be made: {error.strerror}"
        raise _Refused(msg) from None


def _write_default(store: Store) -> None:
    """Write the default project where it is missing; a refusal names its file."""
    try:
        store.write_default()
    except OSError as error:
        msg = f"{store.default} cannot be written: {error.strerror}"
        raise _Refused(msg) from None


def _lock(file: Path) -> int:
    """Open ``server.json`` and take its lock; its descriptor, which nothing closes.

    A link at its name is replaced by the file, never followed.
    """
    try:
        held = opened_without_link(file)
    except OSError as error:
        msg = f"{file} cannot be opened: {error.strerror}"
        raise _Refused(msg) from None
    try:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(held)
        raise _Refused(_served_already(file)) from None
    except OSError as error:
        os.close(held)
        msg = f"{file} cannot be locked: {error.strerror}"
        raise _Refused(msg) from None
    return held


def _served_already(file: Path) -> str:
    """Why a store whose lock another server holds is refused: who serves it."""
    served = read_served(file)
    if served is None:
        return f"{file.parent} is already served (its server.json cannot be read)"
    return (
        f"{file.parent} is already served by pid {served['pid']} on "
        f"{served['host']} at http://{HOST}:{served['port']}"
    )


def _kept_port(file: Path) -> int | None:
    """The port ``server.json`` keeps; None where it holds no such document."""
    served = read_served(file)
    return None if served is None else served["port"]


def _record(held: int, file: Path, served: Served) -> None:
    """Rewrite ``server.json`` in place, through the descriptor that locks it."""
    try:
        os.ftruncate(held, 0)
        os.pwrite(held, f"{json.dumps(served)}\n".encode(), 0)
    except OSError as error:
        msg = f"{file} cannot be written: {error.strerror}"
        raise _Refused(msg) from None


def _listen(port: int | None, kept: int | None) -> socket.socket:
    """A socket listening on 127.0.0.1: at the port asked for, else the first free.

    Without a port asked for, the one the store kept is tried first, then each
    port of the stretch once, in the order :func:`_stretch` gives for this user.
    """
    if port is not None:
        try:
            return _bound(port)
        except OSError as error:
            msg = f"port {port} on {HOST} is taken: {error.strerror}"
            raise _Refused(msg) from None
    tried = [] if kept is None else [kept]
    for candidate in dict.fromkeys([*tried, *_stretch(os.getuid())]):
        with contextlib.suppress(OSError):
            return _bound(candidate)
    msg = (
        f"no port from {FIRST_PORT} to {LAST_PORT} is free on {HOST}; give one "
        "with --port"
    )
    raise _Refused(msg)


def _stretch(user: int) -> list[int]:
    """Every port from 61000 to 65535 once, from where this user's id starts.

    The start is 61000 plus the id modulo the stretch's size; the order goes up
    to 65535 and on from 61000 to the port before the start. Two users on one
    machine rarely start at the same port, and one user tends to get the same.
    """
    start = FIRST_PORT + user % (LAST_PORT - FIRST_PORT + 1)
    return [*range(start, LAST_PORT + 1), *range(FIRST_PORT, start)]


def _bound(port: int) -> socket.socket:
    """A socket bound to a port of 127.0.0.1 and listening.

    ``SO_REUSEADDR`` lets it take the port of a server just stopped.
    """
    listening = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        listening.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listening.bind((HOST, port))
        listening.listen()
    except OSError:
        listening.close()
        raise
    return listening


def banner(  # noqa: PLR0913 - every part of the banner is given, for its test
    store: Path,
    host: str,
    tools: Sequence[Tool],
    *,
    brands: Sequence[str] = (),
    not_jobs: Sequence[str],
    copies: Sequence[str],
    unread: str | None = None,
    states: Sequence[JsonValue],
    addresses: Sequence[tuple[str, str]] = (),
    unreachable: str | None = None,
    port: int,
    token: str,
    user: str,
) -> str:
    """What a start prints: the store, the tools, the jobs, and where to go.

    ``brands`` are the lines that say why a brand is not used; ``unread`` why
    ``ai.json`` cannot be read, None where it can; ``addresses`` the name and
    the key of each AI program added, in the order of their names, a line each,
    and none where there is none; ``unreachable`` why the private file cannot
    be made, None where it is; ``user`` is the person's account, for the line
    that tunnels the port. The last two lines speak of every address the
    banner prints.
    """
    listed = ", ".join(_described(tool) for tool in tools if tool.error is None)
    failed = (
        f"  Not described: {tool.name}: {tool.error}"
        for tool in tools
        if tool.error is not None
    )
    running, queued = states.count("running"), states.count("queued")
    lines = [
        f"{SCRIPT} serves {store} on {host}",
        f"  Tools: {listed or 'none'}",
        *dict.fromkeys(failed),
        *(f"  {line}" for line in brands),
        *_not_jobs(not_jobs, "no readable job.json"),
        *_not_jobs(copies, "its key is another job's"),
        *_unread(store, unread),
        f"  Jobs: {len(states)}; {running} running, {queued} queued",
        *(
            f"  AI program {name}: http://{HOST}:{port}/mcp/{name}/{key}"
            for name, key in addresses
        ),
        *([] if unreachable is None else [f"  {UNREACHABLE.format(unreachable)}"]),
        f"  Open: http://{HOST}:{port}/login?token={token}",
        (
            f"  From another machine, first: ssh -N {FORWARD} {ALIVE} "
            f"-L {port}:{HOST}:{port} {user}@{host}"
        ),
        *(SEVERAL if addresses else ONE),
    ]
    return "".join(f"{line}\n" for line in lines)


def _not_jobs(folders: Sequence[str], why: str) -> list[str]:
    """The line that names folders that are not jobs, and why; none for none."""
    if not folders:
        return []
    named = ", ".join(folders[:SHOWN])
    if len(folders) > SHOWN:
        named += f" and {len(folders) - SHOWN} more"
    return [f"  Not jobs: {named} ({why})"]


def _unread(store: Path, unread: str | None) -> list[str]:
    """The line that says ``ai.json`` cannot be read, and why; none where it can."""
    if unread is None:
        return []
    file = store / ai.FILE
    return [
        f"  Not read: {file}: {unread}; no AI program is known until it is repaired"
    ]


def _described(tool: Tool) -> str:
    """A described tool in the banner: its name, version and count of commands.

    The commands that can be used are counted; those that cannot (their row
    holds an error) are said apart.
    """
    unusable = sum("error" in row for row in tool.commands)
    count = len(tool.commands) - unusable
    commands = f"{count} command" if count == 1 else f"{count} commands"
    if unusable:
        commands += f"; {unusable} cannot be used"
    return f"{tool.name} {tool.version or '(no version)'} ({commands})"
