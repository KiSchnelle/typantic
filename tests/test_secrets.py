"""A secret works as a flag but is warned about, reads a file, and is asked for."""

import codecs
import io
import typing
from typing import Annotated, Literal, NewType

import pytest
from harness import invoke
from pydantic import AliasChoices, BaseModel, Field, RootModel, Secret, SecretStr

from typantic import App
from typantic.description import _secret_type, describe
from typantic.line import NOTHING, Misread, read_line
from typantic.markers import Hint
from typantic.options import assign
from typantic.sources import asked, merged, variables

VISIBLE = (
    "a secret given on the command line is visible to other users of this "
    "machine; give it as"
)
DASH_VALUE = "a value that starts with a dash is written"


class Login(BaseModel):
    user: str = "guest"
    password: SecretStr


class Vault(BaseModel):
    token: Annotated[SecretStr, Hint(envvar="VAULT_TOKEN")]
    pin: Secret[int] = Secret[int](0)
    keys: dict[str, SecretStr] = {}
    login: Login | None = None
    host: str = "localhost"


class Account(BaseModel):
    account: Login
    code: Secret[int]
    keys: dict[str, SecretStr]
    note: SecretStr | None = None


class Aliased(BaseModel):
    token: SecretStr = Field(validation_alias=AliasChoices("tok", "token"))


def line(*words, model=Vault, stdin=""):
    options = assign(model)
    defs = describe(model)["schema"].get("$defs", {})
    stream = None if stdin is None else io.StringIO(stdin)
    return read_line(options, defs, words, stream)


def asker(*answers):
    pending, prompts = list(answers), []

    def ask(prompt):
        prompts.append(prompt)
        if not pending:
            raise EOFError
        return pending.pop(0)

    return ask, prompts


def ask(model, given, *answers):
    options = assign(model)
    defs = describe(model)["schema"].get("$defs", {})
    function, prompts = asker(*answers)
    return asked(options, defs, given, function), prompts


# A secret typed as a flag's value.
def test_a_secret_typed_as_a_flag_works_and_is_warned_about_without_a_quote():
    found = line("--token", "s3cret")

    assert found.mapping == {"token": "s3cret"}
    assert found.warnings == [
        (
            f"--token: {VISIBLE} --token @FILE, --token @- (standard input), "
            "$VAULT_TOKEN or at the prompt"
        ),
    ]
    assert "s3cret" not in found.warnings[0]


def test_the_warning_names_only_the_ways_a_setting_has():
    found = line("--pin", "5", "--keys", '{"a": "x"}')

    assert found.mapping == {"pin": 5, "keys": {"a": "x"}}
    assert found.warnings == [
        f"--pin: {VISIBLE} --pin @FILE or --pin @- (standard input)",
        f"--keys: {VISIBLE} --keys @FILE or --keys @- (standard input)",
    ]


def test_a_secret_typed_in_any_use_is_warned_about(tmp_path):
    path = tmp_path / "token"
    path.write_text("from-file\n", encoding="utf-8")

    assert line("--token", f"@{path}", "--token", "typed").warnings
    found = line("--token", "typed", "--token", f"@{path}")
    assert found.warnings
    assert found.mapping == {"token": "from-file"}


def test_a_secret_given_after_equals_is_taken_even_with_a_dash():
    assert line("--token=-s3cret").mapping == {"token": "-s3cret"}


# A secret read from a file or standard input.
def test_a_secret_is_read_from_a_file_without_one_trailing_newline(tmp_path):
    path = tmp_path / "token"
    path.write_text("from-file\n\n", encoding="utf-8")

    found = line("--token", f"@{path}")

    assert found.mapping == {"token": "from-file\n"}
    assert found.warnings == []


@pytest.mark.parametrize(
    ("written", "secret"),
    [
        (b"s3cret\r\n", "s3cret"),
        (b"s3cret\n", "s3cret"),
        (b"s3cret\r\n\r\n", "s3cret\r\n"),
        (b"s3cret\r", "s3cret\r"),
        (b"s3\rcret", "s3\rcret"),
        (b"s3\r\ncret\r\n", "s3\r\ncret"),
    ],
    ids=["crlf", "lf", "two crlf", "lone cr at the end", "lone cr inside", "inside"],
)
def test_a_secret_drops_one_line_ending_cr_lf_or_lf_and_keeps_a_lone_cr(
    tmp_path, written, secret
):
    path = tmp_path / "token"
    path.write_bytes(written)

    filed = line("--token", f"@{path}")
    piped = line("--token", "@-", stdin=written.decode())

    assert filed.mapping == {"token": secret}
    assert piped.mapping == {"token": secret}


