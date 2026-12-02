"""The config template: the reference file, each rule of its layout, writing it."""

import datetime as dt
import math
import re
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Literal

import pytest
import yaml
from harness import invoke
from pydantic import BaseModel, Field, RootModel, SecretStr, WithJsonSchema
from pydantic.json_schema import SkipJsonSchema
from reference import Prepared, Window, make_template_app

from typantic.app import App
from typantic.documents import read_file
from typantic.markers import AppliesWhen, Hint, group

PINNED = Path(__file__).parent / "templates"
APP = make_template_app()
NOT_INSTALLED = "imgtool-cli"
"""An app no installed distribution is named like, so that it has no version."""


def written_for(model, *, version=None, name="run", app_name="imgtool", **keywords):
    app = App(app_name, version=version)
    app.add(model, nothing, name=name, **keywords)
    ran = invoke(app, [*name.split(), "--generate-config", "-"])
    assert (ran.exit_code, ran.stderr) == (0, "")
    return ran.stdout


def nothing(settings):
    return None


def uncommented(text):
    """The template with the one ``#`` of every setting's line deleted."""
    return re.sub(r"^#(?!#)", "", text, flags=re.MULTILINE)


def read_back(tmp_path, text):
    path = tmp_path / "back.yaml"
    path.write_text(text, encoding="utf-8")
    return read_file(str(path))


# The reference template, and the same file prepared for a run.
def test_the_reference_template_is_written_byte_for_byte():
    ran = invoke(APP, ["resize", "--generate-config", "-"])

    assert ran.exit_code == 0
    assert ran.stdout.encode("utf-8") == (PINNED / "resize.yaml").read_bytes()


def test_the_reference_file_a_user_prepared_runs_as_they_set_it():
    path = PINNED / "resize-prepared.yaml"

    ran = invoke(APP, ["resize", "--config", str(path)])

    assert (ran.exit_code, ran.stderr) == (0, "")
    assert ran.settings == Prepared(
        source=Path("./photos"),
        format="jpeg",
        quality=80,
        tags=["holiday", "beach"],
        window=Window(low=10, high=200),
    )


def test_the_reference_template_read_back_as_it_is_sets_nothing(tmp_path):
    path = tmp_path / "job.yaml"
    path.write_bytes((PINNED / "resize.yaml").read_bytes())

    ran = invoke(APP, ["resize", "--config", str(path), "photos"])

    assert ran.exit_code == 0
    assert ran.stderr == (
        f"warning: {path} sets nothing; every line in it is a comment\n"
    )
    assert ran.settings == Prepared(source=Path("photos"))


def test_the_reference_template_with_every_line_uncommented(tmp_path):
    path = tmp_path / "job.yaml"
    path.write_text(uncommented((PINNED / "resize.yaml").read_text()), "utf-8")

    ran = invoke(APP, ["resize", "--config", str(path)])

    assert ran.exit_code == 2
    assert ran.stderr == (
        f"error: {path}: source: Input is not a valid path for {Path}\n"
    )


# Rule 1: two kinds of comment.
def test_every_line_is_a_note_a_setting_or_empty():
    for line in (PINNED / "resize.yaml").read_text().splitlines():
        assert line == "" or line.startswith(("##", "#")), line
        if line.startswith("#") and not line.startswith("##"):
            assert re.fullmatch(r"#[a-z_]+:( .+)?", line), line


# Rule 2: the header.
class Bare(BaseModel):
    count: int = 1


def test_the_header_names_the_version_and_the_required_settings_where_there_are():
    with_version = written_for(Bare, version="2.0", name="clean up")
    without = written_for(Bare, app_name=NOT_INSTALLED)

    assert with_version.startswith(
        "## Settings for: imgtool clean up --config FILE   (written by imgtool 2.0)\n"
        "##\n"
        "## Nothing in this file is set yet."
    )
    assert without.startswith(
        "## Settings for: imgtool-cli run --config FILE\n##\n## Nothing"
    )
    assert "Required" not in without
    assert without.endswith(
        "the value you gave it. Flags win over this file.\n\n#count: 1\n"
    )


