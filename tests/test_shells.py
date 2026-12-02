"""Completion in the shells themselves: each script is run and asked for completions.

bash runs its function in a shell that is not interactive, with ``COMP_LINE``,
``COMP_POINT``, ``COMP_WORDS`` and ``COMP_CWORD`` set as an interactive bash sets
them, the text before the cursor as its second argument, and ``COMPREPLY`` read
back with the line it makes; zsh completes a line in an
interactive shell on a pseudo-terminal of its own (``zpty``), with ``compadd``
wrapped to report the matches; fish answers ``complete -C``. Each runs in an
empty folder with one file and one folder, so that what a value would run if it
were read as code is seen there. A test whose shell is not installed is
skipped.
"""

import enum
import os
import re
import shutil
import subprocess
from typing import Annotated, Literal

import pytest
from harness import invoke
from pydantic import BaseModel
from test_completion import ABOUT, GROUP, HOSTILE, nothing, odd_app

from typantic.app import App
from typantic.markers import Hint

APP = odd_app()


class Release(BaseModel):
    """Release a build."""

    version: str = "1"
    channel: Annotated[Literal["stable", "beta"], Hint(short="-c")] = "stable"
    quiet: Annotated[bool, Hint(short="-q")] = False
    verbose: Annotated[bool, Hint(short="-v")] = False


class Sized(BaseModel):
    """Resize every image."""

    width: int = 800
    channel: Annotated[Literal["stable", "beta"], Hint(short="-c")] = "stable"


RELEASING = App("imgtool", version="1.0")
RELEASING.add(Release, nothing, name="release")
ROOTED = App("imgtool", version="1.0")
ROOTED.add(Sized, nothing, name="")

BASH_DRIVER = r"""
source "$1"
COMP_LINE=$2
COMP_POINT=$3
COMP_CWORD=$4
before=$5
shift 5
opened=
compopt() { opened="$*"; }
COMP_WORDS=("$@")
_imgtool "${COMP_WORDS[0]}" "$before" "${COMP_WORDS[COMP_CWORD - 1]}"
printf '%s\0' "$opened"
for offered in "${COMPREPLY[@]}"; do
    made=${COMP_LINE:0:COMP_POINT - ${#before}}$offered
    eval "read=($made)"
    printf '%s\0' "${read[${#read[@]} - 1]}"
done
"""
"""Completes a line as bash does, and prints what ``compopt`` was asked, then the
last word of the line each offer makes, as bash reads it back."""

BREAKS = re.compile(r"([=:@]+)")
"""The characters of bash's word breaks the tests type: a run of them is a word."""


def bash_words(line, breaks=BREAKS):
    """The words bash splits a line into: at white space, and around word breaks."""
    words = []
    for token in line.split(" "):
        words += [part for part in breaks.split(token) if part] or [""]
    return words


ZSH_SETUP = r"""
PROMPT=
autoload -U compinit && compinit -u -D
compadd() {
    if [[ ${@[1,(i)(-|--)]} == *-(O|A|D)\ * ]]; then
        builtin compadd "$@"
        return
    fi
    local -a found shown
    local at=${@[(i)-d]}
    (( at < $# )) && shown=("${(@P)${@[at+1]}}")
    builtin compadd -O found "$@"
    local n
    for (( n = 1; n <= $#found; n++ )); do
        print -rn -- $'\x02'"$found[n]"$'\x1f'"$shown[n]"$'\x03'
    done
    builtin compadd "$@"
}
finished() { exit }
comppostfuncs=(finished)
"""
"""Reports each match of a completion, with how it is shown, and ends the shell."""

ZSH_DRIVER = r"""
zmodload zsh/zpty
zpty shell zsh -f -i
zpty -w shell "fpath=(${(q)1} \$fpath); source ${(q)2}"
zpty -w shell "$3"$'\t'
local line
while zpty -r shell line; do print -rn -- "$line"; done
zpty -d shell
"""
"""Types a line and a tab into an interactive zsh, and prints all it writes."""


