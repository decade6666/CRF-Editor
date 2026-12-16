"""C7-D scheduling: OS-local observation, durable due identity, DST/clock rules, retry and the owned loop."""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from src.services import system_backup_scheduler as scheduler
from src.services.system_backup_control import DueRecord, RunView

TZ8 = timezone(timedelta(hours=8))
TZ10 = timezone(timedelta(hours=10))


def _observation(hour: int, minute: int, *, day: int = 13, tz=TZ8) -> scheduler.LocalObservation:
    return scheduler.observe(datetime(2026, 12, day, hour, minute, tzinfo=tz))


def _run(
    status: str = "failed",
    *,
    completed: str = "2026-12-12T18:00:00Z",
    created: str = "2026-12-12T18:00:00Z",
) -> RunView:
    return RunView(
        run_id="a" * 32,
        origin="scheduled",
        status=status,
        actor_user_id=None,
        actor_username=None,
        auth_version=None,
        created_at=created,
        capture_started_at=None,
        capture_completed_at=None,
        completed_at=completed,
        set_id=None,
        error_code=None,
        error_detail=None,
    )


def _due(local_date: str = "2026-12-13", *, attempts: int = 1) -> DueRecord:
    return DueRecord(
        local_date=local_date,
        run_id="a" * 32,
        zone="CST",
        offset_minutes=480,
        time="02:00",
        attempts=attempts,
    )


def _utc(hour: int, minute: int, *, day: int = 12) -> datetime:
    return datetime(2026, 12, day, hour, minute, tzinfo=timezone.utc)


def _decide(
    observation,
    *,
    enabled: bool = True,
    time_str: str = "02:00",
    last_due=None,
    last_run=None,
    now_utc=None,
    in_grace: bool = False,
):
    return scheduler.decide(
        schedule_enabled=enabled,
        schedule_time=time_str,
        observation=observation,
        last_due=last_due,
        last_run=last_run,
        now_utc=now_utc or _utc(18, 0),
        in_grace=in_grace,
    )


# --- observation -----------------------------------------------------------


@pytest.mark.unit
def test_should_observe_local_date_time_zone_and_offset() -> None:
    observation = _observation(9, 5, tz=timezone(timedelta(hours=-5)))
    assert (observation.local_date, observation.hour, observation.minute) == ("2026-12-13", 9, 5)
    assert observation.offset_minutes == -300
    assert observation.zone


@pytest.mark.unit
@pytest.mark.integration
def test_should_observe_the_real_os_local_zone_in_a_subprocess() -> None:
    """Separate real OS-local fixture (TZ env) from the injected pure clocks above."""
    script = """
import json, sys
sys.path.insert(0, sys.argv[1])
from src.services import system_backup_scheduler as scheduler
print(json.dumps(vars(scheduler.observe(scheduler.real_local_now()))))
"""
    backend = str(Path(scheduler.__file__).resolve().parents[2])
    result = subprocess.run(
        [sys.executable, "-I", "-c", script, backend],
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
        env={"TZ": "Asia/Kolkata", "PATH": "/usr/bin:/bin"},
    )
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["offset_minutes"] == 330
    assert payload["zone"]
    assert len(payload["local_date"]) == 10


@pytest.mark.unit
@pytest.mark.parametrize("value", ["2:00", "24:00", "02:60", "", "aa:bb", "02:00:00"])
def test_should_reject_invalid_schedule_times(value: str) -> None:
    with pytest.raises(ValueError):
        scheduler.parse_schedule_time(value)


# --- decisions ------------------------------------------------------------


@pytest.mark.unit
def test_should_not_claim_when_schedule_disabled() -> None:
    assert _decide(_observation(9, 0), enabled=False).action == "disabled"


@pytest.mark.unit
def test_should_not_claim_before_the_configured_time() -> None:
    assert _decide(_observation(1, 59), last_due=None).action == "not_due"


@pytest.mark.unit
def test_should_not_backfill_a_fresh_install_before_the_first_due() -> None:
    assert _decide(_observation(1, 0), last_due=None).action == "not_due"


@pytest.mark.unit
def test_should_claim_the_current_local_date_once_reached() -> None:
    decision = _decide(_observation(2, 0), last_due=None)
    assert decision.action == "claim"
    assert decision.local_date == "2026-12-13"
    assert decision.provenance.time == "02:00"
    assert decision.provenance.offset_minutes == 480


@pytest.mark.unit
def test_should_wait_during_the_startup_grace() -> None:
    assert _decide(_observation(2, 1), last_due=None, in_grace=True).action == "grace"


@pytest.mark.unit
def test_should_catch_up_only_the_latest_missed_date() -> None:
    decision = _decide(_observation(1, 0), last_due=_due("2026-12-09"))
    assert decision.action == "claim"
    assert decision.local_date == "2026-12-12"


@pytest.mark.unit
def test_should_not_repeat_yesterdays_claimed_date() -> None:
    assert _decide(_observation(1, 0), last_due=_due("2026-12-12")).action == "not_due"


