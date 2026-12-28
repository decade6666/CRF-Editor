"""J0 regression tests: BackupHost.join must not cancel or orphan an owned backup job."""

from __future__ import annotations

import asyncio
import contextlib
import gc
import logging
import threading
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from src.config import AppConfig, DatabaseConfig, StorageConfig
from src.services import system_backup_control as control
from src.services import system_backup_worker as worker
from src.services.system_backup_errors import SystemBackupError

pytestmark = pytest.mark.integration


class HeldEngine:
    """Synthetic engine held on an explicit event, always released by test cleanup."""

    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.started = threading.Event()
        self.release = threading.Event()
        self.finished = threading.Event()
        self.stop_observed: list[bool] = []

    def __call__(
        self,
        _config: AppConfig,
        run_id: str,
        *,
        stop: Callable[[], bool],
        control: control.ControlStore,
        **_kwargs: Any,
    ) -> Any:
        self.started.set()
        try:
            self.release.wait(10.0)
            self.stop_observed.append(stop())
            if self.fail:
                raise RuntimeError("synthetic worker failure")
            for phase in ("capturing", "rendering", "verifying"):
                control.transition(run_id, to=phase)
            control.transition(run_id, to="publishing", set_id="c" * 32)
            control.transition(run_id, to="complete", set_id="c" * 32)
            return type("Descriptor", (), {"set_id": "c" * 32})()
        finally:
            self.finished.set()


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


def _claimed(store: control.ControlStore) -> str:
    claim = store.claim_manual(
        control.Principal(user_id=1, username="admin", auth_version=0),
        request_id="a" * 32,
        input_hash="b" * 64,
    )
    return claim.run_id


def _host(config: AppConfig, store: control.ControlStore, engine: HeldEngine) -> worker.BackupHost:
    return worker.BackupHost(
        control_factory=lambda _config: store,
        engine_runner=engine,
        clock=lambda: datetime(2026, 12, 13, 1, 0, tzinfo=timezone(timedelta(hours=8))),
        grace_seconds=0.0,
    )


async def _release_and_shutdown(host: worker.BackupHost, engine: HeldEngine) -> None:
    engine.release.set()
    if engine.started.is_set():
        await asyncio.to_thread(engine.finished.wait, 5.0)
    await asyncio.wait_for(host.shutdown(), 5.0)


async def _await_tasks_settled(tasks: list[asyncio.Task[None]]) -> None:
    for task in tasks:
        if not task.done():
            task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task


async def _scenario_bare_join_timeout(config: AppConfig, store: control.ControlStore, engine: HeldEngine) -> None:
    host = _host(config, store, engine)
    host.bind_loop()
    host.start(config)
    run_id = _claimed(store)
    tasks: list[asyncio.Task[None]] = []
    try:
        host.submit_manual(run_id)
        assert await asyncio.to_thread(engine.started.wait, 5.0)
        with pytest.raises(asyncio.TimeoutError):
            await asyncio.wait_for(host.join(), 0.25)
        assert host.busy() is True
        assert host.stop.is_set() is False
        assert host.available() is True
        with pytest.raises(SystemBackupError) as busy:
            host.submit_manual(run_id)
        assert busy.value.code == "SYSTEM_BACKUP_BUSY"
        next_join = asyncio.create_task(host.join())
        tasks.append(next_join)
        await asyncio.sleep(0.05)
        assert next_join.done() is False
        assert host.busy() is True
        engine.release.set()
        await asyncio.wait_for(next_join, 5.0)
        await asyncio.to_thread(engine.finished.wait, 5.0)
        assert host.busy() is False
        assert store.get_run(run_id).status == "complete"
        assert engine.stop_observed == [False]
    finally:
        await _release_and_shutdown(host, engine)
        await _await_tasks_settled(tasks)


async def _scenario_explicit_waiter_cancellation(
    config: AppConfig, store: control.ControlStore, engine: HeldEngine
) -> None:
    host = _host(config, store, engine)
    host.bind_loop()
    host.start(config)
    run_id = _claimed(store)
    tasks: list[asyncio.Task[None]] = []
    try:
        host.submit_manual(run_id)
        assert await asyncio.to_thread(engine.started.wait, 5.0)
        first = asyncio.create_task(host.join())
        second = asyncio.create_task(host.join())
        tasks.extend([first, second])
        await asyncio.sleep(0.05)
        assert first.done() is False
        assert second.done() is False
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        await asyncio.sleep(0.05)
        assert second.done() is False
        assert host.busy() is True
        assert host.stop.is_set() is False
        assert host.available() is True
        engine.release.set()
        await asyncio.wait_for(second, 5.0)
        await asyncio.to_thread(engine.finished.wait, 5.0)
        assert host.busy() is False
        assert store.get_run(run_id).status == "complete"
        assert engine.stop_observed == [False]
    finally:
        await _release_and_shutdown(host, engine)
        await _await_tasks_settled(tasks)


async def _scenario_shutdown_timeout(config: AppConfig, store: control.ControlStore, engine: HeldEngine) -> None:
    host = _host(config, store, engine)
    host.bind_loop()
    host.start(config)
    run_id = _claimed(store)
    tasks: list[asyncio.Task[None]] = []
    try:
        host.submit_manual(run_id)
        assert await asyncio.to_thread(engine.started.wait, 5.0)
        with pytest.raises(asyncio.TimeoutError):
            await asyncio.wait_for(host.shutdown(), 0.25)
        assert host.stop.is_set() is True
        assert host.busy() is True
        assert host.available() is False
        next_shutdown = asyncio.create_task(host.shutdown())
        tasks.append(next_shutdown)
        await asyncio.sleep(0.05)
        assert next_shutdown.done() is False
        assert host.busy() is True
        engine.release.set()
        await asyncio.wait_for(next_shutdown, 5.0)
        await asyncio.to_thread(engine.finished.wait, 5.0)
        assert host.busy() is False
        assert store.get_run(run_id).status == "complete"
        assert engine.stop_observed == [True]
    finally:
        await _release_and_shutdown(host, engine)
        await _await_tasks_settled(tasks)


