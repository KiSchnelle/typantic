"""Synthetic inputs and a real server for the manual workflows.

Everything is made under ``artifacts/`` beside this file, which git ignores: one
folder per workflow, made again at each run, with the workflow's store and its
images. A server is the server's command line, run by this Python as a process
of its own on a free port, with its private folder under a short scratch root
of the workflow's own in ``/tmp`` in place of ``/tmp`` itself, so that no
workflow makes or changes anything in the folder the account's real servers
use; the root is removed when the workflow ends. Its token is read from the
banner's ``Open:`` line, and the cookie from its ``/login``. A server whose
Slurm, PBS, ssh and container engines are the tests' stand-ins finds them first
on its PATH, with their state in the workflow's folder.
"""

import contextlib
import http.client
import json
import os
import shutil
import signal
import socket
import struct
import subprocess
import sys
import threading
import time
import zlib
from collections.abc import Callable, Iterator
from importlib import metadata
from pathlib import Path
from typing import Any

from typantic import _names

ARTIFACTS = Path(__file__).parent / "artifacts"
"""Where the workflows' stores and inputs are made."""

SCRIPT = Path(sys.executable).parent / _names.SCRIPT
"""The server's console script, beside the interpreter running the workflows."""

TIMEOUT = 90.0
"""The seconds a request may take: a delete waits up to 60 s."""

ROOTED = f"""
import pathlib
import sys

from {_names.PACKAGE}.server import private

private.ROOT = pathlib.Path(sys.argv.pop(1))
"""
"""What a server's program does first: its private folder's root is its first
argument."""

SERVED = f"""{ROOTED}
from {_names.PACKAGE}.server import app

app.main(sys.argv[1:])
"""
"""The server's command line, its private folder under the root given first."""

KILLED_AT_RESTART = f"""{ROOTED}
import os
import signal

from {_names.PACKAGE}.server import app
from {_names.PACKAGE}.server.store import Store

written = Store.write_record


def write_record(self, record):
    written(self, record)
    if record.run > 1 and record.state is None:
        os.kill(os.getpid(), signal.SIGKILL)


Store.write_record = write_record
app.main(sys.argv[1:])
"""
"""The server's command line, its private folder under the root given first,
whose process sends itself KILL right after a restart wrote the new run's
``job.json``: a server that stops there."""


class Failed(Exception):  # noqa: N818 - a workflow that failed
    """A workflow that did not see what it expected."""


def expect(holds: bool, message: str) -> None:  # noqa: FBT001 - an assertion
    """Fail the workflow with a message where a condition does not hold."""
    if not holds:
        raise Failed(message)


def until(condition: Callable[[], bool], seconds: float, what: str) -> None:
    """Wait until a condition holds, at most some seconds."""
    deadline = time.monotonic() + seconds
    while not condition():
        if time.monotonic() > deadline:
            msg = f"{what} did not happen within {seconds:g} s"
            raise Failed(msg)
        time.sleep(0.2)


def fresh(name: str) -> Path:
    """A workflow's folder, made empty."""
    folder = ARTIFACTS / name
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    return folder


def png() -> bytes:
    """A PNG image of one white pixel."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    header = struct.pack(">IIBBBBB", 1, 1, 8, 0, 0, 0, 0)
    pixels = zlib.compress(b"\x00\xff")
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", pixels)
        + chunk(b"IEND", b"")
    )


def images(folder: Path, count: int = 3, name: str = "images") -> Path:
    """A folder of tiny PNG images in a folder, ``sail_0001.png`` onwards."""
    made = folder / name
    made.mkdir()
    for number in range(1, count + 1):
        (made / f"sail_{number:04d}.png").write_bytes(png())
    return made


def free_port() -> int:
    """A port of 127.0.0.1 that nothing listens on now."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port: int = probe.getsockname()[1]
        return port


