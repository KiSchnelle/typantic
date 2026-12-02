"""An app holds its commands: their names, help and marks, refusals, check, version."""

import copy
import functools
import gc
import importlib
import io
import pickle
import sys
import weakref
from collections.abc import Callable
from importlib import metadata
from typing import Annotated

import pytest
from harness import check, command, commands, entry, version
from pydantic import BaseModel, ConfigDict

from typantic.app import App
from typantic.command import AppError, Command
from typantic.markers import AppliesWhen

DESCRIBED: list[str] = []
CLASH = ": a command cannot also be the first words of another"
SHELL_WORD = " takes only letters, digits, '_', '.' and '-', and no '-' first"


class Resize(BaseModel):
    """Resize every image in a folder.

    Each image keeps its proportions.
    """

    source: str = "."
    width: int = 800


class Plain(BaseModel):
    size: int = 1


class Recorded(BaseModel):
    model_config = ConfigDict(json_schema_extra=lambda schema: DESCRIBED.append("x"))

    size: int = 1


class Broken(BaseModel):
    level: Annotated[int, AppliesWhen(format="parquet")] = 5


class Later(BaseModel):
    later: "Missing" = None  # noqa: F821


class Unsettable(BaseModel):
    shape: Callable[[], int]


def resize(settings):
    return None


def import_images(settings):
    return None


def words_of(app):
    return [command.words for command in commands(app)]


def refusal(app, *args, **keywords):
    with pytest.raises(AppError) as refused:
        app.add(*args, **keywords)
    return list(refused.value.problems)


def test_an_app_offers_add_and_main_alone():
    app = App(
        "imgtool",
        help="Prepare images.",
        groups={"import": "Bring images in."},
        version="1.0",
        around=None,
    )

    assert [name for name in dir(app) if not name.startswith("_")] == ["add", "main"]


class Equal(App):
    """An app that equals every other of its class, and so cannot be hashed."""

    def __eq__(self, other):
        """Whether the other is an app of this class."""
        return isinstance(other, Equal)

    __hash__ = None


def test_an_app_holds_its_commands_as_any_object_holds_what_it_has():
    app = App("imgtool")
    app.add(Plain, import_images)
    copied, pickled = copy.deepcopy(app), pickle.loads(pickle.dumps(app))  # noqa: S301
    first, second = Equal("imgtool"), Equal("imgtool")
    first.add(Plain, import_images)
    looped = App("imgtool")
    looped.add(Plain, lambda settings, held=looped: held, name="loop")
    gone = weakref.ref(looped)
    del looped
    gc.collect()

    assert words_of(copied) == words_of(pickled) == [("import-images",)]
    assert copied != app
    assert first == second
    assert (words_of(first), words_of(second)) == ([("import-images",)], [])
    assert gone() is None
    with pytest.raises(SystemExit) as ended:
        pickled.main(["import-images", "--size", "2"])
    assert ended.value.code == 0


# Names.
def test_a_command_is_named_after_its_function_with_dashes():
    app = App("imgtool")
    app.add(Plain, import_images)

    assert words_of(app) == [("import-images",)]


def test_a_function_named_as_text_names_its_command_by_its_attribute():
    app = App("imgtool")
    app.add(Plain, "imgtool.jobs:Runner.train_all")

    assert words_of(app) == [("train-all",)]


def import_(settings):
    return None


def _resize_all(settings):
    return None


def test_a_command_named_after_its_function_drops_the_underscores_at_its_edges():
    app = App("imgtool")
    app.add(Plain, import_)
    app.add(Plain, _resize_all)
    app.add(Plain, "imgtool.jobs:__train__")

    assert words_of(app) == [("import",), ("resize-all",), ("train",)]
    assert refusal(app, Plain, "imgtool.jobs:_") == [
        "a command of Plain: its function has no name; give it name=",
    ]


def test_words_split_by_spaces_make_groups():
    app = App("imgtool")
    app.add(Plain, import_images, name="import images")
    app.add(Plain, import_images, name="  import   labels ")

    assert words_of(app) == [("import", "images"), ("import", "labels")]


def test_an_empty_name_makes_the_root_command():
    app = App("imgtool")
    app.add(Plain, resize, name="")

    assert words_of(app) == [()]
    assert commands(app)[0].label == "the root command"
    assert command(app, []) is command(app, "") is commands(app)[0]


# Help and marks.
def test_help_is_the_model_docstring_unless_given():
    app = App("imgtool")
    app.add(Resize, resize)
    app.add(Plain, resize, name="plain")
    app.add(Resize, resize, name="given", help="Shrink the images.")

    assert [command.help for command in commands(app)] == [
        "Resize every image in a folder.\n\nEach image keeps its proportions.",
        "",
        "Shrink the images.",
    ]