@pytest.mark.unit
def test_should_wait_after_todays_date_is_claimed() -> None:
    assert _decide(_observation(9, 0), last_due=_due("2026-12-13")).action == "wait"


@pytest.mark.unit
def test_should_hold_automatic_scheduling_when_the_clock_is_behind() -> None:
    decision = _decide(_observation(9, 0), last_due=_due("2026-12-15"))
    assert decision.action == "held"
    assert decision.warning and "2026-12-15" in decision.warning


@pytest.mark.unit
def test_should_claim_a_forward_jump_only_for_the_new_local_date() -> None:
    decision = _decide(_observation(3, 0, day=20), last_due=_due("2026-12-13"))
    assert decision.action == "claim"
    assert decision.local_date == "2026-12-20"


@pytest.mark.unit
def test_should_treat_a_gap_day_as_due_at_the_first_observed_post_gap_time() -> None:
    # 02:30 does not exist on a spring-forward day; the first observed 03:00 satisfies it.
    assert _decide(_observation(1, 50), time_str="02:30", last_due=None).action == "not_due"
    assert _decide(_observation(3, 0), time_str="02:30", last_due=None).action == "claim"


@pytest.mark.unit
def test_should_not_run_a_repeated_local_time_twice() -> None:
    # First occurrence claims; the repeated wall time observes the already-claimed date.
    assert _decide(_observation(2, 30), time_str="02:30", last_due=None).action == "claim"
    assert _decide(_observation(2, 30), time_str="02:30", last_due=_due("2026-12-13")).action == "wait"


@pytest.mark.unit
def test_should_keep_the_local_date_identity_across_a_timezone_change() -> None:
    assert _decide(_observation(9, 0, tz=TZ8), last_due=_due("2026-12-13")).action == "wait"
    assert _decide(_observation(9, 0, tz=TZ10), last_due=_due("2026-12-13")).action == "wait"


# --- retry ----------------------------------------------------------------


@pytest.mark.unit
def test_should_retry_after_thirty_minutes() -> None:
    due = _due("2026-12-13", attempts=1)
    run = _run("failed", completed="2026-12-12T18:00:00Z")
    assert _decide(_observation(9, 0), last_due=due, last_run=run, now_utc=_utc(18, 31)).action == "retry"
    assert _decide(_observation(9, 0), last_due=due, last_run=run, now_utc=_utc(18, 29)).action == "wait"


@pytest.mark.unit
def test_should_retry_after_one_hundred_twenty_minutes_on_the_second_attempt() -> None:
    due = _due("2026-12-13", attempts=2)
    run = _run("failed", completed="2026-12-12T16:00:00Z")
    assert _decide(_observation(9, 0), last_due=due, last_run=run, now_utc=_utc(18, 1)).action == "retry"
    assert _decide(_observation(9, 0), last_due=due, last_run=run, now_utc=_utc(17, 59)).action == "wait"


@pytest.mark.unit
def test_should_stop_after_three_attempts() -> None:
    due = _due("2026-12-13", attempts=3)
    run = _run("failed", completed="2026-12-12T00:00:00Z")
    assert _decide(_observation(9, 0), last_due=due, last_run=run, now_utc=_utc(20, 0)).action == "wait"


@pytest.mark.unit
def test_should_not_retry_a_completed_day() -> None:
    due = _due("2026-12-13", attempts=1)
    run = _run("complete", completed="2026-12-12T18:00:00Z")
    assert _decide(_observation(9, 0), last_due=due, last_run=run, now_utc=_utc(20, 0)).action == "wait"


@pytest.mark.unit
def test_should_not_retry_while_the_previous_attempt_is_still_running() -> None:
    due = _due("2026-12-13", attempts=1)
    run = _run("capturing", completed=None)
    assert _decide(_observation(9, 0), last_due=due, last_run=run, now_utc=_utc(20, 0)).action == "wait"


# --- next due -------------------------------------------------------------


@pytest.mark.unit
def test_should_report_truthful_next_due() -> None:
    before = scheduler.next_due(_observation(1, 0), "02:00", claimed_today=False)
    assert before["local_date"] == "2026-12-13" and before["time"] == "02:00"
    claimed = scheduler.next_due(_observation(9, 0), "02:00", claimed_today=True)
    assert claimed["local_date"] == "2026-12-14"
    after_unclaimed = scheduler.next_due(_observation(9, 0), "02:00", claimed_today=False)
    assert after_unclaimed["local_date"] == "2026-12-14"


# --- loop -----------------------------------------------------------------


@pytest.mark.unit
def test_should_call_the_tick_on_schedule_wake_early_and_stop_cleanly() -> None:
    class FakeState:
        def __init__(self):
            self.stop = threading.Event()
            self.calls = 0
            self.wake = asyncio.Event()
            self.tick = self._tick

        def _tick(self):
            self.calls += 1

    async def scenario() -> tuple[int, bool]:
        state = FakeState()
        task = asyncio.create_task(scheduler.scheduler_loop(state, interval=5.0))
        await asyncio.sleep(0.05)
        state.wake.set()
        await asyncio.sleep(0.05)
        state.stop.set()
        state.wake.set()
        await asyncio.wait_for(task, 5)
        return state.calls, task.done()

    calls, done = asyncio.run(scenario())
    assert calls >= 2 and done is True


