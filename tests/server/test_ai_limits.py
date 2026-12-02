"""An AI program's two limits: launches in any 60 seconds, and jobs not yet ended."""

import json
import threading
import time

import pytest
from conftest import Clock, Fake, programs

from typantic.server import AiAdd, ai
from typantic.server import jobs as jobs_module
from typantic.server.jobs import Jobs, Launch, Restart
from typantic.server.locations import Refused
from typantic.server.states import Listed
from typantic.server.store import Store
from typantic.server.tools import Refusal, Tools

DEADLINE = 30.0
GIVEN = {"folder": "/data/holiday", "width": 1024}
STARTED = "started 1 2026-11-17T14:07:51Z node12 30211"
ENDED = "ended 1 2026-11-17T14:21:38Z 0"
TO_WAIT = "; stop one with stop_job or wait for one with get_job"


@pytest.fixture(autouse=True)
def zone(monkeypatch):
    """Messages show times in Berlin, an hour ahead of UTC in November."""
    monkeypatch.setenv("TZ", "Europe/Berlin")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


@pytest.fixture(scope="module")
def tools():
    """The tools installed beside the tests, described once for the module."""
    return Tools()


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    made = Store(tmp_path / "store")
    made.projects.mkdir(parents=True)
    made.jobs.mkdir()
    made.write_default()
    return made


@pytest.fixture
def fake(store):
    return Fake(store.jobs)


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def jobs(store, tools, fake, clock):
    return Jobs(store, tools, kinds={"local": fake}, clock=clock, every=None)


def fresh(jobs):
    """The jobs a server started anew on the same store reads."""
    return Jobs(jobs.store, jobs.tools, kinds=jobs.kinds, clock=jobs.clock, every=None)


def request(key, **fields):
    return Launch.model_validate(
        {
            "key": key,
            "project": "default",
            "location": "here",
            "app": "imgtool",
            "words": ["resize"],
            "version": "1.2",
            "given": GIVEN,
            **fields,
        }
    )


def launched(jobs, key, *, by="helper", **fields):
    summary, _, _ = jobs.launch(request(key, **fields), by=by)
    return summary["id"]


def refusal(call, *arguments, **keywords):
    with pytest.raises(Refusal) as refused:
        call(*arguments, **keywords)
    return refused.value.status, refused.value.message


def ended(jobs, job_id):
    (jobs.store.jobs / job_id / "job.status").write_text(
        f"{STARTED}\n{ENDED}\n", encoding="utf-8"
    )
    jobs.follow()


def busy(count, named):
    """The refusal of helper at its ``at_once``, with its count and what it names."""
    jobs = f"{count} jobs that have not ended"
    return 429, f"helper has {jobs}, its limit: {', '.join(named)}{TO_WAIT}"


def test_an_ai_program_launches_at_most_its_per_minute_in_any_60_seconds(
    jobs, store, clock
):
    programs(store, "helper", per_minute=3)
    for key in ("k1", "k2", "k3"):
        launched(jobs, key)
        clock.advance(10)
    clock.advance(7)

    refused = refusal(jobs.launch, request("k4"), by="helper")
    clock.advance(22)
    still = refusal(jobs.launch, request("k4"), by="helper")
    clock.advance(1)
    fourth = launched(jobs, "k4")

    assert refused == (
        429,
        "helper has launched 3 jobs in the last minute, its limit; try again in 23 s",
    )
    assert still == (
        429,
        "helper has launched 3 jobs in the last minute, its limit; try again in 1 s",
    )
    assert fourth in {summary["id"] for summary in jobs.summaries()}
    assert jobs._pending == {}
    assert jobs._launching == {}


def test_the_wait_is_rounded_up_to_a_whole_second(jobs, store, clock):
    programs(store, "helper", per_minute=1)
    launched(jobs, "k1")
    minute = "helper has launched 1 job in the last minute, its limit; try again in"

    clock.advance(10.5)
    early = refusal(jobs.launch, request("k2"), by="helper")
    clock.advance(49)
    late = refusal(jobs.launch, request("k2"), by="helper")

    assert early == (429, f"{minute} 50 s")
    assert late == (429, f"{minute} 1 s")


