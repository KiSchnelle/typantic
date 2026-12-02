"""The page at the server's address: its index, its files, without the cookie."""

import base64
import html
import json
import re
from importlib import metadata
from pathlib import Path

import pytest
from pydantic import TypeAdapter
from starlette.exceptions import HTTPException
from starlette.testclient import TestClient

from typantic import _names
from typantic.server.ai import able_lines
from typantic.server.ai_calls import Calls
from typantic.server.ai_tools import ABLE
from typantic.server.answers import PageData
from typantic.server.brand import Branding
from typantic.server.http import EXPIRED, NO_BRAND, STOPPING, application
from typantic.server.jobs import Jobs
from typantic.server.page import (
    ASSET_HEADERS,
    MARK,
    NOT_BUILT,
    POLICY,
    SLOT,
    TYPES,
    asset,
)
from typantic.server.store import Store
from typantic.server.tools import Tools

TOKEN = "vQ3kT9xLr2mWb7nY0sPq4Hc8"
SECRET = bytes(range(32))
"""The secret of the start the application is made for."""
NAME = f"{_names.PACKAGE}_3f1c9a0b5e27"
HOST = "login1.cluster.example"
WEB = Path(__file__).parents[2] / "web"
INDEX = f"""<!doctype html>
<html lang="en">
  <head>
    <meta charset="UTF-8" />
    {SLOT}
    <script type="module" crossorigin src="/assets/index-BvzOWTqH.js"></script>
  </head>
  <body><div id="root"></div></body>
</html>
"""
SCRIPT = b"console.log('the page')\n"


@pytest.fixture(scope="module")
def tools():
    return Tools()


@pytest.fixture
def store(tmp_path):
    made = Store(tmp_path / "store")
    made.projects.mkdir(parents=True)
    made.jobs.mkdir()
    return made


@pytest.fixture
def page(tmp_path):
    """A built page: its index with the slot, and its files."""
    folder = tmp_path / "page"
    (folder / "assets" / "nested").mkdir(parents=True)
    (folder / "index.html").write_text(INDEX, encoding="utf-8")
    (folder / "assets" / "index-BvzOWTqH.js").write_bytes(SCRIPT)
    (folder / "assets" / "index-nkAqg09b.css").write_bytes(b"body{}")
    (folder / "assets" / "inter-latin-400-normal-Cx1.woff2").write_bytes(b"wOF2")
    (folder / "assets" / "mark.svg").write_bytes(b"<svg/>")
    (folder / "assets" / "notes.txt").write_bytes(b"text")
    return folder


def made(
    tools, store, page, machine=HOST, *, halted=False, branding=NO_BRAND, port=8800
):
    jobs = Jobs(store, tools, every=None)
    if halted:
        jobs.halt()
    return application(
        tools,
        store,
        jobs,
        calls=Calls(tools, store, jobs, port=port),
        secret=SECRET,
        token=TOKEN,
        cookie=NAME,
        machine=machine,
        branding=branding,
        page=page,
    )


BASE = "http://127.0.0.1:8800"


@pytest.fixture
def client(tools, store, page):
    with TestClient(made(tools, store, page), base_url=BASE) as opened:
        yield opened


def block(answer):
    """The data block the server wrote into the page, as text and as data."""
    found = re.search(
        r'<script type="application/json" id="page">(.*?)</script>', answer.text
    )
    assert found is not None
    return found[1], json.loads(found[1])


def test_the_root_answers_the_page_without_the_cookie(client):
    answer = client.get("/")

    assert answer.status_code == 200
    assert answer.headers["content-type"] == "text/html; charset=utf-8"
    assert SLOT not in answer.text
    assert '<script type="module" crossorigin src="/assets/' in answer.text


def test_the_page_carries_its_policy_its_opener_policy_and_no_cache(client):
    answer = client.get("/")

    assert answer.headers["content-security-policy"] == (
        "default-src 'self'; img-src 'self' data:; object-src 'none'; "
        "base-uri 'none'; frame-ancestors 'none'; form-action 'none'"
    )
    assert answer.headers["content-security-policy"] == POLICY
    assert answer.headers["cross-origin-opener-policy"] == "same-origin"
    assert answer.headers.get_list("cache-control") == ["no-cache"]


