"""An earlier task error must not skip the rest of ordinary application shutdown."""

from __future__ import annotations

import asyncio
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from src import background_jobs as jobs
from src.config import AppConfig
from src.services import system_backup_worker as worker
from src.services.system_backup_control import ControlStore, Principal
from tests.recovery_lifecycle_helpers import make_lifecycle_config

pytestmark = pytest.mark.integration
_LOOPS = ("recycle_bin_cleanup_task", "docx_temp_sweep_task", "quick_history_task", "system_backup_task")


async def _loop(error: Exception | None) -> None:
    if error is not None:
        raise error
    await asyncio.Event().wait()


@pytest.mark.parametrize("failed", [None, *_LOOPS])
def test_stop_joins_real_worker_before_returning_or_raising(tmp_path: Path, failed: str | None) -> None:
    entered, release, finished = threading.Event(), threading.Event(), threading.Event()
    failure = RuntimeError("synthetic loop failure")

    def engine(_cfg: AppConfig, rid: str, *, control: ControlStore, **_kwargs: Any) -> None:
        entered.set()
        if not release.wait(8):
            raise TimeoutError("manual worker not released")
        control.transition(rid, to="interrupted", error_code="SYSTEM_BACKUP_INTERRUPTED", error_detail="合成中断")
        finished.set()

    async def scenario() -> None:
        host = worker.BackupHost(engine_runner=engine)
        host.bind_loop()
        host.start(make_lifecycle_config(tmp_path / "host", backup_root=tmp_path / "sets"))
        store = host.control()
        tasks = {name: asyncio.create_task(_loop(failure if name == failed else None)) for name in _LOOPS}
        stop = threading.Event()
        app = SimpleNamespace(state=SimpleNamespace(**tasks, system_backup_host=host, quick_history_stop=stop))
        shutdown = None
        try:
            actor = Principal(user_id=1, username="synthetic-admin", auth_version=0)
            run = store.claim_manual(actor, request_id="a" * 32, input_hash="b" * 64)
            host.submit_manual(run.run_id)
            assert await asyncio.to_thread(entered.wait, 5)
            if failed:
                assert tasks[failed].done() and tasks[failed].exception() is failure
            shutdown = asyncio.create_task(jobs.stop_background_jobs(app))
            assert await asyncio.to_thread(host.stop.wait, 5)
            # Once every loop has settled, shutdown must still own the held worker.
            loops = asyncio.gather(*tasks.values(), return_exceptions=True)
            done, _ = await asyncio.wait([loops, shutdown], timeout=2, return_when=asyncio.FIRST_COMPLETED)
            assert loops in done
            assert all(task.done() for task in tasks.values())
            assert not shutdown.done() and stop.is_set() and host.busy() and not finished.is_set()
            release.set()
            outcome = (await asyncio.wait_for(asyncio.gather(shutdown, return_exceptions=True), 5))[0]
            assert outcome is (failure if failed else None)
            assert finished.is_set() and not host.busy() and store.get_run(run.run_id).status == "interrupted"
            assert app.state.system_backup_host is None and app.state.quick_history_stop is None
            assert all(getattr(app.state, key) is None for key in tasks)
        finally:
            release.set()
            for task in tasks.values():
                if not task.done():
                    task.cancel()
            await asyncio.gather(*tasks.values(), return_exceptions=True)
            if shutdown is not None:
                await asyncio.gather(shutdown, return_exceptions=True)
            await asyncio.wait_for(host.shutdown(), 5)
            store.close()

    asyncio.run(scenario())


@pytest.mark.parametrize("loop_fails", [False, True])
def test_host_failure_preserves_host_reference_and_first_exception(
    loop_fails: bool, caplog: pytest.LogCaptureFixture
) -> None:
    first = ValueError("first loop")
    second = RuntimeError("second loop")
    host_error = OSError("host shutdown")
    events: list[str] = []

    class FailingHost:
        def stop_host(self) -> None:
            events.append("stop")

        async def shutdown(self) -> None:
            events.append("shutdown")
            raise host_error

    async def scenario() -> None:
        host = FailingHost()
        state = SimpleNamespace(system_backup_host=host)
        if loop_fails:
            state.recycle_bin_cleanup_task = asyncio.create_task(_loop(first))
            state.system_backup_task = asyncio.create_task(_loop(second))
            await asyncio.gather(state.recycle_bin_cleanup_task, state.system_backup_task, return_exceptions=True)
        expected = first if loop_fails else host_error
        with pytest.raises(type(expected)) as raised:
            await jobs.stop_background_jobs(SimpleNamespace(state=state))
        assert raised.value is expected and state.system_backup_host is host
        assert events == ["stop", "shutdown"]
        errors = [r.exc_info[1] for r in caplog.records if r.exc_info]
        assert host_error in errors
        if loop_fails:
            assert second in errors

    asyncio.run(scenario())