def test_an_ai_program_has_at_most_its_at_once_jobs_that_have_not_ended(
    jobs, store, clock
):
    programs(store, "helper", at_once=2)
    service = launched(jobs, "k1", words=["wait"], given={"seconds": 600})
    clock.advance(1)
    resize = launched(jobs, "k2")
    person = launched(jobs, "k-person", by=None)

    refused = refusal(jobs.launch, request("k3"), by="helper")
    ended(jobs, resize)
    third = launched(jobs, "k3")

    assert refused == busy(2, [f"{service} (runs until stopped)", resize])
    assert third not in {service, resize, person}


@pytest.mark.parametrize("count", [5, 6, 7])
def test_the_sentence_of_at_once_names_five_jobs_then_an_ellipsis(
    jobs, store, clock, count
):
    programs(store, "helper", at_once=count)
    ids = []
    for number in range(count):
        ids.append(launched(jobs, f"k{number}"))
        clock.advance(1)

    named = ids if count == 5 else [*ids[:5], "…"]
    assert refusal(jobs.launch, request("k8"), by="helper") == busy(count, named)


def test_only_a_service_is_said_to_run_until_stopped(jobs, store, clock, tmp_path):
    default = store.projects / "default.json"
    saved = json.loads(default.read_text(encoding="utf-8"))
    default.write_text(json.dumps({**saved, "ai_destructive": True}), "utf-8")
    folder = tmp_path / "old"
    folder.mkdir()
    programs(store, "helper", at_once=2)
    service = launched(jobs, "k1", words=["wait"], given={"seconds": 600})
    clock.advance(1)
    cleared = launched(
        jobs,
        "k2",
        app="formtool",
        words=["clear", "out"],
        version="0.1",
        given={"folder": str(folder)},
    )

    marks = {summary["id"]: summary["marks"] for summary in jobs.summaries()}
    assert marks == {service: ["service"], cleared: ["destructive"]}
    assert refusal(jobs.launch, request("k3"), by="helper") == busy(
        2, [f"{service} (runs until stopped)", cleared]
    )


def test_each_limit_of_one_says_one_job(jobs, store, clock):
    programs(store, "helper", per_minute=1, at_once=100)
    programs(store, "other", per_minute=100, at_once=1)
    first = launched(jobs, "k1")
    second = launched(jobs, "k1", by="other")

    minute = refusal(jobs.launch, request("k2"), by="helper")
    at_once = refusal(jobs.launch, request("k2"), by="other")

    assert minute == (
        429,
        "helper has launched 1 job in the last minute, its limit; try again in 60 s",
    )
    assert at_once == (
        429,
        f"other has 1 job that has not ended, its limit: {second}{TO_WAIT}",
    )
    assert first != second


def test_the_limits_are_counted_from_the_records_across_a_server_restart(
    jobs, store, clock, fake
):
    programs(store, "helper", per_minute=2, at_once=2)
    first = launched(jobs, "k1")
    clock.advance(5)
    second = launched(jobs, "k2")
    clock.advance(10)

    again = fresh(jobs)
    refused = refusal(again.launch, request("k3"), by="helper")
    fake.present[second] = Listed(30211, "node12", None)
    ended(again, first)
    minute = refusal(again.launch, request("k3"), by="helper")
    clock.advance(45)
    third = launched(again, "k3")

    assert refused == (
        429,
        "helper has launched 2 jobs in the last minute, its limit; try again in 45 s",
    )
    assert minute == refused
    assert third not in {first, second}
    clock.advance(60)
    assert refusal(fresh(again).launch, request("k4"), by="helper") == busy(
        2, sorted([second, third])
    )


def test_a_limit_set_below_its_jobs_names_the_limit_and_how_many_to_stop(
    jobs, store, clock
):
    programs(store, "helper", at_once=6)
    held = []
    for number in range(6):
        held.append(launched(jobs, f"k{number}"))
        clock.advance(1)
    ai.limit(store, "helper", per_minute=100, at_once=4)

    refused = refusal(jobs.launch, request("k6"), by="helper")
    ended(jobs, held[0])
    one_ended = refusal(jobs.launch, request("k6"), by="helper")
    ended(jobs, held[1])
    at_the_limit = refusal(jobs.launch, request("k6"), by="helper")
    ended(jobs, held[2])
    taken = launched(jobs, "k6")

    assert refused == (
        429,
        (
            "helper has 6 jobs that have not ended, over its limit of 4: "
            f"{', '.join(held[:5])}, …; stop 3 with stop_job or wait for them with "
            "get_job"
        ),
    )
    assert one_ended == (
        429,
        (
            "helper has 5 jobs that have not ended, over its limit of 4: "
            f"{', '.join(held[1:])}; stop 2 with stop_job or wait for them with get_job"
        ),
    )
    assert at_the_limit == busy(4, held[2:])
    assert taken in {summary["id"] for summary in jobs.summaries()}


