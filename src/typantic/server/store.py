"""The store: one folder that holds the server's projects and jobs as files.

``projects/`` holds one project per file, ``<name>.json``, and ``jobs/`` one
folder per job, whose record is ``job.json``. There is no database: every fact
is in these files. Every file is written whole, beside it first and then renamed
into place, readable by its owner only, so that a link at its name is replaced
and never written through; the files the store's locks are taken on are opened
without following a link at their name (``opened_without_link``), and so is a
job's file read for its page, its log, its status and its documents
(``read_unfollowed``).
"""

import contextlib
import errno
import json
import math
import os
import re
import secrets
import shutil
import stat
from collections.abc import Callable, Iterator, Sequence
from datetime import datetime
from pathlib import Path
from typing import (
    TYPE_CHECKING,
    Annotated,
    BinaryIO,
    Final,
    Literal,
    NamedTuple,
    NoReturn,
)

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    TypeAdapter,
    ValidationError,
)
from pydantic_core import PydanticCustomError

from ..entry import write_whole
from . import CALLER, private
from .overwrite import normalised
from .tools import Problem, Refusal, Tool

if TYPE_CHECKING:  # pragma: no cover - read by type checkers, never run
    from ..description import Setting

NAME: Final = r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$"
"""A project's or a location's name: they are file names and route parts."""

ONE_WORD: Final = r"^[^\s#\x00-\x1f\x7f-\x9f\u2028\u2029]+$"
"""A value a batch directive takes as one word."""

ONE_LINE: Final = r"^[^\x00-\x08\x0a-\x1f\x7f-\x9f\u2028\u2029]*$"
"""A batch directive's line, and a line of shell run before the tool.

One line, without a line break and without a control character but the TAB,
which is white space in it.
"""

SETUP_TITLE: Final = "Before the tool"
"""How the page names a location's ``setup``."""

SETUP_HELP: Final = (
    "Lines of shell the job runs before the tool starts, one per line, such as "
    "module load cuda."
)
"""What the page says of a location's ``setup``."""

_Line = Annotated[str, Field(pattern=ONE_LINE, min_length=1)]
"""A line of shell of a location's ``setup``: one line, not empty."""

DEFAULT: Final = "default"
"""The project every start writes where it is missing; it cannot be deleted."""

NAMED: Final = (
    "a project's name is 1 to 64 letters, digits, '_' or '-', starting with a "
    "letter or digit"
)
"""Why a project's name is refused."""

REFUSED: Final = "the project is refused"
"""The error of a project whose save is refused for its problems."""

RUN_FILES: Final = ("job.log", "job.status", "job.result.json", "job.stop")
"""The files a run leaves in its job's folder, which the next run starts without."""


class Local(BaseModel):
    """This machine."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["local"]
    setup: list[_Line] = Field(
        default_factory=list, title=SETUP_TITLE, description=SETUP_HELP
    )


class Ssh(BaseModel):
    """Another machine, reached over ssh."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["ssh"]
    host: Annotated[
        str,
        Field(
            pattern=r"^[A-Za-z0-9_][A-Za-z0-9_.@-]*$",
            description="The host as ssh takes it; its user, port and key come "
            "from ~/.ssh/config.",
        ),
    ]
    setup: list[_Line] = Field(
        default_factory=list, title=SETUP_TITLE, description=SETUP_HELP
    )


