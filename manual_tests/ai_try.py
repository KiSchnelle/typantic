"""Prepare a try of the server with a real AI program; the script starts nothing.

    uv run python manual_tests/ai_try.py NAME

It removes an earlier try and makes the store ``artifacts/ai-try/store`` beside
this file, with the project ``holiday``: three small pictures in
``artifacts/ai-try/photos`` as its folder, the location ``here`` and the usual
value ``imgtool resize: {"width": 320}``. It runs ``ai add NAME`` on that store
through the console script, then prints the store, the line that starts the
server, the line ``ai add`` printed to give the AI program on this machine,
and six requests a person would type to it, the folder of the pictures filled
in. Starting the server and the AI program is the person's. Where the earlier
try's server still runs on this machine, it says so, removes nothing and ends
with status 1: the store is not removed under a server that serves it.
"""

import json
import os
import shlex
import shutil
import subprocess
import sys

from _synthetic import ARTIFACTS, SCRIPT, images

from typantic.server import private
from typantic.server.store import Project

TRY = ARTIFACTS / "ai-try"
"""The folder of the try: its store and its pictures."""

REQUESTS = (
    "Which commands can you run on my job server?",
    "What settings does imgtool resize take in project holiday?",
    "Resize the pictures in {} in project holiday, and tell me when it is done.",
    "Show me what that job printed and the files it wrote.",
    "Start imgtool wait in project holiday, check that it runs, then stop it.",
    "Run imgtool fail and tell me why it failed.",
)
"""What a person asks the AI program, one at a time, the folder filled in."""


def main(arguments: list[str]) -> int:
    """Prepare the try for the AI program named; the exit status."""
    if len(arguments) != 1:
        print("give the AI program's name: ai_try.py NAME")
        return 2
    (name,) = arguments
    store = TRY / "store"
    earlier = private.read_served(store / "server.json")
    if (
        earlier is not None
        and earlier["host"] == private.host_name()
        and runs(earlier["pid"])
    ):
        print(
            f"the earlier try's server still runs (pid {earlier['pid']}); stop it first"
        )
        return 1
    if TRY.exists():
        shutil.rmtree(TRY)
    TRY.mkdir(parents=True)
    photos = images(TRY, name="photos")
    (store / "projects").mkdir(parents=True, mode=0o700)
    store.chmod(0o700)
    project = Project.model_validate(
        {
            "roots": [str(photos)],
            "locations": {"here": {"kind": "local"}},
            "defaults": {"imgtool resize": {"width": 320}},
        }
    )
    (store / "projects" / "holiday.json").write_text(
        f"{json.dumps(project.model_dump(mode='json'), indent=2)}\n",
        encoding="utf-8",
    )
    added = subprocess.run(
        [str(SCRIPT), "ai", "add", name, "--store", str(store)],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    if added.returncode != 0:
        print(f"ai add {name} answered {added.returncode}: {added.stderr.strip()}")
        return 1
    printed = added.stdout.splitlines()
    here = printed[printed.index("  On this machine:") + 1].strip()
    serve = f"{shlex.quote(str(SCRIPT))} serve --store {shlex.quote(str(store))}"
    print(f"The store: {store}")
    print("Start the server in a terminal of its own:")
    print(f"  {serve}")
    print(f"Give {name} this line as its MCP server:")
    print(f"  {here}")
    print("Then ask, one at a time:")
    for number, asked in enumerate(REQUESTS, start=1):
        print(f"  {number}. {asked.format(photos)}")
    return 0


def runs(pid: int) -> bool:
    """Whether a process of this account runs with this pid."""
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except (ProcessLookupError, PermissionError):
        return False
    return True


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
