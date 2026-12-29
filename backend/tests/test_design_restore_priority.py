"""C6 H4 restore priority: bounded manual slot wait, slot-before-lease order and background yield."""

from __future__ import annotations

import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from main import app
from src import database
from src.config import AppConfig, QuickHistoryPolicy
from src.database import get_plain_session
from src.routers import design_baselines as routes
from src.services import design_baseline_state_service as baseline_state
from src.services import design_quick_capture_service as capture
from src.services import design_quick_round_service as rounds
from src.services import design_restore_apply_service as apply
from src.services import design_restore_preview_service as preview
from src.services import design_restore_receipt_service as receipts
from src.services.auth_service import create_access_token
from src.services.design_quick_capture_service import QuickUnitResult
from src.services.design_quick_codec import EncodedQuickDesign
from src.services.design_snapshot_service import SnapshotError
from tests.quick_capture_helpers import NOW, PLENTY, QuickDb, open_quick_engine, quick_db as quick_db, run_unit
from tests.quick_history_helpers import configure_budgets
from tests.restore_apply_helpers import (
    ADMIN,
    OTHER,
    PROJECT,
    REQUEST,
    drifted_review,
    restore_db as restore_db,
    run_apply,
    scope,
    seed,
    snapshot,
    state,
)

pytestmark = pytest.mark.integration
WAIT = 2.0


@pytest.fixture
def priority_db(tmp_path: Path, raw_client: Any, monkeypatch: pytest.MonkeyPatch) -> Iterator[QuickDb]:
    path = tmp_path / "restore-priority.db"
    engine = open_quick_engine(path)
    with engine.connect() as connection:
        assert connection.exec_driver_sql("PRAGMA journal_mode=WAL").scalar_one() == "wal"
    monkeypatch.setattr(database, "get_engine", lambda: engine)
    database.init_db()
    seed(engine)
    configure_budgets(engine)
    monkeypatch.setattr(apply, "database_free_bytes", lambda _session: PLENTY)
    try:
        yield QuickDb(engine, path)
    finally:
        engine.dispose()


def _scope(session: Session, project_id: int = PROJECT) -> Any:
    return scope(session, ADMIN, project_id)


def _bearer() -> dict[str, str]:
    return {"Authorization": "Bearer " + create_access_token(ADMIN[0], ADMIN[1], 0)}


def _wait_for_waiters(count: int) -> None:
    with baseline_state._HEAVY_CONDITION:
        assert baseline_state._HEAVY_CONDITION.wait_for(lambda: baseline_state._HEAVY_WAITERS == count, timeout=5)


@contextmanager
def _paused_unit(
    monkeypatch: pytest.MonkeyPatch, db: QuickDb, project_id: int
) -> Iterator[tuple[threading.Event, dict[str, Any], threading.Thread]]:
    """Run a real background unit and pause it while it holds the slot and lease."""
    entered, release = threading.Event(), threading.Event()
    real_encode = capture.encode_quick_design

    def blocking(design: Any) -> EncodedQuickDesign:
        entered.set()
        assert release.wait(5)
        return real_encode(design)

    monkeypatch.setattr(capture, "encode_quick_design", blocking)
    results: dict[str, Any] = {}

    def run() -> None:
        results["unit"] = run_unit(db, project_id=project_id)

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    assert entered.wait(5)
    try:
        yield release, results, thread
    finally:
        release.set()
        thread.join(5)


@pytest.mark.parametrize("action", ["preview", "apply"])
@pytest.mark.parametrize("unit_project", [PROJECT, OTHER], ids=["same-project", "other-project"])
def test_should_wait_for_a_running_unit_and_succeed_on_the_first_call(
    priority_db: QuickDb, monkeypatch: pytest.MonkeyPatch, action: str, unit_project: int
) -> None:
    db = priority_db
    target, pinned = drifted_review(db.engine)
    monkeypatch.setattr(baseline_state, "MANUAL_SLOT_WAIT_SECONDS", WAIT, raising=False)
    with _paused_unit(monkeypatch, db, unit_project) as (release, unit_results, unit_thread):
        outcome: dict[str, Any] = {}

        def call() -> None:
            with Session(db.engine) as session:
                try:
                    if action == "preview":
                        outcome["value"] = preview.preview_restore(_scope(session), target)
                    else:
                        outcome["value"] = run_apply(db.engine, target, pinned, session=session)
                except BaseException as exc:  # noqa: BLE001 - recorded for the assertion
                    outcome["error"] = exc

        waiter = threading.Thread(target=call, daemon=True)
        waiter.start()
        _wait_for_waiters(1)
        release.set()
        waiter.join(5)
        unit_thread.join(5)
        assert not waiter.is_alive() and not unit_thread.is_alive()
    assert "error" not in outcome, repr(outcome.get("error"))
    assert unit_results["unit"].capture_status == "captured"
    if action == "preview":
        assert outcome["value"]["review"]["id"]
    else:
        assert outcome["value"]["request_id"] == REQUEST


