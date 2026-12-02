"""The package's console script, which starts the server, and what it needs."""

import re
import tomllib
from pathlib import Path

from typantic import _names

PYPROJECT = Path(__file__).parents[2] / "pyproject.toml"


def project():
    return tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))["project"]


def test_the_console_script_is_named_script_and_runs_the_server_app():
    assert project()["scripts"] == {
        _names.SCRIPT: f"{_names.PACKAGE}.server:app.main",
    }


def test_the_package_needs_the_server_s_packages_and_has_no_extra():
    names = [re.split(r"[<>=!~ ]", line)[0] for line in project()["dependencies"]]

    assert names == ["anyio", "pydantic", "pyyaml", "starlette", "uvicorn"]
    assert "optional-dependencies" not in project()
