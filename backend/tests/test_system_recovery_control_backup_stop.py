"""J1 regression tests: BackupHost.stop_host must not be overtaken by late admission.

Pre-existing C8-R4/AC4 prerequisite probes (not adapter/workflow tests):

* a manual admission paused just past its availability check loses to a stop, keeps the
  existing 409/unavailable contract and lets the router terminalize the owned run;
* a scheduled first/retry claim that loses admission is interrupted with the existing
  stopped code, releasing only its own owner and never spending a new attempt;
* a failed interrupt transition surfaces to the caller/restart reconcile, never force-released;
* stop and admission are serialized on the host lock so admission entered first wins and a
  later stop cannot launch work behind it (instrumented lock-acquisition signal, not time);
* an already-completed future settles AFTER the lock is released, so a non-reentrant lock is
  never re-entered inline.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import logging
import sys
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import Request, Response
from typing_extensions import Self

from src.config import AppConfig, DatabaseConfig, StorageConfig
from src.routers import system_backups as router
from src.services import system_backup_control as control
from src.services import system_backup_worker as worker
from src.services.system_backup_errors import SystemBackupError

pytestmark = pytest.mark.integration

_PROVENANCE = control.DueProvenance(zone="CST", offset_minutes=480, time="02:00")
_STOPPED_DETAIL = "备份已停止，未完成"


class _InstrumentedLock:
    """Non-reentrant lock stand-in that raises on same-thread recursion instead of hanging.

    A real ``threading.Lock`` would deadlock on re-entry, which a test cannot observe. This
    stand-in detects the same-thread re-entry a product preimage would cause and raises, and
    records when another thread contends for the lock while it is already held.
    """

    def __init__(self) -> None:
        self._real = threading.Lock()
        self._holder: int | None = None
        self.contended = threading.Event()

    def __enter__(self) -> Self:
        me = threading.get_ident()
        if self._holder == me:
            raise RuntimeError("non-reentrant host lock re-entered by the same thread")
        if self._holder is not None:
            self.contended.set()
        self._real.acquire()
        self._holder = me
        return self

    def __exit__(self, *_exc: object) -> bool:
        self._holder = None
        self._real.release()
        return False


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


def _request(host: worker.BackupHost) -> Request:
    return Request(
        {
            "type": "http",
            "app": SimpleNamespace(state=SimpleNamespace(system_backup_host=host)),
            "query_string": b"",
            "headers": [],
        }
    )


def _principal() -> control.Principal:
    return control.Principal(user_id=1, username="synthetic-admin", auth_version=0)


def _claim_manual(store: control.ControlStore, request_id: str) -> str:
    claim = store.claim_manual(_principal(), request_id=request_id, input_hash="b" * 64)
    return claim.run_id


def test_should_preserve_unavailable_when_host_has_no_loop(tmp_path: Path) -> None:
    """Preserved: a host without a live loop refuses a manual admission as unavailable."""
    config = _config(tmp_path)
    store = _store(config)
    host = worker.BackupHost(control_factory=lambda _config: store)
    try:
        with pytest.raises(SystemBackupError) as refusal:
            host.submit_manual("1" * 32)
        assert refusal.value.code == "SYSTEM_BACKUP_UNAVAILABLE"
        assert refusal.value.status == 409
    finally:
        store.close()


def test_should_refuse_late_manual_admission_and_terminalize_via_route(tmp_path: Path) -> None:
    """A manual admission paused just past the availability check loses to a stop."""
    config = _config(tmp_path)
    store = _store(config)
    calls: list[tuple[str, bool]] = []

    def runner(_config: AppConfig, run_id: str, *, stop: Any, control: Any, **_kwargs: Any) -> str:
        calls.append((run_id, stop()))
        control.transition(
            run_id, to="interrupted", error_code="SYSTEM_BACKUP_INTERRUPTED", error_detail=_STOPPED_DETAIL
        )
        return "stopped"

    host = worker.BackupHost(control_factory=lambda _config: store, engine_runner=runner)
    request = _request(host)
    arrived = threading.Event()
    release = threading.Event()

    def submit() -> Any:
        def barrier(frame: Any, event: str, _arg: Any) -> None:
            if event == "call" and frame.f_code is worker.BackupHost._submit.__code__:
                arrived.set()
                if not release.wait(8):
                    raise TimeoutError("submission not released")

        previous = sys.getprofile()
        sys.setprofile(barrier)
        try:
            router.request_manual_run(
                router.ManualRunRequest(request_id="a" * 32, confirmed=True), request, Response(), _principal()
            )
            return "accepted"
        except SystemBackupError as exc:
            return (exc.status, exc.code)
        finally:
            sys.setprofile(previous)

    async def check() -> Any:
        host.bind_loop()
        host.start(config)
        job = asyncio.get_running_loop().run_in_executor(None, submit)
        try:
            assert await asyncio.to_thread(arrived.wait, 5)
            # Stop wins while the caller is paused after passing its availability check.
            await asyncio.wait_for(host.shutdown(), 5)
        finally:
            release.set()
            result = await asyncio.wait_for(job, 5)
            await asyncio.wait_for(host.join(), 5)
        return result

    try:
        result = asyncio.run(check())
        assert result == (409, "SYSTEM_BACKUP_UNAVAILABLE")
        assert calls == []  # no late coroutine launched behind the stop
        manual = [run for run in store.list_runs(page=1, limit=10).items if run.origin == "manual"]
        assert len(manual) == 1 and manual[0].status == "failed"
        # An exact replay returns the terminal outcome (200), never a fresh admission.
        replay = Response()
        body = router.request_manual_run(
            router.ManualRunRequest(request_id="a" * 32, confirmed=True), request, replay, _principal()
        )
        assert replay.status_code == 200
        assert body["status"] == "failed"
        assert body["run_id"] == manual[0].run_id
    finally:
        store.close()


def test_should_interrupt_scheduled_and_retry_claims_that_lose_admission(tmp_path: Path) -> None:
    """A scheduled first/retry claim that loses admission is interrupted, not left dangling."""
    config = _config(tmp_path)
    store = _store(config)
    calls: list[tuple[str, bool]] = []

    def runner(_config: AppConfig, run_id: str, *, stop: Any, control: Any, **_kwargs: Any) -> None:
        calls.append((run_id, stop()))

    async def scenario() -> list[tuple[Any, int, int]]:
        outcomes: list[tuple[Any, int, int]] = []
        for kind, local_date in (("first", "2026-12-13"), ("retry", "2026-12-14")):
            host = worker.BackupHost(control_factory=lambda _config: store, engine_runner=runner, grace_seconds=0.0)
            host.bind_loop()
            host.start(config)
            if kind == "first":
                run = store.claim_due(local_date=local_date, provenance=_PROVENANCE)
            else:
                prior = store.claim_due(local_date=local_date, provenance=_PROVENANCE)
                store.transition(
                    prior.run_id, to="failed", error_code="SYSTEM_BACKUP_INTERNAL", error_detail="合成失败"
                )
                run = store.claim_due_retry(local_date=local_date)
            assert run is not None
            before = store.attempts_for(local_date)
            host.stop_host()
            host._submit(run.run_id, "scheduled")
            await asyncio.wait_for(host.join(), 5.0)
            outcomes.append((store.get_run(run.run_id), before, store.attempts_for(local_date)))
        return outcomes

    try:
        outcomes = asyncio.run(scenario())
        assert calls == []  # the host itself interrupts; it never launches a worker
        assert [before for _, before, _ in outcomes] == [1, 2]
        for run, before, after in outcomes:
            assert run.status == "interrupted"
            assert run.completed_at is not None
            assert run.error_code == "SYSTEM_BACKUP_INTERRUPTED"
            assert run.error_detail == _STOPPED_DETAIL
            assert after == before  # no new attempt / retry adjustment
        # Each interruption released only its own run's owner: the single slot is free again.
        store.acquire_active_owner(control.OperationOwner(kind="full", run_id="0" * 32))
        assert store.release_active_owner("0" * 32) is True
    finally:
        store.close()


def test_should_retain_owner_when_interrupt_transition_fails_and_reconcile_on_restart(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failed interrupt transition surfaces and is left for restart reconciliation, not released."""
    config = _config(tmp_path)
    store = _store(config)
    state = {"failed_once": False}

    async def scenario() -> str:
        host = worker.BackupHost(control_factory=lambda _config: store, engine_runner=lambda *_a, **_k: None)
        host.bind_loop()
        host.start(config)
        run = store.claim_due(local_date="2026-12-13", provenance=_PROVENANCE)
        assert run is not None
        host.stop_host()
        real = store.transition

        def failing(run_id: str, *, to: str, **kwargs: Any) -> Any:
            if to == "interrupted" and not state["failed_once"]:
                state["failed_once"] = True
                raise SystemBackupError("SYSTEM_BACKUP_INTERRUPTED", "合成转换失败", 500)
            return real(run_id, to=to, **kwargs)

        monkeypatch.setattr(store, "transition", failing)
        with pytest.raises(SystemBackupError):
            await asyncio.to_thread(host._submit, run.run_id, "scheduled")
        # Owner retained: a different owner cannot be claimed (never force-released).
        with pytest.raises(SystemBackupError) as busy:
            store.acquire_active_owner(control.OperationOwner(kind="full", run_id="0" * 32))
        assert busy.value.code == "SYSTEM_BACKUP_BUSY"
        assert store.get_run(run.run_id).status == "accepted"
        return run.run_id

    try:
        run_id = asyncio.run(scenario())
        # A fresh host reconciles the still-accepted run on restart using only durable identity.
        restarted = worker.BackupHost(control_factory=lambda _config: store)
        restarted.start(config)
        reconciled = store.get_run(run_id)
        assert reconciled.status == "interrupted"
        assert reconciled.error_code == "SYSTEM_BACKUP_INTERRUPTED"
        assert store.release_active_owner(run_id) is False  # already released by the interrupt
    finally:
        store.close()


