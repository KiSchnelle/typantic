"""A tool to test the page with: a large command and one for each kind of setting.

It also has a destructive command, a report and a fill. ``train`` takes 83
settings in six groups, as a large command does: mostly numbers, switches and
settings that take one of a few values, some settings that may also be nothing, a
few lists, and a few settings that take more than one kind of value. It prints a
line and writes its settings into ``out``.

``clear out`` deletes the files in a folder it is given, every one or those older
than some days; it refuses a relative folder, which would be read from the folder
it runs in. Its ``days`` counts only where ``mode`` is ``older``, so a value given
there otherwise is dropped with a notice. ``report`` writes a log of the size it
is given, over the time it is given, with lines that name a warning and an
error, and returns a result that nests. ``fill`` writes into ``out`` what a
folder browser is looked at with: some hundreds of small pictures in ``sub``,
a large picture, an SVG, an HTML and a JavaScript file that each hold a script,
a short and a long text, a file of no kind a page shows, and folders inside
folders; the sizes of the large picture and the long text are its settings.

Each other command has a kind of setting the page shows, and each but ``order``
and ``total`` prints what it was given, a line at a time: ``export`` has
settings that count only with another's value, one of them in a chain; ``pack``
lists of text, of numbers and of small models, a mapping, a pair and a
dataclass with a default of its own; ``draw`` choices, with a tag and without,
one of two models, one of two numbers and a required one of a number or
nothing; ``connect`` nested models, gone into, taken as one value, that may be
nothing (one with a model as its default, one taken as one value), and one that
holds a secret; ``send`` a required secret read from ``FORMTOOL_TOKEN``, a
secret that reads no variable and a setting of any JSON; ``fetch`` a required
nested model that needs only its secret, read from ``FORMTOOL_KEY``; ``order``
a setting read through an alias path and one pydantic cannot describe, and
prints its words in order on one line; ``tune`` reads its settings from a file
only; and ``total`` takes one value, a list of numbers, as its settings, and
prints their sum.
"""

import enum
import json
import math
import struct
import sys
import time
import zlib
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, AliasPath, BaseModel, Field, RootModel, SecretStr

from typantic import App, AppliesWhen, Hint, Output, group


class Cache(enum.Enum):
    """Where the images are kept while training."""

    NONE = "none"
    MEMORY = "memory"
    DISK = "disk"


class Size(enum.Enum):
    """How large the model is."""

    TINY = "tiny"
    SMALL = "small"
    MEDIUM = "medium"
    LARGE = "large"


class Precision(enum.Enum):
    """The precision of the arithmetic."""

    FULL = "full"
    HALF = "half"
    MIXED = "mixed"