class Inside(BaseModel):
    level: Annotated[int, Hint(envvar="IMGTOOL_LEVEL")] = 1


class Read(BaseModel):
    window: Inside | None = None


def test_the_header_names_variables_only_where_a_setting_reads_one():
    without = written_for(Bare)
    within = written_for(Read)

    assert "environment variables" not in without
    assert "## the value you gave it. Flags win over this file.\n" in without
    assert (
        "## the value you gave it. Flags and environment variables win over this "
        "file.\n"
    ) in within


# Rule 3: an entry's notes and facts.
class Described(BaseModel):
    """Export every image.

    The rest of the docstring is not shown.
    """

    level: Annotated[
        int,
        Field(
            ge=1,
            le=9,
            description=(
                "How hard to compress.\n\nA higher level makes smaller files and "
                "takes longer; the files are read the same way whatever the level "
                "they were written at, so it can change from one run to the next."
            ),
        ),
        Hint(envvar="EXPORT_LEVEL"),
    ] = 5
    label: str | None = Field("x", description="A " + "word" * 30 + " alone.")
    mode: Literal["fast", "exact", "careful", "thorough", "complete"] = "fast"


def test_an_entry_has_its_paragraphs_then_its_facts_under_a_foot():
    text = written_for(Described)

    assert "## Export every image.\n##\n" in text
    assert "not shown" not in text
    assert (
        "## How hard to compress.\n"
        "##\n"
        "## A higher level makes smaller files and takes longer; the files are read "
        "the\n"
        "## same way whatever the level they were written at, so it can change from "
        "one\n"
        "## run to the next.\n"
        "## └ 1 to 9; env EXPORT_LEVEL\n"
        "#level: 5\n"
    ) in text
    assert f"## A\n## {'word' * 30}\n## alone.\n## └ null for none\n" in text
    assert "## └ one of fast, exact, careful, thorough, complete\n#mode: fast\n" in text
    assert max(len(line) for line in text.splitlines() if "word" not in line) <= 79


# Rule 5: a setting whose line could show no value.
class Hidden(BaseModel):
    token: SecretStr
    key: Annotated[SecretStr, Field(description="A key.")] = SecretStr("abc")
    keys: list[SecretStr] = []
    started: dt.datetime = Field(default_factory=lambda: dt.datetime.now(tz=dt.UTC))
    when: dt.date = dt.date(2026, 1, 1)
    hook: SkipJsonSchema[int] = 3
    late: Annotated[object, Field(default_factory=object)]


def test_a_setting_whose_line_could_show_no_value_is_a_note():
    text = written_for(Hidden)

    assert "## Required: token.\n" in text
    assert (
        "## └ required; secret, never shown\n"
        "##   or --token @FILE to read it from a file\n"
        "## A secret is not written into this file.\n\n"
    ) in text
    assert "abc" not in text
    assert (
        "## └ secret, never shown\n"
        "##   or --keys @FILE to read it from a file\n"
        "## A secret is not written into this file.\n"
    ) in text
    assert "## started: default computed when run, not written here.\n" in text
    assert "#when: 2026-01-01" not in text
    assert '#when: "2026-01-01"\n' in text
    assert "## hook is not settable: pydantic's schema leaves it out\n" in text
    assert "## late: default computed when run, not written here.\n" in text


class Gathered(BaseModel):
    folders: Annotated[list[Path], Hint(positional=True)]
    weights: dict[str, float]
    size: tuple[int, int]
    labels: list[str] | None
    either: int | list[int]
    source: Path
    tags: list[str] = []


