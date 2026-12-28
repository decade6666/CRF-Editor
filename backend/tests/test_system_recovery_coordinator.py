"""C8 B-final slice 4: run one accepted restore from maintenance to service."""

from __future__ import annotations

import asyncio
import concurrent.futures
import logging
import sqlite3
import threading
import time
from collections.abc import Awaitable, Callable
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import src.background_jobs as jobs
import src.database as database
import src.services.system_recovery_coordinator as coordinator_module
import src.services.system_recovery_service as recovery_service
from src.services import system_backup_guard as backup_guard
from src.services import system_maintenance as maintenance
from src.services import system_recovery_auth as recovery_auth
from src.services import system_recovery_bootstrap as bootstrap
from src.services.auth_service import hash_password
from src.services.system_backup_control import ControlStore, Principal, claim_owner_row
from src.services.system_backup_errors import SystemBackupError
from src.services.system_recovery_control import SystemRecoveryControl
from src.services.system_recovery_coordinator import RecoveryCoordinator, _Readiness
from src.services.system_recovery_errors import SYSTEM_RECOVERY_BUSY, SystemRecoveryError
from src.services.system_recovery_service import SystemRecoveryService
from src.services.system_recovery_startup import StartupRecoveryRefused, startup_callbacks
from src.services.system_recovery_storage import build_layout
from tests import test_system_recovery_review_creation as reviews
from tests.recovery_lifecycle_helpers import isolated_engine, run_application
from tests.test_system_recovery_crash_files import _apply, _ready
from tests.test_system_recovery_lifecycle_auth_bridge import _install_main_stubs
from tests.test_system_recovery_rebind import _Host, _install_jobs
from tests.test_system_recovery_rollback_proof import _build, _dump
from tests.test_system_recovery_switch import _close_case

pytestmark = pytest.mark.integration


