"""The page: its files, built into the package, served at the server's address.

``GET /`` answers the built ``index.html`` with what the server knows written
into its slot: the browser tab's title and icon, and one data block that names
the package, its version, the machine, the brand and the server's port, and
says what an AI program does and may not.
``GET /assets/{name}`` answers a file the build wrote. Neither needs the cookie:
they hold nothing of the person's.
"""

import base64
import html
import json
from pathlib import Path
from typing import Final

from starlette.exceptions import HTTPException
from starlette.responses import FileResponse, HTMLResponse, PlainTextResponse, Response

from .._names import APPS_GROUP
from .ai_tools import ABLE
from .answers import PageData
from .brand import Branding

PAGE: Final = Path(__file__).parent / "page"
"""The folder the page is built into, by ``npm run build`` in ``web/``."""

SLOT: Final = "<!-- server -->"
"""What the server replaces in ``index.html``."""

NOT_BUILT: Final = "The page is not built: run npm ci and npm run build in web/."
"""What ``GET /`` answers where the page is not built: an editable install."""

POLICY: Final = (
    "default-src 'self'; img-src 'self' data:; object-src 'none'; "
    "base-uri 'none'; frame-ancestors 'none'; form-action 'none'"
)
"""The page's policy: no script of another address, and none written in it."""

PAGE_HEADERS: Final = {
    "Content-Security-Policy": POLICY,
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cache-Control": "no-cache",
}
"""The headers of ``GET /``."""

ASSET_HEADERS: Final = {
    "Cache-Control": "max-age=31536000, immutable",
    "X-Content-Type-Options": "nosniff",
}
"""The headers of a file of the built page, whose name holds a hash of it."""

TYPES: Final = {
    ".js": "text/javascript",
    ".css": "text/css",
    ".woff2": "font/woff2",
    ".svg": "image/svg+xml",
}
"""The type of each kind of file the build writes."""

MARK: Final = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
    "<style>@media (prefers-color-scheme:dark){circle{fill:#22d3ee}"
    "g{stroke:#0b0f14}}</style>"
    '<circle cx="32" cy="32" r="30" fill="#0891b2"/>'
    '<g fill="none" stroke="#ffffff" stroke-width="7" stroke-linecap="round" '
    'stroke-linejoin="round"><path d="M27 13V41A8 8 0 0 0 35 49H40"/>'
    '<path d="M16 25H45"/><path d="M39 18.5L45.5 25L39 31.5"/></g></svg>'
)
"""The package's own mark, the header's and the browser tab's where no brand has one.

It is drawn for a light ground, and its style takes the colours for a dark one
where the page is dark: shown as an image, its ``prefers-color-scheme`` answers
the page's ``color-scheme``, which the side bar's Theme sets.
"""


def shown(
    name: str, version: str, machine: str, branding: Branding, port: int
) -> PageData:
    """What the page is told of a package and version on a machine, a brand, a port."""
    return {
        "name": name,
        "version": version,
        "group": APPS_GROUP,
        "machine": machine,
        "brand": branding.brand,
        "mark": branding.mark or _mark(),
        "port": port,
        "ai_able": list(ABLE),
    }


def index(folder: Path, data: PageData) -> Response:
    """``index.html`` with its slot filled, or 404 where the page is not built."""
    try:
        text = (folder / "index.html").read_text(encoding="utf-8")
    except FileNotFoundError:
        return PlainTextResponse(NOT_BUILT, status_code=404)
    named = data["name"] if data["brand"] is None else data["brand"]["name"]
    title = f"{named} · {data['machine']}"
    filled = (
        f"<title>{html.escape(title)}</title>"
        f'<link rel="icon" href="{html.escape(data["mark"])}">'
        f'<script type="application/json" id="page">{_block(data)}</script>'
    )
    return HTMLResponse(text.replace(SLOT, filled, 1), headers=PAGE_HEADERS)


def asset(folder: Path, name: str) -> Response:
    """A file of the built page's ``assets/``; any other name is 404.

    Raises:
        HTTPException: No such file there (404), a name of a path included.
    """
    path = folder / "assets" / name
    if Path(name).name != name or not path.is_file():
        raise HTTPException(404)
    kind = TYPES.get(path.suffix, "application/octet-stream")
    return FileResponse(path, media_type=kind, headers=ASSET_HEADERS)


def _block(data: PageData) -> str:
    """The data as JSON that holds no ``<``, ``>`` or ``&``, which end a script."""
    text = json.dumps(data, ensure_ascii=False)
    return text.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def _mark() -> str:
    """The package's own mark as a ``data:`` address."""
    encoded = base64.b64encode(MARK.encode()).decode()
    return f"data:image/svg+xml;base64,{encoded}"
