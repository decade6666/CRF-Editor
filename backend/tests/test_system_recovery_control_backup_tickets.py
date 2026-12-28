"""A2c-1: a running backup (and its automatic cleanup) holds a maintenance ticket.

Contract (``research/A2c-backup-drain-plan.md`` "A2c-1 completion"):

* ``_submit`` opens ``acquire_root("system_backup_run")`` before the host lock, while the
  caller's request/scheduler ticket is still open; not a child ticket.
* ``AdmissionClosed`` counts as stopped and keeps the stop-before-BUSY order.
* Every path that starts no job closes the ticket exactly once.
* Once the thread runs, only the thread closes the ticket, in ``finally``, after cleanup;
  cancelling the coroutine must not make ``busy()`` false or ``join()`` return early.
* Without a maintenance controller behaviour is unchanged.
* ``BackupDrainAdapter(host)``: ``name = "system_backup"``, ``stop_host()``, bounded
  ``join()``, then ``drained = not host.busy()`` else ``detail_code="timeout"``.  Not registered.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import contextlib
import inspect
import threading
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from src.config import AppConfig, DatabaseConfig, StorageConfig
from src.services import system_backup_control as control
from src.services import system_backup_worker as worker
from src.services import system_maintenance as maintenance
from src.services.system_backup_errors import SystemBackupError
from tests.recovery_lifecycle_helpers import initialize_installation, isolated_engine, make_lifecycle_config

pytestmark = pytest.mark.integration

_DAY = "2026-12-13"
_PROVENANCE = control.DueProvenance(zone="CST", offset_minutes=480, time="02:00")
_STOPPED_DETAIL = "备份已停止，未完成"
_INTERRUPTED_CODE = "SYSTEM_BACKUP_INTERRUPTED"
_ACTOR = control.Principal(user_id=1, username="synthetic-admin", auth_version=0)
_TICKET_KIND = "system_backup_run"


def _config(tmp_path: Path) -> AppConfig:
    return AppConfig(
        database=DatabaseConfig(path=str(tmp_path / "data" / "crf_editor.db")),
        storage=StorageConfig(
            upload_path=str(tmp_path / "uploads"),
            system_backup_path=str(tmp_path / "backups"),
        ),
    )


def _store(config: AppConfig) -> control.ControlStore:
    store = control.ControlStore(config)
    store.initialize()
    return store


def _claim_manual(store: control.ControlStore, key: str = "a") -> str:
    return store.claim_manual(_ACTOR, request_id=key * 32, input_hash="b" * 64).run_id


def _complete_run(store: control.ControlStore, run_id: str, set_id: str = "c" * 32) -> None:
    for phase in ("capturing", "rendering", "verifying"):
        store.transition(run_id, to=phase)
    store.transition(run_id, to="publishing", set_id=set_id)
    store.transition(run_id, to="complete", set_id=set_id)


class _HeldEngine:
    """Synthetic engine held on events; always released by the owning test's teardown."""

    def __init__(self, *, complete: bool = True, fail: bool = False) -> None:
        self.complete = complete
        self.fail = fail
        self.started = threading.Event()
        self.release = threading.Event()
        self.finished = threading.Event()
        self.calls: list[str] = []

    def __call__(
        self,
        _config: AppConfig,
        run_id: str,
        *,
        control: control.ControlStore,
        **_kwargs: Any,
    ) -> Any:
        self.calls.append(run_id)
        self.started.set()
        try:
            if not self.release.wait(10.0):
                raise TimeoutError("held engine was not released")
            if self.fail:
                raise RuntimeError("synthetic engine failure")
            if self.complete:
                _complete_run(control, run_id)
            return type("Descriptor", (), {"set_id": "c" * 32})()
        finally:
            self.finished.set()


class _HeldCleanup:
    """Synthetic retention runner held on events; always released by teardown."""

    def __init__(self) -> None:
        self.started = threading.Event()
        self.release = threading.Event()
        self.finished = threading.Event()

    def __call__(self, _config: AppConfig, _control: control.ControlStore, *, stop: Any = None) -> Any:
        self.started.set()
        try:
            if not self.release.wait(10.0):
                raise TimeoutError("held cleanup was not released")
            return SimpleNamespace(removed_ids=(), cleanup_complete=True, warnings=())
        finally:
            self.finished.set()