@pytest.mark.unit
def test_should_drain_a_running_tick_before_propagating_cancellation() -> None:
    entered = threading.Event()
    settled = threading.Event()

    class SlowState:
        def __init__(self):
            self.stop = threading.Event()
            self.wake = asyncio.Event()

        def tick(self):
            entered.set()
            self.stop.wait(5)
            time.sleep(0.05)
            settled.set()

    async def scenario() -> None:
        state = SlowState()
        task = asyncio.create_task(scheduler.scheduler_loop(state, interval=60.0))
        await asyncio.to_thread(entered.wait, 5)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(scenario())
    assert settled.is_set() is True


# --- fresh round1: input validation, retries, tick wrapper and stop ---------


@pytest.mark.unit
def test_observe_rejects_naive_or_offsetless_instants() -> None:
    class _Offsetless(datetime):
        def utcoffset(self):
            return None

    with pytest.raises(ValueError):
        scheduler.observe(datetime(2026, 12, 13, 2, 0))
    with pytest.raises(ValueError):
        scheduler.observe(_Offsetless(2026, 12, 13, 2, 0, tzinfo=TZ8))


@pytest.mark.unit
def test_parse_instant_rejects_bad_dates_and_defaults_to_utc() -> None:
    assert scheduler._parse_instant(None) is None
    assert scheduler._parse_instant("") is None
    assert scheduler._parse_instant("not-a-date") is None
    parsed = scheduler._parse_instant("2026-12-13T02:00:00")
    assert parsed == datetime(2026, 12, 13, 2, 0, tzinfo=timezone.utc)
    assert scheduler._parse_instant("2026-12-13T02:00:00Z").tzinfo == timezone.utc


@pytest.mark.unit
def test_day_rejects_invalid_local_date() -> None:
    with pytest.raises(ValueError):
        scheduler._day("2026-13-99")
    with pytest.raises(ValueError):
        scheduler._day("not-a-date")


@pytest.mark.unit
def test_retry_due_requires_terminal_status_bounded_attempts_and_completion() -> None:
    completed = _utc(18, 0)
    assert scheduler._retry_due(completed, _run("complete"), 1) is False
    assert scheduler._retry_due(completed, _run("failed", completed=None), 1) is False
    assert scheduler._retry_due(completed, _run("failed"), 0) is False
    assert scheduler._retry_due(completed, _run("failed"), 3) is False
    later = completed + timedelta(minutes=31)
    assert scheduler._retry_due(later, _run("failed"), 1) is True


@pytest.mark.unit
def test_cancel_drain_logs_tick_failure_without_replacing_cancellation() -> None:
    import asyncio
    import threading

    entered = threading.Event()

    class _FailingState:
        def __init__(self):
            self.stop = threading.Event()
            self.wake = asyncio.Event()

        def tick(self):
            entered.set()
            self.stop.wait(5)
            raise RuntimeError("synthetic tick failure")

    async def scenario() -> None:
        state = _FailingState()
        task = asyncio.create_task(scheduler.scheduler_loop(state, interval=60.0))
        await asyncio.to_thread(entered.wait, 5)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(scenario())


@pytest.mark.unit
def test_scheduler_loop_retries_after_interval_timeout() -> None:
    import asyncio
    import threading

    calls = {"n": 0}

    class _State:
        def __init__(self):
            self.stop = threading.Event()
            self.wake = asyncio.Event()

        def tick(self):
            calls["n"] += 1
            if calls["n"] >= 2:
                self.stop.set()

    async def scenario() -> None:
        state = _State()
        original_wait_for = asyncio.wait_for

        async def fast_wait_for(awaitable, timeout):
            return await original_wait_for(awaitable, timeout=0.001)

        asyncio.wait_for = fast_wait_for
        try:
            await scheduler.scheduler_loop(state, interval=0.01)
        finally:
            asyncio.wait_for = original_wait_for

    asyncio.run(scenario())
    assert calls["n"] >= 2


@pytest.mark.unit
def test_make_tick_skips_when_stopped_and_swallows_one_failure() -> None:
    import threading

    stop = threading.Event()
    calls: list[str] = []

    def handler() -> None:
        calls.append("called")
        if len(calls) == 1:
            raise RuntimeError("synthetic tick failure")

    tick = scheduler.make_tick(handler, stop=stop)
    tick()
    tick()
    stop.set()
    tick()
    assert calls == ["called", "called"]


@pytest.mark.unit
def test_startup_grace_remaining_and_stopping_context() -> None:
    import threading

    assert scheduler.startup_grace_remaining(100.0, 100.0) == scheduler.STARTUP_GRACE_SECONDS
    assert scheduler.startup_grace_remaining(100.0, 100.0 + scheduler.STARTUP_GRACE_SECONDS + 5) == 0.0
    stop = threading.Event()
    with scheduler.stopping(stop):
        assert stop.is_set() is False
    assert stop.is_set() is True
