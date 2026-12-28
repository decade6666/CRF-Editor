"""B-S2b P1 audited drain capture and zero-route staging refusal tests."""

from __future__ import annotations

import ast
import asyncio
import contextlib
import os
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from src.services import system_maintenance as maintenance
from src.services import system_recovery_bootstrap as bootstrap
from src.services.system_recovery_control import SystemRecoveryControl
from src.services.system_recovery_types import RecoveryJournalEntry
from tests.recovery_lifecycle_helpers import (
    create_accepted_request,
    initialize_installation,
    isolated_engine,
    make_lifecycle_config,
)


def _raw_control(config: Any) -> sqlite3.Connection:
    root = Path(os.path.abspath(config.system_backup_root))
    connection = sqlite3.connect(str(root / "control.sqlite3"), timeout=10.0, isolation_level=None)
    connection.row_factory = sqlite3.Row
    return connection


def _transition(config: Any, request_id: str, *phases: str) -> None:
    control = SystemRecoveryControl(config)
    try:
        for phase in phases:
            control.transition_request(request_id, to_phase=phase)
    finally:
        control.close()


def _register_protection(config: Any, request_id: str, *, complete: bool) -> None:
    control = SystemRecoveryControl(config)
    try:
        artifact = control.register_protection_intent(request_id)
        if complete:
            control.complete_protection(
                request_id,
                protection_id=artifact.protection_id,
                manifest_sha256="1" * 64,
                database_bytes=128,
                file_count=1,
                total_bytes=128,
                stored_bytes=129,
            )
    finally:
        control.close()


def _journal(config: Any, request_id: str) -> Any:
    control = SystemRecoveryControl(config)
    try:
        return control.list_journal(request_id)
    finally:
        control.close()


def _journal_events(config: Any, request_id: str) -> tuple[tuple[str, int, str], ...]:
    with contextlib.closing(_raw_control(config)) as raw:
        rows = raw.execute(
            "SELECT event_code, seq, occurred_at FROM recovery_journal WHERE request_id = ? ORDER BY seq",
            (request_id,),
        ).fetchall()
    return tuple((row["event_code"], row["seq"], row["occurred_at"]) for row in rows)


def _update_sql(config: Any, statement: str, params: tuple[Any, ...]) -> None:
    with contextlib.closing(_raw_control(config)) as raw:
        raw.execute(statement, params)


class _VerifyOnlyLock:
    def __init__(self) -> None:
        self.calls = 0

    def verify(self) -> None:
        self.calls += 1


class _FailingLock:
    def verify(self) -> None:
        raise bootstrap.BootstrapRefused("lock_replaced")


def _verify_only_lock() -> _VerifyOnlyLock:
    return _VerifyOnlyLock()


@contextlib.contextmanager
def _env(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    with_request: bool = True,
    setup: Any = None,
    attach: Any = "real",
) -> Any:
    config = make_lifecycle_config(tmp_path / "install")
    snapshot = initialize_installation(config)
    request_id = create_accepted_request(config) if with_request else None
    if setup is not None:
        setup(config, request_id)
    lock = None
    if attach == "real":
        lock = bootstrap.acquire_process_lock(config.db_path)
    try:
        with isolated_engine(monkeypatch, config) as database:
            controller = maintenance.MaintenanceController(config=config)
            if attach == "real":
                controller.attach_process_lock(lock)
            elif attach == "verify_only":
                controller.attach_process_lock(_verify_only_lock())
            with maintenance.install_controller(controller):
                yield SimpleNamespace(
                    config=config,
                    request_id=request_id,
                    controller=controller,
                    database=database,
                    lock=lock,
                    snapshot=snapshot,
                )
    finally:
        if lock is not None:
            lock.release()


def _drain(env: Any, timeout: float = 10.0) -> Any:
    return asyncio.run(env.controller.drain_for_maintenance(timeout=timeout))


def _assert_state_refused(env: Any, result: Any) -> None:
    assert result.drained is False
    assert result.reason_code == "state_refused"
    assert env.controller._drain_proof is None
    snapshot = env.controller.snapshot()
    assert snapshot.admission_open is False
    assert snapshot.engine_allowed is False
    assert snapshot.public_code == "recovery_blocked"


def _assert_reopen_refused(env: Any) -> None:
    epoch = env.controller.snapshot().epoch
    with pytest.raises(maintenance.MaintenanceStateError):
        env.controller.reopen_pre_fence()
    snapshot = env.controller.snapshot()
    assert snapshot.admission_open is False
    assert snapshot.engine_allowed is False
    assert snapshot.epoch == epoch


@pytest.mark.unit
def test_drain_proof_defaults_for_additive_bindings() -> None:
    proof = maintenance._DrainProof(
        config=object(),
        snapshot=None,
        status="normal",
        request_total=0,
        requests=(),
        active_journals=(),
    )
    assert proof.config_paths is None
    assert proof.process_lock is None
    assert proof.live_baseline is None
    assert proof.active_journal_prefixes == ()


@pytest.mark.unit
def test_audit_require_and_deadline_should_fail_closed() -> None:
    maintenance._audit_require(True, "ignored")
    with pytest.raises(maintenance.MaintenanceStateError, match="ignored"):
        maintenance._audit_require(False, "ignored")
    maintenance._audit_check_deadline(None)
    maintenance._audit_check_deadline(time.monotonic() + 60)
    with pytest.raises(maintenance.MaintenanceStateError, match="deadline expired"):
        maintenance._audit_check_deadline(time.monotonic() - 1)


@pytest.mark.unit
def test_audit_prefix_validation_should_accept_exact_cuts_and_refuse_malformed_history() -> None:
    request_id = "a" * 32
    when = "2026-12-17T12:00:00Z"
    valid_cases = (
        ("accepted", ("accepted",)),
        ("admission_closed", ("accepted", "admission_closed")),
        ("quiescent", ("accepted", "admission_closed", "quiescent")),
        ("quiescent", ("accepted", "admission_closed", "quiescent", "protection_started")),
        (
            "protection_verified",
            ("accepted", "admission_closed", "quiescent", "protection_started", "protection_verified"),
        ),
    )
    for phase, codes in valid_cases:
        entries = tuple(
            RecoveryJournalEntry(request_id=request_id, seq=index, event_code=code, occurred_at=when)
            for index, code in enumerate(codes, start=1)
        )
        maintenance._audit_validate_prefix(request_id, phase, entries, len(entries))
    entry = RecoveryJournalEntry(request_id=request_id, seq=1, event_code="accepted", occurred_at=when)
    with pytest.raises(maintenance.MaintenanceStateError):
        maintenance._audit_validate_prefix(request_id, "accepted", [entry], 1)
    with pytest.raises(maintenance.MaintenanceStateError):
        maintenance._audit_validate_prefix(request_id, "accepted", (entry,), 2)
    with pytest.raises(maintenance.MaintenanceStateError):
        maintenance._audit_validate_prefix(request_id, "accepted", (entry,), 0)
    with pytest.raises(maintenance.MaintenanceStateError):
        maintenance._audit_validate_prefix("b" * 32, "accepted", (entry,), 1)
    wrong_phase = (RecoveryJournalEntry(request_id=request_id, seq=1, event_code="accepted", occurred_at=when),)
    with pytest.raises(maintenance.MaintenanceStateError):
        maintenance._audit_validate_prefix(request_id, "quiescent", wrong_phase, 1)


@pytest.mark.unit
def test_audit_owner_request_validation_should_refuse_outcome_rollback_or_generation_drift() -> None:
    snapshot = SimpleNamespace(generation="g" * 64)
    valid = SimpleNamespace(outcome=None, rollback_attempts_used=0, generation="g" * 64)
    maintenance._audit_validate_owner_request(valid, snapshot)
    with pytest.raises(maintenance.MaintenanceStateError):
        maintenance._audit_validate_owner_request(
            SimpleNamespace(outcome="completed", rollback_attempts_used=0, generation="g" * 64), snapshot
        )
    with pytest.raises(maintenance.MaintenanceStateError):
        maintenance._audit_validate_owner_request(
            SimpleNamespace(outcome=None, rollback_attempts_used=1, generation="g" * 64), snapshot
        )
    with pytest.raises(maintenance.MaintenanceStateError):
        maintenance._audit_validate_owner_request(
            SimpleNamespace(outcome=None, rollback_attempts_used=0, generation="h" * 64), snapshot
        )


@pytest.mark.unit
def test_audit_closed_gates_should_require_registered_in_progress_closed_state() -> None:
    controller = maintenance.MaintenanceController()
    controller._admission_open = False
    controller._engine_allowed = False
    controller._public_code = maintenance.MAINTENANCE_RECOVERY_IN_PROGRESS
    with install_active_controller(controller):
        maintenance._audit_validate_closed_gates(controller)
        controller._admission_open = True
        with pytest.raises(maintenance.MaintenanceStateError):
            maintenance._audit_validate_closed_gates(controller)
        controller._admission_open = False
        controller._engine_allowed = True
        with pytest.raises(maintenance.MaintenanceStateError):
            maintenance._audit_validate_closed_gates(controller)
        controller._engine_allowed = False
        controller._public_code = maintenance.MAINTENANCE_RECOVERY_BLOCKED
        with pytest.raises(maintenance.MaintenanceStateError):
            maintenance._audit_validate_closed_gates(controller)
        controller._public_code = maintenance.MAINTENANCE_RECOVERY_IN_PROGRESS
        controller._owner_pid = 0
        with pytest.raises(maintenance.MaintenanceStateError):
            maintenance._audit_validate_closed_gates(controller)
    controller._owner_pid = os.getpid()
    with pytest.raises(maintenance.MaintenanceStateError):
        maintenance._audit_validate_closed_gates(controller)


def install_active_controller(controller: Any) -> Any:
    return maintenance.install_controller(controller)


@pytest.mark.unit
def test_audit_quiescence_should_allow_coordinator_root_and_refuse_other_activity() -> None:
    empty = maintenance.MaintenanceController()
    maintenance._audit_validate_quiescence_locked(empty)

    coordinator = maintenance.MaintenanceController()
    root = coordinator.acquire_coordinator("coordinator")
    maintenance._audit_validate_quiescence_locked(coordinator)
    child = coordinator.open_child(root, "coordinator-child")
    with pytest.raises(maintenance.MaintenanceStateError):
        maintenance._audit_validate_quiescence_locked(coordinator)
    child.close()
    root.close()

    worker_controller = maintenance.MaintenanceController()
    worker_root = worker_controller.acquire_coordinator("coordinator")
    completion = threading.Event()
    worker_controller.attach_worker(worker_root, maintenance.CompletionSignalledWorker(completion))
    with pytest.raises(maintenance.MaintenanceStateError):
        maintenance._audit_validate_quiescence_locked(worker_controller)
    completion.set()
    worker_root.close()

    ordinary = maintenance.MaintenanceController()
    ticket = ordinary.acquire_root("http_request")
    with pytest.raises(maintenance.MaintenanceStateError):
        maintenance._audit_validate_quiescence_locked(ordinary)
    ticket.close()


@pytest.mark.unit
def test_audit_lock_registry_should_validate_exact_type_path_identity_and_registration(
    tmp_path: Path,
) -> None:
    config = make_lifecycle_config(tmp_path / "lockenv")
    initialize_installation(config)
    expected = Path(config.db_path).parent / bootstrap.LOCK_NAME
    handle = bootstrap.acquire_process_lock(config.db_path)
    try:
        maintenance._audit_validate_lock_registry(handle, expected)
        with pytest.raises(maintenance.MaintenanceStateError):
            maintenance._audit_validate_lock_registry(_VerifyOnlyLock(), expected)
        wrong_path = bootstrap.ProcessLockHandle(Path(str(expected) + ".other"), -1, os.getpid(), (0, 0))
        with pytest.raises(maintenance.MaintenanceStateError):
            maintenance._audit_validate_lock_registry(wrong_path, expected)
        closed = bootstrap.ProcessLockHandle(expected, -1, os.getpid(), (0, 0))
        closed._closed = True
        with pytest.raises(maintenance.MaintenanceStateError):
            maintenance._audit_validate_lock_registry(closed, expected)
        wrong_pid = bootstrap.ProcessLockHandle(expected, -1, os.getpid() + 1, (0, 0))
        with pytest.raises(maintenance.MaintenanceStateError):
            maintenance._audit_validate_lock_registry(wrong_pid, expected)
        invalid_fd = bootstrap.ProcessLockHandle(expected, -1, os.getpid(), (0, 0))
        with pytest.raises(maintenance.MaintenanceStateError, match="verification failed"):
            maintenance._audit_validate_lock_registry(invalid_fd, expected)
        descriptor = os.open(expected, os.O_RDONLY | os.O_NOFOLLOW)
        try:
            info = os.fstat(descriptor)
            unregistered = bootstrap.ProcessLockHandle(
                expected, descriptor, os.getpid(), (int(info.st_dev), int(info.st_ino))
            )
            unregistered.verify()
            with pytest.raises(maintenance.MaintenanceStateError, match="not registered"):
                maintenance._audit_validate_lock_registry(unregistered, expected)
        finally:
            os.close(descriptor)
    finally:
        handle.release()


@pytest.mark.unit
def test_audit_lexical_binding_should_refuse_wrong_type_and_root_drift(tmp_path: Path) -> None:
    from src.services.system_recovery_artifact_inventory import _LexicalPaths, _lexical_paths

    config = make_lifecycle_config(tmp_path / "paths")
    paths = _lexical_paths(config)
    assert type(paths) is _LexicalPaths
    assert maintenance._audit_validate_lexical_binding(config, paths) is paths
    with pytest.raises(maintenance.MaintenanceStateError):
        maintenance._audit_validate_lexical_binding(config, object())
    config.storage.upload_path = str(tmp_path / "changed-uploads")
    with pytest.raises(maintenance.MaintenanceStateError):
        maintenance._audit_validate_lexical_binding(config, paths)


@pytest.mark.unit
def test_audit_page_identity_validation_should_refuse_duplicates_and_malformed_ids() -> None:
    valid = SimpleNamespace(items=(SimpleNamespace(request_id="a" * 32), SimpleNamespace(request_id="b" * 32)))
    maintenance._audit_validate_page_identities(valid)
    with pytest.raises(maintenance.MaintenanceStateError):
        maintenance._audit_validate_page_identities(
            SimpleNamespace(items=(SimpleNamespace(request_id="a" * 32), SimpleNamespace(request_id="a" * 32)))
        )
    with pytest.raises(maintenance.MaintenanceStateError):
        maintenance._audit_validate_page_identities(SimpleNamespace(items=(SimpleNamespace(request_id="bad"),)))


@pytest.mark.unit
def test_audit_sample_boundary_should_check_lock_and_helpers(tmp_path: Path) -> None:
    config = make_lifecycle_config(tmp_path / "boundary")
    initialize_installation(config)
    expected = Path(config.db_path).parent / bootstrap.LOCK_NAME
    lock = bootstrap.acquire_process_lock(config.db_path)
    controller = maintenance.MaintenanceController(config=config)
    controller._admission_open = False
    controller._engine_allowed = False
    controller._public_code = maintenance.MAINTENANCE_RECOVERY_IN_PROGRESS
    controller._process_lock = lock
    try:
        with install_active_controller(controller):
            with pytest.raises(maintenance.MaintenanceStateError, match="lock changed"):
                maintenance._audit_sample_candidate_boundary_locked(
                    controller, config=config, sampled_lock=object(), expected_lock_path=expected
                )
            maintenance._audit_sample_candidate_boundary_locked(
                controller, config=config, sampled_lock=lock, expected_lock_path=expected
            )
    finally:
        lock.release()


@pytest.mark.unit
def test_audit_sample_boundary_should_require_controller_config_identity(tmp_path: Path) -> None:
    config = make_lifecycle_config(tmp_path / "identity")
    initialize_installation(config)
    expected = Path(config.db_path).parent / bootstrap.LOCK_NAME
    lock = bootstrap.acquire_process_lock(config.db_path)
    controller = maintenance.MaintenanceController(config=config)
    controller._admission_open = False
    controller._engine_allowed = False
    controller._public_code = maintenance.MAINTENANCE_RECOVERY_IN_PROGRESS
    controller._process_lock = lock
    try:
        with install_active_controller(controller):
            replaced = SimpleNamespace(storage=config.storage, database=config.database)
            with pytest.raises(maintenance.MaintenanceStateError, match="candidate controller config identity changed"):
                maintenance._audit_sample_candidate_boundary_locked(
                    controller, config=replaced, sampled_lock=lock, expected_lock_path=expected
                )
            with pytest.raises(maintenance.MaintenanceStateError, match="lock changed"):
                maintenance._audit_sample_candidate_boundary_locked(
                    controller, config=config, sampled_lock=object(), expected_lock_path=expected
                )
    finally:
        lock.release()