def test_a_secret_number_written_with_cr_lf_is_read_by_rule_t(tmp_path):
    path = tmp_path / "pin"
    path.write_bytes(b"42\r\n")

    assert line("--pin", f"@{path}").mapping == {"pin": 42}
    assert line("--pin", "@-", stdin="42\r\n").mapping == {"pin": 42}


def test_a_secret_read_from_a_file_or_standard_input_drops_a_byte_order_mark(
    tmp_path,
):
    path = tmp_path / "token"
    path.write_bytes(codecs.BOM_UTF8 + b"s3cr3t\n")
    keys = tmp_path / "keys.yaml"
    keys.write_bytes(codecs.BOM_UTF8 + b"a: s3cr3t\n")

    filed = line("--token", f"@{path}", "--keys", f"@{keys}")
    piped = line("--token", "@-", stdin="\ufeffs3cr3t\n")
    document = line("--keys", "@-", stdin='\ufeff{"a": "s3cr3t"}')

    assert filed.mapping == {"token": "s3cr3t", "keys": {"a": "s3cr3t"}}
    assert piped.mapping == {"token": "s3cr3t"}
    assert document.mapping == {"keys": {"a": "s3cr3t"}}


def test_a_secret_is_read_from_standard_input_by_rule_t():
    found = line("--pin", "@-", stdin="42\n")

    assert found.mapping == {"pin": 42}
    assert found.origins == {("pin",): "--pin"}


def test_a_secret_that_cannot_be_read_is_a_problem_of_its_option(tmp_path):
    assert line("--token", "@-", stdin=None).problems == [
        Misread("--token", "standard input is closed"),
    ]
    assert line("--token", f"@{tmp_path / 'missing'}").problems == [
        Misread("--token", "the file cannot be read: No such file or directory"),
    ]
    binary = tmp_path / "token"
    binary.write_bytes(b"\xff\xfe")
    assert line("--token", f"@{binary}").problems == [
        Misread("--token", "the file is not UTF-8 text"),
    ]


def test_at_an_option_that_is_not_secret_and_takes_one_value_at_is_text():
    assert line("--host", "@x").mapping == {"host": "@x"}


# A word meant as a secret is never quoted.
@pytest.mark.parametrize("meant", ["-s3cret", "--s3cret", "--Pa55word", "--s3cret=x"])
def test_a_dash_word_after_a_secret_flag_that_needs_a_value_is_passed_over(meant):
    found = line("--token", meant, "--host", "h")

    assert found.problems == [
        Misread("--token", f"needs a value ({DASH_VALUE} --token=VALUE)"),
    ]
    assert found.mapping == {"host": "h"}


@pytest.mark.parametrize(
    "words",
    [
        ["--tokens3cret"],
        ["--token:s3cret"],
        ["--token-s3cret"],
        ["--tokens3cret=x"],
        ["-tokens3cret"],
        ["-tokenhunter"],
        ["---tokens3cret"],
        ["\u2013tokens3cret"],
        ["--tokens3cret", "next"],
    ],
)
def test_a_word_that_starts_with_a_secret_flag_is_named_by_that_flag(words):
    found = line(*words)

    assert found.problems == [
        Misread("--token", "a value is written --token=VALUE or as the next word"),
    ]
    assert found.mapping == {}


@pytest.mark.parametrize(
    ("word", "problem"),
    [
        ("-token=s3cret", Misread("-token", "not an option; did you mean --token?")),
        (
            "---token=s3cret",
            Misread("---token", f"not an option ({DASH_VALUE} --name=VALUE)"),
        ),
        ("--tokn=s3cret", Misread("--tokn", "no such option; did you mean --token?")),
    ],
)
def test_a_word_refused_is_named_up_to_its_first_equals_sign(word, problem):
    assert line(word).problems == [problem]


def test_the_value_word_after_an_unknown_option_goes_with_it():
    found = line("--tokn", "s3cret", "--hots", "h", "-x", "y", "--zzz=a", "b")

    assert found.problems == [
        Misread("--tokn", "no such option; did you mean --token?"),
        Misread("--hots", "no such option; did you mean --host?"),
        Misread("-x", "no such option"),
        Misread("--zzz", "no such option"),
        Misread("arguments", "1 more than the command takes (it takes none)"),
    ]


class ShortSecret(BaseModel):
    verbose: Annotated[bool, Hint(short="-v")] = False
    token: Annotated[SecretStr | None, Hint(short="-t")] = None
    vault_token: SecretStr | None = None
    host: str = "localhost"


