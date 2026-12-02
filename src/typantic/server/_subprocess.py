"""Running a short-lived program to its end: a tool's describe or check, a query.

The program reads ``/dev/null`` or the text it is handed, never the server's
terminal; its output is decoded with replacement, so a byte that is no UTF-8
raises nothing; and it runs in a session of its own, so that a timeout kills
its whole process group, a wrapper script's children included.
"""

import contextlib
import os
import signal
import subprocess
from collections.abc import Mapping
from pathlib import Path


def run_tool(
    argv: list[str],
    *,
    timeout: float,
    env: Mapping[str, str] | None = None,
    cwd: Path | None = None,
    input: str | None = None,  # noqa: A002 - the word subprocess uses for it
) -> subprocess.CompletedProcess[str]:
    """Run a program to its end; its exit status and its decoded output.

    ``input`` is written to its standard input as UTF-8; None gives it
    ``/dev/null``. ``env`` and ``cwd`` are the server's own where None.

    Raises:
        OSError: The program could not be run at all.
        subprocess.TimeoutExpired: It outlived the timeout, and was killed.
    """
    given = None if input is None else input.encode()
    stdin = subprocess.DEVNULL if input is None else subprocess.PIPE
    with subprocess.Popen(  # noqa: S603 - the caller's own command, no shell
        argv,
        stdin=stdin,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
        cwd=cwd,
        start_new_session=True,
    ) as process:
        try:
            stdout, stderr = process.communicate(given, timeout=timeout)
        except BaseException:
            with contextlib.suppress(OSError):
                os.killpg(process.pid, signal.SIGKILL)
            process.wait()
            raise
    return subprocess.CompletedProcess(
        argv,
        process.returncode,
        stdout.decode("utf-8", errors="replace"),
        stderr.decode("utf-8", errors="replace"),
    )


def last_line(text: str) -> str:
    """The last line of a text that holds more than white space, stripped; or ""."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return lines[-1] if lines else ""