def shell(name):
    """The path of a shell, or a skip where it is not installed."""
    found = shutil.which(name)
    if found is None:
        pytest.skip(f"{name} is not installed")
    return found


@pytest.fixture
def folder(tmp_path):
    """An empty folder to complete in, with one file and one folder."""
    (tmp_path / "photo.png").touch()
    (tmp_path / "album").mkdir()
    return tmp_path


def environment(folder):
    """A shell's environment: its own home beside the folder, UTF-8, a terminal."""
    home = folder.parent / f"{folder.name}-home"
    home.mkdir(exist_ok=True)
    return {
        "PATH": os.environ.get("PATH", ""),
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(home),
        "XDG_DATA_HOME": str(home),
        "LC_ALL": "C.UTF-8",
        "TERM": "xterm",
    }


def written(folder, shell_name, app):
    """Write an app's script for a shell into a folder of its own; return its path."""
    scripts = folder.parent / f"{folder.name}-scripts"
    scripts.mkdir(exist_ok=True)
    path = scripts / ("_imgtool" if shell_name == "zsh" else f"imgtool.{shell_name}")
    path.write_text(invoke(app, ["--completion", shell_name]).stdout, "utf-8")
    return path


def nothing_ran(folder):
    assert sorted(path.name for path in folder.iterdir()) == ["album", "photo.png"]


# bash.
def bash(folder, line, cursor=None, app=APP, breaks=BREAKS):
    """What bash offers for a line, the cursor at its end or at ``cursor``.

    Whether files are left to readline, and the last word of each line an offer
    makes.
    """
    point = len(line) if cursor is None else cursor
    words, typed = bash_words(line, breaks), bash_words(line[:point], breaks)
    before = "" if breaks.fullmatch(typed[-1]) else typed[-1]
    script = written(folder, "bash", app)
    driver = folder.parent / "driver.bash"
    driver.write_text(BASH_DRIVER, "utf-8")
    shown = [line, str(point), str(len(typed) - 1), before, *words]
    ran = subprocess.run(  # noqa: S603 - the shell under test, with fixed arguments
        [shell("bash"), "--norc", "--noprofile", driver, script, *shown],
        capture_output=True,
        check=True,
        cwd=folder,
        env=environment(folder),
        timeout=30,
    )
    fields = ran.stdout.decode("utf-8").split("\0")[:-1]
    return fields[0] == "-o default", fields[1:]


@pytest.mark.parametrize(
    ("line", "files", "offered"),
    [
        ("imgtool ", False, ["resize", "train", "odd", "shapes"]),
        ("imgtool -", False, ["--version", "--completion", "-h", "--help"]),
        ("imgtool --completion ", False, ["bash", "zsh", "fish"]),
        ("imgtool --completion=z", False, ["--completion=zsh"]),
        (
            "imgtool --completion=",
            False,
            ["--completion=bash", "--completion=zsh", "--completion=fish"],
        ),
        ("imgtool odd ", False, ["job"]),
        (
            "imgtool resize --",
            False,
            [
                "--width",
                "--format",
                "--quality",
                "--fast",
                "--no-fast",
                "--token",
                "--output",
                "--help",
                "--config",
                "--generate-config",
            ],
        ),
        ("imgtool resize --format ", False, ["png", "jpeg"]),
        ("imgtool resize --format=j", False, ["--format=jpeg"]),
        ("imgtool resize --format=", False, ["--format=png", "--format=jpeg"]),
        ("imgtool resize --fast=", False, []),
        ("imgtool resize --width ", False, []),
        ("imgtool resize --token ", False, []),
        ("imgtool resize -o ", True, []),
        ("imgtool resize --config ", True, []),
        ("imgtool resize ", True, []),
        ("imgtool resize --width 640 album ", False, []),
        ("imgtool resize -- -", True, []),
        ("imgtool shapes --size 1 ", True, []),
        ("imgtool shapes --level ", False, ["1", "2", "3"]),
        ("imgtool shapes --level=", False, ["--level=1", "--level=2", "--level=3"]),
        ("imgtool shapes a b c ", True, []),
        ("imgtool shapes --token @token.txt ", False, []),
        ("imgtool shapes --token @token.txt a ", True, []),
        ("imgtool shapes --token=@token.txt ", False, []),
        ("imgtool shapes --data a:1 ", False, []),
        ("imgtool shapes --data http://example.org ", False, []),
        ("imgtool shapes --data=a:1 b ", True, []),
        ("imgtool hidden --pick gr", False, ["größe"]),
        ("imgtool odd job --pick co:", False, ["co:lon"]),
    ],
)
def test_bash_completes_what_the_line_takes_there(folder, line, files, offered):
    assert bash(folder, line) == (files, offered)
    nothing_ran(folder)