def _host(
    store: control.ControlStore,
    engine: Callable[..., Any],
    *,
    retention: Callable[..., Any] | None = None,
) -> worker.BackupHost:
    kwargs: dict[str, Any] = {
        "control_factory": lambda _config: store,
        "engine_runner": engine,
        "clock": lambda: datetime(2026, 12, 13, 2, 5, tzinfo=timezone(timedelta(hours=8))),
        "now_utc": lambda: datetime(2026, 12, 12, 18, 5, tzinfo=timezone.utc),
        "grace_seconds": 0.0,
    }
    if retention is not None:
        kwargs["retention_runner"] = retention
    return worker.BackupHost(**kwargs)


def _ticket_kinds(controller: maintenance.MaintenanceController) -> list[str]:
    with controller._cond:
        return sorted(state.kind for state in controller._tickets.values())


def _record_acquire(controller: maintenance.MaintenanceController) -> list[Any]:
    """Wrap ``acquire_root`` so a test can observe every opened root ticket."""
    acquired: list[Any] = []
    original = controller.acquire_root

    def recording(kind: str = "http_request") -> Any:
        ticket = original(kind)
        acquired.append(ticket)
        return ticket

    controller.acquire_root = recording  # type: ignore[method-assign]
    return acquired


async def _await_event(event: threading.Event, timeout: float = 5.0) -> None:
    assert await asyncio.to_thread(event.wait, timeout), "synthetic worker did not reach expected state"


async def _wait_until(predicate: Callable[[], bool], *, timeout: float = 5.0) -> None:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while not predicate():
        if loop.time() > deadline:
            raise AssertionError("condition was not met before timeout")
        await asyncio.sleep(0.005)


@contextlib.contextmanager
def _controller(config: AppConfig | None = None) -> Iterator[maintenance.MaintenanceController]:
    controller = maintenance.MaintenanceController(config=config)
    with maintenance.install_controller(controller):
        yield controller


@contextlib.contextmanager
def _patched_submit(fn: Callable[[Any, Any], concurrent.futures.Future]) -> Iterator[None]:
    original = worker.asyncio.run_coroutine_threadsafe
    worker.asyncio.run_coroutine_threadsafe = fn  # type: ignore[assignment]
    try:
        yield
    finally:
        worker.asyncio.run_coroutine_threadsafe = original  # type: ignore[assignment]


async def _release_and_close(host: worker.BackupHost, *held: Any) -> None:
    """Release every held worker, join the host, and never mask a primary test failure."""
    for item in held:
        item.release.set()
    for item in held:
        if item.started.is_set():
            with contextlib.suppress(Exception):
                await asyncio.to_thread(item.finished.wait, 5.0)
    with contextlib.suppress(Exception, asyncio.CancelledError):
        await asyncio.wait_for(host.shutdown(), 5.0)
    with contextlib.suppress(Exception):
        host.control().close()


@asynccontextmanager
async def _running(host: worker.BackupHost, config: AppConfig, *held: Any) -> Any:
    host.bind_loop()
    host.start(config)
    try:
        yield host
    finally:
        await _release_and_close(host, *held)


# --- RED 1: held engine still counted after its request ends -----------------


def test_held_engine_is_counted_until_its_request_ends(tmp_path: Path) -> None:
    """A held engine keeps its root ticket open after the submitting request closes."""
    config = _config(tmp_path)
    store = _store(config)
    engine = _HeldEngine(complete=False)
    try:
        with _controller() as controller:
            acquired = _record_acquire(controller)

            async def scenario() -> None:
                async with _running(_host(store, engine), config, engine) as host:
                    run_id = _claim_manual(store)
                    request = controller.acquire_root("http_request")
                    try:
                        with maintenance.bind_ticket(request):
                            host.submit_manual(run_id)
                            await _await_event(engine.started)
                            assert len(acquired) == 2  # the request ticket + the backup root ticket
                            assert acquired[1].kind == _TICKET_KIND
                            assert controller.snapshot().active_children == 0
                    finally:
                        request.close()
                    # The request ticket is closed; the running backup still owns its ticket.
                    assert _ticket_kinds(controller) == [_TICKET_KIND]
                    assert acquired[1].closed is False
                    assert controller.snapshot().active_tickets == 1
                    assert host.busy() is True
                    with pytest.raises(asyncio.TimeoutError):
                        await asyncio.wait_for(host.join(), 0.1)
                    job = host._job
                    assert job is not None
                    closed_at_finish: list[bool] = []
                    job.finished.add_done_callback(lambda _done: closed_at_finish.append(acquired[1].closed))
                    engine.release.set()
                    await asyncio.to_thread(engine.finished.wait, 5.0)
                    await asyncio.wait_for(host.join(), 5.0)
                    assert acquired[1].closed is True
                    # join() may return just before the completion callbacks have run.
                    await _wait_until(lambda: bool(closed_at_finish))
                    assert closed_at_finish == [True]
                    assert controller.snapshot().active_tickets == 0

            asyncio.run(scenario())
    finally:
        engine.release.set()
        store.close()


