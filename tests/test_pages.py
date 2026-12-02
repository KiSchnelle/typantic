"""A command's page: the reference renderings, every model's page, each rule of it.

The reference renderings are pinned under ``pages/`` and compared byte for
byte; ``pytest --rewrite-pages`` writes them anew from the current output.
"""

import re
import warnings
from collections.abc import Callable
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Any, Literal

import pytest
from catalogue import ALL, FILESYSTEM_ROOT, model_for
from harness import command, invoke
from pydantic import AnyUrl, BaseModel, Field, SecretStr, WithJsonSchema
from pydantic.json_schema import SkipJsonSchema
from reference import make_app

from typantic import pages
from typantic.app import App
from typantic.command import AppError
from typantic.description import ModelError, describe
from typantic.markers import AppliesWhen, Hint, group
from typantic.pages import Entry, Screen

PINNED = Path(__file__).parent / "pages"
CODES = re.compile(r"\x1b\[(?:0|1|2|35)m")
APP = make_app()


def pinned(request, name, text):
    """Compare a text with its pinned file byte for byte, or write it there."""
    path = PINNED / name
    if request.config.getoption("--rewrite-pages"):
        path.write_bytes(text.encode("utf-8"))
    assert text.encode("utf-8") == path.read_bytes()


def listing(page):
    """A page segment by segment, as a pinned file lists it."""
    lines = []
    for line in page:
        shown = [f"{style}:{text!r}" for style, text in line if text.strip()]
        lines.append(" | ".join(shown) if shown else "(empty line)")
    return "".join(f"{line}\n" for line in lines)


def page_of(model, width=80, **keywords):
    """A command's page, as lines of segments."""
    app = App("imgtool")
    app.add(model, "tools:run", name="run", **keywords)
    found = command(app, "run")
    defs = describe(model)["schema"].get("$defs", {})
    return pages.command_page("imgtool run", found.help, found.options(), defs, width)


def text_of(model, width=80, **keywords):
    """A command's page as plain text, without styling."""
    page = page_of(model, width, **keywords)
    return pages.written(page, Screen(width, styled=False, encoding="utf-8"))


def entry_of(model, flag, width=80):
    """The lines of the entry whose headword starts with a flag, to the next."""
    lines = text_of(model, width).splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith(f"  {flag}"))
    end = next(
        (
            i
            for i, line in enumerate(lines[start + 1 :], start + 1)
            if not line.startswith("    ")
        ),
        len(lines),
    )
    return lines[start:end]


def facts_of(model, flag):
    """The facts of an entry, as one text."""
    lines = entry_of(model, flag)
    found = [line for line in lines if line.lstrip().startswith("└")]
    rest = lines[lines.index(found[0]) + 1 :] if found else []
    return " ".join([*(line.split("└ ")[1] for line in found), *map(str.strip, rest)])


# The reference.
@pytest.mark.parametrize("width", [80, 48])
def test_the_reference_page_is_the_pinned_one(request, width):
    ran = invoke(APP, ["resize", "--help"], columns=width)

    assert ran.exit_code == 0
    pinned(request, f"resize-{width}.txt", CODES.sub("", ran.stdout))
    if width == 80:
        pinned(request, "resize-80.ansi", ran.stdout)


@pytest.mark.parametrize("width", [80, 48])
def test_the_reference_page_segment_by_segment(request, width):
    found = command(APP, "resize")
    defs = describe(found.model)["schema"].get("$defs", {})
    page = pages.command_page(
        "imgtool resize", found.help, found.options(), defs, width
    )

    pinned(request, f"resize-{width}.segments", listing(page))


def test_the_reference_page_without_styling_has_spaces_for_dots(request):
    styled = CODES.sub("", invoke(APP, ["resize", "--help"], columns=80).stdout)
    plain = invoke(APP, ["resize", "--help"]).stdout

    pinned(request, "resize-80.plain.txt", plain)
    assert plain == styled.replace("·", " ")
    assert "─" in plain
    assert "└" in plain


def test_the_reference_page_without_utf8_keeps_its_line_lengths(request):
    styled = CODES.sub("", invoke(APP, ["resize", "--help"], columns=80).stdout)
    ascii_styled = invoke(APP, ["resize", "--help"], columns=80, encoding="ascii")
    plain = invoke(APP, ["resize", "--help"], encoding="ascii").stdout

    pinned(request, "resize-80.ascii.txt", plain)
    assert CODES.sub("", ascii_styled.stdout) == styled.translate(
        str.maketrans("─·└", "-.\\"),
    )
    assert plain.isascii()


# Every model: the catalogue at four widths.
def headwords(page):
    """The first word of each line that starts an entry, or the usage line."""
    return [
        line[1][1].partition(" ")[0]
        for line in page
        if len(line) > 1 and line[0] == ("plain", "  ") and line[1][0] == "flag"
    ]


def expected_headwords(options):
    words = ["imgtool"]
    for option in options:
        if option.kind == "nested":
            continue
        if option.kind == "none":
            words.append(option.name)
        elif option.positional:
            words.append(option.name.upper())
        else:
            words.append(option.short or option.flag)
    return sorted([*words, "-h", "--config", "--generate-config"])


