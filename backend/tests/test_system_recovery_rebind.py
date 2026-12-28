"""C8 B-final slice 3: serve again after a restore or rollback without a restart."""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import src.background_jobs as jobs
import src.database as database
from src.services import system_maintenance as maintenance
from src.services import system_recovery_auth as recovery_auth
from src.services import system_recovery_bootstrap as bootstrap
from src.services import system_recovery_service as recovery_service
from src.services.system_backup_worker import BackupDrainAdapter
from src.services.system_recovery_control import SystemRecoveryControl
from tests.recovery_lifecycle_helpers import isolated_engine, make_lifecycle_config, run_application
from tests.test_system_recovery_retention_drain import REQUEST2, _drain, _restarted_with_accepted_request

pytestmark = pytest.mark.integration


@contextmanager
def _bound_case(tmp_path: Path, monkeypatch: Any) -> Iterator[SimpleNamespace]:
    with _restarted_with_accepted_request(tmp_path, monkeypatch, wal=True) as case:
        case.old_binding = case.session.bind_recovery_auth()
        case.old_claims = recovery_auth.attach_recovery_generation_claim({"sub": "1"})
        case.old_context = recovery_auth.current_recovery_auth_context()
        case.old_engine = database.get_engine()
        case.controller = case.session.controller
        yield case


def _restore(case: SimpleNamespace) -> str:
    result = _drain(case)
    assert result.drained, result.reason_code
    case.control.transition_request(REQUEST2, to_phase="quiescent")
    case.service.create_pre_protection(REQUEST2)
    case.service.stage_target(REQUEST2)
    case.service.prepare_activation_plans(REQUEST2)
    return case.service.apply_recovery(
        REQUEST2, previous_admin=case.actor2, target_admin_proof=case.review.review.proof
    ).phase