class Container(BaseModel):
    """A container on this machine."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["container"]
    engine: Literal["docker", "podman", "apptainer"]
    image: Annotated[
        str,
        Field(
            pattern=r"^[^-\s\x00][^\s\x00]*$",
            description="An image name for docker and podman; a .sif file or a "
            "URI for apptainer.",
        ),
    ]


class Batch(BaseModel):
    """A batch request, the same for Slurm and PBS; its kind comes first."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["slurm", "pbs"]
    partition: Annotated[
        str | None,
        Field(pattern=ONE_WORD, description="Slurm's partition; PBS's queue."),
    ] = None
    cpus: Annotated[int | None, Field(ge=1, description="CPUs.")] = None
    gpus: Annotated[int | None, Field(ge=0, description="GPUs.")] = None
    mem: Annotated[
        str | None,
        Field(
            pattern=ONE_WORD,
            description="Memory in the scheduler's syntax: Slurm 32G, PBS 32gb.",
        ),
    ] = None
    time_minutes: Annotated[
        int | None, Field(ge=1, description="The time limit in minutes.")
    ] = None
    extra: list[Annotated[str, Field(pattern=ONE_LINE)]] = Field(
        default_factory=list,
        description="Directive lines as written after #SBATCH or #PBS.",
    )
    setup: list[_Line] = Field(
        default_factory=list, title=SETUP_TITLE, description=SETUP_HELP
    )


class Slurm(Batch):
    """A Slurm cluster, from this machine."""

    kind: Literal["slurm"]


class Pbs(Batch):
    """A PBS cluster, from this machine."""

    kind: Literal["pbs"]


type Location = Annotated[
    Local | Ssh | Container | Slurm | Pbs, Field(discriminator="kind")
]
"""A run location's settings, told apart by their ``kind``."""

KINDS: Final[dict[str, type[BaseModel]]] = {
    "local": Local,
    "ssh": Ssh,
    "container": Container,
    "slurm": Slurm,
    "pbs": Pbs,
}
"""Each kind of run location's settings model, by its kind."""

_LOCATION: Final = TypeAdapter[Location](Location)


def located(location: dict[str, JsonValue]) -> Location:
    """The settings a record's location holds, its ``name`` left out.

    Raises:
        ValidationError: They are no run location's settings.
    """
    settings = {key: value for key, value in location.items() if key != "name"}
    return _LOCATION.validate_python(settings)


def _located(location: dict[str, JsonValue]) -> dict[str, JsonValue]:
    located(location)
    return location


def _absolute(root: str) -> str:
    """A root, normalised; neither resolved nor with ``~`` expanded."""
    if "\x00" in root or not Path(root).is_absolute():
        kind = "relative_root"
        raise PydanticCustomError(kind, "a root is an absolute path")
    return normalised(root)


def _unique(roots: list[str]) -> list[str]:
    """Normalised roots without duplicates, preserving order."""
    return list(dict.fromkeys(roots))


class Project(BaseModel):
    """A project: where its jobs read, where they run, and its forms' defaults.

    Its first location is offered first. Its ``defaults`` are keyed by the command
    (the tool's name and the command's words, joined by single spaces), then by the
    input key of a setting at the top. With ``ai_destructive``, AI programs may
    run commands marked destructive and replace what exists when they launch or
    run a job again in it.
    """

    model_config = ConfigDict(extra="forbid")

    format: Literal[1] = 1
    roots: Annotated[
        list[Annotated[str, AfterValidator(_absolute)]], AfterValidator(_unique)
    ] = []
    locations: Annotated[
        dict[Annotated[str, Field(pattern=NAME)], Location], Field(min_length=1)
    ]
    defaults: dict[str, dict[str, JsonValue]] = {}
    ai_destructive: bool = False


class State(BaseModel):
    """A job's final state; ``at`` is when it was concluded, in UTC."""

    model_config = ConfigDict(extra="forbid")

    name: Literal["done", "stopped", "failed"]
    message: str
    at: str


class Record(BaseModel):
    """A job's record, its ``job.json``; what changes is the current run's.

    ``by`` is who launched the current run: None for the person at the page,
    else a caller's name; a record without it is the person's. Its ``location``
    is the run location's ``name`` and its settings as used, and ``outputs``
    each ``Output()`` setting's absolute path, by its dotted key. Its times are
    in UTC.
    """

    model_config = ConfigDict(extra="forbid")

    format: Literal[1]
    id: str
    run: Annotated[int, Field(ge=1)]
    key: str
    by: Annotated[str, Field(pattern=CALLER)] | None = None
    name: str | None
    project: str
    app: str
    words: list[str]
    version: str | None
    marks: list[str]
    location: Annotated[dict[str, JsonValue], AfterValidator(_located)]
    outputs: dict[str, str]
    launched: str
    scheduler_id: str | None
    state: State | None

    @property
    def kind(self) -> str:
        """The kind of its run location."""
        return str(self.location["kind"])


