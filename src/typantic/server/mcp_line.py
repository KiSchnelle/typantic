"""``mcp NAME``: what an AI program starts to reach the running server.

An AI program starts the command by itself, each time it opens, and speaks MCP
to it over standard input and output: one JSON-RPC 2.0 message per line each
way, and nothing else on standard output. The command answers each message
itself, as ``mcp_messages`` answers a message in either of MCP's forms, and
knows the tools by itself, so that an AI program has them also while no
server runs.

Each call of a tool is passed on to the store's server through its private
file, in a bounded pool of workers, at most ``AT_ONCE`` at a time; the reading thread
answers everything else at once, and the answers are written in the order they
are ready. A call starts from nothing: the store's folder is checked,
``server.json`` read anew, its host compared with this machine's, the private
folder checked and the file connected to, one connection per call, so that a
server started, stopped or upgraded meanwhile is found as it is now. What is in
the way is answered as one sentence the AI reads. The command never takes the
store's lock and never connects to the page's port.

The module imports, here at its top, the standard library, pydantic,
``private`` and ``mcp_messages``, and none of the server's other modules: the
command starts with everything it needs, so that it answers an AI program's
opening at once and reads nothing from a Python environment replaced under it
while it runs.
"""

import http.client
import json
import os
import queue
import socket
import sys
import threading
import traceback
from collections.abc import Sequence
from importlib import metadata
from pathlib import Path
from typing import BinaryIO, Final, NamedTuple

from pydantic import JsonValue

from .._names import APPS_GROUP, PACKAGE
from . import Mcp, private
from .mcp_messages import (
    CANCELLED,
    Answer,
    Handling,
    Message,
    Notified,
    Passed,
    Told,
    dumps,
    fault,
    is_id,
    key,
    loads,
    unparsed,
)

AT_ONCE: Final = 32
"""The most calls passed on at one time; a call beyond waits for one to end."""

CALL_TIMEOUT: Final = 300
"""The seconds a call may take to be answered."""

NO_SERVER: Final = (
    "No server is running for this store. Tell the person, who starts it in a "
    "terminal of their own."
)
"""What a call answers where no server of the store runs."""

ELSEWHERE: Final = (
    "This store's server was started last on {}; this command reaches it only "
    "there, and only while it runs. Tell the person."
)
"""What a call answers where the store's server was started on another machine."""

UNREACHABLE: Final = "This command cannot reach the server: {}. Tell the person."
"""What a call answers where the store's folder or the private folder may not be
used, and why."""

GONE: Final = "The server runs, but its private file is gone. Tell the person."
"""What a call answers where the server runs and its private file does not."""

ENDED: Final = (
    "The server ended before it answered this call, which may have been carried "
    "out. Tell the person; once it runs again, call again (launch_job with the "
    "same key starts nothing new)."
)
"""What a call answers whose connection broke once it was sent."""

SILENT: Final = (
    f"The server did not answer this call within {CALL_TIMEOUT} s. Tell the person."
)
"""What a call answers that got no answer in time."""

UNREAD: Final = (
    "The server answered this call in a way this command cannot read (status {}). "
    "Tell the person."
)
"""What a call answers whose answer holds no text the AI could read."""


class Started(NamedTuple):
    """What the command reads at its start.

    ``version`` is the package's, ``names`` the installed tools' names, sorted
    and once each, ``caller`` the AI program's name, and ``store`` the store's
    folder as ``private.store_root`` gives it.
    """

    version: str
    names: Sequence[str]
    caller: str
    store: Path


def run(settings: Mcp) -> None:
    """Speak MCP over standard input and output until the input ends.

    It reads the package's version, the installed tools' names from their
    entry points (no tool is started) and the store's folder, then answers
    each line of standard input; ``sys.stdout`` points to standard error while
    it runs, so that standard output carries MCP's messages alone.
    """
    started = Started(
        version=metadata.version(PACKAGE),
        names=sorted({entry.name for entry in metadata.entry_points(group=APPS_GROUP)}),
        caller=settings.name,
        store=private.store_root(settings.store),
    )
    shown = sys.stdout
    output = shown.buffer
    sys.stdout = sys.stderr
    try:
        Line(sys.stdin.buffer, output, started).read()
    finally:
        sys.stdout = shown