def catalogue_pages(refused):
    with pytest.MonkeyPatch.context() as patch, warnings.catch_warnings():
        patch.chdir(FILESYSTEM_ROOT)
        warnings.simplefilter("ignore")
        for entry in ALL:
            model = model_for(entry)
            app = App("imgtool")
            app.add(model, "tools:run", name="run")
            try:
                options = command(app, "run").options()
            except ModelError:
                refused.append(entry.id)
                continue
            defs = describe(model)["schema"].get("$defs", {})
            for width in (40, 60, 80, 100):
                page = pages.command_page("imgtool run", "", options, defs, width)
                yield entry.id, width, options, page


def test_every_catalogue_page_keeps_to_its_width_and_lists_every_setting():
    seen, refused = 0, []
    for entry_id, width, options, page in catalogue_pages(refused):
        seen += 1
        text = pages.written(page, Screen(width, styled=True, encoding="utf-8"))
        for line in CODES.sub("", text).splitlines():
            assert len(line) <= width or " " not in line.strip(), (entry_id, line)
        assert sorted(headwords(page)) == expected_headwords(options), entry_id
        unsettable = [option.name for option in options if option.kind == "none"]
        if unsettable:
            assert "NOT SETTABLE FROM THE COMMAND LINE" in text, entry_id
    assert (seen, len(refused)) == (4 * (len(ALL) - 8), 8)


def test_a_catalogue_entry_the_command_line_refuses_has_no_page():
    app = App("imgtool")
    app.add(model_for(next(e for e in ALL if e.id == "custom-type")), "tools:run")

    with pytest.raises(AppError):
        invoke(app, ["run", "--help"])


def at_least_half(schema):
    schema["minimum"] = Decimal("0.5")


class Pool(BaseModel):
    workers: Literal["auto"] | int = "auto"


def test_a_choice_mixed_with_another_kind_is_no_choice():
    app = App("imgtool")
    app.add(Pool, nothing, name="pool")

    template = invoke(app, ["pool", "--generate-config", "-"]).stdout
    fish = invoke(app, ["--completion", "fish"]).stdout
    ran = invoke(app, ["pool", "--workers", "8"])

    assert "one of" not in template
    assert (
        "pool:--workers') slots=(-) ;;" in invoke(app, ["--completion", "bash"]).stdout
    )
    workers = [line for line in fish.splitlines() if "-l workers" in line]
    assert workers
    assert all(" -a " not in line for line in workers)
    assert (ran.exit_code, ran.settings.workers) == (0, 8)


class Joined(BaseModel):
    ending: str = "\r\n"
    sep: str = "\t"
    level: Annotated[int, Hint(group="Tuning\x1b[2J")] = 1


def test_no_control_character_of_a_default_or_a_group_reaches_the_page():
    text = text_of(Joined)

    assert not re.search(r"[\x00-\x09\x0b-\x1f\x7f-\x9f]", text)
    assert "default \\x0d\\x0a" in text
    assert "default \\x09" in text


class Grown(BaseModel):
    """Grow the image."""

    factor: Annotated[float, Field(json_schema_extra=at_least_half)] = 1.0


def test_a_bound_with_no_json_form_is_shown_as_its_text_on_the_page_and_template():
    app = App("imgtool")
    app.add(Grown, nothing, name="grow")

    page = invoke(app, ["grow", "--help"])
    template = invoke(app, ["grow", "--generate-config", "-"])

    assert (page.exit_code, page.stderr) == (0, "")
    assert (
        "  --factor <float>\n                            └ at least 0.5; default "
        in (page.stdout)
    )
    assert (template.exit_code, template.stderr) == (0, "")
    assert "## └ at least 0.5\n#factor: 1.0\n" in template.stdout


# The three shapes of an entry, each with and without its lines.
HEAD = (("flag", "--level"), ("plain", " <int>"))
FACTS = ((("mark", "default "), ("plain", "5")),)


@pytest.mark.parametrize(
    ("entry", "width", "lines"),
    [
        (
            Entry(HEAD, ("Level.",), FACTS),
            80,
            [
                "  --level <int> · · · · · · · Level.",
                "                            └ default 5",
            ],
        ),
        (Entry(HEAD, ("Level.",)), 80, ["  --level <int> · · · · · · · Level."]),
        (
            Entry(HEAD, (), FACTS),
            80,
            ["  --level <int>", "                            └ default 5"],
        ),
        (Entry(HEAD), 80, ["  --level <int>"]),
        (
            Entry(HEAD, ("Level.",), FACTS),
            48,
            ["  --level <int>", "      Level.", "    └ default 5"],
        ),
        (Entry(HEAD, ("Level.",)), 48, ["  --level <int>", "      Level."]),
        (Entry(HEAD, (), FACTS), 48, ["  --level <int>", "    └ default 5"]),
        (Entry(HEAD), 48, ["  --level <int>"]),
        (
            Entry((("flag", "--a-flag-too-long-for-the-stop"),), ("Level.",), FACTS),
            80,
            [
                "  --a-flag-too-long-for-the-stop",
                "                              Level.",
                "                            └ default 5",
            ],
        ),
        (
            Entry((("flag", "--a-flag-too-long-for-the-stop"),), ("Level.",)),
            80,
            [
                "  --a-flag-too-long-for-the-stop",
                "                              Level.",
            ],
        ),
        (
            Entry((("flag", "--a-flag-too-long-for-the-stop"),), (), FACTS),
            80,
            [
                "  --a-flag-too-long-for-the-stop",
                "                            └ default 5",
            ],
        ),
        (
            Entry((("flag", "--a-flag-too-long-for-the-stop"),)),
            80,
            ["  --a-flag-too-long-for-the-stop"],
        ),
    ],
    ids=[
        "leadered",
        "leadered without facts",
        "leadered without a description",
        "leadered without both",
        "hanging",
        "hanging without facts",
        "hanging without a description",
        "hanging without both",
        "overflow",
        "overflow without facts",
        "overflow without a description",
        "overflow without both",
    ],
)
def test_every_shape_of_an_entry(entry, width, lines):
    shaped, _ = pages._shaped(entry, width)
    page = pages.written(tuple(shaped), Screen(width, styled=True, encoding="utf-8"))

    assert CODES.sub("", page).splitlines() == lines


