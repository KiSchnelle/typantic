"""The package's build backend: uv_build, with the page built first.

Before a source archive or a wheel is built, the page is built from ``web/``
where its ``package.json`` is there (a checkout): ``npm ci`` where its packages
are not installed, then ``npm run build``, which writes the page into the
package. A source archive holds the built page and of ``web/`` only the
licences, so a wheel made from it runs no npm. Either build stops with a
sentence where npm is missing or no page was built. An editable install is
uv_build's own and runs no npm.
"""

import shutil
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path

from uv_build import (
    build_editable,
    get_requires_for_build_editable,
    get_requires_for_build_sdist,
    get_requires_for_build_wheel,
    prepare_metadata_for_build_editable,
    prepare_metadata_for_build_wheel,
)
from uv_build import build_sdist as _build_sdist
from uv_build import build_wheel as _build_wheel

__all__ = [
    "build_editable",
    "build_sdist",
    "build_wheel",
    "get_requires_for_build_editable",
    "get_requires_for_build_sdist",
    "get_requires_for_build_wheel",
    "prepare_metadata_for_build_editable",
    "prepare_metadata_for_build_wheel",
]

ROOT = Path(__file__).parent
WEB = ROOT / "web"


def build_sdist(
    sdist_directory: str, config_settings: Mapping[str, object] | None = None
) -> str:
    """PEP 517's ``build_sdist``: the page is built, then uv_build's."""
    _build_page()
    return _build_sdist(sdist_directory, config_settings)


def build_wheel(
    wheel_directory: str,
    config_settings: Mapping[str, object] | None = None,
    metadata_directory: str | None = None,
) -> str:
    """PEP 517's ``build_wheel``: the page is built, then uv_build's."""
    _build_page()
    return _build_wheel(wheel_directory, config_settings, metadata_directory)


def _build_page() -> None:
    """Build the page from ``web/`` where it is there; stop where none is built."""
    if (WEB / "package.json").is_file():
        npm = shutil.which("npm")
        if npm is None:
            sys.exit("the package's page is built with npm, which is not found")
        if not _installed():
            _npm(npm, "ci")
        _npm(npm, "run", "build")
    if not any(ROOT.glob("src/*/server/page/index.html")):
        sys.exit("the package's page is not built: run npm run build in web/")


def _installed() -> bool:
    """Whether ``web/node_modules`` is up to date with ``package-lock.json``."""
    stamp = WEB / "node_modules" / ".package-lock.json"
    if not stamp.is_file():
        return False
    lock = WEB / "package-lock.json"
    return not lock.is_file() or stamp.stat().st_mtime_ns >= lock.stat().st_mtime_ns


def _npm(npm: str, *words: str) -> None:
    """Run npm in ``web/``; stop where it fails."""
    done = subprocess.run([npm, *words], cwd=WEB, check=False)  # noqa: S603 - npm, found on PATH
    if done.returncode != 0:
        sys.exit(f"npm {' '.join(words)} failed in web/ (status {done.returncode})")