@pytest.mark.parametrize(
    ("line", "cursor", "offered"),
    [
        (
            "imgtool resize --format jp",
            len("imgtool resize --format "),
            ["png", "jpeg"],
        ),
        ("imgtool resize --format jp", len("imgtool resize --format j"), ["jpeg"]),
        ("imgtool re", len("imgtool "), ["resize", "train", "odd", "shapes"]),
    ],
)
def test_bash_completes_the_text_before_the_cursor(folder, line, cursor, offered):
    assert bash(folder, line, cursor) == (False, offered)


@pytest.mark.parametrize("line", ["imgtool odd job --pick ", "imgtool odd job "])
def test_bash_offers_every_value_as_one_word_and_runs_none(folder, line):
    files, offered = bash(folder, line)

    assert (files, offered) == (False, list(HOSTILE))
    nothing_ran(folder)


# zsh.
def zsh(folder, line, app=APP):
    """What zsh offers for a line, each match with how it is shown."""
    script = written(folder, "zsh", app)
    setup = folder.parent / "setup.zsh"
    setup.write_text(ZSH_SETUP, "utf-8")
    driver = folder.parent / "driver.zsh"
    driver.write_text(ZSH_DRIVER, "utf-8")
    ran = subprocess.run(  # noqa: S603 - the shell under test, with fixed arguments
        [shell("zsh"), "-f", driver, script.parent, setup, line],
        capture_output=True,
        check=True,
        cwd=folder,
        env=environment(folder),
        timeout=30,
    )
    output = ran.stdout.decode("utf-8").replace("\r\n", "\n")
    return {
        found[1]: found[2]
        for found in re.finditer("\x02(.*?)\x1f(.*?)\x03", output, re.DOTALL)
    }


@pytest.mark.parametrize(
    ("line", "offered"),
    [
        ("imgtool ", {"resize", "train", "odd", "shapes"}),
        ("imgtool -", {"--version", "--completion", "-h", "--help"}),
        ("imgtool --completion ", {"bash", "zsh", "fish"}),
        ("imgtool --completion=f", {"fish"}),
        ("imgtool odd ", {"job"}),
        (
            "imgtool resize --",
            {
                "--width",
                "--format",
                "--quality",
                "--fast",
                "--no-fast",
                "--token",
                "--output",
                "--help",
                "--config",
                "--generate-config",
            },
        ),
        ("imgtool resize --format ", {"png", "jpeg"}),
        ("imgtool resize --format=j", {"jpeg"}),
        ("imgtool resize --width ", set()),
        ("imgtool resize --token ", set()),
        ("imgtool resize -o ", {"photo.png", "album"}),
        ("imgtool resize --config ", {"photo.png", "album"}),
        ("imgtool resize ", {"photo.png", "album"}),
        ("imgtool shapes --level ", {"1", "2", "3"}),
        ("imgtool hidden --pick gr", {"größe"}),
    ],
)
def test_zsh_completes_what_the_line_takes_there(folder, line, offered):
    assert set(zsh(folder, line)) == offered
    nothing_ran(folder)


