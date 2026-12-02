"""The tools beside the server: found by their entries, described, asked to check."""

import json
import os
import sys
from importlib import metadata
from pathlib import Path
from typing import Annotated

import imgtool
import pytest
from conftest import GROUP
from pydantic import (
    AliasChoices,
    AliasPath,
    BaseModel,
    ConfigDict,
    Field,
    RootModel,
    SecretStr,
)

from typantic.app import App, registry
from typantic.console import invoke
from typantic.description import describe
from typantic.entry import ANSWER, VARIABLE
from typantic.markers import Hint
from typantic.server import tools
from typantic.server.tools import Refusal, Tool, Tools

PASSES = "a secret does not pass through the server"
NO_VARIABLE = f"{PASSES}, and this setting reads no environment variable"
UNTOLD = (
    "the server cannot tell which part of this setting's value is a secret, so no "
    "value of it passes through the server"
)
NO_SUCH_FILE = "No such file or directory"
ROWS = [
    {"words": ["resize"], "help": "Resize.", "marks": [], "description": {"a": 1}},
    {"words": ["sync", "all"], "help": "", "marks": ["hidden"], "error": "E: bad"},
]


def answering(document, *, before=""):
    """A program that writes a document to the entry's answer file."""
    text = json.dumps(document)
    return f"""\
        #!/bin/sh
        {before}
        cat > "${ANSWER}" <<'END'
        {text}
        END
        """


def described(name="fake", version="1.0", rows=ROWS):
    return {"format": 1, "name": name, "version": version, "commands": rows}


def one(found, name="fake"):
    [tool] = [tool for tool in found if tool.name == name]
    return tool


def read(**keywords):
    return Tools(group=GROUP, **keywords).read()


def test_a_tool_is_its_entry_and_what_describe_answered(site):
    bin_folder = site("fake-dist", {"fake": answering(described(version="2.5"))})

    assert read() == [
        Tool(
            name="fake",
            distribution="fake-dist",
            program=str(bin_folder / "fake"),
            version="2.5",
            error=None,
            commands=tuple(ROWS),
        )
    ]


def test_describe_runs_the_program_in_an_empty_folder_with_the_entry_variables(
    site, tmp_path, monkeypatch
):
    seen = tmp_path / "seen"
    monkeypatch.setenv("SERVER_SETTING", "kept")
    before = (
        f'{{ pwd; ls -A; echo "${VARIABLE}" "${ANSWER}" "$SERVER_SETTING"; '
        f"cat; }} > {seen}"
    )
    site("fake", {"fake": answering(described(), before=before)})

    read()

    folder, *rest = seen.read_text(encoding="utf-8").splitlines()
    assert rest == [f"describe {folder}/answer.json kept"]
    assert not Path(folder).exists()


def test_the_program_is_found_in_the_record_and_its_path_normalised(site):
    bin_folder = site("fake", {"fake": answering(described())})

    assert one(read()).program == os.path.normpath(bin_folder / "fake")
    assert ".." not in one(read()).program


def test_each_entry_of_a_distribution_finds_its_own_program(site):
    bin_folder = site(
        "both",
        {
            "alpha": answering(described("alpha")),
            "zeta": answering(described("zeta")),
        },
    )

    assert [(tool.name, tool.program) for tool in read()] == [
        ("alpha", str(bin_folder / "alpha")),
        ("zeta", str(bin_folder / "zeta")),
    ]


def test_a_distribution_without_a_record_installs_no_program(site):
    site("fake-dist", {"fake": answering(described())}, record=False)

    assert read() == [
        Tool(
            "fake",
            "fake-dist",
            None,
            None,
            "its distribution fake-dist installs no program named fake",
        )
    ]


def test_a_record_without_the_program_installs_none(site):
    site("fake-dist", {"fake": None})

    assert one(read()).error == (
        "its distribution fake-dist installs no program named fake"
    )


def test_two_distributions_of_one_name_are_both_listed_and_refused(site):
    site("b-dist", {"twin": answering(described("twin"))})
    site("a-dist", {"twin": answering(described("twin"))})

    found = read()

    error = "twin is registered by two distributions: a-dist, b-dist"
    assert [(tool.distribution, tool.error, tool.commands) for tool in found] == [
        ("a-dist", error, ()),
        ("b-dist", error, ()),
    ]
    assert all(tool.program is not None for tool in found)


def test_three_distributions_of_one_name_are_counted(site):
    for dist in ["c-dist", "a-dist", "b-dist"]:
        site(dist, {"twin": None})

    assert {tool.error for tool in read()} == {
        "twin is registered by 3 distributions: a-dist, b-dist, c-dist"
    }


