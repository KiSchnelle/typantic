"""The tools the server's tests run, from a small project in tests/toolbox.

imgtool resizes images, waits, fails and uploads; formtool has a large command,
train, for the page's form, a destructive one, clear out, report, which writes a
log of a given size, fill, which writes pictures and files for the page's folder
browser, and a command for each kind of setting the form shows.
"""

import collections
import io
import json
import os
import subprocess
import sys
import time

import formtool
import imgtool
import pytest

from typantic import _names
from typantic.app import registry
from typantic.console import invoke
from typantic.description import describe
from typantic.server.tools import Tools, check


def run(argv, **given):
    return invoke(registry(imgtool.app), argv, **given)


@pytest.fixture
def images(tmp_path):
    folder = tmp_path / "images"
    folder.mkdir()
    for name in ["b.png", "a.png", "notes.txt"]:
        (folder / name).write_bytes(b"")
    return folder


def test_a_command_line_of_a_tool_loads_nothing_of_the_server():
    prefixes = (f"{_names.PACKAGE}.server", "starlette", "uvicorn")
    code = (
        "import sys\n"
        "import imgtool\n"
        "try:\n"
        "    imgtool.app.main(['resize', '--help'])\n"
        "finally:\n"
        f"    prefixes = {prefixes!r}\n"
        "    print(sorted(n for n in sys.modules if n.startswith(prefixes)))\n"
    )

    done = subprocess.run(  # noqa: S603 - the interpreter running these tests
        [sys.executable, "-I", "-c", code],
        capture_output=True,
        check=False,
        text=True,
    )

    assert done.returncode == 0, done.stderr
    assert "--folder" in done.stdout
    assert done.stdout.splitlines()[-1] == "[]"


def test_the_tool_has_its_four_commands_and_its_version():
    held = registry(imgtool.app)

    assert held.version == "1.2"
    assert {command.words: command.marks for command in held.commands} == {
        ("resize",): frozenset(),
        ("wait",): frozenset({"service"}),
        ("fail",): frozenset(),
        ("upload",): frozenset(),
    }


def test_resize_prints_a_line_per_image_writes_a_file_for_each_and_returns_a_count(
    images, tmp_path, capsys
):
    out = tmp_path / "out"

    done = run(
        ["resize", "--folder", str(images), "--out", str(out), "--width", "1024"]
    )

    assert done.exit_code == 0, done.stderr
    assert capsys.readouterr().out == "a.png: 1024 px wide\nb.png: 1024 px wide\n"
    assert json.loads(done.stdout) == {"images": 2}
    assert sorted(path.name for path in out.iterdir()) == ["a.png.txt", "b.png.txt"]
    assert (out / "a.png.txt").read_text(encoding="utf-8") == "a.png: 1024 px wide\n"


def test_wait_prints_a_line_a_second_until_the_time_is_up(capsys):
    done = run(["wait", "--seconds", "0.05"])

    assert done.exit_code == 0, done.stderr
    assert capsys.readouterr().out == "waited 0 s\n"


def test_fail_raises_its_message():
    done = run(["fail", "--message", "no space left"])

    assert done.exit_code == 1
    assert "RuntimeError: no space left" in done.stderr


def test_upload_reads_its_token_from_its_variable(images, capsys):
    done = run(["upload", "--folder", str(images)], env={"IMGTOOL_TOKEN": "t0k3n"})

    assert done.exit_code == 0, done.stderr
    assert capsys.readouterr().out == "a.png: uploaded\nb.png: uploaded\n"


def test_upload_without_its_token_is_refused(images):
    done = run(["upload", "--folder", str(images)])

    assert done.exit_code == 2
    assert "IMGTOOL_TOKEN" in done.stderr