def test_a_command_holds_what_it_was_added_with():
    app = App("imgtool")
    app.add(Resize, resize, hidden=True)
    app.add(
        Plain,
        "imgtool.jobs:clean",
        destructive=True,
        service=True,
        file_only=True,
    )

    assert commands(app) == (
        Command(
            ("resize",),
            Resize,
            resize,
            "Resize every image in a folder.\n\nEach image keeps its proportions.",
            frozenset({"hidden"}),
        ),
        Command(
            ("clean",),
            Plain,
            "imgtool.jobs:clean",
            "",
            frozenset({"destructive", "service", "file_only"}),
        ),
    )


# Finding a command.
def test_a_command_is_found_by_its_words():
    app = App("imgtool")
    app.add(Plain, resize)
    app.add(Plain, resize, name="import images")

    assert command(app, "import images") is commands(app)[1]
    assert command(app, ["import", "images"]) is commands(app)[1]
    assert command(app, ("resize",)) is commands(app)[0]


@pytest.mark.parametrize(
    ("words", "message"),
    [
        ("import", "no command is named 'import'"),
        (["images"], "no command is named 'images'"),
        ([], "no command is named ''"),
    ],
)
def test_words_that_select_no_command_are_refused(words, message):
    app = App("imgtool")
    app.add(Plain, resize, name="import images")

    with pytest.raises(AppError, match=f"^{message}$"):
        command(app, words)


# Refusals when a command is added.
@pytest.mark.parametrize(
    ("first", "second", "problem"),
    [
        ("resize", "resize", "command 'resize' is added twice"),
        (
            "import images",
            "import",
            f"command 'import' and command 'import images'{CLASH}",
        ),
        (
            "import",
            "import images",
            f"command 'import images' and command 'import'{CLASH}",
        ),
        ("resize", "", f"the root command and command 'resize'{CLASH}"),
        ("", "resize", f"command 'resize' and the root command{CLASH}"),
    ],
)
def test_a_name_that_clashes_is_refused(first, second, problem):
    app = App("imgtool")
    app.add(Plain, resize, name=first)

    assert refusal(app, Plain, resize, name=second) == [problem]
    assert len(commands(app)) == 1


@pytest.mark.parametrize(
    "text",
    [
        "imgtool.train",
        "imgtool:train:run",
        ":run",
        "imgtool:",
        "img tool:run",
        "imgtool:2run",
        "imgtool..train:run",
    ],
)
def test_a_text_that_names_no_module_attribute_is_refused(text):
    app = App("imgtool")

    assert refusal(app, Plain, text, name="train") == [
        f"command 'train': its function {text!r} is not 'module:attribute'",
    ]
    assert commands(app) == ()


@pytest.mark.parametrize(
    ("name", "word"),
    [
        ("a/b", "a/b"),
        ("import -x", "-x"),
        ("say hi!", "hi!"),
        ("cost$", "cost$"),
        ("a=b", "a=b"),
        ("'quoted'", "'quoted'"),
    ],
)
def test_a_word_a_shell_cannot_hold_as_it_is_is_refused(name, word):
    app = App("imgtool")

    assert refusal(app, Plain, resize, name=name) == [
        f"command {name!r}: the word {word!r}{SHELL_WORD}",
    ]


@pytest.mark.parametrize("name", ["größe", "v2.1", "_private", "import images"])
def test_words_of_letters_digits_and_marks_are_taken(name):
    app = App("imgtool")
    app.add(Plain, resize, name=name)

    assert words_of(app) == [tuple(name.split())]


def test_a_function_that_names_no_word_is_refused():
    app = App("imgtool")

    assert refusal(app, Plain, lambda settings: None) == [
        f"command '<lambda>': the word '<lambda>'{SHELL_WORD}",
    ]


def test_a_function_without_a_name_needs_one():
    app = App("imgtool")
    unnamed = functools.partial(resize)

    assert refusal(app, Resize, unnamed) == [
        "a command of Resize: its function has no name; give it name=",
    ]
    app.add(Resize, unnamed, name="resize")
    assert words_of(app) == [("resize",)]


def test_every_problem_of_a_command_is_refused_at_once():
    app = App("imgtool")
    app.add(Plain, resize, name="a")

    assert refusal(app, Plain, "bad", name="a") == [
        "command 'a': its function 'bad' is not 'module:attribute'",
        "command 'a' is added twice",
    ]


# Built on first use.
def test_adding_a_command_describes_nothing_and_imports_nothing():
    DESCRIBED.clear()
    app = App("imgtool")
    app.add(Recorded, "no_such_module_anywhere:run")
    app.add(Later, resize)

    assert DESCRIBED == []


def test_adding_and_describing_import_no_module_that_exists(tmp_path, monkeypatch):
    (tmp_path / "jobs_never_imported.py").write_text(
        "def resize(settings):\n    return None\n",
        encoding="utf-8",
    )
    monkeypatch.syspath_prepend(tmp_path)
    monkeypatch.delitem(sys.modules, "jobs_never_imported", raising=False)
    app = App("imgtool")

    app.add(Plain, "jobs_never_imported:resize")
    entry(app, "describe", [], io.StringIO(), io.StringIO())

    assert "jobs_never_imported" not in sys.modules