# --- RED 2: held cleanup counted although the run is complete ----------------


def test_held_cleanup_is_counted_although_the_run_is_complete(tmp_path: Path) -> None:
    """Automatic cleanup after a scheduled completion still holds the ticket."""
    config = _config(tmp_path)
    store = _store(config)
    engine = _HeldEngine()
    cleanup = _HeldCleanup()
    try:
        with _controller() as controller:
            acquired = _record_acquire(controller)

            async def scenario() -> None:
                host = _host(store, engine, retention=cleanup)
                host.bind_loop()
                host.start(config)
                try:
                    due = store.claim_due(local_date=_DAY, provenance=_PROVENANCE)
                    assert due is not None
                    host._submit(due.run_id, "scheduled")
                    await _await_event(engine.started)
                    assert [ticket.kind for ticket in acquired] == [_TICKET_KIND]
                    assert controller.snapshot().active_tickets == 1
                    engine.release.set()
                    await _await_event(cleanup.started)
                    assert store.get_run(due.run_id).status == "complete"
                    assert controller.snapshot().active_tickets == 1
                    assert acquired[0].closed is False
                    assert host.busy() is True
                    with pytest.raises(asyncio.TimeoutError):
                        await asyncio.wait_for(host.join(), 0.1)
                    cleanup.release.set()
                    await asyncio.to_thread(cleanup.finished.wait, 5.0)
                    await asyncio.wait_for(host.join(), 5.0)
                    assert acquired[0].closed is True
                    assert controller.snapshot().active_tickets == 0
                finally:
                    await _release_and_close(host, cleanup, engine)

            asyncio.run(scenario())
    finally:
        engine.release.set()
        cleanup.release.set()
        store.close()


# --- RED 3: closed admission with stop not set starts nothing ----------------


@pytest.mark.parametrize("origin", ["manual", "scheduled"])
def test_closed_admission_without_stop_starts_nothing_and_settles(tmp_path: Path, origin: str) -> None:
    """AdmissionClosed counts as stopped and starts no worker, keeping stop-before-BUSY."""
    config = _config(tmp_path)
    store = _store(config)
    engine = _HeldEngine()
    try:
        with _controller() as controller:
            acquired = _record_acquire(controller)

            async def scenario() -> None:
                host = _host(store, engine)
                host.bind_loop()
                host.start(config)
                try:
                    if origin == "manual":
                        run_id = _claim_manual(store)
                    else:
                        due = store.claim_due(local_date=_DAY, provenance=_PROVENANCE)
                        assert due is not None
                        run_id = due.run_id
                    controller.close_admission(maintenance.MAINTENANCE_RECOVERY_IN_PROGRESS)
                    assert host.stop.is_set() is False
                    if origin == "manual":
                        with pytest.raises(SystemBackupError) as refusal:
                            host.submit_manual(run_id)
                        assert refusal.value.code == "SYSTEM_BACKUP_UNAVAILABLE"
                        assert refusal.value.status == 409
                    else:
                        await asyncio.to_thread(host._submit, run_id, "scheduled")
                    assert engine.calls == []
                    assert acquired == []  # admission was already closed: no ticket exists
                    run = store.get_run(run_id)
                    if origin == "scheduled":
                        assert run.status == "interrupted"
                        assert run.error_code == _INTERRUPTED_CODE
                        assert run.error_detail == _STOPPED_DETAIL
                    assert controller.snapshot().active_tickets == 0
                    assert host.busy() is False
                finally:
                    await _release_and_close(host, engine)

            asyncio.run(scenario())
    finally:
        engine.release.set()
        store.close()