class Effort(enum.Enum):
    """How much work goes into preparing the model before it trains."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class Method(enum.Enum):
    """How each step changes the model."""

    PLAIN = "plain"
    STEADY = "steady"
    QUICK = "quick"
    MIXED = "mixed"


class Packing(enum.Enum):
    """How the trained weights are stored."""

    NONE = "none"
    SMALL = "small"
    SMALLER = "smaller"


class Part(enum.Enum):
    """The part of the images the checks run on."""

    FIRST = "first"
    SECOND = "second"
    THIRD = "third"


class Format(enum.Enum):
    """The file the trained model is written as."""

    NATIVE = "native"
    PORTABLE = "portable"
    NONE = "none"


@group("Data")
class Data(BaseModel):
    """The images and how they are read."""

    images: Annotated[Path, Field(description="Folder with the images.")]
    labels: Annotated[Path, Field(description="Folder with their labels.")] = Path(
        "labels"
    )
    out: Annotated[
        Path, Output(), Field(description="Where the trained model goes.")
    ] = Path("trained")
    side: Annotated[int, Field(ge=16, description="Side in pixels.")] = 500
    share: Annotated[
        float, Field(gt=0, le=1, description="The share of the images used.")
    ] = 1.0
    cache: Cache = Cache.NONE
    readers: Annotated[int, Field(ge=0, description="Processes that read.")] = 4
    shuffle: bool = True
    one_label: Annotated[bool, Field(description="Train every label as one.")] = False
    chosen: Annotated[
        list[int] | None, Field(description="Only these labels; all by default.")
    ] = None
    keep_shape: bool = False
    seed: int = 0


@group("Run")
class Run(BaseModel):
    """How long it trains and what it keeps."""

    epochs: Annotated[int, Field(ge=1)] = 100
    wait: Annotated[int, Field(ge=0, description="Epochs without progress.")] = 20
    step: Annotated[
        int | float, Field(description="Images a step, or a share of the memory.")
    ] = 10
    hours: Annotated[
        float | None, Field(gt=0, description="A time limit in place of epochs.")
    ] = None
    keep_every: Annotated[int, Field(description="Epochs; -1 for never.")] = -1
    resume: bool = False
    repeatable: bool = True
    check: Annotated[bool, Field(description="Check after each epoch.")] = True
    charts: bool = False
    device: Annotated[
        int | str, Field(description="A device's number, or auto, or cpu.")
    ] = "auto"
    tag: Annotated[str | None, Field(description="A word to find the run by.")] = None


@group("Model")
class Model(BaseModel):
    """The model trained."""

    size: Size = Size.SMALL
    warm_start: bool = True
    precision: Precision = Precision.MIXED
    held: Annotated[
        int | list[int] | None,
        Field(description="The first layers kept, or these layers."),
    ] = None
    thinning: Annotated[float, Field(ge=0, lt=1)] = 0.0
    effort: Effort = Effort.LOW
    cell: Annotated[int, Field(ge=1)] = 16
    method: Method = Method.PLAIN
    packing: Packing = Packing.NONE


@group("Hyperparameters")
class Hyperparameters(BaseModel):
    """The rates, weights and changes made to the images while training."""

    rate: Annotated[float, Field(gt=0)] = 0.01
    rate_last: Annotated[float, Field(gt=0, description="A share of the first.")] = 0.1
    carry: Annotated[float, Field(ge=0, le=1)] = 0.9
    shrink: Annotated[float, Field(ge=0)] = 0.001
    warm_epochs: Annotated[float, Field(ge=0)] = 2.0
    warm_carry: Annotated[float, Field(ge=0, le=1)] = 0.5
    warm_rate: Annotated[float, Field(ge=0)] = 0.1
    place_weight: Annotated[float, Field(ge=0)] = 5.0
    kind_weight: Annotated[float, Field(ge=0)] = 1.0
    edge_weight: Annotated[float, Field(ge=0)] = 2.0
    soften: Annotated[float, Field(ge=0, le=1)] = 0.0
    pace: Annotated[int, Field(ge=1)] = 50
    tint: Annotated[float, Field(ge=0, le=1)] = 0.02
    richness: Annotated[float, Field(ge=0, le=1)] = 0.5
    brightness: Annotated[float, Field(ge=0, le=1)] = 0.5
    turn: Annotated[float, Field(ge=-180, le=180)] = 0.0
    shift: Annotated[float, Field(ge=0, le=1)] = 0.1
    zoom: Annotated[float, Field(ge=0)] = 0.5
    slant: Annotated[float, Field(ge=-180, le=180)] = 0.0
    depth: Annotated[float, Field(ge=0, le=0.01)] = 0.0
    flip_vertical: Annotated[float, Field(ge=0, le=1)] = 0.0
    flip_horizontal: Annotated[float, Field(ge=0, le=1)] = 0.5
    swap_colours: Annotated[float, Field(ge=0, le=1)] = 0.0
    tile: Annotated[float, Field(ge=0, le=1)] = 0.5
    blend: Annotated[float, Field(ge=0, le=1)] = 0.0
    patch: Annotated[float, Field(ge=0, le=1)] = 0.0
    paste: Annotated[float, Field(ge=0, le=1)] = 0.0
    paste_mode: Literal["copy", "move"] = "copy"
    wipe: Annotated[float, Field(ge=0, le=1)] = 0.2
    plain_epochs: Annotated[
        int, Field(ge=0, description="The last epochs without tiles.")
    ] = 5
    join_masks: bool = True
    mask_shrink: Annotated[int, Field(ge=1)] = 2
    curve: Annotated[bool, Field(description="Lower the rate along a curve.")] = False
    many_sides: bool = False


@group("Checks")
class Checks(BaseModel):
    """The checks made while training."""

    threshold: Annotated[
        float | None, Field(ge=0, le=1, description="The lowest kept; 0.01 if none.")
    ] = None
    overlap: Annotated[float, Field(ge=0, le=1)] = 0.5
    most: Annotated[int, Field(ge=1, description="The most found in an image.")] = 100
    quick: bool = False
    write_found: bool = False
    part: Part = Part.SECOND
    varied: bool = False
    charts_every: Annotated[int | None, Field(ge=1)] = None
    any_label: bool = False


@group("Output")
class Written(BaseModel):
    """What is written, and how."""

    verbose: bool = True
    overwrite: bool = False
    save: bool = True
    log_every: Annotated[int, Field(ge=1)] = 10
    keep_best: Annotated[int, Field(ge=0)] = 1
    note: Annotated[str, Field(description="A line written beside the model.")] = ""
    format: Format = Format.NATIVE
    tags: Annotated[
        list[str], Field(description="Words written beside the model.")
    ] = []


# pydantic lists the settings of the last base class first, so the groups are
# listed from the last to the first.
class Train(Written, Checks, Hyperparameters, Model, Run, Data):
    """Train a model on a folder of labelled images."""


def train(settings: Train) -> None:
    """Print the epochs it would train, and write its settings into ``out``."""
    settings.out.mkdir(parents=True, exist_ok=True)
    print(f"training a {settings.size.value} model", flush=True)  # noqa: T201
    given = settings.model_dump(mode="json")
    (settings.out / "settings.json").write_text(json.dumps(given), encoding="utf-8")


def _absolute(folder: Path) -> Path:
    """The folder, where it is given from the root.

    Raises:
        ValueError: The folder is relative: it would be read from the folder the
            process runs in.
    """
    if not folder.is_absolute():
        msg = "give it from /: a relative folder is read from where the command runs"
        raise ValueError(msg)
    return folder


class ClearOut(BaseModel):
    """Delete the files in a folder: every one, or those older than some days."""

    folder: Annotated[
        Path,
        AfterValidator(_absolute),
        Field(description="The folder whose files go."),
    ]
    mode: Annotated[
        Literal["all", "older"], Field(description="Every file, or the older ones.")
    ] = "all"
    days: Annotated[
        int,
        AppliesWhen(mode="older"),
        Field(ge=0, description="How many days old a file that goes is."),
    ] = 30


class Cleared(BaseModel):
    """What a clear out deleted."""

    files: int


DAY = 24 * 60 * 60
"""The seconds of a day."""


def clear_out(settings: ClearOut) -> Cleared:
    """Delete the files directly in ``folder`` that ``mode`` chooses, naming each.

    A folder inside it stays, and so does what it holds.
    """
    oldest = time.time() - settings.days * DAY
    files = 0
    for path in sorted(settings.folder.iterdir()):
        if not path.is_file() or path.is_symlink():
            continue
        if settings.mode == "older" and path.stat().st_mtime >= oldest:
            continue
        print(f"deleting {path.name}", flush=True)  # noqa: T201 - its progress
        path.unlink()
        files += 1
    return Cleared(files=files)


class Report(BaseModel):
    """Write a report of a given size into the log, over a given time."""

    size: Annotated[int, Field(ge=0, description="How many bytes the log gets.")] = (
        100_000
    )
    seconds: Annotated[
        float, Field(ge=0, description="How long the writing takes.")
    ] = 0.0


class Counts(BaseModel):
    """How many lines of a report name a warning and an error."""

    warnings: int
    errors: int


class Reported(BaseModel):
    """What a report wrote."""

    lines: int
    bytes: int
    counts: Counts


LINE = 64
"""The bytes of a report's line, its line break included."""