def test_formtool_has_its_thirteen_commands_and_its_version():
    held = registry(formtool.app)

    assert held.version == "0.1"
    assert {command.words: command.marks for command in held.commands} == {
        ("train",): frozenset(),
        ("clear", "out"): frozenset({"destructive"}),
        ("report",): frozenset(),
        ("fill",): frozenset(),
        ("export",): frozenset(),
        ("pack",): frozenset(),
        ("draw",): frozenset(),
        ("connect",): frozenset(),
        ("send",): frozenset(),
        ("fetch",): frozenset(),
        ("order",): frozenset(),
        ("tune",): frozenset({"file_only"}),
        ("total",): frozenset(),
    }


@pytest.fixture
def cluttered(tmp_path):
    folder = tmp_path / "clutter"
    (folder / "inner").mkdir(parents=True)
    (folder / "inner" / "kept.txt").write_text("kept\n", encoding="utf-8")
    for name, days in [("new.txt", 1), ("old.txt", 40), ("older.txt", 400)]:
        file = folder / name
        file.write_text(f"{name}\n", encoding="utf-8")
        when = time.time() - days * formtool.DAY
        os.utime(file, (when, when))
    (tmp_path / "outside.txt").write_text("outside\n", encoding="utf-8")
    (folder / "link.txt").symlink_to(tmp_path / "outside.txt")
    return folder


def test_clear_out_deletes_every_file_of_its_folder_and_no_folder_or_link(
    cluttered, capsys
):
    done = invoke(registry(formtool.app), ["clear", "out", "--folder", str(cluttered)])

    assert done.exit_code == 0, done.stderr
    assert capsys.readouterr().out == (
        "deleting new.txt\ndeleting old.txt\ndeleting older.txt\n"
    )
    assert json.loads(done.stdout) == {"files": 3}
    assert sorted(path.name for path in cluttered.iterdir()) == ["inner", "link.txt"]
    assert (cluttered / "inner" / "kept.txt").is_file()
    assert (cluttered.parent / "outside.txt").is_file()


def test_clear_out_refuses_a_relative_folder_and_deletes_nothing(
    cluttered, monkeypatch, capsys
):
    monkeypatch.chdir(cluttered)

    done = invoke(registry(formtool.app), ["clear", "out", "--folder", "."])

    assert done.exit_code == 2
    assert "a relative folder is read from where the command runs" in done.stderr
    assert capsys.readouterr().out == ""
    assert sorted(path.name for path in cluttered.iterdir()) == [
        "inner",
        "link.txt",
        "new.txt",
        "old.txt",
        "older.txt",
    ]


def test_clear_out_of_the_older_files_keeps_those_younger_than_its_days(cluttered):
    argv = ["clear", "out", "--folder", str(cluttered), "--mode", "older"]

    done = invoke(registry(formtool.app), [*argv, "--days", "100"])

    assert done.exit_code == 0, done.stderr
    assert json.loads(done.stdout) == {"files": 1}
    assert sorted(path.name for path in cluttered.iterdir()) == [
        "inner",
        "link.txt",
        "new.txt",
        "old.txt",
    ]


def test_clear_out_drops_its_days_with_a_notice_unless_it_clears_the_older_files(
    cluttered,
):
    [tool] = [tool for tool in Tools().read() if tool.name == "formtool"]
    given = {"folder": str(cluttered), "days": 3}

    checked = check(tool.program, ["clear", "out"], given)

    assert checked == {
        "ok": True,
        "notices": [
            {
                "path": ["days"],
                "control": ["mode"],
                "message": (
                    'days is dropped: it counts only when mode is "older", and mode '
                    'is "all"'
                ),
            }
        ],
    }
    older = check(tool.program, ["clear", "out"], {**given, "mode": "older"})
    assert older == {"ok": True, "notices": []}


def test_report_writes_lines_of_its_size_naming_a_warning_and_an_error(capsys):
    done = invoke(registry(formtool.app), ["report", "--size", "12850"])

    assert done.exit_code == 0, done.stderr
    written = capsys.readouterr().out
    lines = written.splitlines(keepends=True)
    assert len(written.encode()) == 12850
    assert [len(line) for line in lines] == [64] * 200 + [50]
    assert [line for line in lines if "WARNING" in line] == [
        "line 000200 WARNING: a value was rounded".ljust(63, ".") + "\n",
    ]
    assert lines[99:102] == [
        "line 000100 ERROR: a value could not be read".ljust(63, ".") + "\n",
        "  it is left out".ljust(63, ".") + "\n",
        "line 000102".ljust(63, ".") + "\n",
    ]
    assert json.loads(done.stdout) == {
        "lines": 201,
        "bytes": 12850,
        "counts": {"warnings": 1, "errors": 1},
    }