def test_closed_admission_counts_as_stopped_before_busy(tmp_path: Path) -> None:
    """With admission closed and a held job, _submit reports stopped (not BUSY)."""
    config = _config(tmp_path)
    store = _store(config)
    engine = _HeldEngine(complete=False)
    try:
        with _controller() as controller:
            acquired = _record_acquire(controller)

            async def scenario() -> None:
                async with _running(_host(store, engine), config, engine) as host:
                    held = _claim_manual(store, "a")
                    host.submit_manual(held)
                    await _await_event(engine.started)
                    assert host.busy() is True
                    controller.close_admission(maintenance.MAINTENANCE_RECOVERY_IN_PROGRESS)
                    assert host.stop.is_set() is False
                    # Same held run id, manual origin: without the admission check this is BUSY.
                    with pytest.raises(SystemBackupError) as refusal:
                        host._submit(held, "manual")
                    assert refusal.value.code == "SYSTEM_BACKUP_UNAVAILABLE"
                    assert refusal.value.status == 409
                    # Closed admission refuses the new root ticket: no second ticket exists.
                    assert [ticket.kind for ticket in acquired] == [_TICKET_KIND]
                    assert acquired[0].closed is False
                    assert controller.snapshot().active_tickets == 1
                    engine.release.set()
                    await asyncio.to_thread(engine.finished.wait, 5.0)
                    await asyncio.wait_for(host.join(), 5.0)
                    assert acquired[0].closed is True
                    assert controller.snapshot().active_tickets == 0

            asyncio.run(scenario())
    finally:
        engine.release.set()
        store.close()


# --- RED 4: cancelled before the first step releases the ticket --------------


def test_cancelled_before_the_first_step_releases_the_ticket(tmp_path: Path) -> None:
    """A pending submission whose future is cancelled closes its ticket exactly once."""
    config = _config(tmp_path)
    store = _store(config)
    engine = _HeldEngine()
    try:
        with _controller() as controller:
            acquired = _record_acquire(controller)

            async def scenario() -> None:
                host = _host(store, engine)
                host.bind_loop()
                host.start(config)
                try:
                    run_id = _claim_manual(store)
                    pending: list[concurrent.futures.Future] = []

                    def stub(coro: Any, _loop: Any) -> concurrent.futures.Future:
                        coro.close()
                        future: concurrent.futures.Future = concurrent.futures.Future()
                        pending.append(future)
                        return future

                    with _patched_submit(stub):
                        host.submit_manual(run_id)
                    assert [ticket.kind for ticket in acquired] == [_TICKET_KIND]
                    assert controller.snapshot().active_tickets == 1
                    assert host.busy() is True
                    assert pending and pending[0].cancel()
                    await _wait_until(lambda: not host.busy())
                    assert acquired[0].closed is True
                    assert controller.snapshot().active_tickets == 0
                    assert engine.calls == []
                    await asyncio.wait_for(host.join(), 5.0)
                finally:
                    await _release_and_close(host)

            asyncio.run(scenario())
    finally:
        engine.release.set()
        store.close()


def test_real_loop_cancellation_before_first_step_releases_the_ticket(tmp_path: Path) -> None:
    """A real loop-cancelled backup coroutine never reaches the worker and closes its ticket."""
    config = _config(tmp_path)
    store = _store(config)
    engine = _HeldEngine()
    try:
        with _controller() as controller:
            acquired = _record_acquire(controller)

            async def scenario() -> None:
                host = _host(store, engine)
                host.bind_loop()
                host.start(config)
                try:
                    run_id = _claim_manual(store)
                    loop = asyncio.get_running_loop()
                    me = asyncio.current_task()
                    real_submit = worker.asyncio.run_coroutine_threadsafe

                    def submit_then_cancel(coro: Any, target: Any) -> concurrent.futures.Future:
                        future = real_submit(coro, target)

                        def cancel_new_task() -> None:
                            for task in asyncio.all_tasks():
                                if task is not me and not task.done():
                                    task.cancel()

                        loop.call_soon(cancel_new_task)
                        return future

                    with _patched_submit(submit_then_cancel):
                        host.submit_manual(run_id)
                    assert [ticket.kind for ticket in acquired] == [_TICKET_KIND]
                    assert controller.snapshot().active_tickets == 1
                    assert host.busy() is True
                    await _wait_until(lambda: not host.busy())
                    assert acquired[0].closed is True
                    assert controller.snapshot().active_tickets == 0
                    assert engine.calls == []
                    await asyncio.wait_for(host.join(), 5.0)
                finally:
                    await _release_and_close(host)

            asyncio.run(scenario())
    finally:
        engine.release.set()
        store.close()


# --- RED 5: cancelled while running keeps busy() true and join() waiting ----


