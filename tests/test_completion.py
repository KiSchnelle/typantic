"""Completion scripts: what each offers, how it is asked for, and how it quotes.

These tests read the scripts as text; ``test_shells.py`` runs them in the shells.
"""

import enum
import re
import shlex
from pathlib import Path
from typing import Annotated, Literal

import pytest
from harness import invoke
from pydantic import BaseModel, Field, SecretStr
from pydantic.json_schema import SkipJsonSchema
from reference import make_app

from typantic import completion
from typantic.app import App
from typantic.markers import Hint

APP = make_app()

HOSTILE = (
    "a b",
    "it's",
    'say "hi"',
    "$(touch made-by-a-value)",
    "`touch made-by-a-value`",
    "back\\slash",
    "new\nline",
    "-dash",
    "größe",
    "co:lon",
    "br]ack",
    "{x,y}",
    "*",
)
"""Values that would run as code or break a script if a shell read them unquoted."""

ABOUT = "Pick $(touch made-by-a-description) 'one' \"of\" [them]: `x` \\ end."

GROUP = "Odd $(touch made-by-a-group) 'jobs' \"run\" [here]: `x` \\ end.\n\nNot this."


class Odd(BaseModel):
    r"""Run $(touch made-by-a-summary) 'quoted' "double" back\slash."""

    pick: Annotated[Literal[HOSTILE], Field(description=ABOUT)] = "a b"
    where: Annotated[Literal[HOSTILE], Hint(positional=True)] = "a b"


class Window(BaseModel):
    low: int = 0
    high: int = 1


class Shapes(BaseModel):
    """Every kind of value an option completes."""

    label: Annotated[str, Hint(positional=True)] = ""
    files: Annotated[list[Path], Hint(positional=True)] = []
    count: Annotated[int, Hint(short="-c")] = 1
    level: Literal[1, 2, 3] = 1
    tags: list[Literal["red", "blue"]] = []
    size: tuple[int, Path] = (1, Path())
    data: dict[str, int] = {}
    token: SecretStr | None = None
    quiet: Annotated[bool, Hint(short="-q")] = False
    window: Window | None = None
    hidden: SkipJsonSchema[int] = 1


def nothing(settings):
    return None


def odd_app():
    app = make_app(groups={"odd": GROUP})
    app.add(Odd, nothing, name="odd job")
    app.add(Odd, nothing, name="hidden", hidden=True)
    app.add(Shapes, nothing, name="shapes")
    return app


def made(app, shell):
    ran = invoke(app, ["--completion", shell])
    assert (ran.exit_code, ran.stderr) == (0, ""), ran.stderr
    return ran.stdout


def sh_words(line):
    """The words bash and zsh read in a line, as POSIX quoting has them."""
    return shlex.split(line, comments=False, posix=True)


def fish_word(word):
    """A word in fish's single quotes, as fish reads it."""
    assert word[0] == word[-1] == "'"
    return re.sub(r"\\([\\'])", r"\1", word[1:-1])


# Asked for, and its first lines.
@pytest.mark.parametrize("shell", ["bash", "zsh", "fish"])
def test_a_script_says_for_which_program_it_was_made_and_how_to_make_it(shell):
    script = made(APP, shell)
    lines = script.splitlines()
    head = lines[1:4] if shell == "zsh" else lines[:3]

    assert head[0] == (
        f"# Completion of imgtool 1.0 for {shell}, made by imgtool --completion "
        f"{shell}."
    )
    assert head[2].startswith(f"#   imgtool --completion {shell} > ")
    assert script.endswith("\n")


def test_each_script_is_written_where_its_shell_reads_it():
    assert made(APP, "bash").splitlines()[1:3] == [
        "# Make it again when imgtool changes:",
        (
            "#   imgtool --completion bash > ~/.local/share/bash-completion/"
            "completions/imgtool"
        ),
    ]
    assert made(APP, "zsh").splitlines()[0:4:3] == [
        "#compdef imgtool",
        "#   imgtool --completion zsh > FOLDER/_imgtool",
    ]
    assert made(APP, "fish").splitlines()[2] == (
        "#   imgtool --completion fish > ~/.config/fish/completions/imgtool.fish"
    )


def test_a_script_says_when_the_version_is_not_known():
    app = App("imgtool-without-a-distribution")
    app.add(Shapes, nothing)

    assert made(app, "bash").splitlines()[0] == (
        "# Completion of imgtool-without-a-distribution for bash (its version is not "
        "known), made by imgtool-without-a-distribution --completion bash."
    )


def test_a_version_cannot_break_out_of_its_comment():
    app = App("imgtool", version="1.0\nrm -rf ~\x1b[2J")
    app.add(Shapes, nothing)

    first = made(app, "bash").splitlines()[0]

    assert first == (
        "# Completion of imgtool 1.0 rm -rf ~\\x1b[2J for bash, made by imgtool "
        "--completion bash."
    )