WARNED = 100
"""Every this many lines, a report's line names a warning."""


def _line(number: int, total: int) -> tuple[str, str]:
    """A report's line of ``LINE`` bytes, and what it names.

    The line in the middle names an error, and the one after it, indented, says
    more of it; every hundredth other line names a warning.
    """
    middle = total // 2
    if number == middle:
        said, named = f"line {number:06d} ERROR: a value could not be read", "error"
    elif middle > 0 and number == middle + 1:
        said, named = "  it is left out", ""
    elif number % WARNED == 0:
        said, named = f"line {number:06d} WARNING: a value was rounded", "warning"
    else:
        said, named = f"line {number:06d}", ""
    return said.ljust(LINE - 1, ".") + "\n", named


def report(settings: Report) -> Reported:
    """Write ``size`` bytes of lines into the log, spread over ``seconds``."""
    total, rest = divmod(settings.size, LINE)
    lines = total + (rest > 0)
    start = time.monotonic()
    counts = {"warning": 0, "error": 0, "": 0}
    for number in range(1, lines + 1):
        if settings.seconds > 0:
            due = start + settings.seconds * (number - 1) / lines
            time.sleep(max(0.0, due - time.monotonic()))
        if number > total:
            text, named = "." * (rest - 1) + "\n", ""
        else:
            text, named = _line(number, total)
        counts[named] += 1
        sys.stdout.write(text)
        if settings.seconds > 0:
            sys.stdout.flush()
    sys.stdout.flush()
    left = start + settings.seconds - time.monotonic()
    if left > 0:
        time.sleep(left)
    return Reported(
        lines=lines,
        bytes=settings.size,
        counts=Counts(warnings=counts["warning"], errors=counts["error"]),
    )