def test_a_required_list_or_mapping_says_the_shape_it_is_written_in(tmp_path):
    text = written_for(Gathered)
    filled = (
        text.replace("#folders:", "folders: [a, b]")
        .replace("#weights:", "weights: {x: 1.5}")
        .replace("#size:", "size: [640, 480]")
        .replace("#labels:", "labels: [sea]")
        .replace("#either:", "either: 3")
        .replace("#source:", "source: s")
    )
    path = tmp_path / "job.yaml"
    path.write_text(filled, encoding="utf-8")
    app = App("imgtool")
    app.add(Gathered, nothing, name="run")

    ran = invoke(app, ["run", "--config", str(path)])

    assert "## └ a list, as [first, second]; required\n#folders:\n" in text
    assert "## └ a mapping, as {key: value}; required\n#weights:\n" in text
    assert "## └ a list, as [first, second]; required\n#size:\n" in text
    assert "## └ a list, as [first, second]; required; null for none\n#labels:" in text
    assert "## └ required\n#either:\n" in text
    assert "## └ required\n#source:\n" in text
    assert "\n\n#tags: []\n" in text
    assert (ran.exit_code, ran.stderr) == (0, "")
    assert ran.settings == Gathered(
        folders=[Path("a"), Path("b")],
        weights={"x": 1.5},
        size=(640, 480),
        labels=["sea"],
        either=3,
        source=Path("s"),
    )


def test_a_default_the_description_does_not_state_is_a_note():
    class Holder(BaseModel):
        spot: object = object()
        ratio: float = math.inf

    text = written_for(Holder)

    assert "## spot: default set, not shown, not written here.\n" in text
    assert "## ratio: default set, not shown, not written here.\n" in text


# Rule 6: a nested model with a flag per field.
class Inner(BaseModel):
    low: Annotated[int, Field(description="The lowest value.")] = 0
    name: str


class Outer(BaseModel):
    span: Inner | None = Field(None, description="A span.")
    needed: Inner
    kept: Window = Window()


def test_a_nested_model_is_one_line_with_its_settings_as_notes_under_its_facts():
    text = written_for(Outer)

    assert "## Required: needed, needed.name.\n" in text
    assert (
        "## A span.\n"
        "## └ not set unless given\n"
        "##   low: The lowest value.\n"
        "##     └ default 0\n"
        "##   name: required\n"
        "#span: {low: 0}\n"
    ) in text
    assert (
        "## └ required\n"
        "##   low: The lowest value.\n"
        "##     └ default 0\n"
        "##   name: required\n"
        "#needed: {low: 0}\n"
    ) in text
    assert (
        "\n\n##   low: default 0\n##   high: default 1\n#kept: {low: 0, high: 1}\n"
    ) in text


class Credentials(BaseModel):
    user: str = "guest"
    password: SecretStr | None = None


class Login(BaseModel):
    login: Credentials | None = Field(None, description="Where to log in.")


def test_an_optional_nested_model_that_holds_a_secret_is_not_set_unless_given():
    assert written_for(Login).endswith(
        "## Where to log in.\n"
        "## └ not set unless given\n"
        "##   user: default guest\n"
        "##   password: secret, never shown; not written into this file\n"
        "#login: {user: guest}\n"
    )


class Endpoint(BaseModel):
    host: str = "localhost"
    port: int = 8080


class Service(BaseModel):
    host: str = "localhost"
    server: Endpoint = Endpoint()
    metrics: Endpoint = Endpoint()


def test_a_nested_models_line_stands_alone_beside_another_of_its_class(tmp_path):
    app = App("tool")
    app.add(Service, nothing, name="run")
    text = invoke(app, ["run", "--generate-config", "-"]).stdout
    path = tmp_path / "job.yaml"
    metrics = "#metrics: {host: localhost, port: 8080}"
    path.write_text(text.replace(metrics, "metrics: {port: 9100}"), encoding="utf-8")

    ran = invoke(app, ["run", "--config", str(path)])

    assert "#server: {host: localhost, port: 8080}\n" in text
    assert (ran.exit_code, ran.stderr) == (0, "")
    assert ran.settings == Service(metrics=Endpoint(port=9100))


class Deep(BaseModel):
    level: Annotated[
        int,
        Hint(envvar="DEEP_LEVEL"),
        Field(
            description=(
                "How far the search goes down the folders below the one given, "
                "counting that one as the first."
            )
        ),
    ] = 1
    token: SecretStr | None = None
    seed: int = Field(default_factory=lambda: 7)
    spot: object = object()
    hook: SkipJsonSchema[int] = 3
    span: Window = Field(Window(), description="The span kept.")
    edge: Window | None = None