@pytest.mark.parametrize(
    ("head", "leader"),
    [
        ("--abcdefghijklmnopqrstu", " · · "),
        ("--abcdefghijklmnopqrstuv", "    "),
        ("--abcdefghijklmnopqrstuvw", "   "),
        ("--abcdefghijklmnopqrstuvwx", "  "),
        ("--abcdefghijklmnopqrstuvwxy", " "),
    ],
)
def test_a_leader_has_two_dots_or_spaces_and_a_headword_ends_by_column_28(
    head,
    leader,
):
    shaped, _ = pages._shaped(Entry((("flag", head),), ("Text.",)), 80)

    assert shaped[0][-2:] == (("rule", leader), ("plain", "Text."))
    assert len(f"  {head}{leader}") == pages.STOP


def test_a_headword_past_column_28_overflows():
    shaped, _ = pages._shaped(Entry((("flag", "--" + "a" * 26),), ("Text.",)), 80)

    assert shaped[1] == (("plain", " " * 30), ("plain", "Text."))


# Every kind of option, and its placeholder.
class Window(BaseModel):
    low: int = 0
    high: int = 1


class Kinds(BaseModel):
    source: Annotated[Path, Hint(positional=True)]
    files: Annotated[list[Path], Hint(positional=True)] = []
    fast: bool = False
    level: Annotated[int, Hint(short="-l")] = 5
    ratio: float = 0.5
    name: str = "x"
    data: bytes = b""
    when: datetime | None = None
    link: AnyUrl | None = None
    either: int | str = 1
    anything: Any = None
    mode: Literal["fast", "safe"] = "fast"
    tags: list[str] = []
    size: tuple[int, int] = (640, 480)
    weights: dict[str, float] = {}
    window: Window | None = None
    crop: Window = Window(high=5)
    token: SecretStr | None = None
    login: tuple[str, SecretStr] | None = None
    hidden: SkipJsonSchema[int] = 1
    hook: int | Callable[[], int] = 1
    shaped: Annotated[object, WithJsonSchema({"type": "string", "format": "x-y"})] = ""


@pytest.mark.parametrize(
    ("flag", "head"),
    [
        ("SOURCE", "SOURCE <path>"),
        ("FILES", "FILES <path> ..."),
        ("--fast", "--fast / --no-fast"),
        ("-l", "-l, --level <int>"),
        ("--ratio", "--ratio <float>"),
        ("--name", "--name <text>"),
        ("--data", "--data <bytes>"),
        ("--when", "--when <datetime>"),
        ("--link", "--link <url>"),
        ("--either", "--either <int|text>"),
        ("--anything", "--anything <value>"),
        ("--mode", "--mode <fast|safe>"),
        ("--tags", "--tags <text>"),
        ("--size", "--size <int> <int>"),
        ("--weights", "--weights <json|@file>"),
        ("--window-low", "--window-low <int>"),
        ("--crop", "--crop <json|@file>"),
        ("--token", "--token <text|@file>"),
        ("--login", "--login <json|@file>"),
        ("--shaped", "--shaped <x-y>"),
        ("--hook", "--hook <int>"),
    ],
)
def test_every_kind_of_option_has_its_headword(flag, head):
    assert entry_of(Kinds, flag)[0] == f"  {head}"


class Kept(BaseModel):
    files: Annotated[list[Path], Hint(positional=True), Field(description="Images.")]
    classes: Annotated[list[int], Field(description="Keep only these classes.")] = []


def test_a_repeated_option_shows_one_value_and_says_its_flag_is_repeated():
    assert entry_of(Kept, "FILES") == [
        "  FILES <path> ...            Images.",
        "                            └ required",
    ]
    assert entry_of(Kept, "--classes") == [
        "  --classes <int>             Keep only these classes.",
        "                            └ repeat the flag for each value; default []",
    ]
    assert entry_of(Kept, "--classes", 48) == [
        "  --classes <int>",
        "      Keep only these classes.",
        "    └ repeat the flag for each value; default []",
    ]


def test_the_sections_are_in_their_order_and_name_what_cannot_be_set():
    labels = [
        line.partition(" ─")[0]
        for line in text_of(Kinds).splitlines()
        if line[:1].isupper() and "─" in line
    ]

    assert labels == [
        "USAGE",
        "ARGUMENTS",
        "OPTIONS",
        "WINDOW (--window-*)",
        "HELP",
        "NOT SETTABLE FROM THE COMMAND LINE",
    ]
    assert "\n  imgtool run [OPTIONS] SOURCE [FILES ...]\n" in text_of(Kinds)
    assert entry_of(Kinds, "hidden") == [
        "  hidden                      pydantic's schema leaves it out",
    ]


