"""Engine sentinel, typed drain adapters and background ownership tests for C8 slice B."""

from __future__ import annotations

import asyncio
import json
import os
import threading
from types import SimpleNamespace
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from src import background_jobs
from src.services import system_maintenance as maintenance
from src.services import system_recovery_bootstrap as bootstrap
from tests.recovery_lifecycle_helpers import (
    create_accepted_request,
    initialize_installation,
    isolated_engine,
    make_lifecycle_config,
    open_raw_sqlite_handle,
    prepare_private_dir,
)


class _FakeAdapter:
    def __init__(self, name: str = "fake", *, result: Any = None, error: Exception | None = None) -> None:
        self.name = name
        self.calls: list[float] = []
        self.admission_snapshots: list[maintenance.MaintenanceSnapshot] = []
        self._result = result
        self._error = error

    async def stop_and_drain(self, timeout: float) -> maintenance.AdapterDrainResult:
        self.calls.append(timeout)
        controller = maintenance.active_controller()
        if controller is not None:
            self.admission_snapshots.append(controller.snapshot())
        if self._error is not None:
            raise self._error
        if self._result is not None:
            return self._result
        return maintenance.AdapterDrainResult(backend=self.name, drained=True)


class _FailingAdapter(_FakeAdapter):
    def __init__(self, name: str = "failing") -> None:
        super().__init__(name=name, error=RuntimeError("synthetic adapter failure"))


class _FakeBackupHost:
    def __init__(self) -> None:
        self.stop = threading.Event()
        self.wake = asyncio.Event()
        self.stop_called = threading.Event()
        self.shutdown_called = threading.Event()
        self.ticks = 0

    def bind_loop(self) -> None:
        return None

    def start(self) -> None:
        return None

    def available(self) -> bool:
        return True

    def busy(self) -> bool:
        return False

    def tick(self) -> None:
        self.ticks += 1

    def stop_host(self) -> None:
        self.stop_called.set()
        self.stop.set()
        self.wake.set()

    async def shutdown(self) -> None:
        self.shutdown_called.set()


class _FakeC7Adapter:
    def __init__(self, host: _FakeBackupHost) -> None:
        self.name = "system_backup"
        self.host = host
        self.calls: list[float] = []

    async def stop_and_drain(self, timeout: float) -> maintenance.AdapterDrainResult:
        self.calls.append(timeout)
        self.host.stop_host()
        await self.host.shutdown()
        return maintenance.AdapterDrainResult(backend=self.name, drained=True)


