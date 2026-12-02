"""The catalogue states what pydantic does; every statement is held to it here."""

import math
import re
from collections import Counter, OrderedDict, deque
from datetime import UTC, datetime, time, timedelta, timezone
from decimal import Decimal

import pytest
from catalogue import (
    ALL,
    ENTRIES,
    FIELD,
    FILESYSTEM_ROOT,
    REQUIRED,
    REQUIRED_FEATURES,
    SECTIONS,
    TAGS,
    TRAITS,
    UNSET,
    WRAPPERS,
    Box,
    CheckedMarker,
    Inner,
    Marker,
    Reading,
    by_id,
    compose,
    covers,
    declared,
    given_for,
    model_for,
    no_input_for,
    same,
    value_of,
)
from pydantic import BaseModel, ValidationError
from pydantic.errors import PydanticInvalidForJsonSchema

IDS = [entry.id for entry in ALL]
REPRESENTATIVES = [entry for entry in ENTRIES if "rep" in entry.tags]
WORD = r"[a-z0-9]+(?:-[a-z0-9]+)*"

every_entry = pytest.mark.parametrize("entry", ALL, ids=IDS)


def entries_tagged(tag):
    entries = [entry for entry in ALL if tag in entry.tags]
    return pytest.mark.parametrize("entry", entries, ids=[e.id for e in entries])


def ids_where(fails):
    return [entry.id for entry in ALL if fails(entry)]


@pytest.fixture(autouse=True)
def _in_the_filesystem_root(monkeypatch):
    monkeypatch.chdir(FILESYSTEM_ROOT)


def validate(entry, sample):
    return model_for(entry).model_validate(given_for(entry, sample), strict=False)


def is_accepted(entry, sample, **mode):
    try:
        model_for(entry).model_validate(given_for(entry, sample), **mode)
    except ValidationError:
        return False
    return True


def can_be_sent(value, *, non_finite):
    if type(value) is list:
        return all(can_be_sent(item, non_finite=non_finite) for item in value)
    if type(value) is dict:
        return all(
            type(key) is str and can_be_sent(item, non_finite=non_finite)
            for key, item in value.items()
        )
    if type(value) is float:
        return non_finite or math.isfinite(value)
    return type(value) in {type(None), bool, int, str}


def holds_non_finite(value):
    if isinstance(value, float):
        return not math.isfinite(value)
    if isinstance(value, dict):
        return holds_non_finite(list(value.values()))
    return isinstance(value, list) and any(map(holds_non_finite, value))


def is_hashable(value):
    try:
        hash(value)
    except TypeError:
        return False
    return True


def test_ids_are_unique():
    assert [name for name, count in Counter(IDS).items() if count > 1] == []


def test_ids_are_kebab_case_with_at_most_one_wrapper():
    well_formed = re.compile(rf"(?:{WORD}/)?{WORD}")
    assert ids_where(lambda entry: not well_formed.fullmatch(entry.id)) == []
    assert [entry.id for entry in ENTRIES if "/" in entry.id] == []


def test_entry_is_found_by_its_id():
    assert ids_where(lambda entry: by_id(entry.id) is not entry) == []
    with pytest.raises(KeyError):
        by_id("no-such-entry")


def test_entry_declares_a_field_or_a_whole_model():
    assert ids_where(lambda e: (e.annotation is UNSET) == (e.build is None)) == []
    whole = [entry for entry in ALL if entry.build is not None]
    assert [e.id for e in whole if e.default is not REQUIRED or e.config] == []


def test_tags_come_from_the_vocabulary():
    assert ids_where(lambda entry: not set(entry.tags) <= TAGS) == []
    assert ids_where(lambda entry: len(set(entry.tags)) != len(entry.tags)) == []
    assert ids_where(lambda entry: not SECTIONS.intersection(entry.tags)) == []
    assert {tag for entry in ALL for tag in entry.tags} == TAGS


@pytest.mark.parametrize("feature", REQUIRED_FEATURES)
def test_required_feature_is_covered(feature):
    proof = REQUIRED_FEATURES[feature]
    assert any(covers(entry, proof) for entry in ENTRIES)


def test_feature_without_an_entry_is_not_covered():
    without_bool = [entry for entry in ENTRIES if entry.id != "bool"]
    assert not any(covers(entry, declared(bool)) for entry in without_bool)
    assert not any(covers(entry, "rep") for entry in compose(ENTRIES))


@every_entry
def test_model_builds_once(entry):
    model = model_for(entry)
    assert issubclass(model, BaseModel)
    assert model_for(entry) is model
    if entry.build is None:
        assert list(model.model_fields) == [FIELD]


@every_entry
def test_valid_samples_validate_to_what_they_expect(entry):
    for sample in entry.valid:
        got = value_of(entry, validate(entry, sample))
        if sample.expect is not UNSET:
            assert same(got, sample.expect), f"{sample.given!r} became {got!r}"


@every_entry
def test_invalid_samples_are_rejected(entry):
    accepted = [
        bad.given for bad in entry.invalid if is_accepted(entry, bad, strict=False)
    ]
    assert accepted == []


@every_entry
def test_no_input_yields_the_default_or_fails(entry):
    model = model_for(entry)
    expected = no_input_for(entry)
    if expected is REQUIRED:
        with pytest.raises(ValidationError):
            model.model_validate({}, strict=False)
    else:
        got = value_of(entry, model.model_validate({}, strict=False))
        assert same(got, expected), f"no input became {got!r}"


@every_entry
def test_samples_hold_only_what_a_file_or_a_form_can_send(entry):
    non_finite = "non-finite" in entry.tags
    givens = [sample.given for sample in (*entry.valid, *entry.invalid)]
    unsendable = [
        given for given in givens if not can_be_sent(given, non_finite=non_finite)
    ]
    assert unsendable == []


