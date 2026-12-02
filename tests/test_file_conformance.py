"""Every catalogue sample through a settings file, every template, the hard files.

Each valid sample is written into a YAML file and into a JSON file by the
writers below, read through ``--config`` and compared with pydantic on the same
value. The template of every catalogue entry and every ordinary model is read
back as it is, and with every setting's line uncommented. Every sample or
template that comes to something else is a known limit, named beside it.
"""

import collections
import functools
import json
import math
import re
import warnings
from pathlib import Path
from typing import Annotated

import pytest
from catalogue import ALL, FILESYSTEM_ROOT, given_for, model_for, same, value_of
from harness import check, command, invoke
from ordinary import MODELS
from pydantic import (
    AliasChoices,
    BaseModel,
    Field,
    RootModel,
    SecretStr,
    ValidationError,
)

from typantic.app import App
from typantic.command import AppError
from typantic.documents import read_file
from typantic.markers import Hint


def scalar(value):
    """A scalar as YAML 1.2 reads it back: a text always in JSON quotes."""
    if isinstance(value, bool) or value is None:
        return json.dumps(value)
    if isinstance(value, float) and not math.isfinite(value):
        return ".nan" if math.isnan(value) else f"{'-' if value < 0 else ''}.inf"
    if isinstance(value, int | float):
        return repr(value)
    return json.dumps(value)


def yaml_text(value, depth=0):
    """A value as block-style YAML, an empty list or mapping in flow style."""
    pad = "  " * depth
    if not isinstance(value, dict | list) or not value:
        return f"{pad}{'{}' if value == {} else '[]' if value == [] else scalar(value)}"
    pairs = value.items() if isinstance(value, dict) else ((None, v) for v in value)
    lines = []
    for key, item in pairs:
        head = f"{pad}{json.dumps(key)}:" if isinstance(value, dict) else f"{pad}-"
        if isinstance(item, dict | list) and item:
            lines += [head, yaml_text(item, depth + 1)]
        else:
            lines.append(f"{head} {yaml_text(item)}")
    return "\n".join(lines)


WRITERS = {
    "yaml": lambda value: yaml_text(value) + "\n",
    "json": lambda value: json.dumps(value, allow_nan=False),
}


def nothing(settings):
    return None


def catalogue_app(model):
    app = App("catalogue")
    app.add(model, nothing, name="run")
    return app


@functools.cache
def outcomes(kind, folder):
    """What each valid sample in a file of a kind comes to, and each that differs."""
    counts, differ = collections.Counter(), {}
    with pytest.MonkeyPatch.context() as patch, warnings.catch_warnings():
        patch.chdir(FILESYSTEM_ROOT)
        warnings.simplefilter("ignore")
        for number, entry in enumerate(ALL):
            app = catalogue_app(model_for(entry))
            for index, sample in enumerate(entry.valid):
                path = Path(folder) / f"{number}-{index}.{kind}"
                outcome = sample_outcome(app, entry, sample, kind, path)
                counts[outcome] += 1
                if outcome != "same value":
                    differ[entry.id, repr(sample.given)] = outcome
    return counts, differ


def sample_outcome(app, entry, sample, kind, path):
    given = given_for(entry, sample)
    try:
        check(app)
    except AppError:
        return "the command is refused"
    try:
        text = WRITERS[kind](given)
    except ValueError:
        return "cannot be written"
    path.write_text(text, encoding="utf-8")
    ran = invoke(app, ["run", "--config", str(path)])
    assert ran.exit_code in {0, 2}, ran.stderr
    if ran.exit_code:
        return "refused"
    want = command(app, "run").model.model_validate(given, strict=False)
    return (
        "same value"
        if same(value_of(entry, ran.settings), value_of(entry, want))
        else "another value"
    )


@pytest.fixture(scope="module")
def folder(tmp_path_factory):
    return str(tmp_path_factory.mktemp("samples"))


