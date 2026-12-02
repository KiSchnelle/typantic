"""The build backend: the page built with npm before a source archive or a wheel."""

import importlib.util
import os
import subprocess
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
HOOKS = [
    "build_editable",
    "build_sdist",
    "build_wheel",
    "get_requires_for_build_editable",
    "get_requires_for_build_sdist",
    "get_requires_for_build_wheel",
    "prepare_metadata_for_build_editable",
    "prepare_metadata_for_build_wheel",
]


@pytest.fixture
def backend(monkeypatch, tmp_path):
    """``build_page.py`` over a stand-in uv_build, for a tree under ``tmp_path``.

    Each of uv_build's hooks answers its own name.
    """
    stand_in = types.ModuleType("uv_build")
    for name in HOOKS:
        setattr(stand_in, name, lambda *args, name=name, **keywords: name)
    monkeypatch.setitem(sys.modules, "uv_build", stand_in)
    spec = importlib.util.spec_from_file_location("build_page", ROOT / "build_page.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    (tmp_path / "web").mkdir()
    monkeypatch.setattr(module, "ROOT", tmp_path)
    monkeypatch.setattr(module, "WEB", tmp_path / "web")
    return module


def checkout(root, *, installed):
    """A checkout's ``web/``, with its packages installed or not."""
    (root / "web" / "package.json").write_text("{}", encoding="utf-8")
    (root / "web" / "package-lock.json").write_text("{}", encoding="utf-8")
    if installed:
        modules = root / "web" / "node_modules"
        modules.mkdir()
        (modules / ".package-lock.json").write_text("{}", encoding="utf-8")


def built(root):
    """The page as ``npm run build`` writes it into the package."""
    folder = root / "src" / "pkg" / "server" / "page"
    folder.mkdir(parents=True)
    (folder / "index.html").write_text("<head><!-- server --></head>", "utf-8")


@pytest.fixture
def npm(monkeypatch, tmp_path):
    """The npm stood in for: each run is recorded, and a build writes the page.

    ``npm["status"]`` is the status a run of the words in ``npm["failing"]``
    ends with; ``npm["writes"]`` whether ``npm run build`` writes the page.
    """
    held = {"runs": [], "failing": None, "status": 0, "writes": True}

    def run(words, *, cwd, check):
        held["runs"].append((words, cwd, check))
        if words[1:] == held["failing"]:
            return subprocess.CompletedProcess(words, held["status"])
        if words[1:] == ["run", "build"] and held["writes"]:
            built(tmp_path)
        return subprocess.CompletedProcess(words, 0)

    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr("shutil.which", lambda name: f"/usr/bin/{name}")
    return held


def test_a_checkout_s_page_is_built_with_its_packages_installed_first(
    backend, npm, tmp_path
):
    checkout(tmp_path, installed=False)

    backend._build_page()

    web = tmp_path / "web"
    assert npm["runs"] == [
        (["/usr/bin/npm", "ci"], web, False),
        (["/usr/bin/npm", "run", "build"], web, False),
    ]


def test_a_checkout_whose_packages_are_installed_runs_the_build_alone(
    backend, npm, tmp_path
):
    checkout(tmp_path, installed=True)

    backend._build_page()

    assert [words[1:] for words, _, _ in npm["runs"]] == [["run", "build"]]


def test_a_stale_node_modules_runs_npm_ci_again(backend, npm, tmp_path):
    checkout(tmp_path, installed=True)
    lock = tmp_path / "web" / "package-lock.json"
    stamp = tmp_path / "web" / "node_modules" / ".package-lock.json"
    os.utime(stamp, (100, 100))
    os.utime(lock, (200, 200))

    backend._build_page()

    assert [words[1:] for words, _, _ in npm["runs"]] == [["ci"], ["run", "build"]]


def test_an_incomplete_node_modules_runs_npm_ci_again(backend, npm, tmp_path):
    checkout(tmp_path, installed=True)
    (tmp_path / "web" / "node_modules" / ".package-lock.json").unlink()

    backend._build_page()

    assert [words[1:] for words, _, _ in npm["runs"]] == [["ci"], ["run", "build"]]


def test_installed_packages_without_a_lockfile_skip_npm_ci(backend, npm, tmp_path):
    checkout(tmp_path, installed=True)
    (tmp_path / "web" / "package-lock.json").unlink()

    backend._build_page()

    assert [words[1:] for words, _, _ in npm["runs"]] == [["run", "build"]]


def test_npm_not_found_stops_the_build(backend, npm, monkeypatch, tmp_path):
    checkout(tmp_path, installed=True)
    monkeypatch.setattr("shutil.which", lambda name: None)

    with pytest.raises(SystemExit) as stopped:
        backend._build_page()

    said = "the package's page is built with npm, which is not found"
    assert str(stopped.value) == said
    assert npm["runs"] == []


@pytest.mark.parametrize(
    ("installed", "failing", "said"),
    [
        (False, ["ci"], "npm ci failed in web/ (status 1)"),
        (True, ["run", "build"], "npm run build failed in web/ (status 1)"),
    ],
)
def test_npm_failing_stops_the_build(  # noqa: PLR0917
    backend, npm, tmp_path, installed, failing, said
):
    checkout(tmp_path, installed=installed)
    npm["failing"] = failing
    npm["status"] = 1

    with pytest.raises(SystemExit) as stopped:
        backend._build_page()

    assert str(stopped.value) == said
    assert npm["runs"][-1][0][1:] == failing


@pytest.mark.parametrize("from_a_checkout", [True, False])
def test_no_page_written_stops_the_build(backend, npm, tmp_path, from_a_checkout):
    if from_a_checkout:
        checkout(tmp_path, installed=True)
    npm["writes"] = False

    with pytest.raises(SystemExit) as stopped:
        backend._build_page()

    said = "the package's page is not built: run npm run build in web/"
    assert str(stopped.value) == said


@pytest.mark.parametrize("hook", ["build_sdist", "build_wheel"])
def test_a_checkout_s_page_is_built_before_uv_build_builds(
    backend, npm, monkeypatch, tmp_path, hook
):
    checkout(tmp_path, installed=True)
    # uv_build answers what npm has run by the time it is asked.
    monkeypatch.setattr(
        backend, f"_{hook}", lambda *_: [words[1:] for words, _, _ in npm["runs"]]
    )

    assert getattr(backend, hook)(str(tmp_path / "dist")) == [["run", "build"]]


@pytest.mark.parametrize("hook", ["build_sdist", "build_wheel"])
def test_a_source_archive_s_page_is_packed_and_runs_no_npm(
    backend, npm, tmp_path, hook
):
    built(tmp_path)

    assert getattr(backend, hook)(str(tmp_path / "dist")) == hook
    assert npm["runs"] == []


def test_an_editable_install_is_uv_build_s_own(backend):
    assert backend.build_editable is sys.modules["uv_build"].build_editable
