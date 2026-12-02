"""The server's manual workflows: real jobs of the test tool.

Each workflow starts the real server as a process of its own, on a store of its
own under ``artifacts/`` and a free port, logs in with the token its banner
prints, and drives the routes over HTTP; the server and every job script of the
store are ended when the workflow ends, whatever happened. The jobs run on this
machine: those of ``slurm`` and ``pbs`` through the tests' stand-ins of Slurm's
and PBS's commands, those of ``ssh`` through the tests' stand-in of ssh, whose
hosts are this machine, and those of ``container`` through the tests' stand-in
of docker, podman and apptainer, whose containers are this machine. Run them
all, or those named::

    uv run python manual_tests/run_workflows.py [ends fails stop ...]

``page`` asks for the page and its files without the cookie. ``ai`` runs
``ai add``, ``ai list`` and ``ai remove`` as programs, on the store its server
serves and on one that no server serves, two adds at once among them.
``private-file`` adds an AI program and calls the server through its private
file: the projects, a launch of ``resize`` followed with a wait until it is
done; the file removed comes back, and once the server has stopped it is gone.
``ai-page`` adds two AI programs, starts the server again, whose banner
prints their addresses, and changes and removes one through the page's routes:
its next launch held to the limit changed, a limit of 0 refused, and the
removed name refused in a call. ``mcp`` adds an AI program and starts ``mcp
helper`` as a process of its own, spoken to in raw JSON lines: the opening and
the list in both forms of MCP, a check of ``resize`` with its settings as a
text and as a list, a launch of ``resize`` followed to its end, a stop of
``wait``, the server killed and started again under the same command, and its
end within 1 s of its input's. ``mcp-address`` speaks MCP at helper's address
in raw HTTP: both forms, a launch followed to its end, a GET and a page of
another site refused, the old address refused after a restart, and after a
removal and an add while the server runs. ``list-files``, ``read-file`` and
``make-folder`` add an AI program and call its tool of the machine's files
through the private file: a listing of the workflow's folder, a read of a
small file in it, a folder made there and made again, and each refused in the
store, which is closed to AI programs. ``rename-job`` renames the person's job
through the private file, and a name of 201 characters is refused.
``run-job-again`` runs the person's job again through the private file:
refused while the project's switch is off, then run as helper's.
``location-status`` asks the overview of the location ``here`` through the
private file, which this machine's own commands answer, then again, given from
what was kept, and a relative path for ``disk`` is refused.

Each workflow prints one line, ``PASS <name>`` or ``FAIL <name>: <why>``; the
status is 1 where one failed. A ``FAIL`` line writes the key of every AI
program's address, the value of every ``key`` field and the value of every
``token=`` as ``…``. ``ignores-stop``
takes about 35 s: the server sends KILL 30 s after the TERM its tool ignores.
``slurm`` and ``pbs`` take up to a minute each: the server asks Slurm's queue
and PBS every 15 s. ``ssh`` takes up to two minutes: the server asks an ssh
host every 30 s.
"""

import contextlib
import getpass
import http.client
import json
import os
import re
import select
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from _synthetic import (
    KILLED_AT_RESTART,
    SCRIPT,
    TIMEOUT,
    Failed,
    Server,
    end_standins,
    expect,
    free_port,
    fresh,
    images,
    privately,
    reap,
    release,
    scripts,
    standin,
    until,
    with_standins,
)

from typantic import _names
from typantic.server.ai import able_lines
from typantic.server.page import NOT_BUILT, POLICY
from typantic.server.private import host_name

KEY = r"[A-Za-z0-9_-]{24}"
"""An AI program's key in its address."""

TOOLS = 17
"""How many tools the server lists to an AI program."""


class Run:
    """One workflow's folder, store and server; the stand-ins where it uses them."""

    def __init__(self, name: str) -> None:
        """Make the workflow's folder and start a server on its store.

        The server's private folder is under a root of the workflow's own.
        """
        self.folder = fresh(name)
        self.store = self.folder / "store"
        self.errors = self.folder / "server.err"
        self.root = Path(tempfile.mkdtemp(prefix="p", dir="/tmp"))
        try:
            self.server = Server(self.store, free_port(), self.errors, self.root)
        except BaseException:
            shutil.rmtree(self.root, ignore_errors=True)
            raise
        self.standins: Path | None = None
        self.nodes: list[subprocess.Popen[bytes]] = []

    def again(self) -> None:
        """Start the server again on the same store, at the port it kept."""
        self.server = Server(self.store, None, self.errors, self.root)

    def at_standins(self) -> Path:
        """Start the server again with the stand-ins of Slurm, PBS, ssh and engines.

        Returns:
            The stand-ins' state's folder.
        """
        self.standins = self.folder / "standins"
        self.standins.mkdir()
        self.server.stop()
        env = with_standins(self.standins)
        self.server = Server(self.store, None, self.errors, self.root, env=env)
        return self.standins

    def end(self) -> list[int]:
        """End the server and every job it left running; the groups ended."""
        self.server.stop()
        left = reap(self.store)
        if self.standins is not None:
            left += end_standins(self.standins)
        for node in self.nodes:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(node.pid, signal.SIGKILL)
            node.kill()
            node.wait(timeout=30)
        shutil.rmtree(self.root, ignore_errors=True)
        return left

    def launch(
        self, key: str, words: list[str], given: dict[str, Any], **where: str
    ) -> str:
        """Launch a command of the test tool, by default here; the job's id."""
        sent = body(key, words, given, **where)
        status, answer = self.server.ask("POST", "/api/jobs", sent)
        expect(status == 201, f"the launch answered {status}: {answer}")
        job_id: str = answer["job"]["id"]
        return job_id

    def restart(self, job_id: str, key: str, **fields: object) -> tuple[int, Any]:
        """Restart a job with a key, for the test tool's version; the answer.

        It replaces the earlier run's files unless ``overwrite`` says otherwise.
        """
        sent = {"key": key, "version": "1.2", "overwrite": True, **fields}
        return self.server.ask("POST", f"/api/jobs/{job_id}/restart", sent)

    def restarted(self, job_id: str, key: str, **fields: object) -> dict[str, Any]:
        """Restart a job with a key, as a new run; the new run's summary."""
        status, answer = self.restart(job_id, key, **fields)
        expect(
            (status, answer.get("existing")) == (200, False),
            f"the restart answered {status}: {answer}",
        )
        summary: dict[str, Any] = answer["job"]
        return summary


def body(
    key: str,
    words: list[str],
    given: dict[str, Any],
    project: str = "default",
    location: str = "here",
) -> dict[str, Any]:
    """A launch of a command of the test tool, by default here."""
    return {
        "key": key,
        "project": project,
        "location": location,
        "app": "imgtool",
        "words": words,
        "version": "1.2",
        "given": given,
    }


def shown(job: dict[str, Any]) -> tuple[str, str]:
    """A job's state and message."""
    return job["state"], job["message"]


def ends(run: Run) -> None:
    """``resize`` runs to its end, and its result is read."""
    folder = images(run.folder)
    job_id = run.launch("ends", ["resize"], {"folder": str(folder), "width": 1024})
    job = run.server.final(job_id)
    expect(shown(job) == ("done", "exit status 0"), f"it ended {shown(job)}")
    _, detail = run.server.ask("GET", f"/api/jobs/{job_id}")
    expect(detail["result"] == {"images": 3}, f"its result is {detail['result']}")
    expect(
        run.server.log(job_id).splitlines()[0] == "sail_0001.png: 1024 px wide",
        "its log is not the tool's lines",
    )
    resized = Path(detail["places"][1]["path"])
    expect(len(list(resized.iterdir())) == 3, f"{resized} does not hold 3 files")