def test_every_valid_sample_in_a_yaml_file_is_counted(folder):
    counts, _ = outcomes("yaml", folder)

    assert counts == {
        "same value": 796,
        "refused": 9,
        "the command is refused": 10,
    }
    assert sum(counts.values()) == sum(len(entry.valid) for entry in ALL)


def test_every_valid_sample_in_a_json_file_is_counted(folder):
    counts, _ = outcomes("json", folder)

    assert counts == {
        "same value": 792,
        "refused": 9,
        "the command is refused": 10,
        "cannot be written": 4,
    }


# Each sample that differs, with the known limit behind it: a strict field,
# whose own strictness the catalogue's lenient call sets aside; an alias path,
# the only way a setting is read; the core's keys, which the keys follow; a
# validator's shape, a whole input only a validator reads (here a text, where
# the file holds a mapping); an undescribed type, which pydantic cannot
# describe; a strict object, a strict place whose type takes only an object of
# its own, which no file gives. JSON cannot hold an infinite number or NaN
# (RFC 8259), so those samples are not written.
REFUSED = {
    ("typed-dict", "{'x': 1, 'y': 2, 'z': 3}"): "core's keys",
    ("dataclass-stdlib", "{'x': 1, 'z': 2}"): "core's keys",
    ("alias", "{'userName': 'x', 'user_name': 'y'}"): "core's keys",
    ("alias-choices", "{'user': 'y', 'userName': 'x'}"): "core's keys",
    ("alias-populate-by-name", "{'userName': 'x', 'user_name': 'y'}"): "core's keys",
    ("model-validator-before", "'3,4'"): "validator's shape",
    ("strict-int", "'5'"): "strict field",
    ("int-strict-annotation", "5.0"): "strict field",
    ("int-field-strict", "'5'"): "strict field",
}

COMMAND_REFUSED = {
    ("alias-path", "{'user': {'names': ['x', 'y']}}"): "alias path",
    ("custom-type", "'1.2'"): "undescribed type",
    ("abstract-number", "2.5"): "undescribed type",
    ("abstract-number", "3"): "undescribed type",
    ("runtime-protocol", "'abc'"): "undescribed type",
    ("runtime-protocol", "[1]"): "undescribed type",
    ("skip-validation", "'anything'"): "undescribed type",
    ("skip-validation", "5"): "undescribed type",
    ("complex-strict", "'1+2j'"): "strict object",
    ("complex-strict", "5"): "strict object",
}

NOT_JSON = {
    ("float-non-finite", "inf"),
    ("float-non-finite", "-inf"),
    ("float-non-finite", "nan"),
    ("positive-float", "inf"),
}


@pytest.mark.parametrize("kind", ["yaml", "json"])
def test_every_sample_in_a_file_that_differs_is_a_stated_limit(folder, kind):
    _, differ = outcomes(kind, folder)
    by_outcome = collections.defaultdict(set)
    for key, outcome in differ.items():
        by_outcome[outcome].add(key)

    assert by_outcome["another value"] == set()
    assert by_outcome["refused"] == REFUSED.keys()
    assert by_outcome["the command is refused"] == COMMAND_REFUSED.keys()
    assert by_outcome["cannot be written"] == (NOT_JSON if kind == "json" else set())


def test_the_yaml_writer_writes_block_style_and_every_scalar_quoted():
    text = yaml_text({"a": [1, {"b": "yes"}, []], "c": {}, "d": -math.inf})

    assert text == ('"a":\n  - 1\n  -\n    "b": "yes"\n  - []\n"c": {}\n"d": -.inf')


# The template of every catalogue entry and every ordinary model.
def templated():
    """Each model a command can be built of, by its name."""
    for entry in ALL:
        yield entry.id, model_for(entry), entry
    for model in MODELS:
        yield model.__name__, model, None