def test_the_page_is_told_the_package_its_version_and_the_machine(client):
    answer = client.get("/")

    _, data = block(answer)
    mark = f"data:image/svg+xml;base64,{base64.b64encode(MARK.encode()).decode()}"
    assert data == {
        "name": _names.PACKAGE,
        "version": metadata.version(_names.PACKAGE),
        "group": _names.APPS_GROUP,
        "machine": HOST,
        "brand": None,
        "mark": mark,
        "port": 8800,
        "ai_able": list(ABLE),
    }
    assert TypeAdapter(PageData).validate_python(data, strict=True) == data
    title = f"<title>{_names.PACKAGE} · {HOST}</title>"
    assert title in answer.text
    assert f'<link rel="icon" href="{mark}">' in answer.text


def test_the_page_is_told_what_an_ai_program_does_as_ai_add_prints_it(client):
    _, data = block(client.get("/"))
    printed = able_lines()

    first, second = data["ai_able"]
    at = printed.index(next(line for line in printed if second.startswith(line)))
    assert (" ".join(printed[:at]), " ".join(printed[at:])) == (first, second)
    assert max(len(line) for line in printed) <= 79


def test_the_page_is_told_the_server_s_own_port_without_the_cookie(tools, store, page):
    with TestClient(made(tools, store, page, port=8813), base_url=BASE) as opened:
        _, data = block(opened.get("/"))

    assert data["port"] == 8813


def test_a_brand_names_the_page_and_its_tab_and_gives_its_mark(tools, store, page):
    mark = "data:image/svg+xml;base64,PHN2Zy8+"
    branding = Branding({"name": "Acme", "accent": "#0F766E"}, mark, [])
    with TestClient(
        made(tools, store, page, branding=branding), base_url=BASE
    ) as opened:
        answer = opened.get("/")

    _, data = block(answer)
    assert (data["name"], data["brand"], data["mark"]) == (
        _names.PACKAGE,
        {"name": "Acme", "accent": "#0F766E"},
        mark,
    )
    assert f"<title>Acme · {HOST}</title>" in answer.text
    assert f'<link rel="icon" href="{mark}">' in answer.text


def test_a_brand_without_a_mark_has_the_package_s_own(tools, store, page):
    branding = Branding({"name": "Acme", "accent": None}, None, [])
    with TestClient(
        made(tools, store, page, branding=branding), base_url=BASE
    ) as opened:
        _, data = block(opened.get("/"))

    assert data["mark"].endswith(base64.b64encode(MARK.encode()).decode())


def test_the_package_s_own_mark_is_an_svg_for_a_light_and_a_dark_ground():
    light, dark = MARK.split("</style>")[1], MARK.split("</style>")[0]

    assert MARK.startswith('<svg xmlns="http://www.w3.org/2000/svg"')
    assert ('fill="#0891b2"' in light, 'stroke="#ffffff"' in light) == (True, True)
    assert "@media (prefers-color-scheme:dark)" in dark
    assert ("fill:#22d3ee" in dark, "stroke:#0b0f14" in dark) == (True, True)


def test_the_data_block_and_the_title_hold_no_markup_of_a_machine_s_name(
    tools, store, page
):
    machine = "a</script><script>alert(1)</script>&<!--"
    with TestClient(made(tools, store, page, machine), base_url=BASE) as opened:
        answer = opened.get("/")

    text, data = block(answer)
    assert data["machine"] == machine
    assert not set("<>&") & set(text)
    assert f"<title>{html.escape(f'{_names.PACKAGE} · {machine}')}</title>" in (
        answer.text
    )
    assert answer.text.count("<script") == 2


def test_the_page_is_read_at_each_request(client, page):
    (page / "index.html").write_text(f"<head>{SLOT}</head>", encoding="utf-8")

    answer = client.get("/")

    assert answer.text.startswith("<head><title>")


def test_a_head_of_the_root_answers_the_headers_alone(client):
    answer = client.head("/")

    assert answer.status_code == 200
    assert answer.headers["cross-origin-opener-policy"] == "same-origin"
    assert answer.content == b""


