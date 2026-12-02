"""The server's two starlette applications: the page's, and the AI programs'.

The page's application serves the page, the cookie, the routes and their
refusals on the port, and MCP at each AI program's address there
(``/mcp/NAME/KEY``, ``_Address``), which its key lets in in place of the
cookie. Handlers are plain functions, which starlette runs in its
thread pool, and a call at an address runs in workers of the addresses' own;
a route that takes a body reads it in the event loop and hands its
JSON document to the handler. Every refusal of a route is
``{"error": "<message>"}`` with its status; one at an address is an MCP error.
Every request that changes something is an operation, which the
server's stop waits for; the application's lifespan runs the watcher's thread.
Every request the cookie lets in is the person's: the routes launch, restart,
rename and stop a job as the person, ``by=None``, list the folders of the
server's machine wherever its account reads them and make a folder there,
outside the store; and they list the AI programs with the keys of their
addresses, change their limits and remove them, which no tool of an AI program
does.

The AI programs' application serves the private file, and nothing else does:
one route, ``POST /call``, which answers a tool's call under the caller's name.
A request is told apart by the server it came to, never by a header or the
client's address: the port has no ``/call``, and the private file no address.
A call takes one path either way (``answered``).
"""

import asyncio
import collections
import contextlib
import json
import math
import re
import secrets
import threading
import traceback
import typing
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from importlib import metadata
from pathlib import Path
from typing import Annotated, Final

import anyio.to_thread
from anyio import CapacityLimiter
from pydantic import BaseModel, ConfigDict, Field, JsonValue, ValidationError
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import MutableHeaders
from starlette.exceptions import HTTPException
from starlette.middleware import Middleware
from starlette.requests import ClientDisconnect, HTTPConnection, Request
from starlette.responses import (
    JSONResponse,
    RedirectResponse,
    Response,
    StreamingResponse,
)
from starlette.routing import Route
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .._names import APPS_GROUP, PACKAGE
from . import CALLER, HIGHEST, ai, mcp_messages
from .ai_calls import Calls, SettingsRefused, text_of
from .ai_tools import GetJob
from .answers import (
    JOB_PAGE,
    PROJECT_LIST,
    SAVED,
    AiProgram,
    AiProgramList,
    AiProgramRemoved,
    Launched,
    PageData,
    ProjectDeleted,
    ProjectList,
    Refused,
    Replaced,
    Saved,
    Stopped,
    Summary,
    Tooled,
    ToolList,
)
from .brand import Branding
from .closed import Place, Rule
from .files import LOADED, SHOWN, Shut, browse, file, files, lies_inside, make_folder
from .jobs import Answer, Event, Jobs, Launch, Rename, Restart
from .mcp_line import AT_ONCE
from .page import PAGE, asset, index, shown
from .private import Call, digest
from .states import FINAL
from .store import KINDS, Store, joined, refuse_constant
from .tools import Problem, Refusal, Tool, Tools
from .tools import checked as settings_checked

LIMIT: Final = 1024 * 1024
"""The most bytes a request body holds."""

VERSION: Final = metadata.version(PACKAGE)
"""The package's version, read once, as the server's process loads this module:
the page, the private file's check and an address name it for as long as the
process runs, also after an upgrade in place and a private file made again."""

EXPIRED: Final = (
    "this address is no longer valid: the server printed a new one when it started"
)
"""Why a request without this start's cookie is refused."""

PING: Final = 15.0
"""The seconds without an event after which the stream of changes sends a ping."""

PINGED: Final = "event: ping\ndata: {}\n\n"
"""The stream's ping: an event, which a browser's ``EventSource`` hands to its
page, so that the page tells a quiet stream from one that went silent."""

OFFSET: Final = "offset: takes a whole number from 0"
"""Why a log's offset is refused."""

STOPPING: Final = "the server is stopping"
"""Why a request is refused once the server has begun to stop."""

FOREIGN: Final = "a request from another origin changes nothing"
"""Why a request that would change something, sent by another page, is refused."""

OPEN: Final = frozenset({"/login", "/"})
"""The paths a request without the cookie is let in at, beside the page's files."""

ASSETS: Final = "/assets/"
"""Where the page's files are, which a request without the cookie reaches too."""

NO_BRAND: Final = Branding(None, None, [])
"""What the page shows where no brand is used."""

SAME: Final = frozenset({"same-origin", "none"})
"""The values of ``Sec-Fetch-Site`` of a request the server's own page, or a
person, made."""

JSON_ONLY: Final = "a request body is read only as application/json"
"""Why a body of another content type is refused."""

LARGE: Final = "a request body is at most 1 MiB"
"""Why a body over ``LIMIT`` is refused."""

BEYOND: Final = "the request body holds a number beyond a float's range"
"""Why a body that holds a number JSON's readers take for infinity is refused."""

TWICE: Final = "the request body holds a key twice in one object"
"""Why a body whose object holds a key twice is refused."""

LONE: Final = "the request body holds a lone surrogate, which is no character"
"""Why a body that holds an escaped lone surrogate, in a text or a key, is refused."""

BROWSER: Final = "the private file takes no request a browser sends"
"""Why a request on the private file that a browser sent is refused."""

OTHER_VERSION: Final = (
    "The AI program's command is version {} and the server {}. Tell the person, "
    "who starts the server again where it is the older, or else reconnects the AI "
    "program to its MCP server."
)
"""Why a call from a command of another version than the server's is refused.

Either may be the newer: a server started again after an upgrade meets an AI
program's older command, and a server still running under an upgrade in place
meets the newer one, which a reconnect starts again."""

COUNTED: Final = frozenset(
    {
        "launch_job",
        "run_job_again",
        "stop_job",
        "rename_job",
        "check_settings",
        "make_folder",
    }
)
"""The tools whose calls are operations, which the server's stop waits for."""

ADDRESSED: Final = ("/mcp/", "/.well-known/")
"""Where the paths lie that an AI program's address answers, beside ``/mcp``."""

REFUSED: Final = -31000
"""The code of the address's own refusals, apart from every code JSON-RPC and MCP
give a meaning (-32768 to -32000)."""