@pytest.fixture(params=["delete", "wal"])
def ready_case(request, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    built = _build(tmp_path, monkeypatch, request.param)
    try:
        _ready(built)
        yield built
    finally:
        _close_case(built.session, built.control)


def test_unchanged_database_should_pass_the_last_check_and_be_restored(ready_case: SimpleNamespace) -> None:
    ready_case.service.check_before_fence(ready_case.request_id, previous_admin=ready_case.actor)
    assert _apply(ready_case).phase == "completed"


@pytest.mark.parametrize(
    "change",
    [
        "UPDATE project SET name=name || ' late' WHERE id=1",
        "UPDATE user SET hashed_password='synthetic-other-hash' WHERE id=1",
        "UPDATE user SET auth_version=auth_version+1 WHERE id=1",
    ],
    ids=["project", "password", "auth-version"],
)
def test_late_change_should_be_refused_before_the_fence_and_still_abort(
    ready_case: SimpleNamespace, change: str
) -> None:
    connection = sqlite3.connect(ready_case.live, isolation_level=None)
    try:
        connection.execute(change)
    finally:
        connection.close()
    before = _dump(ready_case.live)
    with pytest.raises(SystemRecoveryError):
        ready_case.service.check_before_fence(ready_case.request_id, previous_admin=ready_case.actor)
    assert _dump(ready_case.live) == before
    assert ready_case.session.provider.snapshot() == ready_case.snapshot
    assert ready_case.control.get_request(ready_case.request_id).phase == "staged_verified"
    assert ready_case.service.abort_before_switch(ready_case.request_id).phase == "aborted_before_switch"


REQUEST = "7" * 32
SECOND = "8" * 32


def _projects(config: Any) -> list[int]:
    connection = sqlite3.connect(f"file:{config.db_path}?mode=ro", uri=True)
    try:
        return [row[0] for row in connection.execute("SELECT id FROM project ORDER BY id")]
    finally:
        connection.close()


def _accept(case: SimpleNamespace, service: Any, actor: Any, *, request_id: str = REQUEST) -> None:
    publication = service.create_review(actor, **reviews._selector(case)).publication
    case.control.accept_request(
        actor,
        request_id=request_id,
        review_id=publication.review.review_id,
        token=publication.token,
        target_kind="full_set",
        target_id=case.set_id,
        expected_manifest_sha256=case.digest,
        compatibility_digest=reviews.COMPAT,
        contract_digest=reviews.CONTRACT,
    )


@pytest.fixture
def accepted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """A bound session with one accepted request, real authentication and fake backup hosts."""
    with reviews._full_set_case(tmp_path, monkeypatch) as case, isolated_engine(monkeypatch, case.config):
        connection = sqlite3.connect(case.config.db_path, isolation_level=None)
        connection.execute("UPDATE user SET hashed_password=? WHERE id=1", (hash_password("synthetic-pass-1"),))
        connection.close()
        case.session.bind_recovery_auth()
        _accept(case, case.service, case.actor)
        case.hosts = []
        _install_jobs(monkeypatch, case.hosts)
        case.before = _projects(case.config)
        yield case


def _run(
    case: SimpleNamespace,
    *,
    before: Callable[[Any], Any] | None = None,
    after: Callable[[Any], Awaitable[None]] | None = None,
    drain_seconds: float = 20.0,
) -> Any:
    async def scenario() -> Any:
        app = SimpleNamespace(state=SimpleNamespace())
        jobs.start_background_jobs(app)
        await asyncio.sleep(0)
        coordinator = RecoveryCoordinator(
            app, case.session, case.config, loop=asyncio.get_running_loop(), drain_seconds=drain_seconds
        )
        case.app, case.coordinator = app, coordinator
        if before is not None:
            before(coordinator)
        coordinator.start(REQUEST)
        if after is not None:
            await after(coordinator)
        assert await asyncio.to_thread(coordinator.join, 90)
        state = case.session.controller.snapshot()
        await jobs.stop_background_jobs(app)
        return state

    return asyncio.run(scenario())


def _phase(case: SimpleNamespace) -> str:
    return case.control.get_request(REQUEST).phase


def _assert_serving(case: SimpleNamespace, state: Any, *, counter: int) -> None:
    assert (state.state, state.active_coordinator) == ("normal", 0)
    assert len(case.hosts) == 2 and case.hosts[0].stop.is_set()
    assert case.session.snapshot.counter == counter
    claims = recovery_auth.attach_recovery_generation_claim({"sub": "1"})
    assert recovery_auth.verify_recovery_generation_claim(claims).snapshot == case.session.snapshot
    with database.get_engine().connect() as connection:
        assert connection.exec_driver_sql("SELECT COUNT(*) FROM project").scalar() == len(_projects(case.config))


def _assert_closed(state: Any) -> None:
    assert (state.state, state.admission_open, state.active_coordinator) == ("blocked", False, 0)


def test_coordinator_should_restore_and_serve_again_without_a_restart(accepted: SimpleNamespace) -> None:
    counter = accepted.session.snapshot.counter
    state = _run(accepted)
    assert _phase(accepted) == "completed"
    _assert_serving(accepted, state, counter=counter + 1)
    assert accepted.before == [1] and _projects(accepted.config) == [1, 2]
    assert not accepted.coordinator.runs(REQUEST)


def test_coordinator_should_roll_back_and_serve_the_previous_state(
    accepted: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    counter = accepted.session.snapshot.counter
    real = recovery_service.SystemRecoveryService._switch_resources

    def fail(self: Any, *args: Any, **kwargs: Any) -> None:
        real(self, *args, **kwargs)
        raise RuntimeError("synthetic failure after the switch")

    monkeypatch.setattr(recovery_service.SystemRecoveryService, "_switch_resources", fail)
    state = _run(accepted)
    assert _phase(accepted) == "rolled_back"
    _assert_serving(accepted, state, counter=counter + 1)
    assert _projects(accepted.config) == accepted.before


@pytest.mark.parametrize(
    ("method", "phase", "serving"),
    [
        ("create_pre_protection", "aborted_before_switch", True),
        ("stage_target", "aborted_before_switch", True),
        ("check_before_fence", "aborted_before_switch", False),
    ],
)
def test_failure_before_the_fence_should_abort_and_reopen_only_when_proven(
    accepted: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, method: str, phase: str, serving: bool
) -> None:
    def fail(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("synthetic failure before the fence")

    counter = accepted.session.snapshot.counter
    monkeypatch.setattr(recovery_service.SystemRecoveryService, method, fail)
    state = _run(accepted)
    assert _phase(accepted) == phase
    assert _projects(accepted.config) == accepted.before
    if serving:
        _assert_serving(accepted, state, counter=counter)
        return
    _assert_closed(state)
    accepted.session.shutdown()
    restarted = run_application(accepted.config)
    try:
        assert restarted.mode == "normal", restarted.reason_code
    finally:
        restarted.shutdown()


def test_administrator_changed_during_the_drain_should_stop_the_restore_before_any_copy(
    accepted: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    counter = accepted.session.snapshot.counter
    copies: list[str] = []
    real = RecoveryCoordinator._drain

    def drain(self: Any) -> None:
        real(self)
        connection = sqlite3.connect(accepted.config.db_path, isolation_level=None)
        connection.execute("UPDATE user SET auth_version=auth_version+1 WHERE id=1")
        connection.close()

    monkeypatch.setattr(RecoveryCoordinator, "_drain", drain)
    monkeypatch.setattr(
        recovery_service.SystemRecoveryService,
        "create_pre_protection",
        lambda _self, request_id: copies.append(request_id),
    )
    with caplog.at_level(logging.INFO):
        _run(accepted)
    assert copies == []
    assert _phase(accepted) == "aborted_before_switch"
    assert accepted.session.snapshot.counter == counter
    for private in (str(accepted.config.db_path), REQUEST, accepted.actor.username + " "):
        assert private not in "\n".join(
            item.getMessage() for item in caplog.records if item.name.endswith("system_recovery_coordinator")
        )


def test_drain_that_times_out_should_abort_and_stay_closed(accepted: SimpleNamespace) -> None:
    held: list[Any] = []
    state = _run(
        accepted,
        before=lambda _c: held.append(accepted.session.controller.acquire_root("http_request")),
        drain_seconds=0.3,
    )
    held[0].close()
    _assert_closed(state)
    assert _phase(accepted) == "aborted_before_switch"
    assert _projects(accepted.config) == accepted.before


def test_restore_should_wait_for_the_confirming_request_to_end(accepted: SimpleNamespace) -> None:
    held: list[Any] = []

    async def finish_response(_coordinator: Any) -> None:
        await asyncio.sleep(0.5)
        assert _phase(accepted) in {"accepted", "admission_closed"}
        held[0].close()

    _run(
        accepted,
        before=lambda _c: held.append(accepted.session.controller.acquire_root("http_request")),
        after=finish_response,
    )
    assert _phase(accepted) == "completed"


def test_second_start_should_be_refused_while_a_restore_runs(accepted: SimpleNamespace) -> None:
    held: list[Any] = []

    async def start_again(coordinator: Any) -> None:
        with pytest.raises(StartupRecoveryRefused) as caught:
            coordinator.start(REQUEST)
        assert caught.value.reason_code == "already_running"
        assert accepted.session.controller.snapshot().active_coordinator == 1
        held[0].close()

    _run(
        accepted,
        before=lambda _c: held.append(accepted.session.controller.acquire_root("http_request")),
        after=start_again,
    )
    assert _phase(accepted) == "completed"


def test_closed_event_loop_should_end_the_thread_and_keep_maintenance_closed(accepted: SimpleNamespace) -> None:
    loop = asyncio.new_event_loop()
    coordinator = RecoveryCoordinator(
        SimpleNamespace(state=SimpleNamespace()), accepted.session, accepted.config, loop=loop
    )
    coordinator.start(REQUEST)
    loop.close()
    assert coordinator.join(20)
    _assert_closed(accepted.session.controller.snapshot())
    assert _phase(accepted) == "aborted_before_switch"


def test_missing_background_jobs_should_be_logged_while_the_restored_data_is_served(
    accepted: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def factory() -> _Host:
        if accepted.hosts:
            raise RuntimeError("synthetic host failure")
        accepted.hosts.append(_Host())
        return accepted.hosts[0]

    monkeypatch.setattr(jobs, "backup_host_factory", factory)
    assert _run(accepted).state == "normal"
    assert _phase(accepted) == "completed"
    assert "background jobs were not fully restarted" in caplog.text


def test_preview_and_full_backup_should_exclude_each_other(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with reviews._full_set_case(tmp_path, monkeypatch) as case, reviews._binding(case):
        store = ControlStore(case.config)
        store.initialize()
        admin = Principal(user_id=1, username="admin", auth_version=7)
        tickets: list[int] = []
        real = recovery_service.resolve_review_source

        def resolve(*args: Any, **kwargs: Any) -> Any:
            tickets.append(case.session.controller.snapshot().active_ordinary)
            with pytest.raises(SystemBackupError):
                store.claim_manual(admin, request_id="synthetic-1", input_hash="a" * 64)
            return real(*args, **kwargs)

        try:
            monkeypatch.setattr(recovery_service, "resolve_review_source", resolve)
            case.service.create_review(case.actor, **reviews._selector(case))
            assert tickets == [1]
            assert case.session.controller.snapshot().active_ordinary == 0
            assert not backup_guard.recovery_preview_active()

            store.claim_manual(admin, request_id="synthetic-2", input_hash="a" * 64)
            with pytest.raises(SystemRecoveryError) as caught:
                case.service.create_review(case.actor, **reviews._selector(case))
            assert caught.value.code == SYSTEM_RECOVERY_BUSY
            assert tickets == [1]
        finally:
            store.close()


def test_preview_should_notice_a_restore_accepted_right_before_its_slot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with reviews._full_set_case(tmp_path, monkeypatch) as case, reviews._binding(case):
        real, slot = recovery_service.resolve_review_source, backup_guard.recovery_preview_slot
        publication = case.service.create_review(case.actor, **reviews._selector(case)).publication
        opened: list[int] = []

        @contextmanager
        def late_slot() -> Any:
            # The acceptance looked at the slot before this preview took it.
            case.control.accept_request(
                case.actor,
                request_id=REQUEST,
                review_id=publication.review.review_id,
                **{"token": publication.token},
                target_kind="full_set",
                target_id=case.set_id,
                expected_manifest_sha256=case.digest,
                compatibility_digest=reviews.COMPAT,
                contract_digest=reviews.CONTRACT,
            )
            with slot():
                yield

        def resolve(*args: Any, **kwargs: Any) -> Any:
            opened.append(1)
            return real(*args, **kwargs)

        monkeypatch.setattr(backup_guard, "recovery_preview_slot", late_slot)
        monkeypatch.setattr(recovery_service, "resolve_review_source", resolve)
        with pytest.raises(SystemRecoveryError) as caught:
            case.service.create_review(case.actor, **reviews._selector(case))
        assert (caught.value.code, opened) == (SYSTEM_RECOVERY_BUSY, [])


def test_preview_should_be_refused_during_maintenance(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with reviews._full_set_case(tmp_path, monkeypatch) as case, reviews._binding(case):
        case.session.controller.close_admission()
        with pytest.raises(SystemRecoveryError) as caught:
            case.service.create_review(case.actor, **reviews._selector(case))
        assert caught.value.code == SYSTEM_RECOVERY_BUSY
        assert not recovery_service._REVIEW_LOCK.locked()


def test_blocked_session_should_not_start_a_restore(accepted: SimpleNamespace) -> None:
    accepted.session.mode = "recovery_audit"
    loop = asyncio.new_event_loop()
    try:
        coordinator = RecoveryCoordinator(SimpleNamespace(), accepted.session, accepted.config, loop=loop)
        with pytest.raises(StartupRecoveryRefused):
            coordinator.start(REQUEST)
    finally:
        accepted.session.mode = "normal"
        loop.close()
    assert accepted.session.controller.snapshot().active_coordinator == 0


def test_request_that_is_not_newly_accepted_should_be_left_unchanged(accepted: SimpleNamespace) -> None:
    accepted.control.transition_request(REQUEST, to_phase="admission_closed")
    _assert_closed(_run(accepted))
    assert _phase(accepted) == "admission_closed"
    assert _projects(accepted.config) == accepted.before


def test_target_readiness_should_refuse_an_administrator_changed_since_staging(ready_case: SimpleNamespace) -> None:
    proof = ready_case.control.get_request_target_proof(ready_case.request_id)
    readiness = _Readiness(ready_case.config, ready_case.request_id)
    staged = build_layout(ready_case.config).db.artifact_path("stage", ready_case.request_id)
    connection = sqlite3.connect(staged, isolation_level=None)
    connection.execute(
        "UPDATE user SET hashed_password=? WHERE id=?", (hash_password("synthetic-pass-1"), proof.target_user_id)
    )
    connection.close()
    context = recovery_service.RecoveryReadinessContext(
        direction="target",
        database_path=staged,
        request_id=ready_case.request_id,
        binding_digest="a" * 64,
        state_digest="b" * 64,
        plan_sha256="c" * 64,
        generation=ready_case.snapshot.generation,
        source_identity="d" * 64,
        proof_metadata=proof,
        previous_admin=ready_case.actor,
    )
    with pytest.raises(StartupRecoveryRefused) as missing:
        readiness(context)
    assert missing.value.reason_code == "target_proof_missing"
    readiness.expect_staged_admin(proof)
    assert readiness(context).verified
    connection = sqlite3.connect(staged, isolation_level=None)
    connection.execute("UPDATE user SET auth_version=auth_version+1 WHERE id=?", (proof.target_user_id,))
    connection.close()
    with pytest.raises(StartupRecoveryRefused) as changed:
        readiness(context)
    assert changed.value.reason_code == "account_mismatch"


def test_running_preview_should_refuse_a_backup_and_a_new_restore() -> None:
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    try:
        connection.execute("CREATE TABLE owner(id INTEGER PRIMARY KEY, kind TEXT, run_id TEXT)")
        with backup_guard.recovery_preview_slot():
            for kind in ("full", "restore"):
                with pytest.raises(SystemBackupError):
                    claim_owner_row(connection, kind=kind, run_id=REQUEST)
        claim_owner_row(connection, kind="restore", run_id=REQUEST)
        with backup_guard.recovery_preview_slot():
            claim_owner_row(connection, kind="restore", run_id=REQUEST)
        assert tuple(connection.execute("SELECT kind, run_id FROM owner").fetchone()) == ("restore", REQUEST)
    finally:
        connection.close()


def test_block_during_the_drain_should_not_be_undone(accepted: SimpleNamespace) -> None:
    controller = accepted.session.controller

    class Adapter:
        name = "synthetic"

        async def stop_and_drain(self, _timeout: float) -> maintenance.AdapterDrainResult:
            controller.mark_blocked()
            return maintenance.AdapterDrainResult(backend=self.name, drained=True)

    controller.register_drain_adapter(Adapter())
    assert not asyncio.run(controller.drain_for_maintenance(timeout=20)).drained
    _assert_closed(controller.snapshot())


def test_cancelled_drain_should_own_the_engine_shutdown_until_it_ends(
    accepted: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    controller = accepted.session.controller
    entered, release = threading.Event(), threading.Event()
    real = database.quiesce_engine_for_maintenance

    def held(**kwargs: Any) -> Any:
        entered.set()
        assert release.wait(30)
        return real(**kwargs)

    monkeypatch.setattr(database, "quiesce_engine_for_maintenance", held)

    async def scenario() -> None:
        task = asyncio.create_task(controller.drain_for_maintenance(timeout=20))
        try:
            assert await asyncio.to_thread(entered.wait, 20)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            assert controller.has_owned_work()
            assert controller.snapshot().state == "blocked"
        finally:
            release.set()

    asyncio.run(scenario())
    assert not controller.has_owned_work()


def test_revoked_administrator_should_neither_stop_the_service_nor_cause_a_copy(
    accepted: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    copies: list[str] = []
    monkeypatch.setattr(
        recovery_service.SystemRecoveryService,
        "create_pre_protection",
        lambda _self, request_id: copies.append(request_id),
    )
    connection = sqlite3.connect(accepted.config.db_path, isolation_level=None)
    connection.execute("UPDATE user SET is_admin=0 WHERE id=1")
    connection.close()
    state = _run(accepted)
    assert copies == []
    assert _phase(accepted) == "aborted_before_switch"
    assert (state.state, len(accepted.hosts)) == ("normal", 1)


def test_thread_that_cannot_be_created_should_release_its_ticket(
    accepted: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("synthetic thread failure")

    loop = asyncio.new_event_loop()
    coordinator = RecoveryCoordinator(SimpleNamespace(), accepted.session, accepted.config, loop=loop)
    try:
        with monkeypatch.context() as patch:
            patch.setattr(threading, "Thread", fail)
            with pytest.raises(RuntimeError):
                coordinator.start(REQUEST)
    finally:
        loop.close()
    assert accepted.session.controller.snapshot().active_coordinator == 0


def test_missing_receipt_should_keep_maintenance_closed(
    accepted: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = RecoveryCoordinator._restore
    removed: list[str] = []

    def lose_receipt(self: Any, *args: Any) -> str:
        phase = real(self, *args)
        for path in (Path(accepted.config.system_backup_root) / "recovery" / "receipts").iterdir():
            removed.append(path.name)
            path.unlink()
        return phase

    monkeypatch.setattr(RecoveryCoordinator, "_restore", lose_receipt)
    state = _run(accepted)
    assert removed and _phase(accepted) == "completed"
    _assert_closed(state)


def _fail_protection(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("synthetic failure before the fence")

    monkeypatch.setattr(recovery_service.SystemRecoveryService, "create_pre_protection", fail)


@pytest.mark.parametrize("aborted", [False, True])
def test_requests_should_wait_until_the_background_jobs_are_back(
    accepted: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, aborted: bool
) -> None:
    refused: list[str] = []
    real = jobs.restart_background_jobs

    def restart(app: Any) -> bool:
        try:
            accepted.session.controller.acquire_request().close()
        except maintenance.AdmissionClosed as exc:
            refused.append(exc.public_code)
        return real(app)

    if aborted:
        _fail_protection(monkeypatch)
    monkeypatch.setattr(jobs, "restart_background_jobs", restart)
    assert _run(accepted).state == "normal"
    assert refused == ["recovery_in_progress"]
    accepted.session.controller.acquire_request().close()


def test_aborted_restore_without_background_jobs_should_stay_closed(
    accepted: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fail_protection(monkeypatch)
    monkeypatch.setattr(jobs, "restart_background_jobs", lambda _app: False)
    _assert_closed(_run(accepted))
    assert _phase(accepted) == "aborted_before_switch"


def test_slow_background_jobs_should_not_close_the_restored_service(
    accepted: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = jobs.restart_background_jobs

    def slow(app: Any) -> bool:
        time.sleep(1.5)
        return real(app)

    monkeypatch.setattr(coordinator_module, "_LOOP_MARGIN_SECONDS", 0.1)
    monkeypatch.setattr(jobs, "restart_background_jobs", slow)
    assert _run(accepted).state == "normal"
    assert _phase(accepted) == "completed"


@pytest.mark.parametrize(
    ("method", "phase"), [("create_pre_protection", "aborted_before_switch"), ("_switch_resources", "completed")]
)
def test_shutdown_should_stop_before_the_fence_and_finish_after_it(
    accepted: SimpleNamespace,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    method: str,
    phase: str,
) -> None:
    real = getattr(recovery_service.SystemRecoveryService, method)

    def stopping(self: Any, *args: Any, **kwargs: Any) -> Any:
        accepted.coordinator.request_stop()
        return real(self, *args, **kwargs)

    monkeypatch.setattr(recovery_service.SystemRecoveryService, method, stopping)
    _assert_closed(_run(accepted))
    assert _phase(accepted) == phase
    assert len(accepted.hosts) == 1
    # An ordinary stop is no error; nobody should be told to restart because of it.
    assert [item.getMessage() for item in caplog.records if item.levelno >= logging.ERROR] == []
    with pytest.raises(StartupRecoveryRefused) as caught:
        accepted.coordinator.start(REQUEST)
    assert caught.value.reason_code == "stopping"
    accepted.session.shutdown()
    restarted = run_application(accepted.config)
    try:
        assert restarted.mode == "normal", restarted.reason_code
    finally:
        restarted.shutdown()


def test_time_limit_before_the_fence_should_abort(accepted: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(coordinator_module, "_BEFORE_FENCE_SECONDS", 0.0)
    _run(accepted)
    assert _phase(accepted) == "aborted_before_switch"
    assert _projects(accepted.config) == accepted.before


def test_exit_inside_the_thread_should_leave_a_trace(
    accepted: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def leave(*_args: Any) -> None:
        raise SystemExit(3)

    monkeypatch.setattr(RecoveryCoordinator, "_restore", leave)
    _assert_closed(_run(accepted))
    assert "SystemExit" in caplog.text and "restart the application" in caplog.text


def test_aborted_restore_should_not_serve_data_changed_since_the_drain(
    accepted: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    def change_and_fail(*_args: Any, **_kwargs: Any) -> None:
        connection = sqlite3.connect(accepted.config.db_path, isolation_level=None)
        connection.execute("UPDATE project SET name=name || ' late' WHERE id=1")
        connection.close()
        raise RuntimeError("synthetic failure before the fence")

    monkeypatch.setattr(recovery_service.SystemRecoveryService, "create_pre_protection", change_and_fail)
    _assert_closed(_run(accepted))
    assert _phase(accepted) == "aborted_before_switch"


@pytest.mark.parametrize("method", ["create_pre_protection", "stage_target", "_write_switch_plan"])
@pytest.mark.parametrize("cause", ["stop", "time"])
def test_late_stop_before_the_fence_should_abort_and_leave_a_clean_restart(
    accepted: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, method: str, cause: str
) -> None:
    real = getattr(recovery_service.SystemRecoveryService, method)

    def stopping(self: Any, *args: Any, **kwargs: Any) -> Any:
        result = real(self, *args, **kwargs)
        if cause == "stop":
            accepted.coordinator.request_stop()
        else:
            accepted.coordinator._deadline = 0.0
        return result

    monkeypatch.setattr(recovery_service.SystemRecoveryService, method, stopping)
    counter = accepted.session.snapshot.counter
    _run(accepted)
    assert _phase(accepted) == "aborted_before_switch"
    assert _projects(accepted.config) == accepted.before
    assert accepted.session.provider.snapshot().counter == counter
    accepted.session.shutdown()
    restarted = run_application(accepted.config)
    try:
        assert restarted.mode == "normal", restarted.reason_code
    finally:
        restarted.shutdown()


def test_stop_at_the_last_moment_should_still_prevent_the_switch(
    accepted: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = RecoveryCoordinator._enter_fence

    def entering(self: Any) -> None:
        self.request_stop()
        real(self)

    monkeypatch.setattr(RecoveryCoordinator, "_enter_fence", entering)
    counter = accepted.session.snapshot.counter
    _assert_closed(_run(accepted))
    assert _phase(accepted) == "aborted_before_switch"
    assert _projects(accepted.config) == accepted.before
    assert accepted.session.provider.snapshot().counter == counter


@pytest.mark.parametrize("aborted", [False, True])
def test_stop_during_the_reopen_checks_should_keep_the_service_closed(
    accepted: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, aborted: bool
) -> None:
    real = database.reopen_engine_after_abort

    def reopening() -> None:
        accepted.coordinator.request_stop()
        real()

    if aborted:
        _fail_protection(monkeypatch)
    monkeypatch.setattr(database, "reopen_engine_after_abort", reopening)
    epoch = accepted.session.controller._epoch
    _assert_closed(_run(accepted))
    # Not even open for the background jobs in between.
    assert accepted.session.controller._epoch == epoch
    assert _phase(accepted) == ("aborted_before_switch" if aborted else "completed")


@pytest.mark.parametrize("aborted", [False, True])
def test_stop_while_reopening_should_not_restart_background_jobs(
    accepted: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, aborted: bool
) -> None:
    controller = accepted.session.controller
    name = "reopen_pre_fence" if aborted else "reopen_after_recovery"
    real = getattr(controller, name)

    def reopening(*args: Any, **kwargs: Any) -> None:
        real(*args, **kwargs)
        accepted.coordinator.request_stop()

    if aborted:
        _fail_protection(monkeypatch)
    monkeypatch.setattr(controller, name, reopening)
    _run(accepted)
    assert len(accepted.hosts) == 1
    assert _phase(accepted) == ("aborted_before_switch" if aborted else "completed")


class _FailingSubmit(concurrent.futures.ThreadPoolExecutor):
    """Report a failed submission although the queued work can still be taken by a worker."""

    def __init__(self, *, taken: bool) -> None:
        super().__init__(max_workers=1)
        self.taken, self.items = taken, []

    def submit(self, fn: Any, /, *args: Any, **kwargs: Any) -> Any:
        if self.taken:
            self.items.append(super().submit(fn, *args, **kwargs))
            assert self.started.wait(20)
        else:
            self.items.append(lambda: fn(*args, **kwargs))
        raise RuntimeError("synthetic: can't start new thread")


@pytest.mark.parametrize("kind", ["drain", "quick-round"])
@pytest.mark.parametrize("taken", [True, False])
def test_failed_submission_should_keep_the_ticket_only_while_the_work_runs(
    accepted: SimpleNamespace, taken: bool, kind: str
) -> None:
    controller = accepted.session.controller
    executor = _FailingSubmit(taken=taken)
    executor.started, release, ran = threading.Event(), threading.Event(), []

    def work(_stop: Any = None) -> None:
        ran.append(1)
        executor.started.set()
        assert release.wait(20)

    async def submit() -> None:
        if kind == "drain":
            return await controller._run_owned("synthetic", work)
        parent = controller.acquire_root("synthetic_loop")
        try:
            with maintenance.bind_ticket(parent):
                await jobs._run_round_draining(threading.Event(), work)
        finally:
            parent.close()

    async def scenario() -> None:
        asyncio.get_running_loop().set_default_executor(executor)
        with pytest.raises(RuntimeError, match="synthetic"):
            await submit()
        assert controller.has_owned_work() is taken
        release.set()
        if taken:
            await asyncio.wrap_future(executor.items[0])
        else:
            executor.items[0]()

    asyncio.run(scenario())
    assert len(ran) == int(taken)
    assert not controller.has_owned_work()


def test_job_cancelled_before_its_first_step_should_release_its_ticket(accepted: SimpleNamespace) -> None:
    controller = accepted.session.controller

    async def scenario() -> None:
        async def never() -> None:
            raise AssertionError("the job must not start")

        task = jobs._create_loop_task(controller.acquire_root("synthetic_loop"), never, "synthetic")
        assert controller.has_owned_work()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await asyncio.sleep(0)

    asyncio.run(scenario())
    assert not controller.has_owned_work()


def test_request_should_be_refused_quickly_while_a_reopen_checks_files(accepted: SimpleNamespace) -> None:
    controller = accepted.session.controller
    held, release = threading.Event(), threading.Event()

    def rebind() -> None:
        held.set()
        assert release.wait(30)

    assert asyncio.run(controller.drain_for_maintenance(timeout=20)).drained
    thread = threading.Thread(target=controller.reopen_after_recovery, args=(rebind,))
    thread.start()
    try:
        assert held.wait(20)
        started = time.monotonic()
        with pytest.raises(maintenance.AdmissionClosed) as caught:
            controller.acquire_request()
        assert time.monotonic() - started < 5
        assert caught.value.public_code == "recovery_in_progress"
    finally:
        release.set()
        thread.join(30)
    controller.acquire_request().close()


def test_request_already_waiting_should_be_refused_when_a_reopen_starts(accepted: SimpleNamespace) -> None:
    controller = accepted.session.controller
    refused: list[str] = []

    def ask() -> None:
        try:
            controller.acquire_request()
        except maintenance.AdmissionClosed as exc:
            refused.append(exc.public_code)

    waiting = threading.Thread(target=ask)
    with controller._cond:
        waiting.start()
        time.sleep(0.3)
        assert waiting.is_alive()
        controller._reopening = True
        try:
            waiting.join(5)
            assert (waiting.is_alive(), refused) == (False, ["recovery_in_progress"])
        finally:
            controller._reopening = False
    waiting.join(5)


@pytest.mark.parametrize("aborted", [False, True])
def test_configuration_changed_during_the_restore_should_keep_the_service_closed(
    accepted: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, aborted: bool
) -> None:
    changed = accepted.config.model_copy(deep=True)
    changed.storage.upload_path = str(Path(accepted.config.upload_path).parent / "elsewhere")
    method = "create_pre_protection" if aborted else "read_authoritative_receipt"
    real = getattr(recovery_service.SystemRecoveryService, method)

    def changing(self: Any, *args: Any, **kwargs: Any) -> Any:
        monkeypatch.setattr(database, "get_config", lambda: changed)
        if aborted:
            raise RuntimeError("synthetic failure before the fence")
        return real(self, *args, **kwargs)

    monkeypatch.setattr(recovery_service.SystemRecoveryService, method, changing)
    _assert_closed(_run(accepted))
    assert _phase(accepted) == ("aborted_before_switch" if aborted else "completed")
    assert len(accepted.hosts) == 1


def test_storage_path_changed_since_the_start_should_stop_the_restore_before_any_copy(
    accepted: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    changed = accepted.config.model_copy(deep=True)
    changed.storage.upload_path = str(Path(accepted.config.upload_path).parent / "elsewhere")
    monkeypatch.setattr(database, "get_config", lambda: changed)
    copies: list[int] = []
    monkeypatch.setattr(
        recovery_service.SystemRecoveryService, "create_pre_protection", lambda *_args: copies.append(1)
    )
    _assert_closed(_run(accepted))
    assert (_phase(accepted), copies) == ("aborted_before_switch", [])


@pytest.mark.parametrize("in_time", [True, False], ids=["ends", "too-slow"])
def test_application_exit_should_wait_for_the_restore_or_keep_the_installation_lock(
    accepted: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, in_time: bool
) -> None:
    import main

    # The start ends the request of the fixture; the next one serves normally.
    accepted.session.shutdown()
    run_application(accepted.config, startup_callbacks()).shutdown()
    _install_main_stubs(monkeypatch, accepted.config, [])
    entered, release = threading.Event(), threading.Event()
    real = RecoveryCoordinator._drain
    seen: list[Any] = []

    def drain(self: Any) -> None:
        real(self)
        entered.set()
        assert (self._stopping if in_time else release).wait(30)

    monkeypatch.setattr(RecoveryCoordinator, "_drain", drain)
    if not in_time:
        monkeypatch.setattr(main, "_RECOVERY_STOP_SECONDS", 0.1)
    app = SimpleNamespace(state=SimpleNamespace())

    async def serve() -> None:
        async with main.lifespan(app):
            session = app.state.recovery_session
            coordinator = bootstrap.recovery_coordinator(app, session)
            assert bootstrap.recovery_coordinator(app, session) is coordinator
            seen.extend([session, coordinator])
            control = SystemRecoveryControl(accepted.config)
            callbacks = accepted.callbacks
            service = SystemRecoveryService(accepted.config, session=session, control=control, callbacks=callbacks)
            _accept(accepted, service, accepted.actor, request_id=SECOND)
            control.close()
            coordinator.start(SECOND)
            assert await asyncio.to_thread(entered.wait, 30)

    asyncio.run(serve())
    session, coordinator = seen
    try:
        assert bootstrap.recovery_coordinator(app, session) is None
        assert (session.lock is None) is in_time
        if not in_time:
            second = run_application(accepted.config)
            assert (second.mode, second.lock) == ("blocked", None)
            second.shutdown()
    finally:
        release.set()
        assert coordinator.join(60)
    assert accepted.control.get_request(SECOND).phase == "aborted_before_switch"
    if not in_time:
        # A real process would end here; this one must hand back its global registrations.
        assert session._shutdown_incomplete
        session._shutdown_incomplete = False
        assert session.shutdown().closed
    restarted = run_application(accepted.config)
    try:
        assert restarted.mode == "normal", restarted.reason_code
    finally:
        restarted.shutdown()