class Projects(NamedTuple):
    """The project files: those that validate, and why each other is not served."""

    served: dict[str, Project]
    refused: dict[str, str]


class Found(NamedTuple):
    """The folders under ``jobs/``, as a start reads them.

    ``jobs`` holds each job's record by its id, in the order of the ids;
    ``not_jobs`` the folders that hold no record of their own, and ``copies`` those
    whose record holds the key of an earlier folder's job, from the same ``by``.
    """

    jobs: dict[str, Record]
    not_jobs: list[str]
    copies: list[str]


def _led(entry: Path) -> Path:
    """An entry of a store; where it is a link, the real path it leads to."""
    return Path(os.path.realpath(entry)) if entry.is_symlink() else entry


class Store:
    """A store's folders, and its projects and jobs as files."""

    def __init__(self, root: Path) -> None:
        """Take the store's folder, absolute and normalised.

        Where ``jobs`` is a link, the folder it leads to is taken in its
        place, so that a job's folder is named where it lies.
        """
        self.root = root
        self.projects = root / "projects"
        self.jobs = _led(root / "jobs")
        self.default = self._file(DEFAULT)

    def write_default(self) -> None:
        """Write the default project where it is missing: the home folder, run here.

        Raises:
            OSError: The file cannot be written.
        """
        if _regular(self.default):
            return
        project = Project.model_validate(
            {"roots": [str(Path.home())], "locations": {"here": {"kind": "local"}}}
        )
        write_whole(_text(project.model_dump(mode="json")), self.default)

    def read_projects(self) -> Projects:
        """Every project file, read and checked against the model now.

        The projects come in the order of their names, as the page orders them,
        not of their files' names, in which ``lab-2.json`` comes before
        ``lab.json``.
        """
        found = Projects({}, {})
        files = sorted(
            self.projects.glob("*.json"),
            key=lambda file: file.name.removesuffix(".json"),
        )
        for file in files:
            name = file.name.removesuffix(".json")
            project = _project(name, file)
            if isinstance(project, Project):
                found.served[name] = project
            else:
                found.refused[name] = project
        return found

    def save_project(
        self,
        name: str,
        document: JsonValue,
        tools: Callable[[], Sequence[Tool]],
    ) -> Project:
        """Write a project under a name, once it validates; the project as written.

        Its ``defaults`` are checked against the tools' described commands, which are
        read only where it has any.

        Raises:
            Refusal: Why the save is refused.
        """
        _refuse_name(name)
        try:
            project = Project.model_validate(document)
        except ValidationError as error:
            raise Refusal(422, REFUSED, problems=problems(error)) from None
        misfits = list(_misfits(project.defaults, tools())) if project.defaults else []
        if misfits:
            raise Refusal(422, REFUSED, problems=misfits)
        written: dict[str, JsonValue] = project.model_dump(mode="json")
        try:
            write_whole(_text(written), self._file(name))
        except OSError as error:
            msg = f"project {name} cannot be written: {error.strerror}"
            raise Refusal(500, msg) from None
        return project

    def delete_project(self, name: str, jobs: int, *, launching: int = 0) -> None:
        """Remove a project's file unless it has jobs or launches under way.

        Raises:
            Refusal: Why the delete is refused.
        """
        _refuse_name(name)
        if name == DEFAULT:
            raise Refusal(409, "the default project is kept; change it instead")
        file = self._file(name)
        if not file.exists(follow_symlinks=False):
            raise Refusal(404, f"no project is named {name!r}")
        if jobs:
            counted = "1 job" if jobs == 1 else f"{jobs} jobs"
            raise Refusal(409, f"project {name} has {counted}; delete them first")
        if launching:
            raise Refusal(
                409,
                f"project {name} has a launch under way; try again once it ends",
            )
        try:
            file.unlink()
        except OSError as error:
            msg = f"project {name} cannot be deleted: {error.strerror}"
            raise Refusal(500, msg) from None

    def served(self, name: str) -> Project:
        """The project of a name, read now.

        Raises:
            Refusal: No project is named so (404), or it does not validate (409).
        """
        file = self._file(name)
        if re.fullmatch(NAME, name) is None or not file.exists(follow_symlinks=False):
            raise Refusal(404, f"no project is named {name!r}")
        project = _project(name, file)
        if isinstance(project, str):
            raise Refusal(409, f"project {name} cannot be read: {project}")
        return project

    def read_jobs(self) -> Found:
        """Every folder under ``jobs/``: the jobs, and the folders that are not.

        A folder is a job where its ``job.json`` validates as the record of a
        job of the folder's name, whose key no earlier folder's record holds
        from the same ``by``: a job's folder copied by hand would otherwise
        stand for the original. A key belongs to who gave it, so two callers'
        jobs may hold the same text. A link under ``jobs/`` is never followed.
        """
        found = Found({}, [], [])
        keys: set[tuple[str | None, str]] = set()
        with os.scandir(self.jobs) as scan:
            folders = sorted(
                Path(entry.path)
                for entry in scan
                if entry.is_dir(follow_symlinks=False)
            )
        for folder in folders:
            record = _record(folder / "job.json")
            if record is None or record.id != folder.name:
                found.not_jobs.append(folder.name)
            elif (record.by, record.key) in keys:
                found.copies.append(folder.name)
            else:
                keys.add((record.by, record.key))
                found.jobs[folder.name] = record
        return found

    def make_job(self, now: datetime) -> Path:
        """Make a new job's folder, made exclusively; its name is the job's id.

        Raises:
            OSError: The folder cannot be made.
        """
        stamp = now.strftime("%Y%m%d-%H%M%S")
        while True:
            folder = self.jobs / f"{stamp}-{secrets.token_hex(2)}"
            try:
                folder.mkdir(mode=0o700)
            except FileExistsError:
                continue
            return folder

    def write_job(
        self,
        record: Record,
        settings: JsonValue,
        script: str,
    ) -> None:
        """Write a new job's files into its folder, ``job.json`` last.

        A folder with a ``job.json`` has the others: where one cannot be written, the
        folder is removed.

        Raises:
            OSError: A file cannot be written.
        """
        try:
            self.write_run(record)
            self.write_inputs(record, settings, script)
            self.write_record(record)
        except OSError:
            remove_tree(self.jobs / record.id)
            raise

    def write_run(self, record: Record) -> None:
        """Write ``job.run``, the number of the job's current run.

        Raises:
            OSError: It cannot be written.
        """
        write_whole(f"{record.run}\n", self.jobs / record.id / "job.run")

    def write_inputs(self, record: Record, settings: JsonValue, script: str) -> None:
        """Write a run's settings and script, once what an earlier run left is gone.

        Raises:
            OSError: A file cannot be removed or written.
        """
        folder = self.jobs / record.id
        for name in RUN_FILES:
            (folder / name).unlink(missing_ok=True)
        write_whole(
            f"{json.dumps(settings, indent=2, allow_nan=False)}\n",
            folder / "job.settings.json",
        )
        write_whole(script, folder / "job.sh")

    def write_record(self, record: Record) -> None:
        """Write a job's record into its folder.

        Raises:
            OSError: It cannot be written.
        """
        written = record.model_dump(mode="json")
        write_whole(_text(written), self.jobs / record.id / "job.json")

    def remove_job(self, job_id: str) -> list[str]:
        """Remove a job's folder, ``job.json`` first, as far as it goes; what stays."""
        folder = self.jobs / job_id
        if not folder.exists(follow_symlinks=False):
            return []
        with contextlib.suppress(OSError):
            (folder / "job.json").unlink()
        return remove_tree(folder)

    def write_stop(self, job_id: str, at: str) -> bool:
        """Write ``job.stop``, the time a stop was asked, where it is missing.

        Returns:
            Whether ``job.stop`` was already there as a regular file.

        Raises:
            OSError: It cannot be written.
        """
        file = self.jobs / job_id / "job.stop"
        if _regular(file):
            return True
        write_whole(f"{at}\n", file)
        return False

    def _file(self, name: str) -> Path:
        return self.projects / f"{name}.json"