@pytest.mark.integration
def test_get_engine_should_raise_while_fenced_and_not_create_missing_business_db(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    config = make_lifecycle_config(tmp_path / "install")
    db_path = Path(config.db_path)
    with isolated_engine(monkeypatch, config) as database:
        controller = maintenance.MaintenanceController(config=config)
        with maintenance.install_controller(controller):
            controller.mark_blocked()
            with pytest.raises(maintenance.EngineFencedError):
                database.get_engine()
            with pytest.raises(maintenance.EngineFencedError):
                database.init_db()
            assert db_path.exists() is False
            assert database._engine is None


@pytest.mark.integration
def test_quiesce_should_refuse_checked_out_pool_connection_then_succeed_after_close(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    config = make_lifecycle_config(tmp_path / "install")
    prepare_private_dir(Path(config.db_path).parent)
    with isolated_engine(monkeypatch, config) as database:
        engine = database.get_engine()
        controller = maintenance.MaintenanceController(config=config)
        with maintenance.install_controller(controller):
            session = Session(engine)
            session.execute(text("SELECT 1"))
            assert database.engine_checked_out_count() >= 1
            controller.close_admission(maintenance.MAINTENANCE_RECOVERY_IN_PROGRESS)
            controller.fence_engine()
            with pytest.raises(database.EngineQuiescenceError) as exc_info:
                database.quiesce_engine_for_maintenance()
            assert exc_info.value.reason == "checked_out_connections"
            assert exc_info.value.checked_out >= 1
            assert database._engine is not None
            session.close()
            assert database.engine_checked_out_count() == 0
            proof = database.quiesce_engine_for_maintenance()
            assert proof.checked_out_connections == 0
            assert proof.open_db_handles == 0
            assert proof.disposed_engine is True
            assert database._engine is None
            with pytest.raises(maintenance.EngineFencedError):
                database.get_engine()


@pytest.mark.integration
def test_quiesce_should_refuse_open_raw_sqlite_main_file_handle_until_closed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    config = make_lifecycle_config(tmp_path / "install")
    db_path = Path(config.db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    seed = open_raw_sqlite_handle(db_path)
    seed.execute("CREATE TABLE synthetic(value TEXT)")
    seed.close()
    with isolated_engine(monkeypatch, config) as database:
        database.get_engine()
        controller = maintenance.MaintenanceController(config=config)
        with maintenance.install_controller(controller):
            controller.close_admission(maintenance.MAINTENANCE_RECOVERY_IN_PROGRESS)
            controller.fence_engine()
            raw = open_raw_sqlite_handle(db_path)
            try:
                with pytest.raises(database.EngineQuiescenceError) as exc_info:
                    database.quiesce_engine_for_maintenance()
                assert exc_info.value.reason == "unexplained_db_handles"
                assert exc_info.value.open_handles >= 1
                assert raw.execute("SELECT 1").fetchone() == (1,)
            finally:
                raw.close()
            proof = database.quiesce_engine_for_maintenance()
            assert proof.open_db_handles == 0
            assert proof.checked_out_connections == 0


@pytest.mark.integration
def test_drain_should_close_admission_stop_adapters_fence_engine_and_reopen_without_init(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    config = make_lifecycle_config(tmp_path / "install")
    initialize_installation(config)
    adapter = _FakeAdapter()
    with isolated_engine(monkeypatch, config) as database:
        engine = database.get_engine()
        with engine.begin() as connection:
            connection.execute(text("CREATE TABLE synthetic_marker(value TEXT)"))
            connection.execute(text("INSERT INTO synthetic_marker(value) VALUES ('before')"))
        controller = maintenance.MaintenanceController(config=config)
        controller.register_drain_adapter(adapter)
        with maintenance.install_controller(controller):
            epoch_before = controller.snapshot().epoch
            result = asyncio.run(controller.drain_for_maintenance(timeout=1.0))
            assert result.drained is True
            assert result.reason_code == "ok"
            assert adapter.calls and adapter.calls[0] > 0
            assert adapter.admission_snapshots[0].admission_open is False
            assert adapter.admission_snapshots[0].public_code == "recovery_in_progress"
            assert result.checked_out_connections == 0
            assert result.open_db_handles == 0
            assert result.engine_disposed is True
            assert controller.snapshot().public_code == "recovery_in_progress"
            assert controller.snapshot().engine_allowed is False
            with pytest.raises(maintenance.EngineFencedError):
                database.get_engine()
            with pytest.raises((maintenance.EngineFencedError, database.EngineQuiescenceError)):
                with engine.connect() as connection:
                    connection.exec_driver_sql("SELECT 1")
            assert database.engine_checked_out_count() == 0

            async def inner(scope, receive, send):
                await send({"type": "http.response.start", "status": 200, "headers": []})
                await send({"type": "http.response.body", "body": b"ok"})

            sent: list[dict[str, Any]] = []

            async def send(message: dict[str, Any]) -> None:
                sent.append(message)

            async def receive() -> dict[str, Any]:
                return {"type": "http.request", "body": b"", "more_body": False}

            middleware = maintenance.MaintenanceAdmissionMiddleware(inner)
            asyncio.run(
                middleware({"type": "http", "method": "GET", "path": "/api/projects", "headers": []}, receive, send)
            )
            assert sent[0]["status"] == 503
            body = json.loads(sent[1]["body"])
            assert body["code"] == "recovery_in_progress"

            controller.reopen_pre_fence()
            snapshot = controller.snapshot()
            assert snapshot.admission_open is True
            assert snapshot.public_code is None
            assert snapshot.engine_allowed is True
            assert snapshot.epoch == epoch_before + 1
            reopened = database.get_engine()
            with reopened.connect() as connection:
                assert connection.execute(text("SELECT value FROM synthetic_marker")).scalar() == "before"
            with pytest.raises((maintenance.EngineFencedError, database.EngineQuiescenceError)):
                with engine.connect() as connection:
                    connection.exec_driver_sql("SELECT 1")
            assert database.engine_checked_out_count() == 0


@pytest.mark.integration
def test_drain_timeout_should_keep_blocked_state_and_refuse_reopen(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    config = make_lifecycle_config(tmp_path / "install")
    with isolated_engine(monkeypatch, config) as database:
        controller = maintenance.MaintenanceController(config=config)
        controller.register_drain_adapter(_FakeAdapter())
        with maintenance.install_controller(controller):
            live = controller.acquire_root("http_request")
            result = asyncio.run(controller.drain_for_maintenance(timeout=0.05))
            assert result.drained is False
            assert result.timed_out is True
            assert result.reason_code == "timeout"
            assert result.remaining_tickets == 1
            snapshot = controller.snapshot()
            assert snapshot.public_code == "recovery_blocked"
            assert snapshot.engine_allowed is False
            with pytest.raises(maintenance.MaintenanceStateError):
                controller.reopen_pre_fence()
            live.close()
            wait = controller.wait_for_quiescence(1.0)
            assert wait.drained is True
            with pytest.raises(maintenance.MaintenanceStateError):
                controller.reopen_pre_fence()
            with pytest.raises(maintenance.AdmissionClosed) as exc_info:
                controller.acquire_root("http_request")
            assert exc_info.value.public_code == "recovery_blocked"
            with pytest.raises(maintenance.EngineFencedError):
                database.get_engine()


@pytest.mark.integration
def test_drain_should_refuse_unadapted_required_backend_and_adapter_failure(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    config = make_lifecycle_config(tmp_path / "install")
    with isolated_engine(monkeypatch, config):
        unadapted = maintenance.MaintenanceController(config=config)
        unadapted.require_backend("system_backup")
        with maintenance.install_controller(unadapted):
            result = asyncio.run(unadapted.drain_for_maintenance(timeout=0.1))
            assert result.drained is False
            assert result.reason_code == "adapter_unadapted"
            assert result.unadapted_backends == ("system_backup",)
            assert unadapted.snapshot().public_code == "recovery_blocked"

        failing = maintenance.MaintenanceController(config=config)
        failing.register_drain_adapter(_FailingAdapter())
        with maintenance.install_controller(failing):
            result = asyncio.run(failing.drain_for_maintenance(timeout=0.1))
            assert result.drained is False
            assert result.reason_code == "adapter_failed"
            assert failing.snapshot().public_code == "recovery_blocked"


@pytest.mark.integration
def test_background_jobs_should_register_adapter_track_workers_and_refuse_unadapted_c7(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    config = make_lifecycle_config(tmp_path / "install")

    async def scenario() -> None:
        controller = maintenance.MaintenanceController(config=config)
        with maintenance.install_controller(controller):
            app = SimpleNamespace(state=SimpleNamespace())
            host = _FakeBackupHost()
            quick_started = threading.Event()
            quick_stopped = threading.Event()

            def quick_round(stop: threading.Event) -> dict[str, Any]:
                quick_started.set()
                stop.wait(timeout=5.0)
                quick_stopped.set()
                return {}

            monkeypatch.setattr(background_jobs, "should_enable_background_jobs", lambda: True)
            monkeypatch.setattr(background_jobs, "_run_quick_round_sync", quick_round)
            monkeypatch.setattr(background_jobs, "_run_cleanup_once_sync", lambda: {"purged_count": 0})
            monkeypatch.setattr(background_jobs, "_run_docx_temp_sweep_once_sync", lambda: 0)
            monkeypatch.setattr(background_jobs, "backup_host_factory", lambda: host)

            background_jobs.start_background_jobs(app)
            try:
                while not quick_started.is_set():
                    await asyncio.sleep(0.005)
                assert "background_jobs" in controller.adapter_names()
                assert "system_backup" in controller.required_backends()
                snapshot = controller.snapshot()
                assert snapshot.active_ordinary >= 1
                assert snapshot.active_children >= 1

                result = await controller.drain_for_maintenance(timeout=2.0)
                assert result.drained is False
                assert result.reason_code == "adapter_unadapted"
                assert result.unadapted_backends == ("system_backup",)
                assert quick_stopped.wait(timeout=2.0)
                assert host.stop_called.is_set()
                assert host.shutdown_called.is_set() is False
                assert controller.snapshot().public_code == "recovery_blocked"
                assert controller.snapshot().active_tickets == 0
            finally:
                await background_jobs.stop_background_jobs(app)
            assert host.shutdown_called.is_set() is True

    with isolated_engine(monkeypatch, config):
        asyncio.run(scenario())


@pytest.mark.integration
def test_registered_c7_adapter_should_let_background_and_engine_drain_succeed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    config = make_lifecycle_config(tmp_path / "install")
    initialize_installation(config)

    async def scenario() -> None:
        controller = maintenance.MaintenanceController(config=config)
        with maintenance.install_controller(controller):
            app = SimpleNamespace(state=SimpleNamespace())
            host = _FakeBackupHost()
            c7_adapter = _FakeC7Adapter(host)
            events: list[str] = []

            def quick_round(stop: threading.Event) -> dict[str, Any]:
                events.append("quick_started")
                stop.wait(timeout=5.0)
                events.append("quick_stopped")
                return {}

            monkeypatch.setattr(background_jobs, "should_enable_background_jobs", lambda: True)
            monkeypatch.setattr(background_jobs, "_run_quick_round_sync", quick_round)
            monkeypatch.setattr(background_jobs, "_run_cleanup_once_sync", lambda: {"purged_count": 0})
            monkeypatch.setattr(background_jobs, "_run_docx_temp_sweep_once_sync", lambda: 0)
            monkeypatch.setattr(background_jobs, "backup_host_factory", lambda: host)

            background_jobs.start_background_jobs(app)
            controller.register_drain_adapter(c7_adapter)
            try:
                while "quick_started" not in events:
                    await asyncio.sleep(0.005)
                result = await controller.drain_for_maintenance(timeout=2.0)
                assert result.drained is True
                assert result.reason_code == "ok"
                assert "quick_stopped" in events
                assert c7_adapter.calls and c7_adapter.calls[0] > 0
                assert host.stop_called.is_set()
                assert host.shutdown_called.is_set()
                snapshot = controller.snapshot()
                assert snapshot.public_code == "recovery_in_progress"
                assert snapshot.active_tickets == 0
                controller.reopen_pre_fence()
                assert controller.snapshot().public_code is None
            finally:
                await background_jobs.stop_background_jobs(app)

    with isolated_engine(monkeypatch, config):
        asyncio.run(scenario())


def _control_phase(config: Any, request_id: str, phases: tuple[str, ...]) -> None:
    from src.services.system_recovery_control import SystemRecoveryControl

    control = SystemRecoveryControl(config)
    try:
        for phase in phases:
            control.transition_request(request_id, to_phase=phase)
    finally:
        control.close()


@pytest.mark.integration
def test_reopen_should_refuse_after_committed_generation_fence(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from src.services.system_recovery_control import SystemRecoveryControl

    config = make_lifecycle_config(tmp_path / "install")
    initialize_installation(config)
    with isolated_engine(monkeypatch, config) as database:
        controller = maintenance.MaintenanceController(config=config)
        with maintenance.install_controller(controller):
            assert asyncio.run(controller.drain_for_maintenance(timeout=1.0)).drained is True
            control = SystemRecoveryControl(config)
            try:
                control.prepare_generation_fence()
                control.complete_generation_fence()
            finally:
                control.close()
            with pytest.raises(maintenance.MaintenanceStateError):
                controller.reopen_pre_fence()
            assert controller.snapshot().public_code == "recovery_in_progress"
            with pytest.raises(maintenance.EngineFencedError):
                database.get_engine()


@pytest.mark.integration
def test_reopen_should_refuse_prepared_fence_and_unknown_state(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from src.services.system_recovery_control import SystemRecoveryControl

    config = make_lifecycle_config(tmp_path / "install")
    initialize_installation(config)
    with isolated_engine(monkeypatch, config):
        controller = maintenance.MaintenanceController(config=config)
        with maintenance.install_controller(controller):
            assert asyncio.run(controller.drain_for_maintenance(timeout=1.0)).drained is True
            control = SystemRecoveryControl(config)
            try:
                control.prepare_generation_fence()
            finally:
                control.close()
            with pytest.raises(maintenance.MaintenanceStateError):
                controller.reopen_pre_fence()
            assert controller.snapshot().public_code == "recovery_in_progress"

    config2 = make_lifecycle_config(tmp_path / "install_unknown")
    initialize_installation(config2)
    with isolated_engine(monkeypatch, config2):
        controller2 = maintenance.MaintenanceController(config=config2)
        with maintenance.install_controller(controller2):
            assert asyncio.run(controller2.drain_for_maintenance(timeout=1.0)).drained is True
            monkeypatch.setattr(
                bootstrap.generation,
                "inspect_installation",
                lambda _cfg: (_ for _ in ()).throw(RuntimeError("synthetic unknown state")),
            )
            with pytest.raises(maintenance.MaintenanceStateError):
                controller2.reopen_pre_fence()
            assert controller2.snapshot().public_code == "recovery_in_progress"


@pytest.mark.integration
def test_pre_fence_abort_should_reopen_only_for_recorded_request_identity_phase(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    config = make_lifecycle_config(tmp_path / "install")
    initialize_installation(config)
    request_id = create_accepted_request(config)
    with isolated_engine(monkeypatch, config) as database:
        controller = maintenance.MaintenanceController(config=config)
        with maintenance.install_controller(controller):
            result = asyncio.run(controller.drain_for_maintenance(timeout=1.0))
            assert result.drained is True
            assert controller.snapshot().public_code == "recovery_in_progress"
            _control_phase(config, request_id, ("aborted_before_switch",))
            controller.reopen_pre_fence()
            snapshot = controller.snapshot()
            assert snapshot.public_code is None
            assert snapshot.admission_open is True
            assert database.get_engine() is not None

    config2 = make_lifecycle_config(tmp_path / "install_new_request")
    initialize_installation(config2)
    first_request = create_accepted_request(config2)
    with isolated_engine(monkeypatch, config2):
        controller2 = maintenance.MaintenanceController(config=config2)
        with maintenance.install_controller(controller2):
            assert asyncio.run(controller2.drain_for_maintenance(timeout=1.0)).drained is True
            _control_phase(config2, first_request, ("aborted_before_switch",))
            create_accepted_request(config2, request_id="b" * 32)
            with pytest.raises(maintenance.MaintenanceStateError):
                controller2.reopen_pre_fence()
            assert controller2.snapshot().public_code == "recovery_in_progress"

    config3 = make_lifecycle_config(tmp_path / "install_progressed_phase")
    initialize_installation(config3)
    third_request = create_accepted_request(config3)
    with isolated_engine(monkeypatch, config3):
        controller3 = maintenance.MaintenanceController(config=config3)
        with maintenance.install_controller(controller3):
            assert asyncio.run(controller3.drain_for_maintenance(timeout=1.0)).drained is True
            _control_phase(config3, third_request, ("admission_closed",))
            with pytest.raises(maintenance.MaintenanceStateError):
                controller3.reopen_pre_fence()

    config4 = make_lifecycle_config(tmp_path / "install_progressed_then_abort")
    initialize_installation(config4)
    fourth_request = create_accepted_request(config4)
    with isolated_engine(monkeypatch, config4):
        controller4 = maintenance.MaintenanceController(config=config4)
        with maintenance.install_controller(controller4):
            assert asyncio.run(controller4.drain_for_maintenance(timeout=1.0)).drained is True
            _control_phase(config4, fourth_request, ("admission_closed", "aborted_before_switch"))
            with pytest.raises(maintenance.MaintenanceStateError):
                controller4.reopen_pre_fence()


@pytest.mark.integration
def test_quiesce_should_refuse_unknown_database_path_but_allow_explicit_memory_target(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    config = make_lifecycle_config(tmp_path / "install")
    with isolated_engine(monkeypatch, config) as database:
        database._engine = None
        controller = maintenance.MaintenanceController()
        with maintenance.install_controller(controller):
            controller.close_admission(maintenance.MAINTENANCE_RECOVERY_IN_PROGRESS)
            controller.fence_engine()
            with pytest.raises(database.EngineQuiescenceError) as exc_info:
                database.quiesce_engine_for_maintenance()
            assert exc_info.value.reason == "db_path_unknown"
            proof = database.quiesce_engine_for_maintenance(db_path=":memory:")
            assert proof.open_db_handles == 0
            assert proof.checked_out_connections == 0

    config2 = make_lifecycle_config(tmp_path / "install_scan")
    with isolated_engine(monkeypatch, config2) as database2:
        database2._engine = None
        controller2 = maintenance.MaintenanceController(config=config2)
        with maintenance.install_controller(controller2):
            controller2.close_admission(maintenance.MAINTENANCE_RECOVERY_IN_PROGRESS)
            controller2.fence_engine()
            original_listdir = os.listdir

            def failing_listdir(path: str) -> list[str]:
                if path == "/proc/self/fd":
                    raise PermissionError("synthetic unobservable descriptor scan")
                return original_listdir(path)

            monkeypatch.setattr(database2.os, "listdir", failing_listdir)
            with pytest.raises(database2.EngineQuiescenceError) as scan_exc:
                database2.quiesce_engine_for_maintenance()
            assert scan_exc.value.reason == "fd_scan_unavailable"


@pytest.mark.integration
def test_forked_child_should_not_use_parent_engine_or_controller(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    config = make_lifecycle_config(tmp_path / "install")
    with isolated_engine(monkeypatch, config) as database:
        database.get_engine()
        controller = maintenance.MaintenanceController(config=config)
        with maintenance.install_controller(controller):
            read_fd, write_fd = os.pipe()
            pid = os.fork()
            if pid == 0:
                os.close(read_fd)
                try:
                    try:
                        maintenance.ensure_engine_allowed()
                    except maintenance.EngineFencedError:
                        status = b"fenced"
                    else:
                        status = b"allowed"
                    try:
                        database.get_engine()
                    except maintenance.EngineFencedError:
                        status += b":get_fenced"
                    else:
                        status += b":get_allowed"
                    os.write(write_fd, status)
                finally:
                    os._exit(0)
            os.close(write_fd)
            try:
                data = os.read(read_fd, 128)
            finally:
                os.close(read_fd)
                os.waitpid(pid, 0)
            assert data == b"fenced:get_fenced"
            assert controller.snapshot().public_code is None


@pytest.mark.integration
def test_drain_should_block_on_adapter_timeout_invalid_unadapted_and_blocked_state(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    class TimeoutAdapter(_FakeAdapter):
        async def stop_and_drain(self, timeout: float) -> maintenance.AdapterDrainResult:
            await asyncio.sleep(10)
            return maintenance.AdapterDrainResult(backend=self.name, drained=True)

    class InvalidResultAdapter(_FakeAdapter):
        async def stop_and_drain(self, timeout: float) -> Any:
            return object()

    class UnadaptedResultAdapter(_FakeAdapter):
        async def stop_and_drain(self, timeout: float) -> maintenance.AdapterDrainResult:
            return maintenance.AdapterDrainResult(backend=self.name, drained=False, unadapted=("system_backup",))

    class NotDrainedAdapter(_FakeAdapter):
        async def stop_and_drain(self, timeout: float) -> maintenance.AdapterDrainResult:
            return maintenance.AdapterDrainResult(backend=self.name, drained=False)

    config = make_lifecycle_config(tmp_path / "install")
    for adapter, expected_reason in (
        (TimeoutAdapter("timeout"), "adapter_failed"),
        (InvalidResultAdapter("invalid"), "adapter_failed"),
        (UnadaptedResultAdapter("unadapted"), "adapter_unadapted"),
        (NotDrainedAdapter("not_drained"), "adapter_failed"),
    ):
        controller = maintenance.MaintenanceController(config=config)
        controller.register_drain_adapter(adapter)
        with maintenance.install_controller(controller):
            result = asyncio.run(controller.drain_for_maintenance(timeout=0.02))
        assert result.drained is False
        assert result.reason_code == expected_reason
        assert controller.snapshot().public_code == "recovery_blocked"

    blocked = maintenance.MaintenanceController(config=config)
    blocked.mark_blocked()
    with maintenance.install_controller(blocked):
        blocked_result = asyncio.run(blocked.drain_for_maintenance(timeout=0.02))
    assert blocked_result.reason_code == "blocked"
    assert blocked_result.drained is False


@pytest.mark.integration
def test_drain_should_refuse_engine_with_checked_out_connection(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    config = make_lifecycle_config(tmp_path / "install")
    initialize_installation(config)
    with isolated_engine(monkeypatch, config) as database:
        engine = database.get_engine()
        session = Session(engine)
        session.execute(text("SELECT 1"))
        controller = maintenance.MaintenanceController(config=config)
        try:
            with maintenance.install_controller(controller):
                result = asyncio.run(controller.drain_for_maintenance(timeout=1.0))
            assert result.drained is False
            assert result.reason_code == "engine_refused"
            assert result.checked_out_connections >= 1
            assert controller.snapshot().public_code == "recovery_blocked"
        finally:
            session.close()
            engine.dispose()


@pytest.mark.integration
def test_drain_should_block_when_durable_proof_capture_is_unknown(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    config = make_lifecycle_config(tmp_path / "install")
    initialize_installation(config)
    with isolated_engine(monkeypatch, config):
        controller = maintenance.MaintenanceController(config=config)
        with maintenance.install_controller(controller):
            monkeypatch.setattr(
                bootstrap.generation,
                "inspect_installation",
                lambda _cfg: (_ for _ in ()).throw(RuntimeError("synthetic unknown durable state")),
            )
            result = asyncio.run(controller.drain_for_maintenance(timeout=1.0))
            assert result.drained is False
            assert result.reason_code == "state_refused"
            assert controller.snapshot().public_code == "recovery_blocked"


@pytest.mark.integration
def test_reopen_should_refuse_when_lifecycle_lock_verification_fails(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    class FailingLock:
        def verify(self) -> None:
            raise bootstrap.BootstrapRefused("lock_replaced")

    config = make_lifecycle_config(tmp_path / "install")
    initialize_installation(config)
    with isolated_engine(monkeypatch, config):
        controller = maintenance.MaintenanceController(config=config)
        with maintenance.install_controller(controller):
            assert asyncio.run(controller.drain_for_maintenance(timeout=1.0)).drained is True
            controller.attach_process_lock(FailingLock())
            with pytest.raises(maintenance.MaintenanceStateError):
                controller.reopen_pre_fence()
            assert controller.snapshot().public_code == "recovery_in_progress"


@pytest.mark.integration
def test_rejected_checkout_should_not_decrement_other_held_connection(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    config = make_lifecycle_config(tmp_path / "install")
    initialize_installation(config)
    with isolated_engine(monkeypatch, config) as database:
        controller = maintenance.MaintenanceController(config=config)
        with maintenance.install_controller(controller):
            engine = database.get_engine()
            first = engine.connect()
            second = engine.connect()
            assert database.engine_checked_out_count() == 2
            second.close()
            assert database.engine_checked_out_count() == 1
            controller.close_admission()
            controller.fence_engine()
            try:
                with pytest.raises(maintenance.EngineFencedError):
                    engine.connect()
                assert database.engine_checked_out_count() == 1
            finally:
                first.close()
                engine.dispose()
            assert database.engine_checked_out_count() == 0


@pytest.mark.integration
def test_pool_invalidation_should_track_reconnect_and_decrement_exactly_once(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    config = make_lifecycle_config(tmp_path / "install")
    initialize_installation(config)
    with isolated_engine(monkeypatch, config) as database:
        controller = maintenance.MaintenanceController(config=config)
        with maintenance.install_controller(controller):
            engine = database.get_engine()
            first = engine.connect()
            second = engine.connect()
            assert database.engine_checked_out_count() == 2
            second.invalidate()
            assert database.engine_checked_out_count() == 1
            second.exec_driver_sql("SELECT 1")
            assert database.engine_checked_out_count() == 2
            second.close()
            assert database.engine_checked_out_count() == 1
            first.close()
            assert database.engine_checked_out_count() == 0
            engine.dispose()


@pytest.mark.unit
def test_await_owned_thread_should_close_child_when_submission_never_starts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    controller = maintenance.MaintenanceController()

    async def rejected_to_thread(fn: Any) -> Any:
        raise RuntimeError("synthetic executor already closed")

    monkeypatch.setattr(background_jobs.asyncio, "to_thread", rejected_to_thread)

    async def scenario() -> None:
        with maintenance.install_controller(controller):
            parent = controller.acquire_root("synthetic_parent")
            try:
                with maintenance.bind_ticket(parent):
                    with pytest.raises(RuntimeError, match="synthetic executor"):
                        await background_jobs._await_owned_thread(lambda: None)
                snapshot = controller.snapshot()
                assert snapshot.active_children == 0
                assert snapshot.active_tickets == 1
            finally:
                parent.close()
            result = controller.wait_for_quiescence(0.05)
            assert result.drained is True

    asyncio.run(scenario())


@pytest.mark.unit
def test_await_owned_thread_should_not_release_claimed_running_worker_early(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    controller = maintenance.MaintenanceController()
    started = threading.Event()
    release = threading.Event()
    finished = threading.Event()
    calls: list[int] = []

    def slow_job() -> str:
        calls.append(1)
        started.set()
        try:
            assert release.wait(timeout=5.0)
        finally:
            finished.set()
        return "ok"

    async def ambiguous_to_thread(fn: Any) -> Any:
        loop = asyncio.get_running_loop()
        loop.run_in_executor(None, fn)
        while not started.is_set():
            await asyncio.sleep(0.005)
        raise RuntimeError("synthetic submission failure after worker claim")

    monkeypatch.setattr(background_jobs.asyncio, "to_thread", ambiguous_to_thread)

    async def scenario() -> None:
        with maintenance.install_controller(controller):
            parent = controller.acquire_root("synthetic_parent")
            try:
                with maintenance.bind_ticket(parent):
                    with pytest.raises(RuntimeError, match="synthetic submission failure"):
                        await background_jobs._await_owned_thread(slow_job)
                assert controller.snapshot().active_children >= 1
                assert controller.wait_for_quiescence(0.05).timed_out is True
                assert finished.is_set() is False
                release.set()
                while not finished.is_set():
                    await asyncio.sleep(0.005)
                while controller.snapshot().active_children != 0:
                    await asyncio.sleep(0.005)
            finally:
                release.set()
                parent.close()
            assert controller.wait_for_quiescence(1.0).drained is True
            assert calls == [1]

    asyncio.run(scenario())
