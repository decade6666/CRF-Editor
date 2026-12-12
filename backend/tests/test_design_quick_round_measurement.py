"""Opt-in C6 S2b measurements (E5): hermetic synthetic timings, never production acceptance.

Run only with CRF_C6_S2B_MEASURE=1 and pytest -s. Each scenario prints one
``C6_S2B_RESULT=`` JSON line; databases live under pytest's ``tmp_path``.
Assertions pin outcomes only; timings are recorded, not gated.
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import platform
import random
import threading
import time
from collections.abc import Callable, Coroutine, Iterator
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import event, select
from sqlalchemy.orm import Session

import src.background_jobs as bj
from src.config import QuickHistoryPolicy
from src.models.design_quick import DesignQuickStatus
from src.services import design_quick_capture_service as capture
from src.services import design_quick_round_service as rounds
from src.services.design_snapshot_service import MAX_SNAPSHOT_BYTES, capture_project_design
from tests.quick_capture_helpers import (
    PLENTY,
    PROJECT,
    QuickDb,
    execute,
    hold_writer,
    make_quick_db,
    release_writer,
    rename_form,
    seqs,
    status,
)

pytestmark = pytest.mark.skipif(
    os.environ.get("CRF_C6_S2B_MEASURE") != "1", reason="explicit C6 S2b measurement opt-in required"
)
PRODUCTION_BUSY_MS = 5000
NEAR_MAX_MARGIN = 64 * 1024
HEARTBEAT_SECONDS = 0.005
SCENARIO_TIMEOUT = 120


class _FakeApp:
    def __init__(self) -> None:
        self.state = type("S", (), {})()


@pytest.fixture
def measure_db(tmp_path: Path) -> Iterator[QuickDb]:
    """Production pragmas: 5 s busy timeout, WAL and synchronous=NORMAL."""
    db = make_quick_db(tmp_path / "s2b-measure.db", busy_ms=PRODUCTION_BUSY_MS)
    event.listen(db.engine, "connect", lambda connection, _record: connection.execute("PRAGMA synchronous=NORMAL"))
    try:
        yield db
    finally:
        db.engine.dispose()


def _report(scenario: str, **values: Any) -> None:
    context = {"python": platform.python_version(), "machine": platform.machine(), "busy_ms": PRODUCTION_BUSY_MS}
    print("C6_S2B_RESULT=" + json.dumps({"scenario": scenario, **context, **values}, sort_keys=True), flush=True)


def _run(scenario: Coroutine[Any, Any, Any]) -> Any:
    return asyncio.run(asyncio.wait_for(scenario, timeout=SCENARIO_TIMEOUT))


def _round(db: QuickDb, **options: Any) -> rounds.QuickRoundResult:
    options.setdefault("free_bytes", lambda _session: PLENTY)
    return rounds.run_quick_round(
        policy_loader=QuickHistoryPolicy, session_factory=lambda: Session(db.engine), **options
    )


def _round_status(db: QuickDb) -> str | None:
    statement = select(DesignQuickStatus.round_status).where(DesignQuickStatus.key == "round")
    with db.engine.connect() as connection:
        return connection.execute(statement).scalar_one_or_none()


def _make_near_max(db: QuickDb) -> int:
    """Deterministic incompressible text in one project field; returns the design's JSON bytes."""
    with Session(db.engine) as session:
        overhead = len(capture_project_design(session, PROJECT).payload_json.encode())
    length = MAX_SNAPSHOT_BYTES - overhead - NEAR_MAX_MARGIN
    text = base64.b64encode(random.Random(602).randbytes((length * 3 + 3) // 4)).decode()[:length]
    execute(db, "UPDATE project SET trial_name=:text WHERE id=:id", text=text, id=PROJECT)
    with Session(db.engine) as session:
        return len(capture_project_design(session, PROJECT).payload_json.encode())


async def _timed_with_heartbeat(work: Callable[[], Any]) -> tuple[Any, float, float]:
    """Run ``work`` in a worker thread; return its result, its time and the loop's largest wake-up gap."""
    gaps: list[float] = []
    finished = asyncio.Event()

    async def heartbeat() -> None:
        last = time.perf_counter()
        while not finished.is_set():
            await asyncio.sleep(HEARTBEAT_SECONDS)
            now = time.perf_counter()
            gaps.append(now - last)
            last = now

    beat = asyncio.create_task(heartbeat())
    started = time.perf_counter()
    result = await asyncio.to_thread(work)
    elapsed = time.perf_counter() - started
    finished.set()
    await beat
    return result, elapsed, max(gaps, default=0.0)


def _start_measured_jobs(monkeypatch: pytest.MonkeyPatch, db: QuickDb) -> None:
    """The real loop and lifecycle around a real round on ``db``; other jobs do nothing."""
    monkeypatch.delenv("CRF_DISABLE_BACKGROUND_JOBS", raising=False)
    monkeypatch.setattr(bj, "_run_cleanup_once_sync", lambda: {"purged_count": 0})
    monkeypatch.setattr(bj, "_run_docx_temp_sweep_once_sync", lambda: 0)
    monkeypatch.setattr(bj, "_run_quick_round_sync", lambda stop: _round(db, stop=stop))


async def _drain_after(signal: threading.Event) -> float:
    """Start the jobs, wait for ``signal`` from inside the round, then time a graceful shutdown."""
    app = _FakeApp()
    bj.start_background_jobs(app)
    assert await asyncio.to_thread(signal.wait, SCENARIO_TIMEOUT)
    started = time.perf_counter()
    await bj.stop_background_jobs(app)
    return time.perf_counter() - started


def test_should_measure_rounds_over_a_near_max_latest_row(measure_db: QuickDb) -> None:
    payload_bytes = _make_near_max(measure_db)

    first, capture_seconds, capture_gap = _run(_timed_with_heartbeat(lambda: _round(measure_db)))
    second, unchanged_seconds, unchanged_gap = _run(_timed_with_heartbeat(lambda: _round(measure_db)))

    assert (first.captured, second.captured, second.status) == (2, 0, "completed")
    assert status(measure_db, PROJECT)["capture_status"] == "unchanged"
    _report(
        "near_max_rounds",
        payload_json_bytes=payload_bytes,
        capture_round_seconds=round(capture_seconds, 3),
        capture_round_max_loop_gap_seconds=round(capture_gap, 3),
        unchanged_round_seconds=round(unchanged_seconds, 3),
        unchanged_round_max_loop_gap_seconds=round(unchanged_gap, 3),
        heartbeat_interval_seconds=HEARTBEAT_SECONDS,
    )


def test_should_measure_the_drain_when_stop_arrives_as_a_near_max_capture_starts(
    measure_db: QuickDb, monkeypatch: pytest.MonkeyPatch
) -> None:
    _make_near_max(measure_db)
    assert _round(measure_db).captured == 2
    rename_form(measure_db, "改名后的表单")
    before = seqs(measure_db)
    capture_started = threading.Event()
    real_capture = capture.capture_project_design

    def signalling(session: Session, project_id: int) -> Any:
        capture_started.set()
        return real_capture(session, project_id)

    monkeypatch.setattr(capture, "capture_project_design", signalling)
    _start_measured_jobs(monkeypatch, measure_db)

    drain_seconds = _run(_drain_after(capture_started))

    assert (seqs(measure_db), _round_status(measure_db)) == (before, "stopped")
    _report("drain_at_near_max_capture_start", drain_seconds=round(drain_seconds, 3))


def test_should_measure_the_drain_when_both_writers_wait_on_a_held_writer(
    measure_db: QuickDb, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _round(measure_db).captured == 2
    writer_started = threading.Event()
    real_begin = capture.begin_snapshot

    def signalling(session: Session, *, write: bool) -> None:
        if write:
            writer_started.set()
        real_begin(session, write=write)

    monkeypatch.setattr(capture, "begin_snapshot", signalling)
    _start_measured_jobs(monkeypatch, measure_db)
    holder = hold_writer(measure_db.path)
    try:
        drain_seconds = _run(_drain_after(writer_started))
    finally:
        release_writer(holder)

    assert _round_status(measure_db) == "completed"  # the stopped write also met the held writer
    _report("drain_behind_held_writer", drain_seconds=round(drain_seconds, 3))


def test_should_measure_a_round_with_one_project_behind_a_held_writer(
    measure_db: QuickDb, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _round(measure_db).captured == 2
    real_begin = capture.begin_snapshot
    contended: list[bool] = []

    def contend_first_writer(session: Session, *, write: bool) -> None:
        if not write or contended:
            real_begin(session, write=write)
            return
        contended.append(True)
        holder = hold_writer(measure_db.path)
        try:
            real_begin(session, write=write)
        finally:
            release_writer(holder)

    monkeypatch.setattr(capture, "begin_snapshot", contend_first_writer)
    started = time.perf_counter()
    result = _round(measure_db)
    elapsed = time.perf_counter() - started

    assert (result.status, result.busy, result.persisted) == ("completed", 1, True)
    _report("round_with_one_busy_project", round_seconds=round(elapsed, 3), units=result.units)


def test_should_measure_a_deadline_unit_on_a_near_max_capture(measure_db: QuickDb) -> None:
    _make_near_max(measure_db)

    started = time.perf_counter()
    result = _round(measure_db, deadline_seconds=0.5)
    elapsed = time.perf_counter() - started

    recorded = status(measure_db, PROJECT)
    assert (recorded["capture_status"], recorded["cleanup_reason"], seqs(measure_db)) == (
        "deadline_exceeded",
        "deadline_exceeded",
        [],
    )
    _report("deadline_unit", deadline_seconds=0.5, round_seconds=round(elapsed, 3), failed=result.failed)
