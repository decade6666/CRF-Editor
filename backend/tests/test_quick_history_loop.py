"""The 300 s quick-history loop: schedule, isolation, drain, lifecycle and truthful availability flags."""

from __future__ import annotations

import asyncio
import functools
import logging
import threading
import time
from collections.abc import Awaitable, Callable, Coroutine
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

import src.background_jobs as bj
from src.config import QuickHistoryPolicy
from src.schemas.design_quick_history import QuickHistoryPolicyResponse
from src.services import design_quick_round_service as rounds
from src.services.auth_service import create_access_token
from test_design_baselines import ArchiveApi, api
from test_design_quick_history_api import STATUS, _get, history_api
from tests.quick_capture_helpers import PLENTY

PREVIEW = "/api/admin/projects/11/quick-history/cleanup-preview"
SCENARIO_TIMEOUT = 10


class _FakeApp:
    def __init__(self) -> None:
        self.state = type("S", (), {})()


class FakeClock:
    """Shared monotonic clock; sleeping and running rounds advance it."""

    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def monotonic(self) -> float:
        return self.now

    async def sleep(self, delay: float) -> None:
        self.sleeps.append(delay)
        self.now += delay


class ScriptedRounds:
    """Each round records its start, advances the clock and may raise or set stop."""

    def __init__(self, clock: FakeClock, durations: list[float], *, errors: frozenset[int] = frozenset()) -> None:
        self.clock = clock
        self.durations = durations
        self.errors = errors
        self.starts: list[float] = []

    def __call__(self, stop: threading.Event) -> None:
        index = len(self.starts)
        self.starts.append(self.clock.now)
        self.clock.now += self.durations[index]
        if index + 1 == len(self.durations):
            stop.set()
        if index in self.errors:
            raise RuntimeError("synthetic round failure")


class BlockingRound:
    """Stand-in for the real runner: counts calls and can wait for the stop signal."""

    def __init__(self) -> None:
        self.entered = threading.Event()
        self.block = False
        self.stop_states: list[bool] = []
        self.saw_stop: list[bool] = []
        self.calls = 0
        self._counted = threading.Condition()

    def __call__(self, stop: threading.Event) -> None:
        self.stop_states.append(stop.is_set())
        self.entered.set()
        with self._counted:
            self.calls += 1
            self._counted.notify_all()
        if self.block:
            self.saw_stop.append(stop.wait(timeout=5))

    def wait_for_calls(self, count: int, timeout: float = 5.0) -> bool:
        with self._counted:
            return self._counted.wait_for(lambda: self.calls >= count, timeout)


class _Task:
    def __init__(self, done: bool) -> None:
        self._done = done

    def done(self) -> bool:
        return self._done


def _run(scenario: Coroutine[Any, Any, Any]) -> Any:
    return asyncio.run(asyncio.wait_for(scenario, timeout=SCENARIO_TIMEOUT))


def _loop(stop: threading.Event, run_round: Callable[[threading.Event], Any], clock: FakeClock) -> Awaitable[None]:
    return bj._quick_history_loop(stop, run_round, monotonic=clock.monotonic, sleep=clock.sleep)


@pytest.fixture
def quick_runner(monkeypatch: pytest.MonkeyPatch) -> BlockingRound:
    """Enable jobs with every runner patched: no real DB, uploads or rounds."""
    monkeypatch.delenv("CRF_DISABLE_BACKGROUND_JOBS", raising=False)
    monkeypatch.setattr(bj, "_run_cleanup_once_sync", lambda: {"purged_count": 0})
    monkeypatch.setattr(bj, "_run_docx_temp_sweep_once_sync", lambda: 0)
    runner = BlockingRound()
    monkeypatch.setattr(bj, "_run_quick_round_sync", runner)
    # C7-D also starts the owned full-backup host; inject a non-starting stub so no real
    # backup engine or scheduler runs against the session test DB.
    monkeypatch.setattr(bj, "backup_host_factory", _InertBackupHost)
    return runner