def test_cancelled_while_running_keeps_busy_true_and_join_waiting(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Cancelling the backup coroutine after admission closes must not release the ticket."""
    config = _config(tmp_path)
    store = _store(config)
    engine = _HeldEngine(complete=False)
    try:
        with _controller() as controller:

            async def scenario() -> None:
                async with _running(_host(store, engine), config, engine) as host:
                    run_id = _claim_manual(store)
                    host.submit_manual(run_id)
                    await _await_event(engine.started)
                    assert controller.snapshot().active_tickets == 1
                    controller.close_admission(maintenance.MAINTENANCE_RECOVERY_IN_PROGRESS)
                    job = host._job
                    assert job is not None and job.future is not None
                    # Cancel the running backup coroutine: the worker thread keeps going.
                    assert job.future.cancel()
                    await _wait_until(host.stop.is_set)
                    assert host.busy() is True
                    assert controller.snapshot().active_tickets == 1
                    with pytest.raises(asyncio.TimeoutError):
                        await asyncio.wait_for(host.join(), 0.1)
                    engine.release.set()
                    await asyncio.to_thread(engine.finished.wait, 5.0)
                    await asyncio.wait_for(host.join(), 5.0)
                    assert host.busy() is False
                    assert controller.snapshot().active_tickets == 0

            asyncio.run(scenario())
        assert not [record for record in caplog.records if "取消排水期间失败" in record.getMessage()]
    finally:
        engine.release.set()
        store.close()


def test_failure_after_cancellation_is_logged_and_releases_the_ticket(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """The cancelled coroutine still waits for the thread and reports its failure."""
    config = _config(tmp_path)
    store = _store(config)
    engine = _HeldEngine(fail=True)
    try:
        with _controller() as controller:

            async def scenario() -> None:
                async with _running(_host(store, engine), config, engine) as host:
                    before = asyncio.all_tasks()
                    host.submit_manual(_claim_manual(store))
                    await _await_event(engine.started)
                    job = host._job
                    assert job is not None and job.future.cancel()
                    await _wait_until(host.stop.is_set)
                    assert controller.snapshot().active_tickets == 1
                    engine.release.set()
                    # The coroutine itself must end, not only the thread.
                    await _wait_until(lambda: asyncio.all_tasks() <= before)
                    assert host.busy() is False
                    assert controller.snapshot().active_tickets == 0

            asyncio.run(scenario())
        assert len([r for r in caplog.records if "取消排水期间失败" in r.getMessage()]) == 1
    finally:
        engine.release.set()
        store.close()


# --- RED 6: BUSY, submission failure and engine failure leave no ticket -----


def test_busy_submission_leaves_no_ticket(tmp_path: Path) -> None:
    """A refused BUSY submission leaves only the held job's ticket."""
    config = _config(tmp_path)
    store = _store(config)
    engine = _HeldEngine(complete=False)
    try:
        with _controller() as controller:
            acquired = _record_acquire(controller)

            async def scenario() -> None:
                async with _running(_host(store, engine), config, engine) as host:
                    first = _claim_manual(store, "a")
                    host.submit_manual(first)
                    await _await_event(engine.started)
                    assert [ticket.kind for ticket in acquired] == [_TICKET_KIND]
                    with pytest.raises(SystemBackupError) as busy:
                        host._submit(first, "manual")
                    assert busy.value.code == "SYSTEM_BACKUP_BUSY"
                    # The refused submission opened and closed its own ticket; the held one stays.
                    assert [ticket.kind for ticket in acquired] == [_TICKET_KIND, _TICKET_KIND]
                    assert acquired[1].closed is True
                    assert acquired[0].closed is False
                    assert controller.snapshot().active_tickets == 1
                    engine.release.set()
                    await asyncio.to_thread(engine.finished.wait, 5.0)
                    await asyncio.wait_for(host.join(), 5.0)
                    assert acquired[0].closed is True
                    assert controller.snapshot().active_tickets == 0

            asyncio.run(scenario())
    finally:
        engine.release.set()
        store.close()


def test_submission_failure_leaves_no_ticket(tmp_path: Path) -> None:
    """A failing run_coroutine_threadsafe closes the ticket it already opened."""
    config = _config(tmp_path)
    store = _store(config)
    engine = _HeldEngine()
    try:
        with _controller() as controller:
            acquired = _record_acquire(controller)

            async def scenario() -> None:
                host = _host(store, engine)
                host.bind_loop()
                host.start(config)
                try:
                    run_id = _claim_manual(store)
                    observed: list[int] = []
                    submitted: list[Any] = []

                    def failing(coro: Any, _loop: Any) -> concurrent.futures.Future:
                        submitted.append(coro)
                        observed.append(controller.snapshot().active_tickets)
                        raise RuntimeError("synthetic submission failure")

                    with _patched_submit(failing), pytest.raises(RuntimeError, match="synthetic submission failure"):
                        host.submit_manual(run_id)
                    assert observed == [1]
                    assert inspect.getcoroutinestate(submitted[0]) == inspect.CORO_CLOSED
                    assert [ticket.kind for ticket in acquired] == [_TICKET_KIND]
                    assert acquired[0].closed is True
                    assert controller.snapshot().active_tickets == 0
                    assert host.busy() is False
                    assert engine.calls == []
                finally:
                    await _release_and_close(host)

            asyncio.run(scenario())
    finally:
        engine.release.set()
        store.close()


def test_engine_failure_leaves_no_ticket(tmp_path: Path) -> None:
    """A failing engine thread still closes its ticket in finally."""
    config = _config(tmp_path)
    store = _store(config)
    engine = _HeldEngine(fail=True)
    try:
        with _controller() as controller:
            acquired = _record_acquire(controller)

            async def scenario() -> None:
                async with _running(_host(store, engine), config, engine) as host:
                    run_id = _claim_manual(store)
                    host.submit_manual(run_id)
                    await _await_event(engine.started)
                    assert [ticket.kind for ticket in acquired] == [_TICKET_KIND]
                    assert controller.snapshot().active_tickets == 1
                    engine.release.set()
                    await asyncio.to_thread(engine.finished.wait, 5.0)
                    await asyncio.wait_for(host.join(), 5.0)
                    assert acquired[0].closed is True
                    assert controller.snapshot().active_tickets == 0
                    assert host.busy() is False

            asyncio.run(scenario())
    finally:
        engine.release.set()
        store.close()


# --- RED 7: the adapter refuses while cleanup is held and drains after release


def _adapter_type() -> Any:
    adapter_type = getattr(worker, "BackupDrainAdapter", None)
    assert adapter_type is not None, "BackupDrainAdapter is not implemented yet"
    return adapter_type


def test_adapter_refuses_while_cleanup_is_held_and_drains_after_release(tmp_path: Path) -> None:
    """BackupDrainAdapter stops the host, waits boundedly, and drains only once idle."""
    config = make_lifecycle_config(tmp_path / "install", backup_root=tmp_path / "backups")
    initialize_installation(config)
    store = control.ControlStore(config)
    store.initialize()
    engine = _HeldEngine()
    cleanup = _HeldCleanup()
    try:
        with _controller(config) as controller:
            adapter_type = _adapter_type()

            async def scenario() -> None:
                host = _host(store, engine, retention=cleanup)
                host.bind_loop()
                host.start(config)
                adapter = adapter_type(host)
                assert adapter.name == "system_backup"
                assert controller.adapter_names() == ()  # the product never registers it
                try:
                    due = store.claim_due(local_date=_DAY, provenance=_PROVENANCE)
                    assert due is not None
                    host._submit(due.run_id, "scheduled")
                    await _await_event(engine.started)
                    engine.release.set()
                    await _await_event(cleanup.started)
                    assert store.get_run(due.run_id).status == "complete"
                    assert host.busy() is True
                    refused = await adapter.stop_and_drain(0.05)
                    assert refused.backend == "system_backup"
                    assert refused.drained is False
                    assert refused.detail_code == "timeout"
                    assert host.stop.is_set() is True
                    cleanup.release.set()
                    await asyncio.to_thread(cleanup.finished.wait, 5.0)
                    drained = await adapter.stop_and_drain(5.0)
                    assert drained.backend == "system_backup"
                    assert drained.drained is True
                    assert drained.detail_code == ""
                    assert host.busy() is False
                    assert controller.snapshot().active_tickets == 0
                finally:
                    await _release_and_close(host, cleanup, engine)

            asyncio.run(scenario())
    finally:
        engine.release.set()
        cleanup.release.set()
        store.close()


def test_adapter_drains_an_idle_host_immediately(tmp_path: Path) -> None:
    """An idle host drains immediately; stop is still requested."""
    config = make_lifecycle_config(tmp_path / "install", backup_root=tmp_path / "backups")
    initialize_installation(config)
    store = control.ControlStore(config)
    store.initialize()
    engine = _HeldEngine()
    try:
        with _controller(config):
            adapter_type = _adapter_type()

            async def scenario() -> None:
                host = _host(store, engine)
                host.bind_loop()
                host.start(config)
                adapter = adapter_type(host)
                try:
                    result = await adapter.stop_and_drain(1.0)
                    assert result.backend == "system_backup"
                    assert result.drained is True
                    assert result.detail_code == ""
                    assert host.stop.is_set() is True
                finally:
                    await _release_and_close(host, engine)

            asyncio.run(scenario())
    finally:
        engine.release.set()
        store.close()


# --- RED 8: without a controller behaviour is unchanged ----------------------


def test_without_a_controller_a_running_job_has_no_ticket(tmp_path: Path) -> None:
    """No active controller: no ticket is opened and the job behaves as before."""
    config = _config(tmp_path)
    store = _store(config)
    engine = _HeldEngine()
    try:
        with maintenance.install_controller(None):

            async def scenario() -> None:
                async with _running(_host(store, engine), config, engine) as host:
                    run_id = _claim_manual(store)
                    host.submit_manual(run_id)
                    await _await_event(engine.started)
                    assert host.busy() is True
                    with pytest.raises(asyncio.TimeoutError):
                        await asyncio.wait_for(host.join(), 0.1)
                    engine.release.set()
                    await asyncio.to_thread(engine.finished.wait, 5.0)
                    await asyncio.wait_for(host.join(), 5.0)
                    assert host.busy() is False
                    assert store.get_run(run_id).status == "complete"

            asyncio.run(scenario())
    finally:
        engine.release.set()
        store.close()


# --- added by main after review ----------------------------------------------


@pytest.mark.parametrize("origin", ["manual", "scheduled"])
def test_stopped_host_with_open_admission_leaves_no_ticket(tmp_path: Path, origin: str) -> None:
    """A stopped host opens a ticket, starts nothing and closes that ticket."""
    config = _config(tmp_path)
    store = _store(config)
    engine = _HeldEngine()
    try:
        with _controller() as controller:
            acquired = _record_acquire(controller)

            async def scenario() -> None:
                async with _running(_host(store, engine), config, engine) as host:
                    if origin == "manual":
                        run_id = _claim_manual(store)
                    else:
                        due = store.claim_due(local_date=_DAY, provenance=_PROVENANCE)
                        assert due is not None
                        run_id = due.run_id
                    host.stop_host()
                    if origin == "manual":
                        with pytest.raises(SystemBackupError) as refusal:
                            host._submit(run_id, origin)
                        assert (refusal.value.code, refusal.value.status) == ("SYSTEM_BACKUP_UNAVAILABLE", 409)
                    else:
                        host._submit(run_id, origin)
                        run = store.get_run(run_id)
                        assert (run.status, run.error_code, run.error_detail) == (
                            "interrupted",
                            _INTERRUPTED_CODE,
                            _STOPPED_DETAIL,
                        )
                    assert [ticket.closed for ticket in acquired] == [True]
                    assert controller.snapshot().active_tickets == 0
                    assert engine.calls == [] and host.busy() is False

            asyncio.run(scenario())
    finally:
        engine.release.set()
        store.close()


def test_scheduled_run_losing_to_a_finishing_job_leaves_no_ticket(tmp_path: Path) -> None:
    """The next scheduled run is interrupted while old cleanup still owns the only ticket."""
    config = _config(tmp_path)
    store = _store(config)
    engine = _HeldEngine()
    cleanup = _HeldCleanup()
    engine.release.set()
    try:
        with _controller() as controller:
            acquired = _record_acquire(controller)

            async def scenario() -> None:
                async with _running(_host(store, engine, retention=cleanup), config, cleanup) as host:
                    first = store.claim_due(local_date=_DAY, provenance=_PROVENANCE)
                    assert first is not None
                    host._submit(first.run_id, "scheduled")
                    await _await_event(cleanup.started)
                    second = store.claim_due(local_date="2026-12-14", provenance=_PROVENANCE)
                    assert second is not None
                    host._submit(second.run_id, "scheduled")
                    run = store.get_run(second.run_id)
                    assert (run.status, run.error_code) == ("interrupted", _INTERRUPTED_CODE)
                    assert run.error_detail == "已有备份任务仍在收尾，本次计划备份未启动"
                    assert [ticket.closed for ticket in acquired] == [False, True]
                    assert controller.snapshot().active_tickets == 1
                    assert engine.calls == [first.run_id]

            asyncio.run(scenario())
    finally:
        cleanup.release.set()
        store.close()


@pytest.mark.parametrize("how", ["future", "task"])
def test_cancelled_while_queued_keeps_the_ticket_and_settles_the_run(tmp_path: Path, how: str) -> None:
    """A worker waiting for a free thread still runs, sees stop and records the outcome."""
    config = _config(tmp_path)
    store = _store(config)
    calls: list[bool] = []

    def engine(_config: AppConfig, run_id: str, *, control: control.ControlStore, stop: Any, **_kwargs: Any) -> Any:
        calls.append(stop())
        control.transition(run_id, to="interrupted", error_code=_INTERRUPTED_CODE, error_detail=_STOPPED_DETAIL)
        return SimpleNamespace(set_id="c" * 32)

    gate = threading.Event()
    try:
        with _controller() as controller:

            async def scenario() -> None:
                loop = asyncio.get_running_loop()
                loop.set_default_executor(ThreadPoolExecutor(max_workers=1))
                blocker = loop.run_in_executor(None, gate.wait, 10.0)
                async with _running(_host(store, engine), config) as host:
                    try:
                        run_id = _claim_manual(store)
                        before = asyncio.all_tasks()
                        host.submit_manual(run_id)
                        job = host._job
                        assert job is not None
                        # The only thread is taken, so the submitted coroutine can only queue its worker.
                        for _ in range(5):
                            await asyncio.sleep(0)
                        started = asyncio.all_tasks() - before
                        assert len(started) == 1
                        if how == "future":
                            assert job.future.cancel()
                        else:
                            started.pop().cancel()
                        await _wait_until(host.stop.is_set)
                        assert calls == []
                        assert host.busy() is True
                        assert controller.snapshot().active_tickets == 1
                    finally:
                        gate.set()
                    await blocker
                    await asyncio.wait_for(host.join(), 5.0)
                    assert calls == [True]
                    assert store.get_run(run_id).status == "interrupted"
                    assert host.busy() is False
                    assert controller.snapshot().active_tickets == 0

            asyncio.run(scenario())
    finally:
        gate.set()
        store.close()


@pytest.mark.parametrize("released", [False, True])
def test_controller_drain_waits_for_held_cleanup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, released: bool
) -> None:
    """A registered adapter refuses the drain while cleanup is held and allows it once released."""
    config = make_lifecycle_config(tmp_path / "install", backup_root=tmp_path / "backups")
    initialize_installation(config)
    store = _store(config)
    engine = _HeldEngine()
    cleanup = _HeldCleanup()
    engine.release.set()
    try:
        with isolated_engine(monkeypatch, config), _controller(config) as controller:

            async def scenario() -> None:
                async with _running(_host(store, engine, retention=cleanup), config, cleanup) as host:
                    controller.register_drain_adapter(_adapter_type()(host))
                    due = store.claim_due(local_date=_DAY, provenance=_PROVENANCE)
                    assert due is not None
                    host._submit(due.run_id, "scheduled")
                    await _await_event(cleanup.started)
                    drain = asyncio.create_task(controller.drain_for_maintenance(timeout=10.0 if released else 0.3))
                    await _wait_until(host.stop.is_set)
                    assert not drain.done()
                    if released:
                        cleanup.release.set()
                    result = await asyncio.wait_for(drain, 15.0)
                    assert result.drained is released
                    assert result.reason_code == ("ok" if released else "adapter_failed")
                    assert result.remaining_tickets == (0 if released else 1)
                    assert host.busy() is not released

            asyncio.run(scenario())
    finally:
        cleanup.release.set()
        store.close()