def test_a_minute_set_below_its_launches_waits_until_they_are_below_it(
    jobs, store, clock
):
    programs(store, "helper", per_minute=3)
    for key in ("k1", "k2", "k3"):
        launched(jobs, key)
        clock.advance(10)
    ai.limit(store, "helper", per_minute=2, at_once=100)

    refused = refusal(jobs.launch, request("k4"), by="helper")
    clock.advance(30)
    at_the_limit = refusal(jobs.launch, request("k4"), by="helper")
    clock.advance(10)
    taken = launched(jobs, "k4")

    assert refused == (
        429,
        (
            "helper has launched 3 jobs in the last minute, over its limit of 2; try "
            "again in 40 s"
        ),
    )
    assert at_the_limit == (
        429,
        "helper has launched 2 jobs in the last minute, its limit; try again in 10 s",
    )
    assert taken in {summary["id"] for summary in jobs.summaries()}


def test_a_launch_sent_again_with_its_key_at_the_limit_is_answered(jobs, store, fake):
    programs(store, "helper", per_minute=1, at_once=1)
    summary, _, _ = jobs.launch(request("k1"), by="helper")

    repeat = jobs.launch(request("k1"), by="helper")

    assert repeat == (summary, True, [])
    assert refusal(jobs.launch, request("k2"), by="helper")[0] == 429
    assert len(fake.started) == 1


def test_a_launch_refused_counts_for_nothing(jobs, store):
    programs(store, "helper", per_minute=1, at_once=1)
    refused = refusal(
        jobs.launch, request("k1", given={"folder": "/data", "width": 50}), by="helper"
    )

    job_id = launched(jobs, "k2")

    assert refused == (422, "the tool refuses these settings")
    assert [summary["id"] for summary in jobs.summaries()] == [job_id]


def test_a_job_the_location_refused_counts_to_the_minute_and_not_to_at_once(
    jobs, store, fake
):
    programs(store, "helper", per_minute=2, at_once=1)
    fake.outcome = Refused("sbatch: error: invalid partition")
    failed = launched(jobs, "k1")
    fake.outcome = jobs_module.Accepted(None)
    running = launched(jobs, "k2")

    refused = refusal(jobs.launch, request("k3"), by="helper")

    assert [s["state"] for s in jobs.summaries() if s["id"] == failed] == ["failed"]
    assert refused == (
        429,
        "helper has launched 2 jobs in the last minute, its limit; try again in 60 s",
    )
    assert running != failed


def test_a_job_the_person_ran_again_is_no_ai_program_s_job_that_has_not_ended(
    jobs, store
):
    programs(store, "helper", per_minute=2, at_once=1)
    job_id = launched(jobs, "k1")
    ended(jobs, job_id)
    jobs.restart(job_id, Restart(key="k-again", version="1.2", overwrite=True), by=None)

    again = launched(jobs, "k2")
    minute = refusal(jobs.launch, request("k3"), by="helper")

    assert again != job_id
    assert {s["id"]: s["by"] for s in jobs.summaries()} == {
        job_id: None,
        again: "helper",
    }
    assert minute == (
        429,
        "helper has launched 2 jobs in the last minute, its limit; try again in 60 s",
    )


def test_a_record_whose_launch_time_does_not_read_counts_to_at_once_alone(
    store, tools, fake, clock, job
):
    programs(store, "helper", per_minute=1, at_once=2)
    held = job(
        store.jobs,
        "20261117-140000-0001",
        by="helper",
        state=None,
        launched="not a time",
        project="default",
        location={"name": "here", "kind": "local"},
        scheduler_id=None,
    )
    jobs = Jobs(store, tools, kinds={"local": fake}, clock=clock, every=None)

    second = launched(jobs, "k2")

    assert refusal(jobs.launch, request("k3"), by="helper")[1].startswith(
        "helper has launched 1 job in the last minute"
    )
    clock.advance(60)
    assert refusal(jobs.launch, request("k3"), by="helper") == busy(
        2, [held.name, second]
    )