NOT_VALID: Final = (
    "This AI program's address is not valid: the server started again since it "
    "was copied, or the AI program was removed or never added. Tell the person, "
    "who opens the page anew from the server's Open: line and copies the address "
    "again from Tools."
)
"""Why a request at an address that does not fit is refused (404)."""

BY_POST: Final = (
    "This is an AI program's address: give it to the AI program as its MCP "
    "server; a browser cannot use it."
)
"""Why a request at a fitting address by any method but POST is refused (405)."""

WORKERS: Final = 40
"""The most worker threads the AI programs' calls at their addresses hold at
one time, all of them together: a pool of their own, apart from the page's."""

BUSY: Final = (
    f"This AI program has {AT_ONCE} calls under way at its address, the most it "
    "may have at once: send fewer at once, and call again once one is answered."
)
"""Why a call at an address is refused while its AI program has ``AT_ONCE``
calls under way there."""

LOCAL: Final = frozenset({"127.0.0.1", "localhost", "[::1]"})
"""The names a local request gives in its ``Host``."""

_KEY: Final = re.compile(r"[A-Za-z0-9_-]{24}")
"""The shape of a key: 24 characters of URL-safe base64."""

_PORTED: Final = re.compile(r"(.*):[0-9]+")
"""A ``Host`` with its port, its name before it."""

_SURROGATE: Final = re.compile("[\ud800-\udfff]")
"""A surrogate, which no text a program can write holds alone."""


class CheckRequest(BaseModel):
    """What ``POST /api/check`` takes."""

    model_config = ConfigDict(extra="forbid")

    app: str
    words: list[str]
    given: JsonValue


class Limits(BaseModel):
    """What ``PUT /api/ai/{name}`` takes: an AI program's two limits."""

    model_config = ConfigDict(extra="forbid")

    per_minute: Annotated[int, Field(ge=1, le=HIGHEST)]
    at_once: Annotated[int, Field(ge=1, le=HIGHEST)]


class NewFolder(BaseModel):
    """What ``POST /api/folders`` takes: a folder of the machine, and a name in it."""

    model_config = ConfigDict(extra="forbid")

    path: str
    name: str


def cookie_name(host: str, store: Path) -> str:
    """The cookie of the server of a store on a machine.

    It is named with the first 12 hex digits of the SHA-256 of the machine's
    name and the store's path, as the private file is: the same at every start
    of that server, and another for a server of another store or machine,
    whatever port each has and whichever port of 127.0.0.1 a tunnel brings it
    to.
    """
    return f"{PACKAGE}_{digest(host, store)}"


def application(  # noqa: PLR0913 - one start's parts, the page and the stream's ping
    tools: Tools,
    store: Store,
    jobs: Jobs,
    *,
    calls: Calls,
    secret: bytes,
    token: str,
    cookie: str,
    machine: str,
    branding: Branding = NO_BRAND,
    page: Path = PAGE,
    ping: float = PING,
) -> Starlette:
    """The application of one start, whose cookie ``cookie`` holds ``token``.

    ``calls`` answers the AI programs' tools at their addresses, and holds this
    start's port, which the page is told; ``secret`` is this start's, from which
    each AI program's key is worked out. ``machine`` is the machine's name the
    page shows, ``branding`` the brand it shows, and ``page`` the folder of the
    built page.
    """
    kinds = {kind: model.model_json_schema() for kind, model in KINDS.items()}

    def login(request: Request) -> Response:
        if not _same(request.query_params.get("token"), token):
            return _refusal(401, EXPIRED)
        held = f"{cookie}={token}; HttpOnly; Path=/; SameSite=Strict"
        return RedirectResponse(
            "/",
            status_code=303,
            headers={"set-cookie": held, "cache-control": "no-store"},
        )

    def listed(_request: Request) -> Response:
        answer: ToolList = {"tools": [_tooled(tool) for tool in tools.read()]}
        return JSONResponse(answer)

    def checked(document: JsonValue) -> Response:
        asked = _shaped(CheckRequest, document)
        return JSONResponse(
            settings_checked(tools.read(), asked.app, asked.words, asked.given)
        )

    def projects(_request: Request) -> Response:
        found = store.read_projects()
        answer: ProjectList = {
            "projects": found.served,
            "refused": found.refused,
            "kinds": kinds,
        }
        return JSONResponse(PROJECT_LIST.dump_python(answer, mode="json"))

    def saved(named: str, document: JsonValue) -> Response:
        written = store.save_project(named, document, tools.read)
        answer: Saved = {"name": named, "project": written}
        return JSONResponse(SAVED.dump_python(answer, mode="json"))

    def deleted(named: str) -> Response:
        jobs.delete_project(named)
        answer: ProjectDeleted = {"deleted": named}
        return JSONResponse(answer)

    async def project(request: Request) -> Response:
        named: str = request.path_params["name"]
        if request.method == "PUT":
            document = await _document(request)
            return await _operated(jobs, saved, named, document)
        return await _operated(jobs, deleted, named)

    made = Starlette(
        routes=[
            Route("/login", login, methods=["GET"]),
            *_page_routes(
                page,
                shown(PACKAGE, VERSION, machine, branding, calls.port),
            ),
            Route("/api/tools", listed, methods=["GET"]),
            Route("/api/check", _with_body(jobs, checked), methods=["POST"]),
            Route("/api/projects", projects, methods=["GET"]),
            Route("/api/projects/{name}", project, methods=["PUT", "DELETE"]),
            *_job_routes(jobs, ping),
            *_file_routes(jobs, store),
            *_ai_routes(jobs, store, secret),
        ],
        middleware=[
            Middleware(
                _Gate,
                name=cookie,
                token=token,
                jobs=jobs,
                address=_Address(calls, jobs, secret=secret),
            )
        ],
        exception_handlers={HTTPException: _http_error, Refusal: _refused},
        lifespan=lambda _app: _following(jobs),
    )
    made.router.redirect_slashes = False
    return made