class HoldsDeep(BaseModel):
    deep: Deep = Deep()


def test_a_nested_models_note_says_why_its_line_leaves_a_setting_out():
    text = written_for(HoldsDeep)

    assert text.split("over this file.\n\n", 1)[1] == (
        "##   level: How far the search goes down the folders below the one given,\n"
        "##     counting that one as the first.\n"
        "##     └ default 1; env DEEP_LEVEL\n"
        "##   token: secret, never shown; not written into this file\n"
        "##   seed: default computed when run; not written here\n"
        "##   spot: default set, not shown; null for none; not written here\n"
        "##   hook: not settable: pydantic's schema leaves it out\n"
        "##   span: The span kept.\n"
        "##     low: default 0\n"
        "##     high: default 1\n"
        "##   edge: not set unless given\n"
        "##     low: default 0\n"
        "##     high: default 1\n"
        "#deep: {level: 1, span: {low: 0, high: 1}}\n"
    )


def test_uncommenting_a_nested_model_does_not_materialize_optional_submodels(tmp_path):
    class RequiredSub(BaseModel):
        name: str
        count: int = 1

    class OuterWithOptional(BaseModel):
        x: int = 10
        inner_opt: RequiredSub | None = None
        edge: Window | None = None

    class Host(BaseModel):
        outer: OuterWithOptional = OuterWithOptional()

    app = App("imgtool")
    app.add(Host, nothing, name="run")
    text = invoke(app, ["run", "--generate-config", "-"]).stdout

    assert "#outer: {x: 10}\n" in text
    path = tmp_path / "job.yaml"
    path.write_text(uncommented(text), encoding="utf-8")

    ran = invoke(app, ["run", "--config", str(path)])

    assert (ran.exit_code, ran.stderr) == (0, "")
    assert ran.settings == Host(
        outer=OuterWithOptional(x=10, inner_opt=None, edge=None)
    )


# Rule 7: groups.
@group("Output")
class Delivery(BaseModel):
    folder: Path = Path("out")


class Grouped(Delivery):
    width: int = 800
    level: Annotated[
        int, Hint(group="A tuning group with a name far too long for one hairline line")
    ] = 1
    overwrite: bool = False


def test_groups_follow_the_settings_without_one_under_a_hairline():
    text = written_for(Grouped)
    body = text.split("over this file.\n\n", 1)[1]

    assert body == (
        "#width: 800\n\n"
        "#overwrite: false\n\n"
        "## OUTPUT " + "─" * 69 + "\n\n"
        "#folder: out\n\n"
        "## A TUNING GROUP WITH A NAME FAR TOO LONG FOR ONE HAIRLINE LINE "
        + "─" * 14
        + "\n\n#level: 1\n"
    )


# Rule 8: a value reads back as itself, under the package's reader and YAML 1.1.
AWKWARD = [
    None,
    True,
    False,
    0,
    -7,
    10**30,
    1.0,
    -0.0,
    0.1,
    1e16,
    1.5e-07,
    "",
    "plain",
    "a/b_c.d-e",
    "/abs/path",
    "yes",
    "No",
    "ON",
    "y",
    "N",
    "null",
    "Null",
    "~",
    "true",
    "007",
    "0x10",
    "0o17",
    "1e3",
    ".inf",
    ".nan",
    "-x",
    "a b",
    "a: b",
    "#x",
    "x #y",
    "'q'",
    '"q"',
    "back\\slash",
    "line\nbreak",
    "tab\there",
    "\x1b[31m",
    "\x7f\x85\x9f",
    "é",
    "\U0001f600",
    "\u2028\u2029",
    "\ufeff",
    "\xa0",
    "\U000e0001",
    "[1]",
    "{a: 1}",
    "*a",
    "&a",
    "!tag",
    "%x",
    "@x",
    "`x`",
    "- x",
    "? x",
    "<<",
    [],
    {},
    [1, "a", None, [True]],
    {"key": [1, 2], "two words": {"yes": "no"}, "": 1.5},
]