class Line:
    """The command's conversation with one AI program, over its input and output.

    ``read`` answers each line of ``reading`` until it ends; each answer is one
    line of compact JSON on ``writing``, written whole under one lock and
    flushed. Once the input has ended, nothing more is written. What a message
    asks for is ``Handling``'s; a line holds the workers of its calls, the
    calls cancelled and the private file.
    """

    def __init__(self, reading: BinaryIO, writing: BinaryIO, started: Started) -> None:
        """Take the input, the output and what the start read."""
        self.reading = reading
        self.writing = writing
        self.started = started
        self.handling = Handling(started.version, started.names, started.caller)
        self.ended = False
        self._written = threading.Lock()
        self._watched = threading.Lock()
        self._under_way: dict[str, threading.Event] = {}
        self._queued: queue.SimpleQueue[tuple[Passed, threading.Event] | None] = (
            queue.SimpleQueue()
        )
        self._workers = 0
        self._hosted = threading.Lock()
        self._host: str | None = None

    def read(self) -> None:
        """Answer each line of input until the input ends."""
        for line in self.reading:
            self.take(line)
        with self._written, self._watched:
            self.ended = True
            workers = self._workers
        for _ in range(workers):
            self._queued.put(None)

    def take(self, line: bytes) -> None:
        """Answer one line of input, where it asks for an answer.

        An empty line, a notification and an answer from the AI program get
        none. A fault while a request is handled, or while its answer is
        written, answers ``Internal error``, with the traceback on standard
        error; a fault while a notification is handled writes the traceback
        alone. The next line is read either way.
        """
        if not line.strip():
            return
        try:
            message = loads(line)
        except ValueError:
            self.write(unparsed().message)
            return
        taken = self.handling.take(message)
        if isinstance(taken, Answer):
            self.answer(taken.message)
        elif isinstance(taken, Notified):
            try:
                self._notified(taken.message)
            except Exception:  # noqa: BLE001 - one notification's fault, told
                traceback.print_exc()
        elif taken is not None:
            try:
                self._call(taken)
            except Exception:  # noqa: BLE001 - one request's fault, told; the next is read
                traceback.print_exc()
                self.write(fault(taken.rid))

    def _notified(self, message: dict[str, JsonValue]) -> None:
        """Take a notification: a call that is cancelled gets no answer written.

        A ``requestId`` that is neither a text nor a number names no call.
        """
        params = message.get("params")
        if (
            message.get("method") != CANCELLED
            or not isinstance(params, dict)
            or not is_id(params.get("requestId"))
        ):
            return
        cancelled = key(params["requestId"])
        with self._watched:
            flag = self._under_way.get(cancelled)
            if flag is not None:
                flag.set()

    def _call(self, asked: Passed) -> None:
        """Queue a call of a tool for the bounded pool of daemon workers."""
        flag = threading.Event()
        with self._watched:
            spawn = self._workers < AT_ONCE
            if spawn:
                self._workers += 1
        if spawn:
            try:
                threading.Thread(target=self._work, daemon=True).start()
            except BaseException:
                with self._watched:
                    self._workers -= 1
                raise
        with self._watched:
            self._under_way[key(asked.rid)] = flag
            self._queued.put((asked, flag))

    def _work(self) -> None:
        """Run queued calls one by one until the end sentinel arrives."""
        while (item := self._queued.get()) is not None:
            asked, flag = item
            self._calling(asked, flag)

    def _calling(self, asked: Passed, flag: threading.Event) -> None:
        """Pass a call on unless cancelled before it starts; write its answer.

        A call cancelled while queued is skipped without calling the server;
        one cancelled while running has its answer dropped.
        """
        call_key = key(asked.rid)
        with self._watched:
            skip = flag.is_set() or self.ended
            if skip and self._under_way.get(call_key) is flag:
                self._under_way.pop(call_key, None)
        if skip:
            return
        try:
            told = self.passed(asked.tool, asked.arguments)
            answer = self.handling.result(asked.rid, told, modern=asked.modern)
        except Exception:  # noqa: BLE001 - one call's fault, told; the others go on
            traceback.print_exc()
            answer = fault(asked.rid)
        with self._watched:
            if self._under_way.get(call_key) is flag:
                self._under_way.pop(call_key, None)
        if not flag.is_set():
            self.answer(answer)

    def passed(self, tool: str, arguments: dict[str, JsonValue]) -> Told:
        """A call passed on through the store's server's private file; its answer.

        The store's folder is checked first: one that another account can
        replace, or whose top holds what another account put there, is not
        read. ``server.json`` is then read anew; its host is
        compared with this machine's, the private file's folder is checked and
        the file connected to. Where the folder or the file fails, a server
        whose process has ended, or is another account's, is no server.
        """
        refused = private.refused_store(self.started.store)
        if refused is not None:
            return _refused(UNREACHABLE.format(refused))
        served = private.read_served(self.started.store / "server.json")
        if served is None:
            return _refused(NO_SERVER)
        if served["host"] != self.host():
            return _refused(ELSEWHERE.format(served["host"]))
        file = served.get("socket")
        missing = GONE
        if file is not None:
            reason = private.refused_folder(Path(file).parent, create=False)
            if reason is not None:
                missing = UNREACHABLE.format(reason)
            elif (told := self._posted(Path(file), tool, arguments)) is not None:
                return told
        return _refused(missing if _alive(served["pid"]) else NO_SERVER)

    def _posted(
        self, file: Path, tool: str, arguments: dict[str, JsonValue]
    ) -> Told | None:
        """A call sent to the private file and its answer; None where it cannot connect.

        It is one ``POST /call`` on a connection of its own, which nothing else
        uses. The body is compact JSON in UTF-8, and holds 1 MiB at most there,
        as at an address. A call sent compact in UTF-8, as MCP's clients send
        it, goes on as long as it came to within some 150 bytes, its tool and
        arguments under an envelope of the command's own, but for a number
        written with a one-digit negative exponent, which goes on a byte
        longer (``1e-7`` as ``1e-07``); one sent with spaces or escaped
        characters goes on shorter. A lone surrogate, which UTF-8 cannot hold,
        is written as its JSON escape, which the server refuses.
        """
        connection = _Privately(file)
        try:
            try:
                connection.connect()
            except TimeoutError:
                return _refused(SILENT)
            except OSError:
                return None
            body = {
                "version": self.started.version,
                "caller": self.started.caller,
                "tool": tool,
                "arguments": arguments,
            }
            try:
                connection.request(
                    "POST",
                    "/call",
                    body=json.dumps(
                        body, ensure_ascii=False, separators=(",", ":")
                    ).encode("utf-8", "backslashreplace"),
                    headers={"Content-Type": "application/json"},
                )
                answered = connection.getresponse()
                content = answered.read()
            except TimeoutError:
                return _refused(SILENT)
            except (OSError, http.client.HTTPException):
                return _refused(ENDED)
        finally:
            connection.close()
        return _read(answered.status, content)

    def host(self) -> str:
        """This machine's name, asked for at the first call that needs it.

        The name is kept once ``hostname -f`` answered, or was not asked. A
        short name taken because it did not answer in time, or failed, serves
        this call alone, and the next call asks again.
        """
        with self._hosted:
            if self._host is None:
                found = private.host()
                if not found.answered:
                    return found.name
                self._host = found.name
            return self._host

    def answer(self, message: Message) -> None:
        """Write a request's answer; where it cannot be written, ``Internal error``.

        That fault, as a value nested deeper than JSON is written, has its
        traceback on standard error, and the error is written under the
        answer's id: the request's where that is a text or a number, else null.
        """
        try:
            self.write(message)
        except Exception:  # noqa: BLE001 - one answer's fault, told; the next is read
            traceback.print_exc()
            self.write(fault(message.get("id")))

    def write(self, message: Message) -> None:
        """Write one message as a line of compact JSON, whole, and flush it.

        Nothing is written once the input has ended.
        """
        line = dumps(message) + b"\n"
        with self._written:
            if self.ended:
                return
            try:
                self.writing.write(line)
                self.writing.flush()
            except (OSError, ValueError):
                # The output is closed: the AI program has gone. The reading
                # thread may be waiting on its input, so the process ends here,
                # from whichever thread found it.
                os._exit(0)


class _Privately(http.client.HTTPConnection):
    """A connection to a server through its private file."""

    def __init__(self, file: Path) -> None:
        """Take the file; it is connected to on ``connect``."""
        super().__init__("localhost", timeout=CALL_TIMEOUT)
        self.file = file

    def connect(self) -> None:
        """Connect to the file, waiting at most ``CALL_TIMEOUT`` for each step."""
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(os.fspath(self.file))


def _read(status: int, content: bytes) -> Told:
    """What the server answered: a result (200) or a refusal with its text.

    An answer that holds no text the AI could read, such as a fault of the
    server's own, is said with its status.
    """
    try:
        document = loads(content)
    except ValueError:
        document = None
    if isinstance(document, dict) and isinstance(text := document.get("text"), str):
        if status != 200:  # noqa: PLR2004 - HTTP's OK
            return _refused(text)
        if "data" in document:
            return Told(text, document["data"], refused=False)
    return _refused(UNREAD.format(status))


def _alive(pid: int) -> bool:
    """Whether a process of this account runs with this pid."""
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except (ProcessLookupError, PermissionError):
        return False
    return True


def _refused(sentence: str) -> Told:
    """A sentence the AI reads in place of a result."""
    return Told(sentence, None, refused=True)