def private_application(
    calls: Calls, jobs: Jobs, *, closing: threading.Event
) -> Starlette:
    """The AI programs' application of one start, which the private file serves.

    Its one route is ``POST /call``. A call is checked in order, each refusal
    before any work of the next: a request a browser sent (403), the server's
    stop (503), the body (415, 413, 400), the command's version (409), the
    call's shape (400), then the caller, the tool and its arguments, and the
    tool's handler (``Calls``). The version is read from the document as it is,
    so that a command of another version is told so whatever else its call
    holds. A call of a tool that changes something, or asks its tool, is an
    operation, which the server's stop waits for. A call of ``get_job`` that
    waits holds no worker while it waits (``_waited``); its caller is asked for
    once a second, and ``closing``, once set, ends it: the keeper sets it
    before it replaces the server.
    """

    async def call(request: Request) -> Response:
        document = await _document(request)
        if isinstance(document, dict):
            given = document.get("version")
            if isinstance(given, str) and given != VERSION:
                raise Refusal(409, OTHER_VERSION.format(given, VERSION))
        asked = _shaped(Call, document)
        data, text = await answered(
            calls,
            jobs,
            asked.caller,
            asked.tool,
            asked.arguments,
            request=request,
            admitted=calls.jobs.known,
            closing=closing,
        )
        return JSONResponse({"data": data, "text": text})

    made = Starlette(
        routes=[Route("/call", call, methods=["POST"])],
        middleware=[Middleware(_PrivateGate, jobs=jobs)],
        exception_handlers={HTTPException: _http_said, Refusal: _refusal_said},
    )
    made.router.redirect_slashes = False
    return made


async def answered(  # noqa: PLR0913 - a call's parts, and what ends its wait
    calls: Calls,
    jobs: Jobs,
    caller: str,
    tool: str,
    arguments: dict[str, JsonValue],
    *,
    request: Request,
    admitted: Callable[[str], object],
    closing: threading.Event | None = None,
    keyed: bool = False,
    limiter: CapacityLimiter | None = None,
) -> tuple[JsonValue, str]:
    """A call of a tool under the caller's name: its answer's data, and its text.

    ``get_job`` is prepared in a worker, then waits in the event loop
    (``_waited``). A tool of ``COUNTED`` is an operation, which the server's
    stop waits for; any other runs straight in a worker. Every worker of the
    call is one of ``limiter``'s where it is given, else one of the
    application's thread pool. What a wait
    needs comes from the way the call came in: ``admitted(caller)`` raises the
    refusal that ends it, ``request`` tells that its connection ended, and
    ``closing``, where there is one, that its application closes. Where
    ``keyed``, ``admitted`` is a key's check, which the worker that prepares
    or carries out the call runs first, directly before the caller's own
    check, and each worker that reads ``get_job``'s job runs directly before
    the read, so that no wait for a worker lies between the check and the work.

    Raises:
        Refusal: Why the call is refused; a counted call that would begin once
            the stop has begun is refused with 503.
    """

    def first() -> None:
        if keyed:
            admitted(caller)

    if tool in calls.waited:

        def preparing() -> tuple[str, BaseModel]:
            first()
            return calls.prepared(tool, arguments, caller)

        _, prepared = await anyio.to_thread.run_sync(preparing, limiter=limiter)
        asked = typing.cast("GetJob", prepared)

        def reading() -> tuple[Summary, JsonValue]:
            first()
            return calls.job(asked.job_id)

        waiting = _Waiting(request, admitted, closing, limiter)
        data = await _waited(calls.jobs, reading, asked, caller, waiting)
        return data, text_of(tool, data)

    def answering() -> JsonValue:
        first()
        return calls.call(tool, arguments, caller)

    if tool in COUNTED:
        with jobs.operation() as begun:
            if not begun:
                raise Refusal(503, STOPPING)
            data = await anyio.to_thread.run_sync(answering, limiter=limiter)
    else:
        data = await anyio.to_thread.run_sync(answering, limiter=limiter)
    return data, text_of(tool, data)


class _Waiting(typing.NamedTuple):
    """What a wait asks once a second, from the way its call came in.

    ``admitted(caller)`` raises the refusal that ends the wait; ``request`` is
    asked whether its connection has ended; ``closing``, where there is one,
    whether its application closes. ``limiter``, where there is one, holds the
    workers the wait reads and asks in, else the application's thread pool does.
    """

    request: Request
    admitted: Callable[[str], object]
    closing: threading.Event | None
    limiter: CapacityLimiter | None


async def _waited(
    jobs: Jobs,
    read: Callable[[], tuple[Summary, JsonValue]],
    asked: GetJob,
    by: str,
    waiting: _Waiting,
) -> JsonValue:
    """A job, once its state changes or ``wait_seconds`` have passed.

    It holds no worker while it waits. It listens to the jobs' changes first,
    in the event loop, so that no change is missed, then reads the job in one
    of the call's workers, as ``answered`` says, each read one step of a
    worker (``read``): a job that has ended, or ``wait_seconds`` 0, answers at
    once. Otherwise it waits in the event loop for a change of that job's
    state or run, its delete, the server's stop or the end of
    ``wait_seconds``, and wakes once a second to
    ask whether the caller is still let in (a caller no longer let in is
    refused), whether its connection has ended and whether the application is
    closing; anything else ends the wait. The job is then read again, also
    into a connection that has ended: one deleted meanwhile is refused (404).
    It stops listening whatever happened.
    """
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue[Event | None] = asyncio.Queue()
    remove = _listen(jobs, loop, queue)
    try:
        seen, data = await anyio.to_thread.run_sync(read, limiter=waiting.limiter)
        if asked.wait_seconds == 0 or seen["state"] in FINAL:
            return data
        await _until(queue, seen, loop.time() + asked.wait_seconds, by, waiting)
        _, data = await anyio.to_thread.run_sync(read, limiter=waiting.limiter)
        return data
    finally:
        remove()