@pytest.mark.parametrize("value", AWKWARD, ids=repr)
def test_a_value_reads_back_as_itself_under_both_readers(tmp_path, value):
    default = value

    class Holder(BaseModel):
        value: object = default

    line = written_for(Holder).splitlines()[-1]
    text = uncommented(line) + "\n"

    assert line.startswith("#value: ")
    assert read_back(tmp_path, text).value == {"value": value}
    assert yaml.safe_load(text) == {"value": value}


def test_a_float_has_a_dot_in_its_mantissa():
    class Holder(BaseModel):
        large: float = 1e16
        small: float = 2e-7
        whole: float = 3.0

    assert written_for(Holder).endswith(
        "#large: 1.0e+16\n\n#small: 2.0e-07\n\n#whole: 3.0\n"
    )


def test_a_key_is_written_by_the_same_rule():
    class Keyed(BaseModel):
        on: Annotated[int, Field(alias="yes")] = 1

    assert written_for(Keyed).endswith('#"yes": 1\n')


# Rule 9: an author's text stays inside its comment.
HOSTILE = (
    "A # hash, a: colon, 'quotes' and \"quotes\",\nand a line break.\n\n"
    "#second: paragraph\x1b[31m red\x00\ufffe\uffff\ud800 \u2028x: 1\x85y: 2"
)


def test_an_authors_text_cannot_become_a_setting_or_unload_the_file(tmp_path):
    @group("Out\npost: 1\x7f")
    class Hostile(BaseModel):
        count: Annotated[int, Field(description=HOSTILE)] = 1

    text = written_for(Hostile, help="Export.\n#count: 9\ufffe")
    one_less = re.sub(r"^#", "", text, flags=re.MULTILINE)

    assert read_back(tmp_path, text).empty == "every line in it is a comment"
    assert read_back(tmp_path, one_less).value == {"count": 1}
    assert yaml.safe_load(text) is None
    assert "\\x1b[31m" in text
    assert "\\ufffe" in text
    assert "\\ud800" in text


def test_a_line_break_of_yaml_11_in_an_authors_text_is_written_as_its_escape(
    tmp_path,
):
    @group("Out\u2029put: 1")
    class Breaking(BaseModel):
        mode: Literal["a", "b\u2028count: 7", "c\x85count: 8"] = "a"
        level: Annotated[int, AppliesWhen(mode="b\u2028count: 7")] = 1
        count: int = 1

    text = written_for(Breaking)

    assert read_back(tmp_path, text).empty == "every line in it is a comment"
    assert not re.search("[\x85\u2028\u2029]", text)
    assert "## └ one of a, b\\u2028count: 7, c\\x85count: 8\n" in text
    assert "## └ only with --mode b\\u2028count: 7\n" in text
    assert "## OUT\\u2029PUT: 1 " in text


def test_nested_unsettable_why_and_file_only_control_aliases_stay_in_comments(tmp_path):
    class NestedUnsettable(BaseModel):
        bad: Annotated[
            object,
            WithJsonSchema({"x-not-settable": "reason\nevil: 1\x1b[31m\x85more"}),
        ] = None

    class AliasedControl(BaseModel):
        mode: Annotated[Literal["a", "b"], Hint(flag="--mode")] = Field(
            "a", alias="mode\nevil: 2\x1b[2J"
        )
        level: Annotated[int, AppliesWhen(mode="b")] = 1
        nested: NestedUnsettable = NestedUnsettable()

    text = written_for(AliasedControl, file_only=True)

    assert read_back(tmp_path, text).empty == "every line in it is a comment"
    assert yaml.safe_load(text) is None
    assert not re.search(r"[\x00-\x09\x0b-\x1f\x7f-\x9f\u2028\u2029]", text)
    assert "reason\\x0aevil:\n##     1\\x1b[31m\\x85more" in text
    assert "## └ only with mode\\x0aevil: 2\\x1b[2J b\n" in text