def test_failed_scheduler_before_first_worker_still_closes_started_host(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = make_lifecycle_config(tmp_path / "host", backup_root=tmp_path / "sets")
    error = RuntimeError("synthetic clock failure")

    def clock() -> None:
        raise error

    host = worker.BackupHost(clock=clock)
    monkeypatch.setattr(jobs, "should_enable_background_jobs", lambda: True)
    monkeypatch.setattr(jobs, "backup_host_factory", lambda: host)
    monkeypatch.setattr(worker, "get_config", lambda: config)
    app = SimpleNamespace(state=SimpleNamespace())

    async def scenario() -> None:
        jobs.start_system_backup_jobs(app)
        try:
            assert jobs.system_backup_available(app)
            task = app.state.system_backup_task
            assert (await asyncio.wait_for(asyncio.gather(task, return_exceptions=True), 5))[0] is error
            with pytest.raises(RuntimeError) as raised:
                await jobs.stop_background_jobs(app)
            assert raised.value is error
            assert app.state.system_backup_task is None and app.state.system_backup_host is None
            assert not jobs.system_backup_available(app)
        finally:
            await host.shutdown()
            host.control().close()

    asyncio.run(scenario())


@pytest.mark.parametrize("prior_error", [False, True])
def test_cancelling_host_wait_does_not_replace_a_prior_loop_error(prior_error: bool) -> None:
    failure = RuntimeError("earlier scheduler failure")

    async def scenario() -> None:
        waiting, release = asyncio.Event(), asyncio.Event()

        class Host:
            def stop_host(self) -> None:
                return None

            async def shutdown(self) -> None:
                waiting.set()
                await release.wait()

        host = Host()
        state = SimpleNamespace(system_backup_host=host)
        if prior_error:
            state.system_backup_task = asyncio.create_task(_loop(failure))
            await asyncio.gather(state.system_backup_task, return_exceptions=True)
        stop = asyncio.create_task(jobs.stop_background_jobs(SimpleNamespace(state=state)))
        try:
            await asyncio.wait_for(waiting.wait(), 3)
            stop.cancel()
            await asyncio.sleep(0)
            if prior_error:
                assert not stop.done()
                stop.cancel()
                release.set()
                with pytest.raises(RuntimeError) as raised:
                    await asyncio.wait_for(stop, 3)
                assert raised.value is failure
            else:
                with pytest.raises(asyncio.CancelledError):
                    await asyncio.wait_for(stop, 3)
            assert state.system_backup_host is host
        finally:
            release.set()
            await asyncio.gather(stop, return_exceptions=True)

    asyncio.run(scenario())


def test_lifespan_keeps_lock_on_cancel_during_failed_loop_shutdown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import main
    from src.services import system_recovery_bootstrap as bootstrap
    from tests.recovery_lifecycle_helpers import initialize_installation

    config = make_lifecycle_config(tmp_path / "install")
    initialize_installation(config)
    entered, release = threading.Event(), threading.Event()
    failure = RuntimeError("synthetic scheduler failure")
    app = SimpleNamespace(state=SimpleNamespace())
    cleaned = []
    monkeypatch.setattr(main, "get_config", lambda: config)
    monkeypatch.setattr(main.config_module, "get_config", lambda: config)
    monkeypatch.setattr(main, "init_db", lambda: None)
    monkeypatch.setattr(main.DocxScreenshotService, "log_render_backend_status", lambda: None)
    monkeypatch.setattr(main.DocxScreenshotService, "cleanup_old_caches", lambda **kw: cleaned.append(True))
    monkeypatch.setattr(jobs, "start_background_jobs", lambda app: None)

    def engine(_cfg: AppConfig, rid: str, *, control: ControlStore, **_kwargs: Any) -> None:
        entered.set()
        if not release.wait(8):
            raise TimeoutError("backup not released")
        control.transition(rid, to="interrupted", error_code="SYSTEM_BACKUP_INTERRUPTED", error_detail="合成中断")

    host = worker.BackupHost(engine_runner=engine)

    async def serve() -> None:
        async with main.lifespan(app):
            assert app.state.recovery_session.mode == "normal"
            host.bind_loop()
            host.start(config)
            app.state.system_backup_host = host
            app.state.system_backup_task = asyncio.create_task(_loop(failure))
            actor = Principal(user_id=1, username="synthetic-admin", auth_version=0)
            run = host.control().claim_manual(actor, request_id="c" * 32, input_hash="d" * 64)
            host.submit_manual(run.run_id)
            assert await asyncio.to_thread(entered.wait, 4)
            assert app.state.system_backup_task.exception() is failure

    async def scenario() -> None:
        lifespan = asyncio.create_task(serve())
        try:
            assert await asyncio.to_thread(host.stop.wait, 5)
            session = app.state.recovery_session
            assert host.busy() and not lifespan.done()
            lifespan.cancel()
            await asyncio.wait([lifespan], timeout=0.1)
            assert host.busy()
            assert session.lock is not None
            with pytest.raises(bootstrap.ProcessLockBusy):
                bootstrap.acquire_process_lock(config.db_path)
            assert not lifespan.done()
            release.set()
            await asyncio.wait_for(lifespan, 5)
            assert not host.busy() and cleaned == []
            assert session.controller.snapshot().public_code == "recovery_blocked"
            assert session.shutdown().retained_reason == "shutdown_incomplete"
            with pytest.raises(bootstrap.ProcessLockBusy):
                bootstrap.acquire_process_lock(config.db_path)
        finally:
            release.set()
            await asyncio.gather(lifespan, return_exceptions=True)
            await asyncio.wait_for(host.shutdown(), 5)
            host.control().close()
            # As in the bootstrap suite, release only the captured synthetic installation after join.
            session = app.state.recovery_session
            session.close_recovery_auth_binding()
            if session.provider is not None:
                session.provider.close()
            if session._registration is not None:
                session._registration.close()
            if session.lock is not None:
                session.lock.release()

    asyncio.run(scenario())


class _HeldBackup(worker.BackupHost):
    """Observe the actual join boundary without replacing its wait or the scheduler."""

    def __init__(self) -> None:
        self.entered = threading.Event()
        self.release = threading.Event()
        self.finished = threading.Event()
        self.joining = asyncio.Event()
        super().__init__(engine_runner=self.capture)

    def capture(self, _config: AppConfig, run_id: str, *, control: ControlStore, **_kwargs: Any) -> None:
        self.entered.set()
        if not self.release.wait(8):
            raise TimeoutError("held backup was not released")
        control.transition(run_id, to="interrupted", error_code="SYSTEM_BACKUP_INTERRUPTED", error_detail="合成中断")
        self.finished.set()

    async def join(self) -> None:
        self.joining.set()
        await super().join()

    def start_manual(self) -> str:
        actor = Principal(user_id=1, username="synthetic-admin", auth_version=0)
        run = self.control().claim_manual(actor, request_id="e" * 32, input_hash="f" * 64)
        self.submit_manual(run.run_id)
        return run.run_id


def _release_test_installation(session: Any) -> None:
    # Only called after the real host has joined; a cancelled stop keeps these until process exit.
    if session.lock is None:
        return
    session.close_recovery_auth_binding()
    if session.provider is not None:
        session.provider.close()
    if session._registration is not None:
        session._registration.close()
    session.lock.release()


@pytest.mark.parametrize("cancel_at", ["never", "serving", "join", "both"])
def test_lifespan_retains_lock_only_if_worker_stop_is_interrupted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cancel_at: str
) -> None:
    import main
    from src.services import system_recovery_bootstrap as bootstrap
    from tests.recovery_lifecycle_helpers import initialize_installation

    config = make_lifecycle_config(tmp_path / "install")
    initialize_installation(config)
    host = _HeldBackup()
    app = SimpleNamespace(state=SimpleNamespace())
    ready, leave = asyncio.Event(), asyncio.Event()
    cleaned: list[bool] = []
    interrupted = cancel_at in {"join", "both"}

    def cleanup(**_kwargs: Any) -> dict[str, int]:
        cleaned.append(host.finished.is_set())
        return {"deleted_count": 0, "freed_bytes": 0}

    monkeypatch.setattr(main, "get_config", lambda: config)
    monkeypatch.setattr(main.config_module, "get_config", lambda: config)
    monkeypatch.setattr(main, "init_db", lambda: None)
    monkeypatch.setattr(main.DocxScreenshotService, "log_render_backend_status", lambda: None)
    monkeypatch.setattr(main.DocxScreenshotService, "cleanup_old_caches", cleanup)
    monkeypatch.setattr(jobs, "start_background_jobs", jobs.start_system_backup_jobs)
    monkeypatch.setattr(jobs, "should_enable_background_jobs", lambda: True)
    monkeypatch.setattr(jobs, "backup_host_factory", lambda: host)
    monkeypatch.setattr(worker, "get_config", lambda: config)

    async def serve() -> None:
        async with main.lifespan(app):
            assert app.state.recovery_session.mode == "normal"
            app.state.run_id = host.start_manual()
            assert await asyncio.to_thread(host.entered.wait, 4)
            assert not app.state.system_backup_task.done()
            ready.set()
            await leave.wait()

    def assert_exclusive() -> None:
        assert app.state.recovery_session.lock is not None
        with pytest.raises(bootstrap.ProcessLockBusy):
            bootstrap.acquire_process_lock(config.db_path)

    async def scenario() -> None:
        task = asyncio.create_task(serve())
        try:
            await asyncio.wait_for(ready.wait(), 5)
            session = app.state.recovery_session
            assert_exclusive()
            if cancel_at in {"serving", "both"}:
                task.cancel()
            else:
                leave.set()
            await asyncio.wait_for(host.joining.wait(), 5)
            assert app.state.system_backup_task is None and host.busy() and not task.done()
            if interrupted:
                task.cancel()
                done, _ = await asyncio.wait([task], timeout=3)
                assert task in done and task.cancelled()
            assert host.busy() and not host.finished.is_set() and not cleaned
            assert_exclusive()
            host.release.set()
            result = (await asyncio.wait_for(asyncio.gather(task, return_exceptions=True), 5))[0]
            assert result is None if cancel_at == "never" else isinstance(result, asyncio.CancelledError)
            await asyncio.wait_for(host.join(), 5)
            assert host.finished.is_set() and host.control().get_run(app.state.run_id).status == "interrupted"
            if interrupted:
                assert not cleaned and session.controller.snapshot().public_code == "recovery_blocked"
                assert session.shutdown().retained_reason == "shutdown_incomplete"
                assert_exclusive()
            else:
                assert cleaned == [True] and session.lock is None
                bootstrap.acquire_process_lock(config.db_path).release()
        finally:
            host.release.set()
            leave.set()
            await asyncio.gather(task, return_exceptions=True)
            await asyncio.wait_for(host.shutdown(), 5)
            host.control().close()
            _release_test_installation(app.state.recovery_session)

    asyncio.run(scenario())