async def _until(
    queue: "asyncio.Queue[Event | None]",
    seen: Summary,
    deadline: float,
    by: str,
    waiting: _Waiting,
) -> None:
    """Wait for a job's change, its delete, the stop or the deadline.

    Once a second it asks whether the caller is still let in, whether the
    connection has ended and whether the application is closing.

    Raises:
        Refusal: The caller is no longer let in.
    """
    loop = asyncio.get_running_loop()
    asked = loop.time() + 1
    while (now := loop.time()) < deadline:
        try:
            event = await asyncio.wait_for(queue.get(), min(deadline, asked) - now)
        except TimeoutError:
            event = _QUIET
        if event is None or _ends(event, seen):
            return
        if loop.time() >= asked:
            await anyio.to_thread.run_sync(
                waiting.admitted, by, limiter=waiting.limiter
            )
            if await waiting.request.is_disconnected() or (
                waiting.closing is not None and waiting.closing.is_set()
            ):
                return
            asked = loop.time() + 1


_QUIET: Final = Event("quiet", {"id": ""})
"""No change: a wait's second passed."""


def _ends(event: Event, seen: Summary) -> bool:
    """Whether a change ends a wait for a job: its state or run changed, or it went."""
    if event.data["id"] != seen["id"]:
        return False
    if event.kind == "deleted":
        return True
    changed = typing.cast("Summary", event.data)
    return (changed["state"], changed["run"]) != (seen["state"], seen["run"])


class _PrivateGate:
    """Refuses a request on the private file before any work, where it must.

    A request that carries ``Origin`` or ``Sec-Fetch-Site`` is a browser's,
    which the AI programs' command never is (403); once the server has begun to
    stop, every request is refused (503).
    """

    def __init__(self, app: ASGIApp, *, jobs: Jobs) -> None:
        """Wrap the application; the jobs, which say whether the server stops."""
        self.app = app
        self.jobs = jobs

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Pass a request on, or answer it with its refusal."""
        if scope["type"] == "http":
            headers = HTTPConnection(scope).headers
            if "origin" in headers or "sec-fetch-site" in headers:
                await _said(403, BROWSER)(scope, receive, send)
                return
            if self.jobs.halted:
                await _said(503, STOPPING)(scope, receive, send)
                return
        await self.app(scope, receive, send)


def _said(
    status: int, message: str, headers: Mapping[str, str] | None = None
) -> Response:
    """A refusal as the private file answers it: its sentence, and as text."""
    return JSONResponse(
        {"error": message, "text": message}, status_code=status, headers=headers
    )


async def _refusal_said(_request: Request, error: Exception) -> Response:
    """A refusal as the private file answers it; with its problems where it has any.

    Each problem is one line of its text, under the sentence.
    """
    refusal = typing.cast("Refusal", error)
    if not isinstance(refusal, SettingsRefused):
        return _said(refusal.status, refusal.message)
    answer = {
        "error": refusal.message,
        "text": refusal.text,
        "problems": refusal.told,
    }
    return JSONResponse(answer, status_code=refusal.status)


async def _http_said(_request: Request, error: Exception) -> Response:
    """A route the private file does not have, or a method its route does not take."""
    refusal = typing.cast("HTTPException", error)
    return _said(refusal.status_code, refusal.detail, refusal.headers)


def _page_routes(page: Path, data: PageData) -> list[Route]:
    """The routes of the page and its files, in the folder ``page``."""

    def opened(_request: Request) -> Response:
        return index(page, data)

    def served(request: Request) -> Response:
        return asset(page, request.path_params["name"])

    return [
        Route("/", opened, methods=["GET"]),
        Route(f"{ASSETS}{{name}}", served, methods=["GET"]),
    ]


def _ai_routes(jobs: Jobs, store: Store, secret: bytes) -> list[Route]:
    """The routes that list the AI programs, change their limits and remove them.

    They are the page's, never an AI program's tools. The list and a change
    answer each entry with the key of its address at this start, worked out
    from ``secret``: no other answer gives a key. A removal counts the AI
    program's jobs that have not ended among the jobs the server holds, and
    answers the sentence ``ai remove`` prints.
    """

    def listed(_request: Request) -> Response:
        programs = ai.held(store)
        answer: AiProgramList = {
            "programs": [
                _program(name, program, secret)
                for name, program in sorted(programs.items())
            ]
        }
        return JSONResponse(answer)

    def limited(named: str, document: JsonValue) -> Response:
        asked = _shaped(Limits, document)
        written = ai.limit(
            store, named, per_minute=asked.per_minute, at_once=asked.at_once
        )
        return JSONResponse(_program(named, written, secret))

    def removed(named: str) -> Response:
        ai.remove(store, named)
        running = sum(
            summary["by"] == named and summary["state"] not in FINAL
            for summary in jobs.summaries()
        )
        answer: AiProgramRemoved = {
            "removed": named,
            "said": ai.removed_line(named, running),
        }
        return JSONResponse(answer)

    async def program(request: Request) -> Response:
        named: str = request.path_params["name"]
        if request.method == "PUT":
            document = await _document(request)
            return await _operated(jobs, limited, named, document)
        return await _operated(jobs, removed, named)

    return [
        Route("/api/ai", listed, methods=["GET"]),
        Route("/api/ai/{name}", program, methods=["PUT", "DELETE"]),
    ]


def _program(name: str, program: ai.Program, secret: bytes) -> AiProgram:
    """An AI program as the page reads it: its name, its limits, its day, its key."""
    return {
        "name": name,
        "per_minute": program.per_minute,
        "at_once": program.at_once,
        "added": program.added.isoformat(),
        "key": ai.key(secret, name, program.tag),
    }


def _job_routes(jobs: Jobs, ping: float) -> list[Route]:
    """The routes of the jobs, and of the stream of their changes."""

    def launched(document: JsonValue) -> Response:
        answer = jobs.launch(_shaped(Launch, document), by=None)
        status = 200 if answer.existing else 201
        return JSONResponse(_launched(answer), status_code=status)

    def listed(request: Request) -> Response:
        project = request.query_params.get("project")
        return JSONResponse({"jobs": jobs.summaries(project)})

    async def every(request: Request) -> Response:
        if request.method == "POST":
            document = await _document(request)
            return await _operated(jobs, launched, document)
        return await run_in_threadpool(listed, request)

    return [
        Route("/api/jobs", every, methods=["GET", "POST"]),
        *_one_job_routes(jobs),
        Route("/api/events", _events(jobs, ping), methods=["GET"]),
    ]


def _one_job_routes(jobs: Jobs) -> list[Route]:
    """The routes of one job: read, delete, its log, restart, stop, rename."""

    def read(job_id: str) -> Response:
        return JSONResponse(JOB_PAGE.dump_python(jobs.job(job_id), mode="json"))

    def deleted(job_id: str) -> Response:
        return JSONResponse(jobs.delete(job_id))

    async def one(request: Request) -> Response:
        job_id: str = request.path_params["id"]
        if request.method == "DELETE":
            return await _operated(jobs, deleted, job_id)
        return await run_in_threadpool(read, job_id)

    def log(request: Request) -> Response:
        given = request.query_params.get("offset", "0")
        if re.fullmatch(r"[0-9]+", given) is None:
            raise Refusal(400, OFFSET)
        try:
            offset = int(given)
        except ValueError:
            raise Refusal(400, OFFSET) from None
        return JSONResponse(jobs.log(request.path_params["id"], offset))

    def stop(job_id: str) -> Response:
        stopped = jobs.stop(job_id, by=None)
        answer: Stopped = {"job": stopped.job, "sent": stopped.sent}
        return JSONResponse(answer)

    async def stopped(request: Request) -> Response:
        return await _operated(jobs, stop, request.path_params["id"])

    return [
        Route("/api/jobs/{id}", one, methods=["GET", "DELETE"]),
        Route("/api/jobs/{id}/log", log, methods=["GET"]),
        Route("/api/jobs/{id}/restart", _restarts(jobs), methods=["POST"]),
        Route("/api/jobs/{id}/stop", stopped, methods=["POST"]),
        Route("/api/jobs/{id}/name", _renames(jobs), methods=["PUT"]),
    ]


def _file_routes(jobs: Jobs, store: Store) -> list[Route]:
    """The routes that list places, read a file, and browse and make folders.

    The places are a job's folder and its outputs. A file asked for with a
    ``Sec-Fetch-Dest`` that is not ``document``, ``image`` or ``empty`` is
    refused (403) before anything is read: a browser asks so for a script, a
    style, a worker or a frame. The folders of the server's machine are
    browsed, and a folder made in one, for the person: neither the address nor
    the private file has these routes, and nothing is closed to them but the
    store, in which no folder is made. A folder's making is an operation.
    """

    def listed(request: Request) -> Response:
        return JSONResponse(files(request.query_params, jobs))

    def read(request: Request) -> Response:
        destination = request.headers.get("sec-fetch-dest")
        if destination is not None and destination not in SHOWN:
            raise Refusal(403, LOADED)
        return file(request.query_params, jobs)

    def browsed(request: Request) -> Response:
        return JSONResponse(browse(request.query_params))

    shut = Shut(
        Rule(
            [
                Place(place, "the server's store")
                for place in (store.root, store.jobs, store.projects)
            ]
        ),
        lies_inside,
    )

    def made(document: JsonValue) -> Response:
        asked = _shaped(NewFolder, document)
        return JSONResponse(make_folder(asked.path, asked.name, shut))

    return [
        Route("/api/files", listed, methods=["GET"]),
        Route("/api/file", read, methods=["GET"]),
        Route("/api/browse", browsed, methods=["GET"]),
        Route("/api/folders", _with_body(jobs, made), methods=["POST"]),
    ]


def _restarts(jobs: Jobs) -> Callable[[Request], Awaitable[Response]]:
    """The endpoint of a restart: 200 with the job, whether it existed, notices."""

    def restarted(job_id: str, document: JsonValue) -> Response:
        answer = jobs.restart(job_id, _shaped(Restart, document), by=None)
        return JSONResponse(_launched(answer))

    async def restart(request: Request) -> Response:
        document = await _document(request)
        return await _operated(jobs, restarted, request.path_params["id"], document)

    return restart


def _renames(jobs: Jobs) -> Callable[[Request], Awaitable[Response]]:
    """The endpoint of a rename: 200 with the job's summary."""

    def renamed(job_id: str, document: JsonValue) -> Response:
        asked = _shaped(Rename, document)
        return JSONResponse(jobs.rename(job_id, asked.name, by=None))

    async def rename(request: Request) -> Response:
        document = await _document(request)
        return await _operated(jobs, renamed, request.path_params["id"], document)

    return rename


