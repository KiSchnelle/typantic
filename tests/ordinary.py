"""Ordinary settings models, the kind programs declare, with what users give them.

Each model uses everyday constructs only. ``SAMPLES`` holds, for each model,
what a user gives and what the built model then holds. Every function of the
models records its call in ``CALLS``.
"""

import datetime as dt
import enum
import os
import warnings
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    Json,
    PlainValidator,
    SecretStr,
    field_validator,
    model_validator,
)

CALLS: list[str] = []


def record(kind: str) -> None:
    """Record a call of a function of the corpus."""
    CALLS.append(kind)


def expanded(path: Path | None) -> Path | None:
    """Expand the user directory of a path."""
    record("expand the user directory")
    return None if path is None else path.expanduser()


def existing(path: Path) -> Path:
    """Refuse a path that does not exist."""
    record("check that a path exists")
    if not path.exists():
        msg = f"{path} does not exist"
        raise ValueError(msg)
    return path


def cpu_count() -> int:
    """Count the CPUs."""
    record("count the CPUs")
    return os.cpu_count() or 1


def dated_folder() -> Path:
    """Name an output folder by today's date."""
    record("name a folder by the date")
    return Path(f"output-{dt.datetime.now(tz=dt.UTC):%Y-%m-%d}")


def parsed_size(value: object) -> int:
    """Read a size such as ``4k`` as a number of bytes."""
    record("read a size")
    text = str(value).strip().lower()
    if text.endswith("k"):
        return int(text[:-1]) * 1024
    return int(text)


class Level(enum.Enum):
    """How much a program reports."""

    DEBUG = "debug"
    INFO = "info"
    WARNING = "warning"


class Mode(enum.StrEnum):
    """How carefully a worker runs."""

    FAST = "fast"
    SAFE = "safe"


class Priority(enum.IntEnum):
    """How soon a job runs."""

    LOW = 1
    NORMAL = 2
    HIGH = 3


class Preset(enum.Enum):
    """Sizes of a job, each with a key a user types."""

    SMALL = "small"
    MEDIUM = "medium"
    LARGE = "large"


def preset_named(value: object) -> object:
    """Read the key of a preset as the preset."""
    record("read a preset's key")
    return Preset(value) if isinstance(value, str) else value


PresetChoice = Annotated[
    Literal[Preset.SMALL, Preset.LARGE],
    BeforeValidator(preset_named),
]

type PresetMembers = Literal[Preset.SMALL, Preset.LARGE]
SharedPreset = Annotated[PresetMembers, BeforeValidator(preset_named)]


class Server(BaseModel):
    """A server with a host and a port."""

    host: str = "localhost"
    port: int = Field(8080, ge=1, le=65535)
    debug: bool = False
    workers: int = Field(default_factory=cpu_count, ge=1)


class Export(BaseModel):
    """An export with a file format and a compression level."""

    output: Path = Field(default_factory=dated_folder)
    file_format: Literal["csv", "json", "table"] = "csv"
    compression: int = Field(6, ge=0, le=9)
    overwrite: bool = False


class Sources(BaseModel):
    """Where a program reads its input."""

    root: Annotated[Path, AfterValidator(existing)] = Path()
    cache: Annotated[Path | None, AfterValidator(expanded)] = None
    includes: list[Path] = []
    patterns: list[str] = ["*.txt"]


class Sampling(BaseModel):
    """How a program samples its input."""

    ratio: float = Field(0.5, ge=0.0, le=1.0)
    window: tuple[float, float] = (0.0, 1.0)
    threshold: float | tuple[float, float] = 0.5
    steps: int | None = None

    @field_validator("ratio")
    @classmethod
    def warn_when_high(cls, value: float) -> float:
        """Warn about a ratio close to one."""
        record("warn about a high ratio")
        if value > 0.9:
            warnings.warn("a ratio above 0.9 is slow", stacklevel=2)
        return value


class Span(BaseModel):
    """A range of values, low to high."""

    low: float = 0.0
    high: float = 1.0

    @model_validator(mode="after")
    def ordered(self) -> "Span":
        """Refuse a range whose low end lies above its high end."""
        record("check that the range is ordered")
        if self.low > self.high:
            msg = "low lies above high"
            raise ValueError(msg)
        return self