def _install_skipped_seams(
    monkeypatch: pytest.MonkeyPatch,
    main: Any,
    config: AppConfig,
    host: _HeldBackup,
    cleaned: list[bool],
    *,
    enabled: bool,
) -> None:
    """Real lifespan/controller/start_background_jobs/adapter/scheduler; only three unrelated loops inert."""
    monkeypatch.setattr(main, "get_config", lambda: config)
    monkeypatch.setattr(main.config_module, "get_config", lambda: config)
    monkeypatch.setattr(main, "init_db", lambda: None)
    monkeypatch.setattr(main.DocxScreenshotService, "log_render_backend_status", lambda: None)

    def cleanup(**_kwargs: Any) -> dict[str, int]:
        cleaned.append(True)
        return {"deleted_count": 0, "freed_bytes": 0}

    monkeypatch.setattr(main.DocxScreenshotService, "cleanup_old_caches", cleanup)
    monkeypatch.setattr(jobs, "should_enable_background_jobs", lambda: enabled)
    monkeypatch.setattr(jobs, "backup_host_factory", lambda: host)
    monkeypatch.setattr(worker, "get_config", lambda: config)

    async def inert_loop(*_args: Any, **_kwargs: Any) -> None:
        await asyncio.Event().wait()

    monkeypatch.setattr(jobs, "_recycle_bin_cleanup_loop", inert_loop)
    monkeypatch.setattr(jobs, "_docx_temp_sweep_loop", inert_loop)
    monkeypatch.setattr(jobs, "_quick_history_loop", inert_loop)