@pytest.mark.parametrize(
    ("script", "error"),
    [
        pytest.param(
            "#!/bin/sh\nexit 0\n",
            "describe wrote no answer",
            id="no answer",
        ),
        pytest.param(
            f'#!/bin/sh\necho "not JSON" > "${ANSWER}"\n',
            "describe wrote no answer",
            id="no JSON",
        ),
        pytest.param(
            answering({**described(), "format": 2}),
            "describe wrote no answer",
            id="another format",
        ),
        pytest.param(
            answering({**described(), "name": 7}),
            "describe wrote no answer",
            id="a name that is no text",
        ),
        pytest.param(
            answering(described(rows=[{"words": [], "help": "", "marks": []}])),
            "describe wrote no answer",
            id="a row with neither description nor error",
        ),
        pytest.param(
            answering(
                described(
                    rows=[
                        {
                            "words": [],
                            "help": "",
                            "marks": [],
                            "description": {},
                            "error": "E",
                        }
                    ]
                )
            ),
            "describe wrote no answer",
            id="a row with both",
        ),
        pytest.param(
            "#!/bin/sh\necho Traceback >&2\necho 'ModuleNotFoundError: torch' >&2\n"
            "echo >&2\nexit 1\n",
            "describe ended with status 1: ModuleNotFoundError: torch",
            id="a status",
        ),
        pytest.param(
            "#!/bin/sh\nexit 3\n",
            "describe ended with status 3",
            id="a status without a word",
        ),
        pytest.param(
            answering(described(name="img")),
            "describe answered for an app named 'img'; the entry is named 'fake'",
            id="another name",
        ),
    ],
)
def test_a_tool_that_cannot_be_described_is_listed_with_why(site, script, error):
    bin_folder = site("fake-dist", {"fake": script})

    assert read() == [
        Tool("fake", "fake-dist", str(bin_folder / "fake"), None, error),
    ]


def test_a_program_that_cannot_be_run_is_named(site):
    bin_folder = site("fake", {"fake": answering(described())}, mode=0o644)

    program = bin_folder / "fake"
    assert one(read()).error == f"{program} cannot be run: Permission denied"


def test_a_program_the_record_names_that_is_not_there_is_none(site):
    bin_folder = site("fake", {"fake": answering(described())})
    (bin_folder / "fake").unlink()

    assert one(read()).error == "its distribution fake installs no program named fake"


def test_an_install_is_its_distribution_and_its_program_s_path_size_and_time(site):
    bin_folder = site("fake", {"fake": answering(described())}, version="2.0")
    dist = metadata.distribution("fake")
    program = bin_folder / "fake"
    stat = program.stat()

    assert tools._key(dist, str(program)) == (
        "fake",
        "2.0",
        str(program),
        stat.st_size,
        stat.st_mtime_ns,
    )
    program.unlink()
    assert tools._key(dist, str(program)) == ("fake", "2.0", str(program), None, None)


def test_describe_that_does_not_answer_in_time_is_killed(site):
    site("fake", {"fake": "#!/bin/sh\nsleep 30\n"})

    assert one(read(timeout=0.2)).error == "describe did not answer within 0.2 s"


def test_an_unchanged_install_is_not_described_again_and_a_changed_one_is(
    site, tmp_path
):
    calls = tmp_path / "calls"
    bin_folder = site(
        "fake", {"fake": answering(described(), before=f"echo described >> {calls}")}
    )
    known = Tools(group=GROUP)

    first = known.read()
    second = known.read()
    stat = (bin_folder / "fake").stat()
    os.utime(bin_folder / "fake", ns=(stat.st_atime_ns, stat.st_mtime_ns + 1000))
    third = known.read()

    assert first == second == third
    assert calls.read_text(encoding="utf-8") == "described\ndescribed\n"


def test_a_new_version_of_an_unchanged_program_is_described_again(site, tmp_path):
    calls = tmp_path / "calls"
    site("fake", {"fake": answering(described(), before=f"echo described >> {calls}")})
    known = Tools(group=GROUP)
    file = tmp_path / "site" / "fake-1.0.dist-info" / "METADATA"

    known.read()
    file.write_text(file.read_text("utf-8").replace("1.0", "2.0"), "utf-8")
    known.read()

    assert calls.read_text(encoding="utf-8") == "described\ndescribed\n"