def fails(run: Run) -> None:
    """``fail`` raises, and the job fails with its status."""
    job_id = run.launch("fails", ["fail"], {})
    job = run.server.final(job_id)
    expect(shown(job) == ("failed", "exit status 1"), f"it ended {shown(job)}")
    expect(
        "RuntimeError: the disk is full" in run.server.log(job_id),
        "its log does not hold the error",
    )


def stop(run: Run) -> None:
    """``wait`` is stopped, the tool's status is recorded, and the page is told."""
    with run.server.events() as heard:
        job_id = run.launch("stop", ["wait"], {"seconds": 600})
        run.server.running(job_id, "waited 0 s")
        status, answer = run.server.ask("POST", f"/api/jobs/{job_id}/stop")
        expect((status, answer["sent"]) == (200, True), f"the stop answered {answer}")
        job = run.server.final(job_id)
        time.sleep(0.5)
    expected = ("stopped", "stopped on request; exit status 143")
    expect(shown(job) == expected, f"it ended {shown(job)}")
    states = [data["state"] for kind, data in heard if kind == "job"]
    expect(
        states[0] == "queued" and "running" in states and states[-1] == "stopped",
        f"the stream told {states}",
    )


def ignores_stop(run: Run) -> None:
    """``wait`` ignoring TERM is killed after the wait, without an end line."""
    job_id = run.launch("ignores", ["wait"], {"seconds": 600, "ignore_term": True})
    run.server.running(job_id, "waited 0 s")
    status, answer = run.server.ask("POST", f"/api/jobs/{job_id}/stop")
    expect((status, answer["sent"]) == (200, True), f"the stop answered {answer}")
    time.sleep(5)
    expect(run.server.job(job_id)["state"] == "running", "TERM ended it")
    job = run.server.final(job_id, seconds=60)
    expected = ("stopped", "stopped on request; ended without a status")
    expect(shown(job) == expected, f"it ended {shown(job)}")


def launch_twice(run: Run) -> None:
    """One key sent twice makes one job."""
    folder = images(run.folder)
    sent = body("twice", ["resize"], {"folder": str(folder)})
    first_status, first = run.server.ask("POST", "/api/jobs", sent)
    again_status, again = run.server.ask("POST", "/api/jobs", sent)
    expect((first_status, again_status) == (201, 200), "not 201 then 200")
    expect(again["existing"] is True, "the second is not the existing job")
    expect(first["job"]["id"] == again["job"]["id"], "two jobs were made")
    _, listed = run.server.ask("GET", "/api/jobs")
    expect(len(listed["jobs"]) == 1, f"{len(listed['jobs'])} jobs are listed")
    run.server.final(first["job"]["id"])


def server_killed(run: Run) -> None:
    """The server killed while ``wait`` runs; started again, it follows the job."""
    job_id = run.launch("killed", ["wait"], {"seconds": 8})
    run.server.running(job_id, "waited 0 s")
    run.server.stop(signal.SIGKILL)
    expect(bool(scripts(run.store)), "the job ended with the server")
    run.again()
    expect(run.server.job(job_id)["state"] == "running", "it is not running")
    job = run.server.final(job_id)
    expect(shown(job) == ("done", "exit status 0"), f"it ended {shown(job)}")


def delete_running(run: Run) -> None:
    """A running ``wait`` is deleted: stopped, waited for, removed."""
    job_id = run.launch("delete", ["wait"], {"seconds": 600})
    run.server.running(job_id, "waited 0 s")
    status, answer = run.server.ask("DELETE", f"/api/jobs/{job_id}")
    expect(status == 200, f"the delete answered {status}: {answer}")
    expect(answer == {"id": job_id, "left": [], "note": None}, f"it said {answer}")
    expect(not (run.store / "jobs" / job_id).exists(), "its folder is still there")
    status, _ = run.server.ask("GET", f"/api/jobs/{job_id}")
    expect(status == 404, f"it is still there: {status}")


def files(run: Run) -> None:
    """``resize``'s folder and its ``out`` are listed, and one file is read.

    The same file asked for as a script is refused.
    """
    folder = images(run.folder)
    job_id = run.launch("files", ["resize"], {"folder": str(folder)})
    run.server.final(job_id)
    status, listed = run.server.ask("GET", f"/api/files?job={job_id}&place=job")
    expect(status == 200, f"the job's folder answered {status}: {listed}")
    found = [entry["name"] for entry in listed["entries"]]
    expected = ["resized", "job.json", "job.log", "job.result.json", "job.run"]
    expected += ["job.settings.json", "job.sh", "job.status"]
    expect(found == expected, f"the job's folder lists {found}")
    out = f"job={job_id}&place=output:out"
    status, listed = run.server.ask("GET", f"/api/files?{out}")
    found = [entry["name"] for entry in listed["entries"]]
    expected = [f"sail_{number:04d}.png.txt" for number in (1, 2, 3)]
    expect((status, found) == (200, expected), f"out answered {status}: {found}")
    status, headers, content = run.server.fetch(
        f"/api/file?{out}&path=sail_0001.png.txt"
    )
    expect(status == 200, f"the file answered {status}: {content!r}")
    expect(content == b"sail_0001.png: 800 px wide\n", f"the file holds {content!r}")
    sandbox = (headers["content-security-policy"], headers["x-content-type-options"])
    sandboxed = ("sandbox; default-src 'none'", "nosniff")
    expect(sandbox == sandboxed, f"the file's headers are {headers}")
    status, answer = run.server.ask("GET", f"/api/file?{out}&path=../job.json")
    expect(status == 400, f"../job.json answered {status}: {answer}")
    status, _, content = run.server.fetch(
        f"/api/file?{out}&path=sail_0001.png.txt", {"sec-fetch-dest": "script"}
    )
    expect(status == 403, f"the file asked as a script answered {status}: {content!r}")


def page(run: Run) -> None:
    """The page and its files answer without the cookie; ``/api/`` does not.

    Where the page is not built (an editable install), the root says so.
    """
    status, headers, content = run.server.bare("/")
    if status == 404:
        expect(content == NOT_BUILT.encode(), f"/ answered 404: {content!r}")
    else:
        expect(status == 200, f"/ answered {status}: {content!r}")
        expect(headers["content-security-policy"] == POLICY, f"/ sent {headers}")
        opener = headers["cross-origin-opener-policy"]
        expect(opener == "same-origin", f"/ sent {headers}")
        host = run.server.banner[0].rsplit(" on ", 1)[1]
        text = content.decode()
        expect(f'"machine": "{host}"' in text, f"/ names no {host}: {text}")
        assets = re.findall(r'="(/assets/[^"]+)"', text)
        expect(bool(assets), f"/ names no file of the page: {text}")
        for asset in assets:
            status, headers, _ = run.server.bare(asset)
            kept = headers.get("cache-control")
            expect(status == 200, f"{asset} answered {status}")
            expect(kept == "max-age=31536000, immutable", f"{asset} sent {kept}")
    status, headers, content = run.server.bare("/api/jobs")
    expect(status == 401, f"/api/jobs without the cookie answered {status}")
    expect(headers["cache-control"] == "no-store", f"/api/jobs sent {headers}")
    status, headers, content = run.server.fetch("/api/jobs")
    expect(status == 200, f"/api/jobs answered {status}: {content!r}")
    expect(headers["cache-control"] == "no-store", f"/api/jobs sent {headers}")


def lines(folder: Path, name: str) -> list[str]:
    """The lines of a file of a job's folder."""
    return (folder / name).read_text(encoding="utf-8").splitlines()


