"""A tool to test the server with: it resizes images, waits, fails and uploads.

Each command prints what it does, a line at a time, as a job's log shows it.

Where ``IMGTOOL_HOLD`` names a file, a check of ``wait``'s settings writes that
file and waits until it is removed, 60 s at most: a test holds a check, as a
tool that imports slowly holds it, for as long as it needs.
"""

import os
import signal
import time
from pathlib import Path
from typing import Annotated, Self

from pydantic import BaseModel, Field, SecretStr, model_validator

from typantic import App, Hint, Output
from typantic.entry import VARIABLE

HOLD = "IMGTOOL_HOLD"
"""The variable that names the file a check of ``wait`` waits on."""


class Resize(BaseModel):
    """Resize every image in a folder."""

    folder: Annotated[Path, Field(description="Folder with the images.")]
    width: Annotated[int, Field(ge=100), Hint(envvar="IMGTOOL_WIDTH")] = 800
    out: Annotated[
        Path, Output(), Field(description="Where the resized images go.")
    ] = Path("resized")


class Resized(BaseModel):
    """What a resize made."""

    images: int


def resize(settings: Resize) -> Resized:
    """Write one text file per image into ``out``, and print a line for each."""
    settings.out.mkdir(parents=True, exist_ok=True)
    images = sorted(settings.folder.glob("*.png"))
    for image in images:
        line = f"{image.name}: {settings.width} px wide"
        print(line, flush=True)  # noqa: T201 - a tool's progress is what it prints
        (settings.out / f"{image.name}.txt").write_text(f"{line}\n", encoding="utf-8")
    return Resized(images=len(images))


class Wait(BaseModel):
    """Wait until the time is up, printing a line every second."""

    seconds: Annotated[float, Field(ge=0, description="How long to wait.")] = 3600
    ignore_term: Annotated[bool, Field(description="Go on through a TERM signal.")] = (
        False
    )

    @model_validator(mode="after")
    def _held(self) -> Self:
        """Where a check is held, write its file and wait until it is removed."""
        held = os.environ.get(HOLD)
        if held and os.environ.get(VARIABLE) == "check":
            hold = Path(held)
            hold.write_text(f"{os.getpid()}\n", encoding="utf-8")
            end = time.monotonic() + 60
            while hold.exists() and time.monotonic() < end:
                time.sleep(0.01)
        return self


def wait(settings: Wait) -> None:
    """Print a line every second until the time is up."""
    if settings.ignore_term:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
    end = time.monotonic() + settings.seconds
    waited = 0
    while (left := end - time.monotonic()) > 0:
        print(f"waited {waited} s", flush=True)  # noqa: T201 - its progress
        time.sleep(min(1.0, left))
        waited += 1


class Fail(BaseModel):
    """Fail with an error."""

    message: Annotated[str, Field(description="What the error says.")] = (
        "the disk is full"
    )


def fail(settings: Fail) -> None:
    """Raise an error with the message."""
    raise RuntimeError(settings.message)


class Upload(BaseModel):
    """Upload every image in a folder."""

    folder: Annotated[Path, Field(description="Folder with the images.")]
    token: Annotated[
        SecretStr,
        Hint(envvar="IMGTOOL_TOKEN"),
        Field(description="The token the upload is made with."),
    ]


def upload(settings: Upload) -> None:
    """Print a line for each image, as if it were uploaded."""
    for image in sorted(settings.folder.glob("*.png")):
        print(f"{image.name}: uploaded", flush=True)  # noqa: T201 - its progress


app = App("imgtool", help="Prepare images.", version="1.2")
app.add(Resize, resize)
app.add(Wait, wait, service=True)
app.add(Fail, fail)
app.add(Upload, upload)