def test_should_serialize_stop_and_admission_so_admission_entered_first_wins(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Stop cannot overtake a job whose admission already holds the lock (instrumented signal)."""
    config = _config(tmp_path)
    store = _store(config)
    started = threading.Event()
    finish = threading.Event()
    exited = threading.Event()
    observed: list[bool] = []

    def runner(_config: AppConfig, run_id: str, *, stop: Any, control: Any, **_kwargs: Any) -> None:
        started.set()
        if not finish.wait(8):
            raise TimeoutError("engine not released")
        observed.append(stop())
        control.transition(
            run_id, to="interrupted", error_code="SYSTEM_BACKUP_INTERRUPTED", error_detail=_STOPPED_DETAIL
        )
        exited.set()

    host = worker.BackupHost(
        control_factory=lambda _config: store,
        engine_runner=runner,
        clock=lambda: datetime(2026, 12, 13, 1, 0, tzinfo=timezone(timedelta(hours=8))),
        grace_seconds=0.0,
    )
    lock = _InstrumentedLock()
    monkeypatch.setattr(host, "_lock", lock)
    paused = threading.Event()
    resume = threading.Event()

    def submit(run_id: str) -> None:
        def barrier(frame: Any, event: str, _arg: Any) -> None:
            if event == "call" and frame.f_code is asyncio.run_coroutine_threadsafe.__code__:
                paused.set()
                if not resume.wait(8):
                    raise TimeoutError("admission not resumed")

        previous = sys.getprofile()
        sys.setprofile(barrier)
        try:
            host.submit_manual(run_id)
        finally:
            sys.setprofile(previous)

    async def scenario() -> None:
        host.bind_loop()
        host.start(config)
        run_id = _claim_manual(store, "a" * 32)
        loop = asyncio.get_running_loop()
        admission = loop.run_in_executor(None, submit, run_id)
        assert await asyncio.to_thread(paused.wait, 5)
        stopper = loop.run_in_executor(None, host.stop_host)
        try:
            # Deterministic proof: stop_host contends for the lock held by the paused admission.
            assert await asyncio.to_thread(lock.contended.wait, 5), "stop did not contend for the host lock"
            assert host.stop.is_set() is False, "stop overtook admission while the lock was held"
        finally:
            resume.set()
            await asyncio.wait_for(asyncio.gather(admission, stopper), 5)
        assert host.stop.is_set() is True
        assert await asyncio.to_thread(started.wait, 5)  # admitted work is owned
        with pytest.raises(SystemBackupError) as refused:
            host.submit_manual("2" * 32)
        assert refused.value.code == "SYSTEM_BACKUP_UNAVAILABLE"
        shutdown = asyncio.create_task(host.shutdown())
        await asyncio.sleep(0)
        assert shutdown.done() is False and host.busy() is True
        finish.set()
        await asyncio.wait_for(shutdown, 5)
        assert exited.is_set()
        assert host.busy() is False
        assert observed == [True]
        assert store.get_run(run_id).status == "interrupted"

    try:
        asyncio.run(scenario())
    finally:
        finish.set()
        store.close()


def test_should_settle_completed_future_after_unlock_without_reentering_lock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """An already-done future settles after the lock is released (no same-thread re-entry)."""
    config = _config(tmp_path)
    store = _store(config)
    host = worker.BackupHost(control_factory=lambda _config: store, engine_runner=lambda *_a, **_k: None)
    monkeypatch.setattr(host, "_lock", _InstrumentedLock())
    ran: list[str] = []

    def stub(coro: Any, _loop: Any) -> concurrent.futures.Future:
        coro.close()
        future: concurrent.futures.Future = concurrent.futures.Future()
        future.set_result("stub")
        ran.append("scheduled")
        return future

    monkeypatch.setattr(worker.asyncio, "run_coroutine_threadsafe", stub)

    async def scenario() -> None:
        host.bind_loop()
        host.start(config)
        run_id = _claim_manual(store, "c" * 32)
        await asyncio.to_thread(host._submit, run_id, "manual")

    try:
        caplog.set_level(logging.ERROR, logger="concurrent.futures")
        asyncio.run(scenario())
        assert ran == ["scheduled"]
        assert host._job is None  # settled only after unlock; not left stale
        assert host.busy() is False
        assert "exception calling callback" not in caplog.text
    finally:
        store.close()


def test_stopped_tick_interrupts_its_claim_while_previous_worker_is_finishing(tmp_path: Path) -> None:
    config = _config(tmp_path)
    tick_started, resume_tick = threading.Event(), threading.Event()
    terminal, finish = threading.Event(), threading.Event()
    calls: list[str] = []

    def clock() -> datetime:
        # The tick has already passed the initial idle check.
        tick_started.set()
        if not resume_tick.wait(8):
            raise TimeoutError("tick not released")
        return datetime(2026, 12, 13, 2, 5, tzinfo=timezone.utc)

    def engine(_cfg: AppConfig, run_id: str, *, control: Any, **_kwargs: Any) -> None:
        calls.append(run_id)
        control.transition(run_id, to="failed", error_code="SYSTEM_BACKUP_INTERNAL", error_detail="合成失败")
        terminal.set()  # Durable owner released; the worker itself has not returned.
        if not finish.wait(8):
            raise TimeoutError("worker not released")

    host = worker.BackupHost(engine_runner=engine, clock=clock, grace_seconds=0)

    async def scenario() -> None:
        host.bind_loop()
        host.start(config)
        store = host.control()
        tick = asyncio.create_task(asyncio.to_thread(host.tick))
        try:
            assert await asyncio.to_thread(tick_started.wait, 5)
            manual = _claim_manual(store, "a" * 32)
            host.submit_manual(manual)
            assert await asyncio.to_thread(terminal.wait, 5)
            assert host.busy() and store.get_run(manual).status == "failed"
            host.stop_host()
            resume_tick.set()
            await asyncio.wait_for(tick, 5)
            due = store.get_last_due()
            assert due is not None and due.attempts == 1
            run = store.get_run(due.run_id)
            assert run.status == "interrupted" and run.error_code == "SYSTEM_BACKUP_INTERRUPTED"
            assert run.completed_at is not None
            assert calls == [manual] and host.busy()
            assert store.release_active_owner(run.run_id) is False
        finally:
            resume_tick.set()
            finish.set()
            await asyncio.gather(tick, return_exceptions=True)
            await asyncio.wait_for(host.shutdown(), 5)

    try:
        asyncio.run(scenario())
    finally:
        host.control().close()


def test_stop_interrupts_retry_without_displacing_earlier_job(tmp_path: Path) -> None:
    config = _config(tmp_path)
    terminal, release = threading.Event(), threading.Event()
    calls: list[str] = []

    def engine(_cfg: AppConfig, run_id: str, *, control: Any, **_kwargs: Any) -> None:
        calls.append(run_id)
        control.transition(run_id, to="failed", error_code="SYSTEM_BACKUP_INTERNAL", error_detail="合成失败")
        terminal.set()
        if not release.wait(8):
            raise TimeoutError("worker not released")

    host = worker.BackupHost(engine_runner=engine)

    async def scenario() -> None:
        host.bind_loop()
        host.start(config)
        store = host.control()
        day = "2026-12-13"
        first = store.claim_due(local_date=day, provenance=_PROVENANCE)
        assert first is not None
        try:
            host._submit(first.run_id, first.origin)
            assert await asyncio.to_thread(terminal.wait, 5)
            earlier = host._job
            assert earlier is not None and host.busy()
            retry = store.claim_due_retry(local_date=day)
            assert retry is not None
            host.stop_host()
            host._submit(retry.run_id, retry.origin)
            result = store.get_run(retry.run_id)
            assert result.status == "interrupted" and result.error_code == "SYSTEM_BACKUP_INTERRUPTED"
            assert result.error_detail == _STOPPED_DETAIL and store.attempts_for(day) == 2
            assert store.release_active_owner(retry.run_id) is False
            assert host._job is earlier and calls == [first.run_id]
            drain = asyncio.create_task(host.shutdown())
            await asyncio.sleep(0)
            assert not drain.done() and host.busy()
        finally:
            release.set()
            await asyncio.wait_for(host.shutdown(), 5)
        await asyncio.wait_for(drain, 5)
        assert not host.busy() and calls == [first.run_id]

    try:
        asyncio.run(scenario())
    finally:
        host.control().close()


def test_submit_keeps_busy_refusal_until_stop_wins(tmp_path: Path) -> None:
    started, finish = threading.Event(), threading.Event()

    def engine(_cfg: AppConfig, run_id: str, *, control: Any, **_kwargs: Any) -> None:
        started.set()
        if not finish.wait(8):
            raise TimeoutError("worker not released")
        control.transition(
            run_id, to="interrupted", error_code="SYSTEM_BACKUP_INTERRUPTED", error_detail=_STOPPED_DETAIL
        )

    async def scenario() -> None:
        host = worker.BackupHost(engine_runner=engine)
        host.bind_loop()
        host.start(_config(tmp_path))
        try:
            run_id = _claim_manual(host.control(), "a" * 32)
            host.submit_manual(run_id)
            assert await asyncio.to_thread(started.wait, 5)
            for expected in ("SYSTEM_BACKUP_BUSY", "SYSTEM_BACKUP_UNAVAILABLE"):
                with pytest.raises(SystemBackupError) as error:
                    host._submit(run_id, "manual")
                assert error.value.status == 409 and error.value.code == expected
                assert host.busy() and host.control().get_run(run_id).status == "accepted"
                host.stop_host()
        finally:
            finish.set()
            await asyncio.wait_for(host.shutdown(), 5)
            host.control().close()

    asyncio.run(scenario())