@pytest.mark.unit
@pytest.mark.parametrize(
    "case", ["page_incomplete", "page_duplicate", "page_malformed", "owner_missing", "journal_incomplete", "valid"]
)
def test_audit_candidate_control_observation_should_bound_and_close(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    from src.services import system_recovery_control as control_module

    config = make_lifecycle_config(tmp_path / "observe")
    owner = "a" * 32
    page = SimpleNamespace(items=(SimpleNamespace(request_id=owner),), total=1, limit=100)
    journal = SimpleNamespace(items=(), total=0, limit=100)
    if case == "page_incomplete":
        page = SimpleNamespace(items=(), total=101, limit=100)
    elif case == "page_duplicate":
        row = SimpleNamespace(request_id=owner)
        page = SimpleNamespace(items=(row, row), total=2, limit=100)
    elif case == "page_malformed":
        page = SimpleNamespace(items=(SimpleNamespace(request_id="bad"),), total=1, limit=100)
    elif case == "owner_missing":
        page = SimpleNamespace(items=(SimpleNamespace(request_id="b" * 32),), total=1, limit=100)
    elif case == "journal_incomplete":
        journal = SimpleNamespace(items=(), total=101, limit=100)

    created: list[Any] = []

    class FakeControl:
        def __init__(self, _config: Any) -> None:
            self.closed = False
            created.append(self)

        def maintenance_status(self) -> str:
            return maintenance.MAINTENANCE_RECOVERY_IN_PROGRESS

        def list_requests(self, *, limit: int) -> Any:
            return page

        def list_journal(self, request_id: str, *, limit: int) -> Any:
            return journal

        def count_retained_pairs_for_admission(self, request_id: str) -> int:
            return 0

        def close(self) -> None:
            self.closed = True

    monkeypatch.setattr(control_module, "SystemRecoveryControl", FakeControl)
    if case == "valid":
        result = maintenance._audit_observe_candidate_control(config, owner, time.monotonic() + 60)
        assert result == (maintenance.MAINTENANCE_RECOVERY_IN_PROGRESS, page, (), 0)
    else:
        with pytest.raises(maintenance.MaintenanceStateError):
            maintenance._audit_observe_candidate_control(config, owner, time.monotonic() + 60)
    assert created and created[-1].closed is True
    with pytest.raises(maintenance.MaintenanceStateError, match="deadline expired"):
        maintenance._audit_observe_candidate_control(config, owner, time.monotonic() - 1)


@pytest.mark.unit
def test_cold_imports_should_preserve_order_and_no_eager_service_edges() -> None:
    backend_dir = Path(__file__).resolve().parents[1]
    env = os.environ.copy()
    env["PYTHONPATH"] = str(backend_dir)
    orders = (
        "import src.services.system_maintenance as m",
        "import src.services.system_recovery_bootstrap as b; import src.services.system_maintenance as m",
        "import src.services.system_recovery_control as c; import src.services.system_maintenance as m",
        "import src.services.system_recovery_generation as g; import src.services.system_maintenance as m",
        "import src.services.system_maintenance as m; import src.services.system_recovery_bootstrap as b",
    )
    for script in orders:
        completed = subprocess.run(
            [sys.executable, "-c", script],
            cwd=str(backend_dir),
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        assert completed.returncode == 0, completed.stderr
    probe = """
import sys
import src.services.system_maintenance as m
forbidden = (
    "src.services.system_recovery_bootstrap",
    "src.services.system_recovery_control",
    "src.services.system_recovery_generation",
    "src.services.system_recovery_artifact_inventory",
    "src.services.system_recovery_storage",
    "src.services.system_recovery_artifact_projection",
    "src.services.system_recovery_service",
)
loaded = [name for name in forbidden if name in sys.modules]
assert not loaded, loaded
print("ok")
"""
    completed = subprocess.run(
        [sys.executable, "-c", probe],
        cwd=str(backend_dir),
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    assert completed.stdout.strip() == "ok"


@pytest.mark.unit
def test_maintenance_source_should_not_add_exclusions_type_checking_or_eager_imports() -> None:
    source_path = Path(maintenance.__file__)
    source = source_path.read_text(encoding="utf-8")
    assert "TYPE_CHECKING" not in source
    assert "pragma: no cover" not in source
    tree = ast.parse(source)
    modules = set()
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and node.module:
            modules.add(node.module)
    forbidden = {
        "src.services.system_recovery_bootstrap",
        "src.services.system_recovery_control",
        "src.services.system_recovery_generation",
        "src.services.system_recovery_storage",
        "src.services.system_recovery_artifact_inventory",
        "src.services.system_recovery_artifact_projection",
    }
    assert not (modules & forbidden)
    names = {node.name for node in tree.body if isinstance(node, (ast.FunctionDef, ast.ClassDef))}
    assert all(not name.startswith("_audit_") or name.startswith("_audit_") for name in names)
    assert any(name.startswith("_audit_") for name in names)


@pytest.mark.integration
def test_real_registered_candidate_should_bind_actual_objects_and_reopen_zero_abort_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.services.system_recovery_artifact_inventory import _LexicalPaths, _lexical_paths

    with _env(tmp_path, monkeypatch) as env:
        result = _drain(env)
        assert result.drained is True
        assert result.reason_code == "ok"
        proof = env.controller._drain_proof
        assert proof is not None
        assert proof.config is env.config
        assert type(proof.config_paths) is _LexicalPaths
        assert proof.config_paths == _lexical_paths(env.config)
        assert proof.process_lock is env.lock
        assert proof.active_journals == ((env.request_id, 1),)
        journal = _journal(env.config, env.request_id)
        assert proof.active_journal_prefixes == ((env.request_id, journal.items),)
        assert proof.live_baseline == maintenance._capture_live_baseline(env.config)
        assert proof.status == maintenance.MAINTENANCE_RECOVERY_IN_PROGRESS

        _transition(env.config, env.request_id, "aborted_before_switch")
        epoch = env.controller.snapshot().epoch
        env.controller.reopen_pre_fence()
        state = env.controller.snapshot()
        assert state.admission_open is True
        assert state.engine_allowed is True
        assert state.public_code is None
        assert state.epoch == epoch + 1
        assert env.controller._drain_proof is None
        assert env.database.get_engine() is not None
        with pytest.raises(maintenance.MaintenanceStateError):
            env.controller.reopen_pre_fence()


@pytest.mark.integration
@pytest.mark.parametrize(
    ("case", "phases"),
    [
        ("accepted", ()),
        ("admission_closed", ("admission_closed",)),
        ("quiescent", ("admission_closed", "quiescent")),
        ("protection_started", ("admission_closed", "quiescent")),
        ("protection_verified", ("admission_closed", "quiescent")),
    ],
)
def test_candidate_capture_should_accept_each_exact_prefence_snapshot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str, phases: tuple[str, ...]
) -> None:
    def setup(config: Any, request_id: str) -> None:
        if phases:
            _transition(config, request_id, *phases)
        if case == "protection_started":
            _register_protection(config, request_id, complete=False)
        elif case == "protection_verified":
            _register_protection(config, request_id, complete=True)

    with _env(tmp_path, monkeypatch, setup=setup) as env:
        result = _drain(env)
        assert result.drained is True
        proof = env.controller._drain_proof
        assert proof is not None
        assert proof.process_lock is env.lock
        assert proof.config_paths is not None
        assert proof.live_baseline is not None
        journal = _journal(env.config, env.request_id)
        assert proof.active_journal_prefixes == ((env.request_id, journal.items),)
        assert proof.active_journals == ((env.request_id, journal.total),)
        expected_phase = "quiescent" if case == "protection_started" else journal.items[-1].event_code
        assert proof.requests == ((env.request_id, expected_phase),)


@pytest.mark.integration
@pytest.mark.parametrize("kind", ["lockless", "verify_only", "staged_phase", "staged_prefix_event"])
def test_legacy_non_candidate_capture_should_save_prefix_without_baseline_or_binding(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    calls: list[Any] = []

    def fail_if_baseline_called(*args: Any, **kwargs: Any) -> Any:
        calls.append((args, kwargs))
        raise AssertionError("legacy-only capture must not call live baseline")

    monkeypatch.setattr(maintenance, "_capture_live_baseline", fail_if_baseline_called)

    def setup(config: Any, request_id: str) -> None:
        if kind == "staged_phase":
            _transition(config, request_id, "admission_closed", "quiescent", "protection_verified", "staged_verified")
        elif kind == "staged_prefix_event":
            _transition(config, request_id, "admission_closed", "quiescent")
            _update_sql(
                config,
                "UPDATE recovery_journal SET event_code = ? WHERE request_id = ? AND seq = 2",
                ("staged_verified", request_id),
            )

    attach = "none" if kind == "lockless" else ("verify_only" if kind == "verify_only" else "real")
    with _env(tmp_path, monkeypatch, setup=setup, attach=attach) as env:
        result = _drain(env)
        assert result.drained is True
        proof = env.controller._drain_proof
        assert proof is not None
        assert proof.config_paths is None
        assert proof.process_lock is None
        assert proof.live_baseline is None
        journal = _journal(env.config, env.request_id)
        assert proof.active_journals == ((env.request_id, journal.total),)
        assert proof.active_journal_prefixes == ((env.request_id, journal.items),)
    assert calls == []


@pytest.mark.integration
def test_no_request_capture_should_remain_legacy_only_and_timeout_independent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[Any] = []

    def fail_if_baseline_called(*args: Any, **kwargs: Any) -> Any:
        calls.append((args, kwargs))
        raise AssertionError("no-request capture must not call live baseline")

    monkeypatch.setattr(maintenance, "_capture_live_baseline", fail_if_baseline_called)
    with _env(tmp_path, monkeypatch, with_request=False) as env:
        result = _drain(env, timeout=0.0)
        assert result.drained is True
        proof = env.controller._drain_proof
        assert proof is not None
        assert proof.live_baseline is None
        assert proof.config_paths is None
        assert proof.process_lock is None
        assert proof.active_journal_prefixes == ()
    assert calls == []


@pytest.mark.integration
def test_failing_attached_verifier_should_keep_old_capture_and_reopen_refusals(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _env(tmp_path, monkeypatch, attach="none") as env:
        env.controller.attach_process_lock(_FailingLock())
        result = _drain(env)
        _assert_state_refused(env, result)

    with _env(tmp_path / "after", monkeypatch) as env:
        result = _drain(env)
        assert result.drained is True
        env.controller.attach_process_lock(_FailingLock())
        _assert_reopen_refused(env)


@pytest.mark.integration
def test_unregistered_concrete_matching_handle_should_refuse_candidate_drain(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _env(tmp_path, monkeypatch, attach="none") as env:
        real_lock = bootstrap.acquire_process_lock(env.config.db_path)
        descriptor = os.open(real_lock.path, os.O_RDONLY | os.O_NOFOLLOW)
        try:
            info = os.fstat(descriptor)
            forged = bootstrap.ProcessLockHandle(
                real_lock.path, descriptor, os.getpid(), (int(info.st_dev), int(info.st_ino))
            )
            forged.verify()
            with isolated_engine(monkeypatch, env.config):
                controller = maintenance.MaintenanceController(config=env.config)
                controller.attach_process_lock(env.controller._process_lock or forged)
                controller.attach_process_lock(forged)
                with maintenance.install_controller(controller):
                    result = asyncio.run(controller.drain_for_maintenance(timeout=10.0))
                    assert result.drained is False
                    assert result.reason_code == "state_refused"
                    assert controller._drain_proof is None
                    assert controller.snapshot().admission_open is False
                    assert controller.snapshot().engine_allowed is False
        finally:
            os.close(descriptor)
            real_lock.release()


def _insert_duplicate_request(config: Any, source_id: str) -> str:
    new_id = "b" * 32
    with contextlib.closing(_raw_control(config)) as raw:
        row = raw.execute("SELECT * FROM recovery_request WHERE request_id = ?", (source_id,)).fetchone()
        columns = list(row.keys())
        values = [new_id if column == "request_id" else row[column] for column in columns]
        placeholders = ",".join("?" for _ in columns)
        raw.execute(
            f"INSERT INTO recovery_request({','.join(columns)}) VALUES({placeholders})",
            values,
        )
    return new_id


@pytest.mark.integration
@pytest.mark.parametrize(
    "case",
    ["outcome", "rollback_used", "generation", "prefix_duplicate", "prefix_phase_mismatch", "two_active"],
)
def test_candidate_invalid_owner_generation_pages_or_prefix_should_refuse_without_legacy_downgrade(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    def setup(config: Any, request_id: str) -> None:
        if case == "outcome":
            _update_sql(
                config, "UPDATE recovery_request SET outcome = ? WHERE request_id = ?", ("completed", request_id)
            )
        elif case == "rollback_used":
            with contextlib.closing(_raw_control(config)) as raw:
                raw.execute(
                    "INSERT INTO recovery_attempt(request_id,attempt_no,process_instance_id,status,detail_code,"
                    "started_at,deadline_at,finished_at) VALUES(?,?,?,?,?,?,?,?)",
                    (
                        request_id,
                        1,
                        "e" * 32,
                        "verified",
                        None,
                        "2026-12-17T12:00:00Z",
                        "2026-12-17T12:10:00Z",
                        "2026-12-17T12:01:00Z",
                    ),
                )
        elif case == "generation":
            _update_sql(
                config,
                "UPDATE recovery_request SET generation = ? WHERE request_id = ?",
                ("b" * 64, request_id),
            )
        elif case == "prefix_duplicate":
            _transition(config, request_id, "admission_closed")
            _update_sql(
                config,
                "UPDATE recovery_journal SET event_code = ? WHERE request_id = ? AND seq = 2",
                ("accepted", request_id),
            )
        elif case == "prefix_phase_mismatch":
            _transition(config, request_id, "admission_closed")
            _update_sql(config, "UPDATE recovery_request SET phase = ? WHERE request_id = ?", ("quiescent", request_id))
        elif case == "two_active":
            _insert_duplicate_request(config, request_id)

    with _env(tmp_path, monkeypatch, setup=setup) as env:
        result = _drain(env)
        _assert_state_refused(env, result)


def _baseline_mutation_drift(config: Any, controller: Any, request_id: str, drift: str) -> None:
    if drift == "config":
        config.storage.upload_path = str(Path(config.upload_path)) + "-drifted"
    elif drift == "lock":
        controller.attach_process_lock(None)
    elif drift == "request":
        _update_sql(config, "UPDATE recovery_request SET outcome = ? WHERE request_id = ?", ("completed", request_id))
    elif drift == "journal":
        control = SystemRecoveryControl(config)
        try:
            control.append_journal(request_id, "protection_started")
        finally:
            control.close()
    elif drift == "snapshot":
        marker = Path(config.db_path).parent / bootstrap.MARKER_NAME
        marker.write_bytes(b"not-json")
        os.chmod(marker, 0o600)


@pytest.mark.integration
@pytest.mark.parametrize("drift", ["config", "lock", "request", "journal", "snapshot"])
@pytest.mark.parametrize("when", ["before", "after"])
def test_candidate_capture_should_refuse_before_or_after_observation_drift(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, drift: str, when: str
) -> None:
    original = maintenance._capture_live_baseline
    milestones: dict[str, Any] = {
        "mutation_ok": False,
        "mutation_exc": None,
        "baseline_entered": False,
        "baseline_ok": False,
        "baseline_exc": None,
    }

    def record_mutation(config: Any, controller: Any, request_id: str, drift_kind: str) -> None:
        try:
            _baseline_mutation_drift(config, controller, request_id, drift_kind)
        except Exception as exc:  # milestone record, re-raised below
            milestones["mutation_exc"] = exc
            raise
        milestones["mutation_ok"] = True

    with _env(tmp_path, monkeypatch) as env:
        if drift == "config":
            original_upload = env.config.upload_path

        def wrapped(config: Any, *, deadline: float | None = None) -> Any:
            milestones["baseline_entered"] = True
            if when == "before":
                record_mutation(config, env.controller, env.request_id, drift)
            try:
                result = original(config, deadline=deadline)
            except Exception as exc:  # milestone record, re-raised below
                milestones["baseline_exc"] = exc
                raise
            milestones["baseline_ok"] = True
            if when == "after":
                record_mutation(config, env.controller, env.request_id, drift)
            return result

        monkeypatch.setattr(maintenance, "_capture_live_baseline", wrapped)
        result = _drain(env)
        _assert_state_refused(env, result)
        assert milestones["baseline_entered"] is True
        assert milestones["mutation_exc"] is None, f"drift mutation itself failed: {milestones['mutation_exc']!r}"
        assert milestones["mutation_ok"] is True
        if drift == "config":
            assert env.config.storage.upload_path == original_upload + "-drifted"
            assert env.config.upload_path != original_upload
        if when == "after":
            assert milestones["baseline_ok"] is True, "baseline must have actually completed before drift"


@pytest.mark.integration
@pytest.mark.parametrize("when", ["before", "after"])
def test_candidate_capture_should_refuse_real_config_replacement_around_baseline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, when: str
) -> None:
    """Real reference-replacement regression: a distinct deepcopy of the SAME four
    paths swapped into ``controller._config`` around a REAL baseline must refuse."""
    import copy

    original = maintenance._capture_live_baseline
    milestones: dict[str, Any] = {
        "baseline_entered": False,
        "baseline_ok": False,
        "replacement_done": False,
        "replacement_exc": None,
    }

    with _env(tmp_path, monkeypatch) as env:
        drifted = copy.deepcopy(env.config)
        assert drifted is not env.config
        assert drifted.storage.upload_path == env.config.storage.upload_path
        assert drifted.db_path == env.config.db_path

        def replace_controller_config() -> None:
            try:
                env.controller._config = drifted
                milestones["replacement_done"] = True
            except Exception as exc:  # milestone record, re-raised below
                milestones["replacement_exc"] = exc
                raise

        def wrapped(config: Any, *, deadline: float | None = None) -> Any:
            milestones["baseline_entered"] = True
            if when == "before":
                replace_controller_config()
            assert config is env.config, "candidate binding must still reference the original config object"
            result = original(config, deadline=deadline)
            milestones["baseline_ok"] = True
            if when == "after":
                replace_controller_config()
            return result

        monkeypatch.setattr(maintenance, "_capture_live_baseline", wrapped)
        result = _drain(env)
        _assert_state_refused(env, result)
        assert milestones["baseline_entered"] is True
        assert milestones["replacement_exc"] is None, f"replacement failed: {milestones['replacement_exc']!r}"
        assert milestones["replacement_done"] is True
        assert env.controller._config is drifted
        if when == "after":
            assert milestones["baseline_ok"] is True, "real baseline must complete before replacement"


@pytest.mark.integration
def test_candidate_deadline_should_expire_synchronously_without_baseline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[Any] = []
    original = maintenance._capture_live_baseline

    def spy(config: Any, *, deadline: float | None = None) -> Any:
        calls.append(deadline)
        return original(config, deadline=deadline)

    monkeypatch.setattr(maintenance, "_capture_live_baseline", spy)
    with _env(tmp_path / "drain", monkeypatch) as env:
        result = _drain(env, timeout=0.0)
        _assert_state_refused(env, result)
    assert calls == []

    with _env(tmp_path / "direct", monkeypatch) as env:
        with pytest.raises(maintenance.MaintenanceStateError, match="deadline expired"):
            env.controller._capture_drain_proof(deadline=time.monotonic() - 1)


@pytest.mark.integration
def test_candidate_should_refuse_coordinator_child_and_worker_while_allowing_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _env(tmp_path / "child", monkeypatch) as env:
        root = env.controller.acquire_coordinator("coordinator")
        child = env.controller.open_child(root, "coordinator-child")
        result = _drain(env)
        _assert_state_refused(env, result)
        child.close()
        root.close()

    with _env(tmp_path / "worker", monkeypatch) as env:
        root = env.controller.acquire_coordinator("coordinator")
        completion = threading.Event()
        env.controller.attach_worker(root, maintenance.CompletionSignalledWorker(completion))
        result = _drain(env)
        _assert_state_refused(env, result)
        completion.set()
        root.close()

    with _env(tmp_path / "root", monkeypatch) as env:
        root = env.controller.acquire_coordinator("coordinator")
        result = _drain(env)
        assert result.drained is True
        assert env.controller._drain_proof is not None
        root.close()


@pytest.mark.integration
@pytest.mark.parametrize("case", ["staged_phase", "staged_prefix", "current_prefix", "progressed_after_drain"])
def test_zero_route_q4_and_progressed_history_should_refuse_reopen(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    def setup(config: Any, request_id: str) -> None:
        if case == "staged_phase":
            _transition(config, request_id, "admission_closed", "quiescent", "protection_verified", "staged_verified")
        elif case == "staged_prefix":
            _transition(config, request_id, "admission_closed", "quiescent")
            _update_sql(
                config,
                "UPDATE recovery_journal SET event_code = ? WHERE request_id = ? AND seq = 2",
                ("staged_verified", request_id),
            )

    with _env(tmp_path, monkeypatch, setup=setup) as env:
        result = _drain(env)
        assert result.drained is True
        if case == "current_prefix":
            _update_sql(
                env.config,
                "UPDATE recovery_journal SET event_code = ? WHERE request_id = ? AND seq = 1",
                ("staged_verified", env.request_id),
            )
            _transition(env.config, env.request_id, "aborted_before_switch")
        elif case == "progressed_after_drain":
            _transition(env.config, env.request_id, "admission_closed", "aborted_before_switch")
        else:
            _transition(env.config, env.request_id, "aborted_before_switch")
        _assert_reopen_refused(env)


@pytest.mark.integration
def test_staged_before_drain_should_refuse_even_with_zero_artifacts_after_abort(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def setup(config: Any, request_id: str) -> None:
        _transition(config, request_id, "admission_closed", "quiescent", "protection_verified", "staged_verified")

    with _env(tmp_path, monkeypatch, setup=setup) as env:
        result = _drain(env)
        assert result.drained is True
        assert env.controller._drain_proof is not None
        assert env.controller._drain_proof.live_baseline is None
        _transition(env.config, env.request_id, "aborted_before_switch")
        _assert_reopen_refused(env)


def _p2_prepared(tmp_path: Path, *, state: str = "verified", owner: str = "a" * 32, manifest: str = "b" * 64) -> Any:
    from src.services import system_recovery_generation as generation
    from src.services.system_recovery_artifact_inventory import _lexical_paths
    from src.services.system_recovery_control import SystemRecoveryControl

    config = make_lifecycle_config(tmp_path / "install")
    initialize_installation(config)
    owner = create_accepted_request(config, request_id=owner)
    snapshot = generation.inspect_installation(config).snapshot
    assert snapshot is not None
    control = SystemRecoveryControl(config)
    try:
        if state == "verified":
            control.transition_request(owner, to_phase="admission_closed")
            control.transition_request(owner, to_phase="quiescent")
            artifact = control.register_protection_intent(owner)
            artifact = control.complete_protection(
                owner,
                protection_id=artifact.protection_id,
                manifest_sha256=manifest,
                database_bytes=1,
                file_count=0,
                total_bytes=1,
                stored_bytes=2,
            )
        else:
            control.transition_request(owner, to_phase="admission_closed")
            control.transition_request(owner, to_phase="quiescent")
            artifact = control.register_protection_intent(owner)
    finally:
        control.close()
    return SimpleNamespace(
        config=config,
        paths=_lexical_paths(config),
        owner=owner,
        snapshot=snapshot,
        artifact=artifact,
        root=Path(config.system_backup_root),
    )


def _p2_manual(
    tmp_path: Path, *, owner: str = "a" * 32, manifest: str | None = "b" * 64, state: str = "verified"
) -> Any:
    from src.services.system_recovery_types import ProtectionArtifact

    install = tmp_path / "manual-install"
    config = make_lifecycle_config(install)
    snapshot = initialize_installation(config)
    from src.services.system_recovery_artifact_inventory import _LexicalPaths

    root = tmp_path / "manual-root"
    root.mkdir(mode=0o700)
    paths = _LexicalPaths(
        db_path=str(config.db_path),
        upload_path=str(config.storage.upload_path),
        design_history_path=str(config.storage.design_history_path),
        system_backup_root=str(root),
    )
    artifact = ProtectionArtifact(
        protection_id="c" * 32,
        request_id=owner,
        pair_id="p" * 32,
        state=state,
        installation_id=snapshot.installation_id,
        control_id=snapshot.control_id,
        pre_counter=snapshot.counter,
        pre_generation=snapshot.generation,
        manifest_sha256=manifest,
        database_bytes=1 if state == "verified" else None,
        file_count=0 if state == "verified" else None,
        total_bytes=1 if state == "verified" else None,
        stored_bytes=2 if state == "verified" else None,
        created_at="2026-12-20T00:00:00Z",
        verified_at="2026-12-20T00:00:01Z" if state == "verified" else None,
    )
    return SimpleNamespace(config=config, paths=paths, owner=owner, snapshot=snapshot, artifact=artifact, root=root)


def _p2_document(observation_state: Any, *, authority: str = "tentative") -> dict[str, Any]:
    artifact = observation_state.artifact
    snapshot = observation_state.snapshot
    owner = observation_state.owner
    return {
        "format": "system-recovery-receipt-v1",
        "outcome": "aborted_before_switch",
        "direction": "pre_fence_abort",
        "request_id": owner,
        "protection_id": artifact.protection_id,
        "manifest_sha256": artifact.manifest_sha256,
        "binding_digest": None,
        "plan_sha256": None,
        "state_digest": None,
        "generation": snapshot.generation,
        "control_phase": "protection_verified" if authority == "tentative" else "aborted_before_switch",
        "rollback_attempt": None,
        "authority": authority,
        "created_at": "2026-12-20T00:00:00Z",
    }


def _p2_canonical(document: dict[str, Any]) -> bytes:
    from src.services.system_recovery_types import canonical_bytes

    return canonical_bytes(document)


def _p2_receipts(state: Any, *, recovery: bool = True, receipts: bool = True) -> Path:
    from tests.recovery_lifecycle_helpers import prepare_private_dir

    root = state.root
    if recovery:
        prepare_private_dir(root / "recovery")
    if receipts:
        prepare_private_dir(root / "recovery" / "receipts")
    return root / "recovery" / "receipts"


def _p2_write(state: Any, raw: bytes, *, mode: int = 0o600, owner: str | None = None) -> Path:
    directory = _p2_receipts(state)
    path = directory / f"{owner or state.owner}-aborted.json"
    path.write_bytes(raw)
    os.chmod(path, mode)
    return path


def _p2_observe(state: Any, **overrides: Any) -> Any:
    args = {
        "paths": state.paths,
        "owner_id": state.owner,
        "snapshot": state.snapshot,
        "artifact": state.artifact,
        "deadline": None,
    }
    args.update(overrides)
    return maintenance._audit_observe_abort_receipt(**args)


def _p2_expect_refusal(state: Any, **overrides: Any) -> None:
    with pytest.raises(maintenance.MaintenanceStateError) as info:
        _p2_observe(state, **overrides)
    assert str(info.value) == "abort receipt observation is unprovable"
    assert isinstance(info.value.__cause__, BaseException)


def _p2_paths_with(state: Any, root: Any) -> Any:
    import dataclasses

    return dataclasses.replace(state.paths, system_backup_root=root)


def _p2_chain_pairs(path: Path) -> tuple[tuple[int, int], ...]:
    from pathlib import Path as _Path

    parts = path.parts
    anchor = os.stat(parts[0])
    pairs = [(anchor.st_dev, anchor.st_ino)]
    current = _Path(parts[0])
    for part in parts[1:]:
        current = current / part
        info = os.stat(current)
        pairs.append((info.st_dev, info.st_ino))
    return tuple(pairs)


class _P2Opens:
    """Live descriptor acquisition bookkeeping patched onto the module's os."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.acquisitions: list[int] = []
        self.closes: list[int] = []
        self.opened_names: list[tuple[Any, int, Any]] = []
        self.violations: list[str] = []
        self.close_attempts: dict[int, int] = {}
        self.live: dict[int, int] = {}
        self._serial = 0
        real_open = os.open
        real_close = os.close

        def tracked_open(path: Any, flags: int, mode: int = 0o777, *, dir_fd: int | None = None) -> int:
            descriptor = real_open(path, flags, mode, dir_fd=dir_fd)
            self._serial += 1
            serial = self._serial
            if descriptor in self.live:
                self.violations.append(f"duplicate live acquisition for descriptor {descriptor}")
            self.live[descriptor] = serial
            self.acquisitions.append(descriptor)
            self.opened_names.append((path, flags, dir_fd))
            return descriptor

        def tracked_close(descriptor: int) -> None:
            serial = self.live.get(descriptor)
            if serial is None:
                self.violations.append(f"unowned or repeated close for descriptor {descriptor}")
                real_close(descriptor)
                return
            self.close_attempts[serial] = self.close_attempts.get(serial, 0) + 1
            if self.close_attempts[serial] > 1:
                self.violations.append(f"repeated close attempt for acquisition {serial}")
            real_close(descriptor)
            del self.live[descriptor]
            self.closes.append(descriptor)

        monkeypatch.setattr(maintenance.os, "open", tracked_open)
        monkeypatch.setattr(maintenance.os, "close", tracked_close)

    @property
    def leaked(self) -> list[int]:
        assert self.violations == []
        assert all(attempts <= 1 for attempts in self.close_attempts.values())
        return list(self.live)


@pytest.mark.integration
@pytest.mark.parametrize("authority", ["tentative", "authoritative"])
def test_p2_present_verified_receipt_should_observe_exact_frozen_dto_digest_and_repeat_equal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, authority: str
) -> None:
    import dataclasses
    import hashlib

    state = _p2_prepared(tmp_path)
    raw = _p2_canonical(_p2_document(state, authority=authority))
    leaf = _p2_write(state, raw)
    before = leaf.stat()
    opens = _P2Opens(monkeypatch)
    first = _p2_observe(state)
    second = _p2_observe(state)
    assert opens.leaked == []
    assert first == second
    assert type(first) is maintenance._audit_ReceiptObservation
    assert first.receipt_sha256 == hashlib.sha256(raw).hexdigest()
    assert first.missing is None and first.missing_parent is None
    assert first.chain == _p2_chain_pairs(leaf.parent)
    assert first.leaf_meta == tuple(sorted(maintenance._baseline_stat_dict(before).items()))
    assert first.directory_meta == tuple(sorted(maintenance._baseline_stat_dict(os.stat(leaf.parent)).items()))
    assert leaf.read_bytes() == raw
    after = leaf.stat()
    assert (after.st_mtime_ns, after.st_ctime_ns, after.st_size) == (
        before.st_mtime_ns,
        before.st_ctime_ns,
        before.st_size,
    )
    with pytest.raises(dataclasses.FrozenInstanceError):
        first.receipt_sha256 = "changed"


@pytest.mark.integration
def test_p2_genuine_absences_should_report_exact_shapes_without_create_or_touch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = _p2_prepared(tmp_path)
    root = state.root
    root_before = os.stat(root)
    recovery = root / "recovery"
    assert not recovery.exists()
    first = _p2_observe(state)
    assert not recovery.exists()
    assert first.missing == "recovery"
    assert first.missing_parent == (root_before.st_dev, root_before.st_ino)
    assert first.chain == _p2_chain_pairs(root)
    assert first.directory_meta is None and first.leaf_meta is None and first.receipt_sha256 is None
    from tests.recovery_lifecycle_helpers import prepare_private_dir

    prepare_private_dir(recovery)
    recovery_stat = os.stat(recovery)
    second = _p2_observe(state)
    assert not (recovery / "receipts").exists()
    assert second.missing == "receipts"
    assert second.missing_parent == (recovery_stat.st_dev, recovery_stat.st_ino)
    assert second.chain == _p2_chain_pairs(recovery)
    assert second.directory_meta is None and second.leaf_meta is None and second.receipt_sha256 is None
    prepare_private_dir(recovery / "receipts")
    receipts_stat = os.stat(recovery / "receipts")
    third = _p2_observe(state)
    assert not (recovery / "receipts" / f"{state.owner}-aborted.json").exists()
    assert third.missing == f"{state.owner}-aborted.json"
    assert third.missing_parent == (receipts_stat.st_dev, receipts_stat.st_ino)
    assert third.chain == _p2_chain_pairs(recovery / "receipts")
    assert third.directory_meta == tuple(sorted(maintenance._baseline_stat_dict(receipts_stat).items()))
    assert third.leaf_meta is None and third.receipt_sha256 is None


@pytest.mark.integration
def test_p2_missing_backup_root_should_refuse_without_creation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    state = _p2_manual(tmp_path)
    missing_root = tmp_path / "absent-root"
    assert not missing_root.exists()
    paths = _p2_paths_with(state, str(missing_root))
    opens = _P2Opens(monkeypatch)
    _p2_expect_refusal(state, paths=paths)
    assert not missing_root.exists()
    assert opens.leaked == []


@pytest.mark.integration
@pytest.mark.parametrize(
    "case",
    ["relative", "double_slash", "slash", "dot", "dotdot", "trailing", "empty", "too_long", "too_deep", "not_str"],
)
def test_p2_malformed_root_path_should_refuse_before_filesystem(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    state = _p2_manual(tmp_path)
    actual = state.paths.system_backup_root
    value: Any = {
        "relative": "relative/backups",
        "double_slash": "/" + actual,
        "slash": "/",
        "dot": actual + "/./backups",
        "dotdot": actual + "/../backups",
        "trailing": actual + "/",
        "empty": "",
        "too_long": "/" + "/".join(["x" * 200] * 25),
        "too_deep": "/" + "/".join(["d"] * 70),
        "not_str": Path(actual),
    }[case]
    paths = _p2_paths_with(state, value)
    opens = _P2Opens(monkeypatch)
    _p2_expect_refusal(state, paths=paths)
    assert opens.acquisitions == []


@pytest.mark.integration
def test_p2_root_depth_and_byte_limits_should_count_complete_leaf_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from pathlib import Path as _Path

    state = _p2_manual(tmp_path)
    leaf_name = f"{state.owner}-aborted.json"
    suffix = "/recovery/receipts/" + leaf_name
    over_depth = "/" + "/".join(["d"] * (maintenance._baseline_MAX_DEPTH - 2))
    assert len(_Path(over_depth + suffix).parts) - 1 == maintenance._baseline_MAX_DEPTH + 1
    over_bytes = "/" + "b" * (maintenance._baseline_MAX_PATH_BYTES - len(suffix))
    assert len((over_bytes + suffix).encode()) == maintenance._baseline_MAX_PATH_BYTES + 1
    assert len(_Path(over_bytes + suffix).parts) - 1 <= maintenance._baseline_MAX_DEPTH
    opens = _P2Opens(monkeypatch)
    for bad in (over_depth, over_bytes):
        _p2_expect_refusal(state, paths=_p2_paths_with(state, bad))
    assert opens.acquisitions == []


@pytest.mark.integration
@pytest.mark.parametrize(
    "case",
    [
        "owner_not_str",
        "owner_upper",
        "owner_short",
        "owner_nonhex",
        "owner_subclass",
        "snapshot_type",
        "snapshot_gen_upper",
        "snapshot_gen_short",
        "snapshot_gen_subclass",
        "artifact_type",
        "artifact_owner_mismatch",
        "artifact_protection_upper",
        "artifact_protection_short",
        "artifact_protection_not_str",
        "artifact_state_unknown",
        "artifact_verified_null_manifest",
        "artifact_verified_bad_manifest",
        "artifact_verified_digest_upper",
        "artifact_intent_nonnull_manifest",
        "paths_type",
        "paths_subclass",
    ],
)
def test_p2_input_binding_refusals_should_happen_before_filesystem(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    import dataclasses as _dc

    state = _p2_manual(tmp_path)

    class _StrSub(str):
        pass

    owner: Any = state.owner
    snapshot: Any = state.snapshot
    artifact: Any = state.artifact
    paths: Any = state.paths
    if case == "owner_not_str":
        owner = 7
    elif case == "owner_upper":
        owner = state.owner.upper()
    elif case == "owner_short":
        owner = state.owner[:-1]
    elif case == "owner_nonhex":
        owner = "g" + state.owner[1:]
    elif case == "owner_subclass":
        owner = _StrSub(state.owner)
    elif case == "snapshot_type":
        snapshot = SimpleNamespace(**vars(state.snapshot))
    elif case == "snapshot_gen_upper":
        snapshot = _dc.replace(state.snapshot, generation=state.snapshot.generation.upper())
    elif case == "snapshot_gen_short":
        snapshot = _dc.replace(state.snapshot, generation=state.snapshot.generation[:-1])
    elif case == "snapshot_gen_subclass":
        snapshot = _dc.replace(state.snapshot, generation=_StrSub(state.snapshot.generation))
    elif case == "artifact_type":
        artifact = SimpleNamespace(**vars(state.artifact))
    elif case == "artifact_owner_mismatch":
        artifact = _dc.replace(state.artifact, request_id="f" * 32)
    elif case == "artifact_protection_upper":
        artifact = _dc.replace(state.artifact, protection_id=state.artifact.protection_id.upper())
    elif case == "artifact_protection_short":
        artifact = _dc.replace(state.artifact, protection_id=state.artifact.protection_id[:-1])
    elif case == "artifact_protection_not_str":
        artifact = _dc.replace(state.artifact, protection_id=42)
    elif case == "artifact_state_unknown":
        artifact = _dc.replace(state.artifact, state="rolling_back")
    elif case == "artifact_verified_null_manifest":
        artifact = _dc.replace(state.artifact, manifest_sha256=None)
    elif case == "artifact_verified_bad_manifest":
        artifact = _dc.replace(state.artifact, manifest_sha256="z" * 64)
    elif case == "artifact_verified_digest_upper":
        artifact = _dc.replace(state.artifact, manifest_sha256=state.artifact.manifest_sha256.upper())
    elif case == "artifact_intent_nonnull_manifest":
        artifact = _dc.replace(
            state.artifact,
            state="intent",
            manifest_sha256="b" * 64,
            database_bytes=None,
            file_count=None,
            total_bytes=None,
            stored_bytes=None,
            verified_at=None,
        )
    elif case == "paths_type":
        paths = object()
    elif case == "paths_subclass":
        from src.services.system_recovery_artifact_inventory import _LexicalPaths

        class _PathsSub(_LexicalPaths):
            pass

        paths = _PathsSub(
            db_path=state.paths.db_path,
            upload_path=state.paths.upload_path,
            design_history_path=state.paths.design_history_path,
            system_backup_root=state.paths.system_backup_root,
        )
    opens = _P2Opens(monkeypatch)
    _p2_expect_refusal(state, paths=paths, owner_id=owner, snapshot=snapshot, artifact=artifact)
    assert opens.acquisitions == []


@pytest.mark.integration
@pytest.mark.parametrize("deadline", ["nan", "inf", "neg_inf", "bool_true", "bool_false", "str", "past"])
def test_p2_malformed_or_expired_deadline_should_refuse_before_any_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, deadline: str
) -> None:
    import time

    state = _p2_manual(tmp_path)
    value: Any = {
        "nan": float("nan"),
        "inf": float("inf"),
        "neg_inf": float("-inf"),
        "bool_true": True,
        "bool_false": False,
        "str": "100",
        "past": time.monotonic() - 5.0,
    }[deadline]
    opens = _P2Opens(monkeypatch)
    _p2_expect_refusal(state, deadline=value)
    assert opens.acquisitions == []


@pytest.mark.integration
@pytest.mark.parametrize("manifest", ["b" * 64, None])
def test_p2_present_intent_receipt_should_always_refuse_as_unprovable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, manifest: str | None
) -> None:
    intent_state = _p2_prepared(tmp_path, state="intent")
    document = _p2_document(intent_state)
    document["manifest_sha256"] = manifest
    document["control_phase"] = "quiescent"
    _p2_write(intent_state, _p2_canonical(document))
    opens = _P2Opens(monkeypatch)
    _p2_expect_refusal(intent_state)
    assert opens.leaked == []
    _p2_receipts(intent_state)
    (intent_state.root / "recovery" / "receipts" / f"{intent_state.owner}-aborted.json").unlink()
    absent = _p2_observe(intent_state)
    assert absent.missing == f"{intent_state.owner}-aborted.json"
    assert absent.receipt_sha256 is None


@pytest.mark.integration
@pytest.mark.parametrize(
    "case",
    [
        "format",
        "outcome",
        "direction",
        "request_id",
        "protection_id",
        "manifest_sha256",
        "binding_digest",
        "plan_sha256",
        "state_digest",
        "generation",
        "control_phase",
        "rollback_attempt",
        "authority",
        "created_at",
        "missing_field",
        "extra_field",
        "created_extra_long",
        "created_non_ascii",
        "created_naive",
        "created_offset",
        "created_fraction_7",
        "created_bad_calendar",
        "created_wrong_type",
        "created_unicode_digit",
        "created_empty",
        "created_lowercase_z",
    ],
)
def test_p2_present_document_field_and_timestamp_binding_should_refuse(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    state = _p2_prepared(tmp_path)
    document = _p2_document(state)
    original_keys = frozenset(document)
    baseline_raw = _p2_canonical(document)
    target: str | None = None
    value: Any = None
    if case == "missing_field":
        document.pop("authority")
    elif case == "extra_field":
        document["extra"] = True
    else:
        values: dict[str, Any] = {
            "format": "system-recovery-receipt-v2",
            "outcome": "completed",
            "direction": "target",
            "request_id": "f" * 32,
            "protection_id": "f" * 32,
            "manifest_sha256": "f" * 64,
            "binding_digest": "0" * 64,
            "plan_sha256": 0,
            "state_digest": False,
            "generation": "f" * 64,
            "control_phase": "pre_fence",
            "rollback_attempt": 0,
            "authority": "authoritative",
            "created_at": "2026-12-20T00:00:00+00:00",
            "created_extra_long": "2026-12-20T00:00:00." + "1" * 70 + "Z",
            "created_non_ascii": "2026-12-20T00:00:00Zé",
            "created_naive": "2026-12-20T00:00:00",
            "created_offset": "2026-12-20T00:00:00-05:00",
            "created_fraction_7": "2026-12-20T00:00:00.1234567Z",
            "created_bad_calendar": "2026-02-30T00:00:00Z",
            "created_wrong_type": 0,
            "created_unicode_digit": "2026-12-20T00:00:0٠Z",
            "created_empty": "",
            "created_lowercase_z": "2026-12-20T00:00:00z",
        }
        target = "created_at" if case == "created_at" or case.startswith("created_") else case
        value = values[case]
        document[target] = value
        if target == "created_at":
            assert frozenset(document) == original_keys
            assert document["created_at"] == value
            assert _p2_canonical(document) != baseline_raw
    raw = _p2_canonical(document)
    _p2_write(state, raw)
    _p2_expect_refusal(state)
    if target == "created_at":
        assert frozenset(document) == original_keys
        assert document["created_at"] == value
        assert raw == _p2_canonical(document) and raw != baseline_raw


@pytest.mark.integration
def test_p2_present_document_valid_timestamp_variants_should_pass(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import hashlib

    for index, stamp in enumerate(("2026-12-20T00:00:00Z", "2026-12-20T00:00:00.123456Z", "2024-02-29T23:59:59Z")):
        state = _p2_prepared(tmp_path / f"case-{index}")
        document = _p2_document(state)
        document["created_at"] = stamp
        raw = _p2_canonical(document)
        _p2_write(state, raw)
        observation = _p2_observe(state)
        assert observation.receipt_sha256 == hashlib.sha256(raw).hexdigest()


@pytest.mark.integration
@pytest.mark.parametrize("authority", ["tentative", "authoritative"])
def test_p2_present_document_unmatched_phase_authority_pair_should_refuse(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, authority: str
) -> None:
    for phase in ("protection_verified", "aborted_before_switch", "pre_fence", "quiescent", "staged_verified"):
        expected_ok = (authority == "tentative" and phase == "protection_verified") or (
            authority == "authoritative" and phase == "aborted_before_switch"
        )
        if expected_ok:
            continue
        state = _p2_prepared(tmp_path / f"{authority}-{phase}")
        document = _p2_document(state, authority=authority)
        document["control_phase"] = phase
        _p2_write(state, _p2_canonical(document))
        _p2_expect_refusal(state)


@pytest.mark.integration
@pytest.mark.parametrize(
    "raw_kind",
    [
        "not_json",
        "list",
        "null",
        "string",
        "trailing_newline",
        "leading_space",
        "pretty",
        "duplicate_top",
        "duplicate_nested",
        "non_utf8",
        "empty",
    ],
)
def test_p2_present_document_encoding_canonical_and_duplicate_rules_should_refuse(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, raw_kind: str
) -> None:
    import json

    state = _p2_prepared(tmp_path)
    canonical = _p2_canonical(_p2_document(state))
    raw = {
        "not_json": b"{",
        "list": b"[]",
        "null": b"null",
        "string": b'"text"',
        "trailing_newline": canonical + b"\n",
        "leading_space": b" " + canonical,
        "pretty": json.dumps(_p2_document(state), indent=1, sort_keys=True).encode(),
        "duplicate_top": canonical[:-1] + b',"format":"system-recovery-receipt-v1"}',
        "duplicate_nested": canonical[:-1] + b',"authority":"tentative"}',
        "non_utf8": b"\xff\xfe",
        "empty": b"",
    }[raw_kind]
    _p2_write(state, raw)
    _p2_expect_refusal(state)


@pytest.mark.integration
@pytest.mark.parametrize(
    "case",
    [
        "hardlink",
        "symlink",
        "fifo",
        "directory",
        "zero_size",
        "oversize",
        "mode_644",
        "mode_700",
        "mode_400",
        "mode_660",
        "foreign_uid",
        "foreign_uid_and_own_nlink_2",
        "foreign_dev_spy",
    ],
)
def test_p2_unsafe_leaf_preflight_should_refuse_before_leaf_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    from src.services.system_recovery_types import MAX_RECEIPT_BYTES

    state = _p2_prepared(tmp_path)
    raw = _p2_canonical(_p2_document(state))
    receipts = _p2_receipts(state)
    leaf = receipts / f"{state.owner}-aborted.json"
    if case == "hardlink":
        leaf.write_bytes(raw)
        os.chmod(leaf, 0o600)
        os.link(leaf, state.root / "other-link")
    elif case == "symlink":
        target = receipts / "target.json"
        target.write_bytes(raw)
        os.chmod(target, 0o600)
        os.symlink(target, leaf)
    elif case == "fifo":
        os.mkfifo(leaf, 0o600)
    elif case == "directory":
        leaf.mkdir(mode=0o700)
    elif case == "zero_size":
        leaf.write_bytes(b"")
        os.chmod(leaf, 0o600)
    elif case == "oversize":
        leaf.write_bytes(b"x" * (MAX_RECEIPT_BYTES + 1))
        os.chmod(leaf, 0o600)
    elif case == "mode_644":
        leaf.write_bytes(raw)
        os.chmod(leaf, 0o644)
    elif case == "mode_700":
        leaf.write_bytes(raw)
        os.chmod(leaf, 0o700)
    elif case == "mode_400":
        leaf.write_bytes(raw)
        os.chmod(leaf, 0o400)
    elif case == "mode_660":
        leaf.write_bytes(raw)
        os.chmod(leaf, 0o660)
    else:
        leaf.write_bytes(raw)
        os.chmod(leaf, 0o600)
    opens = _P2Opens(monkeypatch)
    if case in {"foreign_uid", "foreign_uid_and_own_nlink_2", "foreign_dev_spy"}:
        if case == "foreign_uid_and_own_nlink_2":
            os.link(leaf, state.root / "extra-hardlink")
        real_stat = os.stat
        fake_uid = os.geteuid() + 7
        fake_dev = os.stat(leaf).st_dev + 9

        def fake_stat(path: Any, *args: Any, **kwargs: Any) -> Any:
            result = real_stat(path, *args, **kwargs)
            if isinstance(path, str) and path.endswith(leaf.name):
                fields = list(result)
                if case == "foreign_dev_spy":
                    fields[2] = fake_dev
                else:
                    fields[4] = fake_uid
                    fields[5] = fake_uid
                return os.stat_result(tuple(fields))
            return result

        monkeypatch.setattr(maintenance.os, "stat", fake_stat)
    _p2_expect_refusal(state)
    leaf_opens = [item for item in opens.opened_names if item[0] == leaf.name and item[2] is not None]
    assert leaf_opens == []
    assert opens.leaked == []


@pytest.mark.integration
@pytest.mark.parametrize(
    "case",
    [
        "root_0755",
        "root_0777",
        "root_1777",
        "root_0500",
        "recovery_0755",
        "recovery_0700_ok",
        "receipts_0755",
        "receipts_0770",
        "recovery_symlink",
        "receipts_symlink",
        "receipts_is_file",
    ],
)
def test_p2_directory_mode_and_type_guards_should_refuse_or_accept_private(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    state = _p2_prepared(tmp_path)
    raw = _p2_canonical(_p2_document(state))
    if case == "root_0755":
        os.chmod(state.root, 0o755)
    elif case == "root_0777":
        os.chmod(state.root, 0o777)
    elif case == "root_1777":
        os.chmod(state.root, 0o1777)
    elif case == "root_0500":
        os.chmod(state.root, 0o500)
    elif case.startswith("recovery_"):
        recovery_dir = state.root / "recovery"
        if case == "recovery_symlink":
            real_recovery = state.root / "real-recovery"
            real_recovery.mkdir(mode=0o700)
            os.symlink(real_recovery, recovery_dir)
        else:
            recovery_dir.mkdir(mode=0o700)
            os.chmod(recovery_dir, 0o755 if case == "recovery_0755" else 0o700)
            if case == "recovery_0700_ok":
                _p2_receipts(state, recovery=True, receipts=True)
                _p2_write(state, raw)
    elif case.startswith("receipts_"):
        if case == "receipts_symlink":
            _p2_receipts(state, recovery=True, receipts=False)
            real_receipts = state.root / "recovery" / "real-receipts"
            real_receipts.mkdir(mode=0o700)
            os.symlink(real_receipts, state.root / "recovery" / "receipts")
        elif case == "receipts_is_file":
            _p2_receipts(state, recovery=True, receipts=False)
            (state.root / "recovery" / "receipts").write_bytes(b"x")
            os.chmod(state.root / "recovery" / "receipts", 0o600)
        else:
            receipts = _p2_receipts(state)
            _p2_write(state, raw)
            os.chmod(receipts, 0o755 if case == "receipts_0755" else 0o770)
    if case in {"recovery_0700_ok"}:
        observation = _p2_observe(state)
        assert observation.receipt_sha256 is not None
    else:
        _p2_expect_refusal(state)


@pytest.mark.integration
def test_p2_missing_ancestor_above_root_should_refuse_not_absence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = _p2_manual(tmp_path)
    missing_parent = tmp_path / "absent-parent"
    root = missing_parent / "system_backups"
    paths = _p2_paths_with(state, str(root))
    opens = _P2Opens(monkeypatch)
    _p2_expect_refusal(state, paths=paths)
    assert not root.exists() and not missing_parent.exists()
    assert opens.leaked == []


@pytest.mark.integration
@pytest.mark.parametrize("case", ["root_0622", "recovery_0711", "receipts_0711", "leaf_0601", "root_symlink"])
def test_p2_private_mode_edges_should_refuse(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str) -> None:
    state = _p2_prepared(tmp_path) if case != "root_symlink" else _p2_manual(tmp_path)
    if case == "root_symlink":
        real = tmp_path / "actual-root"
        real.mkdir(mode=0o700)
        link = tmp_path / "linked-root"
        os.symlink(real, link)
        paths = _p2_paths_with(state, str(link))
        _p2_expect_refusal(state, paths=paths)
        return
    raw = _p2_canonical(_p2_document(state))
    if case == "root_0622":
        os.chmod(state.root, 0o622)
    elif case == "recovery_0711":
        _p2_receipts(state, recovery=True, receipts=False)
        os.chmod(state.root / "recovery", 0o711)
    elif case == "receipts_0711":
        _p2_receipts(state)
        os.chmod(state.root / "recovery" / "receipts", 0o711)
    elif case == "leaf_0601":
        leaf = _p2_write(state, raw, mode=0o601)
        assert leaf.exists()
    _p2_expect_refusal(state)


@pytest.mark.integration
@pytest.mark.parametrize(
    "fault",
    [
        "root_open",
        "root_stat",
        "recovery_stat",
        "recovery_open",
        "receipts_stat",
        "receipts_open",
        "leaf_stat",
        "leaf_open",
        "leaf_fstat",
        "leaf_read",
        "leaf_close",
        "dir_close",
    ],
)
def test_p2_permission_error_faults_should_refuse_and_close_all_acquired_fds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    state = _p2_prepared(tmp_path)
    leaf = _p2_write(state, _p2_canonical(_p2_document(state)))
    leaf_name = leaf.name
    real_open = os.open
    real_stat = os.stat
    real_fstat = os.fstat
    real_read = os.read
    real_close = os.close
    live: dict[int, int] = {}
    roles: dict[int, str] = {}
    close_attempts: dict[int, int] = {}
    violations: list[str] = []
    next_serial = 0
    root_seen: list[bool] = [False]
    triggered: list[bool] = [False]
    leaf_close_hits = 0
    dir_close_hits = 0

    def fault_error() -> None:
        triggered[0] = True
        raise PermissionError(13, "synthetic permission fault")

    def tracked_open(path: Any, flags: int, mode: int = 0o777, *, dir_fd: int | None = None) -> int:
        nonlocal next_serial
        if fault == "root_open" and path.endswith("system_backups") and not root_seen[0]:
            root_seen[0] = True
            fault_error()
        if fault == "recovery_open" and path == "recovery" and dir_fd is not None:
            fault_error()
        if fault == "receipts_open" and path == "receipts" and dir_fd is not None:
            fault_error()
        if fault == "leaf_open" and path == leaf_name and dir_fd is not None:
            fault_error()
        descriptor = real_open(path, flags, mode, dir_fd=dir_fd)
        next_serial += 1
        if descriptor in live:
            violations.append(f"duplicate live acquisition for descriptor {descriptor}")
        live[descriptor] = next_serial
        if path == leaf_name and dir_fd is not None:
            roles[descriptor] = "leaf"
        elif path == "receipts" and dir_fd is not None:
            roles[descriptor] = "receipts"
        else:
            roles.pop(descriptor, None)
        return descriptor

    def tracked_stat(path: Any, *args: Any, **kwargs: Any) -> Any:
        if fault == "root_stat" and isinstance(path, str) and path.endswith("system_backups") and not root_seen[0]:
            root_seen[0] = True
            fault_error()
        if fault == "recovery_stat" and path == "recovery":
            fault_error()
        if fault == "receipts_stat" and path == "receipts":
            fault_error()
        if fault == "leaf_stat" and path == leaf_name:
            fault_error()
        return real_stat(path, *args, **kwargs)

    def tracked_fstat(descriptor: int) -> Any:
        if fault == "leaf_fstat" and roles.get(descriptor) == "leaf":
            fault_error()
        return real_fstat(descriptor)

    def tracked_read(descriptor: int, count: int) -> bytes:
        if fault == "leaf_read" and roles.get(descriptor) == "leaf":
            fault_error()
        return real_read(descriptor, count)

    def release(descriptor: int) -> None:
        del live[descriptor]
        roles.pop(descriptor, None)

    def tracked_close(descriptor: int) -> None:
        nonlocal leaf_close_hits, dir_close_hits
        serial = live.get(descriptor)
        if serial is None:
            violations.append(f"unowned or repeated close for descriptor {descriptor}")
            real_close(descriptor)
            return
        close_attempts[serial] = close_attempts.get(serial, 0) + 1
        if close_attempts[serial] > 1:
            violations.append(f"repeated close attempt for acquisition {serial}")
        role = roles.get(descriptor)
        if fault == "leaf_close" and role == "leaf" and leaf_close_hits == 0:
            leaf_close_hits += 1
            triggered[0] = True
            real_close(descriptor)
            release(descriptor)
            raise OSError(5, "synthetic close fault")
        if fault == "dir_close" and role == "receipts" and dir_close_hits == 0:
            dir_close_hits += 1
            triggered[0] = True
            real_close(descriptor)
            release(descriptor)
            raise OSError(5, "synthetic close fault")
        real_close(descriptor)
        release(descriptor)

    monkeypatch.setattr(maintenance.os, "open", tracked_open)
    monkeypatch.setattr(maintenance.os, "stat", tracked_stat)
    monkeypatch.setattr(maintenance.os, "fstat", tracked_fstat)
    monkeypatch.setattr(maintenance.os, "read", tracked_read)
    monkeypatch.setattr(maintenance.os, "close", tracked_close)
    _p2_expect_refusal(state)
    assert triggered[0] is True
    assert violations == []
    assert live == {}
    assert len(close_attempts) == next_serial
    assert all(attempts == 1 for attempts in close_attempts.values())
    assert leaf_close_hits == (1 if fault == "leaf_close" else 0)
    assert dir_close_hits == (1 if fault == "dir_close" else 0)


@pytest.mark.integration
def test_p2_poststat_leaf_open_enoent_should_refuse_as_error_not_absence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = _p2_prepared(tmp_path)
    leaf = _p2_write(state, _p2_canonical(_p2_document(state)))
    leaf_name = leaf.name
    real_open = os.open
    attempts: list[str] = []

    def fail_leaf(path: Any, flags: int, mode: int = 0o777, *, dir_fd: int | None = None) -> int:
        if path == leaf_name and dir_fd is not None:
            attempts.append(path)
            raise FileNotFoundError("synthetic disappearance after stat")
        return real_open(path, flags, mode, dir_fd=dir_fd)

    monkeypatch.setattr(maintenance.os, "open", fail_leaf)
    _p2_expect_refusal(state)
    assert attempts == [leaf_name]
    assert leaf.exists()


@pytest.mark.integration
def test_p2_named_stat_permission_error_should_refuse_not_report_absence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = _p2_prepared(tmp_path)
    report = state.root / "recovery" / "receipts" / f"{state.owner}-aborted.json"
    report.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(report.parent, 0o700)
    os.chmod(state.root / "recovery", 0o700)
    real_stat = os.stat

    def fail_leaf(path: Any, *args: Any, **kwargs: Any) -> Any:
        if path == report.name:
            raise PermissionError(13, "synthetic stat denied")
        return real_stat(path, *args, **kwargs)

    monkeypatch.setattr(maintenance.os, "stat", fail_leaf)
    _p2_expect_refusal(state)


@pytest.mark.integration
def test_p2_stat_open_replace_should_refuse_changed_identity(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    state = _p2_prepared(tmp_path)
    raw = _p2_canonical(_p2_document(state))
    leaf = _p2_write(state, raw)
    leaf_name = leaf.name
    replacement = leaf.parent / "replacement.json"
    replacement.write_bytes(raw)
    os.chmod(replacement, 0o600)
    opens = _P2Opens(monkeypatch)
    inner_open = os.open
    events: list[str] = []

    def replacing_open(path: Any, flags: int, mode: int = 0o777, *, dir_fd: int | None = None) -> int:
        if path == leaf_name and dir_fd is not None:
            events.append(path)
            os.replace(replacement, leaf)
        return inner_open(path, flags, mode, dir_fd=dir_fd)

    monkeypatch.setattr(maintenance.os, "open", replacing_open)
    _p2_expect_refusal(state)
    assert events == [leaf_name]
    assert opens.leaked == []


@pytest.mark.integration
def test_p2_leaf_growth_after_prestat_should_refuse_without_reading_beyond_initial_size(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = _p2_prepared(tmp_path)
    raw = _p2_canonical(_p2_document(state))
    leaf = _p2_write(state, raw)
    leaf_name = leaf.name
    initial = len(raw)
    opens = _P2Opens(monkeypatch)
    inner_open = os.open
    leaf_fd: list[int | None] = [None]

    def recording_open(path: Any, flags: int, mode: int = 0o777, *, dir_fd: int | None = None) -> int:
        descriptor = inner_open(path, flags, mode, dir_fd=dir_fd)
        if path == leaf_name and dir_fd is not None:
            leaf_fd[0] = descriptor
        return descriptor

    monkeypatch.setattr(maintenance.os, "open", recording_open)
    real_read = os.read
    remaining = [initial]
    requests: list[int] = []
    violations: list[int] = []
    grown = [False]

    def growing_read(descriptor: int, count: int) -> bytes:
        if descriptor == leaf_fd[0]:
            requests.append(count)
            if not 0 < count <= remaining[0]:
                violations.append(count)
            data = real_read(descriptor, count)
            remaining[0] -= len(data)
            if not grown[0]:
                grown[0] = True
                with open(leaf, "ab") as handle:
                    handle.write(b"extra-growth")
            return data
        return real_read(descriptor, count)

    monkeypatch.setattr(maintenance.os, "read", growing_read)
    _p2_expect_refusal(state)
    assert grown[0] is True
    assert violations == []
    assert requests and all(0 < count <= initial for count in requests)
    assert opens.leaked == []


@pytest.mark.integration
def test_p2_early_zero_read_should_refuse_as_truncation_without_retry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = _p2_prepared(tmp_path)
    raw = _p2_canonical(_p2_document(state))
    leaf = _p2_write(state, raw)
    leaf_name = leaf.name
    opens = _P2Opens(monkeypatch)
    inner_open = os.open
    leaf_fd: list[int | None] = [None]

    def recording_open(path: Any, flags: int, mode: int = 0o777, *, dir_fd: int | None = None) -> int:
        descriptor = inner_open(path, flags, mode, dir_fd=dir_fd)
        if path == leaf_name and dir_fd is not None:
            leaf_fd[0] = descriptor
        return descriptor

    monkeypatch.setattr(maintenance.os, "open", recording_open)
    real_read = os.read
    calls: list[int] = []

    def zero_read(descriptor: int, count: int) -> bytes:
        if descriptor == leaf_fd[0]:
            calls.append(count)
            return b""
        return real_read(descriptor, count)

    monkeypatch.setattr(maintenance.os, "read", zero_read)
    _p2_expect_refusal(state)
    assert len(calls) == 1
    assert 0 < calls[0] <= len(raw)
    assert opens.leaked == []


@pytest.mark.integration
def test_p2_positive_partial_reads_should_loop_within_remaining_extent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import hashlib

    state = _p2_prepared(tmp_path)
    raw = _p2_canonical(_p2_document(state))
    leaf = _p2_write(state, raw)
    leaf_name = leaf.name
    opens = _P2Opens(monkeypatch)
    inner_open = os.open
    leaf_fd: list[int | None] = [None]

    def recording_open(path: Any, flags: int, mode: int = 0o777, *, dir_fd: int | None = None) -> int:
        descriptor = inner_open(path, flags, mode, dir_fd=dir_fd)
        if path == leaf_name and dir_fd is not None:
            leaf_fd[0] = descriptor
        return descriptor

    monkeypatch.setattr(maintenance.os, "open", recording_open)
    real_read = os.read
    remaining = [len(raw)]
    requests: list[int] = []
    pieces: list[int] = []
    violations: list[int] = []

    def partial_read(descriptor: int, count: int) -> bytes:
        if descriptor == leaf_fd[0]:
            requests.append(count)
            if not 0 < count <= remaining[0]:
                violations.append(count)
            data = real_read(descriptor, min(count, 7))
            pieces.append(len(data))
            remaining[0] -= len(data)
            return data
        return real_read(descriptor, count)

    monkeypatch.setattr(maintenance.os, "read", partial_read)
    observation = _p2_observe(state)
    assert observation.receipt_sha256 == hashlib.sha256(raw).hexdigest()
    assert violations == []
    assert remaining[0] == 0
    assert len(pieces) > 1 and all(piece > 0 for piece in pieces)
    assert sum(pieces) == len(raw)
    assert requests and all(0 < count <= len(raw) for count in requests)
    assert opens.leaked == []


@pytest.mark.integration
def test_p2_mid_read_deadline_expiry_should_refuse_and_close_all_fds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import time

    state = _p2_prepared(tmp_path)
    raw = _p2_canonical(_p2_document(state))
    leaf = _p2_write(state, raw)
    leaf_name = leaf.name
    base = 5000.0
    fake_time = [base]
    with monkeypatch.context() as scoped:
        opens = _P2Opens(scoped)
        inner_open = os.open
        leaf_fd: list[int | None] = [None]

        def recording_open(path: Any, flags: int, mode: int = 0o777, *, dir_fd: int | None = None) -> int:
            descriptor = inner_open(path, flags, mode, dir_fd=dir_fd)
            if path == leaf_name and dir_fd is not None:
                leaf_fd[0] = descriptor
            return descriptor

        scoped.setattr(maintenance.os, "open", recording_open)
        real_read = os.read
        reads: list[int] = []
        scoped.setattr(time, "monotonic", lambda: fake_time[0])

        def timed_read(descriptor: int, count: int) -> bytes:
            if descriptor == leaf_fd[0]:
                reads.append(count)
                data = real_read(descriptor, min(count, 8))
                fake_time[0] = base + 11.0
                return data
            return real_read(descriptor, count)

        scoped.setattr(maintenance.os, "read", timed_read)
        _p2_expect_refusal(state, deadline=base + 10.0)
        assert reads and reads[0] > 0
        assert opens.leaked == []


@pytest.mark.integration
def test_p2_receipts_directory_change_during_read_should_refuse(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = _p2_prepared(tmp_path)
    raw = _p2_canonical(_p2_document(state))
    leaf = _p2_write(state, raw)
    leaf_name = leaf.name
    opens = _P2Opens(monkeypatch)
    inner_open = os.open
    leaf_fd: list[int | None] = [None]

    def recording_open(path: Any, flags: int, mode: int = 0o777, *, dir_fd: int | None = None) -> int:
        descriptor = inner_open(path, flags, mode, dir_fd=dir_fd)
        if path == leaf_name and dir_fd is not None:
            leaf_fd[0] = descriptor
        return descriptor

    monkeypatch.setattr(maintenance.os, "open", recording_open)
    real_read = os.read
    mutated = [False]

    def mutating_read(descriptor: int, count: int) -> bytes:
        if descriptor == leaf_fd[0] and not mutated[0]:
            mutated[0] = True
            info = os.stat(leaf.parent)
            os.utime(leaf.parent, ns=(info.st_atime_ns, info.st_mtime_ns + 1_000_000_000))
        return real_read(descriptor, count)

    monkeypatch.setattr(maintenance.os, "read", mutating_read)
    _p2_expect_refusal(state)
    assert mutated[0] is True
    assert opens.leaked == []


@pytest.mark.integration
def test_p2_leaf_swapped_during_read_should_refuse_post_named_mismatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = _p2_prepared(tmp_path)
    raw = _p2_canonical(_p2_document(state))
    leaf = _p2_write(state, raw)
    leaf_name = leaf.name
    opens = _P2Opens(monkeypatch)
    inner_open = os.open
    leaf_fd: list[int | None] = [None]

    def recording_open(path: Any, flags: int, mode: int = 0o777, *, dir_fd: int | None = None) -> int:
        descriptor = inner_open(path, flags, mode, dir_fd=dir_fd)
        if path == leaf_name and dir_fd is not None:
            leaf_fd[0] = descriptor
        return descriptor

    monkeypatch.setattr(maintenance.os, "open", recording_open)
    real_read = os.read
    swapped = [False]

    def swap_read(descriptor: int, count: int) -> bytes:
        if descriptor == leaf_fd[0] and not swapped[0]:
            swapped[0] = True
            new_file = leaf.parent / "new-leaf.json"
            new_file.write_bytes(raw)
            os.chmod(new_file, 0o600)
            os.replace(new_file, leaf)
        return real_read(descriptor, count)

    monkeypatch.setattr(maintenance.os, "read", swap_read)
    _p2_expect_refusal(state)
    assert swapped[0] is True
    assert opens.leaked == []


def _p2_with_leaf_fd_hooks(monkeypatch: pytest.MonkeyPatch, leaf_name: str, on_first_leaf_close: Any) -> dict[str, Any]:
    opens = _P2Opens(monkeypatch)
    inner_open = os.open
    inner_close = os.close
    state: dict[str, Any] = {"leaf_fd": None, "leaf_closes": 0}
    real_read = os.read

    def recording_open(path: Any, flags: int, mode: int = 0o777, *, dir_fd: int | None = None) -> int:
        descriptor = inner_open(path, flags, mode, dir_fd=dir_fd)
        if path == leaf_name and dir_fd is not None:
            state["leaf_fd"] = descriptor
        return descriptor

    def hooked_close(descriptor: int) -> None:
        inner_close(descriptor)
        if descriptor == state["leaf_fd"]:
            state["leaf_closes"] += 1
            if state["leaf_closes"] == 1 and on_first_leaf_close is not None:
                on_first_leaf_close()

    monkeypatch.setattr(maintenance.os, "open", recording_open)
    monkeypatch.setattr(maintenance.os, "close", hooked_close)
    state["opens"] = opens
    state["real_read"] = real_read
    return state


def swap_on_receipts_close(
    monkeypatch: pytest.MonkeyPatch, state: Any, hooks: dict[str, Any], swap_directory: Any
) -> None:
    inner_open = os.open
    inner_close = os.close
    live: set[int] = set()
    swapped = [False]

    def recording_open(path: Any, flags: int, mode: int = 0o777, *, dir_fd: int | None = None) -> int:
        descriptor = inner_open(path, flags, mode, dir_fd=dir_fd)
        if path == "receipts" and dir_fd is not None:
            live.add(descriptor)
        return descriptor

    def hooked_close(descriptor: int) -> None:
        inner_close(descriptor)
        if descriptor in live:
            live.discard(descriptor)
            if not swapped[0]:
                swapped[0] = True
                swap_directory()

    monkeypatch.setattr(maintenance.os, "open", recording_open)
    monkeypatch.setattr(maintenance.os, "close", hooked_close)


@pytest.mark.integration
def test_p2_leaf_disappearing_between_passes_should_refuse_mismatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = _p2_prepared(tmp_path)
    leaf = _p2_write(state, _p2_canonical(_p2_document(state)))
    hooks = _p2_with_leaf_fd_hooks(monkeypatch, leaf.name, lambda: leaf.unlink())
    _p2_expect_refusal(state)
    assert hooks["leaf_closes"] == 1
    assert not leaf.exists()
    assert hooks["opens"].leaked == []


@pytest.mark.integration
def test_p2_leaf_appearing_between_passes_should_refuse_mismatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = _p2_prepared(tmp_path)
    raw = _p2_canonical(_p2_document(state))
    receipts = _p2_receipts(state)
    leaf = receipts / f"{state.owner}-aborted.json"
    real_stat = os.stat
    appeared = [False]

    def appearing_stat(path: Any, *args: Any, **kwargs: Any) -> Any:
        try:
            return real_stat(path, *args, **kwargs)
        except FileNotFoundError:
            if path == leaf.name and not appeared[0]:
                appeared[0] = True
                leaf.write_bytes(raw)
                os.chmod(leaf, 0o600)
            raise

    monkeypatch.setattr(maintenance.os, "stat", appearing_stat)
    _p2_expect_refusal(state)
    assert appeared[0] is True
    assert leaf.exists()


@pytest.mark.integration
def test_p2_recovery_appearing_between_passes_should_refuse_mismatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = _p2_prepared(tmp_path)
    recovery = state.root / "recovery"
    real_stat = os.stat
    appeared = [False]

    def appearing_stat(path: Any, *args: Any, **kwargs: Any) -> Any:
        try:
            return real_stat(path, *args, **kwargs)
        except FileNotFoundError:
            if path == "recovery" and not appeared[0]:
                appeared[0] = True
                recovery.mkdir(mode=0o700)
            raise

    monkeypatch.setattr(maintenance.os, "stat", appearing_stat)
    _p2_expect_refusal(state)
    assert appeared[0] is True
    assert recovery.exists()
    assert not (recovery / "receipts").exists()


@pytest.mark.integration
def test_p2_leaf_swapped_between_passes_should_refuse_mismatch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    state = _p2_prepared(tmp_path)
    first_doc = _p2_document(state)
    second_doc = dict(first_doc, created_at="2026-12-21T00:00:00Z")
    leaf = _p2_write(state, _p2_canonical(first_doc))
    second_raw = _p2_canonical(second_doc)
    replacement = leaf.parent / "between-passes.json"
    replacement.write_bytes(second_raw)
    os.chmod(replacement, 0o600)
    hooks = _p2_with_leaf_fd_hooks(monkeypatch, leaf.name, lambda: os.replace(replacement, leaf))
    _p2_expect_refusal(state)
    assert hooks["leaf_closes"] >= 1
    assert leaf.read_bytes() == second_raw
    assert hooks["opens"].leaked == []


@pytest.mark.integration
def test_p2_receipts_directory_swapped_between_passes_should_refuse_mismatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = _p2_prepared(tmp_path)
    raw = _p2_canonical(_p2_document(state))
    leaf = _p2_write(state, raw)
    receipts = leaf.parent
    first_inode = os.stat(receipts).st_ino

    def swap_directory() -> None:
        os.rename(receipts, receipts.parent / "old-receipts")
        receipts.mkdir(mode=0o700)
        replacement = receipts / leaf.name
        replacement.write_bytes(raw)
        os.chmod(replacement, 0o600)

    hooks = _p2_with_leaf_fd_hooks(monkeypatch, leaf.name, None)
    swap_on_receipts_close(monkeypatch, state, hooks, swap_directory)
    _p2_expect_refusal(state)
    assert hooks["leaf_closes"] >= 1
    assert os.stat(receipts).st_ino != first_inode
    assert hooks["opens"].leaked == []


@pytest.mark.integration
def test_p2_root_swapped_during_read_should_refuse_identity_drift(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = _p2_prepared(tmp_path)
    raw = _p2_canonical(_p2_document(state))
    leaf = _p2_write(state, raw)
    root = state.root
    opens = _P2Opens(monkeypatch)
    inner_open = os.open
    leaf_fd: list[int | None] = [None]

    def recording_open(path: Any, flags: int, mode: int = 0o777, *, dir_fd: int | None = None) -> int:
        descriptor = inner_open(path, flags, mode, dir_fd=dir_fd)
        if path == leaf.name and dir_fd is not None:
            leaf_fd[0] = descriptor
        return descriptor

    monkeypatch.setattr(maintenance.os, "open", recording_open)
    real_read = os.read
    swapped = [False]

    def swap_read(descriptor: int, count: int) -> bytes:
        if descriptor == leaf_fd[0] and not swapped[0]:
            swapped[0] = True
            os.rename(root, root.parent / "old-root")
            root.mkdir(mode=0o700)
        return real_read(descriptor, count)

    monkeypatch.setattr(maintenance.os, "read", swap_read)
    _p2_expect_refusal(state)
    assert swapped[0] is True
    assert opens.leaked == []


@pytest.mark.integration
def test_p2_valid_caller_deadline_and_other_owner_leaf_should_be_ignored(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import time

    state = _p2_prepared(tmp_path)
    receipts = _p2_receipts(state)
    other = receipts / ("f" * 32 + "-aborted.json")
    other.write_bytes(b"foreign-bytes")
    os.chmod(other, 0o600)
    observed = _p2_observe(state, deadline=time.monotonic() + 60.0)
    assert observed.missing == f"{state.owner}-aborted.json"
    assert observed.receipt_sha256 is None
    assert other.read_bytes() == b"foreign-bytes"
    int_deadline = int(time.monotonic()) + 60
    observed_int = _p2_observe(state, deadline=int_deadline)
    assert observed_int == observed


@pytest.mark.integration
@pytest.mark.parametrize("layout", ["recovery", "receipts", "leaf", "present"])
def test_p2_observer_should_not_mutate_or_create_any_entry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, layout: str
) -> None:
    from tests.recovery_lifecycle_helpers import snapshot_tree

    state = _p2_prepared(tmp_path)
    if layout == "receipts":
        _p2_receipts(state, recovery=True, receipts=False)
    elif layout == "leaf":
        _p2_receipts(state)
    elif layout == "present":
        _p2_write(state, _p2_canonical(_p2_document(state)))
    root = state.root
    monitored = [root]
    if (root / "recovery").exists():
        monitored.append(root / "recovery")
        if (root / "recovery" / "receipts").exists():
            monitored.append(root / "recovery" / "receipts")
    before = [snapshot_tree(directory) for directory in monitored]
    observation = _p2_observe(state)
    after = [snapshot_tree(directory) for directory in monitored]
    assert before == after
    if layout == "present":
        assert observation.receipt_sha256 is not None
    else:
        assert observation.receipt_sha256 is None


@pytest.mark.integration
def test_p2_present_document_unsorted_key_order_should_refuse_canonical_mismatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import json

    state = _p2_prepared(tmp_path)
    document = _p2_document(state)
    sorted_bytes = _p2_canonical(document)
    # Re-emit the same keys in reverse order so the JSON is valid but non-canonical.
    reversed_document = {key: document[key] for key in reversed(list(document))}
    unsorted = json.dumps(reversed_document, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    assert unsorted != sorted_bytes
    assert json.loads(unsorted) == json.loads(sorted_bytes)
    _p2_write(state, unsorted)
    _p2_expect_refusal(state)


@pytest.mark.integration
def test_p2_special_socket_leaf_should_refuse_before_open(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import stat as _stat

    state = _p2_prepared(tmp_path)
    receipts = _p2_receipts(state)
    leaf = receipts / f"{state.owner}-aborted.json"
    os.mknod(leaf, 0o600 | _stat.S_IFSOCK)
    assert _stat.S_ISSOCK(os.lstat(leaf).st_mode)
    opens = _P2Opens(monkeypatch)
    _p2_expect_refusal(state)
    leaf_opens = [item for item in opens.opened_names if item[0] == leaf.name and item[2] is not None]
    assert leaf_opens == []
    assert opens.leaked == []


@pytest.mark.integration
def test_p2_recovery_directory_removed_between_passes_should_refuse_mismatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = _p2_prepared(tmp_path)
    leaf = _p2_write(state, _p2_canonical(_p2_document(state)))
    receipts = leaf.parent
    recovery = receipts.parent
    hooks = _p2_with_leaf_fd_hooks(monkeypatch, leaf.name, lambda: None)
    inner_close = os.close
    live: set[int] = set()
    inner_open = os.open
    removed = [False]

    def recording_open(path: Any, flags: int, mode: int = 0o777, *, dir_fd: int | None = None) -> int:
        descriptor = inner_open(path, flags, mode, dir_fd=dir_fd)
        if path == "receipts" and dir_fd is not None:
            live.add(descriptor)
        return descriptor

    def hooked_close(descriptor: int) -> None:
        inner_close(descriptor)
        if descriptor in live:
            live.discard(descriptor)
            if not removed[0]:
                removed[0] = True
                os.rename(recovery, state.root / "moved-recovery")

    monkeypatch.setattr(maintenance.os, "open", recording_open)
    monkeypatch.setattr(maintenance.os, "close", hooked_close)
    _p2_expect_refusal(state)
    assert removed[0] is True
    assert not recovery.exists()
    assert hooks["opens"].leaked == []


@pytest.mark.integration
def test_p2_huge_int_deadline_overflow_should_refuse_before_any_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = _p2_manual(tmp_path)
    opens = _P2Opens(monkeypatch)
    _p2_expect_refusal(state, deadline=10**400)
    assert opens.acquisitions == []


@pytest.mark.integration
def test_p2_postread_leaf_named_stat_oserror_should_refuse(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    state = _p2_prepared(tmp_path)
    leaf = _p2_write(state, _p2_canonical(_p2_document(state)))
    leaf_name = leaf.name
    real_stat = os.stat
    reads = [0]

    def flaky_stat(path: Any, *args: Any, **kwargs: Any) -> Any:
        if path == leaf_name:
            reads[0] += 1
            if reads[0] >= 2:
                raise PermissionError(13, "synthetic post-read stat denial")
        return real_stat(path, *args, **kwargs)

    monkeypatch.setattr(maintenance.os, "stat", flaky_stat)
    _p2_expect_refusal(state)
    assert reads[0] >= 2


@pytest.mark.integration
def test_p2_receipts_directory_named_stat_oserror_should_refuse(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = _p2_prepared(tmp_path)
    _p2_write(state, _p2_canonical(_p2_document(state)))
    real_stat = os.stat
    hits: list[str] = []

    def flaky_stat(path: Any, *args: Any, **kwargs: Any) -> Any:
        if path == "receipts" and kwargs.get("dir_fd") is not None:
            hits.append("receipts")
            if len(hits) == 2:
                raise PermissionError(13, "synthetic receipts stat denial")
        return real_stat(path, *args, **kwargs)

    monkeypatch.setattr(maintenance.os, "stat", flaky_stat)
    _p2_expect_refusal(state)
    assert len(hits) >= 2


@pytest.mark.integration
def test_p2_nul_root_path_should_refuse_before_any_filesystem_attempt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = _p2_manual(tmp_path)
    paths = _p2_paths_with(state, "/not-inspected\x00/receipts")
    attempts: list[tuple[str, Any]] = []
    real_open = os.open
    real_stat = os.stat
    real_lstat = os.lstat

    def spy_open(path: Any, *args: Any, **kwargs: Any) -> int:
        attempts.append(("open", path))
        return real_open(path, *args, **kwargs)

    def spy_stat(path: Any, *args: Any, **kwargs: Any) -> Any:
        attempts.append(("stat", path))
        return real_stat(path, *args, **kwargs)

    def spy_lstat(path: Any, *args: Any, **kwargs: Any) -> Any:
        attempts.append(("lstat", path))
        return real_lstat(path, *args, **kwargs)

    monkeypatch.setattr(maintenance.os, "open", spy_open)
    monkeypatch.setattr(maintenance.os, "stat", spy_stat)
    monkeypatch.setattr(maintenance.os, "lstat", spy_lstat)
    _p2_expect_refusal(state, paths=paths)
    assert attempts == []


@pytest.mark.integration
def test_p2_opens_selftest_should_report_reused_descriptor_live_until_released(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider_live: set[int] = set()
    close_calls: list[int] = []

    def fake_open(path: Any, flags: int, mode: int = 0o777, *, dir_fd: int | None = None) -> int:
        descriptor = 7
        assert descriptor not in provider_live
        provider_live.add(descriptor)
        return descriptor

    def fake_close(descriptor: int) -> None:
        close_calls.append(descriptor)
        provider_live.remove(descriptor)

    fake_os = SimpleNamespace(open=fake_open, close=fake_close)
    owner_module = sys.modules[__name__]
    with monkeypatch.context() as scoped:
        scoped.setattr(owner_module, "os", fake_os)
        scoped.setattr(maintenance, "os", fake_os)
        tracker = _P2Opens(scoped)
        first = fake_os.open("first", 0)
        assert first == 7
        fake_os.close(first)
        second = fake_os.open("second", 0)
        assert second == 7
        assert tracker.leaked == [7]
        assert provider_live == {7}
        assert tracker.acquisitions == [7, 7]
        assert tracker.closes == [7]
        assert [item[0] for item in tracker.opened_names] == ["first", "second"]
        fake_os.close(second)
        assert tracker.leaked == []
        assert provider_live == set()
        assert close_calls == [7, 7]


@pytest.mark.integration
def test_p2_opens_selftest_should_record_duplicate_live_and_unowned_close_violations(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider_live: set[int] = set()
    close_calls: list[int] = []

    def fake_open(path: Any, flags: int, mode: int = 0o777, *, dir_fd: int | None = None) -> int:
        descriptor = 7
        provider_live.add(descriptor)
        return descriptor

    def fake_close(descriptor: int) -> None:
        close_calls.append(descriptor)
        provider_live.discard(descriptor)

    fake_os = SimpleNamespace(open=fake_open, close=fake_close)
    owner_module = sys.modules[__name__]
    with monkeypatch.context() as scoped:
        scoped.setattr(owner_module, "os", fake_os)
        scoped.setattr(maintenance, "os", fake_os)
        tracker = _P2Opens(scoped)
        assert fake_os.open("first", 0) == 7
        assert fake_os.open("second", 0) == 7
        assert len(tracker.violations) == 1
        assert list(tracker.live) == [7]
        fake_os.close(7)
        assert list(tracker.live) == []
        fake_os.close(7)
        assert len(tracker.violations) == 2
        assert close_calls == [7, 7]
        assert tracker.closes == [7]
        assert tracker.acquisitions == [7, 7]


@pytest.mark.integration
def test_p2_opens_selftest_should_keep_live_acquisition_and_raise_on_close_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider_live: set[int] = set()

    def fake_open(path: Any, flags: int, mode: int = 0o777, *, dir_fd: int | None = None) -> int:
        provider_live.add(7)
        return 7

    def fake_close(descriptor: int) -> None:
        raise OSError(5, "synthetic close error")

    fake_os = SimpleNamespace(open=fake_open, close=fake_close)
    owner_module = sys.modules[__name__]
    with monkeypatch.context() as scoped:
        scoped.setattr(owner_module, "os", fake_os)
        scoped.setattr(maintenance, "os", fake_os)
        tracker = _P2Opens(scoped)
        assert fake_os.open("only", 0) == 7
        with pytest.raises(OSError):
            fake_os.close(7)
        assert list(tracker.live) == [7]
        assert provider_live == {7}
        assert tracker.closes == []


# --- B-S2b P3 audited nonzero pre-fence reopen tests (append-only) ---

_AUDIT_REFUSAL = "nonzero reopen audit is unprovable"
_AUDIT_DIRECT = "nonzero reopen|ordinary work remains active|non-coordinator work remains active"


@contextlib.contextmanager
def _p3_drained(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    request_id: str = "a" * 32,
    phase: str = "quiescent",
    pre_request: str | None = None,
    pre_setup: Any = None,
) -> Any:
    from src.services.system_recovery_bootstrap import acquire_process_lock
    from src.services.system_recovery_control import SystemRecoveryControl
    from tests.recovery_lifecycle_helpers import (
        create_accepted_request,
        initialize_installation,
        isolated_engine,
        make_lifecycle_config,
    )

    config = make_lifecycle_config(tmp_path / "p3")
    initialize_installation(config)
    if pre_request is not None:
        terminal = create_accepted_request(config, request_id=pre_request)
        control = SystemRecoveryControl(config)
        try:
            control.transition_request(terminal, to_phase="aborted_before_switch")
        finally:
            control.close()
    owner = create_accepted_request(config, request_id=request_id)
    if phase != "accepted":
        order = ("admission_closed", "quiescent", "protection_verified", "staged_verified")
        control = SystemRecoveryControl(config)
        try:
            for target in order[: order.index(phase) + 1]:
                control.transition_request(owner, to_phase=target)
        finally:
            control.close()
    if pre_setup is not None:
        pre_setup(config, owner)
    lock = acquire_process_lock(config.db_path)
    try:
        with isolated_engine(monkeypatch, config) as database:
            controller = maintenance.MaintenanceController(config=config)
            controller.attach_process_lock(lock)
            with maintenance.install_controller(controller):
                result = asyncio.run(controller.drain_for_maintenance(timeout=10.0))
                assert result.drained, result.reason_code
                yield SimpleNamespace(
                    config=config,
                    owner=owner,
                    controller=controller,
                    database=database,
                    lock=lock,
                )
    finally:
        lock.release()


def _p3_intent(env: Any) -> tuple[Any, Path]:
    from src.services.system_recovery_control import SystemRecoveryControl

    control = SystemRecoveryControl(env.config)
    try:
        artifact = control.register_protection_intent(env.owner)
    finally:
        control.close()
    path = Path(env.config.db_path).with_name(
        Path(env.config.db_path).name + ".crf-recovery-protection-" + artifact.protection_id
    )
    path.write_bytes(b"synthetic incomplete capture")
    path.chmod(0o600)
    return artifact, path


def _p3_control_sql(config: Any, statement: str, params: tuple[Any, ...] = ()) -> None:
    with contextlib.closing(_raw_control(config)) as raw:
        raw.execute(statement, params)


def _p3_artifact_path(config: Any, protection_id: str, *, companion: str = "") -> Path:
    return Path(config.db_path).with_name(
        Path(config.db_path).name + ".crf-recovery-protection-" + protection_id + companion
    )


def _p3_receipt_path(config: Any, owner_id: str) -> Path:
    return Path(config.system_backup_root) / "recovery" / "receipts" / (owner_id + "-aborted.json")


@pytest.mark.integration
def test_zero_artifact_reopen_should_not_use_nonzero_observers(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    def fail(name: str) -> Any:
        def inner(*_args: Any, **_kwargs: Any) -> Any:
            calls.append(name)
            raise AssertionError(f"nonzero observer called: {name}")

        return inner

    names = (
        "_audit_verify_nonzero_reopen",
        "_audit_reopen_owner",
        "_audit_reopen_boundary_locked",
        "_audit_observe_anchor",
        "_audit_observe_inventory",
        "_audit_observe_artifact_metadata",
        "_audit_project_metadata",
        "_audit_observe_post_abort_control",
        "_audit_observe_receipt",
    )
    with _p3_drained(tmp_path, monkeypatch) as env:
        for name in names:
            monkeypatch.setattr(maintenance, name, fail(name), raising=False)
        from src.services.system_recovery_control import SystemRecoveryControl

        monkeypatch.setattr(SystemRecoveryControl, "read_artifact_metadata", fail("read_artifact_metadata"))
        _transition(env.config, env.owner, "aborted_before_switch")
        epoch = env.controller.snapshot().epoch
        env.controller.reopen_pre_fence()
        assert calls == []
        assert env.controller.snapshot().epoch == epoch + 1
        assert env.controller.snapshot().admission_open is True
        assert env.controller._drain_proof is None


@pytest.mark.integration
def test_non_blocked_artifact_state_should_keep_legacy_refusal_without_audit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []

    def fail(*_args: Any, **_kwargs: Any) -> Any:
        calls.append("audit")
        raise AssertionError("nonzero audit must not run for a non-blocked-artifact state")

    with _p3_drained(tmp_path, monkeypatch) as env:
        monkeypatch.setattr(maintenance, "_audit_verify_nonzero_reopen", fail, raising=False)
        _p3_intent(env)
        unknown = Path(env.config.db_path).with_name("crf_editor.db.crf-recovery-mystery-" + "f" * 32)
        unknown.write_bytes(b"unknown reserved name")
        unknown.chmod(0o600)
        _transition(env.config, env.owner, "aborted_before_switch")
        epoch = env.controller.snapshot().epoch
        with pytest.raises(maintenance.MaintenanceStateError, match="installation or generation changed"):
            env.controller.reopen_pre_fence()
        assert calls == []
        assert env.controller.snapshot().epoch == epoch
        assert env.controller.snapshot().admission_open is False
        assert env.controller.snapshot().engine_allowed is False


@pytest.mark.integration
def test_staged_reopen_should_refuse_before_nonzero_audit_even_with_artifact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []

    def fail(*_args: Any, **_kwargs: Any) -> Any:
        calls.append("audit")
        raise AssertionError("nonzero audit must not run for a staged request")

    with _p3_drained(tmp_path, monkeypatch, phase="staged_verified") as env:
        monkeypatch.setattr(maintenance, "_audit_verify_nonzero_reopen", fail, raising=False)
        artifact_path = _p3_artifact_path(env.config, "a" * 32)
        artifact_path.write_bytes(b"synthetic incomplete capture")
        artifact_path.chmod(0o600)
        _transition(env.config, env.owner, "aborted_before_switch")
        epoch = env.controller.snapshot().epoch
        with pytest.raises(maintenance.MaintenanceStateError, match="staged recovery request"):
            env.controller.reopen_pre_fence()
        assert calls == []
        assert env.controller.snapshot().epoch == epoch
        assert env.controller.snapshot().admission_open is False


@pytest.mark.integration
def test_legacy_lock_shapes_should_refuse_nonzero_reopen_with_artifact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.services.system_recovery_bootstrap import ProcessLockHandle, acquire_process_lock
    from src.services.system_recovery_control import SystemRecoveryControl
    from tests.recovery_lifecycle_helpers import (
        create_accepted_request,
        initialize_installation,
        isolated_engine,
        make_lifecycle_config,
    )

    def run_case(case: str) -> None:
        config = make_lifecycle_config(tmp_path / case)
        initialize_installation(config)
        owner = create_accepted_request(config)
        control = SystemRecoveryControl(config)
        try:
            control.transition_request(owner, to_phase="admission_closed")
            control.transition_request(owner, to_phase="quiescent")
        finally:
            control.close()
        real_lock = acquire_process_lock(config.db_path) if case != "no_lock" else None
        forged_fd = None
        try:
            with isolated_engine(monkeypatch, config):
                controller = maintenance.MaintenanceController(config=config)
                if case == "verify_only":
                    controller.attach_process_lock(_VerifyOnlyLock())
                elif case in {"real", "replaced", "forged"}:
                    controller.attach_process_lock(real_lock)
                with maintenance.install_controller(controller):
                    result = asyncio.run(controller.drain_for_maintenance(timeout=10.0))
                    assert result.drained, result.reason_code
                    if case == "later_attach":
                        controller.attach_process_lock(real_lock)
                    elif case == "replaced":
                        controller.attach_process_lock(_VerifyOnlyLock())
                    elif case == "forged":
                        forged_fd = os.open(real_lock.path, os.O_RDONLY | os.O_NOFOLLOW)
                        info = os.fstat(forged_fd)
                        forged = ProcessLockHandle(real_lock.path, forged_fd, os.getpid(), (info.st_dev, info.st_ino))
                        controller.attach_process_lock(forged)
                    artifact = SystemRecoveryControl(config)
                    try:
                        registered = artifact.register_protection_intent(owner)
                    finally:
                        artifact.close()
                    path = _p3_artifact_path(config, registered.protection_id)
                    path.write_bytes(b"synthetic incomplete capture")
                    path.chmod(0o600)
                    _transition(config, owner, "aborted_before_switch")
                    epoch = controller.snapshot().epoch
                    with pytest.raises(maintenance.MaintenanceStateError, match=_AUDIT_REFUSAL):
                        controller.reopen_pre_fence()
                    assert controller.snapshot().epoch == epoch
                    assert controller.snapshot().admission_open is False
                    assert controller.snapshot().engine_allowed is False
                    assert controller._drain_proof is not None
        finally:
            if forged_fd is not None:
                os.close(forged_fd)
            if real_lock is not None:
                real_lock.release()

    for case in ("no_lock", "verify_only", "later_attach", "replaced", "forged"):
        run_case(case)


@pytest.mark.integration
def test_intent_abort_should_reopen_once_and_leave_leftover_unchanged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.services import system_recovery_artifact_projection as projection_module
    from src.services.system_recovery_control import SystemRecoveryControl

    with _p3_drained(tmp_path, monkeypatch) as env:
        artifact, path = _p3_intent(env)
        _transition(env.config, env.owner, "aborted_before_switch")
        before = path.read_bytes(), path.stat().st_ino, path.stat().st_mode
        epoch = env.controller.snapshot().epoch
        projection_calls: list[int] = []
        original_projection = projection_module.project_recovery_artifact_metadata

        def counting_projection(**kwargs: Any) -> Any:
            projection_calls.append(1)
            return original_projection(**kwargs)

        monkeypatch.setattr(projection_module, "project_recovery_artifact_metadata", counting_projection)
        env.controller.reopen_pre_fence()
        state = env.controller.snapshot()
        assert state.admission_open is True
        assert state.engine_allowed is True
        assert state.public_code is None
        assert state.epoch == epoch + 1
        assert env.controller._drain_proof is None
        assert (path.read_bytes(), path.stat().st_ino, path.stat().st_mode) == before
        assert projection_calls == [1]
        assert env.database._engine is None
        assert env.database.get_engine() is not None
        with pytest.raises(maintenance.MaintenanceStateError):
            env.controller.reopen_pre_fence()
        redrain = asyncio.run(env.controller.drain_for_maintenance(timeout=10.0))
        assert redrain.drained is False
        assert redrain.reason_code == "state_refused"
        assert env.controller._drain_proof is None
        assert env.controller.snapshot().admission_open is False
        assert env.controller.snapshot().engine_allowed is False
        assert env.controller.snapshot().public_code == "recovery_blocked"
        check = SystemRecoveryControl(env.config)
        try:
            assert check.get_protection_artifact(env.owner).protection_id == artifact.protection_id
        finally:
            check.close()


@pytest.mark.integration
@pytest.mark.parametrize("receipt_mode", ["authoritative", "tentative", "absent"])
def test_real_wal_protection_abort_variant_should_reopen_without_init_or_mutation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, receipt_mode: str
) -> None:
    from src.services import system_recovery_generation as generation_module
    from src.services.system_recovery_control import SystemRecoveryControl
    from src.services.system_recovery_service import RecoverySecurityCallbacks, SystemRecoveryService
    from tests.recovery_lifecycle_helpers import (
        create_accepted_request,
        enable_synthetic_production,
        initialize_installation,
        isolated_engine,
        run_application,
        snapshot_tree,
    )
    from tests.recovery_storage_helpers import make_config, seed_business_database

    config = make_config(tmp_path / "installation")
    seed_business_database(config)
    connection = sqlite3.connect(config.db_path)
    try:
        assert connection.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
        connection.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
    finally:
        connection.close()
    enable_synthetic_production(monkeypatch)
    initialize_installation(config)
    with isolated_engine(monkeypatch, config) as database:
        session = run_application(config)
        assert session.mode == "normal", session.reason_code
        control = SystemRecoveryControl(config)
        try:
            owner = create_accepted_request(config)
            control.transition_request(owner, to_phase="admission_closed")
            result = asyncio.run(session.controller.drain_for_maintenance(timeout=20.0))
            assert result.drained, result.reason_code
            proof = session.controller._drain_proof
            assert proof is not None
            baseline = proof.live_baseline
            control.transition_request(owner, to_phase="quiescent")
            callbacks = RecoverySecurityCallbacks(
                soft_revoke_agent_credentials=lambda _connection: None,
                verify_admin_readiness=lambda _context: None,
            )
            service = SystemRecoveryService(config, session=session, control=control, callbacks=callbacks)
            descriptor = service.create_pre_protection(owner)
            assert descriptor.request_id == owner
            protection_paths = (
                Path(config.system_backup_root) / "recovery" / "protection" / (descriptor.protection_id + ".json"),
                _p3_artifact_path(config, descriptor.protection_id),
                _p3_artifact_path(config, descriptor.protection_id, companion="-wal"),
                _p3_artifact_path(config, descriptor.protection_id, companion="-shm"),
                _p3_artifact_path(config, descriptor.protection_id, companion="-journal"),
                Path(config.upload_path) / ("logos.crf-recovery-protection-" + descriptor.protection_id),
                Path(config.upload_path) / ("organization-logos.crf-recovery-protection-" + descriptor.protection_id),
                Path(config.design_history_path) / ("objects.crf-recovery-protection-" + descriptor.protection_id),
            )

            live_roots = (
                Path(config.upload_path) / "logos",
                Path(config.upload_path) / "organization-logos",
                Path(config.design_history_path) / "objects",
            )
            protection_roots = (
                Path(config.upload_path) / ("logos.crf-recovery-protection-" + descriptor.protection_id),
                Path(config.upload_path) / ("organization-logos.crf-recovery-protection-" + descriptor.protection_id),
                Path(config.design_history_path) / ("objects.crf-recovery-protection-" + descriptor.protection_id),
            )
            for seeded_root in (*live_roots, *protection_roots):
                assert _p3_regular_depths(seeded_root), f"seeded root lacks a regular file: {seeded_root}"
            assert max(_p3_regular_depths(live_roots[2])) >= 2
            assert max(_p3_regular_depths(protection_roots[2])) >= 2

            def payload_state() -> dict[str, Any]:
                db_path = Path(config.db_path)
                db_info = db_path.stat()
                receipt = _p3_receipt_path(config, owner)
                return {
                    "db": (db_path.read_bytes(), db_info.st_ino, db_info.st_nlink, oct(db_info.st_mode)),
                    "managed": (
                        snapshot_tree(live_roots[0]),
                        snapshot_tree(live_roots[1]),
                        snapshot_tree(live_roots[2]),
                    ),
                    "managed_recursive": tuple(_p3_tree_state(root) for root in live_roots),
                    "protection": tuple(
                        (
                            path.exists(),
                            path.read_bytes() if path.is_file() else None,
                            path.lstat().st_ino if path.exists() else None,
                        )
                        for path in protection_paths
                    ),
                    "protection_recursive": tuple(_p3_tree_state(path) for path in protection_paths[5:8]),
                    "receipt": (receipt.exists(), receipt.read_bytes() if receipt.is_file() else None),
                }

            before_abort = payload_state()
            if receipt_mode == "absent":
                control.transition_request(owner, to_phase="aborted_before_switch")
            else:
                if receipt_mode == "tentative":

                    def marking_fault(*_args: Any, **_kwargs: Any) -> Any:
                        raise OSError("synthetic marking fault")

                    monkeypatch.setattr(service, "_mark_receipt_authoritative", marking_fault)
                outcome = service.abort_before_switch(owner)
                assert outcome.phase == "aborted_before_switch"
                assert (outcome.receipt_sha256 is None) == (receipt_mode == "tentative")
            after_abort = payload_state()
            assert after_abort["db"] == before_abort["db"]
            assert after_abort["managed"] == before_abort["managed"]
            assert after_abort["managed_recursive"] == before_abort["managed_recursive"]
            assert after_abort["protection"] == before_abort["protection"]
            assert after_abort["protection_recursive"] == before_abort["protection_recursive"]
            assert payload_state() == after_abort
            assert maintenance._capture_live_baseline(config) == baseline
            assert database._engine is None
            assert database._count_open_database_family_handles(config.db_path) == 0
            failers: list[str] = []

            def fail(name: str) -> Any:
                def inner(*_args: Any, **_kwargs: Any) -> Any:
                    failers.append(name)
                    raise AssertionError(f"reopen must not run {name}")

                return inner

            epoch = session.controller.snapshot().epoch
            with monkeypatch.context() as scoped:
                scoped.setattr(database, "init_db", fail("init_db"))
                scoped.setattr(database.Base.metadata, "create_all", fail("create_all"))
                scoped.setattr(database, "heal_reserved_admin_account", fail("heal_reserved_admin_account"))
                scoped.setattr(
                    generation_module.SystemRecoveryGenerationProvider, "initialize", fail("provider_initialize")
                )
                scoped.setattr(generation_module.SystemRecoveryGenerationProvider, "load", fail("provider_load"))
                scoped.setattr(database, "get_engine", fail("get_engine"))
                session.controller.reopen_pre_fence()
            state = session.controller.snapshot()
            assert state.admission_open is True
            assert state.engine_allowed is True
            assert state.public_code is None
            assert state.epoch == epoch + 1
            assert session.controller._drain_proof is None
            assert failers == []
            assert database._engine is None
            assert payload_state() == after_abort
        finally:
            control.close()
            session.shutdown()


@pytest.mark.integration
@pytest.mark.parametrize(
    "drift",
    [
        "db_bytes",
        "db_inode",
        "managed_added",
        "managed_content",
        "family_wal",
        "family_journal",
        "family_shm_only",
        "extra_artifact",
        "companion",
        "newline_alias",
        "stage_kind",
        "old_kind",
        "marker_temp",
        "db_artifact_directory",
        "logos_artifact_regular",
        "control_outcome",
        "control_generation",
        "control_rollback_attempt",
        "control_snapshot_counter",
        "control_pending_fence",
        "journal_duplicate_event",
        "journal_extra_info",
        "journal_truncated",
        "extra_request",
        "owner_row",
        "receipt_present_intent",
    ],
)
def test_nonzero_reopen_should_refuse_every_live_drift_without_serving(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, drift: str
) -> None:
    from src.services.system_recovery_types import canonical_bytes
    from tests.recovery_lifecycle_helpers import prepare_private_dir

    def pre_setup(config: Any, _owner: str) -> None:
        if drift == "managed_content":
            logos = prepare_private_dir(Path(config.upload_path) / "logos")
            logo = logos / "logo.bin"
            logo.write_bytes(b"original-logo")
            logo.chmod(0o600)

    engine_calls: list[int] = []

    with _p3_drained(tmp_path, monkeypatch, pre_setup=pre_setup) as env:
        from src import database

        original_reopen = database.reopen_engine_after_abort

        def counting_reopen() -> None:
            engine_calls.append(1)
            original_reopen()

        monkeypatch.setattr(database, "reopen_engine_after_abort", counting_reopen)
        artifact, path = _p3_intent(env)
        protection_id = artifact.protection_id
        _transition(env.config, env.owner, "aborted_before_switch")
        if drift == "db_bytes":
            with open(env.config.db_path, "ab") as handle:
                handle.write(b"x")
        elif drift == "db_inode":
            replacement = Path(env.config.db_path).with_name("replacement.db")
            replacement.write_bytes(Path(env.config.db_path).read_bytes())
            replacement.chmod(0o600)
            os.replace(replacement, env.config.db_path)
        elif drift == "managed_added":
            logos = prepare_private_dir(Path(env.config.upload_path) / "logos")
            added = logos / "added.bin"
            added.write_bytes(b"added")
            added.chmod(0o600)
        elif drift == "managed_content":
            logo = Path(env.config.upload_path) / "logos" / "logo.bin"
            logo.write_bytes(b"changed-logo")
            logo.chmod(0o600)
        elif drift == "family_wal":
            wal = Path(env.config.db_path + "-wal")
            wal.write_bytes(b"nonempty")
            wal.chmod(0o600)
        elif drift == "family_journal":
            journal = Path(env.config.db_path + "-journal")
            journal.write_bytes(b"journal")
            journal.chmod(0o600)
        elif drift == "family_shm_only":
            shm = Path(env.config.db_path + "-shm")
            shm.write_bytes(b"")
            shm.chmod(0o600)
        elif drift == "extra_artifact":
            extra = _p3_artifact_path(env.config, "f" * 32)
            extra.write_bytes(b"extra")
            extra.chmod(0o600)
        elif drift == "companion":
            companion = _p3_artifact_path(env.config, protection_id, companion="-wal")
            companion.write_bytes(b"companion")
            companion.chmod(0o600)
        elif drift == "newline_alias":
            alias = Path(str(path) + "\n")
            alias.write_bytes(b"alias")
            alias.chmod(0o600)
        elif drift == "stage_kind":
            stage = Path(env.config.db_path).with_name(
                Path(env.config.db_path).name + ".crf-recovery-stage-" + protection_id
            )
            stage.write_bytes(b"stage")
            stage.chmod(0o600)
        elif drift == "old_kind":
            old = Path(env.config.db_path).with_name(
                Path(env.config.db_path).name + ".crf-recovery-old-" + protection_id
            )
            old.write_bytes(b"old")
            old.chmod(0o600)
        elif drift == "marker_temp":
            temp = Path(env.config.db_path).parent / (".crf-recovery-installation.json.tmp-" + "a" * 32)
            temp.write_bytes(b"temp")
            temp.chmod(0o600)
        elif drift == "db_artifact_directory":
            path.unlink()
            path.mkdir(mode=0o700)
        elif drift == "logos_artifact_regular":
            upload = prepare_private_dir(Path(env.config.upload_path))
            logos_artifact = upload / ("logos.crf-recovery-protection-" + protection_id)
            logos_artifact.write_bytes(b"regular")
            logos_artifact.chmod(0o600)
        elif drift == "control_outcome":
            _p3_control_sql(
                env.config,
                "UPDATE recovery_request SET outcome = 'completed' WHERE request_id = ?",
                (env.owner,),
            )
        elif drift == "control_generation":
            _p3_control_sql(
                env.config,
                "UPDATE recovery_request SET generation = ? WHERE request_id = ?",
                ("e" * 64, env.owner),
            )
        elif drift == "control_rollback_attempt":
            _p3_control_sql(
                env.config,
                "INSERT INTO recovery_attempt(request_id,attempt_no,process_instance_id,status,detail_code,"
                "started_at,deadline_at,finished_at) VALUES(?,?,?,?,?,?,?,?)",
                (
                    env.owner,
                    1,
                    "b" * 32,
                    "verified",
                    None,
                    "2026-12-21T00:00:00Z",
                    "2026-12-21T00:10:00Z",
                    "2026-12-21T00:05:00Z",
                ),
            )
        elif drift == "control_snapshot_counter":
            import json as json_module

            _p3_control_sql(env.config, "UPDATE recovery_generation SET active_counter = 1 WHERE id = 1")
            marker = Path(env.config.db_path).parent / ".crf-recovery-installation.json"
            value = json_module.loads(marker.read_text(encoding="utf-8"))
            marker.write_bytes(
                canonical_bytes(
                    {
                        "version": 1,
                        "installation_id": value["installation_id"],
                        "control_id": value["control_id"],
                        "fence_counter": 1,
                    }
                )
            )
            marker.chmod(0o600)
        elif drift == "control_pending_fence":
            _p3_control_sql(
                env.config,
                "UPDATE recovery_generation SET prepared_generation = ?, prepared_counter = 1, prepared_at = ?,"
                " prepared_request_id = ? WHERE id = 1",
                ("d" * 64, "2026-12-21T00:00:00Z", "c" * 32),
            )
        elif drift == "journal_duplicate_event":
            _p3_control_sql(
                env.config,
                "INSERT INTO recovery_journal(request_id,seq,event_code,occurred_at) VALUES(?,?,?,?)",
                (env.owner, 6, "protection_started", "2026-12-21T00:00:00Z"),
            )
        elif drift == "journal_extra_info":
            _p3_control_sql(
                env.config,
                "INSERT INTO recovery_journal(request_id,seq,event_code,occurred_at) VALUES(?,?,?,?)",
                (env.owner, 6, "plan_recorded", "2026-12-21T00:00:00Z"),
            )
        elif drift == "journal_truncated":
            _p3_control_sql(
                env.config,
                "DELETE FROM recovery_journal WHERE request_id = ? AND seq = 5",
                (env.owner,),
            )
        elif drift == "extra_request":
            _p3_control_sql(
                env.config,
                "INSERT INTO recovery_request(request_id,review_id,actor_user_id,actor_username,"
                "actor_auth_version,generation,target_kind,target_id,expected_manifest_sha256,"
                "compatibility_digest,contract_digest,target_admin_user_id,target_admin_username,"
                "proof_verified_at,input_hash,source_pin_id,phase,outcome,created_at,updated_at)"
                " SELECT ?, review_id, actor_user_id, actor_username, actor_auth_version, generation, target_kind,"
                " target_id, expected_manifest_sha256, compatibility_digest, contract_digest, target_admin_user_id,"
                " target_admin_username, proof_verified_at, input_hash, source_pin_id, 'aborted_before_switch',"
                " 'aborted_before_switch', created_at, updated_at FROM recovery_request WHERE request_id = ?",
                ("b" * 32, env.owner),
            )
        elif drift == "owner_row":
            _p3_control_sql(
                env.config,
                "INSERT INTO owner(id,kind,run_id) VALUES(1,'restore',?)",
                ("b" * 32,),
            )
        elif drift == "receipt_present_intent":
            root = prepare_private_dir(Path(env.config.system_backup_root))
            recovery = prepare_private_dir(root / "recovery")
            receipts = prepare_private_dir(recovery / "receipts")
            leaf = receipts / (env.owner + "-aborted.json")
            leaf.write_bytes(b"{}")
            leaf.chmod(0o600)
        epoch = env.controller.snapshot().epoch
        with pytest.raises(maintenance.MaintenanceStateError, match=_AUDIT_REFUSAL):
            env.controller.reopen_pre_fence()
        assert env.controller.snapshot().epoch == epoch
        assert env.controller.snapshot().admission_open is False
        assert env.controller.snapshot().engine_allowed is False
        assert env.controller._drain_proof is not None
        assert env.controller._reopening is False
        assert engine_calls == []


@pytest.mark.integration
@pytest.mark.parametrize(
    "drift",
    [
        "config",
        "pid",
        "active_controller",
        "proof",
        "reopening",
        "gates_admission",
        "gates_engine",
        "public_code",
        "engine",
        "stats",
        "raw_handle",
        "lock_none",
        "lock_other",
        "work_child",
        "work_worker",
    ],
)
def test_audit_boundary_predicate_should_refuse_each_drift(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, drift: str
) -> None:
    from src.services.system_recovery_bootstrap import acquire_process_lock
    from src.services.system_recovery_control import SystemRecoveryControl
    from tests.recovery_lifecycle_helpers import (
        create_accepted_request,
        initialize_installation,
        isolated_engine,
        make_lifecycle_config,
    )

    config = make_lifecycle_config(tmp_path / "boundary")
    initialize_installation(config)
    owner = create_accepted_request(config)
    control = SystemRecoveryControl(config)
    try:
        control.transition_request(owner, to_phase="admission_closed")
        control.transition_request(owner, to_phase="quiescent")
    finally:
        control.close()
    lock = acquire_process_lock(config.db_path)
    try:
        with isolated_engine(monkeypatch, config) as database:
            controller = maintenance.MaintenanceController(config=config)
            controller.attach_process_lock(lock)
            with maintenance.install_controller(controller):
                result = asyncio.run(controller.drain_for_maintenance(timeout=10.0))
                assert result.drained, result.reason_code
                proof = controller._drain_proof
                assert proof is not None
                ticket = None
                child = None
                completion = None
                raw_fd = None
                saved_config = controller._config
                saved_pid = controller._owner_pid
                saved_public = controller._public_code
                saved_engine = database._engine
                saved_stats = database._engine_stats
                saved_lock = controller._process_lock
                saved_proof = controller._drain_proof
                controller._reopening = True
                try:
                    if drift == "config":
                        controller._config = SimpleNamespace(db_path=config.db_path)
                    elif drift == "pid":
                        controller._owner_pid = 0
                    elif drift == "active_controller":
                        other = maintenance.install_controller(maintenance.MaintenanceController(config=config))
                        other.__enter__()
                        try:
                            with pytest.raises(
                                maintenance.MaintenanceStateError, match=_AUDIT_DIRECT
                            ) as active_refusal:
                                maintenance._audit_reopen_boundary_locked(controller, proof, time.monotonic() + 60)
                            _p3_assert_clean_cause(active_refusal.value)
                            assert str(active_refusal.value) == "nonzero reopen controller state is invalid"
                        finally:
                            other.__exit__(None, None, None)
                        return
                    elif drift == "proof":
                        controller._drain_proof = None
                    elif drift == "reopening":
                        controller._reopening = False
                    elif drift == "gates_admission":
                        controller._admission_open = True
                    elif drift == "gates_engine":
                        controller._engine_allowed = True
                    elif drift == "public_code":
                        controller._public_code = maintenance.MAINTENANCE_RECOVERY_BLOCKED
                    elif drift == "engine":
                        database._engine = object()
                    elif drift == "stats":
                        database._engine_stats = {"checked_out": 0}
                    elif drift == "raw_handle":
                        raw_fd = os.open(config.db_path, os.O_RDONLY)
                    elif drift == "lock_none":
                        controller._process_lock = None
                    elif drift == "lock_other":
                        controller._process_lock = _VerifyOnlyLock()
                    elif drift == "work_child":
                        ticket = controller.acquire_coordinator("coordinator")
                        child = controller.open_child(ticket, "coordinator-child")
                    elif drift == "work_worker":
                        ticket = controller.acquire_coordinator("coordinator")
                        completion = threading.Event()
                        controller.attach_worker(ticket, maintenance.CompletionSignalledWorker(completion))
                    with pytest.raises(maintenance.MaintenanceStateError) as boundary:
                        maintenance._audit_reopen_boundary_locked(controller, proof, time.monotonic() + 60)
                    _p3_assert_clean_cause(boundary.value)
                    expected_boundary_message = (
                        "nonzero reopen engine state is invalid"
                        if drift in {"engine", "stats", "raw_handle"}
                        else "non-coordinator work remains active for candidate proof"
                        if drift in {"work_child", "work_worker"}
                        else "nonzero reopen controller state is invalid"
                    )
                    assert str(boundary.value) == expected_boundary_message
                finally:
                    controller._config = saved_config
                    controller._owner_pid = saved_pid
                    controller._public_code = saved_public
                    database._engine = saved_engine
                    database._engine_stats = saved_stats
                    controller._process_lock = saved_lock
                    controller._drain_proof = saved_proof
                    controller._reopening = False
                    if raw_fd is not None:
                        os.close(raw_fd)
                    if child is not None:
                        child.close()
                    if ticket is not None:
                        ticket.close()
                    if completion is not None:
                        completion.set()
    finally:
        lock.release()


@pytest.mark.integration
def test_audit_boundary_should_allow_clean_state_and_coordinator_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.services.system_recovery_bootstrap import acquire_process_lock
    from src.services.system_recovery_control import SystemRecoveryControl
    from tests.recovery_lifecycle_helpers import (
        create_accepted_request,
        initialize_installation,
        isolated_engine,
        make_lifecycle_config,
    )

    config = make_lifecycle_config(tmp_path / "boundary-ok")
    initialize_installation(config)
    owner = create_accepted_request(config)
    control = SystemRecoveryControl(config)
    try:
        control.transition_request(owner, to_phase="admission_closed")
        control.transition_request(owner, to_phase="quiescent")
    finally:
        control.close()
    lock = acquire_process_lock(config.db_path)
    try:
        with isolated_engine(monkeypatch, config):
            controller = maintenance.MaintenanceController(config=config)
            controller.attach_process_lock(lock)
            with maintenance.install_controller(controller):
                assert asyncio.run(controller.drain_for_maintenance(timeout=10.0)).drained
                proof = controller._drain_proof
                assert proof is not None
                controller._reopening = True
                try:
                    maintenance._audit_reopen_boundary_locked(controller, proof, time.monotonic() + 60)
                    root = controller.acquire_coordinator("coordinator")
                    try:
                        maintenance._audit_reopen_boundary_locked(controller, proof, time.monotonic() + 60)
                    finally:
                        root.close()
                finally:
                    controller._reopening = False
    finally:
        lock.release()


@pytest.mark.integration
def test_audit_should_call_each_observer_twice_and_projection_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _p3_drained(tmp_path, monkeypatch) as env:
        from src.services import system_recovery_artifact_inventory as inventory_module
        from src.services import system_recovery_artifact_projection as projection_module
        from src.services import system_recovery_generation as generation_module
        from src.services.system_recovery_control import SystemRecoveryControl

        counts = {"anchor": 0, "inventory": 0, "metadata": 0, "projection": 0, "control": 0, "receipt": 0}
        original_anchor = generation_module.inspect_anchor_binding
        original_inventory = inventory_module.inventory_recovery_artifacts
        original_metadata = SystemRecoveryControl.read_artifact_metadata
        original_projection = projection_module.project_recovery_artifact_metadata
        original_receipt = maintenance._audit_observe_abort_receipt
        original_control = maintenance._audit_observe_post_abort_control

        def count(name: str, original: Any) -> Any:
            def inner(*args: Any, **kwargs: Any) -> Any:
                counts[name] += 1
                return original(*args, **kwargs)

            return inner

        monkeypatch.setattr(generation_module, "inspect_anchor_binding", count("anchor", original_anchor))
        monkeypatch.setattr(inventory_module, "inventory_recovery_artifacts", count("inventory", original_inventory))
        monkeypatch.setattr(SystemRecoveryControl, "read_artifact_metadata", count("metadata", original_metadata))
        monkeypatch.setattr(
            projection_module, "project_recovery_artifact_metadata", count("projection", original_projection)
        )
        monkeypatch.setattr(maintenance, "_audit_observe_abort_receipt", count("receipt", original_receipt))
        monkeypatch.setattr(
            maintenance, "_audit_observe_post_abort_control", count("control", original_control), raising=False
        )
        _p3_intent(env)
        _transition(env.config, env.owner, "aborted_before_switch")
        env.controller.reopen_pre_fence()
        assert counts == {"anchor": 2, "inventory": 2, "metadata": 2, "projection": 1, "control": 2, "receipt": 2}


@pytest.mark.integration
def test_receipt_drift_between_passes_should_refuse(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with _p3_drained(tmp_path, monkeypatch) as env:
        _p3_intent(env)
        _transition(env.config, env.owner, "aborted_before_switch")
        calls: list[int] = []

        def drifting_receipt(*_args: Any, **_kwargs: Any) -> Any:
            calls.append(1)
            index = len(calls)
            return maintenance._audit_ReceiptObservation(
                chain=((1, index),),
                missing=None,
                missing_parent=None,
                directory_meta=None,
                leaf_meta=None,
                receipt_sha256=str(index) * 64,
            )

        monkeypatch.setattr(maintenance, "_audit_observe_receipt", drifting_receipt, raising=False)
        epoch = env.controller.snapshot().epoch
        with pytest.raises(maintenance.MaintenanceStateError, match=_AUDIT_REFUSAL):
            env.controller.reopen_pre_fence()
        assert len(calls) == 2
        assert env.controller.snapshot().epoch == epoch
        assert env.controller.snapshot().admission_open is False


@pytest.mark.integration
def test_observation_error_should_refuse_without_engine_call(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from src import database

    with _p3_drained(tmp_path, monkeypatch) as env:
        _p3_intent(env)
        _transition(env.config, env.owner, "aborted_before_switch")
        calls: list[str] = []
        engine_calls: list[int] = []

        def failing_inventory(*_args: Any, **_kwargs: Any) -> Any:
            calls.append("inventory")
            raise RuntimeError("synthetic observation failure")

        def counting_reopen() -> None:
            engine_calls.append(1)
            raise AssertionError("engine must not be reopened after an audit failure")

        monkeypatch.setattr(maintenance, "_audit_observe_inventory", failing_inventory, raising=False)
        monkeypatch.setattr(database, "reopen_engine_after_abort", counting_reopen)
        epoch = env.controller.snapshot().epoch
        with pytest.raises(maintenance.MaintenanceStateError, match=_AUDIT_REFUSAL):
            env.controller.reopen_pre_fence()
        assert calls == ["inventory"]
        assert engine_calls == []
        assert env.controller.snapshot().epoch == epoch
        assert env.controller.snapshot().admission_open is False
        assert env.controller._drain_proof is not None


@pytest.mark.integration
def test_expired_and_mid_audit_deadlines_should_refuse_without_engine_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src import database
    from src.services import system_recovery_storage as storage_module
    from src.services.system_recovery_storage import WorkGuard

    with _p3_drained(tmp_path, monkeypatch) as env:
        _p3_intent(env)
        _transition(env.config, env.owner, "aborted_before_switch")
        engine_calls: list[int] = []

        def counting_reopen() -> None:
            engine_calls.append(1)
            raise AssertionError("engine must not be reopened when the deadline expires")

        monkeypatch.setattr(database, "reopen_engine_after_abort", counting_reopen)
        expired = WorkGuard(deadline=time.monotonic() - 1)
        monkeypatch.setattr(storage_module, "phase_guard", lambda *_a, **_k: expired)
        epoch = env.controller.snapshot().epoch
        with pytest.raises(maintenance.MaintenanceStateError, match=_AUDIT_REFUSAL):
            env.controller.reopen_pre_fence()
        assert engine_calls == []
        assert env.controller.snapshot().epoch == epoch
        assert env.controller.snapshot().admission_open is False

        class MidAuditGuard:
            def __init__(self, deadline: float) -> None:
                self.deadline = deadline
                self.calls = 0

            def check(self) -> None:
                self.calls += 1
                if self.calls >= 2:
                    raise maintenance.MaintenanceStateError("deadline expired")

        guard = MidAuditGuard(time.monotonic() + 60)
        monkeypatch.setattr(storage_module, "phase_guard", lambda *_a, **_k: guard)
        with pytest.raises(maintenance.MaintenanceStateError, match=_AUDIT_REFUSAL):
            env.controller.reopen_pre_fence()
        assert guard.calls == 2
        assert engine_calls == []
        assert env.controller._drain_proof is not None


@pytest.mark.integration
def test_in_audit_proof_invalidation_should_refuse_without_engine_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src import database

    with _p3_drained(tmp_path, monkeypatch) as env:
        _p3_intent(env)
        _transition(env.config, env.owner, "aborted_before_switch")
        original_inventory = maintenance._audit_observe_inventory
        calls: list[str] = []
        engine_calls: list[int] = []

        def invalidating_inventory(config: Any, expected_count: int, deadline: float) -> Any:
            calls.append("inventory")
            env.controller._drain_proof = None
            return original_inventory(config, expected_count, deadline)

        def counting_reopen() -> None:
            engine_calls.append(1)
            raise AssertionError("engine must not be reopened after proof invalidation")

        monkeypatch.setattr(maintenance, "_audit_observe_inventory", invalidating_inventory, raising=False)
        monkeypatch.setattr(database, "reopen_engine_after_abort", counting_reopen)
        epoch = env.controller.snapshot().epoch
        with pytest.raises(maintenance.MaintenanceStateError, match=_AUDIT_REFUSAL):
            env.controller.reopen_pre_fence()
        assert calls == ["inventory", "inventory"]
        assert engine_calls == []
        assert env.controller.snapshot().epoch == epoch
        assert env.controller.snapshot().admission_open is False
        assert env.controller._drain_proof is None
        assert env.controller._reopening is False


@pytest.mark.integration
def test_late_engine_fault_should_attempt_once_without_serving(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from src import database

    with _p3_drained(tmp_path, monkeypatch) as env:
        _p3_intent(env)
        _transition(env.config, env.owner, "aborted_before_switch")
        engine_calls: list[int] = []

        def failing_reopen() -> None:
            engine_calls.append(1)
            raise database.EngineQuiescenceError("synthetic_engine_fault")

        monkeypatch.setattr(database, "reopen_engine_after_abort", failing_reopen)
        proof = env.controller._drain_proof
        epoch = env.controller.snapshot().epoch
        with pytest.raises(database.EngineQuiescenceError):
            env.controller.reopen_pre_fence()
        assert engine_calls == [1]
        assert env.controller.snapshot().epoch == epoch
        assert env.controller.snapshot().admission_open is False
        assert env.controller.snapshot().engine_allowed is False
        assert env.controller._drain_proof is proof
        assert env.controller._reopening is False
        assert database._engine is None


@pytest.mark.integration
def test_post_engine_invalidation_fault_should_attempt_once_without_serving(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src import database

    with _p3_drained(tmp_path, monkeypatch) as env:
        _p3_intent(env)
        _transition(env.config, env.owner, "aborted_before_switch")
        engine_calls: list[int] = []

        def invalidating_reopen() -> None:
            engine_calls.append(1)
            env.controller._drain_proof = None

        monkeypatch.setattr(database, "reopen_engine_after_abort", invalidating_reopen)
        epoch = env.controller.snapshot().epoch
        with pytest.raises(maintenance.MaintenanceStateError, match="drain proof was invalidated"):
            env.controller.reopen_pre_fence()
        assert engine_calls == [1]
        assert env.controller.snapshot().epoch == epoch
        assert env.controller.snapshot().admission_open is False
        assert env.controller.snapshot().engine_allowed is False
        assert env.controller._drain_proof is None
        assert env.controller._reopening is False
        assert database._engine is None


def _p3_metadata(env: Any) -> tuple[Any, Any, Any]:
    from src.services.system_recovery_control import SystemRecoveryControl

    control = SystemRecoveryControl(env.config)
    try:
        metadata = control.read_artifact_metadata()
    finally:
        control.close()
    from src.services.system_recovery_artifact_inventory import inventory_recovery_artifacts

    inventory = inventory_recovery_artifacts(env.config)
    proof = env.controller._drain_proof
    return metadata, inventory, proof


def _p3_prepare_aborted_intent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Any, Any, Any, Any]:
    env_cm = _p3_drained(tmp_path, monkeypatch)
    env = env_cm.__enter__()
    artifact, _path = _p3_intent(env)
    _transition(env.config, env.owner, "aborted_before_switch")
    return env, env_cm, artifact, env.controller._drain_proof


@pytest.mark.integration
@pytest.mark.parametrize(
    "case",
    [
        "none",
        "type",
        "status",
        "total",
        "dup_request",
        "two_active",
        "staged",
        "no_active",
        "journals_empty",
        "journals_wrong_owner",
        "journals_total_zero",
        "prefixes_empty",
        "prefix_wrong_owner",
        "prefix_substituted",
        "prefix_total_mismatch",
        "no_config_paths",
        "no_lock",
        "no_baseline",
        "snapshot_none",
        "snapshot_bad_hex",
        "snapshot_bad_counter",
    ],
)
def test_audit_reopen_owner_should_refuse_proof_shape_and_prefix_drift(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    from dataclasses import replace

    from src.services.system_recovery_types import RecoveryJournalEntry

    env, env_cm, _artifact, proof = _p3_prepare_aborted_intent(tmp_path, monkeypatch)
    try:
        assert proof is not None
        candidate: Any = proof
        owner = env.owner
        when = "2026-12-21T00:00:00Z"
        entries = proof.active_journal_prefixes[0][1]
        if case == "none":
            candidate = None
        elif case == "type":
            candidate = SimpleNamespace()
        elif case == "status":
            candidate = replace(proof, status="normal")
        elif case == "total":
            candidate = replace(proof, request_total=2)
        elif case == "dup_request":
            candidate = replace(
                proof, requests=((owner, "quiescent"), (owner, "aborted_before_switch")), request_total=2
            )
        elif case == "two_active":
            candidate = replace(proof, requests=((owner, "quiescent"), ("b" * 32, "admission_closed")), request_total=2)
        elif case == "staged":
            candidate = replace(proof, requests=((owner, "staged_verified"),))
        elif case == "no_active":
            candidate = replace(proof, requests=((owner, "aborted_before_switch"),))
        elif case == "journals_empty":
            candidate = replace(proof, active_journals=())
        elif case == "journals_wrong_owner":
            candidate = replace(proof, active_journals=(("b" * 32, 3),))
        elif case == "journals_total_zero":
            candidate = replace(proof, active_journals=((owner, 0),))
        elif case == "prefixes_empty":
            candidate = replace(proof, active_journal_prefixes=())
        elif case == "prefix_wrong_owner":
            candidate = replace(proof, active_journal_prefixes=(("b" * 32, entries),))
        elif case == "prefix_substituted":
            substituted = entries[:2] + (
                RecoveryJournalEntry(request_id=owner, seq=3, event_code="protection_started", occurred_at=when),
            )
            candidate = replace(proof, active_journal_prefixes=((owner, substituted),))
        elif case == "prefix_total_mismatch":
            candidate = replace(proof, active_journals=((owner, 2),))
        elif case == "no_config_paths":
            candidate = replace(proof, config_paths=None)
        elif case == "no_lock":
            candidate = replace(proof, process_lock=None)
        elif case == "no_baseline":
            candidate = replace(proof, live_baseline=None)
        elif case == "snapshot_none":
            candidate = replace(proof, snapshot=None)
        elif case == "snapshot_bad_hex":
            candidate = replace(proof, snapshot=replace(proof.snapshot, generation="not-hex"))
        elif case == "snapshot_bad_counter":
            candidate = replace(proof, snapshot=replace(proof.snapshot, counter=-1))
        with pytest.raises(maintenance.MaintenanceStateError) as refused:
            maintenance._audit_reopen_owner(candidate)
        _p3_assert_clean_cause(refused.value)
        expected_owner_message = (
            "captured recovery journal prefix is incoherent"
            if case in {"prefix_substituted", "prefix_total_mismatch"}
            else "nonzero reopen drain proof is invalid"
        )
        assert str(refused.value) == expected_owner_message
    finally:
        env_cm.__exit__(None, None, None)


@pytest.mark.integration
@pytest.mark.parametrize(
    "case",
    [
        "type",
        "snapshot",
        "registry_absent",
        "two_protections",
        "protection_total_mismatch",
        "protection_limit",
        "pair_active",
        "pair_protection_id",
        "pair_owner",
        "pair_id_mismatch",
        "fence_evidence",
        "fence_owner",
        "two_pairs",
        "pair_total_mismatch",
        "pair_limit",
        "artifact_type",
        "artifact_owner",
        "artifact_state_unknown",
        "artifact_pre_counter",
        "artifact_pre_generation",
        "artifact_protection_id",
        "artifact_installation_id",
        "artifact_control_id",
    ],
)
def test_audit_artifact_metadata_should_refuse_each_row_pair_fence_snapshot_drift(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    from dataclasses import replace

    from src.services.system_recovery_control import SystemRecoveryControl
    from src.services.system_recovery_types import (
        FenceObservation,
        ProtectionArtifactPage,
        RequestFenceEvidence,
        RetainedPairPage,
    )

    env, env_cm, _artifact, proof = _p3_prepare_aborted_intent(tmp_path, monkeypatch)
    try:
        metadata, _inventory, _ = _p3_metadata(env)
        artifact = metadata.protections.items[0]
        pair = metadata.pairs.items[0]
        snapshot = metadata.snapshot
        candidate: Any = metadata
        if case == "type":
            candidate = SimpleNamespace()
        elif case == "snapshot":
            candidate = replace(metadata, snapshot=replace(snapshot, counter=snapshot.counter + 1))
        elif case == "registry_absent":
            candidate = replace(metadata, registry_present=False)
        elif case == "two_protections":
            page = ProtectionArtifactPage(items=(artifact, artifact), total=2, limit=100)
            candidate = replace(metadata, protections=page)
        elif case == "protection_total_mismatch":
            page = ProtectionArtifactPage(items=(artifact,), total=0, limit=100)
            candidate = replace(metadata, protections=page)
        elif case == "protection_limit":
            page = ProtectionArtifactPage(items=(artifact,), total=1, limit=99)
            candidate = replace(metadata, protections=page)
        elif case == "pair_active":
            active = replace(
                pair,
                state="active",
                protection_id=artifact.protection_id,
                old_generation_id=snapshot.generation[:32],
                activated_at="2026-12-21T00:00:00Z",
            )
            candidate = replace(metadata, pairs=RetainedPairPage(items=(active,), total=1, limit=100))
        elif case == "pair_protection_id":
            mutated = replace(pair, protection_id="c" * 32)
            candidate = replace(metadata, pairs=RetainedPairPage(items=(mutated,), total=1, limit=100))
        elif case == "pair_owner":
            mutated = replace(pair, request_id="b" * 32)
            candidate = replace(metadata, pairs=RetainedPairPage(items=(mutated,), total=1, limit=100))
        elif case == "pair_id_mismatch":
            mutated = replace(pair, pair_id="c" * 32)
            candidate = replace(metadata, pairs=RetainedPairPage(items=(mutated,), total=1, limit=100))
        elif case == "fence_evidence":
            evidence = RequestFenceEvidence(
                request_id=env.owner,
                installation_id=snapshot.installation_id,
                control_id=snapshot.control_id,
                pre_counter=snapshot.counter,
                pre_generation=snapshot.generation,
                post_counter=snapshot.counter + 1,
                post_generation="c" * 64,
                committed_at="2026-12-21T00:00:00Z",
            )
            candidate = replace(metadata, fences=(FenceObservation(request_id=env.owner, evidence=evidence),))
        elif case == "fence_owner":
            candidate = replace(metadata, fences=(FenceObservation(request_id="b" * 32, evidence=None),))
        elif case == "two_pairs":
            page = RetainedPairPage(items=(pair, pair), total=2, limit=100)
            candidate = replace(metadata, pairs=page)
        elif case == "pair_total_mismatch":
            page = RetainedPairPage(items=(pair,), total=2, limit=100)
            candidate = replace(metadata, pairs=page)
        elif case == "pair_limit":
            page = RetainedPairPage(items=(pair,), total=1, limit=99)
            candidate = replace(metadata, pairs=page)
        elif case == "artifact_type":
            mutated_artifact = SimpleNamespace(**vars(artifact))
            page = ProtectionArtifactPage(items=(mutated_artifact,), total=1, limit=100)
            candidate = replace(metadata, protections=page)
        elif case == "artifact_owner":
            mutated_artifact = replace(artifact, request_id="b" * 32)
            page = ProtectionArtifactPage(items=(mutated_artifact,), total=1, limit=100)
            candidate = replace(metadata, protections=page)
        elif case == "artifact_state_unknown":
            mutated_artifact = replace(artifact, state="other")
            page = ProtectionArtifactPage(items=(mutated_artifact,), total=1, limit=100)
            candidate = replace(metadata, protections=page)
        elif case == "artifact_pre_counter":
            mutated_artifact = replace(artifact, pre_counter=snapshot.counter + 1)
            page = ProtectionArtifactPage(items=(mutated_artifact,), total=1, limit=100)
            candidate = replace(metadata, protections=page)
        elif case == "artifact_pre_generation":
            mutated_artifact = replace(artifact, pre_generation="d" * 64)
            page = ProtectionArtifactPage(items=(mutated_artifact,), total=1, limit=100)
            candidate = replace(metadata, protections=page)
        elif case == "artifact_protection_id":
            mutated_artifact = replace(artifact, protection_id="d" * 32)
            page = ProtectionArtifactPage(items=(mutated_artifact,), total=1, limit=100)
            candidate = replace(metadata, protections=page)
        elif case == "artifact_installation_id":
            mutated_artifact = replace(artifact, installation_id="d" * 32)
            page = ProtectionArtifactPage(items=(mutated_artifact,), total=1, limit=100)
            candidate = replace(metadata, protections=page)
        elif case == "artifact_control_id":
            mutated_artifact = replace(artifact, control_id="d" * 32)
            page = ProtectionArtifactPage(items=(mutated_artifact,), total=1, limit=100)
            candidate = replace(metadata, protections=page)
        consumed: list[Any] = []

        def supply_metadata(self: Any) -> Any:
            consumed.append((self, candidate))
            return candidate

        monkeypatch.setattr(SystemRecoveryControl, "read_artifact_metadata", supply_metadata)
        with pytest.raises(maintenance.MaintenanceStateError) as refused:
            maintenance._audit_observe_artifact_metadata(env.config, env.owner, proof.snapshot, time.monotonic() + 60)
        assert len(consumed) == 1 and consumed[0][1] is candidate
        assert type(consumed[0][0]) is SystemRecoveryControl
        _p3_assert_clean_cause(refused.value)
        assert str(refused.value) == "nonzero reopen artifact metadata is unprovable"
    finally:
        env_cm.__exit__(None, None, None)


@pytest.mark.integration
@pytest.mark.parametrize(
    "case",
    [
        "type",
        "coverage_partial",
        "coverage_reasons",
        "protection_total",
        "pair_total",
        "inventory_status",
        "inventory_digest",
        "inventory_unknown",
        "inventory_scopes",
        "inventory_entries",
        "protection_class",
        "protection_reason_wrong",
        "protection_reason_extra",
        "protection_present_roles",
        "protection_missing_roles",
        "protection_unobserved",
        "protection_invalid",
        "protection_metadata_state",
        "protection_id",
        "pair_class",
        "pair_reason",
        "pair_state",
        "entry_class",
        "entry_reason",
        "entry_missing",
        "entry_duplicate",
    ],
)
def test_audit_project_metadata_should_refuse_classification_and_role_drift(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    from dataclasses import replace

    from src.services import system_recovery_artifact_projection as projection_module

    env, env_cm, _artifact, _proof = _p3_prepare_aborted_intent(tmp_path, monkeypatch)
    try:
        metadata, inventory, _ = _p3_metadata(env)
        projection = projection_module.project_recovery_artifact_metadata(
            snapshot=metadata.snapshot,
            inventory=inventory,
            protections=metadata.protections,
            pairs=metadata.pairs,
            fences=metadata.fences,
        )
        protection_output = projection.protections[0]
        pair_output = projection.pairs[0]
        entry_output = projection.entries[0]
        candidate: Any = projection
        if case == "type":
            candidate = SimpleNamespace()
        elif case == "coverage_partial":
            candidate = replace(projection, coverage="partial")
        elif case == "coverage_reasons":
            candidate = replace(projection, coverage_reasons=("x",))
        elif case == "protection_total":
            candidate = replace(projection, protection_total=2)
        elif case == "pair_total":
            candidate = replace(projection, pair_total=2)
        elif case == "inventory_status":
            candidate = replace(projection, inventory=replace(projection.inventory, status="incomplete"))
        elif case == "inventory_digest":
            candidate = replace(projection, inventory=replace(projection.inventory, digest="d" * 64))
        elif case == "inventory_unknown":
            candidate = replace(projection, inventory=replace(projection.inventory, unknown_reserved_count=1))
        elif case == "inventory_scopes":
            candidate = replace(projection, inventory=replace(projection.inventory, scopes=()))
        elif case == "inventory_entries":
            candidate = replace(projection, inventory=replace(projection.inventory, entries=()))
        elif case == "protection_class":
            mutated = replace(protection_output, classification="unknown")
            candidate = replace(projection, protections=(mutated,))
        elif case == "protection_reason_wrong":
            mutated = replace(protection_output, reasons=("verified_incomplete",))
            candidate = replace(projection, protections=(mutated,))
        elif case == "protection_reason_extra":
            mutated = replace(protection_output, reasons=("intent_unfenced", "member_invalid"))
            candidate = replace(projection, protections=(mutated,))
        elif case == "protection_present_roles":
            mutated = replace(protection_output, present_roles=("database", "logos"))
            candidate = replace(projection, protections=(mutated,))
        elif case == "protection_missing_roles":
            mutated = replace(protection_output, missing_roles=())
            candidate = replace(projection, protections=(mutated,))
        elif case == "protection_unobserved":
            mutated = replace(protection_output, unobserved_roles=("logos",))
            candidate = replace(projection, protections=(mutated,))
        elif case == "protection_invalid":
            mutated = replace(protection_output, invalid_roles=("database",))
            candidate = replace(projection, protections=(mutated,))
        elif case == "protection_metadata_state":
            mutated = replace(protection_output, metadata_state="verified")
            candidate = replace(projection, protections=(mutated,))
        elif case == "protection_id":
            mutated = replace(protection_output, protection_id="d" * 32)
            candidate = replace(projection, protections=(mutated,))
        elif case == "pair_class":
            mutated_pair = replace(pair_output, classification="unknown")
            candidate = replace(projection, pairs=(mutated_pair,))
        elif case == "pair_reason":
            mutated_pair = replace(pair_output, reasons=("retained_metadata",))
            candidate = replace(projection, pairs=(mutated_pair,))
        elif case == "pair_state":
            mutated_pair = replace(pair_output, state="active")
            candidate = replace(projection, pairs=(mutated_pair,))
        elif case == "entry_class":
            mutated_entry = replace(entry_output, classification="unknown")
            candidate = replace(projection, entries=(mutated_entry,))
        elif case == "entry_reason":
            mutated_entry = replace(entry_output, reasons=("retained_metadata",))
            candidate = replace(projection, entries=(mutated_entry,))
        elif case == "entry_missing":
            candidate = replace(projection, entries=())
        elif case == "entry_duplicate":
            candidate = replace(projection, entries=(entry_output, entry_output))
        consumed: list[dict[str, Any]] = []

        def supply_projection(**kwargs: Any) -> Any:
            consumed.append(kwargs)
            return candidate

        monkeypatch.setattr(projection_module, "project_recovery_artifact_metadata", supply_projection)
        with pytest.raises(maintenance.MaintenanceStateError) as refused:
            maintenance._audit_project_metadata(metadata, inventory, time.monotonic() + 60)
        assert len(consumed) == 1 and consumed[0]["inventory"] is inventory
        assert consumed[0]["snapshot"] == metadata.snapshot
        _p3_assert_clean_cause(refused.value)
        assert str(refused.value) == "nonzero reopen metadata projection is unprovable"
    finally:
        env_cm.__exit__(None, None, None)


@pytest.mark.integration
@pytest.mark.parametrize(
    "case",
    [
        "type",
        "status_in_progress",
        "page_type",
        "page_total_mismatch",
        "page_extra_request",
        "page_duplicate",
        "page_bad_id",
        "owner_outcome_none",
        "owner_generation",
        "owner_rollback",
        "journal_type",
        "journal_extra",
        "journal_missing_abort",
        "journal_seq_gap",
        "journal_owner",
        "journal_prefix",
        "recorded_total_zero",
        "recorded_total_full",
    ],
)
def test_audit_post_abort_control_should_refuse_page_and_history_drift(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    from dataclasses import replace

    from src.services.system_recovery_control import SystemRecoveryControl
    from src.services.system_recovery_types import JournalPage, RequestPage

    env, env_cm, _artifact, proof = _p3_prepare_aborted_intent(tmp_path, monkeypatch)
    try:
        control = SystemRecoveryControl(env.config)
        try:
            status = control.maintenance_status()
            page = control.list_requests(limit=100)
            journal = control.list_journal(env.owner, limit=100)
        finally:
            control.close()
        recorded_total = proof.active_journals[0][1]
        prefix_entries = proof.active_journal_prefixes[0][1]
        item = page.items[0]
        entry = journal.items[0]
        candidate_status = status
        candidate_page: Any = page
        candidate_journal: Any = journal
        if case == "type":
            candidate_status = 0
        elif case == "status_in_progress":
            candidate_status = "recovery_in_progress"
        elif case == "page_type":
            candidate_page = SimpleNamespace()
        elif case == "page_total_mismatch":
            candidate_page = RequestPage(items=page.items, total=2, limit=100)
        elif case == "page_extra_request":
            extra = replace(item, request_id="b" * 32)
            candidate_page = RequestPage(items=(item, extra), total=2, limit=100)
        elif case == "page_duplicate":
            candidate_page = RequestPage(items=(item, item), total=2, limit=100)
        elif case == "page_bad_id":
            bad = replace(item, request_id="bad")
            candidate_page = RequestPage(items=(bad,), total=1, limit=100)
        elif case == "owner_outcome_none":
            candidate_page = RequestPage(items=(replace(item, outcome=None),), total=1, limit=100)
        elif case == "owner_generation":
            candidate_page = RequestPage(items=(replace(item, generation="e" * 64),), total=1, limit=100)
        elif case == "owner_rollback":
            candidate_page = RequestPage(items=(replace(item, rollback_attempts_used=1),), total=1, limit=100)
        elif case == "journal_type":
            candidate_journal = SimpleNamespace()
        elif case == "journal_extra":
            extra_entry = replace(entry, seq=len(journal.items) + 1, event_code="protection_started")
            candidate_journal = JournalPage(
                items=journal.items + (extra_entry,), total=len(journal.items) + 1, limit=100
            )
        elif case == "journal_missing_abort":
            candidate_journal = JournalPage(items=journal.items[:-1], total=len(journal.items) - 1, limit=100)
        elif case == "journal_seq_gap":
            gap = replace(journal.items[-1], seq=len(journal.items) + 1)
            candidate_journal = JournalPage(items=journal.items[:-1] + (gap,), total=len(journal.items), limit=100)
        elif case == "journal_owner":
            other = replace(journal.items[-1], request_id="b" * 32)
            candidate_journal = JournalPage(items=journal.items[:-1] + (other,), total=len(journal.items), limit=100)
        elif case == "journal_prefix":
            changed = replace(journal.items[0], occurred_at="2026-12-20T00:00:00Z")
            candidate_journal = JournalPage(items=(changed,) + journal.items[1:], total=len(journal.items), limit=100)
        if case in {
            "type",
            "status_in_progress",
            "page_type",
            "page_total_mismatch",
            "page_extra_request",
            "page_duplicate",
            "page_bad_id",
            "owner_outcome_none",
            "owner_generation",
            "owner_rollback",
            "journal_type",
            "journal_extra",
            "journal_missing_abort",
            "journal_seq_gap",
            "journal_owner",
            "journal_prefix",
        }:
            consumed: list[tuple[str, Any]] = []

            def supply_status(self: Any) -> Any:
                consumed.append(("status", self))
                return candidate_status

            def supply_page(self: Any, **kwargs: Any) -> Any:
                consumed.append(("page", kwargs))
                return candidate_page

            def supply_journal(self: Any, request_id: str, **kwargs: Any) -> Any:
                consumed.append(("journal", (request_id, kwargs)))
                return candidate_journal

            monkeypatch.setattr(SystemRecoveryControl, "maintenance_status", supply_status)
            monkeypatch.setattr(SystemRecoveryControl, "list_requests", supply_page)
            monkeypatch.setattr(SystemRecoveryControl, "list_journal", supply_journal)
            with pytest.raises(maintenance.MaintenanceStateError) as refused:
                maintenance._audit_observe_post_abort_control(
                    env.config, proof, env.owner, recorded_total, prefix_entries, _artifact, time.monotonic() + 60
                )
            assert [name for name, _ in consumed] == ["status", "page", "journal"]
            assert consumed[0][1].__class__ is SystemRecoveryControl
            assert consumed[1][1] == {"limit": 100}
            assert consumed[2][1] == (env.owner, {"limit": 100})
            if case == "type":
                assert candidate_status == 0
            elif case == "page_type":
                assert type(candidate_page) is SimpleNamespace
            assert candidate_page is not page or candidate_status is not status or candidate_journal is not journal
            _p3_assert_clean_cause(refused.value)
            assert str(refused.value) == "nonzero reopen control history is unprovable"
        elif case == "recorded_total_zero":
            with pytest.raises(maintenance.MaintenanceStateError) as refused:
                maintenance._audit_observe_post_abort_control(
                    env.config, proof, env.owner, 0, prefix_entries, _artifact, time.monotonic() + 60
                )
            _p3_assert_clean_cause(refused.value)
            assert str(refused.value) == "nonzero reopen control history is unprovable"
        elif case == "recorded_total_full":
            with pytest.raises(maintenance.MaintenanceStateError) as refused:
                maintenance._audit_observe_post_abort_control(
                    env.config,
                    proof,
                    env.owner,
                    len(journal.items),
                    journal.items,
                    _artifact,
                    time.monotonic() + 60,
                )
            _p3_assert_clean_cause(refused.value)
            assert str(refused.value) == "nonzero reopen control history is unprovable"
    finally:
        env_cm.__exit__(None, None, None)


@pytest.mark.integration
@pytest.mark.parametrize(
    "case",
    [
        "type",
        "state",
        "count_zero",
        "count_mismatch",
        "marker_false",
        "control_false",
        "c8_false",
        "active_db_false",
        "pending",
        "active_request",
        "snapshot",
    ],
)
def test_audit_observe_anchor_should_refuse_state_count_and_snapshot_drift(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    from dataclasses import replace

    from src.services import system_recovery_generation as generation_module
    from src.services.system_recovery_types import BLOCKED_ARTIFACTS

    env, env_cm, _artifact, proof = _p3_prepare_aborted_intent(tmp_path, monkeypatch)
    try:
        inspection = generation_module.inspect_anchor_binding(env.config)
        candidate: Any = inspection
        if case == "type":
            candidate = SimpleNamespace()
        elif case == "state":
            candidate = replace(inspection, state=BLOCKED_ARTIFACTS)
        elif case == "count_zero":
            candidate = replace(inspection, artifact_count=0)
        elif case == "count_mismatch":
            candidate = replace(inspection, artifact_count=inspection.artifact_count + 1)
        elif case == "marker_false":
            candidate = replace(inspection, marker_present=False)
        elif case == "control_false":
            candidate = replace(inspection, control_present=False)
        elif case == "c8_false":
            candidate = replace(inspection, c8_tables_present=False)
        elif case == "active_db_false":
            candidate = replace(inspection, active_db_present=False)
        elif case == "pending":
            candidate = replace(inspection, pending_fence="PENDING_PREPARE_UNFENCED")
        elif case == "active_request":
            candidate = replace(inspection, active_request_pending=True)
        elif case == "snapshot":
            candidate = replace(inspection, snapshot=replace(proof.snapshot, counter=proof.snapshot.counter + 1))
        consumed: list[Any] = []

        def supply_inspection(config: Any) -> Any:
            consumed.append(config)
            return candidate

        monkeypatch.setattr(generation_module, "inspect_anchor_binding", supply_inspection)
        with pytest.raises(maintenance.MaintenanceStateError) as refused:
            maintenance._audit_observe_anchor(
                env.config, inspection.artifact_count, proof.snapshot, time.monotonic() + 60
            )
        assert consumed == [env.config]
        _p3_assert_clean_cause(refused.value)
        assert str(refused.value) == "nonzero reopen anchor binding is unprovable"
        with pytest.raises(maintenance.MaintenanceStateError) as expired:
            maintenance._audit_observe_anchor(env.config, inspection.artifact_count, proof.snapshot, 1.0)
        _p3_assert_clean_cause(expired.value)
        assert str(expired.value) == "maintenance drain deadline expired"
    finally:
        env_cm.__exit__(None, None, None)


@pytest.mark.integration
@pytest.mark.parametrize(
    "case",
    [
        "type",
        "status",
        "unknown",
        "digest",
        "scopes_type",
        "scope_status",
        "scope_roles_dup",
        "scope_roles_unknown",
        "scope_marker_without_db",
        "scope_missing_role",
        "scope_complete_no_device",
        "entries_empty",
        "entry_type",
        "entry_role",
        "entry_kind",
        "entry_token",
        "entry_companion",
        "entry_alias",
        "entry_untrusted",
        "entry_db_directory",
        "entry_logos_regular",
        "entry_db_nlink",
        "entry_logos_nlink",
        "entry_device",
        "entry_dup_role",
        "count_mismatch",
    ],
)
def test_audit_observe_inventory_should_refuse_role_entry_and_shape_drift(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    from dataclasses import replace

    from src.services import system_recovery_artifact_inventory as inventory_module
    from src.services.system_recovery_types import RecoveryArtifactScope

    env, env_cm, _artifact, _proof = _p3_prepare_aborted_intent(tmp_path, monkeypatch)
    try:
        inventory = inventory_module.inventory_recovery_artifacts(env.config)
        expected_count = len(inventory.entries)
        entry = inventory.entries[0]
        scope = inventory.scopes[0]
        candidate: Any = inventory
        if case == "type":
            candidate = SimpleNamespace()
        elif case == "status":
            candidate = replace(inventory, status="incomplete")
        elif case == "unknown":
            candidate = replace(inventory, unknown_reserved_count=1)
        elif case == "digest":
            candidate = replace(inventory, digest="bad")
        elif case == "scopes_type":
            candidate = replace(inventory, scopes=list(inventory.scopes))
        elif case == "scope_status":
            candidate = replace(inventory, scopes=(replace(scope, status="unsafe"),) + inventory.scopes[1:])
        elif case == "scope_roles_dup":
            candidate = replace(
                inventory,
                scopes=(replace(scope, roles=("database", "database", "marker_temp")),) + inventory.scopes[1:],
            )
        elif case == "scope_roles_unknown":
            candidate = replace(inventory, scopes=(replace(scope, roles=("database", "other")),) + inventory.scopes[1:])
        elif case == "scope_marker_without_db":
            candidate = replace(
                inventory,
                scopes=(RecoveryArtifactScope(("marker_temp",), "absent", None, None),) + inventory.scopes[1:],
            )
        elif case == "scope_missing_role":
            reduced = tuple(
                replace(item, roles=("database",)) if "database" in item.roles else item for item in inventory.scopes
            )
            candidate = replace(inventory, scopes=reduced)
        elif case == "scope_complete_no_device":
            candidate = replace(inventory, scopes=(replace(scope, device=None),) + inventory.scopes[1:])
        elif case == "entries_empty":
            candidate = replace(inventory, entries=())
        elif case == "entry_type":
            candidate = replace(inventory, entries=(SimpleNamespace(),))
        elif case == "entry_role":
            candidate = replace(inventory, entries=(replace(entry, role="marker_temp"),))
        elif case == "entry_kind":
            candidate = replace(inventory, entries=(replace(entry, kind="stage"),))
        elif case == "entry_token":
            candidate = replace(inventory, entries=(replace(entry, token="bad"),))
        elif case == "entry_companion":
            candidate = replace(inventory, entries=(replace(entry, companion="-wal"),))
        elif case == "entry_alias":
            candidate = replace(inventory, entries=(replace(entry, newline_alias=True),))
        elif case == "entry_untrusted":
            candidate = replace(inventory, entries=(replace(entry, service_owned=False),))
        elif case == "entry_db_directory":
            candidate = replace(inventory, entries=(replace(entry, file_type="directory"),))
        elif case == "entry_logos_regular":
            candidate = replace(inventory, entries=(replace(entry, role="logos", file_type="regular"),))
        elif case == "entry_db_nlink":
            candidate = replace(inventory, entries=(replace(entry, nlink=2),))
        elif case == "entry_logos_nlink":
            candidate = replace(inventory, entries=(replace(entry, role="logos", file_type="directory", nlink=0),))
        elif case == "entry_device":
            candidate = replace(inventory, entries=(replace(entry, device=entry.device + 1),))
        elif case == "entry_dup_role":
            candidate = replace(inventory, entries=(entry, replace(entry, inode=entry.inode + 1)))
        elif case == "count_mismatch":
            expected_count = len(inventory.entries) + 1
        consumed: list[Any] = []

        def supply_inventory(config: Any) -> Any:
            consumed.append(config)
            return candidate

        monkeypatch.setattr(inventory_module, "inventory_recovery_artifacts", supply_inventory)
        with pytest.raises(maintenance.MaintenanceStateError) as refused:
            maintenance._audit_observe_inventory(env.config, expected_count, time.monotonic() + 60)
        assert consumed == [env.config]
        _p3_assert_clean_cause(refused.value)
        assert str(refused.value) == "nonzero reopen artifact inventory is unprovable"
    finally:
        env_cm.__exit__(None, None, None)


@pytest.mark.integration
def test_audit_observe_receipt_should_refuse_present_intent_and_allow_absent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.recovery_lifecycle_helpers import prepare_private_dir

    env, env_cm, artifact, proof = _p3_prepare_aborted_intent(tmp_path, monkeypatch)
    try:
        original_receipt = maintenance._audit_observe_abort_receipt
        calls: list[tuple[str, Any]] = []

        def spy_receipt(**kwargs: Any) -> Any:
            calls.append(("observe", tuple(sorted(kwargs))))
            try:
                return original_receipt(**kwargs)
            except Exception as exc:
                calls.append(("refuse", exc))
                raise

        monkeypatch.setattr(maintenance, "_audit_observe_abort_receipt", spy_receipt)
        observation = maintenance._audit_observe_receipt(proof, env.owner, artifact, time.monotonic() + 60)
        assert observation.receipt_sha256 is None
        assert len(calls) == 1
        assert calls[0] == ("observe", ("artifact", "deadline", "owner_id", "paths", "snapshot"))
        root = prepare_private_dir(Path(env.config.system_backup_root))
        recovery = prepare_private_dir(root / "recovery")
        receipts = prepare_private_dir(recovery / "receipts")
        leaf = receipts / (env.owner + "-aborted.json")
        leaf.write_bytes(b"{}")
        leaf.chmod(0o600)
        with pytest.raises(maintenance.MaintenanceStateError) as refused:
            maintenance._audit_observe_receipt(proof, env.owner, artifact, time.monotonic() + 60)
        assert [name for name, _ in calls] == ["observe", "observe", "refuse"]
        assert type(calls[-1][1]) is maintenance.MaintenanceStateError
        assert str(calls[-1][1]) == "abort receipt observation is unprovable"
        assert str(refused.value) == "abort receipt observation is unprovable"
        _p3_assert_clean_cause(refused.value)
        assert type(refused.value) is maintenance.MaintenanceStateError
        assert type(refused.value.__cause__) is maintenance.MaintenanceStateError
        assert str(refused.value.__cause__) == "abort receipt observation is unprovable"
    finally:
        env_cm.__exit__(None, None, None)


@pytest.mark.integration
def test_two_request_positive_should_reopen_with_unchanged_terminal_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _p3_drained(tmp_path, monkeypatch, pre_request="b" * 32) as env:
        _p3_intent(env)
        _transition(env.config, env.owner, "aborted_before_switch")
        proof = env.controller._drain_proof
        assert proof is not None
        assert proof.request_total == 2
        assert dict(proof.requests)["b" * 32] == "aborted_before_switch"
        epoch = env.controller.snapshot().epoch
        env.controller.reopen_pre_fence()
        assert env.controller.snapshot().epoch == epoch + 1
        assert env.controller.snapshot().admission_open is True
        assert env.controller._drain_proof is None


def _p3_tree_state(root: Path) -> Any:
    """Recursive no-follow payload state: root and every descendant, no atime."""
    import stat

    try:
        root_info = os.lstat(root)
    except FileNotFoundError:
        return ("missing", str(root))
    records: list[tuple[str, tuple[str, bytes, int, int, int]]] = []

    def record(relative: str, info: os.stat_result, content: bytes) -> None:
        if stat.S_ISREG(info.st_mode):
            kind = "regular"
        elif stat.S_ISLNK(info.st_mode):
            kind = "symlink"
        elif stat.S_ISDIR(info.st_mode):
            kind = "directory"
        else:
            kind = "other"
        records.append((relative, (kind, content, info.st_ino, info.st_nlink, stat.S_IMODE(info.st_mode))))

    record(".", root_info, b"")
    if stat.S_ISDIR(root_info.st_mode):
        stack: list[tuple[str, Path]] = [("", root)]
        while stack:
            relative_dir, directory = stack.pop()
            with os.scandir(directory) as iterator:
                children = sorted(iterator, key=lambda entry: entry.name)
            for child in children:
                child_relative = child.name if not relative_dir else relative_dir + "/" + child.name
                child_info = os.lstat(child.path)
                if stat.S_ISREG(child_info.st_mode):
                    flags = os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
                    descriptor = os.open(child.path, flags)
                    try:
                        chunks: list[bytes] = []
                        while True:
                            chunk = os.read(descriptor, 65536)
                            if not chunk:
                                break
                            chunks.append(chunk)
                        record(child_relative, child_info, b"".join(chunks))
                    finally:
                        os.close(descriptor)
                elif stat.S_ISLNK(child_info.st_mode):
                    record(child_relative, child_info, os.readlink(child.path).encode())
                elif stat.S_ISDIR(child_info.st_mode):
                    record(child_relative, child_info, b"")
                    stack.append((child_relative, Path(child.path)))
                else:
                    record(child_relative, child_info, b"")
    return (str(root), tuple(sorted(records, key=lambda item: item[0])))


def _p3_regular_depths(root: Path) -> set[int]:
    import stat

    depths: set[int] = set()
    try:
        root_info = os.lstat(root)
    except FileNotFoundError:
        return depths
    if stat.S_ISLNK(root_info.st_mode) or not stat.S_ISDIR(root_info.st_mode):
        return depths
    for directory, _dirs, files in os.walk(root, followlinks=False):
        for name in files:
            child = Path(directory) / name
            child_info = os.lstat(child)
            if stat.S_ISREG(child_info.st_mode):
                depths.add(len(child.relative_to(root).parts))
    return depths


def _p3_assert_clean_cause(error: BaseException) -> None:
    seen: set[int] = set()
    pending: list[BaseException] = [error]
    while pending:
        current = pending.pop()
        if id(current) in seen:
            continue
        seen.add(id(current))
        if type(current) in {TypeError, AttributeError}:
            raise AssertionError(f"unintended error in causal chain: {current!r}")
        if current.__cause__ is not None:
            pending.append(current.__cause__)
        if current.__context__ is not None and current.__context__ is not current.__cause__:
            pending.append(current.__context__)


def _p3_alt_text(current: str, prefix: str = "2026-12-20T") -> str:
    return prefix + ("00:00:01Z" if current == prefix + "00:00:00Z" else "00:00:00Z")


def _p3_alt_digest(current: str) -> str:
    replacement = "1" if current[-1] != "1" else "2"
    return current[:-1] + replacement


def test_p3_tree_state_should_expose_nested_inplace_and_symlink_target_blindspots(tmp_path: Path) -> None:
    from tests.recovery_lifecycle_helpers import snapshot_tree

    root = tmp_path / "tree"
    nested = root / "d"
    nested.mkdir(parents=True)
    leaf = nested / "f"
    leaf.write_bytes(b"original")
    inode_before = leaf.stat().st_ino
    old_before = snapshot_tree(root)
    recursive_before = _p3_tree_state(root)
    with open(leaf, "r+b") as handle:
        handle.write(b"CHANGED!")
    assert leaf.stat().st_ino == inode_before
    assert snapshot_tree(root) == old_before, "old shallow helper misses nested in-place content"
    assert _p3_tree_state(root) != recursive_before

    external = tmp_path / "external.bin"
    external.write_bytes(b"target-one")
    linked = tmp_path / "linked"
    linked.mkdir()
    link = linked / "external-link"
    os.symlink(external, link)
    link_before = _p3_tree_state(linked)
    external.write_bytes(b"target-two")
    assert _p3_tree_state(linked) == link_before, "symlink target content must not be followed"
    link.unlink()
    os.symlink(str(external) + "-renamed", link)
    assert _p3_tree_state(linked) != link_before


def test_p3_positive_wrappers_should_not_refuse(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from src.services import system_recovery_artifact_inventory as inventory_module
    from src.services import system_recovery_generation as generation_module
    from src.services.system_recovery_control import SystemRecoveryControl

    env, env_cm, _artifact, _proof = _p3_prepare_aborted_intent(tmp_path, monkeypatch)
    try:
        counts = {
            "inventory": 0,
            "metadata": 0,
            "control": 0,
            "anchor": 0,
            "observer_inventory": 0,
            "observer_metadata": 0,
            "observer_control": 0,
            "observer_anchor": 0,
        }
        original_inventory = inventory_module.inventory_recovery_artifacts
        original_metadata = SystemRecoveryControl.read_artifact_metadata
        original_list_requests = SystemRecoveryControl.list_requests
        original_anchor = generation_module.inspect_anchor_binding
        original_observe_inventory = maintenance._audit_observe_inventory
        original_observe_metadata = maintenance._audit_observe_artifact_metadata
        original_observe_control = maintenance._audit_observe_post_abort_control
        original_observe_anchor = maintenance._audit_observe_anchor

        def wrap_source(name: str, original: Any) -> Any:
            def inner(*args: Any, **kwargs: Any) -> Any:
                counts[name] += 1
                return original(*args, **kwargs)

            return inner

        def wrap_observer(name: str, original: Any) -> Any:
            def inner(*args: Any, **kwargs: Any) -> Any:
                result = original(*args, **kwargs)
                counts[name] += 1
                return result

            return inner

        monkeypatch.setattr(
            inventory_module, "inventory_recovery_artifacts", wrap_source("inventory", original_inventory)
        )
        monkeypatch.setattr(SystemRecoveryControl, "read_artifact_metadata", wrap_source("metadata", original_metadata))
        monkeypatch.setattr(SystemRecoveryControl, "list_requests", wrap_source("control", original_list_requests))
        monkeypatch.setattr(generation_module, "inspect_anchor_binding", wrap_source("anchor", original_anchor))
        monkeypatch.setattr(
            maintenance,
            "_audit_observe_inventory",
            wrap_observer("observer_inventory", original_observe_inventory),
            raising=False,
        )
        monkeypatch.setattr(
            maintenance,
            "_audit_observe_artifact_metadata",
            wrap_observer("observer_metadata", original_observe_metadata),
            raising=False,
        )
        monkeypatch.setattr(
            maintenance,
            "_audit_observe_post_abort_control",
            wrap_observer("observer_control", original_observe_control),
            raising=False,
        )
        monkeypatch.setattr(
            maintenance,
            "_audit_observe_anchor",
            wrap_observer("observer_anchor", original_observe_anchor),
            raising=False,
        )
        epoch = env.controller.snapshot().epoch
        env.controller.reopen_pre_fence()
        state = env.controller.snapshot()
        assert state.epoch == epoch + 1
        assert state.admission_open is True and state.engine_allowed is True
        assert env.controller._drain_proof is None
        assert counts == {
            "inventory": 2,
            "metadata": 2,
            "control": 2,
            "anchor": 2,
            "observer_inventory": 2,
            "observer_metadata": 2,
            "observer_control": 2,
            "observer_anchor": 2,
        }
    finally:
        env_cm.__exit__(None, None, None)


@pytest.mark.parametrize("kind", ["inventory", "metadata", "control", "s1_anchor"])
def test_p3_second_pass_observer_change_should_survive_individual_observer_then_refuse(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    from dataclasses import replace

    from src import database
    from src.services import system_recovery_artifact_inventory as inventory_module
    from src.services import system_recovery_generation as generation_module
    from src.services.system_recovery_control import SystemRecoveryControl
    from src.services.system_recovery_types import BLOCKED_ARTIFACTS, InstallationInspection, RecoveryArtifactInventory

    env, env_cm, _artifact, proof = _p3_prepare_aborted_intent(tmp_path, monkeypatch)
    events: list[tuple[str, Any]] = []
    source_calls: dict[str, list[Any]] = {"inventory": [], "metadata": [], "control": [], "anchor": []}
    source_key = "anchor" if kind == "s1_anchor" else kind
    observer_calls: dict[str, list[Any]] = {"inventory": [], "metadata": [], "control": [], "anchor": []}
    original_inventory = inventory_module.inventory_recovery_artifacts
    original_metadata = SystemRecoveryControl.read_artifact_metadata
    original_list_requests = SystemRecoveryControl.list_requests
    original_anchor = generation_module.inspect_anchor_binding
    original_observe_inventory = maintenance._audit_observe_inventory
    original_observe_metadata = maintenance._audit_observe_artifact_metadata
    original_observe_control = maintenance._audit_observe_post_abort_control
    original_observe_anchor = maintenance._audit_observe_anchor
    engine_calls: list[int] = []
    original_reopen_engine = database.reopen_engine_after_abort

    def counting_reopen() -> None:
        engine_calls.append(1)
        original_reopen_engine()

    monkeypatch.setattr(database, "reopen_engine_after_abort", counting_reopen)
    try:

        def wrapped_inventory(config: Any) -> Any:
            value = original_inventory(config)
            source_calls["inventory"].append(value)
            if kind == "inventory" and len(source_calls["inventory"]) == 2:
                changed_entry = replace(value.entries[0], inode=value.entries[0].inode + 1)
                value = replace(
                    value,
                    digest=_p3_alt_digest(value.digest),
                    entries=(changed_entry,) + value.entries[1:],
                )
                events.append(("source-mutated", kind))
            return value

        def wrapped_metadata(self: Any) -> Any:
            value = original_metadata(self)
            source_calls["metadata"].append(value)
            if kind == "metadata" and len(source_calls["metadata"]) == 2:
                artifact = value.protections.items[0]
                changed_artifact = replace(artifact, created_at=_p3_alt_text(artifact.created_at))
                value = replace(
                    value,
                    protections=replace(value.protections, items=(changed_artifact,)),
                )
                events.append(("source-mutated", kind))
            return value

        def wrapped_control(self: Any, **kwargs: Any) -> Any:
            value = original_list_requests(self, **kwargs)
            source_calls["control"].append(value)
            if kind == "control" and len(source_calls["control"]) == 2:
                item = value.items[0]
                changed_item = replace(item, updated_at=_p3_alt_text(item.updated_at))
                value = replace(value, items=(changed_item,) + value.items[1:])
                events.append(("source-mutated", kind))
            return value

        def wrapped_anchor(config: Any) -> Any:
            value = original_anchor(config)
            if kind == "s1_anchor" and len(source_calls["anchor"]) == 1:
                value = replace(value, state=BLOCKED_ARTIFACTS, marker_present=False)
                source_calls["anchor"].append(value)
                events.append(("source-mutated", kind))
                return value
            source_calls["anchor"].append(value)
            return value

        def wrapped_observe_inventory(config: Any, expected_count: int, deadline: float) -> Any:
            value = original_observe_inventory(config, expected_count, deadline)
            observer_calls["inventory"].append(value)
            if kind == "inventory" and len(observer_calls["inventory"]) == 2:
                events.append(("observer-returned-pass2", kind))
            return value

        def wrapped_observe_metadata(config: Any, owner_id: str, snapshot: Any, deadline: float) -> Any:
            value = original_observe_metadata(config, owner_id, snapshot, deadline)
            observer_calls["metadata"].append(value)
            if kind == "metadata" and len(observer_calls["metadata"]) == 2:
                events.append(("observer-returned-pass2", kind))
            return value

        def wrapped_observe_control(*args: Any, **kwargs: Any) -> Any:
            value = original_observe_control(*args, **kwargs)
            observer_calls["control"].append(value)
            if kind == "control" and len(observer_calls["control"]) == 2:
                events.append(("observer-returned-pass2", kind))
            return value

        def wrapped_observe_anchor(*args: Any, **kwargs: Any) -> Any:
            try:
                value = original_observe_anchor(*args, **kwargs)
            except Exception as exc:
                if isinstance(exc, maintenance.MaintenanceStateError):
                    events.append(("observer-refused-pass2", kind))
                raise
            observer_calls["anchor"].append(value)
            return value

        monkeypatch.setattr(inventory_module, "inventory_recovery_artifacts", wrapped_inventory)
        monkeypatch.setattr(SystemRecoveryControl, "read_artifact_metadata", wrapped_metadata)
        monkeypatch.setattr(SystemRecoveryControl, "list_requests", wrapped_control)
        monkeypatch.setattr(generation_module, "inspect_anchor_binding", wrapped_anchor)
        monkeypatch.setattr(maintenance, "_audit_observe_inventory", wrapped_observe_inventory, raising=False)
        monkeypatch.setattr(maintenance, "_audit_observe_artifact_metadata", wrapped_observe_metadata, raising=False)
        monkeypatch.setattr(maintenance, "_audit_observe_post_abort_control", wrapped_observe_control, raising=False)
        monkeypatch.setattr(maintenance, "_audit_observe_anchor", wrapped_observe_anchor, raising=False)
        epoch = env.controller.snapshot().epoch
        with pytest.raises(maintenance.MaintenanceStateError) as refused:
            env.controller.reopen_pre_fence()
        assert type(refused.value) is maintenance.MaintenanceStateError
        assert str(refused.value) == "nonzero reopen audit is unprovable"
        immediate = refused.value.__cause__
        assert type(immediate) is maintenance.MaintenanceStateError
        expected = {
            "inventory": "nonzero reopen artifact inventory changed",
            "metadata": "nonzero reopen artifact metadata changed",
            "control": "nonzero reopen control history changed",
            "s1_anchor": "nonzero reopen anchor binding is unprovable",
        }[kind]
        assert str(immediate) == expected
        _p3_assert_clean_cause(refused.value)
        assert len(source_calls[source_key]) == 2
        assert events[0] == ("source-mutated", kind)
        assert ("observer-returned-pass2", kind) in events or ("observer-refused-pass2", kind) in events
        if kind == "inventory":
            assert len(observer_calls["inventory"]) == 2
            assert events.index(("source-mutated", kind)) < events.index(("observer-returned-pass2", kind))
            first, second = observer_calls["inventory"]
            assert type(second) is RecoveryArtifactInventory
            assert second.digest != first.digest and second.entries[0].inode == first.entries[0].inode + 1
        elif kind == "metadata":
            assert len(observer_calls["metadata"]) == 2
            assert events.index(("source-mutated", kind)) < events.index(("observer-returned-pass2", kind))
            first, second = observer_calls["metadata"]
            assert second.protections.items[0].created_at != first.protections.items[0].created_at
            assert second.protections.items[0].request_id == first.protections.items[0].request_id
            assert second.snapshot == first.snapshot and second.registry_present is True
        elif kind == "control":
            assert len(observer_calls["control"]) == 2
            assert events.index(("source-mutated", kind)) < events.index(("observer-returned-pass2", kind))
            first, second = observer_calls["control"]
            assert second[1].items[0].updated_at != first[1].items[0].updated_at
            assert second[1].items[0].request_id == first[1].items[0].request_id
            assert second[1].items[0].phase == first[1].items[0].phase
        else:
            assert len(observer_calls["anchor"]) == 1
            assert events.index(("source-mutated", kind)) < events.index(("observer-refused-pass2", kind))
            assert type(source_calls["anchor"][1]) is InstallationInspection
            assert source_calls["anchor"][1].state == BLOCKED_ARTIFACTS
            assert observer_calls["anchor"][0].state == "audit_anchors_bound"
        assert engine_calls == []
        state = env.controller.snapshot()
        assert state.epoch == epoch
        assert state.admission_open is False and state.engine_allowed is False
        assert env.controller._drain_proof is proof
        assert env.controller._reopening is False
        assert database._engine is None
        with pytest.raises(maintenance.EngineFencedError):
            database.get_engine()
    finally:
        env_cm.__exit__(None, None, None)


@pytest.mark.parametrize(
    "mutation",
    [
        "none",
        "config_replaced",
        "pid_changed",
        "lock_unregistered",
        "ordinary_ticket",
        "ordinary_worker",
        "child",
        "worker",
        "raw_sqlite",
    ],
)
def test_p3_final_boundary_fault_after_anchor2_should_refuse_and_restore(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mutation: str
) -> None:
    from src import database
    from src.services import system_recovery_generation as generation_module

    env, env_cm, _artifact, proof = _p3_prepare_aborted_intent(tmp_path, monkeypatch)
    events: list[tuple[str, Any]] = []
    source_calls: list[Any] = []
    observer_results: list[Any] = []
    cleanup_actions: list[Any] = []
    fault_state: dict[str, Any] = {}
    original_anchor = generation_module.inspect_anchor_binding
    original_observe_anchor = maintenance._audit_observe_anchor
    original_reopen_engine = database.reopen_engine_after_abort
    engine_calls: list[int] = []
    lock_key = os.path.abspath(str(env.lock.path))

    def counting_anchor(config: Any) -> Any:
        value = original_anchor(config)
        source_calls.append(value)
        return value

    def counting_reopen_engine() -> None:
        engine_calls.append(1)
        original_reopen_engine()

    def apply_fault() -> None:
        if mutation == "config_replaced":
            saved = env.controller._config
            replacement = SimpleNamespace(db_path=env.config.db_path)
            env.controller._config = replacement
            fault_state["observed"] = env.controller._config is replacement and env.controller._config is not env.config
            cleanup_actions.append(lambda: setattr(env.controller, "_config", saved))
        elif mutation == "pid_changed":
            saved_pid = env.controller._owner_pid
            env.controller._owner_pid = os.getpid() + 1
            fault_state["observed"] = env.controller._owner_pid != os.getpid()
            cleanup_actions.append(lambda: setattr(env.controller, "_owner_pid", saved_pid))
        elif mutation == "lock_unregistered":
            with bootstrap._lock_state_lock:
                saved_entry = bootstrap._held_locks.pop(lock_key)
            assert saved_entry is env.lock
            fault_state["observed"] = lock_key not in bootstrap._held_locks
            cleanup_actions.append(lambda: _p3_restore_lock_registry(lock_key, saved_entry))
        elif mutation == "ordinary_ticket":
            with env.controller._cond:
                ticket = env.controller._new_ticket_locked(
                    kind="synthetic-ordinary", parent_id=None, coordinator_family=False
                )
            fault_state["observed"] = ticket.ticket_id in env.controller._tickets and not ticket.closed
            cleanup_actions.append(ticket.close)
        elif mutation == "ordinary_worker":
            completion = threading.Event()
            with env.controller._cond:
                ticket = env.controller._new_ticket_locked(
                    kind="synthetic-ordinary-worker", parent_id=None, coordinator_family=False
                )
            env.controller.attach_worker(ticket, maintenance.CompletionSignalledWorker(completion))
            fault_state["observed"] = any(entry.ticket_id == ticket.ticket_id for entry in env.controller._workers)
            cleanup_actions.append(lambda: (completion.set(), ticket.close()))
        elif mutation == "child":
            root = env.controller.acquire_coordinator("coordinator")
            child = env.controller.open_child(root, "coordinator-child")
            fault_state["observed"] = child.ticket_id in env.controller._tickets and not child.closed
            cleanup_actions.append(child.close)
            cleanup_actions.append(root.close)
        elif mutation == "worker":
            root = env.controller.acquire_coordinator("coordinator")
            completion = threading.Event()
            env.controller.attach_worker(root, maintenance.CompletionSignalledWorker(completion))
            fault_state["observed"] = any(entry.ticket_id == root.ticket_id for entry in env.controller._workers)
            cleanup_actions.append(lambda: (completion.set(), root.close()))
        elif mutation == "raw_sqlite":
            connection = sqlite3.connect(str(env.config.db_path))
            connection.execute("SELECT 1").fetchone()
            fault_state["raw_handle_count"] = database._count_open_database_family_handles(env.config.db_path)
            fault_state["observed"] = fault_state["raw_handle_count"] > 0
            cleanup_actions.append(connection.close)
        else:
            fault_state["observed"] = True

    def hooked_anchor(config: Any, legacy_count: int, snapshot: Any, deadline: float) -> Any:
        value = original_observe_anchor(config, legacy_count, snapshot, deadline)
        observer_results.append(value)
        events.append(("anchor-returned", len(observer_results)))
        if len(observer_results) == 2:
            events.append(("anchor2-returned", None))
            if mutation != "none":
                apply_fault()
                events.append(("fault-injected", mutation))
        return value

    try:
        monkeypatch.setattr(generation_module, "inspect_anchor_binding", counting_anchor)
        monkeypatch.setattr(maintenance, "_audit_observe_anchor", hooked_anchor, raising=False)
        monkeypatch.setattr(database, "reopen_engine_after_abort", counting_reopen_engine)
        epoch = env.controller.snapshot().epoch
        if mutation == "none":
            env.controller.reopen_pre_fence()
            state = env.controller.snapshot()
            assert state.epoch == epoch + 1
            assert state.admission_open is True and state.engine_allowed is True and state.public_code is None
            assert env.controller._drain_proof is None
            assert engine_calls == [1]
            assert database._engine is None
            assert len(source_calls) == 2 and len(observer_results) == 2
            assert events == [("anchor-returned", 1), ("anchor-returned", 2), ("anchor2-returned", None)]
        else:
            try:
                with pytest.raises(maintenance.MaintenanceStateError) as refused:
                    env.controller.reopen_pre_fence()
                assert type(refused.value) is maintenance.MaintenanceStateError
                assert str(refused.value) == "nonzero reopen audit is unprovable"
                immediate = refused.value.__cause__
                assert type(immediate) is maintenance.MaintenanceStateError
                expected_cause = {
                    "config_replaced": "nonzero reopen controller state is invalid",
                    "pid_changed": "nonzero reopen controller state is invalid",
                    "lock_unregistered": "candidate lifecycle lock is not registered",
                    "ordinary_ticket": "ordinary work remains active for candidate proof",
                    "ordinary_worker": "ordinary work remains active for candidate proof",
                    "child": "non-coordinator work remains active for candidate proof",
                    "worker": "non-coordinator work remains active for candidate proof",
                    "raw_sqlite": "nonzero reopen engine state is invalid",
                }[mutation]
                assert str(immediate) == expected_cause
                _p3_assert_clean_cause(refused.value)
                assert len(source_calls) == 2 and len(observer_results) == 2
                assert events == [
                    ("anchor-returned", 1),
                    ("anchor-returned", 2),
                    ("anchor2-returned", None),
                    ("fault-injected", mutation),
                ]
                assert fault_state["observed"] is True
                if mutation == "raw_sqlite":
                    assert fault_state["raw_handle_count"] > 0
                assert engine_calls == []
                state = env.controller.snapshot()
                assert state.epoch == epoch
                assert state.admission_open is False and state.engine_allowed is False
                assert env.controller._drain_proof is proof
                assert env.controller._reopening is False
                assert database._engine is None
                with pytest.raises(maintenance.EngineFencedError):
                    database.get_engine()
            finally:
                for action in reversed(cleanup_actions):
                    action()
                if mutation == "raw_sqlite":
                    assert database._count_open_database_family_handles(env.config.db_path) == 0
                if mutation == "config_replaced":
                    assert env.controller._config is env.config
                if mutation == "pid_changed":
                    assert env.controller._owner_pid == os.getpid()
                if mutation == "lock_unregistered":
                    with bootstrap._lock_state_lock:
                        assert bootstrap._held_locks.get(lock_key) is env.lock
                if mutation in {"ordinary_ticket", "ordinary_worker", "child", "worker"}:
                    assert env.controller._tickets == {}
                    with env.controller._cond:
                        env.controller._prune_workers_locked()
                        assert env.controller._workers == []
    finally:
        env_cm.__exit__(None, None, None)


def _p3_restore_lock_registry(lock_key: str, handle: Any) -> None:
    with bootstrap._lock_state_lock:
        bootstrap._held_locks[lock_key] = handle