class _InertBackupHost:
    """A backup host stub: no engine, no control store, never available."""

    def __init__(self) -> None:
        self.stop = threading.Event()
        self.wake = asyncio.Event()

    def bind_loop(self) -> None:
        return None

    def start(self, *_args, **_kwargs) -> None:
        return None

    def available(self) -> bool:
        return False

    def busy(self) -> bool:
        return False

    def tick(self) -> None:
        return None

    def stop_host(self) -> None:
        self.stop.set()

    async def shutdown(self) -> None:
        return None


def test_should_run_a_startup_round_then_rounds_on_the_300_second_grid() -> None:
    clock = FakeClock()
    rounds_run = ScriptedRounds(clock, [10, 20, 30])

    _run(_loop(threading.Event(), rounds_run, clock))

    assert rounds_run.starts == [0, 300, 600]
    assert clock.sleeps == [290, 280]


def test_should_skip_missed_slots_after_an_overrun() -> None:
    clock = FakeClock()
    rounds_run = ScriptedRounds(clock, [650, 5])

    _run(_loop(threading.Event(), rounds_run, clock))

    assert rounds_run.starts == [0, 900]
    assert clock.sleeps == [250]


def test_should_keep_the_loop_alive_after_a_round_raises(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.ERROR, logger="src.background_jobs")
    clock = FakeClock()
    rounds_run = ScriptedRounds(clock, [1, 1], errors=frozenset({0}))

    _run(_loop(threading.Event(), rounds_run, clock))

    assert rounds_run.starts == [0, 300]
    assert any(record.exc_info for record in caplog.records)


def test_should_not_start_a_round_once_stop_is_set() -> None:
    clock = FakeClock()
    stop = threading.Event()
    stop.set()
    rounds_run = ScriptedRounds(clock, [1])

    _run(_loop(stop, rounds_run, clock))

    assert (rounds_run.starts, clock.sleeps) == ([], [])


def test_should_drain_an_in_flight_round_before_cancellation_completes() -> None:
    entered, release = threading.Event(), threading.Event()
    order: list[str] = []

    def slow_round(_stop: threading.Event) -> None:
        entered.set()
        release.wait(timeout=5)
        order.append("round finished")

    async def scenario() -> bool:
        task = asyncio.create_task(bj._quick_history_loop(threading.Event(), slow_round))
        await asyncio.to_thread(entered.wait, 5)
        task.cancel()
        await asyncio.sleep(0.05)
        pending = not task.done()
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        order.append("task done")
        return pending

    assert _run(scenario()) is True
    assert order == ["round finished", "task done"]


def test_should_cancel_promptly_while_waiting_for_the_next_slot() -> None:
    calls: list[float] = []

    async def scenario() -> float:
        task = asyncio.create_task(bj._quick_history_loop(threading.Event(), lambda _stop: calls.append(1)))
        while not calls:
            await asyncio.sleep(0.01)
        started = time.monotonic()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        return time.monotonic() - started

    assert _run(scenario()) < 1
    assert calls == [1]


def _cancel_in_flight(round_body: Callable[[threading.Event], None], entered: threading.Event) -> float:
    """Cancel only the loop task, a cancel that bypasses ``stop_background_jobs``.

    A real forced exit cancels every task at once; see the teardown test below.
    """

    async def scenario() -> float:
        task = asyncio.create_task(bj._quick_history_loop(threading.Event(), round_body))
        await asyncio.to_thread(entered.wait, 5)
        started = time.monotonic()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        return time.monotonic() - started

    return _run(scenario())


def test_should_signal_stop_when_cancelled_without_a_graceful_shutdown() -> None:
    entered = threading.Event()
    saw_stop: list[bool] = []

    def round_until_stop(stop: threading.Event) -> None:
        entered.set()
        saw_stop.append(stop.wait(timeout=5))

    elapsed = _cancel_in_flight(round_until_stop, entered)

    assert (saw_stop, elapsed < 2) == ([True], True)


