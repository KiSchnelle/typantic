"""Ordinary settings models are described and built by pydantic as they state."""

import pytest
from ordinary import CALLS, MODELS, SAMPLES


def test_describing_the_corpus_calls_none_of_its_functions():
    CALLS.clear()
    for model in MODELS:
        model.model_json_schema()

    assert CALLS == []


@pytest.mark.parametrize("model", MODELS, ids=lambda model: model.__name__)
def test_every_model_builds_from_what_a_user_gives(model):
    given, holds = SAMPLES[model]

    built = model.model_validate(given, strict=False)

    assert {name: getattr(built, name) for name in holds} == holds