def _listen(
    jobs: Jobs,
    loop: asyncio.AbstractEventLoop,
    queue: asyncio.Queue[Event | None],
) -> Callable[[], None]:
    """Listen to ``jobs`` into ``queue``; drop the listener if ``loop`` closes."""

    def hand(event: Event | None) -> None:
        try:
            loop.call_soon_threadsafe(queue.put_nowait, event)
        except RuntimeError:
            jobs.unlisten(hand)

    return jobs.listen(hand)


class _EventStream(StreamingResponse):
    """A streaming SSE response that always removes its listener when finished."""

    def __init__(self, content: AsyncIterator[str], remove: Callable[[], None]) -> None:
        super().__init__(content, media_type="text/event-stream")
        self._remove = remove

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            self._remove()


def _events(jobs: Jobs, ping: float) -> Callable[[Request], Awaitable[Response]]:
    """The endpoint of the stream of changes.

    It listens before it answers, so that no change made after the answer's
    start is missed; the stream stops listening when it ends. A HEAD request
    answers with the event-stream headers alone and opens no stream.
    """

    async def events(request: Request) -> Response:
        if request.method == "HEAD":
            return Response(media_type="text/event-stream")
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[Event | None] = asyncio.Queue()
        remove = _listen(jobs, loop, queue)
        return _EventStream(_stream(queue, ping, remove), remove)

    return events