@pytest.mark.parametrize(
    "words",
    [
        ["\u2014token", "-MYSECRET", "--host", "h"],
        ["\u2013token", "-MYSECRET", "--host", "h"],
        ["---token", "-MYSECRET", "--host", "h"],
        ["-vt", "-MYSECRET", "--host", "h"],
        ["-vt=-MYSECRET", "--host", "h"],
        ["-tv", "-MYSECRET", "--host", "h"],
        ["-token", "-MYSECRET", "--host", "h"],
        ["-vault-token", "-MYSECRET", "--host", "h"],
    ],
)
def test_a_dash_secret_after_a_refused_or_combined_flag_is_passed_over(words):
    found = line(*words, model=ShortSecret)

    assert len(found.problems) == 1
    assert "MYSECRET" not in str(found.problems)
    assert found.mapping == {"host": "h"}


@pytest.mark.parametrize(
    ("argv", "expected_where"),
    [
        (["--token=MYSECRET"], "--token"),
        (["--token=MYSECRET", "run"], "--token"),
        (["=MYSECRET"], "="),
        ([""], ""),
        (["--tokenMYSECRET", "run"], "--token"),
        (["---tokenMYSECRET", "run"], "--token"),
        (["\u2013tokenMYSECRET", "run"], "--token"),
        (["--tokenMY=SECRET", "run"], "--token"),
        (["-tMYSECRET", "run"], "-t"),
        (["-tokenMYSECRET", "run"], "-t"),
        (["-vtMYSECRET", "run"], "-vt"),
        (["\u2013tMYSECRET", "run"], "-t"),
        (["---tMYSECRET", "run"], "-t"),
        (["-vtMY-SECRET", "run"], "-vt"),
        (["--tMYSECRET", "run"], "-t"),
        (["--vtMYSECRET", "run"], "-vt"),
        (["--vault-tokenMYSECRET", "run"], "--vault-token"),
        (["--verbose", "run"], "--verbose"),
        (["-vq", "run"], "-vq"),
        (["--hostname", "run"], "--hostname"),
        (["--token", "run"], "--token"),
        (["-t", "run"], "-t"),
    ],
)
def test_an_unknown_command_word_hides_any_value_after_equals(argv, expected_where):
    app = App("tool")
    app.add(ShortSecret, lambda _s: None, name="run")

    ran = invoke(app, argv)

    assert ran.exit_code == 2
    assert "MYSECRET" not in ran.stderr
    expected = f"error: {expected_where}: no such command; the commands are run\n"
    assert ran.stderr == expected


@pytest.mark.parametrize(
    ("word", "named"),
    [
        ("-vtMYSECRET", "-vt"),
        ("-vvtMYSECRET", "-vvt"),
        ("\u2013tMYSECRET", "-t"),
        ("\u2014vtMYSECRET", "-vt"),
        ("---tMYSECRET", "-t"),
        ("-vtMY-SECRET", "-vt"),
    ],
)
def test_a_secret_glued_to_its_short_flag_behind_switches_or_dashes_is_not_named(
    word,
    named,
):
    found = line(word, "--host", "h", model=ShortSecret)

    assert "MYSECRET" not in str(found.problems)
    assert [problem.where for problem in found.problems] == [named]
    assert found.mapping == {"host": "h"}


def test_a_short_flag_that_takes_a_value_ends_the_run_of_switches():
    # "-o" takes a value, so what follows it in the word is its value, not
    # more flags: the secret option's letter after it is no flag there.
    class Valued(BaseModel):
        out: Annotated[str, Hint(short="-o")] = "a"
        token: Annotated[SecretStr | None, Hint(short="-t")] = None

    app = App("tool")
    app.add(Valued, lambda _s: None, name="run")

    ran = invoke(app, ["-otvalue", "run"])

    assert ran.stderr == "error: -otvalue: no such command; the commands are run\n"


def test_a_word_that_selects_no_command_is_named_whole_where_it_is_no_flag():
    app = App("tool")
    app.add(ShortSecret, lambda _s: None, name="run")

    ran = invoke(app, ["tokenMYSECRET", "run"])

    assert (ran.exit_code, ran.stderr) == (
        2,
        "error: tokenMYSECRET: no such command; the commands are run\n",
    )