def section_of(text, label):
    """The lines of a section, without its label."""
    lines = text.splitlines()
    at = lines.index(next(line for line in lines if line.startswith(f"{label} ")))
    end = lines.index("", at) if "" in lines[at:] else len(lines)
    return lines[at + 1 : end]


def test_an_optional_nested_model_says_it_is_set_only_when_given():
    assert section_of(text_of(Kinds), "WINDOW")[0] == (
        "  Not set unless one of these is given; the others then take the defaults "
        "shown."
    )
    assert section_of(text_of(Kinds, 60), "WINDOW")[:2] == [
        "  Not set unless one of these is given; the others then take",
        "  the defaults shown.",
    ]


class Band(BaseModel):
    low: int = 0
    high: int = 1


class Credentials(BaseModel):
    user: str = "guest"
    password: SecretStr | None = None


class View(BaseModel):
    """View an image."""

    mode: Literal["raw", "banded"] = "raw"
    band: Annotated[
        Band | None,
        AppliesWhen(mode="banded"),
        Field(description="Intensity band.\n\nLeft out, no band is applied."),
    ] = None
    login: Credentials | None = None
    kept: Annotated[Band, Field(description="The band kept.")] = Band()


def test_a_nested_models_section_starts_with_its_description_and_condition():
    text = text_of(View)

    assert section_of(text, "BAND")[:4] == [
        "  Intensity band.",
        "  Left out, no band is applied.",
        (
            "  Only with --mode banded. Not set unless one of these is given; the "
            "others then"
        ),
        "  take the defaults shown.",
    ]
    assert section_of(text, "KEPT")[:2] == ["  The band kept.", "  --kept-low <int>"]
    assert "\x1b[35mOnly with --mode banded.\x1b[0m" in pages.written(
        page_of(View), Screen(80, styled=True, encoding="utf-8")
    )


class ViewEither(BaseModel):
    mode: Literal["raw", "banded"] = "raw"
    fast: bool = False
    band: Annotated[
        Band | None,
        AppliesWhen(mode="banded") | AppliesWhen(fast=True),
        Field(description="Intensity band."),
    ] = None


def test_a_nested_models_section_names_each_alternative_of_its_condition():
    assert section_of(text_of(ViewEither), "BAND")[:3] == [
        "  Intensity band.",
        (
            "  Only with --mode banded, or with --fast. Not set unless one of these "
            "is given;"
        ),
        "  the others then take the defaults shown.",
    ]


def test_an_optional_nested_model_that_holds_a_secret_says_it_is_set_only_when_given():
    app = App("imgtool")
    app.add(View, nothing, name="view")

    assert invoke(app, ["view"]).settings.login is None
    assert section_of(text_of(View), "LOGIN")[0] == (
        "  Not set unless one of these is given; the others then take the defaults "
        "shown."
    )


@group("Output")
class Exported(BaseModel):
    folder: Path = Path("out")
    overwrite: bool = False


class Export(Exported):
    """Export every image.

    The rest of a docstring is not on the page.
    """

    level: int = 5
    notes: Annotated[str, Hint(group="Notes")] = ""
    window: Window = Window()
    pick: Annotated[Window, Hint(flag="--area")] = Window()


def test_a_label_too_long_for_its_hairline_is_wrapped_without_one():
    class Labelled(BaseModel):
        level: Annotated[int, Hint(group="Settings of the level of compression")] = 1

    lines = text_of(Labelled, 40).splitlines()

    assert lines[lines.index("SETTINGS OF THE LEVEL OF COMPRESSION ───") + 1] == (
        "  --level <int>"
    )
    assert "SETTINGS OF THE LEVEL OF" in text_of(Labelled, 100)
    assert pages._label("SETTINGS OF THE LEVEL OF THE COMPRESSION", 40) == [
        (("head", "SETTINGS OF THE LEVEL OF THE COMPRESSION"),),
    ]
    assert pages._label("SETTINGS OF THE LEVEL OF THE COMPRESSION AND MORE", 40) == [
        (("head", "SETTINGS OF THE LEVEL OF THE COMPRESSION"),),
        (("plain", ""), ("head", "AND MORE"), ("rule", " " + "─" * 31)),
    ]


def test_groups_follow_the_options_and_nested_models_the_groups():
    text = text_of(Export)

    assert text.startswith("Export every image.\n\nUSAGE ─")
    assert "The rest of a docstring" not in text
    assert [line.partition(" ─")[0] for line in text.splitlines() if " ──" in line] == [
        "USAGE",
        "OPTIONS",
        "OUTPUT",
        "NOTES",
        "WINDOW (--window-*)",
        "PICK (--area-*)",
        "HELP",
    ]
    assert "Not set unless" not in text