@pytest.mark.parametrize(
    "argv",
    [
        ["--completion"],
        ["--completion", "ksh"],
        ["--completion="],
        ["--completion", ""],
    ],
)
def test_a_shell_that_is_not_named_is_refused(argv):
    ran = invoke(APP, argv)

    assert (ran.exit_code, ran.stdout, ran.stderr) == (
        2,
        "",
        "error: --completion: takes bash, zsh or fish\n",
    )


def test_the_shell_can_follow_an_equals_sign():
    assert invoke(APP, ["--completion=fish"]).stdout == made(APP, "fish")


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        (["--completion", "bash", "extra"], "takes a shell and no other arguments"),
        (["--completion=zsh", "extra"], "takes a shell and no other arguments"),
        (["--completion", "fish", "a", "b"], "takes a shell and no other arguments"),
        (["--completion", "ksh", "extra"], "takes bash, zsh or fish"),
        (["--completion=", "bash"], "takes bash, zsh or fish"),
    ],
)
def test_completion_refuses_extra_arguments(argv, message):
    ran = invoke(APP, argv)

    assert (ran.exit_code, ran.stdout, ran.stderr) == (
        2,
        "",
        f"error: --completion: {message}\n",
    )


def test_a_command_the_command_line_refuses_is_named_and_no_script_printed(capsys):
    class Reserving(BaseModel):
        config: int = 0

    app = App("imgtool")
    app.add(Reserving, nothing, name="bad")
    app.add(Shapes, nothing, name="good")
    app.add(Reserving, nothing, name="worse")

    with pytest.raises(SystemExit) as ended:
        app.main(["--completion", "bash"])

    out, err = capsys.readouterr()
    assert (ended.value.code, out) == (1, "")
    assert err.splitlines() == [
        f"error: command '{word}': config: it would take --config, which is reserved "
        "for the config file; give it Hint(flag=...)"
        for word in ("bad", "worse")
    ]


def test_completion_imports_no_function_given_as_text(capsys):
    app = App("imgtool")
    app.add(Shapes, "no_such_module_anywhere:run", name="shapes")

    with pytest.raises(SystemExit) as ended:
        app.main(["--completion", "zsh"])

    assert ended.value.code == 0
    assert "_imgtool_1" in capsys.readouterr().out


def test_completion_is_an_option_of_the_app_alone():
    ran = invoke(APP, ["resize", "photos", "--completion", "bash"])

    assert ran.stderr == "error: --completion: no such option\n"


# What each script offers.
def test_bash_offers_words_flags_values_and_files_where_they_are_taken():
    script = made(odd_app(), "bash")

    assert "        ':--completion') slots=(v0) ;;" in script
    assert "        'resize:-o'|'resize:--output') slots=(f) ;;" in script
    assert "        'resize:--token') slots=(-) ;;" in script
    assert "        'shapes:--size') slots=(- f) ;;" in script
    assert "        'shapes:--data') slots=(-) ;;" in script
    assert "        'shapes:--level') slots=(v3) ;;" in script
    assert "        v3) _imgtool_offer '1' '2' '3' ;;" in script
    assert "        v5) _imgtool_offer 'resize' 'train' 'odd' 'shapes' ;;" in script
    assert "            positional=(v5)\n            rest= ;;" in script
    assert "            positional=(- f)\n            rest=1 ;;" in script
    assert (
        "            'odd'|'resize'|'train'|'odd job'|'hidden'|'shapes') "
        "at=${at:+$at }${words[i]} ;;"
    ) in script
    assert "            flags=('--version' '--completion' '-h' '--help')" in script
    assert (
        "            flags=('-c' '--count' '--level' '--tags' '--size' '--data' "
        "'--token' '-q' '--quiet' '--no-quiet' '--window-low' '--window-high' '-h' "
        "'--help' '--config' '--generate-config')"
    ) in script
    assert script.endswith("complete -F _imgtool 'imgtool'\n")


def test_bash_lists_a_hidden_command_to_complete_it_and_offers_it_nowhere():
    script = made(odd_app(), "bash")
    offered = [line for line in script.splitlines() if "_imgtool_offer '" in line]

    assert "'hidden:--pick') slots=(v2) ;;" in script
    assert not [line for line in offered if "'hidden'" in line]