class Server:
    """The real server, started on a store, and logged in to."""

    def __init__(  # noqa: PLR0913 - a server's store, port, output, root, program
        self,
        store: Path,
        port: int | None,
        errors: Path,
        root: Path,
        *,
        program: str = SERVED,
        env: dict[str, str] | None = None,
    ) -> None:
        """Start the server and read its banner; log in with its token.

        The server is Python running ``program``, the server's command line by
        default, with its private folder under ``root``, in this process's
        environment or the one given.
        """
        arguments = ["--port", str(port)] if port is not None else []
        self.errors = errors.open("ab")
        self.process = subprocess.Popen(
            [
                sys.executable,
                "-c",
                program,
                str(root),
                "serve",
                "--store",
                str(store),
                *arguments,
            ],
            stdout=subprocess.PIPE,
            stderr=self.errors,
            env=env,
        )
        self.banner = self._banner()
        opened = next(line for line in self.banner if "Open: " in line)
        address = opened.split("Open: ", 1)[1]
        self.port = int(address.split(":")[2].split("/")[0])
        self.token = address.split("token=", 1)[1]
        status, headers, _ = self._ask("GET", f"/login?token={self.token}", None, {})
        expect(status == 303, f"/login answered {status}")
        self.cookie = headers["set-cookie"].split(";")[0]

    def _banner(self) -> list[str]:
        lines: list[str] = []
        stream = self.process.stdout
        if stream is None:
            msg = "the server has no standard output"
            raise Failed(msg)
        while not lines or not lines[-1].endswith("valid until this server stops."):
            line = stream.readline().decode()
            if not line:
                shown = [
                    each
                    for each in lines
                    if "token=" not in each and "/mcp/" not in each
                ]
                msg = f"the server printed no banner; its lines but addresses: {shown}"
                raise Failed(msg)
            lines.append(line.rstrip("\n"))
        return lines

    def _ask(
        self,
        method: str,
        path: str,
        body: object,
        headers: dict[str, str],
    ) -> tuple[int, dict[str, str], bytes]:
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=TIMEOUT)
        try:
            content = None if body is None else json.dumps(body).encode()
            sent = {**headers}
            if content is not None:
                sent["content-type"] = "application/json"
            connection.request(method, path, body=content, headers=sent)
            answer = connection.getresponse()
            got = {key.lower(): value for key, value in answer.getheaders()}
            return answer.status, got, answer.read()
        finally:
            connection.close()

    def ask(self, method: str, path: str, body: object = None) -> tuple[int, Any]:
        """Send a request with the cookie; the status and the JSON answer."""
        status, _, content = self._ask(method, path, body, {"cookie": self.cookie})
        return status, json.loads(content)

    def fetch(
        self, path: str, headers: dict[str, str] | None = None
    ) -> tuple[int, dict[str, str], bytes]:
        """Get a path with the cookie and the headers given; status, headers, bytes."""
        return self._ask("GET", path, None, {**(headers or {}), "cookie": self.cookie})

    def bare(self, path: str) -> tuple[int, dict[str, str], bytes]:
        """Get a path without the cookie; the status, the headers and the bytes."""
        return self._ask("GET", path, None, {})

    def job(self, job_id: str) -> dict[str, Any]:
        """A job's summary."""
        status, answer = self.ask("GET", f"/api/jobs/{job_id}")
        expect(status == 200, f"GET /api/jobs/{job_id} answered {status}: {answer}")
        summary: dict[str, Any] = answer["job"]
        return summary

    def log(self, job_id: str) -> str:
        """A job's whole log, as far as one read gives it."""
        status, answer = self.ask("GET", f"/api/jobs/{job_id}/log?offset=0")
        expect(status == 200, f"its log answered {status}")
        text: str = answer["text"]
        return text

    def final(self, job_id: str, seconds: float = 60) -> dict[str, Any]:
        """A job's summary once its state is final."""
        until(
            lambda: self.job(job_id)["state"] in {"done", "stopped", "failed"},
            seconds,
            f"the end of job {job_id}",
        )
        return self.job(job_id)

    def running(self, job_id: str, line: str, seconds: float = 60) -> None:
        """Wait until a job runs and its log holds a line."""
        until(
            lambda: (
                self.job(job_id)["state"] == "running"
                and line in self.log(job_id).splitlines()
            ),
            seconds,
            f"job {job_id} running and printing {line!r}",
        )

    @contextlib.contextmanager
    def events(self) -> Iterator[list[tuple[str, Any]]]:
        """The stream of changes, read in a thread while the context lasts."""
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=TIMEOUT)
        connection.request("GET", "/api/events", headers={"cookie": self.cookie})
        opened = connection.sock
        answer = connection.getresponse()
        expect(answer.status == 200, f"/api/events answered {answer.status}")
        heard: list[tuple[str, Any]] = []

        def read() -> None:
            kind = ""
            with contextlib.suppress(OSError, ValueError, http.client.HTTPException):
                while line := answer.readline().decode():
                    if line.startswith("event: "):
                        kind = line[7:].strip()
                    elif line.startswith("data: "):
                        heard.append((kind, json.loads(line[6:])))

        thread = threading.Thread(target=read, daemon=True)
        thread.start()
        try:
            yield heard
        finally:
            with contextlib.suppress(OSError):
                opened.shutdown(socket.SHUT_RDWR)
            thread.join(5)
            connection.close()

    def stop(self, sent: int = signal.SIGINT) -> int:
        """Stop the server with a signal; its exit status."""
        if self.process.poll() is None:
            self.process.send_signal(sent)
        try:
            return self.process.wait(timeout=30)
        finally:
            if self.process.stdout is not None:
                self.process.stdout.close()
            self.errors.close()