def test_zsh_shows_a_word_with_its_summary(folder):
    shown = zsh(folder, "imgtool ")

    assert shown["resize"] == "resize  -- Resize every image in a folder."
    assert shown["odd"] == "odd     -- " + GROUP.partition("\n")[0]
    assert zsh(folder, "imgtool odd ")["job"] == (
        "job  -- Run $(touch made-by-a-summary) 'quoted' \"double\" back\\slash."
    )
    nothing_ran(folder)


@pytest.mark.parametrize("line", ["imgtool odd job --pick ", "imgtool odd job "])
def test_zsh_offers_every_value_as_it_is_and_runs_none(folder, line):
    assert list(zsh(folder, line)) == list(HOSTILE)
    nothing_ran(folder)


# fish.
def fish_output(folder, line, app=APP):
    """What fish prints for a line: each match and its description, one a line."""
    script = written(folder, "fish", app)
    ran = subprocess.run(  # noqa: S603 - the shell under test, with fixed arguments
        [
            shell("fish"),
            "--no-config",
            "--private",
            "-c",
            "source $argv[1]; complete -C $argv[2]",
            script,
            line,
        ],
        capture_output=True,
        check=True,
        cwd=folder,
        env=environment(folder),
        timeout=30,
    )
    return ran.stdout.decode("utf-8")


def fish(folder, line, app=APP):
    """What fish offers for a line, each match with its description."""
    found = {}
    for answer in fish_output(folder, line, app).splitlines():
        word, _, about = answer.partition("\t")
        found[word] = about
    return found


@pytest.mark.parametrize(
    ("line", "offered"),
    [
        ("imgtool ", {"resize", "train", "odd", "shapes"}),
        ("imgtool -", {"--version", "--completion", "-h", "--help"}),
        ("imgtool --completion ", {"bash", "zsh", "fish"}),
        ("imgtool odd ", {"job"}),
        (
            "imgtool resize --",
            {
                "--width",
                "--format",
                "--quality",
                "--fast",
                "--no-fast",
                "--token",
                "--output",
                "--help",
                "--config",
                "--generate-config",
            },
        ),
        ("imgtool resize --format ", {"png", "jpeg"}),
        ("imgtool resize --format=", {"--format=png", "--format=jpeg"}),
        ("imgtool resize --width ", set()),
        ("imgtool resize --token ", set()),
        ("imgtool resize -o ", {"photo.png", "album/"}),
        ("imgtool resize --config ", {"photo.png", "album/"}),
        ("imgtool resize ", {"photo.png", "album/"}),
        ("imgtool train ", set()),
        ("imgtool shapes --level ", {"1", "2", "3"}),
        ("imgtool hidden --pick gr", {"größe"}),
    ],
)
def test_fish_completes_what_the_line_takes_there(folder, line, offered):
    assert set(fish(folder, line)) == offered
    nothing_ran(folder)


def test_fish_shows_a_word_and_a_flag_with_its_summary(folder):
    assert fish(folder, "imgtool ")["resize"] == "Resize every image in a folder."
    assert fish(folder, "imgtool ")["odd"] == GROUP.partition("\n")[0]
    assert fish(folder, "imgtool resize --")["--token"] == "Access token."
    assert fish(folder, "imgtool odd job --pick ")["a b"] == ABOUT
    nothing_ran(folder)


@pytest.mark.parametrize(
    ("line", "about"),
    [("imgtool odd job --pick ", f"\t{ABOUT}"), ("imgtool odd job ", "")],
)
def test_fish_offers_every_value_as_it_is_and_runs_none(folder, line, about):
    printed = fish_output(folder, line).splitlines()

    assert sorted(printed) == sorted(
        part for value in HOSTILE for part in f"{value}{about}".split("\n")
    )
    nothing_ran(folder)