@functools.cache
def template_outcomes(folder):
    """What every template comes to, read back as it is and with lines uncommented."""
    back, counts, differ = collections.Counter(), collections.Counter(), {}
    with pytest.MonkeyPatch.context() as patch, warnings.catch_warnings():
        patch.chdir(FILESYSTEM_ROOT)
        warnings.simplefilter("ignore")
        for number, (name, model, entry) in enumerate(templated()):
            app = catalogue_app(model)
            try:
                check(app)
            except AppError:
                counts["the command is refused"] += 1
                continue
            text = invoke(app, ["run", "--generate-config", "-"]).stdout
            path = Path(folder) / f"t{number}.yaml"
            path.write_text(text, encoding="utf-8")
            back[read_back(app, path)] += 1
            path.write_text(uncommented(text), encoding="utf-8")
            outcome = uncommented_outcome(app, model, entry, path)
            counts[outcome] += 1
            if outcome not in {"the defaults", "refused, as nothing given is"}:
                differ[name] = outcome
    return back, counts, differ


def uncommented(text):
    return re.sub(r"^#(?!#)", "", text, flags=re.MULTILINE)


def read_back(app, path):
    """Whether a template read as it is sets nothing, and runs as no file does."""
    assert read_file(str(path)).empty == "every line in it is a comment"
    alone = invoke(app, ["run"])
    filed = invoke(app, ["run", "--config", str(path)])
    warned = f"warning: {path} sets nothing; every line in it is a comment\n"
    as_alone = (filed.exit_code, filed.stderr) == (
        alone.exit_code,
        warned + alone.stderr,
    )
    return "as with no file" if as_alone else "otherwise"


def uncommented_outcome(app, model, entry, path):
    ran = invoke(app, ["run", "--config", str(path)])
    assert ran.exit_code in {0, 2}, ran.stderr
    try:
        defaults = model.model_validate({}, strict=False)
    except ValidationError:
        defaults = None
    if defaults is None:
        return (
            "built, where nothing given is refused"
            if ran.settings
            else ("refused, as nothing given is")
        )
    if ran.settings is None:
        return "refused, where nothing given builds"
    held = functools.partial(value_of, entry) if entry else dict
    return "the defaults" if same(held(ran.settings), held(defaults)) else "another"


def test_every_template_read_back_as_it_is_runs_as_with_no_file(folder):
    back, _, _ = template_outcomes(folder)

    assert back == {"as with no file": 406}


def test_every_template_with_its_lines_uncommented_is_counted(folder):
    _, counts, _ = template_outcomes(folder)

    assert counts == {
        "the defaults": 58,
        "refused, as nothing given is": 323,
        "another": 10,
        "refused, where nothing given builds": 10,
        "built, where nothing given is refused": 5,
        "the command is refused": 8,
    }


# Each template that, uncommented, comes to something else than the defaults,
# with its reason: an unvalidated default, written as the description states it
# and not validated, so one that was never valid input builds another value or is
# refused; an optional nested model, whose line uncommented gives it and leaves
# out a required setting of it; empty is null, a required setting left empty
# being null, which a type or a validator that takes null builds.
UNCOMMENTED = {
    "enum-use-values": ("another", "unvalidated default"),
    "union-default-taken-as-another-member": ("another", "unvalidated default"),
    "union-default-left-to-right": ("another", "unvalidated default"),
    "union-default-callable-discriminator": ("another", "unvalidated default"),
    "default-unvalidated": ("another", "unvalidated default"),
    "default-key-taken-as-text": ("another", "unvalidated default"),
    "default-enum-member-written-alike": ("another", "unvalidated default"),
    "default-literal-member-or-its-value": ("another", "unvalidated default"),
    "Tuning": ("another", "unvalidated default"),
    "Client": ("another", "optional nested model"),
    "model-optional": ("refused, where nothing given builds", "optional nested model"),
    "optional/model-nested": (
        "refused, where nothing given builds",
        "optional nested model",
    ),
    "default-base64-bytes": (
        "refused, where nothing given builds",
        "unvalidated default",
    ),
    "default-base64-str": (
        "refused, where nothing given builds",
        "unvalidated default",
    ),
    "default-bytes-keys-hex": (
        "refused, where nothing given builds",
        "unvalidated default",
    ),
    "default-bytes-keys-base64": (
        "refused, where nothing given builds",
        "unvalidated default",
    ),
    "default-dataclass-instance": (
        "refused, where nothing given builds",
        "unvalidated default",
    ),
    "default-dataclass-init-var": (
        "refused, where nothing given builds",
        "unvalidated default",
    ),
    "default-key-no-text-gives": (
        "refused, where nothing given builds",
        "unvalidated default",
    ),
    "default-enum-member-no-input-gives": (
        "refused, where nothing given builds",
        "unvalidated default",
    ),
    "any": ("built, where nothing given is refused", "empty is null"),
    "object": ("built, where nothing given is refused", "empty is null"),
    "optional-int": ("built, where nothing given is refused", "empty is null"),
    "validator-wrap": ("built, where nothing given is refused", "empty is null"),
    "field-validator-wrap": ("built, where nothing given is refused", "empty is null"),
}