class _Privately(http.client.HTTPConnection):
    """A connection through a private file."""

    def __init__(self, file: Path) -> None:
        super().__init__("localhost", timeout=TIMEOUT)
        self.file = file

    def connect(self) -> None:
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(TIMEOUT)
        self.sock.connect(os.fspath(self.file))


def privately(
    file: Path,
    tool: str,
    arguments: dict[str, Any] | None = None,
    *,
    caller: str = "helper",
) -> tuple[int, Any]:
    """A call of a tool through a private file, as a caller; status and answer."""
    connection = _Privately(file)
    document = {
        "version": metadata.version(_names.PACKAGE),
        "caller": caller,
        "tool": tool,
        "arguments": arguments or {},
    }
    try:
        connection.request(
            "POST",
            "/call",
            body=json.dumps(document),
            headers={"content-type": "application/json"},
        )
        answer = connection.getresponse()
        return answer.status, json.loads(answer.read())
    finally:
        connection.close()


def scripts(store: Path) -> list[int]:
    """The process ids of the job scripts of a store that run now."""
    listed = subprocess.run(
        ["ps", "-ww", "-o", "pid=,args=", "-u", str(os.getuid())],
        capture_output=True,
        text=True,
        check=False,
    )
    found = []
    for line in listed.stdout.splitlines():
        pid, _, args = line.strip().partition(" ")
        if args.startswith(f"/bin/sh {store}/jobs/") and args.endswith("/job.sh"):
            found.append(int(pid))
    return found


def reap(store: Path) -> list[int]:
    """End every job script of a store that still runs, with its group."""
    left = scripts(store)
    for pid in left:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(pid, signal.SIGKILL)
    return left


STANDINS = Path(__file__).parent.parent / "tests" / "server" / "bin"
"""The tests' stand-ins of Slurm's and PBS's commands, each with the node that
runs a job, ssh, and docker, podman and apptainer."""

NODES = {"slurm": ("standin-slurm-node", "jobs"), "pbs": ("standin-pbs-node", "pbs")}
"""Each scheduler's node, and the folder of the state where its stand-ins keep a
job."""

RUNNING = {"jobs": "RUNNING", "pbs": "R"}
"""The word of a running job, in each folder of the stand-ins' state."""


def with_standins(state: Path) -> dict[str, str]:
    """This process's environment, the stand-ins first on PATH, their state."""
    path = f"{STANDINS}{os.pathsep}{os.environ['PATH']}"
    return {**os.environ, "PATH": path, "STANDIN_STATE": str(state)}


def standin(state: Path, program: str, mode: str) -> None:
    """Set the mode of one of the stand-ins of Slurm and PBS."""
    (state / program).write_text(f"{mode}\n", encoding="utf-8")


def release(
    state: Path, scheduler_id: str, scheduler: str = "slurm"
) -> subprocess.Popen[bytes]:
    """Run a job the stand-ins' queue holds, as a node of the cluster does."""
    node, held = NODES[scheduler]
    return subprocess.Popen(
        [STANDINS / node, state / held / scheduler_id],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )


def end_standins(state: Path) -> list[int]:
    """End every job the stand-ins of Slurm and PBS run now, and every container.

    Each is ended with its process group.

    Returns:
        The groups ended.
    """
    ended = []
    held = [
        (job, running)
        for folder, running in RUNNING.items()
        for job in sorted((state / folder).glob("*"))
    ]
    for job, running in held:
        try:
            word = (job / "state").read_text(encoding="utf-8").strip()
            group = int((job / "pgid").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if word == running:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(group, signal.SIGKILL)
            ended.append(group)
    for container in sorted((state / "containers").glob("*")):
        try:
            group = int(container.read_text(encoding="utf-8"))
            if os.getpgid(group) != group:
                continue
            os.killpg(group, signal.SIGKILL)
        except (OSError, ValueError):
            continue
        ended.append(group)
    return ended