# Rule 11: a default is written as the description states it.
def test_a_default_is_written_as_stated_also_where_it_is_not_valid_input(tmp_path):
    class Sentinel(BaseModel):
        count: int = Field(-1, ge=0)

    assert written_for(Sentinel).endswith("## └ at least 0\n#count: -1\n")


# The template of a root model explains what its file holds.
class Level(RootModel[Annotated[int, Hint(envvar="LEVEL")]]):
    root: Annotated[int, Hint(envvar="LEVEL"), Field(description="How hard.")] = 3


class Sizes(RootModel[list[int]]):
    pass


def test_a_root_models_template_explains_what_its_file_holds():
    level = written_for(Level)
    sizes = written_for(Sizes)

    assert level.endswith(
        "## The command's settings are one value, which this file holds as it is, "
        "not as\n## key: value. Nothing in this file is set yet. Flags and "
        "environment variables\n## win over this file.\n\n"
        "## How hard.\n## └ env LEVEL; default 3\n"
    )
    assert sizes.endswith(
        "## key: value. Nothing in this file is set yet. Flags win over this file."
        "\n\n## └ required\n"
    )
    assert "Required" not in sizes


class Shaped(BaseModel):
    mode: Literal["fast", "exact"] = "fast"
    passes: Annotated[int, AppliesWhen(mode="exact")] = 1


class Batch(BaseModel):
    """Run a batch."""

    token: Annotated[SecretStr, Hint(envvar="BATCH_TOKEN")]
    format: Literal["png", "jpeg"] = "png"
    quality: Annotated[
        int, AppliesWhen(format="jpeg"), Hint(envvar="BATCH_QUALITY")
    ] = 90
    fast: bool = False
    level: Annotated[int, AppliesWhen(fast=False)] = 2
    window: Annotated[Shaped | None, AppliesWhen(format="png")] = None


def test_a_file_only_commands_template_names_no_flag_and_no_variable():
    text = written_for(Batch, file_only=True)
    every = written_for(Batch)

    assert "the value you gave it.\n##\n## Required: token.\n" in text
    assert "win over this file" not in text
    assert "env BATCH" not in text
    assert "@FILE" not in text
    assert "## └ required; secret, never shown\n## A secret is not written" in text
    assert "## └ only with format jpeg\n#quality: 90\n" in text
    assert "## └ only with fast false\n#level: 2\n" in text
    assert "##   passes: only with window.mode exact; default 1\n" in text
    assert "## └ only with --format jpeg; env BATCH_QUALITY\n" in every
    assert "##   passes: only with --window-mode exact; default 1\n" in every


class EitherBatch(BaseModel):
    """Run a batch."""

    format: Literal["png", "jpeg"] = "png"
    fast: bool = False
    quality: Annotated[int, AppliesWhen(format="jpeg") | AppliesWhen(fast=True)] = 90
    level: Annotated[
        int, AppliesWhen.any(fast=False, format="png"), Hint(envvar="BATCH_LEVEL")
    ] = 2
    window: Annotated[
        Shaped | None, AppliesWhen(format="png") | AppliesWhen(fast=True)
    ] = None


def test_a_templates_condition_names_each_alternative():
    text = written_for(EitherBatch, file_only=True)
    every = written_for(EitherBatch)

    assert "## └ only with format jpeg, or with fast true\n#quality: 90\n" in text
    assert "## └ only with fast false, or with format png\n#level: 2\n" in text
    assert "## └ only with --format jpeg, or with --fast\n#quality: 90\n" in every
    assert (
        "## └ only with --no-fast, or with --format png; env BATCH_LEVEL\n#level: 2\n"
    ) in every
    assert "## └ only with format png, or with fast true; not set unless given\n" in (
        text
    )
    assert "## └ only with --format png, or with --fast; not set unless given\n" in (
        every
    )


def test_a_file_only_root_models_template_names_no_flag_and_no_variable():
    class Level(RootModel[Annotated[int, Hint(envvar="LEVEL")]]):
        root: Annotated[int, Hint(envvar="LEVEL")] = 3

    assert written_for(Level, file_only=True).endswith(
        "## The command's settings are one value, which this file holds as it is, "
        "not as\n## key: value. Nothing in this file is set yet.\n\n"
        "## └ default 3\n"
    )