# The facts, and their order.
class Facts(BaseModel):
    mode: Literal["fast", "exact", "slow"] = "fast"
    fast: bool = False
    format: Literal["png", "jpeg"] = "png"
    needed: int
    port: Annotated[int, Field(ge=1, le=65535)] = 8080
    above: Annotated[float, Field(gt=0)] = 1.0
    below: Annotated[float, Field(lt=1)] = 0.5
    between: Annotated[float, Field(gt=0, le=1)] = 0.5
    most: Annotated[int, Field(le=9)] = 1
    code: Annotated[str, Field(min_length=3, max_length=8)] = "abc"
    short: Annotated[str, Field(max_length=8)] = "abc"
    long: Annotated[str, Field(min_length=3)] = "abc"
    ratios: list[Annotated[float, Field(ge=0)]] = []
    label: str | None = "x"
    empty: str = ""
    off: bool = False
    on: bool = True
    maybe: bool | None = None
    told: bool | None = True
    factory: list[int] = Field(default_factory=list)
    endless: float = float("inf")
    sizes: tuple[int, int] = (640, 480)
    quality: Annotated[int, AppliesWhen(format="jpeg")] = 90
    careful: Annotated[int, AppliesWhen(mode=("exact", "slow"))] = 1
    both: Annotated[int, AppliesWhen(format="jpeg", fast=True)] = 1
    slow: Annotated[int, AppliesWhen(fast=False)] = 1
    token: Annotated[SecretStr, Hint(envvar="IMGTOOL_TOKEN")]
    key: Annotated[SecretStr | None, Field(examples=["planted-example"])] = SecretStr(
        "planted-default",
    )
    host: Annotated[str, Hint(envvar="IMGTOOL_HOST")] = "localhost"
    padded: Annotated[str, Hint(envvar="IMGTOOL_PADDED")] = " padded "


@pytest.mark.parametrize(
    ("flag", "facts"),
    [
        ("--needed", "required"),
        ("--port", "1 to 65535; default 8080"),
        ("--above", "more than 0; default 1.0"),
        ("--below", "less than 1; default 0.5"),
        ("--between", "more than 0 and at most 1; default 0.5"),
        ("--most", "at most 9; default 1"),
        ("--code", "3 to 8 characters; default abc"),
        ("--short", "at most 8 characters; default abc"),
        ("--long", "at least 3 characters; default abc"),
        ("--ratios", "repeat the flag for each value; at least 0; default []"),
        ("--label", "default x; --label=null for none"),
        ("--empty", 'default ""'),
        ("--off", "default off"),
        ("--on", "default on"),
        ("--maybe", "default none"),
        ("--told", "default on; --told=null for none"),
        ("--factory", "repeat the flag for each value; default computed when run"),
        ("--endless", "default set, not shown"),
        ("--sizes", "default [640,480]"),
        ("--quality", "only with --format jpeg; default 90"),
        ("--careful", "only with --mode exact or slow; default 1"),
        ("--both", "only with --format jpeg and --fast; default 1"),
        ("--slow", "only with --no-fast; default 1"),
        (
            "--token",
            (
                "required; secret, never shown; env IMGTOOL_TOKEN or --token @FILE "
                "to read it from a file"
            ),
        ),
        ("--key", "secret, never shown or --key @FILE to read it from a file"),
        ("--host", "default localhost; env IMGTOOL_HOST"),
        ("--padded", "default  padded ; env IMGTOOL_PADDED"),
    ],
)
def test_each_fact_is_said_in_its_words_and_order(flag, facts):
    assert facts_of(Facts, flag) == facts


def test_a_secrets_default_and_example_never_appear():
    text = text_of(Facts) + text_of(Facts, 48)

    assert "planted" not in text


class Ranked(BaseModel):
    mode: Annotated[Literal["fast", "exact"], Hint(positional=True)] = "fast"
    level: Annotated[int, AppliesWhen(mode="exact")] = 1
    nothing: Literal["a"] | None = "a"
    first: Annotated[int, AppliesWhen(nothing=None)] = 1
    each: Annotated[str | None, Hint(positional=True)] = "x"


class Alternatives(BaseModel):
    mode: Literal["fast", "exact", "slow"] = "fast"
    fast: bool = False
    format: Literal["png", "jpeg"] = "png"
    strip: Annotated[int, AppliesWhen(fast=True) | AppliesWhen(format="jpeg")] = 1
    sharpen: Annotated[
        int,
        AppliesWhen.any(format="jpeg", fast=False, mode=("exact", "slow")),
    ] = 1
    both: Annotated[
        int,
        AppliesWhen(format="jpeg", fast=True) | AppliesWhen(mode="exact"),
        AppliesWhen(fast=True),
    ] = 1


@pytest.mark.parametrize(
    ("flag", "facts"),
    [
        ("--strip", "only with --fast, or with --format jpeg; default 1"),
        (
            "--sharpen",
            (
                "only with --format jpeg, or with --no-fast, or with --mode exact or "
                "slow; default 1"
            ),
        ),
        (
            "--both",
            (
                "only with --format jpeg and --fast, or with --mode exact and --fast; "
                "default 1"
            ),
        ),
    ],
)
def test_each_alternative_of_a_condition_is_said(flag, facts):
    assert facts_of(Alternatives, flag) == facts


def test_a_condition_on_a_positional_or_on_null_is_said_too():
    assert facts_of(Ranked, "--level") == "only with MODE exact; default 1"
    assert facts_of(Ranked, "--first") == "only with --nothing null; default 1"
    assert facts_of(Ranked, "EACH") == "default x; null for none"