@pytest.mark.parametrize("action", ["preview", "apply"])
def test_should_timeout_with_baseline_busy_and_leave_no_waiter_behind(
    priority_db: QuickDb, monkeypatch: pytest.MonkeyPatch, action: str
) -> None:
    db = priority_db
    target, pinned = drifted_review(db.engine)
    before = state(db.engine)
    monkeypatch.setattr(baseline_state, "MANUAL_SLOT_WAIT_SECONDS", 0.05, raising=False)
    with baseline_state.c6_heavy_slot():
        with Session(db.engine) as session:
            with pytest.raises(SnapshotError) as caught:
                if action == "preview":
                    preview.preview_restore(_scope(session), target)
                else:
                    run_apply(db.engine, target, pinned, session=session)
        with baseline_state._HEAVY_CONDITION:
            assert baseline_state._HEAVY_WAITERS == 0
    assert (caught.value.status_code, caught.value.code) == (409, "BASELINE_BUSY")
    assert state(db.engine) == before
    with baseline_state.c6_heavy_slot():
        with baseline_state.project_history_removal(PROJECT):
            pass


def test_should_refuse_a_fifth_waiter_at_once() -> None:
    errors: dict[int, BaseException] = {}
    threads: list[threading.Thread] = []

    def wait(index: int) -> None:
        try:
            with baseline_state.c6_heavy_slot(wait_seconds=5.0):
                pass
        except BaseException as exc:  # noqa: BLE001 - recorded for the assertion
            errors[index] = exc

    try:
        with baseline_state.c6_heavy_slot():
            threads = [threading.Thread(target=wait, args=(index,), daemon=True) for index in range(4)]
            for thread in threads:
                thread.start()
            _wait_for_waiters(4)
            started = time.monotonic()
            with pytest.raises(SnapshotError) as caught:
                with baseline_state.c6_heavy_slot(wait_seconds=5.0):
                    pass
            elapsed = time.monotonic() - started
            with baseline_state._HEAVY_CONDITION:
                assert baseline_state._HEAVY_WAITERS == 4
    finally:
        for thread in threads:
            thread.join(5)
    assert errors == {}
    assert (caught.value.status_code, caught.value.code) == (409, "BASELINE_BUSY")
    assert elapsed < 1.0


def test_should_serve_several_waiters_in_turn() -> None:
    order: list[int] = []
    lock = threading.Lock()
    errors: dict[int, BaseException] = {}

    def wait(index: int) -> None:
        try:
            with baseline_state.c6_heavy_slot(wait_seconds=5.0):
                with lock:
                    order.append(index)
        except BaseException as exc:  # noqa: BLE001 - recorded for the assertion
            errors[index] = exc

    threads = [threading.Thread(target=wait, args=(index,), daemon=True) for index in range(4)]
    try:
        with baseline_state.c6_heavy_slot():
            for thread in threads:
                thread.start()
            _wait_for_waiters(4)
    finally:
        for thread in threads:
            thread.join(5)
    assert errors == {}
    assert all(not thread.is_alive() for thread in threads)
    assert sorted(order) == [0, 1, 2, 3]
    with baseline_state._HEAVY_CONDITION:
        assert (baseline_state._HEAVY_BUSY, baseline_state._HEAVY_WAITERS) == (False, 0)


