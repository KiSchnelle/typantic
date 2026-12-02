"""The server: the installed tools and their jobs, for a browser and AI programs.

The server is an app made with the package itself, with the command ``serve``,
the group ``ai``, whose commands add, list and remove the AI programs that may
use the server, and the command ``mcp``, which an AI program starts to reach
the running server; ``app.main`` is the target of the console script
``SCRIPT``. This module imports nothing beyond the standard library, pydantic
and the package, and no other module of the server, so that its command line
loads neither starlette nor uvicorn and ``ai_tools`` is read without the rest of the
server; each command's function is imported only to run it.
"""

import re
from pathlib import Path
from typing import Annotated, Final

from pydantic import AfterValidator, BaseModel, Field
from pydantic_core import PydanticCustomError

from .._names import PACKAGE, SCRIPT, STORE
from ..app import App
from ..markers import Hint

CALLER: Final = r"^[A-Za-z0-9_][A-Za-z0-9_-]{0,63}$"
"""A caller's name: who asks, where it is not the person at the page.

It does not start with ``-``, so that the line ``ai add`` prints for it, in
which it follows ``mcp``, is not read as an option."""

STORED: Final = "The folder of the server's projects and jobs."
"""How the store's setting is described, in every command of the server."""

NAMED: Final = (
    "The AI program's name: 1 to 64 letters, digits, '_' or '-', not starting with '-'."
)
"""How an AI program's name is described."""

NAME_SHAPE: Final = (
    "an AI program's name is 1 to 64 letters, digits, '_' or '-', and does not "
    "start with '-'"
)
"""Why ``ai add`` refuses a name of another shape."""

HIGHEST: Final = 1_000_000
"""The highest each of an AI program's two limits may be, wherever it is given.

The page reads a limit as a browser's number, which holds every whole number up
to it exactly and writes it back in its digits."""


def _ai_name(name: str) -> str:
    """A name ``ai add`` takes: one that ``CALLER`` matches whole.

    Raises:
        PydanticCustomError: It does not, with ``NAME_SHAPE``.
    """
    if re.fullmatch(CALLER, name) is None:
        kind = "ai_name"
        raise PydanticCustomError(kind, NAME_SHAPE)
    return name


class Serve(BaseModel):
    """Serve the installed tools and their jobs to a browser and to AI programs."""

    store: Annotated[Path, Field(description=STORED)] = Path(f"~/{STORE}")
    port: Annotated[
        int | None,
        Field(
            ge=1,
            le=65535,
            description="The port on 127.0.0.1; by default the one the store "
            "used last, else a free one from 61000 to 65535.",
        ),
    ] = None


class AiAdd(BaseModel):
    """Add an AI program by name, with its two limits."""

    store: Annotated[Path, Field(description=STORED)] = Path(f"~/{STORE}")
    name: Annotated[
        str,
        AfterValidator(_ai_name),
        Field(description=NAMED),
        Hint(positional=True),
    ]
    per_minute: Annotated[
        int,
        Field(
            ge=1,
            le=HIGHEST,
            description="The most jobs it launches in any 60 seconds.",
        ),
    ] = 6
    at_once: Annotated[
        int,
        Field(
            ge=1, le=HIGHEST, description="The most of its jobs that have not ended."
        ),
    ] = 4


class AiList(BaseModel):
    """List the AI programs, their limits, and when each last launched a job."""

    store: Annotated[Path, Field(description=STORED)] = Path(f"~/{STORE}")


class AiRemove(BaseModel):
    """Remove an AI program by name; its jobs go on."""

    store: Annotated[Path, Field(description=STORED)] = Path(f"~/{STORE}")
    name: Annotated[str, Field(description=NAMED), Hint(positional=True)]


class Mcp(BaseModel):
    """What an AI program starts to reach the running server."""

    name: Annotated[
        str,
        Hint(positional=True),
        Field(description="The AI program's name, as ai add was given it."),
    ]
    store: Annotated[Path, Field(description=STORED)] = Path(f"~/{STORE}")


app = App(
    SCRIPT,
    help="Serve the installed tools and their jobs.",
    groups={"ai": "Add, list and remove the AI programs that may use the server."},
)
app.add(Serve, f"{PACKAGE}.server.serve:serve", name="serve")
app.add(AiAdd, f"{PACKAGE}.server.ai:add_command", name="ai add")
app.add(AiList, f"{PACKAGE}.server.ai:list_command", name="ai list")
app.add(AiRemove, f"{PACKAGE}.server.ai:remove_command", name="ai remove")
app.add(Mcp, f"{PACKAGE}.server.mcp_line:run", name="mcp")