def test_zsh_describes_each_word_and_flag_and_completes_values_from_arrays():
    script = made(odd_app(), "zsh")

    assert (
        "  _imgtool_words=('resize:Resize every image in a folder.' "
        "'train:Train a model on the resized images.' 'odd:Odd $(touch "
        "made-by-a-group) '\\''jobs'\\'' \"run\" \\[here\\]: `x` \\\\ end.' "
        "'shapes:Every kind of value an option completes.')"
    ) in script
    assert "    '--format=[File format.]:format:compadd -a _imgtool_v0' \\" in script
    assert "    '-o[Where the resized images go.]:output:_files' \\" in script
    assert "    '--output=[Where the resized images go.]:output:_files' \\" in script
    assert "    '--token=[Access token.]:token: ' \\" in script
    assert "    '--fast[Skip the slow checks.]' \\" in script
    assert "    '1:source:_files'" in script
    assert "    '*--tags=[]:tags:compadd -a _imgtool_v1' \\" in script
    assert "    '--size[]:size: :size:_files' \\" in script
    assert "    '*:files:_files'" in script
    assert "      'hidden') _imgtool_5 && ret=0 ;;" in script
    assert script.endswith('_imgtool_0 "$@"\n')


def test_zsh_marks_an_optional_positional_setting():
    script = made(odd_app(), "zsh")

    assert "    '1::where:compadd -a _imgtool_v1'" in script


def test_fish_says_for_each_line_where_it_applies():
    script = made(odd_app(), "fish")

    assert "complete -c 'imgtool' -f" in script
    assert (
        "complete -c 'imgtool' -n '__imgtool_at' -a '\\'resize\\'' -d 'Resize every "
        "image in a folder.'"
    ) in script
    assert "complete -c 'imgtool' -n '__imgtool_at' -a '\\'odd\\''" in script
    assert (
        "complete -c 'imgtool' -n '__imgtool_at \\'resize\\'' -o o -l output -r -F "
        "-d 'Where the resized images go.'"
    ) in script
    assert (
        "complete -c 'imgtool' -n '__imgtool_at \\'resize\\'' -l token -x -d "
        "'Access token.'"
    ) in script
    assert "complete -c 'imgtool' -n '__imgtool_at \\'resize\\'' -F" in script
    assert (
        "complete -c 'imgtool' -n '__imgtool_at \\'shapes\\'' -o q -l quiet"
    ) in script


def test_a_root_command_completes_its_flags_and_the_apps_options():
    app = App("imgtool")
    app.add(Shapes, nothing, name="")

    bash = made(app, "bash")
    zsh = made(app, "zsh")

    fish = made(app, "fish")

    assert "        '')\n            flags=('-c' '--count'" in bash
    assert "'-h' '--help' '--config' '--generate-config')\n" in bash
    assert "            first=('--version' '--completion')\n" in bash
    assert "        ':--config') slots=(f) ;;" in bash
    assert "        ':--completion') slots=(v2) ;;" in bash
    assert '        (( ${#slots[@]} != 1 )) || _imgtool_values "${slots[0]}"' in bash
    assert "at=${at:+$at }" not in bash
    assert (
        "  local -a _imgtool_first\n"
        "  case $CURRENT:$words[2] in\n"
        "    2:*|3:'--completion') _imgtool_first=('(- *)--version[Show the version.]' "
        "'(- *)--completion=[Print a completion script for bash, zsh or fish.]:"
        "completion:compadd -a _imgtool_v2') ;;\n"
        "  esac\n"
        "  _arguments -S $_imgtool_first \\\n"
    ) in zsh
    assert "_arguments -C" not in zsh
    assert (
        "complete -c 'imgtool' -n '__imgtool_at; and test (count (commandline -opc)) "
        "-eq 1' -l version -d 'Show the version.'"
    ) in fish
    assert (
        "complete -c 'imgtool' -n '__imgtool_at; and begin; set -l t "
        "(commandline -opc); test (count $t) -eq 1; or begin; test (count $t) -eq 2; "
        "and contains -- \"$t[2]\" \\'--completion\\'; end; end' -l completion -x -a "
        "'\\'bash\\' \\'zsh\\' \\'fish\\'' -d "
        "'Print a completion script for bash, zsh or fish.'"
    ) in fish


class Scaled(BaseModel):
    width: Annotated[
        int,
        Field(description="Width in \x1b[31mpixels\x1b[0m.\n\nEvery image is scaled."),
    ] = 800


@pytest.mark.parametrize("shell", ["zsh", "fish"])
def test_a_flag_is_shown_with_the_escaped_first_line_of_its_description(shell):
    app = App("imgtool")
    app.add(Scaled, nothing, name="scale")

    script = made(app, shell)

    assert "pixels" in script
    assert "Every image" not in script
    assert "\x1b" not in script


class Unit(enum.Enum):
    """The unit a length is given in."""

    PX = "px"
    MM = "mm"


class Measured(BaseModel):
    unit: Unit = Unit.PX
    other: Unit | None = None