def test_should_not_let_the_round_overtake_a_waiting_restore(
    quick_db: QuickDb, monkeypatch: pytest.MonkeyPatch
) -> None:
    order: list[str] = []
    lock = threading.Lock()
    waiter_acquired, allow_waiter_done = threading.Event(), threading.Event()
    entered_yield = threading.Event()
    real_yield = rounds.yield_to_manual

    def tracking_yield(stop: threading.Event | None, *, timeout: float) -> bool:
        entered_yield.set()
        return real_yield(stop, timeout=timeout)

    monkeypatch.setattr(rounds, "yield_to_manual", tracking_yield)
    monkeypatch.setattr(rounds, "YIELD_TO_MANUAL_SECONDS", 5.0, raising=False)

    def waiter() -> None:
        with baseline_state.c6_heavy_slot(wait_seconds=5.0):
            with lock:
                order.append("waiter_acquired")
            waiter_acquired.set()
            assert allow_waiter_done.wait(5)
            with lock:
                order.append("waiter_done")

    def unit(project_id: int, **options: Any) -> QuickUnitResult:
        with lock:
            order.append(f"unit:{project_id}")
        return QuickUnitResult(project_id, capture_status="unchanged", persisted=True)

    result: dict[str, Any] = {}

    def run_round() -> None:
        result["value"] = rounds.run_quick_round(
            session_factory=lambda: Session(quick_db.engine),
            policy_loader=QuickHistoryPolicy,
            now=lambda: NOW,
            unit=unit,
            stop=threading.Event(),
        )

    with baseline_state.c6_heavy_slot():
        waiter_thread = threading.Thread(target=waiter, daemon=True)
        waiter_thread.start()
        _wait_for_waiters(1)
        round_thread = threading.Thread(target=run_round, daemon=True)
        round_thread.start()
        assert entered_yield.wait(5)
    try:
        assert waiter_acquired.wait(5)
        with lock:
            assert order == ["waiter_acquired"]
        allow_waiter_done.set()
        waiter_thread.join(5)
        round_thread.join(5)
        assert not waiter_thread.is_alive() and not round_thread.is_alive()
    finally:
        allow_waiter_done.set()
        waiter_thread.join(5)
        round_thread.join(5)
    assert result["value"].status == "completed"
    assert order[:2] == ["waiter_acquired", "waiter_done"]
    assert all(item.startswith("unit:") for item in order[2:])
    assert len(order[2:]) == 4


def test_should_try_each_unit_once_after_the_yield_bound_and_finish(
    quick_db: QuickDb, monkeypatch: pytest.MonkeyPatch
) -> None:
    timeouts: list[float] = []
    real_yield = rounds.yield_to_manual

    def tracking_yield(stop: threading.Event | None, *, timeout: float) -> bool:
        timeouts.append(timeout)
        return real_yield(stop, timeout=timeout)

    monkeypatch.setattr(rounds, "yield_to_manual", tracking_yield)
    monkeypatch.setattr(rounds, "YIELD_TO_MANUAL_SECONDS", 0.05, raising=False)

    with baseline_state.c6_heavy_slot():
        result = rounds.run_quick_round(
            session_factory=lambda: Session(quick_db.engine),
            policy_loader=QuickHistoryPolicy,
            now=lambda: NOW,
            free_bytes=lambda _session: PLENTY,
        )

    assert result.status == "completed"
    assert result.persisted is True
    assert (result.units, result.busy) == (4, 4)
    assert timeouts == [0.05] * 4


def test_should_stop_promptly_when_stop_arrives_during_the_yield(
    quick_db: QuickDb, monkeypatch: pytest.MonkeyPatch
) -> None:
    stop = threading.Event()
    entered_yield = threading.Event()
    real_yield = rounds.yield_to_manual

    def tracking_yield(stop_event: threading.Event | None, *, timeout: float) -> bool:
        entered_yield.set()
        return real_yield(stop_event, timeout=timeout)

    monkeypatch.setattr(rounds, "yield_to_manual", tracking_yield)
    monkeypatch.setattr(rounds, "YIELD_TO_MANUAL_SECONDS", 5.0, raising=False)
    called: list[int] = []

    def unit(project_id: int, **options: Any) -> QuickUnitResult:
        called.append(project_id)
        return QuickUnitResult(project_id, capture_status="unchanged", persisted=True)

    result: dict[str, Any] = {}

    def run_round() -> None:
        result["value"] = rounds.run_quick_round(
            session_factory=lambda: Session(quick_db.engine),
            policy_loader=QuickHistoryPolicy,
            now=lambda: NOW,
            unit=unit,
            stop=stop,
        )

    with baseline_state.c6_heavy_slot():
        thread = threading.Thread(target=run_round, daemon=True)
        thread.start()
        assert entered_yield.wait(5)
        started = time.monotonic()
        stop.set()
        thread.join(2)
        elapsed = time.monotonic() - started
    assert not thread.is_alive()
    assert elapsed < 1.0
    assert (result["value"].status, result["value"].units, called) == ("stopped", 0, [])


