"""Scheduled work must not orphan the shared operation slot during a manual backup."""

from __future__ import annotations

import asyncio
import threading
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest

from src.config import AppConfig
from src.services import system_backup_control as control
from src.services.system_backup_errors import SYSTEM_BACKUP_BUSY, SYSTEM_BACKUP_INTERNAL, SystemBackupError
from src.services.system_backup_worker import BackupHost
from tests.recovery_lifecycle_helpers import make_lifecycle_config

pytestmark = pytest.mark.integration
_DAY = "2026-12-13"
_NOW = datetime(2026, 12, 13, 6, tzinfo=timezone.utc)
_PROVENANCE = control.DueProvenance(zone="UTC", offset_minutes=0, time="02:00")


def _manual(store: control.ControlStore, key: str) -> str:
    actor = control.Principal(user_id=1, username="synthetic-admin", auth_version=0)
    return store.claim_manual(actor, request_id=key * 32, input_hash="c" * 64).run_id


def _due(store: control.ControlStore, previous: int) -> str:
    if previous:
        run = store.claim_due_retry(local_date=_DAY)
    else:
        run = store.claim_due(local_date=_DAY, provenance=_PROVENANCE)
    assert run is not None
    return run.run_id


def _fail(store: control.ControlStore, run_id: str) -> None:
    store.transition(run_id, to="failed", error_code=SYSTEM_BACKUP_INTERNAL, error_detail="合成失败")


@pytest.fixture
def config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AppConfig:
    monkeypatch.setattr(control, "_now", lambda: f"{_DAY}T02:00:00Z")
    return make_lifecycle_config(tmp_path / "host", backup_root=tmp_path / "backups")


@asynccontextmanager
async def _running(config: AppConfig, engine: Callable[..., Any]) -> AsyncIterator[BackupHost]:
    host = BackupHost(engine_runner=engine, clock=lambda: _NOW, now_utc=lambda: _NOW, grace_seconds=0)
    host.bind_loop()
    host.start(config)
    try:
        yield host
    finally:
        await asyncio.wait_for(host.shutdown(), 5)
        host.control().close()


@pytest.mark.parametrize("previous", [0, 1])
def test_busy_before_claim_defers_without_charging_an_attempt(config: AppConfig, previous: int) -> None:
    calls: list[str] = []

    def engine(_config: AppConfig, run_id: str, *, control: control.ControlStore, **_kwargs: Any) -> None:
        calls.append(run_id)
        _fail(control, run_id)

    async def scenario() -> None:
        async with _running(config, engine) as host:
            store = host.control()
            if previous:
                _fail(store, _due(store, 0))
            # The manual route has claimed the slot but has not yet submitted the job.
            manual = _manual(store, "a")
            before = store.get_last_due()
            await asyncio.to_thread(host.tick)
            assert store.get_last_due() == before
            assert store.list_runs(page=1, limit=10).total == previous + 1
            assert store.get_run(manual).status == "accepted" and not calls
            with pytest.raises(SystemBackupError) as busy:
                _manual(store, "b")
            assert busy.value.code == SYSTEM_BACKUP_BUSY
            _fail(store, manual)
            await asyncio.to_thread(host.tick)
            await asyncio.wait_for(host.join(), 5)
            due = store.get_last_due()
            assert due is not None and due.attempts == previous + 1
            assert calls == [due.run_id]

    asyncio.run(scenario())


def _finishing_engine(terminal: threading.Event, release: threading.Event, calls: list[str]) -> Callable[..., None]:
    def engine(_config: AppConfig, run_id: str, *, control: control.ControlStore, **_kwargs: Any) -> None:
        calls.append(run_id)
        _fail(control, run_id)
        terminal.set()
        if not release.wait(8):
            raise TimeoutError("manual tail not released")

    return engine


