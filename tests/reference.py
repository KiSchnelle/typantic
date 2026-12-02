"""The reference apps: resizing images, training on them.

The help pages of the first are pinned under ``pages/``; the config template of
the second, and the same file after a user prepared a run, under ``templates/``.
"""

from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, Field, SecretStr

from typantic.app import App
from typantic.markers import AppliesWhen, Hint


class Resize(BaseModel):
    """Resize every image in a folder."""

    source: Annotated[
        Path, Hint(positional=True), Field(description="Folder with the images.")
    ]
    width: Annotated[int, Field(ge=100, description="Width in pixels.")] = 800
    format: Annotated[Literal["png", "jpeg"], Field(description="File format.")] = "png"
    quality: Annotated[
        int, AppliesWhen(format="jpeg"), Field(description="JPEG quality.")
    ] = 90
    fast: Annotated[bool, Field(description="Skip the slow checks.")] = False
    token: Annotated[
        SecretStr | None,
        Hint(envvar="IMGTOOL_TOKEN"),
        Field(description="Access token."),
    ] = None
    output: Annotated[
        Path,
        Hint(short="-o", group="Output"),
        Field(description="Where the resized images go."),
    ] = Path("resized")


class Train(BaseModel):
    """Train a model on the resized images."""

    epochs: Annotated[int, Field(ge=1, description="Passes over the images.")] = 10


def resize(settings: Resize) -> None:
    return None


def train(settings: Train) -> None:
    return None


def make_app(groups=None):
    app = App(
        "imgtool",
        help="Resize images and train a model on them.",
        groups=groups,
        version="1.0",
    )
    app.add(Resize, resize)
    app.add(Train, train)
    return app


class Window(BaseModel):
    low: int = 0
    high: int = 1


class Prepared(BaseModel):
    """Resize every image in a folder."""

    source: Annotated[
        Path, Hint(positional=True), Field(description="Folder with the images.")
    ]
    width: Annotated[int, Field(ge=100, description="Width in pixels.")] = 800
    format: Annotated[Literal["png", "jpeg"], Field(description="File format.")] = "png"
    quality: Annotated[
        int, AppliesWhen(format="jpeg"), Field(description="JPEG quality.")
    ] = 90
    fast: Annotated[bool, Field(description="Skip the slow checks.")] = False
    tags: Annotated[
        list[str], Field(description="Labels written into each image.")
    ] = []
    size: Annotated[
        tuple[int, int], Field(description="Thumbnail size, width then height.")
    ] = (640, 480)
    window: Annotated[
        Window | None,
        Field(description="Intensity window. Left out, no window is applied."),
    ] = None
    token: Annotated[
        SecretStr | None,
        Hint(envvar="IMGTOOL_TOKEN"),
        Field(description="Access token."),
    ] = None
    output: Annotated[
        Path,
        Hint(short="-o", group="Output"),
        Field(description="Where the resized images go."),
    ] = Path("resized")


def make_template_app():
    app = App("imgtool", version="1.2")
    app.add(Prepared, resize, name="resize")
    return app
