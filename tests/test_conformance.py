"""Every catalogue sample, typed as a user types it, builds what pydantic builds.

Each valid sample is written as a command line: one flag per setting, a list
item per use, a tuple's slots after its flag, a nested model's fields by their
flags, one JSON document for anything else, and text quoted where the reading
of a flag's text would otherwise read it as something else. It runs through the
harness's ``invoke`` and the settings are compared with pydantic's on the same
sample. Every sample that builds another value, is refused, or cannot be typed
is a known limit, named beside it.
"""

import collections
import functools
import json
import warnings

import pytest
from catalogue import ALL, FILESYSTEM_ROOT, given_for, model_for, same, value_of
from harness import check, command, invoke

from typantic.app import App
from typantic.command import AppError
from typantic.description import describe
from typantic.reading import NULL, TEXT, ReadError, kinds, read


class Untyped(Exception):  # noqa: N818 - a sample that is not typed, not an error
    """A sample that cannot be written as a command line."""


def is_value(word):
    return not word.startswith("-") or word == "-" or word[1] in "0123456789."


def text_of(value, node, defs):
    """The text a user types for a scalar, quoted where its reading differs."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return json.dumps(value)
    if isinstance(value, int | float):
        return repr(value)
    if not isinstance(value, str):
        msg = "a structure at a setting that takes one value"
        raise Untyped(msg)
    taken = kinds(node, defs)
    if "string" in taken and taken != TEXT:
        try:
            plain = read(value, node, defs) == value
        except ReadError:
            plain = False
        if not plain or (value.startswith('"') and value.endswith('"')):
            return json.dumps(value)
    return value


def flagged(flag, text):
    return [flag, text] if is_value(text) else [f"{flag}={text}"]


def items_of(option, value, defs):
    if value is None:
        return ["null"]
    if value == []:
        return ["[]"]
    texts = [text_of(item, option.places[0], defs) for item in value]
    nulls = "null" in kinds(option.node, defs)
    if any(text == "[]" or (text in NULL and nulls) for text in texts):
        msg = "an item that is the text [] or null"
        raise Untyped(msg)
    return texts


def typed(option, value, defs, positional):  # noqa: PLR0911 - one per kind
    """The words that give one option a value; positional values are collected."""
    if option.kind == "switch":
        if isinstance(value, bool):
            return [option.flag if value else option.negative]
        return [f"{option.flag}={text_of(value, option.places[0], defs)}"]
    if option.kind == "text":
        text = text_of(value, option.places[0], defs)
        if option.positional:
            positional.append(text)
            return []
        return flagged(option.flag, text)
    if option.kind == "repeated":
        texts = items_of(option, value, defs)
        if option.positional:
            positional.extend(texts)
            return []
        return [word for text in texts for word in flagged(option.flag, text)]
    if option.kind == "tuple":
        if value is None:
            return [f"{option.flag}=null"]
        texts = [text_of(v, p, defs) for v, p in zip(value, option.places, strict=True)]
        return [option.flag, *texts]
    return [option.flag, json.dumps(value, allow_nan=False)]


def walk(settings, prefix, given, *, options, defs, positional):
    words, seen = [], set()
    for key, value in given.items():
        found = [name for name, s in settings.items() if key in s["keys"]]
        if not found:
            msg = "a key no setting reads"
            raise Untyped(msg)
        if found[0] in seen:
            msg = "a setting given under two of its keys"
            raise Untyped(msg)
        seen.add(found[0])
        setting = settings[found[0]]
        first = next(key for key in setting["keys"] if isinstance(key, str))
        option = options[(*prefix, first)]
        if option.kind == "nested":
            if not isinstance(value, dict):
                msg = "a nested model given as None"
                raise Untyped(msg)
            path = (*prefix, first)
            words += walk(
                setting["settings"],
                path,
                value,
                options=options,
                defs=defs,
                positional=positional,
            )
        else:
            words += typed(option, value, defs, positional)
    return words


def argv_for(command, given):
    """A command line that gives what a sample gives."""
    description = describe(command.model)
    defs = description["schema"].get("$defs", {})
    options = {option.path: option for option in command.options()}
    positional = []
    if description["root"]:
        words = typed(options[()], given, defs, positional)
    elif isinstance(given, dict):
        words = walk(
            description["settings"],
            (),
            given,
            options=options,
            defs=defs,
            positional=positional,
        )
    else:
        msg = "a whole input that is no mapping"
        raise Untyped(msg)
    return [*words, *positional]


def record(settings):
    return None


@functools.cache
def outcomes():
    """What each valid sample comes to: the counts, and every one that differs."""
    counts, differ = collections.Counter(), {}
    with pytest.MonkeyPatch.context() as patch, warnings.catch_warnings():
        patch.chdir(FILESYSTEM_ROOT)
        warnings.simplefilter("ignore")
        for entry in ALL:
            model = model_for(entry)
            app = App("catalogue")
            app.add(model, record, name="run")
            for sample in entry.valid:
                key = (entry.id, repr(sample.given))
                outcome = sample_outcome(app, entry, sample)
                counts[outcome] += 1
                if outcome != "same value":
                    differ[key] = outcome
    return counts, differ


def sample_outcome(app, entry, sample):
    given = given_for(entry, sample)
    try:
        check(app)
        argv = argv_for(command(app, "run"), given)
    except (AppError, Untyped):
        return "cannot be typed"
    ran = invoke(app, ["run", *argv])
    assert ran.exit_code in {0, 2}, ran.stderr
    if ran.exit_code:
        return "refused"
    want = command(app, "run").model.model_validate(given, strict=False)
    return (
        "same value"
        if same(value_of(entry, ran.settings), value_of(entry, want))
        else "another value"
    )


def test_every_valid_sample_is_counted():
    counts, _ = outcomes()

    assert counts == {
        "same value": 755,
        "another value": 13,
        "refused": 22,
        "cannot be typed": 25,
    }
    assert sum(counts.values()) == sum(len(entry.valid) for entry in ALL)


# Each difference with the known limit behind it: a strict field, whose own
# strictness the catalogue's lenient call sets aside; ambiguous text (a fraction
# or `true` at a place that takes text and numbers, a whole number at a place
# that takes numbers, `true` at a number, a duration, a time or an address as a
# bare number); given in the config file only; a setting read only through an
# alias path; a spelling that would become infinity; a hidden null, which
# SkipJsonSchema hides; the core's keys, which the keys follow; a validator's
# shape, which only the validator reads; an undescribed type, which pydantic
# cannot describe; a strict object, a strict place whose type takes only an
# object of its own, which no line gives.
ANOTHER = {
    ("union-int-str", "1.0"): "ambiguous text",
    ("union-int-str", "True"): "ambiguous text",
    ("union-float-int", "'1'"): "ambiguous text",
    ("list/union-int-str", "[1, '1', 'abc', 1.0, True]"): "ambiguous text",
    ("set/union-int-str", "[1, '1', 'abc', 1.0, True]"): "ambiguous text",
    ("tuple/union-int-str", "[1, True]"): "ambiguous text",
    ("variadic-tuple/union-int-str", "[1, '1', 'abc', 1.0, True]"): "ambiguous text",
    ("optional/union-int-str", "1.0"): "ambiguous text",
    ("optional/union-int-str", "True"): "ambiguous text",
    ("union/union-int-str", "1.0"): "ambiguous text",
    ("union/union-int-str", "True"): "ambiguous text",
    ("model/union-int-str", "{'item': 1.0}"): "ambiguous text",
    ("model/union-int-str", "{'item': True}"): "ambiguous text",
}

REFUSED = {
    ("int", "True"): "ambiguous text",
    ("float-non-finite", "'1e400'"): "infinity",
    ("time", "3600"): "ambiguous text",
    ("timedelta", "90"): "ambiguous text",
    ("timedelta", "1.5"): "ambiguous text",
    ("timedelta", "True"): "ambiguous text",
    ("ipv4-address", "1"): "ambiguous text",
    ("enum-int", "True"): "ambiguous text",
    ("literal-mixed", "5.0"): "ambiguous text",
    ("timedelta-gt-le", "60"): "ambiguous text",
    ("typed-dict", "{'x': 1, 'y': 2, 'z': 3}"): "core's keys",
    ("dataclass-stdlib", "{'x': 1, 'z': 2}"): "core's keys",
    ("union-float-int", "True"): "ambiguous text",
    ("skip-json-schema", "None"): "hidden null",
    ("list/int", "[5, '7', ' 5.0 ', '1_000', 3.0, True]"): "ambiguous text",
    ("set/int", "[5, '7', ' 5.0 ', '1_000', 3.0, True]"): "ambiguous text",
    ("tuple/int", "[5, True]"): "ambiguous text",
    ("variadic-tuple/int", "[5, '7', ' 5.0 ', '1_000', 3.0, True]"): "ambiguous text",
    ("optional/int", "True"): "ambiguous text",
    ("union/int", "True"): "ambiguous text",
    ("model/int", "{'item': True}"): "ambiguous text",
    ("int-strict-annotation", "5.0"): "strict field",
}

CANNOT_BE_TYPED = {
    ("any", "[1, {'a': None}]"): "config file only",
    ("object", "{'a': [1]}"): "config file only",
    ("model-optional", "None"): "config file only",
    ("optional/model-nested", "None"): "config file only",
    ("extra-allow", "{'x': 1, 'other': 'k'}"): "config file only",
    ("extra-ignore", "{'x': 1, 'other': 'k'}"): "config file only",
    ("extra-typed", "{'x': 1, 'n': '5'}"): "config file only",
    ("alias", "{'userName': 'x', 'user_name': 'y'}"): "core's keys",
    ("alias-choices", "{'user': 'y', 'userName': 'x'}"): "core's keys",
    ("alias-populate-by-name", "{'userName': 'x', 'user_name': 'y'}"): "core's keys",
    ("alias-path", "{'user': {'names': ['x', 'y']}}"): "alias path",
    ("validator-before", "[1, 2, 3]"): "validator's shape",
    ("validator-before", "[]"): "validator's shape",
    ("validator-plain", "[3]"): "config file only",
    ("field-validator-before", "{'value': [1, 2]}"): "validator's shape",
    ("model-validator-before", "'3,4'"): "validator's shape",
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


def test_every_sample_that_differs_is_a_stated_limit():
    _, differ = outcomes()

    assert {key for key, outcome in differ.items() if outcome == "another value"} == (
        ANOTHER.keys()
    )
    assert {key for key, outcome in differ.items() if outcome == "refused"} == (
        REFUSED.keys()
    )
    assert {key for key, outcome in differ.items() if outcome == "cannot be typed"} == (
        CANNOT_BE_TYPED.keys()
    )


def test_a_sample_that_names_a_file_is_validated_in_the_catalogues_folder():
    _, differ = outcomes()
    filesystem = [entry for entry in ALL if "filesystem" in entry.tags]

    assert len(filesystem) > 1
    assert not [key for key in differ if key[0] in {e.id for e in filesystem}]
