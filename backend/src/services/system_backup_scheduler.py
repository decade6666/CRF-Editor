"""C7-D scheduler: pure OS-local observation/decision rules plus the owned async loop.

Only this module owns the daily due-day calendar semantics. It never starts worker
threads, never claims a run directly and never reads the live business DB: the host
passes durable control state in and performs the claimed transition separately.

Clock contract (parent design §7):

* the durable scheduled identity is the server OS-local calendar date (``YYYY-MM-DD``);
* the configured ``HH:MM``, observed abbreviation and offset are provenance only;
* a missed day is caught up at most once (latest missed date), older dates are skipped;
* a repeated local time or a time edit cannot make a successful day run twice;
* after a forward clock error is corrected the high-water date holds automatic
  scheduling (``held``) and the caller shows a clock warning; manual runs stay possible;
* at most 3 attempts per due date with 30 then 120 minute backoff, and a still-running
  attempt never spends another attempt.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

from src.services.system_backup_control import DueProvenance, DueRecord, RunView

logger = logging.getLogger("src.services.system_backup_scheduler")

TICK_SECONDS = 60.0
STARTUP_GRACE_SECONDS = 300.0
MAX_ATTEMPTS = 3
# Backoff after the Nth failed attempt (attempts=1 -> 30 min, attempts=2 -> 120 min).
BACKOFF_MINUTES = (30, 120)
_TERMINAL_FAILURES = frozenset({"failed", "interrupted", "cancelled"})
_ACTIONS = frozenset({"disabled", "not_due", "grace", "claim", "retry", "wait", "held"})


@dataclass(frozen=True)
class LocalObservation:
    """One observed OS-local instant; zone is an abbreviation, never a unique IANA claim."""

    local_date: str
    hour: int
    minute: int
    zone: str
    offset_minutes: int


@dataclass(frozen=True)
class Decision:
    """What the host should do this tick. Only ``claim``/``retry`` create work."""

    action: str
    local_date: str | None = None
    provenance: DueProvenance | None = None
    warning: str | None = None


def real_local_now() -> datetime:
    """The real OS-local aware datetime (tested separately from the injected clock)."""
    return datetime.now().astimezone()


def observe(instant: datetime) -> LocalObservation:
    """Normalize one aware instant into local date/time/abbreviation/offset."""
    if instant.tzinfo is None:
        raise ValueError("本地时间必须带时区")
    offset = instant.utcoffset()
    if offset is None:
        raise ValueError("本地时间缺少偏移")
    return LocalObservation(
        local_date=instant.strftime("%Y-%m-%d"),
        hour=instant.hour,
        minute=instant.minute,
        zone=instant.tzname() or "",
        offset_minutes=int(offset.total_seconds() // 60),
    )


def parse_schedule_time(value: str) -> tuple[int, int]:
    """Strict ``HH:MM`` parser; accepts only zero-padded 24-hour times."""
    if not isinstance(value, str) or len(value) != 5 or value[2] != ":":
        raise ValueError("备份计划时间必须为 HH:MM")
    hour_text, minute_text = value[:2], value[3:]
    if not (hour_text.isdigit() and minute_text.isdigit()):
        raise ValueError("备份计划时间必须为 HH:MM")
    hour, minute = int(hour_text), int(minute_text)
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError("备份计划时间超出范围")
    return hour, minute


def _parse_instant(value: str | None) -> datetime | None:
    if not value:
        return None
    text = value.replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=timezone.utc)


def _day(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError("备份计划日期不合法") from exc


def next_due(observation: LocalObservation, schedule_time: str, *, claimed_today: bool) -> dict[str, object]:
    """Truthful next due for display: today only if unclaimed and not yet reached."""
    hour, minute = parse_schedule_time(schedule_time)
    reached = (observation.hour, observation.minute) >= (hour, minute)
    due_day = _day(observation.local_date)
    if not claimed_today and reached:
        due_day = due_day + timedelta(days=1)
    elif claimed_today:
        due_day = due_day + timedelta(days=1)
    return {
        "local_date": due_day.isoformat(),
        "time": schedule_time,
        "zone": observation.zone,
        "offset_minutes": observation.offset_minutes,
    }


def _retry_due(now_utc: datetime, last_run: RunView, attempts: int) -> bool:
    if last_run.status not in _TERMINAL_FAILURES:
        return False
    if attempts < 1 or attempts > len(BACKOFF_MINUTES):
        return False
    completed = _parse_instant(last_run.completed_at)
    if completed is None:
        return False
    return now_utc >= completed + timedelta(minutes=BACKOFF_MINUTES[attempts - 1])


def decide(
    *,
    schedule_enabled: bool,
    schedule_time: str,
    observation: LocalObservation,
    last_due: DueRecord | None,
    last_run: RunView | None,
    now_utc: datetime,
    in_grace: bool,
) -> Decision:
    """Pure decision over injected durable state and one observed local instant."""
    if not schedule_enabled:
        return Decision(action="disabled")
    hour, minute = parse_schedule_time(schedule_time)
    if last_due is not None and _day(last_due.local_date) > _day(observation.local_date):
        return Decision(
            action="held",
            local_date=last_due.local_date,
            warning=f"检测到服务端时钟回拨：已记录的最近计划日期 {last_due.local_date} 晚于当前本地日期，"
            "自动计划已暂停；请校正时钟或手动执行备份。",
        )
    if in_grace:
        return Decision(action="grace")

    today = _day(observation.local_date)
    yesterday = today - timedelta(days=1)
    reached_today = (observation.hour, observation.minute) >= (hour, minute)
    provenance = DueProvenance(
        zone=observation.zone,
        offset_minutes=observation.offset_minutes,
        time=schedule_time,
    )

    if last_due is None:
        if not reached_today:
            return Decision(action="not_due")
        return Decision(action="claim", local_date=today.isoformat(), provenance=provenance)

    claimed_day = _day(last_due.local_date)
    latest = today if reached_today else yesterday
    if latest > claimed_day:
        return Decision(action="claim", local_date=latest.isoformat(), provenance=provenance)
    if latest < claimed_day or not reached_today:
        # Yesterday (or earlier) is already claimed and today's instant is not here yet.
        return Decision(action="not_due")
    # Today's date is claimed; only a bounded retry of that same due identity can create work.
    if (
        last_run is not None
        and last_run.origin == "scheduled"
        and last_due.attempts < MAX_ATTEMPTS
        and _retry_due(now_utc, last_run, last_due.attempts)
    ):
        return Decision(action="retry", local_date=last_due.local_date, provenance=provenance)
    return Decision(action="wait", local_date=last_due.local_date)


async def _run_tick_draining(state) -> None:
    """Run one tick in an executor; a cancellation drains the running tick first."""
    from src.services.await_drain import await_with_drain

    loop = asyncio.get_running_loop()
    worker = loop.run_in_executor(None, state.tick)
    try:
        await asyncio.shield(worker)
    except asyncio.CancelledError:
        state.stop.set()
        state.wake.set()
        try:
            await await_with_drain(worker)
        except Exception:  # noqa: BLE001 - the cancel remains the tick result
            logger.warning("备份计划轮次在取消排水期间失败", exc_info=True)
        raise


async def scheduler_loop(state, *, interval: float = TICK_SECONDS) -> None:
    """Owned scheduler loop: tick now, then wake early, on an interval or on stop.

    ``state`` supplies ``stop`` (threading.Event), ``wake`` (asyncio.Event) and a
    synchronous ``tick`` callable. The host creates this as ONE owned asyncio task and
    drains it on shutdown; no extra thread or detached work is started here.
    """
    while not state.stop.is_set():
        await _run_tick_draining(state)
        if state.stop.is_set():
            break
        try:
            await asyncio.wait_for(state.wake.wait(), timeout=interval)
        except (asyncio.TimeoutError, TimeoutError):
            pass
        except asyncio.CancelledError:
            state.stop.set()
            raise
        finally:
            state.wake.clear()


def make_tick(handler: Callable[[], object], *, stop: threading.Event) -> Callable[[], None]:
    """Wrap a tick handler so a raised failure never kills the loop."""

    def tick() -> None:
        if stop.is_set():
            return
        try:
            handler()
        except Exception:  # noqa: BLE001 - one failed tick is logged, not fatal
            logger.exception("系统备份计划轮次失败，本轮跳过")

    return tick


def startup_grace_remaining(started: float, now: float) -> float:
    return max(0.0, STARTUP_GRACE_SECONDS - (now - started))


@contextlib.contextmanager
def stopping(stop: threading.Event):
    """Test/helper context that always sets stop on exit."""
    try:
        yield
    finally:
        stop.set()
