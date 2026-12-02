"""What the server answers, as typed documents: every answer the page reads.

Each answer is a ``TypedDict`` that the server's functions return, so that a type
checker checks it where it is made. An answer that holds a store's model holds
the model and is written out by its ``TypeAdapter``, as pydantic writes the model
as JSON. ``scripts/gen_types.py`` writes these types into the page's
``web/src/types.ts``. Nothing here changes what is sent.
"""

from typing import Final, Literal, NotRequired, TypedDict

from pydantic import JsonValue, TypeAdapter

from .overwrite import Replaced
from .states import State
from .store import Project, Record
from .tools import Notice, Passed, Problem, Problems, Row

__all__ = [
    "JOB_PAGE",
    "PROJECT_LIST",
    "SAVED",
    "AiProgram",
    "AiProgramList",
    "AiProgramRemoved",
    "Brand",
    "DeletedJob",
    "Entry",
    "JobDeleted",
    "JobList",
    "JobPage",
    "Launched",
    "Listing",
    "LogPiece",
    "MachineListing",
    "Notice",
    "PageData",
    "Passed",
    "Place",
    "Problem",
    "Problems",
    "ProjectDeleted",
    "ProjectList",
    "Refused",
    "Replaced",
    "Row",
    "Saved",
    "State",
    "Stopped",
    "Summary",
    "ToolList",
    "Tooled",
]


class Summary(TypedDict):
    """A job as lists, answers and events show it.

    ``by`` is who launched its current run, as its record holds it: None for the
    person at the page, else a caller's name.
    """

    id: str
    run: int
    name: str | None
    project: str
    app: str
    words: list[str]
    marks: list[str]
    location: JsonValue
    kind: str
    scheduler_id: str | None
    state: State
    message: str
    launched: str
    by: str | None
    ended: str | None
    log_size: int
    stop_asked: bool


class JobList(TypedDict):
    """``GET /api/jobs``: every job's summary, newest first."""

    jobs: list[Summary]


class Place(TypedDict):
    """A place of a job's files: its name and its path."""

    place: str
    path: str


class JobPage(TypedDict):
    """``GET /api/jobs/{id}``: a job whole."""

    job: Summary
    record: Record
    settings: JsonValue
    status: list[str]
    result: JsonValue
    places: list[Place]


LogPiece = TypedDict(
    "LogPiece", {"run": int, "from": int, "offset": int, "size": int, "text": str}
)
"""``GET /api/jobs/{id}/log``: a piece of a job's log and where it lies."""


class Launched(TypedDict):
    """A launch or a restart: the job, whether the key had made it, the notices."""

    job: Summary
    existing: bool
    notices: list[Notice]


class Stopped(TypedDict):
    """``POST /api/jobs/{id}/stop``: the job, and whether its location took it."""

    job: Summary
    sent: bool


class DeletedJob(TypedDict):
    """``DELETE /api/jobs/{id}``: what stays, and why the job may still run."""

    id: str
    left: list[str]
    note: str | None


class JobDeleted(TypedDict):
    """The data of the stream's ``deleted`` event: the deleted job's id."""

    id: str


class Entry(TypedDict):
    """An entry of a listing: its name, kind, size and time of change."""

    name: str
    kind: Literal["folder", "file", "other"]
    size: int | None
    modified: str | None


class Listing(TypedDict):
    """``GET /api/files``: what a place holds at a path.

    ``folder`` tells a folder's entries from what is there alone, the one entry
    under its own name.
    """

    place: str
    path: str
    folder: bool
    entries: list[Entry]
    total: int
    cut: bool


class MachineListing(TypedDict):
    """``GET /api/browse`` and ``POST /api/folders``: one folder of the machine.

    ``path`` is the folder's, ``parent`` its parent's, None for ``/``; ``file``
    is the name of the file whose path was asked for, None where a folder's
    was. ``entries`` are what the folder holds, folders first, ``total`` how
    many of them were read, and ``cut`` whether it holds more than were
    answered.
    """

    path: str
    parent: str | None
    file: str | None
    entries: list[Entry]
    total: int
    cut: bool


class Tooled(TypedDict):
    """An installed tool: its entry, its program, its version, its commands."""

    name: str
    distribution: str
    program: str | None
    version: str | None
    error: str | None
    commands: list[Row]


class ToolList(TypedDict):
    """``GET /api/tools``: every tool installed."""

    tools: list[Tooled]


class ProjectList(TypedDict):
    """``GET /api/projects``: the projects, the refused files, the location kinds."""

    projects: dict[str, Project]
    refused: dict[str, str]
    kinds: dict[str, dict[str, JsonValue]]


class Saved(TypedDict):
    """``PUT /api/projects/{name}``: the project as written."""

    name: str
    project: Project


class ProjectDeleted(TypedDict):
    """``DELETE /api/projects/{name}``: the deleted project's name."""

    deleted: str


class AiProgram(TypedDict):
    """An AI program: its name, its two limits, the day it was added (UTC), its key.

    ``GET /api/ai`` lists them; ``PUT /api/ai/{name}`` answers the one written.
    ``key`` is the key of its address at this start.
    """

    name: str
    per_minute: int
    at_once: int
    added: str
    key: str


class AiProgramList(TypedDict):
    """``GET /api/ai``: every AI program, in the order of their names."""

    programs: list[AiProgram]


class AiProgramRemoved(TypedDict):
    """``DELETE /api/ai/{name}``: the removed program's name, and what was said.

    ``said`` is the sentence ``ai remove`` prints, with how many of its jobs
    have not ended.
    """

    removed: str
    said: str


class Refused(TypedDict):
    """A refusal: why, and the problems where there are any.

    ``replaced`` lists what a launch or a run again would replace, where that
    is why.
    """

    error: str
    problems: NotRequired[list[Problem]]
    replaced: NotRequired[list[Replaced]]


class Brand(TypedDict):
    """A brand: the name the page shows, and its accent (``#rrggbb``) or none."""

    name: str
    accent: str | None


class PageData(TypedDict):
    """What the page is told: the package, its version, the machine, the brand.

    ``group`` is the entry-point group a tool registers in. ``brand`` is None
    where no brand is used. ``mark`` is the brand's mark, else the plain one, as
    a ``data:`` address, shown as an image and the tab's icon. ``port`` is the
    server's own port. ``ai_able`` is what an AI program does and what it may
    not, the two sentences ``ai add`` prints.
    """

    name: str
    version: str
    group: str
    machine: str
    brand: Brand | None
    mark: str
    port: int
    ai_able: list[str]


JOB_PAGE: Final = TypeAdapter(JobPage)
"""Writes a job's page out, its record as pydantic writes it."""

PROJECT_LIST: Final = TypeAdapter(ProjectList)
"""Writes the projects out, each as pydantic writes it."""

SAVED: Final = TypeAdapter(Saved)
"""Writes a saved project out, as pydantic writes it."""
