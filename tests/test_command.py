"""A command runs from what was given: built once, then its function."""

import functools
import inspect
import sys
import threading
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Literal

import pytest
from harness import check, check_given, run
from pydantic import BaseModel, Field, RootModel, SecretStr

from typantic.app import App
from typantic.command import AppError, Outcome, _kind_problem
from typantic.description import ModelError
from typantic.markers import AppliesWhen
from typantic.rules import Notice
from typantic.validation import Problem

if TYPE_CHECKING:
    # Read only by the tests that run where Python defers annotations.
    from decimal import Decimal  # noqa: TC004

called: list[object] = []

deferred = pytest.mark.skipif(
    sys.version_info < (3, 14),
    reason="Python evaluates annotations when they are read from 3.14",
)


class Resize(BaseModel):
    """Resize every image in a folder."""

    source: str
    width: int = Field(800, ge=1)
    format: Literal["png", "jpeg"] = "png"
    quality: Annotated[int, AppliesWhen(format="jpeg")] = 90
    token: SecretStr = SecretStr("")


class Resized(BaseModel):
    count: int
    folder: Path
    token: SecretStr = SecretStr("kept")


class Broken(BaseModel):
    level: Annotated[int, AppliesWhen(format="parquet")] = 5


class Sizes(RootModel[list[int]]):
    pass


class Clashing(BaseModel):
    width: int = Field(0, alias="height")
    height: int = 0


def resize(settings):
    called.append(("resize", settings))
    return Resized(count=3, folder=Path(settings.source))


def nothing_found(settings):
    called.append(("nothing_found", settings))


def failing(settings):
    msg = "the disk is full"
    raise OSError(msg)


@pytest.fixture(autouse=True)
def _no_calls():
    called.clear()


def app_with(function=resize, **keywords):
    app = App("imgtool")
    app.add(Resize, function, name="resize", **keywords)
    return app


# A run.
def test_a_run_builds_the_settings_and_calls_the_function():
    outcome = run(app_with(), "resize", {"source": "photos", "width": "640"})

    settings = Resize(source="photos", width=640)
    assert outcome == Outcome(settings, (), (), Resized(count=3, folder="photos"))
    assert outcome.ok
    assert called == [("resize", settings)]


def test_the_result_is_given_as_json_typed_data():
    outcome = run(app_with(), "resize", {"source": "photos"})

    assert outcome.result.model_dump(mode="json") == {
        "count": 3,
        "folder": "photos",
        "token": "**********",
    }


def test_a_function_that_returns_nothing_has_no_result():
    outcome = run(app_with(nothing_found), "resize", {"source": "photos"})

    assert outcome.result is None
    assert outcome.ok


def test_a_value_that_does_not_count_is_dropped_with_a_notice():
    outcome = run(app_with(), "resize", {"source": "photos", "quality": 50})

    assert outcome.notices == (Notice(("quality",), ("format",), ("jpeg",), "png"),)
    assert called == [("resize", Resize(source="photos"))]


def test_what_cannot_build_the_settings_comes_back_as_problems():
    outcome = run(app_with(), "resize", {"width": 0, "token": 5})

    assert outcome == Outcome(
        None,
        (),
        (
            Problem(("source",), "missing", "Field required"),
            Problem(
                ("width",),
                "greater_than_equal",
                "Input should be greater than or equal to 1",
            ),
            Problem(("token",), "string_type", "the value is not accepted"),
        ),
    )
    assert not outcome.ok
    assert called == []


def test_an_outcome_holds_the_settings_or_the_problems_and_a_result_after_a_run():
    app = app_with()

    ran = run(app, "resize", {"source": "photos", "quality": 50})
    built = check_given(app, "resize", {"source": "photos", "quality": 50})
    refused = check_given(app, "resize", {"quality": 50})

    assert (ran.settings, ran.problems) == (Resize(source="photos"), ())
    assert ran.result == Resized(count=3, folder="photos")
    assert (built.settings, built.problems, built.result) == (ran.settings, (), None)
    assert built.notices == ran.notices != ()
    assert (refused.settings, refused.notices, refused.result) == (None, (), None)
    assert refused.problems