def test_a_launch_dated_after_now_counts_as_launched_now(
    store, tools, fake, clock, job
):
    programs(store, "helper", per_minute=1, at_once=100)
    job(
        store.jobs,
        "20261117-150509-0001",
        by="helper",
        launched="2026-11-17T15:05:09Z",
        project="default",
        location={"name": "here", "kind": "local"},
        scheduler_id=None,
    )
    jobs = Jobs(store, tools, kinds={"local": fake}, clock=clock, every=None)
    minute = "helper has launched 1 job in the last minute, its limit; try again in"

    first = refusal(jobs.launch, request("k1"), by="helper")
    clock.advance(600)
    later = refusal(jobs.launch, request("k1"), by="helper")
    clock.advance(3030)
    past_its_date = refusal(jobs.launch, request("k1"), by="helper")
    clock.advance(30)
    launched(jobs, "k1")

    assert first == later == (429, f"{minute} 60 s")
    assert past_its_date == (429, f"{minute} 30 s")


@pytest.fixture
def hold(monkeypatch):
    """Hold the tool's next check until the test lets it go.

    ``hold()`` returns the event set once that check is under way, and the one
    that lets it go.
    """
    entered = threading.Event()
    go = threading.Event()
    armed = []
    real = jobs_module.check

    def check(program, words, given):
        if armed:
            armed.clear()
            entered.set()
            go.wait(DEADLINE)
        return real(program, words, given)

    def held():
        armed.append(True)
        return entered, go

    monkeypatch.setattr(jobs_module, "check", check)
    return held


def in_thread(call, *arguments, **keywords):
    done = []
    thread = threading.Thread(
        target=lambda: done.append(call(*arguments, **keywords)), daemon=True
    )
    thread.start()
    return thread, done


def test_a_launch_under_way_counts_from_the_moment_its_key_is_claimed(
    jobs, store, clock, hold
):
    programs(store, "helper", per_minute=1, at_once=1)
    entered, go = hold()
    thread, done = in_thread(jobs.launch, request("k1"), by="helper")
    entered.wait(DEADLINE)
    clock.advance(20)

    minute = refusal(jobs.launch, request("k2"), by="helper")
    repeat, repeated = in_thread(jobs.launch, request("k1"), by="helper")
    go.set()
    thread.join(DEADLINE)
    repeat.join(DEADLINE)

    assert minute == (
        429,
        "helper has launched 1 job in the last minute, its limit; try again in 40 s",
    )
    assert done[0].existing is False
    assert repeated == [(done[0].job, True, [])]
    assert jobs._launching == {}


def test_the_wait_named_holds_once_the_slow_launch_has_made_its_job(
    jobs, store, clock, hold
):
    programs(store, "helper", per_minute=1, at_once=100)
    entered, go = hold()
    thread, done = in_thread(jobs.launch, request("k1"), by="helper")
    entered.wait(DEADLINE)
    clock.advance(20)

    minute = refusal(jobs.launch, request("k2"), by="helper")
    go.set()
    thread.join(DEADLINE)
    clock.advance(39)
    a_second_early = refusal(jobs.launch, request("k2"), by="helper")
    clock.advance(1)
    taken = launched(jobs, "k2")

    assert minute == (
        429,
        "helper has launched 1 job in the last minute, its limit; try again in 40 s",
    )
    assert done[0].job["launched"] == "2026-11-17T14:05:29Z"
    assert a_second_early == (
        429,
        "helper has launched 1 job in the last minute, its limit; try again in 1 s",
    )
    assert taken in {summary["id"] for summary in jobs.summaries()}


def test_the_wait_named_holds_after_seven_slow_launches_at_the_usual_limit(
    jobs, store, clock, monkeypatch
):
    usual = AiAdd.model_fields["per_minute"].default
    programs(store, "helper", per_minute=usual, at_once=100)
    entered = threading.Semaphore(0)
    go = threading.Event()
    real = jobs_module.check

    def check(program, words, given):
        entered.release()
        go.wait(DEADLINE)
        return real(program, words, given)

    monkeypatch.setattr(jobs_module, "check", check)
    threads = [
        in_thread(jobs.launch, request(f"k{n}"), by="helper") for n in range(usual)
    ]
    for _ in threads:
        entered.acquire(timeout=DEADLINE)
    clock.advance(3)

    seventh = refusal(jobs.launch, request("k7"), by="helper")
    go.set()
    for thread, _ in threads:
        thread.join(DEADLINE)
    clock.advance(57)
    taken = launched(jobs, "k7")

    assert usual == 6
    assert seventh == (
        429,
        "helper has launched 6 jobs in the last minute, its limit; try again in 57 s",
    )
    assert {done[0].job["launched"] for _, done in threads} == {"2026-11-17T14:05:12Z"}
    assert taken in {summary["id"] for summary in jobs.summaries()}