# Short flags, a command's own setting named like an app option, and the app's
# options beside a root command.
def short_glued(offered):
    """The offers that hold a short flag with more after it in one word."""
    return [word for word in offered if re.fullmatch(r"-[^-].+", word)]


@pytest.mark.parametrize(
    "line", ["imgtool release -q", "imgtool release -c", "imgtool release -qv"]
)
def test_fish_offers_no_short_flag_combined_or_with_its_value(folder, line):
    offered = fish(folder, line, RELEASING)

    assert short_glued(offered) == []
    assert set(fish(folder, "imgtool release -c ", RELEASING)) == {"stable", "beta"}


def test_bash_offers_no_value_glued_to_a_short_flag(folder):
    assert bash(folder, "imgtool release -c=s", app=RELEASING) == (False, [])
    assert bash(folder, "imgtool release -c ", app=RELEASING) == (
        False,
        ["stable", "beta"],
    )


@pytest.mark.parametrize(
    ("line", "offered"),
    [
        ("imgtool release --version 2 --ch", {"--channel"}),
        ("imgtool release --version 2 --channel ", {"stable", "beta"}),
        ("imgtool release --completion", set()),
    ],
)
def test_zsh_goes_on_after_a_commands_own_setting_named_version(folder, line, offered):
    assert set(zsh(folder, line, RELEASING)) == offered


@pytest.mark.parametrize(
    ("line", "first", "later"),
    [
        ("imgtool --", True, False),
        ("imgtool --width 300 --", False, False),
    ],
)
def test_a_root_commands_app_options_are_offered_at_the_first_word_only(
    folder, line, first, later
):
    app_options = {"--version", "--completion"}
    zsh_offered = set(zsh(folder, line, ROOTED))
    fish_offered = set(fish(folder, line, ROOTED))
    bash_offered = set(bash(folder, line, app=ROOTED)[1])

    for offered in (zsh_offered, fish_offered, bash_offered):
        assert (app_options <= offered) == first
        assert bool(app_options & offered) == (first or later)
        assert "--channel" in offered


NO_EQUALS = re.compile(r"([:@]+)")


@pytest.mark.parametrize(
    ("line", "offered"),
    [
        ("imgtool resize --format=", ["--format=png", "--format=jpeg"]),
        ("imgtool resize --format=j", ["--format=jpeg"]),
        ("imgtool odd job --pick=co:", ["--pick=co:lon"]),
        ("imgtool odd job --pick=co", ["--pick=co:lon"]),
        ("imgtool odd job --pick=a", ["--pick=a b"]),
    ],
)
def test_bash_preserves_flag_prefix_when_equals_is_not_a_word_break(
    folder, line, offered
):
    assert bash(folder, line, breaks=NO_EQUALS) == (False, offered)
    nothing_ran(folder)


def test_bash_offers_no_equals_completion_for_multi_slot_tuple_flags(folder):
    class Tupled(BaseModel):
        pair: tuple[Literal["a", "b"], int] = ("a", 1)
        single: tuple[Literal["x", "y"]] = ("x",)

    app = App("imgtool", version="1.0")
    app.add(Tupled, nothing, name="tupled")

    assert bash(folder, "imgtool tupled --pair=", app=app) == (False, [])
    assert bash(folder, "imgtool tupled --pair=a", app=app) == (False, [])
    assert bash(folder, "imgtool tupled --pair ", app=app) == (False, ["a", "b"])
    assert bash(folder, "imgtool tupled --single=", app=app) == (
        False,
        ["--single=x", "--single=y"],
    )
    assert bash(folder, "imgtool tupled --single=x", app=app, breaks=NO_EQUALS) == (
        False,
        ["--single=x"],
    )