def _os_lock_busy(config: AppConfig) -> bool:
    """True when a fresh child cannot take the exclusive lock (the parent still owns it)."""
    import subprocess
    import sys

    from src.services import system_recovery_bootstrap as bootstrap

    lock_path = Path(config.db_path).parent / bootstrap.LOCK_NAME
    probe = (
        "import fcntl, os, sys\n"
        "fd = os.open(sys.argv[1], os.O_RDWR | os.O_NOFOLLOW)\n"
        "try:\n"
        "    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)\n"
        "except BlockingIOError:\n"
        "    sys.exit(17)\n"
        "finally:\n"
        "    os.close(fd)\n"
    )
    proc = subprocess.run(
        [sys.executable, "-I", "-B", "-c", probe, str(lock_path)],
        cwd=str(lock_path.parent),
        env={},
        timeout=5,
        check=False,
        capture_output=True,
    )
    assert proc.returncode in (0, 17), proc.stderr
    return proc.returncode == 17


async def _assert_retained_after_join(
    host: _HeldBackup, session: Any, app: Any, config: AppConfig, cleaned: list[bool], *, held: bool
) -> None:
    """Skipped stop kept the OS lock; releasing and joining the worker must not free it."""
    assert _os_lock_busy(config)
    assert not host.joining.is_set()
    assert cleaned == []
    assert app.state.system_backup_host is host
    assert host.busy() == held
    assert session.controller.snapshot().public_code == "recovery_blocked"
    host.release.set()
    await asyncio.wait_for(jobs.stop_background_jobs(app), 5)
    assert not host.busy() and app.state.system_backup_host is None
    if held:
        assert host.finished.is_set()
    assert _os_lock_busy(config)
    assert session.shutdown().retained_reason == "shutdown_incomplete"