def test_a_job_read_at_a_start_counts_to_the_minute_from_its_record(
    jobs, store, clock, hold
):
    programs(store, "helper", per_minute=1, at_once=100)
    entered, go = hold()
    thread, _ = in_thread(jobs.launch, request("k1"), by="helper")
    entered.wait(DEADLINE)
    clock.advance(20)
    go.set()
    thread.join(DEADLINE)
    clock.advance(40)

    again = fresh(jobs)
    refused = refusal(again.launch, request("k2"), by="helper")
    clock.advance(20)
    taken = launched(again, "k2")

    assert refused == (
        429,
        "helper has launched 1 job in the last minute, its limit; try again in 20 s",
    )
    assert taken in {summary["id"] for summary in again.summaries()}


def test_a_launch_under_way_is_counted_and_not_named_among_the_jobs(
    jobs, store, clock, hold
):
    programs(store, "helper", per_minute=1, at_once=2)
    first = launched(jobs, "k0", words=["wait"], given={"seconds": 600})
    clock.advance(61)
    entered, go = hold()
    thread, done = in_thread(jobs.launch, request("k1"), by="helper")
    entered.wait(DEADLINE)
    clock.advance(61)

    refused = refusal(jobs.launch, request("k2"), by="helper")
    go.set()
    thread.join(DEADLINE)

    assert refused == busy(2, [f"{first} (runs until stopped)", "1 launch under way"])
    assert len(done) == 1


def test_two_launches_under_way_are_counted_together(jobs, store, monkeypatch):
    programs(store, "helper", per_minute=100, at_once=2)
    entered = threading.Semaphore(0)
    go = threading.Event()
    real = jobs_module.check

    def check(program, words, given):
        entered.release()
        go.wait(DEADLINE)
        return real(program, words, given)

    monkeypatch.setattr(jobs_module, "check", check)
    threads = [in_thread(jobs.launch, request(f"k{n}"), by="helper") for n in (1, 2)]
    for _ in threads:
        entered.acquire(timeout=DEADLINE)

    refused = refusal(jobs.launch, request("k3"), by="helper")
    go.set()
    for thread, _ in threads:
        thread.join(DEADLINE)

    assert refused == busy(2, ["2 launches under way"])


def test_twenty_launches_sent_together_pass_as_many_as_at_once(
    jobs, store, fake, monkeypatch
):
    programs(store, "helper", per_minute=6, at_once=4)
    real = jobs._limit

    def slow(by, program, now):
        # Each launch the check lets through waits before it is counted, so that
        # all twenty pass where the check and the count are not under one lock.
        real(by, program, now)
        time.sleep(0.05)

    monkeypatch.setattr(jobs, "_limit", slow)
    start = threading.Barrier(20)
    answers = []

    def send(number):
        start.wait(DEADLINE)
        try:
            answers.append(jobs.launch(request(f"k{number}"), by="helper"))
        except Refusal as refused:
            answers.append((refused.status, refused.message))

    threads = [threading.Thread(target=send, args=(n,)) for n in range(20)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(DEADLINE * 2)

    made = [answer for answer in answers if isinstance(answer, jobs_module.Answer)]
    refused = [
        answer for answer in answers if not isinstance(answer, jobs_module.Answer)
    ]
    assert len(made) == 4
    assert len(refused) == 16
    assert all(
        status == 429
        and message.startswith("helper has 4 jobs that have not ended, its limit: ")
        and message.endswith(TO_WAIT)
        for status, message in refused
    )
    assert len(fake.started) == 4
    assert len(list(store.jobs.iterdir())) == 4
    assert jobs._launching == {}
    assert jobs._pending == {}


def test_each_ai_program_has_limits_of_its_own_and_the_person_none(jobs, store):
    programs(store, "helper", per_minute=1, at_once=1)
    programs(store, "other", per_minute=1, at_once=1)
    launched(jobs, "k1")

    launched(jobs, "k1", by="other")
    for number in range(3):
        launched(jobs, f"p{number}", by=None)

    assert refusal(jobs.launch, request("k2"), by="other")[0] == 429
    assert refusal(jobs.launch, request("k2"), by="helper")[0] == 429