def test_a_root_model_is_given_its_root_value():
    app = App("imgtool")
    app.add(Sizes, nothing_found, name="sizes")

    assert run(app, "sizes", ["1", 2]).settings == Sizes([1, 2])


# Building without running.
def test_building_what_was_given_runs_nothing():
    app = app_with("no_such_module_anywhere:run")

    outcome = check_given(app, "resize", {"source": "photos", "quality": 1})

    assert outcome == Outcome(
        Resize(source="photos"),
        (Notice(("quality",), ("format",), ("jpeg",), "png"),),
        (),
    )
    assert called == []


# What a function takes.
class Resizer:
    def __init__(self):
        self.seen = []

    def resize(self, settings):
        self.seen.append(settings)

    def collect(self, *parts, **named):
        self.seen.append((len(parts), named))

    def keyword(self, settings, *, verbose=False):
        self.seen.append(verbose)

    def report(self, settings, context):
        self.seen.append(context)


@pytest.mark.parametrize(
    ("method", "seen"),
    [
        ("resize", [Resize(source="photos")]),
        ("collect", [(1, {})]),
        ("keyword", [False]),
    ],
)
def test_a_function_is_called_with_the_settings_alone(method, seen):
    resizer = Resizer()

    run(app_with(getattr(resizer, method)), "resize", {"source": "photos"})

    assert resizer.seen == seen


def cleaning(settings, dry_run=False):  # noqa: FBT002 - a default kept as it is
    called.append(("cleaning", dry_run))


def test_a_parameter_with_a_default_keeps_its_default():
    assert run(app_with(cleaning), "resize", {"source": "photos"}).ok
    assert called == [("cleaning", False)]


def reporting(settings, context):
    called.append("reporting")


def leveled(settings, *, level):
    called.append("leveled")


def labelled(prefix, settings, context):
    called.append("labelled")


def nothing_taken():
    called.append("nothing_taken")


def by_keyword(*, settings):
    called.append("by_keyword")


def defaulted_then_keyword(level=1, *, settings):
    called.append("defaulted_then_keyword")


async def fetching(settings):
    called.append("fetching")


async def streaming(settings):
    called.append("streaming")
    yield 1


def walking(settings):
    called.append("walking")
    yield 1


ASYNC = "is async; a function is called and returns a pydantic model or None"


ALONE = "a function takes the settings alone"


NO_SLOT = "cannot take the settings as its one positional argument"


class AsyncCallable:
    async def __call__(self, settings):
        called.append("async_callable")


class AsyncGenCallable:
    async def __call__(self, settings):
        called.append("async_gen_callable")
        yield 1


class GenCallable:
    def __call__(self, settings):
        called.append("gen_callable")
        yield 1


class SyncCallable:
    def __call__(self, settings):
        called.append(("sync_callable", settings))


class DelegatingCallable:
    __call__ = AsyncCallable()


class MarkedCallable:
    def __call__(self, settings):
        return None