class Nested(BaseModel):
    mode: Literal["fast", "exact"] = "fast"
    level: Annotated[int, AppliesWhen(mode="exact")] = 1


class Holding(BaseModel):
    inner: Nested | None = None


def test_a_condition_inside_a_nested_model_names_its_flag():
    assert facts_of(Holding, "--inner-level") == (
        "only with --inner-mode exact; default 1"
    )


def test_file_only_condition_escapes_control_characters_in_control_keys():
    class ControlAliased(BaseModel):
        mode: Annotated[Literal["a", "b"], Hint(flag="--mode")] = Field(
            "a", alias="mode\nevil: 1\x1b[31m"
        )
        level: Annotated[int, AppliesWhen(mode="b")] = 1

    app = App("imgtool")
    app.add(ControlAliased, nothing, name="run", file_only=True)
    options = command(app, "run").options()
    defs = describe(ControlAliased)["schema"].get("$defs", {})
    level = next(option for option in options if option.name == "level")

    found = pages.facts(level, options, defs, file_only=True)

    assert found == ("only with mode\\x0aevil: 1\\x1b[31m b",)


# A long choice.
class Choosing(BaseModel):
    colour: Literal[
        "red", "green", "blue", "cyan", "magenta", "yellow", "black", "white"
    ] = "red"
    tone: Literal["warm", "cold"] = "warm"
    colours: list[Literal["red", "green", "blue", "cyan", "magenta"]] = []


def test_a_long_choice_is_a_choice_with_its_values_as_a_fact():
    assert entry_of(Choosing, "--colour") == [
        "  --colour <choice>",
        "                            └ one of red, green, blue, cyan, magenta, yellow,",
        "                              black, white; default red",
    ]
    assert entry_of(Choosing, "--tone")[0] == "  --tone <warm|cold>"
    assert entry_of(Choosing, "--colours") == [
        "  --colours <choice>",
        "                            └ repeat the flag for each value;",
        f"{' ' * 30}one of red, green, blue, cyan, magenta; default []",
    ]


class Spaced(BaseModel):
    pick: Literal[" lead", "a middle value", "another middle value", "trail "]


def test_a_fact_longer_than_a_line_breaks_at_its_spaces_and_keeps_the_others():
    assert entry_of(Spaced, "--pick", 48) == [
        "  --pick <choice>",
        "    └ required; one of  lead, a middle value,",
        "      another middle value, trail",
    ]


# A long section, and descriptions as text.
HOSTILE = (
    "Brackets [bold]x[/bold], markup <b>y</b> and an escape \x1b[31mred\x1b[0m; a "
    "carriage return\rand a backspace\x08 and a CSI\x9b2J.\n\n"
    "A second paragraph with a word "
    "averyveryveryveryveryveryveryveryveryveryverylongwordthatfitsnoline in it."
)


class Described(BaseModel):
    plain: Annotated[int, Field(description="One line.")] = 1
    hostile: Annotated[int, Field(description=HOSTILE)] = 1
    other: Annotated[int, Field(description="Another.")] = 1
    mode: Annotated[Literal["a\x1b[2Jb", "c"], Field(description="Mode.")] = "c"


@group("Short")
class Brief(BaseModel):
    one: Annotated[int, Field(description="One line.")] = 1
    two: Annotated[int, Field(description="Another line.")] = 2


class Sections(Described, Brief):
    pass


def test_a_section_with_a_long_description_parts_its_entries():
    lines = text_of(Sections).splitlines()
    options = lines.index(next(line for line in lines if line.startswith("OPTIONS")))
    short = lines.index(next(line for line in lines if line.startswith("SHORT")))

    assert lines[options + 2] == "                            └ default 1"
    assert lines[options + 3] == ""
    assert lines[short + 1 : short + 5] == [
        "  --one <int>                 One line.",
        "                            └ default 1",
        "  --two <int>                 Another line.",
        "                            └ default 2",
    ]


@pytest.mark.parametrize("width", [40, 60, 80, 100])
def test_nothing_in_a_models_text_is_interpreted(width):
    page = page_of(Described, width)
    styled = pages.written(page, Screen(width, styled=True, encoding="utf-8"))
    text = CODES.sub("", styled)

    assert not re.search(r"[\x00-\x09\x0b-\x1f\x7f-\x9f]", text)
    assert "[bold]x[/bold], markup <b>y</b> and an escape \\x1b[31mred\\x1b[0m;" in (
        " ".join(text.split())
    )
    assert "a carriage return and a backspace\\x08 and a CSI\\x9b2J." in (
        " ".join(text.split())
    )
    assert "<a\\x1b[2Jb|c>" in text
    for line in text.splitlines():
        assert len(line) <= width or " " not in line.strip()


def test_each_paragraph_of_a_description_starts_a_line():
    lines = entry_of(Described, "--hostile", 100)
    second = next(i for i, line in enumerate(lines) if "second" in line)

    assert (
        lines[second] == "                              A second paragraph with a word"
    )
    assert lines[second + 1].strip().startswith("averyvery")
    assert lines[second - 1].endswith("CSI\\x9b2J.")