def test_every_uncommented_template_that_differs_has_its_reason(folder):
    _, _, differ = template_outcomes(folder)

    assert differ == {name: outcome for name, (outcome, _) in UNCOMMENTED.items()}


# The hard inputs of the file section, each without a quote of the file.
class Window(BaseModel):
    low: int = 0
    high: int = 1


class Main(BaseModel):
    name: str = "n"
    count: int = 1
    ratio: float = 0.5
    either: float | str = 0.5
    maybe: str | None = "x"
    tags: list[str] = ["a"]
    doc: dict[str, int] = {}
    window: Window | None = Field(None, validation_alias=AliasChoices("window", "win"))
    windows: list[Window] = []
    fixed: Window = Window(high=5)
    out: Annotated[Path, Hint(short="-o", envvar="MAIN_OUT")] = Path("out")
    token: Annotated[SecretStr | None, Hint(envvar="MAIN_TOKEN")] = None


class Tok(BaseModel):
    user: str = "u"
    token: SecretStr


class Doc(BaseModel):
    doc: dict[str, object] = {}


def go(model, *argv, **keywords):
    app = App("imgtool")
    app.add(model, nothing, name="go")
    return invoke(app, ["go", *argv], **keywords)


@pytest.fixture
def written(tmp_path):
    def write(text, name="c.yaml"):
        path = tmp_path / name
        if isinstance(text, bytes):
            path.write_bytes(text)
        else:
            path.write_text(text, encoding="utf-8")
        return str(path)

    return write


@pytest.mark.parametrize(
    ("text", "name", "values"),
    [
        (
            "name: yes\ncount: 0x10\nmaybe: 2026-01-01\nratio: 1e3\n",
            "c.yaml",
            {"name": "yes", "count": 16, "maybe": "2026-01-01", "ratio": 1000.0},
        ),
        ("count: 010\nmaybe: ~\nname: on\n", "c.yaml", {"count": 10, "maybe": None}),
        (
            '{\n\t"count": 5,\n\t"name": "\\ud83d\\ude00"\n}',
            "c.json",
            {"count": 5, "name": "\U0001f600"},
        ),
        (
            '{"ratio": NaN, "either": Infinity}',
            "c.json",
            {"either": "Infinity"},
        ),
        ("\ufeffcount: 2\n", "c.yaml", {"count": 2}),
    ],
)
def test_a_file_is_read_by_its_kind(written, text, name, values):
    ran = go(Main, "--config", written(text, name))

    assert ran.exit_code == 0, ran.stderr
    for key, value in values.items():
        assert getattr(ran.settings, key) == value
    if "NaN" in text:
        assert math.isnan(ran.settings.ratio)


# Malformed files, each refused without a quote of the file: a secret stands on
# the line that breaks.
BLOCK = "token: |\n s3cr3t-FILE-value\n x: [\n"
"""A block text, which is YAML: the token is its two lines."""


