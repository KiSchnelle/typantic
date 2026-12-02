"""Every error the package raises survives pickling, with what it holds."""

import importlib
import pickle
import pkgutil

import pytest
from pydantic import BaseModel

import typantic
from typantic.command import AppError
from typantic.description import ModelError
from typantic.reading import ReadError
from typantic.validation import InputError, Problem


class Server(BaseModel):
    host: str = "localhost"
    port: int = 8080


SAMPLES = [
    AppError(["command 'serve': its function 'jobs:serve' cannot be loaded", "a b"]),
    ModelError(Server, ["port: required, but cannot be set: no JSON form"]),
    InputError(
        [
            Problem(("port",), "int_parsing", "Input should be a valid integer"),
            Problem((), "missing", "Field required"),
        ],
    ),
    ReadError("a whole number of more than 4300 digits is not read"),
]


def error_classes():
    """Each exception class a module of the package defines."""
    found = set()
    for module in pkgutil.iter_modules(typantic.__path__):
        loaded = importlib.import_module(f"{typantic.__name__}.{module.name}")
        found |= {
            value
            for value in vars(loaded).values()
            if isinstance(value, type)
            and issubclass(value, BaseException)
            and value.__module__ == loaded.__name__
        }
    return found


def test_every_error_class_of_the_package_has_a_sample():
    assert error_classes() == {type(error) for error in SAMPLES}


@pytest.mark.parametrize("error", SAMPLES, ids=lambda error: type(error).__name__)
def test_an_error_survives_pickling_with_what_it_holds(error):
    error.add_note("raised in a worker process")

    back = pickle.loads(pickle.dumps(error))  # noqa: S301 - pickled here

    assert type(back) is type(error)
    assert back.args == error.args
    assert str(back) == str(error)
    assert vars(back) == vars(error)


def test_a_model_error_holds_its_model():
    back = pickle.loads(pickle.dumps(SAMPLES[1]))  # noqa: S301 - pickled here

    assert back.model is Server
    assert back.problems == ("port: required, but cannot be set: no JSON form",)


def test_a_model_defined_inside_a_function_cannot_be_pickled():
    class Local(BaseModel):
        size: int = 1

    with pytest.raises((pickle.PicklingError, AttributeError)):
        pickle.dumps(ModelError(Local, ["size: a reason"]))