async def _stream(
    queue: asyncio.Queue[Event | None], ping: float, remove: Callable[[], None]
) -> AsyncIterator[str]:
    """Each change as one event, and a ping after a while without one.

    The stream ends where it is handed None: the server is stopping.
    """
    try:
        while True:
            try:
                event = await asyncio.wait_for(queue.get(), ping)
            except TimeoutError:
                yield PINGED
                continue
            if event is None:
                return
            yield f"event: {event.kind}\ndata: {json.dumps(event.data)}\n\n"
    finally:
        remove()


@contextlib.asynccontextmanager
async def _following(jobs: Jobs) -> AsyncIterator[None]:
    """Run the watcher's thread while the application runs."""
    with jobs.watching():
        yield


class _Gate:
    """Lets a request in, or refuses it before any work.

    A request whose path is ``/mcp``, or lies under ``/mcp/`` or
    ``/.well-known/``, goes to the AI programs' addresses, which answer it
    whole (``_Address``). Every other HTTP request must carry a local
    ``Host`` header (``LOCAL``), or is refused (403). It lets ``/login``,
    the page and its files in without the cookie. It refuses
    any other request without this start's cookie (401), one that would change
    something sent by a page of another origin (403), and, once the server has
    begun to stop, any other (503). Every answer the routes and the gate give
    under ``/api/``, its own refusals included, carries ``Cache-Control:
    no-store``, so that the browser keeps none. A 500 that starlette makes for a
    fault of the server's own is sent outside the gate: it carries none, and
    holds nothing of the person's.
    """

    def __init__(
        self, app: ASGIApp, *, name: str, token: str, jobs: Jobs, address: ASGIApp
    ) -> None:
        """Wrap the application; the cookie's name, its token, the jobs, the address."""
        self.app = app
        self.name = name
        self.token = token
        self.jobs = jobs
        self.address = address

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Pass a request on, or answer it with its refusal."""
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        if scope["path"] == "/mcp" or scope["path"].startswith(ADDRESSED):
            await self.address(scope, receive, send)
            return
        if scope["path"].startswith("/api/"):
            send = _unkept(send)
        connection = HTTPConnection(scope)
        if not _local(connection.headers.get("host")):
            await _refusal(403, FOREIGN)(scope, receive, send)
            return
        path: str = scope["path"]
        if (
            path not in OPEN
            and not path.startswith(ASSETS)
            and not _same(connection.cookies.get(self.name), self.token)
        ):
            await _refusal(401, EXPIRED)(scope, receive, send)
            return
        if scope["method"] != "GET" and _foreign(connection):
            await _refusal(403, FOREIGN)(scope, receive, send)
            return
        if self.jobs.halted:
            await _refusal(503, STOPPING)(scope, receive, send)
            return
        await self.app(scope, receive, send)


class _Address:
    """MCP at each AI program's address, ``/mcp/NAME/KEY``, on the page's port.

    A plain ASGI endpoint, which ``_Gate`` hands every request for ``/mcp``,
    under ``/mcp/`` or under ``/.well-known/``, by any method, before the
    cookie: no route, exception handler or refusal of the page's reaches it, so
    it answers every request and every refusal it raises itself. Each refusal
    of its own comes before any work of the next and is an MCP error with the
    ``id`` null and the code ``REFUSED``: a page of another site, or a ``Host``
    that names none of 127.0.0.1, localhost or [::1], or none (403); the stop (503);
    any path but a name added and its key at this start (404), the key read
    against ``ai.json`` in the thread pool; any method but POST (405); a body
    not sent as JSON (415), then one over ``LIMIT`` (413), refused as it
    arrives. Once the body is read the key is checked again, and one that no
    longer fits is the 404, nothing of the body carried out, so that a
    removal also ends a request opened before it. The body is then answered
    as ``mcp NAME`` answers a line, in the form it asks for, its headers held
    to it, and a call goes through ``answered`` under the address's name,
    whose worker checks the key once more.

    The calls of every AI program at its address run in ``WORKERS`` workers of
    their own, apart from the thread pool of the page's routes, so that the
    page keeps its workers whatever the programs ask; the key's checks before
    a call, each a short read of ``ai.json``, take the page's. One AI program
    has at most ``AT_ONCE`` calls under way at its address: one more is
    refused at once, as a tool's refusal, with ``BUSY``. A call is under way
    from when it is taken to its answer, a wait included, and is let go
    however it ends. Every answer is whole, written by
    ``mcp_messages.dumps``, with ``no-store``; a HEAD gets its status and
    headers alone. The introduction's tools are read from their entry points,
    and the tools' list made, once, when the endpoint is made.
    """

    def __init__(self, calls: Calls, jobs: Jobs, *, secret: bytes) -> None:
        """Take the calls, the jobs and this start's secret."""
        self.calls = calls
        self.jobs = jobs
        self.secret = secret
        self.version = VERSION
        self.names = sorted(
            {entry.name for entry in metadata.entry_points(group=APPS_GROUP)}
        )
        self.tools = mcp_messages.described()
        self.workers = CapacityLimiter(WORKERS)
        self.under_way: collections.Counter[str] = collections.Counter()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Answer a request at an address, whatever it is."""
        try:
            found = await self._answered(scope, receive)
        except Refusal as refusal:
            found = _Answered(refusal.status, _refusal_of(refusal.message))
        if found is not None:
            await _write(send, found, head=scope["method"] == "HEAD")

    async def _answered(self, scope: Scope, receive: Receive) -> "_Answered | None":
        """A request's answer; None where its connection ended before its body.

        Raises:
            Refusal: The address's own refusals, in their order.
        """
        connection = HTTPConnection(scope)
        name, key = await self._admitted(connection, scope["path"])
        if scope["method"] != "POST":
            return _Answered(405, _refusal_of(BY_POST), allow=True)
        if not _json(connection.headers):
            raise Refusal(415, JSON_ONLY)
        body = await _body(receive)
        if body is None:
            return None
        if not await run_in_threadpool(self.fits, name, key):
            raise Refusal(404, NOT_VALID)
        return await self._taken(body, name, key, Request(scope, receive))

    async def _admitted(self, connection: HTTPConnection, path: str) -> tuple[str, str]:
        """The name and key of a request let in at an address.

        Raises:
            Refusal: A page of another site or a ``Host`` of another name (403),
                the stop (503), or a path that is no name added and its key
                (404).
        """
        if _foreign(connection) or not _local(connection.headers.get("host")):
            raise Refusal(403, FOREIGN)
        if self.jobs.halted:
            raise Refusal(503, STOPPING)
        addressed = _addressed(path)
        if addressed is None or not await run_in_threadpool(self.fits, *addressed):
            raise Refusal(404, NOT_VALID)
        return addressed

    async def _taken(
        self, body: bytes, name: str, key: str, request: Request
    ) -> "_Answered":
        """The answer to a body at an address, read as ``mcp NAME`` reads a line."""
        try:
            message = mcp_messages.loads(body)
        except ValueError:
            return _Answered(400, mcp_messages.unparsed().message)
        handling = mcp_messages.Handling(
            self.version, self.names, name, tools=self.tools
        )
        taken = handling.take(message, request.headers)
        if isinstance(taken, mcp_messages.Answer):
            return _Answered(_status(taken), taken.message)
        if not isinstance(taken, mcp_messages.Passed):
            return _Answered(202, None)
        try:
            told = await self._called(taken, name, key, request)
        except Exception:  # noqa: BLE001 - one call's fault, told; the others go on
            traceback.print_exc()
            return _Answered(200, mcp_messages.fault(taken.rid))
        return _Answered(200, handling.result(taken.rid, told, modern=taken.modern))

    async def _called(
        self, asked: "mcp_messages.Passed", name: str, key: str, request: Request
    ) -> "mcp_messages.Told":
        """A call under the address's name: its data and text, or its refusal.

        Arguments that hold a lone surrogate are refused as the private file
        refuses such a body, and a call of a name that has ``AT_ONCE`` under
        way is refused with ``BUSY``. Each worker that carries the call out, or
        reads ``get_job``'s job, is one of ``workers`` and checks the key
        first, and a wait ends where the key stops fitting.
        """
        if _lone(asked.arguments):
            return mcp_messages.Told(LONE, None, refused=True)
        if self.under_way[name] >= AT_ONCE:
            return mcp_messages.Told(BUSY, None, refused=True)

        def admitted(caller: str) -> None:
            if not self.fits(caller, key):
                raise Refusal(404, NOT_VALID)

        self.under_way[name] += 1
        try:
            data, text = await answered(
                self.calls,
                self.jobs,
                name,
                asked.tool,
                asked.arguments,
                request=request,
                admitted=admitted,
                keyed=True,
                limiter=self.workers,
            )
        except Refusal as refusal:
            said = (
                refusal.text
                if isinstance(refusal, SettingsRefused)
                else refusal.message
            )
            return mcp_messages.Told(said, None, refused=True)
        finally:
            self.under_way[name] -= 1
        return mcp_messages.Told(text, data, refused=False)

    def fits(self, name: str, key: str) -> bool:
        """Whether a key is a name's at this start, the name added in ``ai.json``.

        A name not added costs the same work: its key is worked out with an
        empty tag and compared all the same.
        """
        program = ai.known(self.calls.store).get(name)
        expected = ai.key(self.secret, name, "" if program is None else program.tag)
        fitting = _same(key, expected)
        return fitting and program is not None


class _Answered(typing.NamedTuple):
    """An answer at an address: its status, its message (None for none), its Allow."""

    status: int
    message: "mcp_messages.Message | None"
    allow: bool = False


def _refusal_of(sentence: str) -> "mcp_messages.Message":
    """A refusal of the address's own, as an MCP error without an id."""
    return {
        "jsonrpc": "2.0",
        "id": None,
        "error": {"code": REFUSED, "message": sentence},
    }