@pytest.mark.parametrize(
    ("function", "problem"),
    [
        (reporting, f"requires 2 arguments (settings, context); {ALONE}"),
        (Resizer().report, f"requires 2 arguments (settings, context); {ALONE}"),
        (leveled, f"requires 2 arguments (settings, level); {ALONE}"),
        (
            functools.partial(labelled, "x"),
            f"requires 2 arguments (settings, context); {ALONE}",
        ),
        (nothing_taken, f"{NO_SLOT}; {ALONE}"),
        (by_keyword, f"{NO_SLOT}; {ALONE}"),
        (defaulted_then_keyword, f"{NO_SLOT}; {ALONE}"),
        (fetching, ASYNC),
        (streaming, ASYNC),
        (walking, "is a generator; a function returns a pydantic model or None"),
        (functools.partial(fetching), ASYNC),
        (functools.partial(streaming), ASYNC),
        (
            functools.partial(walking),
            "is a generator; a function returns a pydantic model or None",
        ),
        (AsyncCallable(), ASYNC),
        (AsyncGenCallable(), ASYNC),
        (GenCallable(), "is a generator; a function returns a pydantic model or None"),
        (functools.partial(AsyncCallable()), ASYNC),
        (functools.partial(AsyncGenCallable()), ASYNC),
        (
            functools.partial(GenCallable()),
            "is a generator; a function returns a pydantic model or None",
        ),
        (DelegatingCallable(), ASYNC),
        (inspect.markcoroutinefunction(MarkedCallable()), ASYNC),
    ],
)
def test_a_function_that_cannot_run_its_command_is_refused_before_it_builds(
    function, problem
):
    app = app_with(function)

    with pytest.raises(AppError) as checked:
        check(app)
    with pytest.raises(AppError) as ran:
        run(app, "resize", {})

    assert checked.value.problems == (f"command 'resize': its function {problem}",)
    assert ran.value.problems == checked.value.problems
    assert called == []


def test_a_plain_callable_instance_and_its_partial_run():
    for function in (SyncCallable(), functools.partial(SyncCallable())):
        called.clear()
        app = app_with(function)
        check(app)
        assert run(app, "resize", {"source": "photos"}).ok
        assert called == [("sync_callable", Resize(source="photos"))]


def test_a_self_referential_callable_stops_kind_inspection():
    class Cyclic:
        pass

    cyclic = Cyclic()
    Cyclic.__call__ = cyclic  # type: ignore[attr-defined]

    assert _kind_problem(cyclic) is None


def test_a_function_whose_signature_cannot_be_read_gets_the_settings_alone():
    with pytest.raises(AppError, match="its function returned list"):
        run(app_with(dir), "resize", {"source": "photos"})


@deferred
def test_a_function_whose_annotations_name_an_import_for_type_checkers_runs():
    def report(settings: Decimal, *, level: Decimal | None = None) -> None:
        called.append(("report", settings))

    app = app_with(report)
    check(app)

    assert run(app, "resize", {"source": "photos"}).ok
    assert called == [("report", Resize(source="photos"))]


@deferred
def test_check_meets_what_reading_a_signature_raises():
    def report(settings: 1 / 0) -> None: ...

    with pytest.raises(ZeroDivisionError):
        check(app_with(report))


# The result and errors.
@pytest.mark.parametrize(
    ("returned", "kind"),
    [({"count": 3}, "dict"), (Resized, "ModelMetaclass"), ("done", "str")],
)
def test_a_result_that_is_no_model_is_refused(returned, kind):
    app = app_with(lambda settings: returned)

    with pytest.raises(AppError) as refused:
        run(app, "resize", {"source": "photos"})

    assert refused.value.problems == (
        (
            f"command 'resize': its function returned {kind}; a function "
            "returns a pydantic model or None"
        ),
    )


def test_an_exception_of_the_function_passes_through():
    with pytest.raises(OSError, match="the disk is full"):
        run(app_with(failing), "resize", {"source": "photos"})


def test_a_function_named_as_text_is_imported_to_run():
    app = app_with("builtins:repr")

    with pytest.raises(AppError, match="its function returned str"):
        run(app, "resize", {"source": "photos"})


def test_a_function_that_cannot_be_loaded_is_refused_when_run():
    app = app_with("no_such_module_anywhere:run")

    with pytest.raises(AppError, match="cannot be loaded: ModuleNotFoundError"):
        run(app, "resize", {"source": "photos"})