def test_an_encoding_that_cannot_write_a_character_writes_a_question_mark():
    class Spelled(BaseModel):
        size: Annotated[int, Field(description="Größe in Pixeln.")] = 1

    page = page_of(Spelled)

    ascii_screen = Screen(80, styled=False, encoding="ascii")
    latin = Screen(80, styled=False, encoding="latin-1")

    assert "Gr??e in Pixeln." in pages.written(page, ascii_screen)
    assert "Größe in Pixeln." in pages.written(page, latin)


# The screen a page is written for.
@pytest.mark.parametrize(
    ("columns", "env", "screen"),
    [
        (None, {}, Screen(80, styled=False, encoding="utf-8")),
        (None, {"COLUMNS": "60"}, Screen(80, styled=False, encoding="utf-8")),
        (120, {}, Screen(100, styled=True, encoding="utf-8")),
        (20, {}, Screen(40, styled=True, encoding="utf-8")),
        (70, {"COLUMNS": "50"}, Screen(50, styled=True, encoding="utf-8")),
        (70, {"COLUMNS": "0"}, Screen(70, styled=True, encoding="utf-8")),
        (70, {"COLUMNS": "wide"}, Screen(70, styled=True, encoding="utf-8")),
        (70, {"NO_COLOR": "1"}, Screen(70, styled=False, encoding="utf-8")),
        (70, {"NO_COLOR": ""}, Screen(70, styled=True, encoding="utf-8")),
        (70, {"TERM": "dumb"}, Screen(70, styled=False, encoding="utf-8")),
        (70, {"TERM": "xterm"}, Screen(70, styled=True, encoding="utf-8")),
    ],
)
def test_the_screen_is_the_terminals_or_80_columns_unstyled(columns, env, screen):
    assert pages.screen(columns=columns, env=env, encoding="utf-8") == screen


def test_a_page_is_laid_out_for_the_screen_invoke_is_given():
    narrow = invoke(APP, ["resize", "--help"], columns=48, env={"NO_COLOR": "1"})

    assert "\x1b" not in narrow.stdout
    assert "\n  --width <int>\n      Width in pixels.\n" in narrow.stdout


# The app's page and a group's.
def test_the_tools_page_is_the_pinned_one(request):
    ran = invoke(APP, ["--help"], columns=80)

    pinned(request, "imgtool-80.txt", CODES.sub("", ran.stdout))


def nothing(settings):
    return None


class Summarised(BaseModel):
    """Import the images.

    Further paragraphs stay off the list of commands.
    """


def test_a_groups_page_hangs_and_lists_a_group_without_a_summary():
    app = App("imgtool")
    app.add(Summarised, nothing, name="import images")
    app.add(Summarised, nothing, name="import labels later")
    app.add(Summarised, nothing, name="import secrets", hidden=True)
    app.add(Summarised, nothing, name="clean", hidden=True)

    tool = invoke(app, ["--help"], columns=48).stdout
    group = invoke(app, ["import", "--help"], columns=48, env={"NO_COLOR": "1"})

    assert "\n  import\n\nOPTIONS " in CODES.sub("", tool)
    assert "clean" not in tool
    assert group.stdout == (
        "USAGE " + "─" * 42 + "\n"
        "  imgtool import [OPTIONS] COMMAND\n"
        "\n"
        "COMMANDS " + "─" * 39 + "\n"
        "  images\n"
        "      Import the images.\n"
        "  labels\n"
        "\n"
        "HELP " + "─" * 43 + "\n"
        "  -h, --help\n"
        "      Show this page.\n"
    )


def test_the_tools_help_and_a_groups_text_start_their_pages_and_describe_a_group():
    app = App(
        "imgtool",
        help="Prepare images for training.\n\nIt resizes and imports them.",
        groups={
            "import": "Bring images in.\n\nFrom a folder or a server.",
            "import remote": "From a server.",
        },
    )
    app.add(Summarised, nothing, name="import images")
    app.add(Summarised, nothing, name="import remote labels")
    shown = {"columns": 48, "env": {"NO_COLOR": "1"}}

    tool = invoke(app, ["--help"], **shown).stdout
    group = invoke(app, ["import", "--help"], **shown).stdout
    inner = invoke(app, ["import", "remote", "--help"], **shown).stdout

    assert tool.startswith("Prepare images for training.\n\nUSAGE ")
    assert "\n  import\n      Bring images in.\n" in tool
    assert "It resizes" not in tool
    assert group.startswith("Bring images in.\n\nUSAGE ")
    assert "\n  remote\n      From a server.\n" in group
    assert "From a folder" not in group
    assert inner.startswith("From a server.\n\nUSAGE ")


def test_the_tools_help_and_a_groups_text_are_shown_as_they_are_written():
    app = App(
        "imgtool",
        help="\x1b[31mred [bold]not bold[/bold]",
        groups={"import": "In \x1b[2Jcleared"},
    )
    app.add(Summarised, nothing, name="import images")

    tool = invoke(app, ["--help"], columns=80, env={"TERM": "xterm"}).stdout

    assert CODES.sub("", tool).startswith("\\x1b[31mred [bold]not bold[/bold]\n")
    assert "In \\x1b[2Jcleared" in CODES.sub("", tool)