def _status(answer: "mcp_messages.Answer") -> int:
    """The status of an answer at an address, by its form and its error.

    A message no form is known for is 400. An internal error is 200 in both
    forms. In the older form every other error is 200 but those of a version's
    header, which are 400; in the newer, a method not found is 404 and every
    other error 400.
    """
    if answer.modern is None:
        return 400
    error = answer.message.get("error")
    if not isinstance(error, dict) or error["code"] == mcp_messages.INTERNAL_ERROR:
        return 200
    if error["code"] in {
        mcp_messages.HEADER_MISMATCH,
        mcp_messages.UNSUPPORTED_VERSION,
    }:
        return 400
    if not answer.modern:
        return 200
    return 404 if error["code"] == mcp_messages.METHOD_NOT_FOUND else 400


async def _write(send: Send, answered: _Answered, *, head: bool) -> None:
    """Send an answer at an address whole, with ``no-store``; a HEAD's without body."""
    body = b"" if answered.message is None else mcp_messages.dumps(answered.message)
    headers = [
        (b"content-length", str(len(body)).encode()),
        (b"cache-control", b"no-store"),
    ]
    if answered.message is not None:
        headers.append((b"content-type", b"application/json"))
    if answered.allow:
        headers.append((b"allow", b"POST"))
    await send(
        {"type": "http.response.start", "status": answered.status, "headers": headers}
    )
    await send({"type": "http.response.body", "body": b"" if head else body})


async def _body(receive: Receive) -> bytes | None:
    """A request's body, refused as it arrives past ``LIMIT``; None where it went.

    Raises:
        Refusal: The body is over ``LIMIT`` (413).
    """
    body = bytearray()
    while True:
        message = await receive()
        if message["type"] == "http.disconnect":
            return None
        body += message.get("body", b"")
        if len(body) > LIMIT:
            raise Refusal(413, LARGE)
        if not message.get("more_body", False):
            return bytes(body)


def _addressed(path: str) -> tuple[str, str] | None:
    """The name and key of ``/mcp/NAME/KEY``; None for a path of any other shape.

    The name is one ``CALLER`` matches whole, and the key 24 characters of
    URL-safe base64, both checked before anything is read.
    """
    parts = path.split("/")
    if len(parts) != 4 or parts[:2] != ["", "mcp"]:  # noqa: PLR2004 - /mcp/NAME/KEY
        return None
    name, key = parts[2], parts[3]
    if re.fullmatch(CALLER, name) is None or _KEY.fullmatch(key) is None:
        return None
    return name, key