def test_non_finite_tag_marks_the_entries_that_hold_a_non_finite_float():
    def is_mistagged(entry):
        givens = [sample.given for sample in (*entry.valid, *entry.invalid)]
        held = holds_non_finite([entry.default, *givens])
        return held != ("non-finite" in entry.tags)

    assert ids_where(is_mistagged) == []


def test_only_a_python_only_entry_lacks_a_valid_sample():
    assert ids_where(lambda e: bool(e.valid) == ("python-only" in e.tags)) == []


@entries_tagged("strict")
def test_strict_entry_takes_lax_input_only_through_the_lax_call(entry):
    lax_only = [
        sample.given for sample in entry.valid if not is_accepted(entry, sample)
    ]
    assert lax_only or "python-only" in entry.tags


@entries_tagged("copied-default")
def test_copied_default_is_shared_with_no_instance(entry):
    model = model_for(entry)
    first = getattr(model.model_validate({}, strict=False), FIELD)
    second = getattr(model.model_validate({}, strict=False), FIELD)
    assert first is not entry.default
    assert first is not second


@entries_tagged("frozen")
def test_frozen_entry_rejects_assignment(entry):
    instance = validate(entry, entry.valid[0])
    with pytest.raises(ValidationError, match="frozen"):
        setattr(instance, FIELD, 0)


@entries_tagged("custom-type")
def test_custom_type_has_a_json_schema_only_where_it_gives_one(entry):
    model = model_for(entry)
    if "json-schema-info" in entry.tags:
        assert model.model_json_schema()["properties"][FIELD]["type"] == "string"
    else:
        with pytest.raises(PydanticInvalidForJsonSchema):
            model.model_json_schema()


@pytest.mark.parametrize(
    "entry", REPRESENTATIVES, ids=[entry.id for entry in REPRESENTATIVES]
)
def test_representative_can_be_composed(entry):
    assert entry.build is None
    assert entry.default is REQUIRED
    assert entry.config == {}
    assert entry.invalid
    assert all(sample.expect is not UNSET for sample in entry.valid)
    assert all(sample.given is not None for sample in entry.valid)


def test_all_is_the_base_entries_then_the_composed_ones():
    assert [entry.id for entry in (*ENTRIES, *compose(ENTRIES))] == IDS


def test_each_representative_is_put_in_each_wrapper():
    wrappers = {tag.removeprefix("in-") for tag in WRAPPERS}
    expected = {
        f"{wrapper}/{entry.id}"
        for entry in REPRESENTATIVES
        for wrapper in wrappers
        if wrapper != "set" or all(is_hashable(sample.expect) for sample in entry.valid)
    }
    assert {entry.id for entry in compose(ENTRIES)} == expected
    assert "set/int" in IDS
    assert "set/list-of-int" not in IDS


def test_composed_entry_is_tagged_with_its_wrapper_and_its_base_traits():
    def is_mistagged(entry):
        wrapper, _, base_id = entry.id.partition("/")
        traits = TRAITS.intersection(by_id(base_id).tags)
        return set(entry.tags) != {"composed", f"in-{wrapper}", *traits}

    composed = [entry for entry in ALL if "composed" in entry.tags]
    assert [entry.id for entry in composed if is_mistagged(entry)] == []
    assert "secret" in by_id("list/secret-str").tags


@pytest.mark.parametrize(
    ("left", "right"),
    [
        (None, None),
        (math.nan, float("nan")),
        ([math.nan], [float("nan")]),
        (-0.0, -0.0),
        (Decimal("1.50"), Decimal("1.50")),
        ({"a": [1]}, {"a": [1]}),
        ({1, 2}, {2, 1}),
        (deque([1]), deque([1])),
        (Counter(a=2), Counter(a=2)),
        (
            datetime(2024, 1, 1, tzinfo=UTC),
            datetime(2024, 1, 1, tzinfo=timezone(timedelta(0))),
        ),
        (Inner(x=1), Inner(x=1)),
        (Marker(1), Marker(1)),
        (Reading(1), Reading(1, "m")),
    ],
)
def test_same_takes_equal_values_of_equal_types(left, right):
    assert same(left, right)


@pytest.mark.parametrize(
    ("left", "right"),
    [
        ("a", "b"),
        (1, 1.0),
        (1, True),
        (math.inf, math.nan),
        (0.0, -0.0),
        (Decimal("1.5"), Decimal("1.50")),
        ([1, 2], [1, 2.0]),
        ([1], [1, 2]),
        ((1,), [1]),
        ({"a": 1, "b": 2}, {"b": 2, "a": 1}),
        ({1: "a"}, {True: "a"}),
        ({"a": 1}, {"a": 1.0}),
        ({1, 2}, {1.0, 2}),
        ({1}, frozenset({1})),
        (deque([1]), deque([1.0])),
        (OrderedDict(a=1, b=2), OrderedDict(b=2, a=1)),
        (
            datetime(2024, 1, 1),  # noqa: DTZ001 - naive against aware
            datetime(2024, 1, 1, tzinfo=UTC),
        ),
        (
            datetime(2024, 1, 1, 1, tzinfo=timezone(timedelta(hours=1))),
            datetime(2024, 1, 1, tzinfo=UTC),
        ),
        (time(1), time(1, tzinfo=UTC)),
        (Inner(x=1), Inner(x=2)),
        (Inner(x=1), {"x": 1, "label": "d"}),
        (Box[int].model_construct(content=1), Box[int].model_construct(content=1.0)),
        (Marker(1), Marker(1.0)),
        (Marker(1), CheckedMarker(1)),
        (Reading(1), (1, "m")),
    ],
)
def test_same_tells_apart_what_equality_blurs(left, right):
    assert not same(left, right)