def restart_done(run: Run) -> None:
    """``wait`` that ended runs again in its folder as run 2; its key twice, once.

    Without ``overwrite`` the run again is refused, naming run 1's files.
    """
    job_id = run.launch("first", ["wait"], {"seconds": 1})
    folder = run.store / "jobs" / job_id
    run.server.final(job_id)
    status, answer = run.restart(job_id, "asked", overwrite=False)
    said = [each["said"] for each in answer.get("replaced", [])]
    expected = ["run 1's log, status and result"]
    expect((status, said) == (409, expected), f"the plain restart said {answer}")
    expect(run.restarted(job_id, "second")["run"] == 2, "the restart is not run 2")
    status, answer = run.restart(job_id, "second")
    expect((status, answer["existing"]) == (200, True), f"the repeat said {answer}")
    job = run.server.final(job_id)
    expect(shown(job) == ("done", "exit status 0"), f"run 2 ended {shown(job)}")
    expect(lines(folder, "job.run") == ["2"], "job.run does not hold 2")
    events = [line.split()[:2] for line in lines(folder, "job.status")]
    expect(events == [["started", "2"], ["ended", "2"]], f"job.status holds {events}")
    expect(run.server.log(job_id) == "waited 0 s\n", "the log is not run 2's alone")


def restart_edited(run: Run) -> None:
    """``resize`` runs again with edited settings, and its output follows them."""
    images_folder = images(run.folder)
    given = {"folder": str(images_folder), "width": 1024}
    job_id = run.launch("first", ["resize"], given)
    run.server.final(job_id)
    edited = {"folder": str(images_folder), "width": 1200, "out": "big"}
    run.restarted(job_id, "second", given=edited, location_changes={})
    job = run.server.final(job_id)
    expect(shown(job) == ("done", "exit status 0"), f"run 2 ended {shown(job)}")
    _, detail = run.server.ask("GET", f"/api/jobs/{job_id}")
    expect(detail["settings"] == edited, f"its settings are {detail['settings']}")
    big = run.store / "jobs" / job_id / "big"
    expect(detail["record"]["outputs"] == {"out": str(big)}, "its output is not big")
    expect(detail["result"] == {"images": 3}, f"its result is {detail['result']}")
    written = sorted(lines(big, "sail_0001.png.txt"))
    expect(written == ["sail_0001.png: 1200 px wide"], f"big holds {written}")


def restart_killed(run: Run) -> None:
    """The server killed during a restart; started again, it fails the new run.

    A restart after that runs.
    """
    job_id = run.launch("first", ["wait"], {"seconds": 1})
    folder = run.store / "jobs" / job_id
    run.server.final(job_id)
    run.server.stop()
    run.server = Server(
        run.store, None, run.errors, run.root, program=KILLED_AT_RESTART
    )
    try:
        status, answer = run.restart(job_id, "second")
    except (OSError, http.client.HTTPException):
        pass
    else:
        msg = f"the restart was answered {status}: {answer}"
        raise Failed(msg)
    status = run.server.stop()
    expect(status == -signal.SIGKILL, f"the server ended with {status}")
    expect(lines(folder, "job.run") == ["2"], "job.run does not hold 2")
    run.again()
    job = run.server.final(job_id)
    expected = (2, "failed", "not started; the server stopped during the launch")
    expect((job["run"], *shown(job)) == expected, f"run 2 is {job}")
    expect((folder / "job.stop").exists(), "job.stop was not written")
    expect(run.restarted(job_id, "third")["run"] == 3, "the restart is not run 3")
    job = run.server.final(job_id)
    expect(shown(job) == ("done", "exit status 0"), f"run 3 ended {shown(job)}")


def slurm(run: Run) -> None:
    """At Slurm's stand-ins: a job waits in the queue, runs, ends with Slurm's word.

    A running job is stopped with ``scancel``, and the first runs again.
    """
    state = run.at_standins()
    project = {
        "roots": [str(run.folder)],
        "locations": {"gpu": {"kind": "slurm", "partition": "gpu", "time_minutes": 5}},
    }
    status, answer = run.server.ask("PUT", "/api/projects/cluster", project)
    expect(status == 200, f"the project's save answered {status}: {answer}")
    at = {"project": "cluster", "location": "gpu"}
    standin(state, "sbatch", "hold")
    given = {"folder": str(images(run.folder))}
    job_id = run.launch("first", ["resize"], given, **at)
    pending = ("queued", "Slurm job 98765: PENDING")
    until(lambda: shown(run.server.job(job_id)) == pending, 60, "the queued job")
    run.nodes.append(release(state, "98765"))
    job = run.server.final(job_id)
    expected = ("done", "exit status 0; Slurm: COMPLETED")
    expect(shown(job) == expected, f"it ended {shown(job)}")
    standin(state, "sbatch", "run")
    stopped = run.launch("second", ["wait"], {"seconds": 600}, **at)
    run.server.running(stopped, "waited 0 s")
    status, answer = run.server.ask("POST", f"/api/jobs/{stopped}/stop")
    expect((status, answer["sent"]) == (200, True), f"the stop answered {answer}")
    job = run.server.final(stopped)
    expected = ("stopped", "stopped on request; exit status 143; Slurm: CANCELLED")
    expect(shown(job) == expected, f"the stopped job ended {shown(job)}")
    again = run.restarted(job_id, "third", location_changes={"time_minutes": 10})
    expect(again["run"] == 2, f"the restart is {again}")
    job = run.server.final(job_id)
    expected = ("done", "exit status 0; Slurm: COMPLETED")
    expect((job["scheduler_id"], *shown(job)) == ("98767", *expected), f"run 2: {job}")
    script = lines(run.store / "jobs" / job_id, "job.sh")
    expect("#SBATCH --time=10" in script, "run 2's script asks for 5 minutes")
    calls = [line.split()[0] for line in lines(state, "calls")]
    counted = (calls.count("sbatch"), calls.count("scancel"))
    expect(counted == (3, 1), f"sbatch and scancel were called {counted} times")


def pbs(run: Run) -> None:
    """At PBS's stand-ins: a job waits in the queue, runs, ends with its exit status.

    A running job is stopped with ``qdel``, and the first runs again.
    """
    state = run.at_standins()
    project = {
        "roots": [str(run.folder)],
        "locations": {
            "batch": {"kind": "pbs", "partition": "workq", "time_minutes": 5}
        },
    }
    status, answer = run.server.ask("PUT", "/api/projects/cluster", project)
    expect(status == 200, f"the project's save answered {status}: {answer}")
    at = {"project": "cluster", "location": "batch"}
    standin(state, "qsub", "hold")
    given = {"folder": str(images(run.folder))}
    job_id = run.launch("first", ["resize"], given, **at)
    pending = ("queued", "PBS job 1234.pbs01: Q")
    until(lambda: shown(run.server.job(job_id)) == pending, 60, "the queued job")
    run.nodes.append(release(state, "1234.pbs01", "pbs"))
    job = run.server.final(job_id)
    expected = ("done", "exit status 0; PBS: Exit_status 0")
    expect(shown(job) == expected, f"it ended {shown(job)}")
    standin(state, "qsub", "run")
    stopped = run.launch("second", ["wait"], {"seconds": 600}, **at)
    run.server.running(stopped, "waited 0 s")
    status, answer = run.server.ask("POST", f"/api/jobs/{stopped}/stop")
    expect((status, answer["sent"]) == (200, True), f"the stop answered {answer}")
    job = run.server.final(stopped)
    comment = lines(state / "pbs" / "1235.pbs01", "comment")[0]
    told = f"stopped on request; exit status 143; PBS: Exit_status 271 ({comment})"
    expect(shown(job) == ("stopped", told), f"the stopped job ended {shown(job)}")
    again = run.restarted(job_id, "third", location_changes={"time_minutes": 10})
    expect(again["run"] == 2, f"the restart is {again}")
    job = run.server.final(job_id)
    expected = ("done", "exit status 0; PBS: Exit_status 0")
    expect((job["scheduler_id"], *shown(job)) == ("1236.pbs01", *expected), str(job))
    script = lines(run.store / "jobs" / job_id, "job.sh")
    expect("#PBS -l walltime=00:10:00" in script, "run 2's script asks for 5 minutes")
    calls = [line.split()[0] for line in lines(state, "calls")]
    counted = (calls.count("qsub"), calls.count("qdel"))
    expect(counted == (3, 1), f"qsub and qdel were called {counted} times")