class Seeded(BaseModel):
    """A random seed chosen when none is given."""

    seed: int | None = Field(None, validate_default=True)

    @field_validator("seed")
    @classmethod
    def chosen(cls, value: int | None) -> int:
        """Choose a seed where none is given."""
        record("choose a seed")
        return 42 if value is None else value


class Retry(BaseModel):
    """How often a call is tried again."""

    attempts: int = Field(3, ge=0)
    delay: float = Field(1.0, ge=0.0)


class Client(BaseModel):
    """A client with a retry policy and optional limits."""

    retry: Retry = Retry()
    limits: Span | None = None
    timeout: float = 30.0


class Logging(BaseModel):
    """Fields every command that logs has."""

    log_level: Level = Level.INFO
    log_file: Path | None = None


class Worker(Logging):
    """A worker with a mode, a priority and a preset."""

    mode: Mode = Mode.SAFE
    priority: Priority = Priority.NORMAL
    preset: PresetChoice = Preset.SMALL
    first_preset: SharedPreset = Preset.SMALL
    second_preset: SharedPreset = Preset.LARGE
    fallback: Level | None = None
    size: Literal["small", "large"] | None = None


class Credentials(BaseModel):
    """A login with a user name and a token."""

    model_config = ConfigDict(populate_by_name=True)

    user_name: str = Field("admin", alias="userName")
    token: SecretStr = SecretStr("change-me")
    endpoint: str = Field("https://example.org", validation_alias="url")


class Tuning(BaseModel):
    """Weights, options given as JSON text, and a size given in units."""

    weights: dict[str, float] = {}
    options: Json[dict[str, int]] = '{"depth": 2}'
    size: Annotated[int, PlainValidator(parsed_size)] = 1024


MODELS: tuple[type[BaseModel], ...] = (
    Server,
    Export,
    Sources,
    Sampling,
    Span,
    Seeded,
    Retry,
    Client,
    Worker,
    Credentials,
    Tuning,
)

SAMPLES: dict[type[BaseModel], tuple[dict[str, Any], dict[str, Any]]] = {
    Server: (
        {"host": "example.org", "port": "9000", "debug": "true", "workers": "2"},
        {"host": "example.org", "port": 9000, "debug": True, "workers": 2},
    ),
    Export: (
        {"output": "reports", "file_format": "json", "compression": 9},
        {"output": Path("reports"), "file_format": "json", "compression": 9},
    ),
    Sources: (
        {"root": ".", "cache": "~/cache", "includes": ["a", "b"], "patterns": ["*"]},
        {
            "root": Path(),
            "cache": Path("~/cache").expanduser(),
            "includes": [Path("a"), Path("b")],
            "patterns": ["*"],
        },
    ),
    Sampling: (
        {"ratio": 0.25, "window": [0.1, 0.9], "threshold": [0.2, 0.4], "steps": 10},
        {"ratio": 0.25, "window": (0.1, 0.9), "threshold": (0.2, 0.4), "steps": 10},
    ),
    Span: ({"low": 1, "high": 2}, {"low": 1.0, "high": 2.0}),
    Seeded: ({}, {"seed": 42}),
    Retry: ({"attempts": 5}, {"attempts": 5, "delay": 1.0}),
    Client: (
        {"retry": {"attempts": 1}, "limits": {"low": 0, "high": 5}},
        {
            "retry": Retry(attempts=1),
            "limits": Span(low=0, high=5),
            "timeout": 30.0,
        },
    ),
    Worker: (
        {
            "log_level": "debug",
            "mode": "fast",
            "priority": 3,
            "preset": "large",
            "first_preset": "large",
            "second_preset": "small",
            "fallback": "warning",
            "size": "small",
        },
        {
            "log_level": Level.DEBUG,
            "mode": Mode.FAST,
            "priority": Priority.HIGH,
            "preset": Preset.LARGE,
            "first_preset": Preset.LARGE,
            "second_preset": Preset.SMALL,
            "fallback": Level.WARNING,
            "size": "small",
        },
    ),
    Credentials: (
        {"userName": "guest", "token": "secret", "url": "https://example.com"},
        {"user_name": "guest", "endpoint": "https://example.com"},
    ),
    Tuning: (
        {"weights": {"a": 1}, "options": '{"depth": 3}', "size": "4k"},
        {"weights": {"a": 1.0}, "options": {"depth": 3}, "size": 4096},
    ),
}