@pytest.mark.parametrize("mode", ["held_normal_exit", "held_cancelled_serving", "idle_host", "no_host", "host_joined"])
def test_lifespan_skipped_stop_keeps_lock_only_while_a_backup_host_survives(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    import main
    from tests.recovery_lifecycle_helpers import initialize_installation

    config = make_lifecycle_config(tmp_path / "install")
    initialize_installation(config)
    host = _HeldBackup()
    app = SimpleNamespace(state=SimpleNamespace())
    ready, leave = asyncio.Event(), asyncio.Event()
    cleaned: list[bool] = []
    retained = mode in {"held_normal_exit", "held_cancelled_serving", "idle_host"}
    _install_skipped_seams(monkeypatch, main, config, host, cleaned, enabled=mode != "no_host")

    async def serve() -> None:
        async with main.lifespan(app):
            session = app.state.recovery_session
            assert session.mode == "normal"
            if mode in {"held_normal_exit", "held_cancelled_serving"}:
                app.state.run_id = host.start_manual()
                assert await asyncio.to_thread(host.entered.wait, 4)
            elif mode == "host_joined":
                host.start_manual()
                assert await asyncio.to_thread(host.entered.wait, 4)
                host.release.set()
                await jobs.stop_background_jobs(app)
                assert app.state.system_backup_host is None
                assert host.finished.is_set() and not host.busy()
                session.controller.mark_blocked()
            elif mode == "no_host":
                assert getattr(app.state, "system_backup_host", None) is None
                session.controller.mark_blocked()
            ready.set()
            await leave.wait()

    async def scenario() -> None:
        task = asyncio.create_task(serve())
        try:
            await asyncio.wait_for(ready.wait(), 5)
            session = app.state.recovery_session
            if retained:
                result = await session.controller.drain_for_maintenance(timeout=2)
                assert not result.drained and result.reason_code == "adapter_unadapted"
                assert result.unadapted_backends == ("system_backup",)
                assert result.remaining_tickets == (0 if mode == "idle_host" else 1)
                assert host.busy() == (mode != "idle_host")
                if mode == "held_cancelled_serving":
                    task.cancel()
                    done, _ = await asyncio.wait([task], timeout=3)
                    assert task in done and task.cancelled()
                else:
                    leave.set()
                    assert (await asyncio.wait_for(asyncio.gather(task, return_exceptions=True), 5))[0] is None
                await _assert_retained_after_join(host, session, app, config, cleaned, held=mode != "idle_host")
            else:
                leave.set()
                assert (await asyncio.wait_for(asyncio.gather(task, return_exceptions=True), 5))[0] is None
                assert cleaned == [] and session.lock is None
                assert session.shutdown().closed
                assert not _os_lock_busy(config)
        finally:
            host.release.set()
            leave.set()
            await asyncio.gather(task, return_exceptions=True)
            await asyncio.wait_for(jobs.stop_background_jobs(app), 5)
            if mode != "no_host":
                host.control().close()
            _release_test_installation(app.state.recovery_session)

    asyncio.run(scenario())