class Fill(BaseModel):
    """Fill a folder with pictures and with files of other kinds."""

    out: Annotated[Path, Output(), Field(description="The folder filled.")] = Path(
        "filled"
    )
    pictures: Annotated[
        int, Field(ge=0, description="How many small pictures go into sub.")
    ] = 640
    large: Annotated[
        int, Field(ge=1, description="The least bytes of the one large picture.")
    ] = 23 * 1024 * 1024
    long: Annotated[
        int, Field(ge=0, description="The least bytes of the long text file.")
    ] = 2 * 1024 * 1024


class Filled(BaseModel):
    """What a fill wrote."""

    files: int


SCRIPTED = (
    'document.title = "{name} ran its script";\nfetch("/api/tools?from={name}");\n'
)
"""What the script of a file written to hold one does: it changes the title of
the document it runs in and asks an address of the server, so that a look
tells whether it ran."""


def _png(width: int, rows: list[bytes], level: int = 0) -> bytes:
    """A PNG of 8-bit RGB rows, each ``width`` pixels, compressed at ``level``.

    Each row is a row's pixels without its filter byte; ``rows`` may repeat one.
    Level 0 stores the pixels as they are, so a picture's size follows its side.
    """
    raw = b"".join(b"\x00" + row for row in rows)

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    header = struct.pack(">IIBBBBB", width, len(rows), 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(raw, level))
        + chunk(b"IEND", b"")
    )


def _written(path: Path, data: bytes | str) -> Path:
    """Write a file, its folder made where it is missing; the file's path."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, str):
        path.write_text(data, encoding="utf-8")
    else:
        path.write_bytes(data)
    print(f"wrote {path}", flush=True)  # noqa: T201 - its log
    return path


def fill(settings: Fill) -> Filled:
    """Write the pictures and files into ``out``, and print a line for each.

    ``sub`` holds the small pictures and a folder inside a folder; ``out`` itself
    holds the large picture, an SVG, an HTML and a JavaScript file that each hold a
    script, a short and a long text, and a file of no kind a page shows.
    """
    out = settings.out
    for number in range(1, settings.pictures + 1):
        pixel = bytes(((number * 37) % 256, (number * 91) % 256, (number * 53) % 256))
        path = out / "sub" / f"photo_{number:04d}.png"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(_png(24, [pixel * 24] * 24, level=9))
    said = f"wrote {settings.pictures} pictures into {out / 'sub'}"
    print(said, flush=True)  # noqa: T201 - its log
    side = math.ceil(math.sqrt(settings.large / 3))
    bands = [bytes((band * 16, 96, 255 - band * 16)) * side for band in range(16)]
    large = _png(side, [bands[row * 16 // side] for row in range(side)])
    written = [
        _written(out / "panorama.png", large),
        _written(
            out / "drawing.svg",
            '<svg xmlns="http://www.w3.org/2000/svg" width="240" height="120">\n'
            '<rect width="240" height="120" fill="#0369a1"/>\n'
            '<text x="20" y="66" fill="#ffffff" font-size="24">drawing</text>\n'
            f"<script>{SCRIPTED.format(name='drawing.svg')}</script>\n"
            "</svg>\n",
        ),
        _written(
            out / "page.html",
            "<!doctype html>\n<title>page</title>\n<p>A page a job wrote.</p>\n"
            '<img src="/api/tools?from=page.html-picture" alt="">\n'
            f"<script>{SCRIPTED.format(name='page.html')}</script>\n",
        ),
        _written(out / "script.js", SCRIPTED.format(name="script.js")),
        _written(out / "notes.txt", "A short text a job wrote.\n<b>not bold</b>\n"),
        _written(
            out / "long.txt",
            "".join(
                f"line {number:07d} of the long text\n"
                for number in range(1, settings.long // 30 + 2)
            ),
        ),
        _written(out / "data.bin", bytes(range(256)) * 4),
        _written(out / "sub" / "deeper" / "deepest" / "notes.txt", "Deep inside.\n"),
    ]
    return Filled(files=settings.pictures + len(written))


def _said(settings: BaseModel) -> None:
    """Print each setting given, a line at a time, as the job's log shows it."""
    for name, value in settings.model_dump(mode="json").items():
        print(f"{name}: {json.dumps(value)}", flush=True)  # noqa: T201 - its log