def test_check_describes_every_model_and_loads_every_text():
    DESCRIBED.clear()
    app = App("imgtool")
    app.add(Recorded, "json:dumps")
    app.add(Plain, "pathlib:PurePath", name="path", hidden=True)
    app.add(Resize, resize)

    check(app)

    assert DESCRIBED == ["x"]


def test_check_holds_every_problem_of_every_command():
    app = App("imgtool")
    app.add(Broken, resize, name="broken")
    app.add(Later, resize, name="later")
    app.add(Unsettable, resize, name="unsettable")
    app.add(Plain, "no_such_module_anywhere:run", name="gone")
    app.add(Plain, "json:nothing", name="missing")
    app.add(Plain, 5, name="number")

    with pytest.raises(AppError) as refused:
        check(app)

    assert refused.value.problems == (
        (
            "command 'broken': level: its rule names 'format', which is no other "
            "setting of its model"
        ),
        (
            "command 'later': Later cannot be described: PydanticUserError: "
            "`Later` is not fully defined; you should define `Missing`, then "
            "call `Later.model_rebuild()`."
        ),
        (
            "command 'unsettable': shape: required, but cannot be set: pydantic "
            "cannot describe its type: core_schema.CallableSchema"
        ),
        (
            "command 'gone': its function 'no_such_module_anywhere:run' cannot "
            "be loaded: ModuleNotFoundError: No module named "
            "'no_such_module_anywhere'"
        ),
        (
            "command 'missing': its function 'json:nothing' cannot be loaded: "
            "AttributeError: module 'json' has no attribute 'nothing'"
        ),
        "command 'number': its function is not callable: int",
    )
    assert str(refused.value).splitlines() == list(refused.value.problems)


def test_check_holds_whatever_importing_a_function_raises(tmp_path, monkeypatch):
    (tmp_path / "unparsable_jobs.py").write_text("def run(settings)\n")
    (tmp_path / "configured_jobs.py").write_text(
        "import os\nROOT = os.environ['NOT_SET_FOR_THIS_TEST']\n",
    )
    monkeypatch.syspath_prepend(str(tmp_path))
    app = App("imgtool")
    app.add(Plain, "unparsable_jobs:run", name="unparsable")
    app.add(Plain, "configured_jobs:run", name="configured")
    app.add(Plain, "no_such_module_anywhere:run", name="gone")

    with pytest.raises(AppError) as refused:
        check(app)

    assert [problem.partition(": ")[::2] for problem in refused.value.problems] == [
        (
            "command 'unparsable'",
            (
                "its function 'unparsable_jobs:run' cannot be loaded: SyntaxError: "
                "expected ':' (unparsable_jobs.py, line 1)"
            ),
        ),
        (
            "command 'configured'",
            (
                "its function 'configured_jobs:run' cannot be loaded: KeyError: "
                "'NOT_SET_FOR_THIS_TEST'"
            ),
        ),
        (
            "command 'gone'",
            (
                "its function 'no_such_module_anywhere:run' cannot be loaded: "
                "ModuleNotFoundError: No module named 'no_such_module_anywhere'"
            ),
        ),
    ]


def test_a_command_loads_its_function():
    app = App("imgtool")
    app.add(Plain, "json:dumps")
    app.add(Plain, resize)
    named, plain = commands(app)

    assert named.loaded_function() is importlib.import_module("json").dumps
    assert plain.loaded_function() is resize


# The version.
@pytest.fixture
def site(tmp_path, monkeypatch):
    """A folder on the path that distributions are installed into."""
    monkeypatch.syspath_prepend(tmp_path)

    def install(name, version):
        info = tmp_path / f"{name.replace('-', '_')}-{version}.dist-info"
        info.mkdir()
        (info / "METADATA").write_text(
            f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n",
            encoding="utf-8",
        )
        importlib.invalidate_caches()

    return install


def test_a_version_given_is_the_version(site):
    site("imgtool", "1.2.3")

    assert version(App("imgtool", version="2.0")) == "2.0"


def test_the_version_is_that_of_the_distribution_named_like_the_app(site):
    site("imgtool", "1.2.3")

    assert version(App("imgtool")) == "1.2.3"


def test_an_app_whose_distribution_is_not_installed_has_no_version(site):
    site("imgtool", "1.2.3")

    assert version(App("imgtool-cli")) is None


def test_the_version_is_read_once_and_only_when_asked_for(site, monkeypatch):
    asked: list[str] = []
    site("imgtool", "1.2.3")
    monkeypatch.setattr(metadata, "version", lambda name: asked.append(name) or "9.9")
    app = App("imgtool")

    assert asked == []
    assert version(app) == "9.9"
    assert version(app) == "9.9"
    assert asked == ["imgtool"]


@pytest.mark.parametrize("name", ["img tool", "-imgtool", "img/tool", ""])
def test_an_app_name_a_shell_cannot_hold_as_it_is_is_refused(name):
    with pytest.raises(AppError) as refused:
        App(name)

    assert refused.value.problems == (f"the app's name {name!r}{SHELL_WORD}",)