@pytest.mark.parametrize("previous", [0, 1, 2])
def test_claim_losing_to_a_finishing_job_is_interrupted_once(config: AppConfig, previous: int) -> None:
    terminal, release = threading.Event(), threading.Event()
    calls: list[str] = []
    engine = _finishing_engine(terminal, release, calls)

    async def scenario() -> None:
        async with _running(config, engine) as host:
            store = host.control()
            for attempt in range(previous):
                _fail(store, _due(store, attempt))
            original = _manual(store, "a")
            host.submit_manual(original)
            try:
                assert await asyncio.to_thread(terminal.wait, 5)
                assert host.busy() and not host.stop.is_set()
                claimed = _due(store, previous)
                await asyncio.to_thread(host._submit, claimed, "scheduled")
                run = store.get_run(claimed)
                assert run.status == "interrupted" and run.error_code == "SYSTEM_BACKUP_INTERRUPTED"
                assert run.completed_at is not None and run.capture_started_at is None
                assert run.error_detail == "已有备份任务仍在收尾，本次计划备份未启动"
                assert store.attempts_for(_DAY) == previous + 1
                assert host.busy() and calls == [original]
                assert store.get_run(original).status == "failed"
            finally:
                release.set()
            await asyncio.wait_for(host.join(), 5)
            if previous == 2:
                await asyncio.to_thread(host.tick)
                assert store.attempts_for(_DAY) == 3 and store.list_runs(page=1, limit=10).total == 4
            later = _manual(store, "b")
            host.submit_manual(later)
            await asyncio.wait_for(host.join(), 5)
            assert calls == [original, later]

    asyncio.run(scenario())


def test_failed_interruption_keeps_its_owner_until_reconciliation(
    config: AppConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    terminal, release = threading.Event(), threading.Event()
    failure = SystemBackupError(SYSTEM_BACKUP_BUSY, "合成写入失败", 409)

    engine = _finishing_engine(terminal, release, [])

    async def scenario() -> None:
        async with _running(config, engine) as host:
            store = host.control()
            host.submit_manual(_manual(store, "a"))
            try:
                assert await asyncio.to_thread(terminal.wait, 5)
                claimed = _due(store, 0)

                def reject(run_id: str, *, to: str, **_kwargs: Any) -> None:
                    assert run_id == claimed and to == "interrupted"
                    assert not host._lock.locked()
                    raise failure

                with monkeypatch.context() as patch:
                    patch.setattr(store, "transition", reject)
                    with pytest.raises(SystemBackupError) as error:
                        host._submit(claimed, "scheduled")
                    assert error.value is failure
                assert store.get_run(claimed).status == "accepted"
                with pytest.raises(SystemBackupError) as busy:
                    _manual(store, "b")
                assert busy.value.code == SYSTEM_BACKUP_BUSY
            finally:
                release.set()
        async with _running(config, engine) as restarted:
            store = restarted.control()
            assert store.get_run(claimed).status == "interrupted"
            _fail(store, _manual(store, "b"))

    asyncio.run(scenario())


def test_same_scheduled_job_cannot_interrupt_itself(config: AppConfig) -> None:
    entered, release = threading.Event(), threading.Event()

    def engine(_config: AppConfig, run_id: str, *, control: control.ControlStore, **_kwargs: Any) -> None:
        entered.set()
        if not release.wait(8):
            raise TimeoutError("scheduled worker not released")
        _fail(control, run_id)

    async def scenario() -> None:
        async with _running(config, engine) as host:
            store = host.control()
            run_id = _due(store, 0)
            host._submit(run_id, "scheduled")
            try:
                assert await asyncio.to_thread(entered.wait, 5)
                with pytest.raises(SystemBackupError) as busy:
                    host._submit(run_id, "scheduled")
                assert busy.value.code == SYSTEM_BACKUP_BUSY
                assert store.get_run(run_id).status == "accepted" and host.busy()
            finally:
                release.set()
            await asyncio.wait_for(host.join(), 5)
            assert store.get_run(run_id).status == "failed"

    asyncio.run(scenario())


@pytest.mark.parametrize("previous", [0, 1])
def test_nonbusy_claim_error_propagates(config: AppConfig, previous: int, monkeypatch: pytest.MonkeyPatch) -> None:
    failure = SystemBackupError(SYSTEM_BACKUP_INTERNAL, "合成异常", 500)

    def reject(**_kwargs: Any) -> None:
        raise failure

    async def scenario() -> None:
        async with _running(config, reject) as host:
            store = host.control()
            if previous:
                _fail(store, _due(store, 0))
            monkeypatch.setattr(store, "claim_due_retry" if previous else "claim_due", reject)
            with pytest.raises(SystemBackupError) as error:
                host.tick()
            assert error.value is failure and store.attempts_for(_DAY) == previous
            assert not host.busy()

    asyncio.run(scenario())