def opened_without_link(file: Path) -> int:
    """A store's file opened to read and write, made with mode 0600 where missing.

    A link at its name is never followed: it is removed and the file made in
    its place, so that what it points to stays as it is. ``server.json`` and
    ``ai.lock``, the files the store's locks are taken on, are opened so.

    Raises:
        OSError: The file cannot be opened or made, or the link removed.
    """
    while True:
        try:
            return os.open(file, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        except OSError as error:
            if error.errno != errno.ELOOP:
                raise
        file.unlink(missing_ok=True)


def remove_tree(folder: Path) -> list[str]:
    """Remove a folder as far as it goes; each path that stays, with why."""
    left: list[str] = []

    def keep_going(_function: object, path: str, error: BaseException) -> None:
        left.append(f"{path} ({getattr(error, 'strerror', None) or error})")

    shutil.rmtree(folder, onexc=keep_going)
    return left


def joined(error: ValidationError) -> str:
    """Tell pydantic's errors, each ``<location>: <message>``, joined by ``; ``.

    The location's steps are joined by ``.``; where it is empty, the message
    stands alone.
    """
    told = []
    for found in error.errors():
        where = ".".join(str(part) for part in found["loc"])
        told.append(f"{where}: {found['msg']}" if where else found["msg"])
    return "; ".join(told)


def problems(error: ValidationError) -> list[Problem]:
    """Tell pydantic's errors as problems: each its path, kind and message."""
    return [
        {"path": list(found["loc"]), "kind": found["type"], "message": found["msg"]}
        for found in error.errors()
    ]


def _refuse_name(name: str) -> None:
    """Refuse a name that is not a project's (400)."""
    if re.fullmatch(NAME, name) is None:
        raise Refusal(400, NAMED)


def _regular(file: Path) -> bool:
    """Whether ``file`` is there as a regular file, a link not followed."""
    try:
        return stat.S_ISREG(file.lstat().st_mode)
    except OSError:
        return False


def _project(name: str, file: Path) -> Project | str:
    """The project a file holds; else why it is not served."""
    if re.fullmatch(NAME, name) is None:
        return NAMED
    try:
        document = read_json(file, own=True)
    except OSError as error:
        return error.strerror or type(error).__name__
    except (ValueError, RecursionError):
        return "no JSON document"
    try:
        return Project.model_validate(document)
    except ValidationError as error:
        return joined(error)


def read_document(file: Path) -> JsonValue:
    """The JSON document a file holds, read strictly; None where it holds none.

    The file is opened as ``read_unfollowed`` opens it: a link at its name
    holds none.
    """
    try:
        return read_json(file)
    except (OSError, ValueError, RecursionError):
        return None


def _check_regular(descriptor: int) -> None:
    """Refuse an open descriptor that does not refer to a regular file."""
    mode = os.fstat(descriptor).st_mode
    if stat.S_ISDIR(mode):
        raise IsADirectoryError(errno.EISDIR, os.strerror(errno.EISDIR))
    if not stat.S_ISREG(mode):
        raise OSError(errno.ELOOP, os.strerror(errno.ELOOP))


def read_unfollowed(file: Path) -> BinaryIO:
    """A regular file opened to be read, without following a link at its name.

    It is opened without waiting for a pipe's writer, and what is not a
    regular file is refused as a link at the name is (a folder as ``EISDIR``).

    Raises:
        OSError: The file is not there, cannot be opened, is a folder, or is
            a link or anything but a regular file.
    """
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
    descriptor = os.open(file, flags)
    try:
        _check_regular(descriptor)
        return os.fdopen(descriptor, "rb")
    except BaseException:
        os.close(descriptor)
        raise


def _record(file: Path) -> Record | None:
    """The record a ``job.json`` holds; None where it holds none.

    One that belongs to another account holds none: the account's own server
    wrote every record it serves.
    """
    try:
        return Record.model_validate(read_json(file, own=True))
    except (OSError, ValueError, RecursionError):
        return None


def _check_own(descriptor: int) -> None:
    """Refuse an open file that belongs to another account, naming its owner."""
    owner = os.fstat(descriptor).st_uid
    if owner != private.uid():
        raise PermissionError(errno.EACCES, f"belongs to {private.owner(owner)}")


def read_json(file: Path, *, own: bool = False) -> JsonValue:
    """The JSON document a regular file holds, read unfollowed and strictly.

    With ``own`` the file must belong to the account, judged on the descriptor
    it is read through: what another account put into the store while a folder
    of it was open stays that account's once the folder is closed.

    Raises:
        OSError: The file cannot be read, or is a link, pipe or folder; with
            ``own``, it belongs to another account (``PermissionError``, whose
            ``strerror`` names the owner).
        ValueError: It holds no UTF-8, no JSON, ``NaN``/infinity or a lone
            surrogate.
        RecursionError: It is nested deeper than the parser goes.
    """
    with read_unfollowed(file) as stream:
        if own:
            _check_own(stream.fileno())
        text = stream.read().decode("utf-8")
    return loads_strict(text)


def loads_strict(text: str) -> JsonValue:
    """Parse JSON strictly: no NaN/infinity, overflowing float or lone surrogate."""
    document: JsonValue = json.loads(
        text, parse_constant=refuse_constant, parse_float=_finite
    )
    _check_texts(document)
    return document


def _finite(text: str) -> float:
    """A JSON number as float, refusing one that overflows to infinity."""
    value = float(text)
    if not math.isfinite(value):
        raise ValueError(text)
    return value


def _check_texts(document: JsonValue) -> None:
    """Refuse any lone surrogate in a JSON document, iteratively."""
    stack: list[JsonValue] = [document]
    while stack:
        node = stack.pop()
        if isinstance(node, str):
            node.encode("utf-8")
        elif isinstance(node, list):
            stack.extend(node)
        elif isinstance(node, dict):
            for key, value in node.items():
                key.encode("utf-8")
                stack.append(value)


def refuse_constant(name: str) -> NoReturn:
    """Refuse ``NaN``, ``Infinity`` and ``-Infinity``, which JSON does not have."""
    raise ValueError(name)


def _text(document: dict[str, JsonValue]) -> str:
    return f"{json.dumps(document, indent=2, allow_nan=False)}\n"


def _misfits(
    defaults: dict[str, dict[str, JsonValue]], tools: Sequence[Tool]
) -> Iterator[Problem]:
    """The problems of a project's defaults, against the described commands.

    Each command must be one a tool describes; each of its keys the first input
    key of one of its settings at the top, which must not be secret.
    """
    commands: dict[str, dict[str, Setting]] = {}
    for tool in tools:
        for row in tool.commands:
            if "description" in row:
                described = row["description"]
                commands[" ".join((tool.name, *row["words"]))] = described["settings"]
    for command, given in defaults.items():
        settings = commands.get(command)
        if settings is None:
            message = f"no tool command is named {command!r}"
            yield _problem(["defaults", command], "unknown_command", message)
            continue
        first = {
            key: setting
            for setting in settings.values()
            for key in setting["keys"][:1]
            if isinstance(key, str)
        }
        for key in given:
            path: list[str | int] = ["defaults", command, key]
            setting = first.get(key)
            if setting is None:
                yield _problem(path, "unknown_key", "no setting is read under this key")
            elif setting["secret"]:
                yield _problem(path, "secret", "a secret has no default here")


def _problem(path: list[str | int], kind: str, message: str) -> Problem:
    return {"path": path, "kind": kind, "message": message}