def test_fill_writes_pictures_and_files_of_each_kind_inside_its_folder(tmp_path):
    out = tmp_path / "out"
    argv = ["fill", "--out", str(out), "--pictures", "3", "--large", "3000"]

    done = invoke(registry(formtool.app), [*argv, "--long", "100"])

    assert done.exit_code == 0, done.stderr
    assert json.loads(done.stdout) == {"files": 11}
    written = sorted(str(path.relative_to(tmp_path)) for path in tmp_path.rglob("*"))
    assert written == [
        "out",
        "out/data.bin",
        "out/drawing.svg",
        "out/long.txt",
        "out/notes.txt",
        "out/page.html",
        "out/panorama.png",
        "out/script.js",
        "out/sub",
        "out/sub/deeper",
        "out/sub/deeper/deepest",
        "out/sub/deeper/deepest/notes.txt",
        "out/sub/photo_0001.png",
        "out/sub/photo_0002.png",
        "out/sub/photo_0003.png",
    ]
    for name in ["sub/photo_0001.png", "panorama.png"]:
        assert (out / name).read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    assert (out / "sub" / "photo_0001.png").stat().st_size < 200
    assert 3000 < (out / "panorama.png").stat().st_size < 4000
    assert 100 < (out / "long.txt").stat().st_size < 200
    for name in ["drawing.svg", "page.html"]:
        held = (out / name).read_text(encoding="utf-8")
        assert f'<script>document.title = "{name} ran its script";' in held


def test_fill_writes_a_picture_and_a_text_over_the_page_s_bounds_by_default():
    settings = formtool.Fill()

    assert settings.pictures > 500
    assert settings.large > 2 * 1024 * 1024
    assert settings.long > 1024 * 1024


def test_a_report_of_no_bytes_writes_nothing_and_one_of_a_byte_a_line_break(capsys):
    empty = invoke(registry(formtool.app), ["report", "--size", "0"])
    written = capsys.readouterr().out
    one = invoke(registry(formtool.app), ["report", "--size", "1"])

    assert (written, json.loads(empty.stdout)["lines"]) == ("", 0)
    assert (capsys.readouterr().out, json.loads(one.stdout)["lines"]) == ("\n", 1)


class _Timed(io.StringIO):
    """Standard output that notes when each line is written."""

    def __init__(self):
        super().__init__()
        self.times = []

    def write(self, text):
        self.times.append(time.monotonic())
        return super().write(text)


def test_a_report_spreads_its_lines_over_its_seconds(monkeypatch):
    written = _Timed()
    monkeypatch.setattr(sys, "stdout", written)
    begun = time.monotonic()

    done = invoke(
        registry(formtool.app), ["report", "--size", "640", "--seconds", "0.2"]
    )

    # Ten lines over 0.2 s: the last is due 0.18 s after the first, and a
    # report that wrote them at once would write it with the first.
    assert done.exit_code == 0, done.stderr
    assert len(written.getvalue()) == 640
    assert len(written.times) == 10
    assert written.times[-1] - written.times[0] >= 0.1
    assert time.monotonic() - begun >= 0.2


def test_train_has_83_settings_in_six_groups_mostly_numbers_switches_and_values():
    settings = describe(formtool.Train)["settings"]
    properties = describe(formtool.Train)["schema"]["properties"]
    kinds = collections.Counter(
        next(key for key in ("type", "$ref", "anyOf") if key in properties[name])
        + f" {properties[name].get('type', '')}".rstrip()
        for name in settings
    )

    assert len(settings) == 83
    assert list(collections.Counter(s["group"] for s in settings.values()).items()) == [
        ("Data", 12),
        ("Run", 11),
        ("Model", 9),
        ("Hyperparameters", 34),
        ("Checks", 9),
        ("Output", 8),
    ]
    assert kinds == {
        "type number": 30,
        "type boolean": 18,
        "type integer": 13,
        "$ref": 8,
        "anyOf": 8,
        "type string": 5,
        "type array": 1,
    }