def test_a_secret_glued_to_a_nested_flag_before_the_command_is_not_printed():
    class Db(BaseModel):
        password: SecretStr | None = None

    class Stored(BaseModel):
        db: Db = Db()

    app = App("tool")
    app.add(Stored, lambda _s: None, name="run")

    ran = invoke(app, ["--db-passwordMYSECRET", "run"])

    assert (ran.exit_code, ran.stderr) == (
        2,
        "error: --db-password: no such command; the commands are run\n",
    )


def test_a_command_whose_options_cannot_be_read_is_passed_over_for_its_secrets(
    capsys,
):
    class Reserving(BaseModel):
        config: int = 0

    app = App("tool")
    app.add(Reserving, lambda _s: None, name="bad")
    app.add(ShortSecret, lambda _s: None, name="run")

    with pytest.raises(SystemExit) as ended:
        app.main(["--tokenMYSECRET", "run"])

    assert ended.value.code == 2
    assert capsys.readouterr().err == (
        "error: --token: no such command; the commands are bad, run\n"
    )


@pytest.mark.parametrize(
    ("following", "after"),
    [
        ("--host", []),
        ("--config", []),
        ("--", [Misread("arguments", "1 more than the command takes (it takes none)")]),
    ],
)
def test_a_flag_or_two_dashes_after_a_secret_flag_is_not_passed_over(following, after):
    found = line("--token", following, "h")

    assert found.problems == [
        Misread("--token", f"needs a value ({DASH_VALUE} --token=VALUE)"),
        *after,
    ]


def test_a_dash_word_after_an_option_that_is_not_secret_is_named():
    assert line("--host", "-x").problems == [
        Misread("--host", f"needs a value ({DASH_VALUE} --host=VALUE)"),
        Misread("-x", "no such option"),
    ]


# A variable is never warned about.
def test_a_secret_given_by_its_variable_is_not_warned_about():
    options = assign(Vault)

    found = variables(options, {}, {"VAULT_TOKEN": "s3cret"})

    assert found.mapping == {"token": "s3cret"}
    assert found.warnings == []


# A required secret still missing is asked for.
def test_a_required_secret_missing_is_asked_for_by_its_flag():
    answers, prompts = ask(Vault, {}, "typed")

    assert answers.mapping == {"token": "typed"}
    assert answers.origins == {("token",): "--token"}
    assert prompts == ["--token (secret, not shown): "]


def test_a_secret_given_or_not_required_or_not_one_value_is_not_asked_for():
    answers, prompts = ask(Vault, {"token": "x"}, "typed")

    assert answers.mapping == {}
    assert prompts == []


def test_every_input_key_of_a_secret_counts_as_given():
    description = describe(Aliased)

    given = merged(description, [{"token": "x"}])
    answers, prompts = ask(Aliased, given, "typed")

    assert given == {"tok": "x"}
    assert answers.mapping == {}
    assert prompts == []


def test_a_secret_inside_an_optional_nested_model_is_asked_for_where_it_is_given():
    assert ask(Vault, {"token": "x"})[1] == []
    assert ask(Vault, {"token": "x", "login": None})[1] == []
    answers, prompts = ask(Vault, {"token": "x", "login": {"user": "u"}}, "pw")

    assert prompts == ["--login-password (secret, not shown): "]
    assert answers.mapping == {"login": {"password": "pw"}}


def test_a_secret_inside_a_required_nested_model_is_asked_for():
    answers, prompts = ask(Account, {}, "pw", "7")

    assert prompts == [
        "--account-password (secret, not shown): ",
        "--code (secret, not shown): ",
    ]
    assert answers.mapping == {"account": {"password": "pw"}, "code": 7}


def test_an_empty_answer_or_the_end_of_input_leaves_a_secret_missing():
    answers, prompts = ask(Account, {}, "")

    assert answers.mapping == {}
    assert len(prompts) == 2


def test_an_answer_rule_t_refuses_is_a_problem_of_the_flag():
    answers, _ = ask(Account, {"account": {"password": "pw"}}, "1e400")

    assert answers.problems == [
        Misread(
            "--code",
            "a number too large for a float is not read; .inf spells infinity",
        ),
    ]
    assert ("code",) not in answers.values


def test_a_root_secret_is_asked_for_as_its_value():
    root = RootModel[SecretStr]

    answers, prompts = ask(root, NOTHING, "typed")

    assert answers.mapping == "typed"
    assert prompts == ["--value (secret, not shown): "]
    assert ask(root, "given")[1] == []


type _AliasedMode = Secret[Literal["alpha", "beta"]]
_Pin = NewType("_Pin", Secret[int])


class _RootPin(RootModel[Secret[int]]):
    pass


type _Endless = Annotated[_Endless, "again"]