class Export(BaseModel):
    """Export a picture in a format, compressed at a level where it can be."""

    picture: Annotated[Path, Field(description="The picture exported.")]
    format: Literal["png", "jpeg", "svg"] = "png"
    compress: Annotated[
        bool,
        AppliesWhen(format=("png", "jpeg")),
        Field(description="Make the file smaller."),
    ] = True
    level: Annotated[
        int,
        AppliesWhen(compress=True),
        Field(ge=0, le=9, description="How hard it is compressed."),
    ] = 6
    quality: Annotated[int, AppliesWhen(format="jpeg"), Field(ge=1, le=100)] = 90
    strip: Annotated[
        bool,
        AppliesWhen(format="svg") | AppliesWhen(compress=True),
        Field(description="Leave out the picture's metadata."),
    ] = False
    effort: Annotated[
        int,
        AppliesWhen(format="png"),
        AppliesWhen(compress=True),
        Field(ge=1, le=3, description="How long the compression may take."),
    ] = 1


def export(settings: Export) -> None:
    """Print what the export was given."""
    _said(settings)


class Box(BaseModel):
    """A box's size."""

    width: Annotated[int, Field(ge=1)]
    height: Annotated[int, Field(ge=1)] = 1


@dataclass
class Sheet:
    """The sheet the boxes are cut from."""

    width: int = 1
    height: int = 1


class Pack(BaseModel):
    """Pack boxes of given sizes, each under a label."""

    names: Annotated[list[str], Field(description="A name for each box.")] = []
    sizes: Annotated[list[int], Field(description="The sizes boxes come in.")] = [
        1,
        2,
    ]
    boxes: list[Box] = []
    labels: Annotated[
        dict[str, int], Field(description="How many boxes get each label.")
    ] = {}
    size: Annotated[
        tuple[int, int], Field(description="The width and height of the pallet.")
    ] = (10, 20)
    sheet: Sheet = Sheet(width=5)


def pack(settings: Pack) -> None:
    """Print what the packing was given."""
    _said(settings)


class Circle(BaseModel):
    """A circle of a radius."""

    kind: Literal["circle"] = "circle"
    radius: float = 1.0


class Square(BaseModel):
    """A square of a side."""

    kind: Literal["square"] = "square"
    side: float = 1.0


class Solid(BaseModel):
    """A fill of one colour."""

    colour: str = "black"


class Striped(BaseModel):
    """A fill of stripes of a colour and a width."""

    colour: str = "black"
    width: int = 2


class Draw(BaseModel):
    """Draw a shape, filled, with a limit to how many."""

    shape: Annotated[Circle | Square, Field(discriminator="kind")] = Circle()
    limit: Annotated[
        int | str | None, Field(description="How many, or a word such as all.")
    ] = None
    fill: Solid | Striped = Solid()
    step: Annotated[int | float, Field(description="The room between shapes.")] = 1
    on: Annotated[date | None, Field(description="The day written under it.")] = None
    layer: Annotated[
        int | None, Field(description="The layer it is drawn on; none for its own.")
    ]