def test_a_root_commands_page_starts_with_the_tools_help_where_it_has_one():
    described = App("imgtool", help="Serve the images of a folder.")
    described.add(Summarised, nothing, name="")
    plain = App("imgtool")
    plain.add(Summarised, nothing, name="")

    assert invoke(described, ["--help"]).stdout.startswith(
        "Serve the images of a folder.\n\nUSAGE "
    )
    assert invoke(plain, ["--help"]).stdout.startswith("Import the images.\n\nUSAGE ")


def test_an_app_without_a_command_to_list_has_no_commands_section():
    app = App("imgtool")
    app.add(Summarised, nothing, name="clean", hidden=True)

    page = invoke(app, []).stderr

    assert "COMMANDS" not in page
    assert page.startswith("USAGE ")


class LeafOnly(BaseModel):
    x: int = 1


class MidContainer(BaseModel):
    """Middle layer description."""

    leaf: LeafOnly = LeafOnly()


class PlainMid(BaseModel):
    leaf: LeafOnly = LeafOnly()


class EmptySub(BaseModel):
    hidden: SkipJsonSchema[int] = 1


class DeepNestedHost(BaseModel):
    mode: Literal["a", "b"] = "a"
    mid: Annotated[
        MidContainer | None,
        AppliesWhen(mode="b"),
        Field(description="Intermediate section."),
    ] = None
    doc_mid: MidContainer = MidContainer()
    plain_mid: PlainMid = PlainMid()
    empty: Annotated[EmptySub | None, Field(description="Nothing here.")] = None


def test_intermediate_nested_model_with_only_deeper_nested_models_keeps_its_intro():
    text = text_of(DeepNestedHost)

    assert "MID (--mid-*) ─" in text
    assert section_of(text, "MID (--mid-*)") == [
        "  Intermediate section.",
        (
            "  Only with --mode b. Not set unless one of these is given; the others "
            "then take"
        ),
        "  the defaults shown.",
    ]
    assert "DOC_MID (--doc-mid-*) ─" in text
    assert section_of(text, "DOC_MID (--doc-mid-*)") == [
        "  Middle layer description.",
    ]
    assert "PLAIN_MID (--plain-mid-*)" not in text
    assert "EMPTY (--empty-*)" not in text
    assert text.index("MID (--mid-*)") < text.index("MID.LEAF (--mid-leaf-*)")


class MixedChoiceAndBounds(BaseModel):
    pick: Literal["a", "b"] | Callable[[], int] = "a"
    long_pick: (
        Literal["alpha", "bravo", "charlie", "delta", "echo", "foxtrot"]
        | Callable[[], int]
    ) = "alpha"
    strict_low: Annotated[float, Field(ge=0, gt=0, le=1)] = 0.5
    strict_high: Annotated[float, Field(ge=0, le=10, lt=9)] = 5.0
    fmt: Literal["", "csv"] = ""
    opt: Annotated[int, AppliesWhen(fmt="")] = 1


def test_choices_ranges_and_empty_string_condition_render_cleanly():
    app = App("imgtool")
    app.add(MixedChoiceAndBounds, nothing, name="run")
    found = command(app, "run")
    opts = found.options()
    defs = describe(MixedChoiceAndBounds)["schema"].get("$defs", {})
    pick = next(o for o in opts if o.name == "pick")
    opt = next(o for o in opts if o.name == "opt")

    assert pages.choices(pick.places[0], defs) == ["a", "b"]
    assert entry_of(MixedChoiceAndBounds, "--long-pick")[0] == "  --long-pick <choice>"
    assert "one of alpha, bravo, charlie, delta, echo, foxtrot" in facts_of(
        MixedChoiceAndBounds, "--long-pick"
    )
    assert facts_of(MixedChoiceAndBounds, "--strict-low") == (
        "at least 0 and more than 0 and at most 1; default 0.5"
    )
    assert facts_of(MixedChoiceAndBounds, "--strict-high") == (
        "at least 0 and at most 10 and less than 9; default 5.0"
    )
    assert entry_of(MixedChoiceAndBounds, "--fmt")[0] == '  --fmt <""|csv>'
    assert facts_of(MixedChoiceAndBounds, "--opt") == 'only with --fmt ""; default 1'
    assert pages.facts(opt, opts, defs, file_only=True) == ('only with fmt ""',)


class DocNested(BaseModel):
    """Docstring on nested model."""

    low: int = 0


class DocOptional(BaseModel):
    """Docstring on optional nested model."""

    high: int = 1


class DocHost(BaseModel):
    direct: DocNested = DocNested()
    optional: DocOptional | None = None
    overridden: DocNested = Field(DocNested(), description="Field override.")
    titled: Annotated[int, Hint(group="Tuning\x1b[2J\nline")] = 1


def test_ref_descriptions_and_lowercase_control_escapes_in_group_headings():
    text = text_of(DocHost)

    assert section_of(text, "DIRECT (--direct-*)")[0] == "  Docstring on nested model."
    assert section_of(text, "OPTIONAL (--optional-*)")[:2] == [
        "  Docstring on optional nested model.",
        (
            "  Not set unless one of these is given; the others then take the defaults "
            "shown."
        ),
    ]
    assert section_of(text, "OVERRIDDEN (--overridden-*)")[0] == "  Field override."
    assert "TUNING\\x1b[2J\\x0aLINE " in text
    assert "\\X1B" not in text
    assert "\\X0A" not in text