MALFORMED = [
    'token: "s3cr3t-FILE-value\n',
    "token: s3cr3t-FILE-value: again\n",
    "user: x\ntoken: 's3cr3t-FILE-value\n",
    "token: [s3cr3t-FILE-value\n",
    "token: {s3cr3t-FILE-value\n",
    "token: s3cr3t-FILE-value\n  bad: indent\n",
    BLOCK,
    "token: s3cr3t-FILE-value\t\n\t- x\n",
    "token: `s3cr3t-FILE-value`\n",
    "token: @s3cr3t-FILE-value\n",
    "token: %s3cr3t-FILE-value\n",
    'token: "s3cr3t-FILE-value\\q"\n',
    "? s3cr3t-FILE-value\n: x\n:\n",
    "token: !s3cr3t-FILE-value x\n",
    "token: &s3cr3t-FILE-value x\n",
    "token: *s3cr3t-FILE-value\n",
    "token: s3cr3t-FILE-value\x01\n",
    '{"token": "s3cr3t-FILE-value" "x"}\n',
    '{"token": s3cr3t-FILE-value,\n',
    "token: !!float s3cr3t-FILE-value\n",
    "token: s3cr3t-FILE-value\n---\nuser: x\n",
    "token: s3cr3t-FILE-value\ntoken: again\n",
    "[s3cr3t-FILE-value]\n",
    '"\\ud800s3cr3t-FILE-value": 1\n',
]


@pytest.mark.parametrize("text", MALFORMED)
@pytest.mark.parametrize("name", ["c.yaml", "c.json"])
def test_a_malformed_file_is_refused_without_a_quote(written, text, name):
    ran = go(Tok, "--config", written(text, name), terminal=True, answers=["x"])

    assert "s3cr3t" not in ran.stderr
    if text == BLOCK and name == "c.yaml":
        assert (ran.exit_code, ran.stderr) == (0, "")
        return
    assert ran.exit_code == 2
    assert ran.stderr.count("error:") == 1
    assert "(secret, not shown)" not in ran.stderr


@pytest.mark.parametrize(
    ("data", "said"),
    [
        (b"name: \xff\xfe\n", "line 1 column 7: not UTF-8 text"),
        (
            ("doc: " + "[" * 3000 + "]" * 3000 + "\n").encode(),
            "line 1 column 105: a document nested deeper than 100 levels is not read",
        ),
        (b'{"count": 5', "line 1 column 12: not JSON: Expecting ',' delimiter"),
    ],
)
def test_a_file_that_cannot_be_read_is_named_alone(written, data, said):
    path = written(data, "c.json" if data.startswith(b"{") else "c.yaml")

    ran = go(Tok, "--config", path)

    assert (ran.exit_code, ran.stderr) == (2, f"error: {path}: {said}\n")


@pytest.mark.parametrize("char", ["\x85", "\u2028", "\u2029"])
def test_a_line_break_of_yaml_11_is_refused_in_a_yaml_file_and_text_in_json(
    written, char
):
    path = written(f"name: x\ncount: 2  # a{char}count: 3\n")

    ran = go(Main, "--config", path)
    jsoned = go(Main, "--config", written(json.dumps({"name": f"a{char}b"}), "c.json"))

    assert ran.exit_code == 2
    assert ran.stderr == (
        f"error: {path}: line 2 column 14: U+{ord(char):04X}, which the YAML reader "
        "takes for a line break, is not read\n"
    )
    assert jsoned.settings.name == f"a{char}b"


def test_a_trailing_comma_in_a_json_file_is_refused_as_json_refuses_it(written):
    path = written('{"count": 5,}', "c.json")

    ran = go(Main, "--config", path)

    assert ran.exit_code == 2
    assert ran.stderr.startswith(f"error: {path}: line 1 column ")
    assert ": not JSON: " in ran.stderr