def test_a_program_rewritten_to_another_size_at_the_same_time_is_described_again(
    site, tmp_path
):
    calls = tmp_path / "calls"
    bin_folder = site(
        "fake", {"fake": answering(described(), before=f"echo described >> {calls}")}
    )
    program = bin_folder / "fake"
    known = Tools(group=GROUP)

    known.read()
    stat = program.stat()
    program.write_text(f"{program.read_text('utf-8')}# rewritten\n", "utf-8")
    os.utime(program, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    known.read()

    assert program.stat().st_mtime_ns == stat.st_mtime_ns
    assert calls.read_text(encoding="utf-8") == "described\ndescribed\n"


def test_an_error_is_kept_while_the_install_is_unchanged(site, tmp_path):
    calls = tmp_path / "calls"
    site("fake", {"fake": f"#!/bin/sh\necho described >> {calls}\nexit 1\n"})
    known = Tools(group=GROUP)

    known.read()
    known.read()

    assert calls.read_text(encoding="utf-8") == "described\n"


def test_the_tools_come_by_name_then_distribution(site):
    site("one", {"zeta": None, "alpha": None})
    site("two", {"mid": None})

    assert [(tool.name, tool.distribution) for tool in read()] == [
        ("alpha", "one"),
        ("mid", "two"),
        ("zeta", "one"),
    ]


def test_the_tool_to_test_with_is_found_and_described():
    found = one(Tools().read(), "imgtool")

    assert found.distribution == "imgtool"
    assert found.program == os.path.normpath(Path(sys.prefix, "bin", "imgtool"))
    assert (found.version, found.error) == ("1.2", None)
    assert [(row["words"], row["marks"]) for row in found.commands] == [
        (["resize"], []),
        (["wait"], ["service"]),
        (["fail"], []),
        (["upload"], []),
    ]
    assert found.commands[0]["help"] == "Resize every image in a folder."
    assert found.commands[0]["description"] == json.loads(
        json.dumps(describe(imgtool.Resize))
    )


@pytest.mark.parametrize("version", ["1.2", None, ""])
def test_the_version_text_is_what_version_prints(version):
    printed = invoke(registry(App("imgtool-cli", version=version)), ["--version"])

    assert printed.stdout == f"{tools.version_text('imgtool-cli', version)}\n"


def test_the_version_text_of_a_tool_with_and_without_a_version():
    assert tools.version_text("imgtool", "1.2") == "imgtool 1.2"
    assert tools.version_text("imgtool", None) == "imgtool: no version is known"
    assert tools.version_text("imgtool", "") == "imgtool: no version is known"


def tool(error=None, rows=tuple(ROWS), program="/venv/bin/imgtool"):
    return Tool("imgtool", "imgtool", program, "1.2", error, rows)


def test_a_command_of_a_described_tool_is_its_program_and_row():
    assert tools.command_of([tool()], "imgtool", ["resize"]) == (
        "/venv/bin/imgtool",
        ROWS[0],
    )


@pytest.mark.parametrize(
    ("listed", "app", "words", "status", "message"),
    [
        ([tool()], "imgtol", ["resize"], 404, "no tool is named 'imgtol'"),
        (
            [tool(error="describe wrote no answer", rows=(), program=None)],
            "imgtool",
            ["resize"],
            409,
            "imgtool cannot be described: describe wrote no answer",
        ),
        (
            [tool()],
            "imgtool",
            ["resize", "big"],
            404,
            "imgtool has no command 'resize big'",
        ),
        (
            [tool()],
            "imgtool",
            ["sync", "all"],
            409,
            "imgtool sync all cannot be used: E: bad",
        ),
    ],
    ids=["no tool", "not described", "no command", "a command's error"],
)
def test_a_command_that_cannot_be_used_is_refused(listed, app, words, status, message):
    with pytest.raises(Refusal) as refused:
        tools.command_of(listed, app, words)

    assert (refused.value.status, refused.value.message) == (status, message)
    assert str(refused.value) == message


class Delivery(BaseModel):
    folder: str = "out"
    password: SecretStr | None = None


class Upload(BaseModel):
    folder: str
    token: Annotated[SecretStr | None, Hint(envvar="IMGTOOL_TOKEN")] = None
    key: Annotated[SecretStr | None, Field(alias="api_key")] = None
    pin: Annotated[
        SecretStr | None, Field(validation_alias=AliasChoices("pin", "code"))
    ] = None
    delivery: Delivery = Delivery()


class Secret(RootModel[SecretStr]):
    pass


class Defaulted(RootModel[SecretStr]):
    root: SecretStr = SecretStr("kept")


class Signal(RootModel[Annotated[SecretStr, Hint(envvar="IMGTOOL_TOKEN")]]):
    pass


class Plain(RootModel[int]):
    pass


def row_of(model):
    description = json.loads(json.dumps(describe(model)))
    return {"words": [], "help": "", "marks": [], "description": description}


LABEL = "imgtool upload"


@pytest.mark.parametrize(
    "given",
    [
        {"folder": "/data"},
        {"folder": "/data", "delivery": {"folder": "/out"}},
        {"delivery": None, "token": None},
        "not a mapping",
    ],
)
def test_what_holds_no_secret_passes(given):
    tools.refuse_secrets(LABEL, row_of(Upload), given)
    tools.refuse_secrets(LABEL, row_of(Plain), 7)


@pytest.mark.parametrize(
    ("given", "message"),
    [
        (
            {"token": "t0k3n"},
            f"token: {PASSES}; the job reads it from IMGTOOL_TOKEN where it runs",
        ),
        (
            {"api_key": "k"},
            f"api_key: {NO_VARIABLE}",
        ),
        (
            {"key": "k"},
            f"key: {NO_VARIABLE}",
        ),
        (
            {"code": "1234"},
            f"code: {NO_VARIABLE}",
        ),
        (
            {"delivery": {"folder": "/out", "password": "p"}},
            f"delivery.password: {NO_VARIABLE}",
        ),
        (
            {"delivery": "one value"},
            f"delivery: {UNTOLD}, and this setting reads no environment variable",
        ),
    ],
)
def test_a_value_given_at_a_secret_setting_is_refused(given, message):
    with pytest.raises(Refusal) as refused:
        tools.refuse_secrets(LABEL, row_of(Upload), given)

    assert (refused.value.status, refused.value.message) == (400, message)


def test_every_secret_given_is_named():
    with pytest.raises(Refusal) as refused:
        tools.refuse_secrets(LABEL, row_of(Upload), {"api_key": "k", "token": "t"})

    assert refused.value.message.split("; ")[::2] == [
        f"token: {PASSES}",
        f"api_key: {NO_VARIABLE}",
    ]


class Aliased(BaseModel):
    host: str = "h"
    secret: Annotated[SecretStr | None, Field(alias="pass")] = None


class Crossed(BaseModel):
    token: Annotated[SecretStr | None, Field(alias="secret")] = None
    word: Annotated[str, Field(alias="token")] = ""
    inner: Annotated[Aliased, Field(alias="vault")] = Aliased()


@pytest.mark.parametrize(
    ("given", "message"),
    [
        ({"secret": "s"}, f"secret: {NO_VARIABLE}"),
        ({"vault": {"secret": "s"}}, f"vault.secret: {NO_VARIABLE}"),
        ({"inner": {"pass": "s"}}, f"inner.pass: {NO_VARIABLE}"),
    ],
    ids=["its key", "its name in a model's key", "its key in a model's name"],
)
def test_a_value_under_a_secret_s_field_name_is_refused_as_under_its_key(
    given, message
):
    with pytest.raises(Refusal) as refused:
        tools.refuse_secrets(LABEL, row_of(Crossed), given)

    assert (refused.value.status, refused.value.message) == (400, message)


class Guarded(BaseModel):
    model_config = ConfigDict(extra="ignore")
    folder: str = "/data"
    token: Annotated[
        SecretStr | None, Field(validation_alias=AliasPath("auth", "token"))
    ] = None


class Vault(BaseModel):
    model_config = ConfigDict(extra="ignore")
    user: str = "u"
    token: Annotated[
        SecretStr | None, Field(validation_alias=AliasPath("t", 0, "v"))
    ] = None


class Kept(BaseModel):
    vault: Vault = Vault()


class Shared(BaseModel):
    auth: dict[str, str] = {}
    token: Annotated[
        SecretStr | None, Field(validation_alias=AliasPath("auth", "token"))
    ] = None


@pytest.mark.parametrize(
    ("model", "given", "message"),
    [
        (Guarded, {"auth": {"token": "s3cr3t"}}, f"auth.token: {NO_VARIABLE}"),
        (Kept, {"vault": {"t": [{"v": "s3cr3t"}]}}, f"vault.t.0.v: {NO_VARIABLE}"),
        (Shared, {"auth": {"token": "s3cr3t"}}, f"auth.token: {NO_VARIABLE}"),
    ],
    ids=["a model that ignores extras", "a nested one", "a path through a mapping"],
)
def test_a_value_at_a_secret_s_alias_path_is_refused_as_under_its_key(
    model, given, message
):
    with pytest.raises(Refusal) as refused:
        tools.refuse_secrets(LABEL, row_of(model), given)

    assert (refused.value.status, refused.value.message) == (400, message)


@pytest.mark.parametrize(
    "given",
    [
        {"auth": {"user": "u"}},
        {"auth": "a text"},
        {"auth": {"token": None}},
        {"vault": {"t": [{"x": 1}]}},
        {"vault": {"t": []}},
        {"vault": {"t": {"0": {"v": "s"}}}},
        {"vault": {"t": "abc"}},
    ],
)
def test_what_an_alias_path_does_not_reach_holds_no_secret(given):
    tools.refuse_secrets(LABEL, row_of(Guarded), given)
    tools.refuse_secrets(LABEL, row_of(Kept), given)


def test_a_field_name_another_setting_reads_as_its_key_is_that_setting_s():
    tools.refuse_secrets(LABEL, row_of(Crossed), {"token": "a word", "host": "h"})


def test_a_root_model_whose_value_is_secret_takes_none():
    with pytest.raises(Refusal) as refused:
        tools.refuse_secrets(LABEL, row_of(Defaulted), "t0k3n")

    assert refused.value.message == f"root: {NO_VARIABLE}"


def test_a_file_only_command_s_secret_names_no_variable():
    row = {**row_of(Upload), "marks": ["file_only"]}

    with pytest.raises(Refusal) as refused:
        tools.refuse_secrets(LABEL, row, {"token": "t0k3n"})

    assert (refused.value.status, refused.value.message) == (
        400,
        f"token: {NO_VARIABLE}",
    )


class Vault(BaseModel):
    host: str
    secret: SecretStr


class Archive(BaseModel):
    token: SecretStr
    name: str
    vault: Vault
    items: list[str]
    note: SecretStr = SecretStr("kept")


class Auth(BaseModel):
    user: str
    token: SecretStr


class Fetch(BaseModel):
    auth: Auth | None = None


class Item(BaseModel):
    name: str
    token: SecretStr | None = None


class Held(BaseModel):
    items: list[Item]
    target: str | Delivery
    credential: Annotated[SecretStr | int, Hint(envvar="IMGTOOL_CREDENTIAL")]
    vault: Vault
    nullable: Annotated[SecretStr | None, Hint(envvar="IMGTOOL_TOKEN")]
    key: Annotated[SecretStr, Field(validation_alias=AliasChoices("key", "api_key"))]


class Bundle(BaseModel):
    held: Held | None = None


def missing(*path, kind="missing"):
    return {"path": list(path), "kind": kind, "message": "the value is not accepted"}


CANNOT = "cannot be given through the server"
UNLAUNCHABLE = f"{LABEL} cannot be launched from the server with these settings"


@pytest.mark.parametrize(
    ("model", "given", "named"),
    [
        (Archive, {"token": "t0k3n"}, "token is a required secret"),
        (
            Archive,
            {"vault": {"host": "h", "secret": "s"}},
            "vault.secret is a required secret",
        ),
        (
            Archive,
            {"note": "n", "vault": {"secret": "s"}, "token": "t"},
            "token, vault.secret are required secrets",
        ),
        (
            Fetch,
            {"auth": {"user": "ana", "token": "t"}},
            "auth.token is a required secret",
        ),
        (Secret, "t0k3n", "root is a required secret"),
        (Signal, "t0k3n", "root is a required secret"),
        (Signal, None, "root is a required secret"),
        (Held, {"key": "k", "api_key": "k"}, "key is a required secret"),
    ],
    ids=[
        "a secret",
        "in a model",
        "with another",
        "optional",
        "root",
        "root with a variable",
        "root with a variable, none given",
        "two keys",
    ],
)
def test_a_value_given_at_a_required_secret_refuses_the_command(model, given, named):
    with pytest.raises(Refusal) as refused:
        tools.refuse_secrets(LABEL, row_of(model), given)

    assert (refused.value.status, refused.value.message) == (
        409,
        f"{UNLAUNCHABLE}: {named}, which {CANNOT}",
    )


@pytest.mark.parametrize(
    ("given", "message"),
    [
        (
            {"items": [{"name": "a"}]},
            f"items: {UNTOLD}, and this setting reads no environment variable",
        ),
        (
            {"target": "/p"},
            f"target: {UNTOLD}, and this setting reads no environment variable",
        ),
        (
            {"credential": 5},
            (
                f"credential: {UNTOLD}; the job reads it from IMGTOOL_CREDENTIAL "
                "where it runs"
            ),
        ),
        (
            {"vault": "one value"},
            f"vault: {UNTOLD}, and this setting reads no environment variable",
        ),
        (
            {"nullable": "t0k3n"},
            f"nullable: {PASSES}; the job reads it from IMGTOOL_TOKEN where it runs",
        ),
    ],
    ids=["a list", "a choice", "a secret or a number", "a model whole", "nullable"],
)
def test_a_value_at_a_setting_that_is_no_required_secret_is_refused_alone(
    given, message
):
    with pytest.raises(Refusal) as refused:
        tools.refuse_secrets(LABEL, row_of(Held), given)

    assert (refused.value.status, refused.value.message) == (400, message)


@pytest.mark.parametrize(
    ("given", "message"),
    [
        (
            {"held": {"items": [{"name": "a"}]}},
            f"held.items: {UNTOLD}, and this setting reads no environment variable",
        ),
        (
            {"held": {"nullable": "t0k3n"}},
            (
                f"held.nullable: {PASSES}; the job reads it from IMGTOOL_TOKEN "
                "where it runs"
            ),
        ),
    ],
    ids=["a list", "nullable"],
)
def test_a_value_in_a_nested_model_that_is_no_required_secret_is_refused_alone(
    given, message
):
    with pytest.raises(Refusal) as refused:
        tools.refuse_secrets(LABEL, row_of(Bundle), given)

    assert (refused.value.status, refused.value.message) == (400, message)


@pytest.mark.parametrize(
    ("model", "given", "problems", "named"),
    [
        (Archive, {}, [missing("token")], "token is a required secret"),
        (
            Archive,
            {},
            [missing("name"), missing("token"), missing("vault", "secret")],
            "token, vault.secret are required secrets",
        ),
        (
            Fetch,
            {"auth": {"user": "ana"}},
            [missing("auth", "token")],
            "auth.token is a required secret",
        ),
        (
            Archive,
            {"token": None},
            [missing("token", kind="string_type")],
            "token is a required secret",
        ),
        (
            Archive,
            {"vault": {"secret": None}},
            [missing("vault", "secret", kind="string_type")],
            "vault.secret is a required secret",
        ),
        (
            Held,
            {"key": None, "api_key": None},
            [
                missing("api_key", kind="given_twice"),
                missing("key", kind="string_type"),
            ],
            "api_key is a required secret",
        ),
    ],
    ids=[
        "missing",
        "several",
        "in an optional model",
        "null",
        "null in a model",
        "twice",
    ],
)
def test_a_required_secret_the_check_misses_refuses_the_command(
    model, given, problems, named
):
    with pytest.raises(Refusal) as refused:
        tools.refuse_required_secrets(LABEL, row_of(model), given, problems)

    assert (refused.value.status, refused.value.message) == (
        409,
        f"{UNLAUNCHABLE}: {named}, which {CANNOT}",
    )


@pytest.mark.parametrize(
    ("given", "problems"),
    [
        ({}, []),
        ({}, [missing("name"), missing("vault", "host")]),
        ({"token": 5}, [missing("token", kind="string_type")]),
        ({"note": None}, [missing("note", kind="string_type")]),
        ({"name": None}, [missing("name", kind="string_type")]),
        ({"vault": 5}, [missing("vault", "secret", kind="string_type")]),
        (
            {"items": [None]},
            [missing("items", 0), missing("name", "x"), missing("nothing"), missing()],
        ),
        ({}, ["not a problem", {"kind": "missing", "path": "token"}]),
    ],
    ids=[
        "none",
        "not secrets",
        "not missing",
        "a null not required",
        "a null not secret",
        "no null there",
        "no such secret",
        "not problems",
    ],
)
def test_what_names_no_missing_secret_refuses_nothing(given, problems):
    tools.refuse_required_secrets(LABEL, row_of(Archive), given, problems)


@pytest.mark.parametrize(
    ("given", "problems"),
    [
        ({}, [missing("vault"), missing("items"), missing("nullable")]),
        ({"vault": None}, [missing("vault", kind="model_type")]),
        ({"items": None}, [missing("items", kind="list_type")]),
        (
            {"target": None},
            [
                missing("target", kind="string_type"),
                missing("target", kind="model_type"),
            ],
        ),
        (
            {"credential": None},
            [missing("credential", kind="string_type"), missing("credential")],
        ),
        ({"vault": 5}, [missing("vault", kind="model_type")]),
    ],
    ids=["missing", "a model null", "a list null", "a choice null", "two", "a number"],
)
def test_what_is_no_required_secret_value_is_left_to_the_check(given, problems):
    tools.refuse_required_secrets(LABEL, row_of(Held), given, problems)


@pytest.mark.parametrize(
    ("given", "problems"),
    [
        ({"held": {}}, [missing("held", "items"), missing("held", "nullable")]),
        (
            {"held": {"items": None, "nullable": None}},
            [missing("held", "items", kind="list_type")],
        ),
    ],
    ids=["missing", "null"],
)
def test_what_is_no_required_secret_value_in_a_nested_model_is_left_to_the_check(
    given, problems
):
    tools.refuse_required_secrets(LABEL, row_of(Bundle), given, problems)


class Sealed(BaseModel):
    host: str
    secret: Annotated[SecretStr, Hint(envvar="IMGTOOL_VAULT")]


class Signed(BaseModel):
    token: Annotated[SecretStr, Hint(envvar="IMGTOOL_TOKEN")]
    name: str
    vault: Sealed
    key: SecretStr


@pytest.mark.parametrize(
    ("given", "message"),
    [
        (
            {"token": "t0k3n"},
            f"token: {PASSES}; the job reads it from IMGTOOL_TOKEN where it runs",
        ),
        (
            {"vault": {"secret": "s"}},
            (
                f"vault.secret: {PASSES}; the job reads it from IMGTOOL_VAULT where "
                "it runs"
            ),
        ),
    ],
    ids=["a secret", "in a model"],
)
def test_a_value_given_at_a_required_secret_the_job_reads_names_its_variable(
    given, message
):
    with pytest.raises(Refusal) as refused:
        tools.refuse_secrets(LABEL, row_of(Signed), given)

    assert (refused.value.status, refused.value.message) == (400, message)


def test_a_required_secret_that_names_no_variable_still_refuses_the_command():
    with pytest.raises(Refusal) as refused:
        tools.refuse_secrets(LABEL, row_of(Signed), {"token": "t", "key": "k"})

    assert (refused.value.status, refused.value.message) == (
        409,
        f"{UNLAUNCHABLE}: key is a required secret, which {CANNOT}",
    )


def test_a_file_only_command_s_required_secret_refuses_it_whatever_it_names():
    row = {**row_of(Signed), "marks": ["file_only"]}

    with pytest.raises(Refusal) as given:
        tools.refuse_secrets(LABEL, row, {"token": "t0k3n"})
    with pytest.raises(Refusal) as missing_one:
        tools.refuse_required_secrets(LABEL, row, {}, [missing("token")])

    named = f"{UNLAUNCHABLE}: token is a required secret, which {CANNOT}"
    assert (given.value.status, given.value.message) == (409, named)
    assert (missing_one.value.status, missing_one.value.message) == (409, named)
    answer = {"ok": False, "problems": [missing("token")]}
    assert tools.without_read_secrets(row, answer) == answer


@pytest.mark.parametrize(
    "given",
    [{}, {"token": None}, {"vault": {"secret": None}}],
    ids=["missing", "null", "null in a model"],
)
def test_a_required_secret_the_job_reads_refuses_no_command_missing_or_null(given):
    problems = [
        missing("token"),
        missing("token", kind="string_type"),
        missing("vault", "secret", kind="string_type"),
    ]

    tools.refuse_required_secrets(LABEL, row_of(Signed), given, problems)


def test_a_missing_problem_at_a_required_secret_the_job_reads_is_dropped():
    problems = [
        missing("token"),
        missing("name"),
        missing("vault", "secret"),
        missing("token", kind="string_type"),
        missing("key"),
    ]

    answer = tools.without_read_secrets(
        row_of(Signed), {"ok": False, "problems": problems}
    )

    assert answer == {"ok": False, "problems": [problems[1], *problems[3:]]}


def test_a_check_left_with_no_problem_passes_with_no_notice():
    problems = [missing("token"), missing("vault", "secret")]
    passed = {"ok": True, "notices": [{"path": ["x"], "control": [], "message": "m"}]}

    answer = tools.without_read_secrets(
        row_of(Signed), {"ok": False, "problems": problems}
    )

    assert answer == {"ok": True, "notices": []}
    assert tools.without_read_secrets(row_of(Signed), passed) is passed


def test_a_missing_problem_at_what_is_no_required_secret_the_job_reads_is_kept():
    problems = [missing("nullable"), missing("credential"), missing("vault", "secret")]
    answer = {"ok": False, "problems": problems}

    assert tools.without_read_secrets(row_of(Held), answer) == answer
    assert tools.without_read_secrets(row_of(Upload), answer) == answer


def test_alias_path_secrets_are_matched_in_without_read_and_refuse_required():
    class Sub(BaseModel):
        token: Annotated[
            SecretStr,
            Hint(envvar="SUB_TOKEN"),
            Field(validation_alias=AliasPath("auth", "token")),
        ]

    class PathedSecrets(BaseModel):
        auth: int = 1
        token: Annotated[
            SecretStr,
            Hint(envvar="TOP_TOKEN"),
            Field(validation_alias=AliasPath("auth", "token")),
        ]
        nested: Sub

    class UnreadPathed(BaseModel):
        token: Annotated[SecretStr, Field(validation_alias=AliasPath("auth", "token"))]
        indexed: Annotated[
            SecretStr, Field(validation_alias=AliasPath("keys", 0, "secret"))
        ]

    problems = [
        missing("auth", "token"),
        missing("nested", "auth", "token"),
    ]
    assert tools.without_read_secrets(
        row_of(PathedSecrets), {"ok": False, "problems": problems}
    ) == {"ok": True, "notices": []}
    unknown = [missing("nested", "nope")]
    assert tools.without_read_secrets(
        row_of(PathedSecrets), {"ok": False, "problems": unknown}
    ) == {"ok": False, "problems": unknown}

    with pytest.raises(Refusal) as missing_refused:
        tools.refuse_required_secrets(
            LABEL,
            row_of(UnreadPathed),
            {},
            [missing("auth", "token")],
        )
    assert missing_refused.value.status == 409
    assert "auth.token" in missing_refused.value.message

    with pytest.raises(Refusal) as null_refused:
        tools.refuse_required_secrets(
            LABEL,
            row_of(UnreadPathed),
            {"keys": [{"secret": None}]},
            [missing("keys", 0, "secret", kind="string_type")],
        )
    assert null_refused.value.status == 409
    assert "keys.0.secret" in null_refused.value.message

    # Empty problem path, bool step vs int step, and unknown nested path match none.
    class IndexedOne(BaseModel):
        token: Annotated[
            SecretStr,
            Hint(envvar="TOK"),
            Field(validation_alias=AliasPath("keys", 1, "s")),
        ]

    bool_step = [{"path": ["keys", True, "s"], "kind": "missing", "message": "m"}]
    assert tools.without_read_secrets(
        row_of(IndexedOne), {"ok": False, "problems": bool_step}
    ) == {"ok": False, "problems": bool_step}

    class PathSwappedSecret(BaseModel):
        a: Annotated[SecretStr, Field(alias="x")] = SecretStr("s")
        b: Annotated[int, Field(validation_alias=AliasPath("a", "b"))] = 2

    tools.refuse_secrets(LABEL, row_of(PathSwappedSecret), {"a": {"b": 20}})

    tools.refuse_required_secrets(
        LABEL,
        row_of(UnreadPathed),
        {"keys": []},
        [
            {"path": [], "kind": "missing", "message": "m"},
            missing("keys", 0, "secret", kind="string_type"),
            missing("auth", "token", "deeper", kind="string_type"),
        ],
    )


PROGRAM = str(Path(sys.prefix, "bin", "imgtool"))


def test_check_answers_what_the_tool_answers(tmp_path):
    passed = tools.check(PROGRAM, ["resize"], {"folder": str(tmp_path)})
    refused = tools.check(PROGRAM, ["resize"], {"folder": str(tmp_path), "width": 50})

    assert passed == {"ok": True, "notices": []}
    assert refused["ok"] is False
    assert [problem["path"] for problem in refused["problems"]] == [["width"]]


def test_check_reads_no_variable_so_a_required_secret_is_a_problem(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("IMGTOOL_TOKEN", "t0k3n")

    answer = tools.check(PROGRAM, ["upload"], {"folder": str(tmp_path)})

    assert answer["ok"] is False
    assert [problem["path"] for problem in answer["problems"]] == [["token"]]


def program(tmp_path, text):
    path = tmp_path / "tool"
    path.write_text(text, encoding="utf-8")
    path.chmod(0o755)
    return str(path)


def test_check_hands_the_words_and_what_was_given_in_an_empty_folder(tmp_path):
    seen = tmp_path / "seen"
    script = (
        f'#!/bin/sh\n{{ pwd; ls -A; echo "${VARIABLE}" "$@"; cat; }} > {seen}\n'
        f'echo \'{{"ok": true, "notices": []}}\' > "${ANSWER}"\n'
    )

    answer = tools.check(program(tmp_path, script), ["sync", "all"], {"a": [1, "b"]})

    folder, *rest = seen.read_text(encoding="utf-8").splitlines()
    assert answer == {"ok": True, "notices": []}
    assert rest == ["check sync all", '{"a": [1, "b"]}']
    assert not Path(folder).exists()


@pytest.mark.parametrize(
    ("script", "message"),
    [
        pytest.param(
            "#!/bin/sh\necho 'it broke' >&2\nexit 1\n",
            "check ended with status 1: it broke",
            id="a status",
        ),
        pytest.param("#!/bin/sh\nexit 2\n", "check wrote no answer", id="no answer"),
        pytest.param(
            f'#!/bin/sh\necho \'{{"ok": "yes"}}\' > "${ANSWER}"\n',
            "check wrote no answer",
            id="another document",
        ),
        pytest.param(
            f'#!/bin/sh\necho \'{{"error": "no command"}}\' > "${ANSWER}"\nexit 2\n',
            "check answered: no command",
            id="the question refused",
        ),
    ],
)
def test_check_without_an_answer_is_refused_with_502(tmp_path, script, message):
    with pytest.raises(Refusal) as refused:
        tools.check(program(tmp_path, script), ["resize"], {})

    assert (refused.value.status, refused.value.message) == (502, message)


def test_check_that_does_not_answer_in_time_is_refused(tmp_path):
    slow = program(tmp_path, "#!/bin/sh\nsleep 30\n")

    with pytest.raises(Refusal) as refused:
        tools.check(slow, ["resize"], {}, timeout=0.2)

    assert refused.value.message == "check did not answer within 0.2 s"


def test_check_of_a_program_that_cannot_be_run_is_refused(tmp_path):
    missing = str(tmp_path / "missing")

    with pytest.raises(Refusal) as refused:
        tools.check(missing, ["resize"], {})

    assert refused.value.message == f"{missing} cannot be run: {NO_SUCH_FILE}"


def test_the_tools_to_describe_are_described_at_the_same_time(site, tmp_path):
    started = tmp_path / "started"
    started.mkdir()
    together = (
        f'touch "{started}/$$"; n=0; '
        f'while [ "$(ls "{started}" | wc -l)" -lt 3 ]; do '
        "n=$((n + 1)); [ $n -gt 3000 ] && exit 1; sleep 0.01; done"
    )
    names = ("one", "two", "three")
    site(
        "slow",
        {name: answering(described(name), before=together) for name in names},
    )

    found = read()

    assert [(tool.name, tool.error) for tool in found] == [
        ("one", None),
        ("three", None),
        ("two", None),
    ]