def test_train_writes_its_settings_into_out(tmp_path, capsys):
    out = tmp_path / "out"

    done = invoke(
        registry(formtool.app),
        ["train", "--images", str(tmp_path), "--out", str(out), "--epochs", "3"],
    )

    assert done.exit_code == 0, done.stderr
    assert capsys.readouterr().out == "training a small model\n"
    written = json.loads((out / "settings.json").read_text(encoding="utf-8"))
    assert (written["epochs"], written["images"]) == (3, str(tmp_path))


@pytest.mark.parametrize(
    ("argv", "env", "printed"),
    [
        (
            ["export", "--picture", "p.png", "--format", "jpeg"],
            {},
            [
                'picture: "p.png"',
                'format: "jpeg"',
                "compress: true",
                "level: 6",
                "quality: 90",
                "strip: false",
                "effort: 1",
            ],
        ),
        (
            ["pack", "--names", "a", "--labels", '{"big": 2}', "--size", "3", "4"],
            {},
            [
                'names: ["a"]',
                "sizes: [1, 2]",
                "boxes: []",
                'labels: {"big": 2}',
                "size: [3, 4]",
                'sheet: {"width": 5, "height": 1}',
            ],
        ),
        (
            ["draw", "--limit", "all", "--step", "0.5", "--layer=null"],
            {},
            [
                'shape: {"kind": "circle", "radius": 1.0}',
                'limit: "all"',
                'fill: {"colour": "black"}',
                "step: 0.5",
                "on: null",
                "layer: null",
            ],
        ),
        (
            ["connect", "--login-user", "ana"],
            {"FORMTOOL_PASSWORD": "w0rd"},
            [
                'server: {"host": "127.0.0.1", "port": 8000}',
                'retry: {"times": 3, "wait": 1.0}',
                "proxy: null",
                'login: {"user": "ana", "password": "**********"}',
                'mirror: {"host": "127.0.0.1", "port": 8000}',
                'reconnect: {"times": 5, "wait": 1.0}',
            ],
        ),
        (
            ["send", "--file", "f.txt"],
            {"FORMTOOL_TOKEN": "w0rd"},
            ['file: "f.txt"', 'token: "**********"', "key: null", "headers: {}"],
        ),
        (
            ["fetch"],
            {"FORMTOOL_KEY": "w0rd"},
            ['store: {"host": "127.0.0.1", "key": "**********"}'],
        ),
        (["order", "--words", "b", "--words", "C", "--words", "a"], {}, ["b a C"]),
    ],
    ids=["export", "pack", "draw", "connect", "send", "fetch", "order"],
)
def test_each_command_of_a_kind_of_setting_prints_what_it_was_given(
    argv, env, printed, capsys
):
    done = invoke(registry(formtool.app), argv, env=env)

    assert done.exit_code == 0, done.stderr
    assert capsys.readouterr().out.splitlines() == printed


def test_tune_reads_its_settings_from_a_file_only(tmp_path, capsys):
    config = tmp_path / "tune.yaml"
    config.write_text("rate: 0.5\n", encoding="utf-8")

    done = invoke(registry(formtool.app), ["tune", "--config", str(config)])
    refused = invoke(registry(formtool.app), ["tune", "--rate", "0.5"])

    assert done.exit_code == 0, done.stderr
    assert capsys.readouterr().out.splitlines() == ["rate: 0.5", "steps: 100"]
    assert refused.exit_code == 2


def test_total_takes_one_value_and_adds_it_up():
    [tool] = [tool for tool in Tools().read() if tool.name == "formtool"]

    assert check(tool.program, ["total"], [1, 2, 3]) == {"ok": True, "notices": []}
    assert formtool.total(formtool.Total([1, 2, 3])) == formtool.Summed(sum=6)