async def _scenario_abandoned_waiter_failure(
    config: AppConfig,
    store: control.ControlStore,
    engine: HeldEngine,
    loop_errors: list[dict[str, Any]],
) -> None:
    host = _host(config, store, engine)
    host.bind_loop()
    host.start(config)
    run_id = _claimed(store)
    loop = asyncio.get_running_loop()
    previous_handler = loop.get_exception_handler()

    def record_loop_error(_loop: asyncio.AbstractEventLoop, context: dict[str, Any]) -> None:
        loop_errors.append(context)

    loop.set_exception_handler(record_loop_error)
    try:
        host.submit_manual(run_id)
        assert await asyncio.to_thread(engine.started.wait, 5.0)
        with pytest.raises(asyncio.TimeoutError):
            await asyncio.wait_for(host.join(), 0.25)
        assert host.busy() is True
        assert host.stop.is_set() is False
        assert host.available() is True
        engine.release.set()
        assert await asyncio.to_thread(engine.finished.wait, 5.0)
        deadline = loop.time() + 5.0
        while host._job is not None:
            if loop.time() > deadline:
                raise AssertionError("failed job was not settled")
            await asyncio.sleep(0.01)
        assert host.busy() is False
        assert store.get_run(run_id).status == "accepted"
        gc.collect()
        for _ in range(5):
            await asyncio.sleep(0)
        gc.collect()
        assert loop_errors == []
    finally:
        try:
            await _release_and_shutdown(host, engine)
        finally:
            loop.set_exception_handler(previous_handler)


async def _scenario_idle_join(config: AppConfig, store: control.ControlStore) -> None:
    host = _host(config, store, HeldEngine())
    host.bind_loop()
    host.start(config)
    await asyncio.wait_for(host.join(), 5.0)
    await asyncio.wait_for(host.join(), 5.0)
    assert host.busy() is False


async def _scenario_ordinary_completion(config: AppConfig, store: control.ControlStore, engine: HeldEngine) -> None:
    host = _host(config, store, engine)
    host.bind_loop()
    host.start(config)
    run_id = _claimed(store)
    tasks: list[asyncio.Task[None]] = []
    try:
        host.submit_manual(run_id)
        assert await asyncio.to_thread(engine.started.wait, 5.0)
        join_task = asyncio.create_task(host.join())
        tasks.append(join_task)
        await asyncio.sleep(0.05)
        assert join_task.done() is False
        assert host.busy() is True
        engine.release.set()
        await asyncio.wait_for(join_task, 5.0)
        await asyncio.to_thread(engine.finished.wait, 5.0)
        assert host.busy() is False
        assert store.get_run(run_id).status == "complete"
        assert engine.stop_observed == [False]
        await asyncio.wait_for(host.join(), 5.0)
        await asyncio.wait_for(host.join(), 5.0)
        assert host.busy() is False
    finally:
        await _release_and_shutdown(host, engine)
        await _await_tasks_settled(tasks)


def test_should_keep_job_owned_when_bare_join_times_out(tmp_path: Path) -> None:
    config = _config(tmp_path)
    store = _store(config)
    engine = HeldEngine()
    try:
        asyncio.run(_scenario_bare_join_timeout(config, store, engine))
    finally:
        store.close()


def test_should_propagate_explicit_join_cancellation_without_cancelling_waiter_or_job(tmp_path: Path) -> None:
    config = _config(tmp_path)
    store = _store(config)
    engine = HeldEngine()
    try:
        asyncio.run(_scenario_explicit_waiter_cancellation(config, store, engine))
    finally:
        store.close()


def test_should_keep_job_busy_after_shutdown_timeout_and_wait_on_next_shutdown(tmp_path: Path) -> None:
    config = _config(tmp_path)
    store = _store(config)
    engine = HeldEngine()
    try:
        asyncio.run(_scenario_shutdown_timeout(config, store, engine))
    finally:
        store.close()


def test_should_retain_failed_job_ownership_and_avoid_unhandled_future_error_after_abandoned_waiter(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.WARNING, logger="src.services.system_backup_worker")
    config = _config(tmp_path)
    store = _store(config)
    engine = HeldEngine(fail=True)
    loop_errors: list[dict[str, Any]] = []
    try:
        asyncio.run(_scenario_abandoned_waiter_failure(config, store, engine, loop_errors))
    finally:
        store.close()
    assert loop_errors == []
    assert "备份任务执行失败" in caplog.text


def test_should_return_immediately_from_join_without_a_job(tmp_path: Path) -> None:
    config = _config(tmp_path)
    store = _store(config)
    try:
        asyncio.run(_scenario_idle_join(config, store))
    finally:
        store.close()


def test_should_wait_for_ordinary_completion_and_allow_repeated_join(tmp_path: Path) -> None:
    config = _config(tmp_path)
    store = _store(config)
    engine = HeldEngine()
    try:
        asyncio.run(_scenario_ordinary_completion(config, store, engine))
    finally:
        store.close()