def test_every_problem_is_reported_together_with_the_files(written):
    path = written("count: x\n")

    misread = go(Main, "--config", path, "--ratio", "y", "--nope")
    ran = go(Main, "--config", path, "--ratio", "y", env={"MAIN_OUT": ""})

    integer = "Input should be a valid integer, unable to parse string as an integer"
    number = "Input should be a valid number, unable to parse string as a number"
    assert misread.stderr.splitlines() == [
        "error: --nope: no such option; did you mean --name?",
    ]
    assert ran.stderr.splitlines() == [
        f"error: {path}: count: {integer}",
        f"error: --ratio: {number}",
    ]


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ('fixed: {"hihg": 3}\n', "fixed.hihg: no setting is read under this key"),
        (
            "windows: [{hihg: 3}]\n",
            "windows[0].hihg: no setting is read under this key",
        ),
        (
            "window: {hihg: 3}\n",
            "window.hihg: no setting is read under this key; did you mean high?",
        ),
    ],
)
def test_an_unknown_key_inside_a_value_is_named_by_its_path(written, text, said):
    path = written(text)

    ran = go(Main, "--config", path)

    assert (ran.exit_code, ran.stderr) == (2, f"error: {path}: {said}\n")


@pytest.mark.parametrize("name", ["d.json", "d.yaml"])
def test_a_json_options_file_nested_too_deep_is_refused(written, name):
    text = "[" * 2000 + "]" * 2000
    path = written(text if name.endswith("json") else f"a: {text}\n", name)

    ran = go(Doc, "--doc", f"@{path}")

    assert ran.exit_code == 2
    assert "a document nested deeper than 100 levels is not read" in ran.stderr


def test_a_root_models_file_holds_its_value_whole(written):
    class Box(RootModel[Window]):
        pass

    class Sizes(RootModel[list[int]]):
        pass

    boxed = go(Box, "--config", written("low: 2\nhigh: 3\n"), "--value", '{"low": 5}')
    listed = go(Sizes, "--config", written("[3, 4]\n", "l.yaml"))

    assert boxed.settings.root == Window(low=5)
    assert listed.settings.root == [3, 4]


# The file below the variables below the line.
def test_precedence_holds_per_inner_key_and_whole_for_a_list_or_a_json_value(written):
    path = written(
        "name: from-file\nwin:\n  low: 1\n  high: 9\nout: f\ntags: [x, y]\n"
        "doc: {a: 1, b: 2}\nfixed: {low: 1, high: 2}\n"
    )

    ran = go(
        Main,
        "--config",
        path,
        "--window-low",
        "2",
        "--tags",
        "z",
        "--doc",
        '{"c": 3}',
        env={"MAIN_OUT": "from-env"},
    )
    flagged = go(Main, "--config", path, "-o", "flag", env={"MAIN_OUT": "from-env"})

    assert ran.given == {
        "name": "from-file",
        "window": {"low": 2, "high": 9},
        "out": "from-env",
        "tags": ["z"],
        "doc": {"c": 3},
        "fixed": {"low": 1, "high": 2},
    }
    assert ran.settings.window == Window(low=2, high=9)
    assert flagged.settings.out == Path("flag")


def test_a_variable_wins_over_the_file_per_inner_key(written):
    class Deep(BaseModel):
        low: Annotated[int, Hint(envvar="DEEP_LOW")] = 0
        high: int = 1

    class Holder(BaseModel):
        deep: Deep | None = None

    path = written("deep: {low: 1, high: 9}\n")

    ran = go(Holder, "--config", path, env={"DEEP_LOW": "4"})

    assert ran.given == {"deep": {"low": 4, "high": 9}}


def test_a_secret_in_the_file_stands_and_a_problem_never_quotes_it(written):
    ran = go(Tok, "--config", written("token: from-file\n", "t.yaml"))
    bad = go(Main, "--config", written("token: [SECRETVALUE]\n", "b.yaml"))

    assert ran.settings.token.get_secret_value() == "from-file"
    assert bad.exit_code == 2
    assert "SECRETVALUE" not in bad.stderr