def _fail_target(monkeypatch: Any) -> None:
    def fail(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("synthetic switch failure")

    monkeypatch.setattr(recovery_service.SystemRecoveryService, "_switch_resources", fail)


def _assert_blocked(case: SimpleNamespace) -> None:
    snapshot = case.controller.snapshot()
    assert (snapshot.public_code, snapshot.admission_open, snapshot.engine_allowed) == (
        "recovery_blocked",
        False,
        False,
    )
    with pytest.raises(maintenance.EngineFencedError):
        database.get_engine()
    with pytest.raises(recovery_auth.RecoveryAuthError):
        recovery_auth.attach_recovery_generation_claim({"sub": "1"})


@pytest.mark.parametrize("outcome", ["completed", "rolled_back"])
def test_rebind_should_serve_the_new_state_and_refuse_old_tokens(
    tmp_path: Path, monkeypatch: Any, outcome: str
) -> None:
    with _bound_case(tmp_path, monkeypatch) as case:
        if outcome == "rolled_back":
            _fail_target(monkeypatch)
        before = case.session.snapshot
        epoch = case.controller.snapshot().epoch
        assert _restore(case) == outcome
        case.session.rebind_after_recovery(REQUEST2)
        assert case.session.snapshot.counter == before.counter + 1
        assert case.controller.snapshot().epoch == epoch + 1
        assert case.controller.snapshot().state == "normal"
        assert case.session.normal_shutdown_allowed()
        with pytest.raises(recovery_auth.RecoveryAuthError):
            recovery_auth.verify_recovery_generation_claim(case.old_claims)
        with pytest.raises(recovery_auth.RecoveryAuthError):
            recovery_auth.require_recovery_auth_context(case.old_context)
        assert case.old_binding.closed and case.old_binding not in recovery_auth._bindings
        fresh = recovery_auth.attach_recovery_generation_claim({"sub": "1"})
        assert recovery_auth.verify_recovery_generation_claim(fresh).snapshot == case.session.snapshot
        assert database.get_engine() is not case.old_engine
        with database.get_engine().connect() as connection:
            names = {row[0] for row in connection.exec_driver_sql("SELECT name FROM project")}
        assert (names == {"before-first-restore"}) == (outcome == "completed")
        case.controller.acquire_root("http_request").close()
    restarted = run_application(case.config)
    try:
        assert restarted.mode == "normal", restarted.reason_code
    finally:
        restarted.shutdown()


@pytest.mark.parametrize(
    "problem",
    [
        "not_finished",
        "aborted",
        "status",
        "inspection",
        "generation",
        "counter",
        "binding",
        "engine",
        "blocked_meanwhile",
    ],
)
def test_rebind_should_stay_blocked_on_any_doubt(tmp_path: Path, monkeypatch: Any, problem: str) -> None:
    with _bound_case(tmp_path, monkeypatch) as case:
        if problem in {"not_finished", "aborted"}:
            assert _drain(case).drained
            if problem == "aborted":
                case.control.transition_request(REQUEST2, to_phase="aborted_before_switch")
        else:
            assert _restore(case) == "completed"
        if problem == "status":
            monkeypatch.setattr(SystemRecoveryControl, "maintenance_status", lambda _self: "recovery_in_progress")
        elif problem == "inspection":
            next(Path(case.config.db_path).parent.glob("*.crf-recovery-old-*")).unlink()
        elif problem == "generation":
            case.session.snapshot = case.session.provider.snapshot()
        elif problem == "counter":
            case.session.snapshot = replace(case.session.snapshot, counter=case.session.snapshot.counter - 1)
        elif problem in {"binding", "blocked_meanwhile"}:
            real = recovery_auth.register_recovery_auth_binding

            def register(*args: Any, **kwargs: Any) -> Any:
                if problem == "binding":
                    raise RuntimeError("synthetic binding failure")
                case.controller.mark_blocked()
                return real(*args, **kwargs)

            monkeypatch.setattr(recovery_auth, "register_recovery_auth_binding", register)
        elif problem == "engine":
            monkeypatch.setattr(database, "_engine", object())
        with pytest.raises((bootstrap.BootstrapRefused, RuntimeError)) as caught:
            case.session.rebind_after_recovery(REQUEST2)
        expected = {
            "not_finished": "rebind_request_refused",
            "aborted": "rebind_request_refused",
            "status": "rebind_state_refused",
            "inspection": "rebind_state_refused",
            "generation": "rebind_request_refused",
            "counter": "rebind_generation_refused",
        }.get(problem)
        assert getattr(caught.value, "reason_code", None) == expected
        if problem == "engine":
            monkeypatch.setattr(database, "_engine", None)
        _assert_blocked(case)


@pytest.mark.parametrize("problem", ["open", "ticket", "coordinator"])
def test_rebind_should_require_finished_maintenance_work(tmp_path: Path, monkeypatch: Any, problem: str) -> None:
    with _bound_case(tmp_path, monkeypatch) as case:
        if problem == "open":
            with pytest.raises(maintenance.MaintenanceStateError):
                case.session.rebind_after_recovery(REQUEST2)
            _assert_blocked(case)
            return
        ticket = case.controller.acquire_coordinator() if problem == "coordinator" else None
        assert _restore(case) == "completed"
        if ticket is not None:
            # The coordinator itself calls this method, so its own ticket must not refuse it.
            case.session.rebind_after_recovery(REQUEST2)
            ticket.close()
            return
        parent = case.controller._new_ticket_locked("late", parent_id=None, coordinator_family=False)
        with pytest.raises(maintenance.MaintenanceStateError):
            case.session.rebind_after_recovery(REQUEST2)
        parent.close()
        _assert_blocked(case)


class _Host:
    def __init__(self) -> None:
        self.stop = threading.Event()
        self.held = False

    def bind_loop(self) -> None:
        pass

    def start(self) -> None:
        pass

    def available(self) -> bool:
        return not self.stop.is_set()

    def busy(self) -> bool:
        return self.held

    def stop_host(self) -> None:
        self.stop.set()

    async def join(self) -> None:
        pass

    async def shutdown(self) -> None:
        self.stop_host()


def _install_jobs(monkeypatch: Any, hosts: list[_Host]) -> None:
    def factory() -> _Host:
        hosts.append(_Host())
        return hosts[-1]

    async def idle(*_args: Any) -> None:
        await asyncio.Event().wait()

    monkeypatch.setattr(jobs, "should_enable_background_jobs", lambda: True)
    monkeypatch.setattr(jobs, "backup_host_factory", factory)
    for name in ("_recycle_bin_cleanup_loop", "_docx_temp_sweep_loop", "_quick_history_loop"):
        monkeypatch.setattr(jobs, name, idle)
    monkeypatch.setattr("src.services.system_backup_scheduler.scheduler_loop", idle)


@pytest.mark.parametrize("problem", ["", "old_task", "busy_host", "host_failure", "admission_closed"])
def test_background_jobs_should_restart_with_a_new_host_and_report_missing_parts(
    tmp_path: Path, monkeypatch: Any, problem: str
) -> None:
    config = make_lifecycle_config(tmp_path / "install")
    hosts: list[_Host] = []
    _install_jobs(monkeypatch, hosts)

    async def scenario() -> None:
        controller = maintenance.MaintenanceController(config=config)
        app = SimpleNamespace(state=SimpleNamespace())
        with maintenance.install_controller(controller):
            jobs.start_background_jobs(app)
            controller.register_drain_adapter(BackupDrainAdapter(hosts[0]))
            await asyncio.sleep(0)
            for adapter in list(controller._adapters.values()):
                assert (await adapter.stop_and_drain(2.0)).drained
            assert controller.snapshot().active_tickets == 0
            if problem == "old_task":
                app.state.docx_temp_sweep_task = object()
            elif problem == "busy_host":
                hosts[0].held = True
            elif problem == "host_failure":
                monkeypatch.setattr(jobs, "backup_host_factory", lambda: 1 / 0)
            elif problem == "admission_closed":
                controller.close_admission()
            assert jobs.restart_background_jobs(app) is (problem == "")
            if problem == "":
                assert app.state.system_backup_host is hosts[1]
                assert controller.adapter_names() == ("background_jobs",)
                assert controller.required_backends() == ("system_backup",)
                assert controller.snapshot().active_tickets == 4
            if problem == "old_task":
                app.state.docx_temp_sweep_task = None
            await jobs.stop_background_jobs(app)

    with isolated_engine(monkeypatch, config):
        asyncio.run(scenario())


def test_restart_should_do_nothing_when_background_jobs_are_disabled(monkeypatch: Any) -> None:
    monkeypatch.setattr(jobs, "should_enable_background_jobs", lambda: False)
    app = SimpleNamespace(state=SimpleNamespace())
    assert jobs.restart_background_jobs(app) is True
    assert vars(app.state) == {}