def ssh(run: Run) -> None:
    """At the stand-in ssh's host gpu1: a job runs and ends, another is stopped.

    The first runs again.
    """
    state = run.at_standins()
    project = {
        "roots": [str(run.folder)],
        "locations": {"gpu1": {"kind": "ssh", "host": "gpu1"}},
    }
    status, answer = run.server.ask("PUT", "/api/projects/far", project)
    expect(status == 200, f"the project's save answered {status}: {answer}")
    at = {"project": "far", "location": "gpu1"}
    given = {"folder": str(images(run.folder))}
    job_id = run.launch("first", ["resize"], given, **at)
    job = run.server.final(job_id)
    expect(shown(job) == ("done", "exit status 0"), f"it ended {shown(job)}")
    _, detail = run.server.ask("GET", f"/api/jobs/{job_id}")
    expect(detail["result"] == {"images": 3}, f"its result is {detail['result']}")
    stopped = run.launch("second", ["wait"], {"seconds": 600}, **at)
    run.server.running(stopped, "waited 0 s")
    status, answer = run.server.ask("POST", f"/api/jobs/{stopped}/stop")
    expect((status, answer["sent"]) == (200, True), f"the stop answered {answer}")
    job = run.server.final(stopped)
    expected = ("stopped", "stopped on request; exit status 143")
    expect(shown(job) == expected, f"the stopped job ended {shown(job)}")
    again = run.restarted(job_id, "third")
    expect(again["run"] == 2, f"the restart is {again}")
    job = run.server.final(job_id)
    expect(shown(job) == ("done", "exit status 0"), f"run 2 ended {shown(job)}")
    calls = lines(state, "calls")
    over = "ssh -o BatchMode=yes -o ConnectTimeout=10 gpu1 /bin/sh -c "
    expect(all(call.startswith(over) for call in calls), f"ssh was called {calls}")
    starts = sum("setsid -f" in call for call in calls)
    stops = sum("kill -s TERM" in call for call in calls)
    expect((starts, stops) == (3, 1), f"{starts} starts and {stops} stops were sent")


def container(run: Run) -> None:
    """In each engine's stand-in: a job runs and ends, another is stopped.

    The first runs again, and an output the container would not see is refused.
    """
    state = run.at_standins()
    images_folder = images(run.folder)
    engines = {
        "docker": "example/imgtool:1.2",
        "podman": "example/imgtool:1.2",
        "apptainer": "/images/imgtool-1.2.sif",
    }
    project = {
        "roots": [str(run.folder)],
        "locations": {
            engine: {"kind": "container", "engine": engine, "image": image}
            for engine, image in engines.items()
        },
    }
    status, answer = run.server.ask("PUT", "/api/projects/boxed", project)
    expect(status == 200, f"the project's save answered {status}: {answer}")
    for engine in engines:
        at = {"project": "boxed", "location": engine}
        given = {"folder": str(images_folder)}
        job_id = run.launch(f"{engine}-first", ["resize"], given, **at)
        job = run.server.final(job_id)
        expect(shown(job) == ("done", "exit status 0"), f"{engine}: {shown(job)}")
        _, detail = run.server.ask("GET", f"/api/jobs/{job_id}")
        expect(detail["result"] == {"images": 3}, f"{engine}: {detail['result']}")
        stopped = run.launch(f"{engine}-second", ["wait"], {"seconds": 600}, **at)
        run.server.running(stopped, "waited 0 s")
        status, answer = run.server.ask("POST", f"/api/jobs/{stopped}/stop")
        expect((status, answer["sent"]) == (200, True), f"{engine}'s stop: {answer}")
        job = run.server.final(stopped)
        expected = ("stopped", "stopped on request; exit status 143")
        expect(shown(job) == expected, f"{engine}'s stopped job: {shown(job)}")
        again = run.restarted(job_id, f"{engine}-third")
        expect(again["run"] == 2, f"{engine}'s restart is {again}")
        job = run.server.final(job_id)
        expect(shown(job) == ("done", "exit status 0"), f"{engine} run 2: {job}")
    given = {"folder": str(images_folder), "out": "/srv/elsewhere/resized"}
    outside = body("outside", ["resize"], given, project="boxed", location="docker")
    status, answer = run.server.ask("POST", "/api/jobs", outside)
    told = (
        "out: /srv/elsewhere/resized is outside the job's folder and the project's "
        "roots, which is all a container sees"
    )
    expect((status, answer) == (400, {"error": told}), f"outside: {answer}")
    calls = [line.split()[:2] for line in lines(state, "calls")]
    for engine in engines:
        verb = "exec" if engine == "apptainer" else "run"
        counted = calls.count([engine, verb])
        expect(counted == 6, f"{engine} {verb} was called {counted} times")
    expect(len(calls) == 18, f"the engines were called {calls}")