def _local(host: str | None) -> bool:
    """Whether a ``Host`` names 127.0.0.1, localhost or [::1], at any port, in any case.

    Its name is its text before a last ``:port``; a bracketed name is one of
    its own, and none is no name.
    """
    if host is None:
        return False
    ported = _PORTED.fullmatch(host)
    return (host if ported is None else ported[1]).lower() in LOCAL


def _unkept(send: Send) -> Send:
    """``send``, with an answer's ``Cache-Control`` set to ``no-store``."""

    async def sending(message: Message) -> None:
        if message["type"] == "http.response.start":
            MutableHeaders(scope=message)["cache-control"] = "no-store"
        await send(message)

    return sending


def _foreign(connection: HTTPConnection) -> bool:
    """Whether a page of another origin sent a request, as its headers say."""
    origin = connection.headers.get("origin")
    site = connection.headers.get("sec-fetch-site")
    return (
        origin is not None and origin != f"http://{connection.headers.get('host')}"
    ) or (site is not None and site not in SAME)


def _same(given: str | None, token: str) -> bool:
    """Whether a text is the token; a text that is not ASCII is refused alike."""
    return given is not None and secrets.compare_digest(given.encode(), token.encode())


def _tooled(tool: Tool) -> Tooled:
    """A tool as ``GET /api/tools`` lists it."""
    return {
        "name": tool.name,
        "distribution": tool.distribution,
        "program": tool.program,
        "version": tool.version,
        "error": tool.error,
        "commands": list(tool.commands),
    }


def _launched(answer: Answer) -> Launched:
    """A launch's or a restart's answer as it is sent."""
    return {"job": answer.job, "existing": answer.existing, "notices": answer.notices}


def _refusal(
    status: int,
    message: str,
    problems: list[Problem] | None = None,
    replaced: list[Replaced] | None = None,
) -> Response:
    refused: Refused = {"error": message}
    if problems is not None:
        refused["problems"] = problems
    if replaced is not None:
        refused["replaced"] = replaced
    return JSONResponse(refused, status_code=status)


async def _refused(_request: Request, error: Exception) -> Response:
    refusal = typing.cast("Refusal", error)
    return _refusal(refusal.status, refusal.message, refusal.problems, refusal.replaced)


async def _http_error(_request: Request, error: Exception) -> Response:
    """A route the server does not have, or a method a route does not take."""
    refusal = typing.cast("HTTPException", error)
    return JSONResponse(
        {"error": refusal.detail},
        status_code=refusal.status_code,
        headers=refusal.headers,
    )


def _with_body(
    jobs: Jobs, handler: Callable[[JsonValue], Response]
) -> Callable[[Request], Awaitable[Response]]:
    """An endpoint that reads the body and hands its document to the handler."""

    async def endpoint(request: Request) -> Response:
        document = await _document(request)
        return await _operated(jobs, handler, document)

    return endpoint


async def _operated[**P](
    jobs: Jobs, handler: Callable[P, Response], *args: P.args, **kwargs: P.kwargs
) -> Response:
    """Run an operation in the thread pool, counted, unless the server is stopping.

    The server's stop waits for every operation it counts; one that would begin
    once the stop has begun is refused with 503.
    """
    with jobs.operation() as begun:
        if not begun:
            return _refusal(503, STOPPING)
        return await run_in_threadpool(handler, *args, **kwargs)


async def _document(request: Request) -> JsonValue:
    """The JSON document a request's body holds, read strictly.

    Raises:
        Refusal: The body is not taken (415, 413), the request ended before
            its body arrived (400), or it holds no JSON document or what JSON
            has no value for (400).
    """
    if not _json(request.headers):
        raise Refusal(415, JSON_ONLY)
    body = bytearray()
    try:
        async for chunk in request.stream():
            body += chunk
            if len(body) > LIMIT:
                raise Refusal(413, LARGE)
    except ClientDisconnect:
        raise Refusal(400, "the request ended before its body arrived") from None
    try:
        document: JsonValue = json.loads(
            body.decode(),
            parse_constant=refuse_constant,
            parse_float=_finite,
            object_pairs_hook=_unique,
        )
    except (ValueError, RecursionError):
        raise Refusal(400, "the request body is no JSON document") from None
    if _lone(document):
        raise Refusal(400, LONE)
    return document


def _json(headers: Mapping[str, str]) -> bool:
    """Whether a body is sent as ``application/json``, with any parameters."""
    kind = headers.get("content-type", "").partition(";")[0]
    return kind.strip().lower() == "application/json"


def _lone(document: JsonValue) -> bool:
    """Whether a text or a key of a document holds a lone surrogate.

    The reader makes the two escapes of a pair of surrogates one character, so
    a surrogate left is a lone one. The document is walked without recursion,
    however deep it is.
    """
    left: list[JsonValue] = [document]
    while left:
        value = left.pop()
        if isinstance(value, dict):
            left += value
            left += value.values()
        elif isinstance(value, list):
            left += value
        elif isinstance(value, str) and _SURROGATE.search(value):
            return True
    return False


def _finite(text: str) -> float:
    """A number of the body; one beyond a float's range is refused (400)."""
    number = float(text)
    if math.isinf(number):
        raise Refusal(400, BEYOND)
    return number


def _unique(pairs: list[tuple[str, JsonValue]]) -> dict[str, JsonValue]:
    """An object of the body; one that holds a key twice is refused (400)."""
    found = dict(pairs)
    if len(found) < len(pairs):
        raise Refusal(400, TWICE)
    return found


def _shaped[M: BaseModel](model: type[M], document: JsonValue) -> M:
    """A body's document as its model; another shape is refused (400)."""
    try:
        return model.model_validate(document)
    except ValidationError as error:
        raise Refusal(400, joined(error)) from None