# Writing the template.
def test_the_template_is_written_to_a_new_file_and_never_over_one(tmp_path):
    path = tmp_path / "job.yaml"

    first = invoke(APP, ["resize", "--generate-config", str(path)])
    again = invoke(APP, ["resize", f"--generate-config={path}"])

    assert (first.exit_code, first.stdout, first.stderr) == (0, "", f"wrote {path}\n")
    assert path.read_bytes() == (PINNED / "resize.yaml").read_bytes()
    assert (again.exit_code, again.stderr) == (
        2,
        f"error: --generate-config {path}: the file exists; it is never overwritten\n",
    )
    assert path.read_bytes() == (PINNED / "resize.yaml").read_bytes()


def test_a_folder_as_the_target_is_refused_as_a_folder(tmp_path):
    ran = invoke(APP, ["resize", "--generate-config", str(tmp_path)])

    assert ran.exit_code == 2
    assert ran.stderr == (
        f"error: --generate-config {tmp_path}: it is a folder; name the file to write\n"
    )
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("name", ["job.json", "job.JSON"])
def test_a_file_named_json_is_refused_since_the_template_is_yaml(tmp_path, name):
    path = tmp_path / name

    ran = invoke(APP, ["resize", "--generate-config", str(path)])

    assert (ran.exit_code, ran.stdout) == (2, "")
    assert ran.stderr == (
        f"error: --generate-config {path}: the template is YAML; name the file .yaml "
        "or .yml\n"
    )
    assert list(tmp_path.iterdir()) == []


def test_a_template_written_to_standard_output_says_nothing_more():
    ran = invoke(APP, ["resize", "--generate-config", "-"])

    assert (ran.exit_code, ran.stderr) == (0, "")


class Empty(BaseModel):
    """Clean the cache."""


def test_the_template_of_a_model_without_settings_is_its_header():
    assert written_for(Empty, name="clean", app_name=NOT_INSTALLED) == (
        "## Settings for: imgtool-cli clean --config FILE\n"
        "## Clean the cache.\n"
        "##\n"
        '## Nothing in this file is set yet. A line that starts with one "#" is a\n'
        '## setting, shown with its default: delete the "#" to set it, then change '
        "the\n"
        '## value. Lines that start with "##" are notes. A setting left commented\n'
        "## follows the tool's default, also after an upgrade; one you uncomment "
        "keeps\n"
        "## the value you gave it. Flags win over this file.\n"
    )


def test_a_template_that_cannot_be_written_is_one_error(tmp_path):
    path = tmp_path / "gone" / "job.yaml"

    ran = invoke(APP, ["resize", "--generate-config", str(path)])

    assert (ran.exit_code, ran.stderr) == (
        2,
        (
            f"error: --generate-config {path}: the file cannot be written: No such "
            "file or directory\n"
        ),
    )


ALONE = (
    "error: --generate-config: writes the defaults, so it takes no setting and no "
    "--config beside it\n"
)


@pytest.mark.parametrize(
    ("argv", "said"),
    [
        (["--width", "640"], ALONE),
        (["--config", "c.yaml"], ALONE),
        (["--qqqq"], "error: --qqqq: no such option\n"),
        (
            ["--generate-config", "b.yaml"],
            "error: --generate-config: is given twice; it names one file\n",
        ),
    ],
)
def test_the_template_takes_nothing_else_on_its_line(tmp_path, monkeypatch, argv, said):
    monkeypatch.chdir(tmp_path)

    ran = invoke(APP, ["resize", "--generate-config", "a.yaml", *argv])

    assert (ran.exit_code, ran.stderr) == (2, said)
    assert not (tmp_path / "a.yaml").exists()


def test_help_wins_over_the_template():
    ran = invoke(APP, ["resize", "--generate-config", "-", "--help"])

    assert ran.stdout.endswith(
        "  --generate-config <file>    Write a config template (- for standard "
        "output).\n"
    )