@pytest.mark.parametrize(
    ("model", "given", "problem"),
    [
        (Broken, {}, "its rule names 'format'"),
        (Clashing, {"height": 5}, "each is read under the key 'height'"),
    ],
)
def test_a_model_no_interface_can_serve_is_refused_before_anything_runs(
    model, given, problem
):
    app = App("imgtool")
    app.add(model, nothing_found, name="broken")

    with pytest.raises(ModelError, match=problem):
        run(app, "broken", given)
    with pytest.raises(ModelError, match=problem):
        check_given(app, "broken", given)
    assert called == []


def test_words_that_select_no_command_are_refused_before_anything_runs():
    entered = []
    app = App("imgtool", around=lambda: entered.append(1))
    app.add(Resize, resize)

    with pytest.raises(AppError, match="no command is named 'rezise'"):
        run(app, "rezise", {"source": "photos"})
    with pytest.raises(AppError, match="no command is named 'resize all'"):
        check_given(app, ["resize", "all"], {"source": "photos"})
    assert entered == []


def test_words_that_select_no_command_are_told_apart_from_a_lookup_of_the_function():
    folders = {"photos": "in/photos"}
    app = App("imgtool")
    app.add(Resize, lambda settings: folders[settings.format], name="resize")

    with pytest.raises(KeyError):
        run(app, "resize", {"source": "photos"})
    with pytest.raises(AppError) as refused:
        run(app, "rezise", {"source": "photos"})
    assert not isinstance(refused.value, LookupError)


# Around a run.
def test_around_is_entered_around_every_run_and_nothing_else():
    events = []

    @contextmanager
    def logging_set_up():
        events.append("enter")
        try:
            yield
        finally:
            events.append("exit")

    app = App("imgtool", around=logging_set_up)
    app.add(Resize, lambda settings: events.append("run"), name="resize")
    app.add(Resize, failing, name="fail")

    run(app, "resize", {"source": "photos"})
    run(app, "resize", {})
    check_given(app, "resize", {"source": "photos"})
    check(app)
    with pytest.raises(OSError, match="the disk is full"):
        run(app, "fail", {"source": "photos"})

    assert events == ["enter", "run", "exit", "enter", "exit", "enter", "exit"]


def test_a_run_is_done_failed_and_handled_or_raised():
    logged = []

    @contextmanager
    def logging_set_up():
        try:
            yield
        except OSError as error:
            logged.append(str(error))

    app = App("imgtool", around=logging_set_up)
    app.add(Resize, failing, name="fail")
    app.add(Resize, lambda settings: None, name="resize")
    app.add(Resize, lambda settings: 1 / 0, name="divide")

    done = run(app, "resize", {"source": "photos"})
    handled = run(app, "fail", {"source": "photos", "width": 640})
    with pytest.raises(ZeroDivisionError):
        run(app, "divide", {"source": "photos"})

    assert done == Outcome(Resize(source="photos"), (), ())
    assert not done.handled
    assert handled == Outcome(Resize(source="photos", width=640), (), (), handled=True)
    assert logged == ["the disk is full"]


def test_an_error_handled_before_the_settings_are_built_has_no_settings():
    @contextmanager
    def logging_set_up():
        with suppress(AppError):
            yield

    app = App("imgtool", around=logging_set_up)
    app.add(Resize, "no_such_module_anywhere:run", name="gone")

    assert run(app, "gone", {"source": "photos"}) == Outcome(None, (), (), handled=True)


@pytest.mark.parametrize(
    ("around", "kind"),
    [(threading.Lock(), "lock"), (Path("logs"), "PosixPath"), (5, "int")],
    ids=["lock", "path", "number"],
)
def test_an_around_that_is_not_callable_is_refused_when_the_app_is_made(around, kind):
    with pytest.raises(AppError) as refused:
        App("imgtool", around=around)

    assert refused.value.problems == (
        (
            "the app's around= takes a callable that makes a context manager, such "
            f"as a @contextmanager function, not {kind}"
        ),
    )