@pytest.mark.parametrize("shell", ["zsh", "fish"])
def test_a_flag_is_shown_with_the_description_of_the_type_it_refers_to(shell):
    # The text is on the type's own schema, which the setting only refers to,
    # directly and as the one branch that is not null.
    app = App("imgtool")
    app.add(Measured, nothing, name="measure")

    script = made(app, shell)

    assert script.count("The unit a length is given in.") == 2


# A model's text is quoted for each shell.
def test_every_value_is_one_word_of_bash():
    script = made(odd_app(), "bash")
    line = next(line for line in script.split(" ;;\n") if "'a b'" in line)
    words = sh_words(line.split(")", 1)[1])

    assert words == ["_imgtool_offer", *HOSTILE]


def test_every_value_and_description_is_one_word_of_zsh():
    script = made(odd_app(), "zsh")
    array = next(part for part in script.split("\n  _imgtool_v") if "'a b'" in part)
    spec = next(line for line in script.splitlines() if "--pick=" in line)

    assert sh_words(array.partition("=")[2].strip()[1:-1]) == list(HOSTILE)
    assert sh_words(spec.strip().removesuffix(" \\")) == [
        (
            "--pick=[Pick $(touch made-by-a-description) 'one' \"of\" \\[them\\]: "
            "`x` \\\\ end.]:pick:compadd -a _imgtool_v0"
        ),
    ]


def test_every_value_and_description_is_one_word_of_fish():
    script = made(odd_app(), "fish")
    line = next(
        line
        for line in script.split("\ncomplete")
        if " -l pick " in line and "odd" in line
    )
    words = re.findall(r"'(?:[^'\\]|\\.)*'", line)

    assert fish_word(words[-1]) == ABOUT
    inner = fish_word(words[-2])
    assert [
        fish_word(word) for word in re.findall(r"'(?:[^'\\]|\\.)*'", inner)
    ] == list(
        HOSTILE,
    )


@pytest.mark.parametrize("text", [*HOSTILE, "", "'", "\\", "\\'"])
def test_the_quoting_of_each_shell_gives_the_text_back(text):
    assert sh_words(completion._sh(text)) == [text]
    assert fish_word(completion._fq(text)) == text


def test_a_name_becomes_a_function_name_one_way_only():
    assert completion._identifier("imgtool") == "imgtool"
    assert completion._identifier("img-tool") == "img_2d_tool"
    assert completion._identifier("img_tool") == "img_5f_tool"
    assert completion._identifier("größe.2") == "gr_f6__df_e_2e_2"


class MixedLimit(enum.Enum):
    ONE = 1.0
    INF = float("inf")
    NINF = float("-inf")
    NAN = float("nan")


class NonFiniteLimit(enum.Enum):
    INF = float("inf")
    NAN = float("nan")


class FloatChoices(BaseModel):
    limit: MixedLimit = MixedLimit.ONE
    unbounded: NonFiniteLimit = NonFiniteLimit.INF
    where: Annotated[NonFiniteLimit, Hint(positional=True)] = NonFiniteLimit.INF


@pytest.mark.parametrize("shell", ["bash", "zsh", "fish"])
def test_non_finite_float_enum_values_are_omitted_from_completions(shell):
    app = App("imgtool", version="1.0")
    app.add(FloatChoices, nothing, name="limits")

    script = made(app, shell)

    assert "1.0" in script
    assert "Infinity" not in script
    assert "NaN" not in script


def test_fish_omits_tabbed_choices_while_bash_and_zsh_keep_them():
    class Tabbed(BaseModel):
        pick: Literal["a\tb", "ok"] = "ok"
        only: Literal["x\ty"] = "x\ty"
        where: Annotated[Literal["p\tq", "fine"], Hint(positional=True)] = "fine"

    class OnlyTabbedPositional(BaseModel):
        where: Annotated[Literal["m\tn"], Hint(positional=True)] = "m\tn"

    app = App("imgtool", version="1.0")
    app.add(Tabbed, nothing, name="tabbed")
    app.add(OnlyTabbedPositional, nothing, name="only")

    fish_script = made(app, "fish")
    bash_script = made(app, "bash")
    zsh_script = made(app, "zsh")

    assert "\t" not in fish_script
    assert " -l pick -x -a '\\'ok\\''" in fish_script
    assert " -l only -x\n" in fish_script
    assert " -n '__imgtool_at \\'tabbed\\'' -a '\\'fine\\''\n" in fish_script
    assert " -n '__imgtool_at \\'only\\'' -a " not in fish_script
    assert "'a\tb'" in bash_script
    assert "'x\ty'" in bash_script
    assert "'p\tq'" in bash_script
    assert "'a\tb'" in zsh_script
    assert "'x\ty'" in zsh_script
    assert "'p\tq'" in zsh_script