def test_should_release_the_slot_when_the_operation_raises() -> None:
    with pytest.raises(RuntimeError):
        with baseline_state.c6_heavy_slot():
            raise RuntimeError("synthetic")
    with baseline_state.c6_heavy_slot():
        pass


def test_should_release_the_slot_and_lease_after_a_preview_exception(
    priority_db: QuickDb, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = priority_db
    target = snapshot(db.engine)

    def explode(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("synthetic")

    monkeypatch.setattr(preview, "_read_phase", explode)
    with pytest.raises(RuntimeError):
        with Session(db.engine) as session:
            preview.preview_restore(_scope(session), target)
    with baseline_state.c6_heavy_slot():
        with baseline_state.project_history_removal(PROJECT):
            pass


@pytest.mark.parametrize("route", ["preview", "apply"])
def test_should_wait_with_no_session_transaction_open(
    restore_db: Engine, raw_client: Any, monkeypatch: pytest.MonkeyPatch, route: str
) -> None:
    engine = restore_db
    monkeypatch.setattr(routes, "get_config", AppConfig)
    if route == "preview":
        target = snapshot(engine)
        body: dict[str, Any] = {}
        url = f"/api/admin/projects/{PROJECT}/quick-history/{target}/restore-preview"
    else:
        target, pinned = drifted_review(engine)
        body = {"review_id": pinned["id"], "token": pinned["token"], "request_id": REQUEST}
        url = f"/api/admin/projects/{PROJECT}/quick-history/{target}/restore"
    monkeypatch.setattr(baseline_state, "MANUAL_SLOT_WAIT_SECONDS", WAIT, raising=False)
    sessions: list[Session] = []

    def override() -> Iterator[Session]:
        with Session(engine) as session:
            sessions.append(session)
            yield session

    previous = app.dependency_overrides.get(get_plain_session)
    app.dependency_overrides[get_plain_session] = override
    response_box: dict[str, Any] = {}
    thread: threading.Thread | None = None

    def call() -> None:
        response_box["response"] = raw_client.post(url, headers=_bearer(), json=body)

    try:
        with baseline_state.c6_heavy_slot():
            thread = threading.Thread(target=call, daemon=True)
            thread.start()
            _wait_for_waiters(1)
            assert len(sessions) == 1
            assert sessions[0].in_transaction() is False
        thread.join(10)
    finally:
        if previous is not None:
            app.dependency_overrides[get_plain_session] = previous
        else:
            app.dependency_overrides.pop(get_plain_session, None)
        if thread is not None:
            thread.join(10)
    assert not thread.is_alive()
    response = response_box["response"]
    assert response.status_code == 200, response.text
    assert response.headers["Cache-Control"] == "no-store"


@pytest.mark.parametrize("action", ["preview", "apply"])
def test_should_release_the_lease_before_the_slot(
    priority_db: QuickDb, monkeypatch: pytest.MonkeyPatch, action: str
) -> None:
    db = priority_db
    if action == "preview":
        target = snapshot(db.engine)
        pinned: dict[str, str] | None = None
    else:
        target, pinned = drifted_review(db.engine)
    checks: list[bool] = []
    real_release = baseline_state._release_heavy_slot

    def checking_release() -> None:
        with baseline_state.project_history_removal(PROJECT):
            checks.append(True)
        real_release()

    monkeypatch.setattr(baseline_state, "_release_heavy_slot", checking_release)
    with Session(db.engine) as session:
        if action == "preview":
            preview.preview_restore(_scope(session), target)
        else:
            assert pinned is not None
            run_apply(db.engine, target, pinned, session=session)
    assert checks == [True]
    with baseline_state.c6_heavy_slot():
        with baseline_state.project_history_removal(PROJECT):
            pass


@pytest.mark.parametrize("action", ["preview", "apply"])
def test_should_release_the_slot_when_the_lease_is_busy(
    priority_db: QuickDb, monkeypatch: pytest.MonkeyPatch, action: str
) -> None:
    db = priority_db
    if action == "preview":
        target = snapshot(db.engine)
        pinned: dict[str, str] | None = None
    else:
        target, pinned = drifted_review(db.engine)
    monkeypatch.setattr(baseline_state, "MANUAL_SLOT_WAIT_SECONDS", 0.0, raising=False)
    with baseline_state.project_history_removal(PROJECT):
        with Session(db.engine) as session:
            with pytest.raises(SnapshotError) as caught:
                if action == "preview":
                    preview.preview_restore(_scope(session), target)
                else:
                    assert pinned is not None
                    run_apply(db.engine, target, pinned, session=session)
    assert (caught.value.status_code, caught.value.code) == (409, "BASELINE_BUSY")
    with baseline_state.c6_heavy_slot():
        with baseline_state.project_history_removal(PROJECT):
            pass


def _lookup(db: QuickDb, project_id: int = PROJECT, request_id: str = REQUEST) -> tuple[int, str]:
    """The read exactly as the route's archive_scope runs it: shared lease, then one coherent read."""
    with Session(db.engine) as session, baseline_state.project_history_access(project_id):
        try:
            return 200, receipts.find_receipt(_scope(session, project_id), request_id)["request_id"]
        except SnapshotError as exc:
            return exc.status_code, exc.code


def test_should_never_report_a_waiting_restore_as_not_committed(
    priority_db: QuickDb, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = priority_db
    target, pinned = drifted_review(db.engine)
    monkeypatch.setattr(baseline_state, "MANUAL_SLOT_WAIT_SECONDS", 5.0)
    outcome: dict[str, Any] = {}

    def call() -> None:
        try:
            outcome["value"] = run_apply(db.engine, target, pinned)
        except BaseException as exc:  # noqa: BLE001 - recorded for the assertion
            outcome["error"] = exc

    waiter = threading.Thread(target=call, daemon=True)
    with baseline_state.c6_heavy_slot():
        waiter.start()
        _wait_for_waiters(1)
        during = _lookup(db)
        elsewhere = _lookup(db, OTHER)
    waiter.join(5)
    assert not waiter.is_alive() and "error" not in outcome, repr(outcome.get("error"))
    assert during == (409, "BASELINE_BUSY")
    assert elsewhere == (404, "RESTORE_REQUEST_NOT_FOUND")
    assert _lookup(db) == (200, REQUEST)
    assert _lookup(db, request_id="f" * 32) == (404, "RESTORE_REQUEST_NOT_FOUND")


def test_should_still_return_a_committed_receipt_while_another_restore_waits(priority_db: QuickDb) -> None:
    db = priority_db
    target, pinned = drifted_review(db.engine)
    run_apply(db.engine, target, pinned)
    with baseline_state.pending_restore(PROJECT):
        assert _lookup(db) == (200, REQUEST)
        assert _lookup(db, request_id="f" * 32) == (409, "BASELINE_BUSY")


@pytest.mark.parametrize("failure", ["slot-timeout", "lease-busy", "engine-error"])
def test_should_settle_the_lookup_after_a_refused_restore(
    priority_db: QuickDb, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    db = priority_db
    target, pinned = drifted_review(db.engine)
    monkeypatch.setattr(baseline_state, "MANUAL_SLOT_WAIT_SECONDS", 0.05)
    if failure == "slot-timeout":
        with baseline_state.c6_heavy_slot(), pytest.raises(SnapshotError):
            run_apply(db.engine, target, pinned)
    elif failure == "lease-busy":
        with baseline_state.project_history_access(PROJECT), pytest.raises(SnapshotError):
            run_apply(db.engine, target, pinned)
    else:

        def boom(*_args: Any) -> None:
            raise RuntimeError("synthetic")

        monkeypatch.setattr(apply, "_read_phase", boom)
        with pytest.raises(SnapshotError):
            run_apply(db.engine, target, pinned)
    assert not baseline_state.restore_is_pending(PROJECT)
    assert _lookup(db) == (404, "RESTORE_REQUEST_NOT_FOUND")