def draw(settings: Draw) -> None:
    """Print what the drawing was given."""
    _said(settings)


class Server(BaseModel):
    """Where a server listens."""

    host: str = "127.0.0.1"
    port: Annotated[int, Field(ge=1, le=65535)] = 8000


class Retry(BaseModel):
    """How often to try again, and how long to wait between tries."""

    times: int = 1
    wait: float = 1.0


class Proxy(BaseModel):
    """A server the connection goes through."""

    host: str
    port: int = 3128


class Login(BaseModel):
    """Who connects: a user, and a password read where the job runs."""

    user: Annotated[str, Field(description="The user's name.")]
    password: Annotated[SecretStr | None, Hint(envvar="FORMTOOL_PASSWORD")] = None


class Connect(BaseModel):
    """Connect to a server, through a proxy where one is given."""

    server: Server = Server()
    retry: Retry = Retry(times=3)
    proxy: Proxy | None = None
    login: Login
    mirror: Annotated[
        Server | None, Field(description="Tried where the server does not answer.")
    ] = Server()
    reconnect: Annotated[
        Retry | None, Field(description="How to connect again once a connection drops.")
    ] = Retry(times=5)


def connect(settings: Connect) -> None:
    """Print what the connection was given; a secret prints as stars."""
    _said(settings)


class Send(BaseModel):
    """Send a file with a token, and headers of any JSON."""

    file: Annotated[Path, Field(description="The file sent.")]
    token: Annotated[
        SecretStr,
        Hint(envvar="FORMTOOL_TOKEN"),
        Field(description="The token it is sent with."),
    ]
    key: Annotated[SecretStr | None, Field(description="A key, where one is kept.")] = (
        None
    )
    headers: Annotated[Any, Field(description="Headers, as any JSON.")] = {}


def send(settings: Send) -> None:
    """Print what the sending was given; a secret prints as stars."""
    _said(settings)


class Store(BaseModel):
    """A store, opened with a key read where the job runs."""

    host: str = "127.0.0.1"
    key: Annotated[SecretStr, Hint(envvar="FORMTOOL_KEY")]


class Fetch(BaseModel):
    """Fetch what a store holds."""

    store: Store


def fetch(settings: Fetch) -> None:
    """Print what the fetching was given; a secret prints as stars."""
    _said(settings)


class Order(BaseModel):
    """Put words in order by a rule, the first one kept first."""

    words: list[str] = []
    first: Annotated[
        str,
        Field(
            validation_alias=AliasPath("words", 0),
            description="The first of the words.",
        ),
    ] = ""
    rule: Callable[[str], str] = str.lower


def order(settings: Order) -> None:
    """Print the words in order, the first one first."""
    rest = sorted(settings.words[1:], key=settings.rule)
    print(" ".join([settings.first, *rest]).strip(), flush=True)  # noqa: T201


class Tune(BaseModel):
    """Tune a rate and a number of steps, read from a settings file."""

    rate: Annotated[float, Field(gt=0)] = 0.01
    steps: Annotated[int, Field(ge=1)] = 100


def tune(settings: Tune) -> None:
    """Print what the tuning was given."""
    _said(settings)


class Total(RootModel[list[int]]):
    """Add up the numbers given."""


class Summed(BaseModel):
    """What the numbers add up to."""

    sum: int


def total(settings: Total) -> Summed:
    """Add up the numbers given, and print the sum."""
    found = sum(settings.root)
    print(f"sum: {found}", flush=True)  # noqa: T201 - its log
    return Summed(sum=found)


app = App("formtool", help="Train a model on images.", version="0.1")
app.add(Train, train)
app.add(ClearOut, clear_out, name="clear out", destructive=True)
app.add(Report, report)
app.add(Fill, fill)
app.add(Export, export)
app.add(Pack, pack)
app.add(Draw, draw)
app.add(Connect, connect)
app.add(Send, send)
app.add(Fetch, fetch)
app.add(Order, order)
app.add(Tune, tune, file_only=True)
app.add(Total, total)