def test_should_keep_the_cancellation_when_the_round_fails_while_draining(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.WARNING, logger="src.background_jobs")
    entered = threading.Event()

    def failing_round(stop: threading.Event) -> None:
        entered.set()
        stop.wait(timeout=5)
        raise RuntimeError("synthetic drain failure")

    _cancel_in_flight(failing_round, entered)

    assert any(record.exc_info and "synthetic drain failure" in str(record.exc_info[1]) for record in caplog.records)


def test_should_drain_the_round_before_shutdown_cleanup_when_teardown_cancels_every_task(
    quick_runner: BlockingRound, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Forced exit: serve returns without lifespan shutdown, then asyncio.run cancels every remaining task."""
    entered = threading.Event()
    order: list[str] = []
    lifespans: list[asyncio.Task[None]] = []

    def round_with_work_after_stop(stop: threading.Event) -> None:
        entered.set()
        stop.wait(timeout=5)
        time.sleep(0.2)  # the in-flight phase still finishes after it observes stop
        order.append("round finished")

    monkeypatch.setattr(bj, "_run_quick_round_sync", round_with_work_after_stop)

    async def lifespan(app: _FakeApp) -> None:
        bj.start_background_jobs(app)
        try:
            await asyncio.Event().wait()
        finally:
            await bj.stop_background_jobs(app)
            order.append("shutdown cleanup")

    async def serve_then_force_exit() -> None:
        lifespans.append(asyncio.create_task(lifespan(_FakeApp())))
        await asyncio.to_thread(entered.wait, 5)

    asyncio.run(serve_then_force_exit())

    assert order == ["round finished", "shutdown cleanup"]


def test_should_set_stop_before_cancelling_any_task(quick_runner: BlockingRound) -> None:
    async def scenario() -> list[bool]:
        app = _FakeApp()
        bj.start_background_jobs(app)
        first, seen = app.state.recycle_bin_cleanup_task, []

        class CancelProbe:
            def cancel(self) -> bool:
                seen.append(app.state.quick_history_stop.is_set())
                return first.cancel()

            def __await__(self) -> Any:
                return first.__await__()

        app.state.recycle_bin_cleanup_task = CancelProbe()
        await bj.stop_background_jobs(app)
        return seen

    assert _run(scenario()) == [True]


def test_should_end_an_in_flight_round_promptly_on_a_graceful_stop(quick_runner: BlockingRound) -> None:
    quick_runner.block = True

    async def scenario() -> tuple[_FakeApp, bool, float]:
        app = _FakeApp()
        bj.start_background_jobs(app)
        await asyncio.to_thread(quick_runner.entered.wait, 5)
        running = bj.quick_history_available(app)
        started = time.monotonic()
        await bj.stop_background_jobs(app)
        return app, running, time.monotonic() - started

    app, running, elapsed = _run(scenario())

    assert (running, quick_runner.saw_stop) == (True, [True])
    assert elapsed < 2
    assert bj.quick_history_available(app) is False
    assert (app.state.quick_history_task, app.state.quick_history_stop) == (None, None)


def test_should_run_a_fresh_startup_round_after_a_restart(quick_runner: BlockingRound) -> None:
    async def scenario() -> list[tuple[Any, threading.Event, bool]]:
        app = _FakeApp()
        seen = []
        for expected_calls in (1, 2):
            bj.start_background_jobs(app)
            assert await asyncio.to_thread(quick_runner.wait_for_calls, expected_calls)
            state = app.state
            seen.append((state.quick_history_task, state.quick_history_stop, bj.quick_history_available(app)))
            await bj.stop_background_jobs(app)
        return seen

    (first_task, first_stop, first_live), (second_task, second_stop, second_live) = _run(scenario())

    assert quick_runner.stop_states == [False, False]
    assert (first_live, second_live) == (True, True)
    assert second_task is not first_task and second_stop is not first_stop


def test_should_not_start_quick_rounds_when_background_jobs_are_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CRF_DISABLE_BACKGROUND_JOBS", "1")
    app = _FakeApp()

    bj.start_background_jobs(app)

    assert getattr(app.state, "quick_history_task", None) is None
    assert bj.quick_history_available(app) is False


def test_should_hand_the_loop_stop_event_to_the_real_round(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[dict[str, Any]] = []
    monkeypatch.setattr(rounds, "run_quick_round", lambda **kwargs: seen.append(kwargs) or "round result")
    stop = threading.Event()

    assert bj._run_quick_round_sync(stop) == "round result"
    assert seen == [{"stop": stop}]


def test_should_advertise_the_interval_the_loop_uses() -> None:
    assert bj.QUICK_HISTORY_INTERVAL_SECONDS == QuickHistoryPolicyResponse.model_fields["interval_seconds"].default


@pytest.mark.parametrize("task,expected", [(None, False), (_Task(done=True), False), (_Task(done=False), True)])
def test_should_report_automatic_flags_from_the_live_task(
    history_api: ArchiveApi, monkeypatch: pytest.MonkeyPatch, task: _Task | None, expected: bool
) -> None:
    monkeypatch.setattr(history_api.client.app.state, "quick_history_task", task, raising=False)

    status = _get(history_api, STATUS)
    preview = _get(history_api, PREVIEW)

    assert (status.status_code, preview.status_code) == (200, 200)
    assert status.json()["automatic_capture_available"] is expected
    assert preview.json()["automatic_cleanup_available"] is expected


@pytest.fixture
def fast_rounds(quick_runner: BlockingRound, monkeypatch: pytest.MonkeyPatch) -> BlockingRound:
    """The real loop on a short test-only interval, so the next due round arrives within the test."""
    monkeypatch.setattr(bj, "_quick_history_loop", functools.partial(bj._quick_history_loop, interval=0.2))
    return quick_runner


def test_should_keep_automatic_rounds_running_after_browser_sessions_end(
    fast_rounds: BlockingRound, history_api: ArchiveApi
) -> None:
    assert fast_rounds.wait_for_calls(1)
    revoked = {"Authorization": "Bearer " + create_access_token(1, "synthetic-archive-admin", 1)}

    signed_in = _get(history_api, STATUS)
    anonymous = history_api.client.get(STATUS)
    stale = history_api.client.get(STATUS, headers=revoked)
    after_logout = fast_rounds.calls

    assert (signed_in.status_code, anonymous.status_code, stale.status_code) == (200, 401, 401)
    assert signed_in.json()["automatic_capture_available"] is True
    assert fast_rounds.wait_for_calls(after_logout + 1)
    assert bj.quick_history_available(history_api.client.app) is True
    assert not any(fast_rounds.stop_states)


def test_should_show_round_outcomes_and_the_live_flag_in_admin_status(
    history_api: ArchiveApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    def real_round(**options: Any) -> rounds.QuickRoundResult:
        options.setdefault("free_bytes", lambda _session: PLENTY)
        factory = lambda: Session(history_api.engine)  # noqa: E731 - per-call session factory
        return rounds.run_quick_round(policy_loader=QuickHistoryPolicy, session_factory=factory, **options)

    def project_outcome() -> tuple[bool, str, str]:
        body = _get(history_api, STATUS).json()
        return body["automatic_capture_available"], body["round"]["status"], body["items"][0]["capture_status"]

    monkeypatch.setattr(history_api.client.app.state, "quick_history_task", _Task(done=False), raising=False)
    outcomes = [real_round().status]
    observed = [project_outcome()]
    outcomes.append(real_round().status)
    observed.append(project_outcome())
    with Session(history_api.engine) as session:
        session.execute(text("UPDATE form SET name='改名表单' WHERE id=21"))
        session.commit()
    outcomes.append(real_round(free_bytes=lambda _session: 0).status)
    observed.append(project_outcome())
    monkeypatch.setattr(history_api.client.app.state, "quick_history_task", None)
    observed.append(project_outcome())

    assert outcomes == ["completed", "completed", "completed"]
    assert observed == [
        (True, "completed", "captured"),
        (True, "completed", "unchanged"),
        (True, "completed", "failed_storage"),
        (False, "completed", "failed_storage"),
    ]