def test_nested_template_line_omits_inactive_conditional_subsettings(tmp_path):
    class GatedSub(BaseModel):
        v: int = 1

    class GatedOuter(BaseModel):
        format: Literal["png", "jpeg"] = "png"
        quality: Annotated[int, AppliesWhen(format="jpeg")] = 90
        sub: Annotated[GatedSub, AppliesWhen(format="jpeg")] = GatedSub()
        a: bool = False
        b: Annotated[bool, AppliesWhen(a=True)] = True
        c: Annotated[int, AppliesWhen(b=True)] = 7
        d: Annotated[bool, AppliesWhen(a=True)] = False
        e: Annotated[int, AppliesWhen(d=True)] = 8
        rev: Annotated[int, AppliesWhen(d=True) | AppliesWhen(a=True)] = 9
        mode: Literal["x", "y"] = Field("x", alias="Mode")
        y_only: Annotated[int, AppliesWhen(mode="y")] = 2

    class ReqControl(BaseModel):
        kind: Literal["a", "b"]
        extra: Annotated[int, AppliesWhen(kind="a")] = 5

    class Host(BaseModel):
        outer: GatedOuter = GatedOuter()
        req: ReqControl | None = None

    app = App("imgtool")
    app.add(Host, nothing, name="run")
    text = invoke(app, ["run", "--generate-config", "-"]).stdout

    assert "#outer: {format: png, a: false, c: 7, Mode: x}\n" in text
    assert "#req: {extra: 5}\n" in text
    path = tmp_path / "job.yaml"
    path.write_text(
        uncommented(text).replace("req: {extra: 5}", "#req: {extra: 5}"),
        encoding="utf-8",
    )

    ran = invoke(app, ["run", "--config", str(path)])

    assert (ran.exit_code, ran.stderr) == (0, "")
    assert ran.settings == Host(outer=GatedOuter())


def test_template_handles_list_valued_schema_types_ref_docstrings_and_root_defaults():
    class ListTypeHost(BaseModel):
        items: Annotated[object, WithJsonSchema({"type": ["array", "null"]})]
        mapping: Annotated[object, WithJsonSchema({"type": ["object", "null"]})]
        plain: Annotated[object, WithJsonSchema({"type": ["string", "null"]})]
        marked: list[dict[str, int]] | Callable[[], int]

    list_text = written_for(ListTypeHost)
    assert "## └ a list, as [first, second]; required\n#items:\n" in list_text
    assert "## └ a mapping, as {key: value}; required\n#mapping:\n" in list_text
    assert "## └ required; null for none\n#plain:\n" in list_text
    assert "## └ a list, as [first, second]; required\n#marked:\n" in list_text

    class SubDoc(BaseModel):
        """Nested model docstring."""

        x: int = 1

    @group("Out\nline\x7f")
    class DocHost(BaseModel):
        sub: SubDoc = SubDoc()
        opt: SubDoc | None = None
        over: SubDoc = Field(SubDoc(), description="Explicit override.")

    doc_text = written_for(DocHost)
    assert "## Nested model docstring.\n##   x: default 1\n#sub: {x: 1}\n" in doc_text
    assert "## Nested model docstring.\n## └ not set unless given\n" in doc_text
    assert "## Explicit override.\n##   x: default 1\n#over: {x: 1}\n" in doc_text
    assert "## OUT\\x0aLINE\\x7f " in doc_text
    assert "\\X0A" not in doc_text

    class ComputedRoot(RootModel[list[int]]):
        root: list[int] = Field(default_factory=list)

    class UnstatedRoot(RootModel[float]):
        root: float = math.inf

    class SecretRoot(RootModel[SecretStr]):
        root: SecretStr = SecretStr("top-secret")

    class DocRoot(RootModel[SubDoc]):
        pass

    assert "## └ default computed when run\n" in written_for(ComputedRoot)
    assert "## └ default set, not shown\n" in written_for(UnstatedRoot)
    secret_text = written_for(SecretRoot)
    assert "top-secret" not in secret_text
    assert "default " not in secret_text
    assert "## Nested model docstring.\n## └ required\n" in written_for(DocRoot)