def test_without_a_built_page_the_root_says_so_in_plain_text(tools, store, tmp_path):
    with TestClient(made(tools, store, tmp_path / "none"), base_url=BASE) as opened:
        answer = opened.get("/")

    assert (answer.status_code, answer.text) == (404, NOT_BUILT)
    assert NOT_BUILT == "The page is not built: run npm ci and npm run build in web/."
    assert answer.headers["content-type"] == "text/plain; charset=utf-8"


@pytest.mark.parametrize(
    ("name", "kind"),
    [
        ("index-BvzOWTqH.js", "text/javascript; charset=utf-8"),
        ("index-nkAqg09b.css", "text/css; charset=utf-8"),
        ("inter-latin-400-normal-Cx1.woff2", "font/woff2"),
        ("mark.svg", "image/svg+xml"),
        ("notes.txt", "application/octet-stream"),
    ],
)
def test_a_file_of_the_page_is_served_without_the_cookie_and_kept(
    client, page, name, kind
):
    answer = client.get(f"/assets/{name}")

    assert answer.status_code == 200
    assert answer.content == (page / "assets" / name).read_bytes()
    assert answer.headers["content-type"] == kind
    assert answer.headers["cache-control"] == "max-age=31536000, immutable"
    assert answer.headers["x-content-type-options"] == "nosniff"
    assert {key.lower(): value for key, value in ASSET_HEADERS.items()}.items() <= (
        answer.headers.items()
    )


def test_each_kind_of_file_the_build_writes_has_its_type():
    assert TYPES == {
        ".js": "text/javascript",
        ".css": "text/css",
        ".woff2": "font/woff2",
        ".svg": "image/svg+xml",
    }


def test_a_head_of_a_file_of_the_page_answers_its_headers(client):
    answer = client.head("/assets/index-BvzOWTqH.js")

    assert answer.status_code == 200
    assert answer.headers["content-length"] == str(len(SCRIPT))


@pytest.mark.parametrize(
    "route",
    [
        "/assets/missing.js",
        "/assets/nested",
        "/assets/%2E%2E",
        "/assets/..%2Findex.html",
        "/assets/a%00b",
        "/assets/",
    ],
)
def test_any_other_name_is_not_found(client, route):
    answer = client.get(route)

    assert answer.status_code == 404
    assert "cache-control" not in answer.headers


@pytest.mark.parametrize("route", ["/index.html", "/assets", "/page/index.html"])
def test_no_other_path_is_let_in_without_the_cookie(client, route):
    answer = client.get(route)

    assert (answer.status_code, answer.json()) == (401, {"error": EXPIRED})


def test_without_the_cookie_every_route_under_api_is_still_refused(client):
    answer = client.get("/api/tools")

    assert (answer.status_code, answer.json()) == (401, {"error": EXPIRED})


@pytest.mark.parametrize("route", ["/", "/assets/index-BvzOWTqH.js", "/login"])
def test_a_server_that_stops_answers_the_page_503_as_it_answers_login(
    tools, store, page, route
):
    with TestClient(made(tools, store, page, halted=True), base_url=BASE) as stopping:
        answer = stopping.get(route)

    assert (answer.status_code, answer.json()) == (503, {"error": STOPPING})


def test_the_page_s_source_holds_the_slot_once():
    assert (WEB / "index.html").read_text(encoding="utf-8").count(SLOT) == 1


@pytest.mark.parametrize("name", ["..", ".", "nested", "", "a\x00b", "../index.html"])
def test_a_name_that_is_no_file_of_the_page_s_files_is_not_found(page, name):
    with pytest.raises(HTTPException) as refused:
        asset(page, name)

    assert refused.value.status_code == 404


@pytest.mark.parametrize(
    "word",
    [
        "dangerouslySetInnerHTML",
        "innerHTML",
        "outerHTML",
        "insertAdjacentHTML",
        "createObjectURL",
    ],
)
def test_the_page_s_source_writes_no_text_as_markup_and_makes_no_blob(word):
    sources = sorted((WEB / "src").rglob("*.ts*"))
    using = [path.name for path in sources if word in path.read_text("utf-8")]

    assert sources
    assert using == []