def test_root_command_completes_shell_names_after_completion_in_bash(folder):
    assert bash(folder, "imgtool --completion ", app=ROOTED) == (
        False,
        ["bash", "zsh", "fish"],
    )
    assert bash(folder, "imgtool --completion z", app=ROOTED) == (False, ["zsh"])
    assert bash(folder, "imgtool --completion=z", app=ROOTED) == (
        False,
        ["--completion=zsh"],
    )
    assert bash(folder, "imgtool --completion=z", app=ROOTED, breaks=NO_EQUALS) == (
        False,
        ["--completion=zsh"],
    )


def test_root_command_completes_shell_names_after_completion_in_zsh(folder):
    assert set(zsh(folder, "imgtool --completion ", ROOTED)) == {"bash", "zsh", "fish"}
    assert set(zsh(folder, "imgtool --completion z", ROOTED)) == {"zsh"}
    assert set(zsh(folder, "imgtool --completion=z", ROOTED)) == {"zsh"}
    assert "--completion" not in set(zsh(folder, "imgtool --width --", ROOTED))


def test_root_command_completes_shell_names_after_completion_in_fish(folder):
    assert set(fish(folder, "imgtool --completion ", ROOTED)) == {
        "bash",
        "zsh",
        "fish",
    }
    assert set(fish(folder, "imgtool --completion z", ROOTED)) == {"zsh"}
    assert set(fish(folder, "imgtool --completion=z", ROOTED)) == {"--completion=zsh"}
    assert "--completion" not in set(fish(folder, "imgtool --width --", ROOTED))


class MixedLimit(enum.Enum):
    ONE = 1.0
    INF = float("inf")
    NINF = float("-inf")
    NAN = float("nan")


class NonFiniteLimit(enum.Enum):
    INF = float("inf")
    NAN = float("nan")


class EdgeChoices(BaseModel):
    limit: MixedLimit = MixedLimit.ONE
    unbounded: NonFiniteLimit = NonFiniteLimit.INF
    pick: Annotated[Literal["a\tb", "ok"], Hint(short="-p")] = "ok"
    only_tab: Literal["x\ty"] = "x\ty"
    where: Annotated[Literal["p\tq", "fine"], Hint(positional=True)] = "fine"


EDGE_APP = App("imgtool", version="1.0")
EDGE_APP.add(EdgeChoices, nothing, name="edge")


def test_shells_handle_non_finite_floats_and_tabbed_choices(folder):
    assert bash(folder, "imgtool edge --limit ", app=EDGE_APP) == (False, ["1.0"])
    assert bash(folder, "imgtool edge --unbounded ", app=EDGE_APP) == (False, [])
    assert bash(folder, "imgtool edge --pick ", app=EDGE_APP) == (False, ["a\tb", "ok"])
    assert bash(folder, "imgtool edge --only-tab ", app=EDGE_APP) == (False, ["x\ty"])
    assert bash(folder, "imgtool edge ", app=EDGE_APP) == (False, ["p\tq", "fine"])

    assert set(zsh(folder, "imgtool edge --limit ", EDGE_APP)) == {"1.0"}
    assert set(zsh(folder, "imgtool edge --unbounded ", EDGE_APP)) == set()
    assert set(zsh(folder, "imgtool edge --pick ", EDGE_APP)) == {"a\tb", "ok"}
    assert set(zsh(folder, "imgtool edge --only-tab ", EDGE_APP)) == {"x\ty"}
    assert set(zsh(folder, "imgtool edge ", EDGE_APP)) == {"p\tq", "fine"}

    assert fish(folder, "imgtool edge --limit ", EDGE_APP) == {"1.0": ""}
    assert fish(folder, "imgtool edge --unbounded ", EDGE_APP) == {}
    assert fish(folder, "imgtool edge --pick ", EDGE_APP) == {"ok": ""}
    assert fish(folder, "imgtool edge --only-tab ", EDGE_APP) == {}
    assert fish(folder, "imgtool edge ", EDGE_APP) == {"fine": ""}