def test_cancelled_at_once_never_runs_the_engine_without_a_ticket(tmp_path: Path) -> None:
    """The loop still takes the first step of a submission that was already abandoned."""
    config = _config(tmp_path)
    store = _store(config)
    engine = _HeldEngine()
    engine.release.set()
    gate = threading.Event()
    try:
        with _controller() as controller:

            async def scenario() -> None:
                loop = asyncio.get_running_loop()
                loop.set_default_executor(ThreadPoolExecutor(max_workers=1))
                # The only thread is taken, so the coroutine always acts before its worker.
                blocker = loop.run_in_executor(None, gate.wait, 10.0)
                async with _running(_host(store, engine), config, engine) as host:
                    try:
                        run_id = _claim_manual(store)
                        before = asyncio.all_tasks()
                        host.submit_manual(run_id)
                        assert host._job is not None and host._job.future.cancel()
                        assert host.busy() is False
                        assert controller.snapshot().active_tickets == 0
                        # Proves that the coroutine really ran up to its cancellation handler.
                        await _wait_until(host.stop.is_set)
                    finally:
                        gate.set()
                    await blocker
                    await _wait_until(lambda: asyncio.all_tasks() <= before)
                    assert engine.calls == []

            asyncio.run(scenario())
    finally:
        gate.set()
        store.close()