class _Wrapped(BaseModel):
    plain: Secret[int] = Secret(1)
    aliased: _AliasedMode = Secret("alpha")
    annotated: Annotated[_AliasedMode, "note"] = Secret("alpha")
    new: _Pin = _Pin(Secret(1))
    root: _RootPin = _RootPin(Secret(1))
    maybe: _Pin | None = None
    listed: list[Secret[int]] = []
    open: int = 0


def test_a_secret_behind_an_alias_a_new_type_or_a_root_model_is_a_secret():
    # Each is written to a job's files and shown on the page as its control
    # says, so one read as no secret would be stored and echoed in clear.
    settings = describe(_Wrapped)["settings"]
    controls = {name: node["secret"] for name, node in settings.items()}

    assert controls == {
        "plain": True,
        "aliased": True,
        "annotated": True,
        "new": True,
        "root": True,
        "maybe": True,
        "listed": False,
        "open": False,
    }


def test_a_type_that_wraps_itself_without_end_is_read_as_no_secret():
    assert _secret_type(_Endless) is False


class _WithPin(BaseModel):
    pin: Secret[int] = Secret(1)
    name: str = "a"


class _NoPin(BaseModel):
    name: str = "a"


_Boxed = NewType("_Boxed", _WithPin)


class _Outer(BaseModel):
    inner: _Boxed = _Boxed(_WithPin())


class _HoldsModels(BaseModel):
    boxed: _Boxed = _Boxed(_WithPin())
    rooted: RootModel[_WithPin] = RootModel[_WithPin](_WithPin())
    maybe: RootModel[_WithPin] | None = None
    either: _WithPin | _NoPin = _NoPin()
    deeper: RootModel[_Outer] = RootModel[_Outer](_Outer())
    open_box: RootModel[_NoPin] = RootModel[_NoPin](_NoPin())
    open_either: _NoPin | int = 0


def test_a_model_behind_a_new_type_a_root_model_or_a_union_keeps_its_secret():
    # Such a setting is one value, written to a job's files and shown on the
    # page whole: a secret among its model's fields makes the value secret.
    settings = describe(_HoldsModels)["settings"]

    assert {name: node["secret"] for name, node in settings.items()} == {
        "boxed": True,
        "rooted": True,
        "maybe": True,
        "either": True,
        "deeper": True,
        "open_box": False,
        "open_either": False,
    }
    assert all(node["settings"] is None for node in settings.values())


def test_a_secret_is_found_among_many_members_of_a_union():
    # The bound is on how deep a type is wrapped, not on how many types
    # are read: a secret after many other members is still one.
    members = tuple(Annotated[int, index] for index in range(40))
    wide = typing.Union[(Secret[int], *members)]
    late = typing.Union[(*members, Secret[int])]

    assert _secret_type(wide) is True
    assert _secret_type(late) is True
    assert _secret_type(typing.Union[(*members, str)]) is False


type _Tree = _Tree | Annotated[_Tree, "again"] | int | None
type _SecretTree = _SecretTree | Annotated[_SecretTree, "again"] | Secret[int]


def test_a_union_that_names_itself_twice_is_read_once():
    # Each wrapper is read once: read once per path, such a type takes two
    # to the power of the depth to end.
    assert _secret_type(_Tree) is False
    assert _secret_type(_SecretTree) is True


class _OtherShorts(BaseModel):
    tag: Annotated[str, Hint(short="-t")] = "x"
    vault: Annotated[str, Hint(short="-v")] = "x"


@pytest.mark.parametrize(
    ("order", "word", "named"),
    [
        (("secret", "other"), "-tMYSECRET", "-t"),
        (("other", "secret"), "-tMYSECRET", "-t"),
        (("secret", "other"), "-vtMYSECRET", "-vt"),
        (("other", "secret"), "-vtMYSECRET", "-vt"),
        (("other", "secret"), "--vtMYSECRET", "-vt"),
    ],
)
def test_a_glued_secret_is_hidden_where_another_command_uses_its_letters(
    order,
    word,
    named,
):
    # "-t" is a secret option in one command and a plain one in the other,
    # and "-v" a switch in one and an option with a value in the other:
    # the word is read with each command's own options.
    models = {"secret": ShortSecret, "other": _OtherShorts}
    app = App("tool")
    for name in order:
        app.add(models[name], lambda _s: None, name=name)

    ran = invoke(app, [word, "secret"])

    assert ran.exit_code == 2
    assert "MYSECRET" not in ran.stderr
    assert ran.stderr.startswith(f"error: {named}: no such command")