def ai_command(store: Path, *words: str) -> tuple[int, str, str]:
    """Run one of the ``ai`` commands on a store; its status, output and errors."""
    done = subprocess.run(
        [str(SCRIPT), "ai", *words, "--store", str(store)],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    return done.returncode, done.stdout, done.stderr


def added(name: str, store: Path) -> str:
    """What ``ai add`` prints with the default limits, on a store not the usual one.

    After its sentence, what an AI program does and may not, as ``ai add``
    wraps it. The line to give the AI program runs the console script by its
    full path, here and over ssh as this account on this machine, where it is
    quoted once more as a whole if a word of it needed quoting.
    """
    words = [str(SCRIPT), "mcp", name, "--store", str(store)]
    line = shlex.join(words)
    far = (
        line if all(shlex.quote(word) == word for word in words) else shlex.quote(line)
    )
    ssh = "ssh -T -o BatchMode=yes -o ConnectTimeout=10 -o ServerAliveInterval=30"
    remote = f"{ssh} {getpass.getuser()}@{host_name()} {far}"
    claude = f"claude mcp add --scope user {_names.SCRIPT} --"
    able = "".join(f"{line}\n" for line in able_lines())
    return (
        f"Added the AI program {name}: at most 6 launches a minute, 4 jobs not yet "
        "ended.\n"
        f"{able}"
        "\n"
        f"Give {name} this line as its MCP server.\n"
        "  On this machine:\n"
        f"    {line}\n"
        "  From another machine:\n"
        f"    {remote}\n"
        "In Claude Code, for example, one command gives it the line.\n"
        "  On this machine:\n"
        f"    {claude} {line}\n"
        "  From another machine:\n"
        f"    {claude} {remote}\n"
        f"Or give {name} its own address: the page's Tools shows it while the "
        "server runs.\n"
    )


def ai(run: Run) -> None:
    """The ``ai`` commands, with the store's server running and on a store alone."""
    alone = run.folder / "alone"
    for store in (run.store, alone):
        listed = ai_command(store, "list")
        hint = f"No AI program is added; add one with {SCRIPT.name} ai add NAME.\n"
        expect(listed == (0, hint, ""), f"the empty list answered {listed}")
        expect(
            ai_command(store, "add", "helper") == (0, added("helper", store), ""),
            "the first add did not say so",
        )
        both = [
            subprocess.Popen(
                [str(SCRIPT), "ai", "add", name, "--store", str(store)],
                stdout=subprocess.PIPE,
                text=True,
            )
            for name in ("other", "third")
        ]
        said = [process.communicate(timeout=60)[0] for process in both]
        expect(
            said == [added("other", store), added("third", store)],
            f"the two adds at once said {said}",
        )
        again = ai_command(store, "add", "helper")
        expect(
            again[0] == 1 and "added already" in again[2],
            f"a second add answered {again}",
        )
        listed = ai_command(store, "list")
        names = [line.split()[0] for line in listed[1].splitlines()]
        expect(names == ["helper", "other", "third"], f"the list names {names}")
        expect(
            all(
                line.endswith("never launched a job") for line in listed[1].splitlines()
            ),
            f"the list says {listed[1]}",
        )
        removed = ai_command(store, "remove", "third")
        expect(
            removed == (0, "Removed the AI program third.\n", ""),
            f"the remove answered {removed}",
        )
        gone = ai_command(store, "remove", "third")
        expect(
            gone == (1, "", "error: no AI program is named 'third'\n"),
            f"a second remove answered {gone}",
        )
        mode = (store / "ai.json").stat().st_mode & 0o777
        expect(mode == 0o600, f"ai.json has mode {mode:o}")
    status, _ = run.server.ask("GET", "/api/projects")
    expect(status == 200, f"the server answered {status} after the commands")


def private_file(run: Run) -> None:
    """Through the private file: the projects, a launch followed to its end.

    The file removed comes back within 4 s; once the server has stopped, it is
    gone.
    """
    answered = ai_command(run.store, "add", "helper")
    told = added("helper", run.store)
    expect(answered == (0, told, ""), f"the add answered {answered}")
    served = json.loads((run.store / "server.json").read_text(encoding="utf-8"))
    door = Path(served["socket"])
    status, answer = privately(door, "list_projects")
    names = [project["project"] for project in answer["data"]["projects"]]
    expect((status, names) == (200, ["default"]), f"list_projects: {answer}")
    settings = {"folder": str(images(run.folder))}
    status, answer = privately(
        door,
        "launch_job",
        {"command": "imgtool resize", "key": "trip", "settings": settings},
    )
    expect(status == 200, f"launch_job answered {status}: {answer}")
    job_id = answer["data"]["job"]["job_id"]
    deadline = time.monotonic() + 60
    state = answer["data"]["job"]["state"]
    while state not in {"done", "stopped", "failed"}:
        expect(time.monotonic() < deadline, f"job {job_id} did not end")
        status, answer = privately(
            door, "get_job", {"job_id": job_id, "wait_seconds": 30}
        )
        expect(status == 200, f"get_job answered {status}: {answer}")
        state = answer["data"]["state"]
    expect(state == "done", f"the job ended {answer['data']}")
    expect(answer["data"]["result"] == {"images": 3}, f"its result: {answer}")
    door.unlink()
    until(door.exists, 4, "the private file made again")
    status, answer = privately(door, "list_projects")
    expect(status == 200, f"list_projects answered {status} after: {answer}")
    run.server.stop()
    expect(not door.exists(), "the private file is there after the stop")


UNKNOWN_OTHER = (
    "other is not an AI program this server knows: it was removed or never added. "
    "Tell the person."
)
"""What a call as ``other`` answers once ``other`` is removed."""


def launched_as(door: Path, caller: str, key: str) -> tuple[int, Any]:
    """A launch of ``imgtool wait`` for 600 s through the private file."""
    return privately(
        door,
        "launch_job",
        {"command": "imgtool wait", "key": key, "settings": {"seconds": 600}},
        caller=caller,
    )


def ai_page(run: Run) -> None:
    """The page's routes of the AI programs: the list, a limit changed, a removal.

    Two AI programs are added and the server started again, whose banner names
    them; ``other``'s third launch in a minute is refused, then taken once the
    page raised its limit; a limit of 0 is refused and leaves ``ai.json`` as it
    was; the removal answers ``ai remove``'s sentence, and ``other`` is unknown
    from then on. The waits are stopped from the page's route.
    """
    for words in (("add", "helper"), ("add", "other", "--per-minute", "2")):
        status, _, errors = ai_command(run.store, *words)
        expect(status == 0, f"ai {' '.join(words)} answered {status}: {errors}")
    run.server.stop()
    run.again()
    shown = [
        line
        for line in run.server.banner
        if "token=" not in line and "/mcp/" not in line
    ]
    for name in ("helper", "other"):
        start = f"  AI program {name}: http://127.0.0.1:{run.server.port}/mcp/{name}/"
        printed = [line for line in run.server.banner if line.startswith(start)]
        expect(
            len(printed) == 1 and re.fullmatch(KEY, printed[0][len(start) :]),
            f"the banner, its addresses left out: {shown}",
        )
    status, listed = run.server.ask("GET", "/api/ai")
    limits = [
        (program["name"], program["per_minute"], program["at_once"])
        for program in listed["programs"]
    ]
    expect(
        (status, limits) == (200, [("helper", 6, 4), ("other", 2, 4)]),
        f"GET /api/ai answered {status}: {limits}",
    )
    served = json.loads((run.store / "server.json").read_text(encoding="utf-8"))
    door = Path(served["socket"])
    jobs = []
    for key in ("w1", "w2"):
        status, answer = launched_as(door, "other", key)
        expect(status == 200, f"launch {key} answered {status}: {answer}")
        jobs.append(answer["data"]["job"]["job_id"])
    status, answer = launched_as(door, "other", "w3")
    expect(
        status == 429
        and answer["error"].startswith(
            "other has launched 2 jobs in the last minute, its limit; try again in "
        ),
        f"the third launch answered {status}: {answer}",
    )
    status, changed = run.server.ask(
        "PUT", "/api/ai/other", {"per_minute": 3, "at_once": 4}
    )
    compared = (status, changed.get("per_minute"), changed.get("at_once"))
    expect(
        compared == (200, 3, 4),
        f"PUT /api/ai/other answered {compared}",
    )
    status, answer = launched_as(door, "other", "w3")
    expect(status == 200, f"the third launch answered {status} after: {answer}")
    jobs.append(answer["data"]["job"]["job_id"])
    listed_out = ai_command(run.store, "list")[1]
    line = next(each for each in listed_out.splitlines() if each.startswith("other"))
    expect("3 a minute, 4 not ended" in line, f"ai list says {listed_out}")
    before = (run.store / "ai.json").read_bytes()
    status, refused = run.server.ask(
        "PUT", "/api/ai/other", {"per_minute": 0, "at_once": 4}
    )
    expect(
        (status, refused)
        == (400, {"error": "per_minute: Input should be greater than or equal to 1"}),
        f"a limit of 0 answered {status}: {refused}",
    )
    expect((run.store / "ai.json").read_bytes() == before, "ai.json changed")
    status, removed = run.server.ask("DELETE", "/api/ai/other")
    said = (
        "Removed the AI program other. Its 3 jobs that have not ended go on; stop "
        "them on Jobs."
    )
    expect(
        (status, removed) == (200, {"removed": "other", "said": said}),
        f"DELETE /api/ai/other answered {status}: {removed}",
    )
    names = [each.split()[0] for each in ai_command(run.store, "list")[1].splitlines()]
    expect(names == ["helper"], f"ai list names {names}")
    status, answer = privately(door, "list_jobs", caller="other")
    expect(
        (status, answer.get("error")) == (403, UNKNOWN_OTHER),
        f"a call as other answered {status}: {answer}",
    )
    for job_id in jobs:
        status, answer = run.server.ask("POST", f"/api/jobs/{job_id}/stop")
        expect(status == 200, f"the stop of {job_id} answered {status}: {answer}")
    for job_id in jobs:
        state = run.server.final(job_id)["state"]
        expect(state == "stopped", f"job {job_id} ended {state}")


META = {
    "io.modelcontextprotocol/protocolVersion": "2026-07-28",
    "io.modelcontextprotocol/clientCapabilities": {},
}
"""The envelope of MCP's form of 2026-07-28, as a request carries it."""

NO_SERVER = (
    "No server is running for this store. Tell the person, who starts it in a "
    "terminal of their own."
)
"""What a call answers while no server of the store runs."""

AS_OBJECT = (
    "settings: give the settings as a JSON object under the names describe_command "
    'gives, such as {"width": 320}'
)
"""What a check answers whose settings are no object."""


class McpLine:
    """``mcp helper`` as a process of its own, spoken to in raw JSON lines."""

    def __init__(self, store: Path) -> None:
        """Start the console script's ``mcp helper`` on a store."""
        self.process = subprocess.Popen(
            [str(SCRIPT), "mcp", "helper", "--store", str(store)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self.asked = 0
        self.buffer = b""

    def ask(
        self, method: str, params: dict[str, Any] | None = None, *, modern: bool = True
    ) -> dict[str, Any]:
        """Send a request, in MCP's form of 2026-07-28 or the older; its answer."""
        self.asked += 1
        given = dict(params or {})
        if modern:
            given["_meta"] = META
        message = {"jsonrpc": "2.0", "id": self.asked, "method": method}
        if given:
            message["params"] = given
        stream = self.process.stdin
        if stream is None:
            msg = "the command has no standard input"
            raise Failed(msg)
        stream.write(json.dumps(message).encode() + b"\n")
        stream.flush()
        answer = self.answer()
        expect(answer.get("id") == self.asked, f"{method} was answered {answer}")
        return answer

    def answer(self, seconds: float = TIMEOUT) -> dict[str, Any]:
        """The next line the command writes, as JSON, within some seconds."""
        stream = self.process.stdout
        if stream is None:
            msg = "the command has no standard output"
            raise Failed(msg)
        deadline = time.monotonic() + seconds
        while b"\n" not in self.buffer:
            left = deadline - time.monotonic()
            ready, _, _ = select.select([stream], [], [], max(left, 0))
            expect(bool(ready), f"the command answered nothing within {seconds:g} s")
            chunk = os.read(stream.fileno(), 65536)
            expect(bool(chunk), "the command's output ended")
            self.buffer += chunk
        line, _, self.buffer = self.buffer.partition(b"\n")
        found: dict[str, Any] = json.loads(line)
        return found

    def call(self, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """A call of a tool in MCP's form of 2026-07-28; its result's data."""
        answer = self.ask("tools/call", {"name": tool, "arguments": arguments})
        result = answer.get("result", {})
        expect(result.get("isError") is False, f"{tool} answered {answer}")
        data: dict[str, Any] = result["structuredContent"]
        return data

    def until(self, job_id: str, states: set[str]) -> dict[str, Any]:
        """A job as get_job answers it, once its state is one of these."""
        deadline = time.monotonic() + 90
        while True:
            job = self.call("get_job", {"job_id": job_id, "wait_seconds": 30})
            if job["state"] in states:
                return job
            expect(time.monotonic() < deadline, f"job {job_id} is {job['state']}")

    def end(self) -> tuple[int | None, float]:
        """End the input; the command's exit status within 1 s, and how long."""
        began = time.monotonic()
        stream = self.process.stdin
        if stream is not None:
            stream.close()
        try:
            status: int | None = self.process.wait(timeout=1)
        except subprocess.TimeoutExpired:
            status = None
        return status, time.monotonic() - began

    def close(self) -> None:
        """Kill the command where it still runs, and close its pipes."""
        if self.process.poll() is None:
            self.process.kill()
        self.process.communicate(timeout=30)


def mcp(run: Run) -> None:
    """``mcp helper`` spoken to in raw JSON lines, through a kill of the server.

    The opening in both forms, the list in both, a check of ``resize`` with
    its settings as a text that spells them and as a list, a launch of
    ``resize`` followed to its end, a stop of ``wait``, the server killed and
    started again under the same command, and its end within 1 s of its
    input's.
    """
    answered = ai_command(run.store, "add", "helper")
    expect(answered[0] == 0, f"the add answered {answered}")
    line = McpLine(run.store)
    try:
        opened = line.ask(
            "initialize",
            {
                "protocolVersion": "2025-11-25",
                "capabilities": {},
                "clientInfo": {"name": "a workflow", "version": "1"},
            },
            modern=False,
        )
        expect(
            opened["result"]["protocolVersion"] == "2025-11-25",
            f"initialize answered {opened}",
        )
        found = line.ask("server/discover")["result"]
        expect(found["supportedVersions"] == ["2026-07-28"], f"discover: {found}")
        expect(
            found["instructions"].endswith(
                "Your launches are listed as launched by helper; you stop only those."
            )
            and len(found["instructions"]) <= 512,
            f"discover: {found}",
        )
        for modern in (True, False):
            listed = line.ask("tools/list", modern=modern)["result"]["tools"]
            expect(len(listed) == TOOLS, f"tools/list listed {len(listed)} tools")
        settings = {"folder": str(images(run.folder))}
        checked = line.call(
            "check_settings",
            {"command": "imgtool resize", "settings": json.dumps(settings)},
        )
        expect(
            (checked["ok"], checked["settings"]) == (True, settings),
            f"the check of a text answered {checked}",
        )
        refusal = line.ask(
            "tools/call",
            {
                "name": "check_settings",
                "arguments": {"command": "imgtool resize", "settings": [settings]},
            },
        )
        told = refusal["result"]["content"][0]["text"]
        expect(told == AS_OBJECT, f"the check of a list answered {refusal}")
        job = line.call(
            "launch_job",
            {"command": "imgtool resize", "key": "trip", "settings": settings},
        )["job"]
        done = line.until(job["job_id"], {"done", "stopped", "failed"})
        expect(
            (done["state"], done["result"]) == ("done", {"images": 3}),
            f"the resize ended {done}",
        )
        waiting = line.call(
            "launch_job",
            {"command": "imgtool wait", "key": "wait", "settings": {"seconds": 3600}},
        )["job"]
        line.until(waiting["job_id"], {"running"})
        stopping = line.call("stop_job", {"job_id": waiting["job_id"]})
        expect(stopping["asked"] == "now", f"stop_job answered {stopping}")
        stopped = line.until(waiting["job_id"], {"done", "stopped", "failed"})
        expect(stopped["state"] == "stopped", f"the wait ended {stopped}")
        run.server.process.kill()
        run.server.stop()
        down = line.ask("tools/call", {"name": "list_projects", "arguments": {}})
        told = down["result"]["content"][0]["text"]
        expect(told == NO_SERVER, f"a call while the server is down answered {down}")
        run.again()
        back = line.call("list_projects", {})
        names = [project["project"] for project in back["projects"]]
        expect(names == ["default"], f"list_projects answered {back}")
        status, took = line.end()
        expect(status == 0, f"the command ended with {status} after {took:.2f} s")
    finally:
        line.close()


NOT_VALID = (
    "This AI program's address is not valid: the server started again since it was "
    "copied, or the AI program was removed or never added. Tell the person, who "
    "opens the page anew from the server's Open: line and copies the address again "
    "from Tools."
)
"""What an address that does not fit answers, as its error's message."""

BY_POST = (
    "This is an AI program's address: give it to the AI program as its MCP server; "
    "a browser cannot use it."
)
"""What a fitting address answers a request by any method but POST."""

NEWER = {
    "io.modelcontextprotocol/protocolVersion": "2026-07-28",
    "io.modelcontextprotocol/clientCapabilities": {},
}
"""The envelope of MCP's form of 2026-07-28."""


def address_of(server: Server, name: str) -> str:
    """The path of an AI program's address, as the server's start-up lines print it."""
    start = f"  AI program {name}: http://127.0.0.1:{server.port}/mcp/{name}/"
    keys = [line[len(start) :] for line in server.banner if line.startswith(start)]
    expect(
        len(keys) == 1 and re.fullmatch(KEY, keys[0]) is not None,
        f"the start-up lines print one address of {name} with a key of 24 characters",
    )
    return f"/mcp/{name}/{keys[0]}"


def at_address(
    server: Server,
    path: str,
    message: object = None,
    *,
    method: str = "POST",
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, str], Any]:
    """A request at an address: its status, headers and JSON, None for no body."""
    connection = http.client.HTTPConnection("127.0.0.1", server.port, timeout=TIMEOUT)
    try:
        content = None if message is None else json.dumps(message).encode()
        sent = {"content-type": "application/json", **(headers or {})}
        connection.request(method, path, body=content, headers=sent)
        answer = connection.getresponse()
        got = {key.lower(): value for key, value in answer.getheaders()}
        read = answer.read()
    finally:
        connection.close()
    return answer.status, got, json.loads(read) if read else None


def asked(
    server: Server,
    path: str,
    method: str,
    params: dict[str, Any] | None = None,
    form: str = "2026-07-28",
) -> dict[str, Any]:
    """A request at an address in a form, with that form's headers; its answer.

    ``form`` is ``2026-07-28``, with its envelope and its three headers; a
    version of the handshake, sent as the version's header; or the empty
    text, the older form without that header.
    """
    given = dict(params or {})
    headers = {"mcp-protocol-version": form} if form else {}
    if form == "2026-07-28":
        given["_meta"] = NEWER
        headers["mcp-method"] = method
        if method == "tools/call":
            headers["mcp-name"] = given["name"]
    message = {"jsonrpc": "2.0", "id": 1, "method": method, "params": given}
    status, _, answer = at_address(server, path, message, headers=headers)
    expect(status == 200, f"{method} at the address answered {status}: {answer}")
    found: dict[str, Any] = answer
    return found


def called_at(
    server: Server,
    path: str,
    tool: str,
    arguments: dict[str, Any],
    form: str = "2026-07-28",
) -> dict[str, Any]:
    """A tool's call at an address; its data, which a refusal fails."""
    answer = asked(
        server, path, "tools/call", {"name": tool, "arguments": arguments}, form
    )
    result = answer.get("result", {})
    expect(result.get("isError") is False, f"{tool} at the address answered {answer}")
    data: dict[str, Any] = result["structuredContent"]
    return data


def mcp_address(run: Run) -> None:
    """MCP at helper's address in raw HTTP, through a restart, a removal and an add.

    ``ai add helper`` and a start, whose lines print helper's address; the
    older form (``initialize`` without a version header,
    ``notifications/initialized``, ``tools/list``) and the newer one with its
    three headers (``server/discover`` naming helper, ``tools/list``); a
    launch of ``resize`` followed to its end in the newer form, its log read
    in the older; a GET refused 405 and a page of another site 403; the server
    started again, the old address refused 404 with its sentence and the new
    one answered; helper removed and added again while the server runs, the
    old address refused at once and the new one, read from the page's list,
    answered.
    """
    answered = ai_command(run.store, "add", "helper")
    expect(answered[0] == 0, f"ai add helper answered {answered}")
    run.server.stop()
    run.again()
    path = address_of(run.server, "helper")
    opened = asked(
        run.server,
        path,
        "initialize",
        {"protocolVersion": "2025-11-25", "capabilities": {}},
        "",
    )
    expect(
        opened["result"]["protocolVersion"] == "2025-11-25",
        f"initialize answered {opened}",
    )
    status, _, nothing = at_address(
        run.server,
        path,
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        headers={"mcp-protocol-version": "2025-11-25"},
    )
    expect((status, nothing) == (202, None), f"initialized answered {status}")
    for form in ("2025-11-25", "2026-07-28"):
        listed = asked(run.server, path, "tools/list", None, form)
        tools = listed["result"]["tools"]
        expect(len(tools) == TOOLS, f"tools/list listed {len(tools)} tools")
    found = asked(run.server, path, "server/discover")["result"]
    expect(
        found["instructions"].endswith(
            "Your launches are listed as launched by helper; you stop only those."
        ),
        f"server/discover: {found}",
    )
    settings = {"folder": str(images(run.folder))}
    job = called_at(
        run.server,
        path,
        "launch_job",
        {"command": "imgtool resize", "key": "trip", "settings": settings},
    )["job"]
    until(
        lambda: (
            called_at(
                run.server,
                path,
                "get_job",
                {"job_id": job["job_id"], "wait_seconds": 30},
            )["state"]
            in {"done", "stopped", "failed"}
        ),
        120,
        "the resize's end",
    )
    done = called_at(run.server, path, "get_job", {"job_id": job["job_id"]})
    expect(
        (done["state"], done["result"]) == ("done", {"images": 3}),
        f"the resize ended {done}",
    )
    log = called_at(
        run.server, path, "read_job_log", {"job_id": job["job_id"]}, "2025-11-25"
    )
    expect(len(log["text"].splitlines()) == 3, f"its log read {log}")
    status, headers, refused = at_address(run.server, path, method="GET")
    expect(
        (status, headers.get("allow"), refused["error"]["message"])
        == (405, "POST", BY_POST),
        f"a GET answered {status}: {refused}",
    )
    status, _, refused = at_address(
        run.server,
        path,
        {"jsonrpc": "2.0", "id": 4, "method": "ping"},
        headers={"origin": "http://other.example"},
    )
    expect(status == 403, f"a page of another site's request answered {status}")
    run.server.stop()
    run.again()
    status, _, refused = at_address(
        run.server, path, {"jsonrpc": "2.0", "id": 5, "method": "ping"}
    )
    expect(
        (status, refused)
        == (
            404,
            {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -31000, "message": NOT_VALID},
            },
        ),
        f"the old address answered {status}: {refused}",
    )
    path = address_of(run.server, "helper")
    tools = asked(run.server, path, "tools/list")["result"]["tools"]
    expect(len(tools) == TOOLS, "the new address listed the tools")
    for words in (("remove", "helper"), ("add", "helper")):
        status, _, errors = ai_command(run.store, *words)
        expect(status == 0, f"ai {' '.join(words)} answered {status}: {errors}")
    status, _, refused = at_address(
        run.server, path, {"jsonrpc": "2.0", "id": 7, "method": "ping"}
    )
    expect(status == 404, f"the address of the name added again answered {status}")
    status, listed = run.server.ask("GET", "/api/ai")
    (program,) = listed["programs"]
    new = f"/mcp/helper/{program['key']}"
    answer = asked(run.server, new, "ping")
    expect(answer["result"]["resultType"] == "complete", f"ping answered {answer}")


def door_of(run: Run) -> Path:
    """``ai add helper`` on a server that runs; the private file it calls through."""
    answered = ai_command(run.store, "add", "helper")
    expect(answered[0] == 0, f"ai add helper answered {answered}")
    served = json.loads((run.store / "server.json").read_text(encoding="utf-8"))
    return Path(served["socket"])


def refused_in_the_store(door: Path, tool: str, arguments: dict[str, Any]) -> None:
    """A call of a tool in the store, refused as a closed place's."""
    status, answer = privately(door, tool, arguments)
    expect(
        status == 403 and "is closed to AI programs" in answer["text"],
        f"{tool} in the store answered {status}: {answer}",
    )


def photos(run: Run) -> Path:
    """A folder of the workflow that holds a folder and a small text file."""
    folder = run.folder / "photos"
    (folder / "may").mkdir(parents=True)
    (folder / "notes.txt").write_text("three photos\n", encoding="utf-8")
    return folder


def list_files(run: Run) -> None:
    """``list_files`` of a folder of the workflow; of the store, refused."""
    door = door_of(run)
    folder = photos(run)
    status, answer = privately(door, "list_files", {"path": str(folder)})
    expect(status == 200, f"list_files answered {status}: {answer}")
    entries = [
        (entry["name"], entry["kind"], entry["size"], entry["full_path"])
        for entry in answer["data"]["entries"]
    ]
    expect(
        entries
        == [
            ("may", "folder", None, str(folder / "may")),
            ("notes.txt", "file", 13, str(folder / "notes.txt")),
        ],
        f"list_files listed {answer}",
    )
    refused_in_the_store(door, "list_files", {"path": str(run.store)})


def read_file(run: Run) -> None:
    """``read_file`` of a small file of the workflow; of the store's, refused."""
    door = door_of(run)
    notes = photos(run) / "notes.txt"
    status, answer = privately(door, "read_file", {"path": str(notes)})
    expect(status == 200, f"read_file answered {status}: {answer}")
    read = answer["data"]
    expect(
        (read["path"], read["kind"], read["size"], read["end"], read["text"])
        == (str(notes), "text/plain", 13, 13, "three photos\n"),
        f"read_file read {answer}",
    )
    refused_in_the_store(door, "read_file", {"path": str(run.store / "server.json")})


def make_folder(run: Run) -> None:
    """``make_folder`` in a folder of the workflow, twice; in the store, refused."""
    door = door_of(run)
    folder = photos(run)
    for there in (False, True):
        status, answer = privately(
            door, "make_folder", {"path": str(folder), "name": "june"}
        )
        expect(
            (status, answer.get("data"))
            == (200, {"path": str(folder / "june"), "already_there": there}),
            f"make_folder answered {status}: {answer}",
        )
    expect((folder / "june").is_dir(), "make_folder made no folder")
    refused_in_the_store(door, "make_folder", {"path": str(run.store), "name": "x"})
    expect(not (run.store / "x").exists(), "make_folder made a folder in the store")


def rename_job(run: Run) -> None:
    """``rename_job`` of the person's job, kept; a name of 201 characters refused."""
    door = door_of(run)
    job_id = run.launch("first", ["wait"], {"seconds": 1})
    status, answer = privately(door, "rename_job", {"job_id": job_id, "name": "beach"})
    row = answer.get("data") or {}
    expect(
        (status, row.get("name"), row.get("launched_by"))
        == (200, "beach", "the person"),
        f"rename_job answered {status}: {answer}",
    )
    expect(run.server.job(job_id)["name"] == "beach", "the page reads another name")
    status, answer = privately(
        door, "rename_job", {"job_id": job_id, "name": "x" * 201}
    )
    expect(status == 400, f"a name of 201 characters answered {status}: {answer}")
    expect(run.server.final(job_id)["name"] == "beach", "the refused name was kept")


def run_job_again(run: Run) -> None:
    """``run_job_again`` of the person's ``wait``: refused, then run as helper's.

    Refused while the project's switch is off; once it is on, run 2 is
    helper's, with the settings given laid over the job's.
    """
    door = door_of(run)
    job_id = run.launch("first", ["wait"], {"seconds": 2})
    run.server.final(job_id)
    asked = {"job_id": job_id, "key": "again", "overwrite": True}
    status, answer = privately(door, "run_job_again", asked)
    expect(status == 403, f"run_job_again answered {status} where it is off: {answer}")
    default = run.store / "projects" / "default.json"
    saved = json.loads(default.read_text(encoding="utf-8"))
    default.write_text(json.dumps({**saved, "ai_destructive": True}), "utf-8")
    status, answer = privately(
        door, "run_job_again", {**asked, "settings": {"seconds": 1}}
    )
    row = answer.get("data", {}).get("job", {})
    expect(
        (status, row.get("launched_by")) == (200, "helper"),
        f"run_job_again answered {status}: {answer}",
    )
    job = run.server.final(job_id)
    expect((job["run"], job["by"]) == (2, "helper"), f"run 2 is {job}")
    log = run.server.log(job_id)
    expect(log == "waited 0 s\n", f"run 2 logged {log!r}")
    _, detail = run.server.ask("GET", f"/api/jobs/{job_id}")
    expect(detail["settings"] == {"seconds": 1}, f"run 2 ran with {detail}")


def location_status(run: Run) -> None:
    """``location_status`` of ``here``: this machine's commands, then kept."""
    door = door_of(run)
    asked = {"project": "default", "location": "here"}
    status, answer = privately(door, "location_status", asked)
    data = answer.get("data") or {}
    commands = data.get("commands") or []
    words = [command["words"] for command in commands]
    expect(
        (status, data.get("kind"), data.get("runs_at"), words[:3])
        == (
            200,
            "local",
            "this machine",
            [["uname", "-s"], ["getconf", "_NPROCESSORS_ONLN"], ["uptime"]],
        ),
        f"location_status answered {status}: {answer}",
    )
    processors = commands[1]
    expect(
        processors["status"] == 0 and processors["output"].strip().isdigit(),
        f"getconf answered {processors}",
    )
    status, answer = privately(door, "location_status", asked)
    again = answer.get("data") or {}
    expect(
        (status, again.get("given_again"), again.get("commands"))
        == (200, True, commands),
        f"location_status asked again answered {status}: {answer}",
    )
    status, answer = privately(
        door, "location_status", {**asked, "what": "disk", "path": "data"}
    )
    expect(status == 400, f"a relative path answered {status}: {answer}")


WORKFLOWS: dict[str, Callable[[Run], None]] = {
    "ends": ends,
    "fails": fails,
    "stop": stop,
    "ignores-stop": ignores_stop,
    "launch-twice": launch_twice,
    "server-killed": server_killed,
    "delete-running": delete_running,
    "restart-done": restart_done,
    "restart-edited": restart_edited,
    "restart-killed": restart_killed,
    "files": files,
    "page": page,
    "slurm": slurm,
    "pbs": pbs,
    "ssh": ssh,
    "container": container,
    "ai": ai,
    "private-file": private_file,
    "ai-page": ai_page,
    "mcp": mcp,
    "mcp-address": mcp_address,
    "list-files": list_files,
    "read-file": read_file,
    "make-folder": make_folder,
    "rename-job": rename_job,
    "run-job-again": run_job_again,
    "location-status": location_status,
}
"""Every workflow, by its name."""


def workflow(name: str) -> str | None:
    """Run one workflow; why it failed, or None where it passed."""
    run = None
    try:
        run = Run(name)
        WORKFLOWS[name](run)
    except Failed as failed:
        return str(failed)
    except Exception as error:  # noqa: BLE001 - a workflow's error fails it
        return f"{type(error).__name__}: {error}"
    finally:
        if run is not None:
            left = run.end()
            if left:
                print(f"  {name}: ended job scripts left running: {left}")
    return None


def masked(text: str) -> str:
    """A text with every key and every token's value written ``…``.

    A key stands in an address, ``/mcp/NAME/KEY``, or as the value of a
    ``key`` field, as an answer of the page's routes gives it, printed as
    Python or as JSON prints it.
    """
    hidden = re.sub(r"(/mcp/[^/\s]+/)[A-Za-z0-9_-]+", r"\1…", text)
    hidden = re.sub(r"""(['"]key['"]:\s*['"])[A-Za-z0-9_-]+""", r"\1…", hidden)
    return re.sub(r"(token=)[^\s&'\"]+", r"\1…", hidden)


def main(names: list[str]) -> int:
    """Run the workflows named, or all; the exit status."""
    unknown = [name for name in names if name not in WORKFLOWS]
    if unknown:
        named = ", ".join(unknown)
        print(f"no workflow is named {named}; there are {', '.join(WORKFLOWS)}")
        return 2
    failed = 0
    for name in names or list(WORKFLOWS):
        started = time.monotonic()
        why = workflow(name)
        took = time.monotonic() - started
        if why is None:
            print(f"PASS {name} ({took:.1f} s)")
        else:
            failed += 1
            print(f"FAIL {name}: {masked(why)}")
            errors = Path(__file__).parent / "artifacts" / name / "server.err"
            if errors.exists():
                print(masked(errors.read_text(encoding="utf-8", errors="replace")))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