def test_the_commands_for_the_form_hold_every_kind_of_setting():
    def settings(model):
        return describe(model)["settings"]

    def properties(model):
        return describe(model)["schema"]["properties"]

    export = settings(formtool.Export)
    assert [
        export[name]["applies_when"]
        for name in ("compress", "level", "strip", "effort")
    ] == [
        [{"format": ["png", "jpeg"]}],
        [{"compress": [True]}],
        [{"format": ["svg"]}, {"compress": [True]}],
        [{"format": ["png"], "compress": [True]}],
    ]
    pack = properties(formtool.Pack)
    assert [pack[name].get("type") for name in pack] == [
        *(["array"] * 3),
        "object",
        "array",
        None,
    ]
    assert "prefixItems" in pack["size"]
    assert pack["sheet"]["default"] == {"width": 5, "height": 1}
    assert settings(formtool.Pack)["sheet"]["whole"] is None
    assert "additionalProperties" in pack["labels"]
    draw = properties(formtool.Draw)
    assert "discriminator" in draw["shape"]
    assert [len(draw[name]["anyOf"]) for name in ("limit", "fill", "step", "on")] == [
        3,
        2,
        2,
        2,
    ]
    assert draw["layer"]["anyOf"] == [{"type": "integer"}, {"type": "null"}]
    assert settings(formtool.Draw)["layer"]["required"] is True
    connect = settings(formtool.Connect)
    assert connect["server"]["settings"] is not None
    assert connect["retry"]["whole"] == "its default holds values its author set"
    assert connect["reconnect"]["whole"] == connect["retry"]["whole"]
    assert [
        each.get("type") for each in properties(formtool.Connect)["reconnect"]["anyOf"]
    ] == [
        None,
        "null",
    ]
    assert connect["proxy"]["settings"] is not None
    assert (connect["mirror"]["settings"], connect["mirror"]["whole"]) == (
        connect["server"]["settings"],
        None,
    )
    assert properties(formtool.Connect)["mirror"]["default"] == {
        "host": "127.0.0.1",
        "port": 8000,
    }
    assert (connect["login"]["secret"], connect["login"]["required"]) == (True, True)
    assert connect["login"]["settings"]["password"]["secret"] is True
    send = settings(formtool.Send)
    assert (send["token"]["required"], send["token"]["hint"]["envvar"]) == (
        True,
        "FORMTOOL_TOKEN",
    )
    assert (send["key"]["secret"], send["key"]["hint"]) == (True, None)
    assert properties(formtool.Send)["headers"] == {
        "default": {},
        "description": "Headers, as any JSON.",
        "title": "Headers",
    }
    store = settings(formtool.Fetch)["store"]
    assert (store["required"], store["secret"]) == (True, True)
    assert [
        (name, each["required"], each["secret"])
        for name, each in store["settings"].items()
    ] == [("host", False, False), ("key", True, True)]
    assert store["settings"]["key"]["hint"]["envvar"] == "FORMTOOL_KEY"
    order = settings(formtool.Order)
    assert [order[name]["why"] for name in ("first", "rule")] == [
        "it is read only through an alias path",
        "pydantic cannot describe its type: core_schema.CallableSchema",
    ]
    assert describe(formtool.Total)["root"] is True


def test_the_server_finds_both_tools_and_describes_train():
    found = {tool.name: tool for tool in Tools().read()}

    assert sorted(found) == ["formtool", "imgtool"]
    assert (found["formtool"].version, found["formtool"].error) == ("0.1", None)
    rows = {" ".join(row["words"]): row for row in found["formtool"].commands}
    assert sorted(rows) == [
        "clear out",
        "connect",
        "draw",
        "export",
        "fetch",
        "fill",
        "order",
        "pack",
        "report",
        "send",
        "total",
        "train",
        "tune",
    ]
    assert all("error" not in row for row in rows.values())
    assert rows["train"].get("description") == json.loads(
        json.dumps(describe(formtool.Train))
    )
    assert rows["clear out"]["marks"] == ["destructive"]
