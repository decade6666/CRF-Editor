"""C8 B-final slice 2: startup recovery finishes an abort or rollback after a crash."""

from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

import src.services.system_recovery_control as recovery_control
import src.services.system_recovery_service as recovery_service
from src.services import system_recovery_bootstrap as bootstrap
from src.services import system_recovery_generation as generation
from src.services import system_recovery_startup as startup
from src.services import system_recovery_types as recovery_types
from src.services.system_recovery_control import SystemRecoveryControl
from src.services.system_recovery_service import RecoveryReadinessContext
from tests.recovery_lifecycle_helpers import make_lifecycle_config, run_application
from tests.recovery_storage_helpers import read_sqlite
from tests.test_system_recovery_lifecycle_auth_bridge import _install_main_stubs
from tests.test_system_recovery_retention import _child, _sqlite_wal
from tests.test_system_recovery_switch import _close_case, _prepare_service_case


def _project_state(config: Any) -> tuple[list[int], dict[int, tuple[str, int]]]:
    path = Path(config.db_path)
    projects = [row[0] for row in read_sqlite(path, "SELECT id FROM project ORDER BY id")]
    states = {
        row[0]: (row[1], row[2])
        for row in read_sqlite(
            path, "SELECT project_id, incarnation, revision FROM project_design_state ORDER BY project_id"
        )
    }
    return projects, states


def _seed_real_admin_hash(config: Any) -> None:
    from src.services.auth_service import hash_password

    connection = sqlite3.connect(config.db_path)
    try:
        connection.execute('UPDATE "user" SET hashed_password = ? WHERE id = 1', (hash_password("synthetic-pass-1"),))
        connection.commit()
    finally:
        connection.close()


def _rollback_states(config: Any, control: Any, request_id: str) -> tuple[list[int], dict[int, tuple[str, int]]]:
    from src.services.design_revision_service import parse_activation_plan

    record = next(item for item in control.list_activation_plans(request_id) if item.plan_kind == "rollback")
    plan_path = Path(config.system_backup_root) / "recovery" / "plans" / f"{record.plan_id}.json"
    plan = parse_activation_plan(plan_path.read_bytes())
    from src.services.system_recovery_storage import build_layout

    protection_id = control.get_protection_artifact(request_id).protection_id
    protection_db = build_layout(config).db.artifact_path("protection", protection_id)
    projects = [row[0] for row in read_sqlite(protection_db, "SELECT id FROM project ORDER BY id")]
    plan_map = {item.project_id: (item.incarnation, item.revision) for item in plan.states}
    return projects, {project_id: plan_map[project_id] for project_id in projects}


def _ready_case(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, wal: bool = False) -> SimpleNamespace:
    config, current, source, snapshot, session, control, service, request_id, actor, proof = _prepare_service_case(
        tmp_path, monkeypatch
    )
    _seed_real_admin_hash(config)
    if wal:
        _sqlite_wal(config)
    service.create_pre_protection(request_id)
    service.stage_target(request_id)
    service.prepare_activation_plans(request_id)
    return SimpleNamespace(
        config=config,
        current=current,
        source=source,
        snapshot=snapshot,
        session=session,
        control=control,
        service=service,
        request_id=request_id,
        actor=actor,
        proof=proof,
        before=_project_state(config),
        rolled_back=_rollback_states(config, control, request_id),
    )


def _close_parent(case: SimpleNamespace) -> None:
    _close_case(case.session, case.control)


def _boot_recovered(config: Any, monkeypatch: pytest.MonkeyPatch, identity: str) -> Any:
    monkeypatch.setattr(recovery_control, "current_process_instance_id", lambda: identity)
    with bootstrap.recovery_startup_scope():
        return run_application(config)


def _assert_audit_then_normal(
    case: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, identity: str, expected: tuple[Any, Any]
) -> None:
    recovered = _boot_recovered(case.config, monkeypatch, identity)
    try:
        assert recovered.mode == "recovery_audit", (recovered.mode, recovered.reason_code)
        assert recovered.audit_only is True
        assert recovered.starts_business is True
        assert _project_state(case.config) == expected
    finally:
        recovered.shutdown()
    normal = run_application(case.config)
    try:
        assert normal.mode == "normal", (normal.mode, normal.reason_code)
    finally:
        normal.shutdown()


@pytest.mark.integration
@pytest.mark.parametrize("wal", [False, True], ids=["delete", "wal"])
def test_kill_after_parking_live_database_should_rollback_and_serve_in_audit_mode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, wal: bool
) -> None:
    case = _ready_case(tmp_path, monkeypatch, wal=wal)
    try:

        def child_kill() -> None:
            real_rename = case.service._journal_rename

            def rename_then_die(*args: Any, **kwargs: Any) -> None:
                real_rename(*args, **kwargs)
                if kwargs.get("label") == "db-main-park":
                    os._exit(9)

            case.service._journal_rename = rename_then_die  # type: ignore[method-assign]
            case.service.apply_recovery(case.request_id, previous_admin=case.actor, target_admin_proof=case.proof)

        assert _child(child_kill) == 9
        assert not Path(case.config.db_path).is_file()
        inspection = generation.inspect_installation(case.config)
        assert inspection.state == recovery_types.BLOCKED_ACTIVE_MISSING
    finally:
        _close_parent(case)
    _assert_audit_then_normal(case, monkeypatch, "b" * 32, case.rolled_back)


def _kill_after_fence(case: SimpleNamespace) -> None:
    def child_kill() -> None:
        real_fence = case.session.provider.fence

        def fence_then_die(**kwargs: Any) -> Any:
            real_fence(**kwargs)
            os._exit(9)

        case.session.provider.fence = fence_then_die
        case.service.apply_recovery(case.request_id, previous_admin=case.actor, target_admin_proof=case.proof)

    try:
        assert _child(child_kill) == 9
    finally:
        _close_parent(case)


def _request_state(case: SimpleNamespace) -> tuple[Any, Any, Any, Any]:
    control = SystemRecoveryControl(case.config)
    try:
        return (
            control.get_request(case.request_id),
            control.list_journal(case.request_id),
            control.list_attempts(case.request_id),
            generation.inspect_installation(case.config),
        )
    finally:
        control.close()


@pytest.mark.integration
@pytest.mark.parametrize("fenced", [False, True], ids=["before-fence", "after-fence"])
def test_missing_live_database_without_a_parked_copy_should_refuse_without_changes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, fenced: bool
) -> None:
    case = _ready_case(tmp_path, monkeypatch)
    if fenced:
        _kill_after_fence(case)
    else:
        _close_parent(case)
    live = Path(case.config.db_path)
    moved = live.with_name("plain-moved-away")
    live.rename(moved)
    before = _request_state(case)
    blocked = _boot_recovered(case.config, monkeypatch, "b" * 32)
    try:
        assert (blocked.mode, blocked.reason_code) == ("blocked", "callback_failed")
    finally:
        blocked.shutdown()
    assert ("active_missing_not_parked" if fenced else "active_missing_before_fence") in caplog.text
    assert _request_state(case) == before
    assert not live.exists()
    if fenced:
        # No attempt was spent, so putting the file back still lets the rollback finish.
        moved.rename(live)
        _assert_audit_then_normal(case, monkeypatch, "c" * 32, case.rolled_back)


@pytest.mark.integration
@pytest.mark.parametrize("wal", [False, True], ids=["delete", "wal"])
def test_kill_before_fence_should_abort_and_serve_in_audit_mode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, wal: bool
) -> None:
    case = _ready_case(tmp_path, monkeypatch, wal=wal)
    try:

        def child_kill() -> None:
            case.session.provider.fence = lambda **kwargs: os._exit(9)
            case.service.apply_recovery(case.request_id, previous_admin=case.actor, target_admin_proof=case.proof)

        assert _child(child_kill) == 9
        assert _project_state(case.config) == case.before
    finally:
        _close_parent(case)
    _assert_audit_then_normal(case, monkeypatch, "b" * 32, case.before)


@pytest.mark.integration
@pytest.mark.parametrize("wal", [False, True], ids=["delete", "wal"])
def test_kill_after_full_switch_should_rollback_and_serve_in_audit_mode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, wal: bool
) -> None:
    case = _ready_case(tmp_path, monkeypatch, wal=wal)
    try:

        def child_kill() -> None:
            real_switch = case.service._switch_resources

            def switch_then_die(*args: Any, **kwargs: Any) -> None:
                real_switch(*args, **kwargs)
                os._exit(9)

            case.service._switch_resources = switch_then_die  # type: ignore[method-assign]
            case.service.apply_recovery(case.request_id, previous_admin=case.actor, target_admin_proof=case.proof)

        assert _child(child_kill) == 9
        # The full switch left the target data live before the process died.
        projects, _states = _project_state(case.config)
        assert projects == [1, 2]
    finally:
        _close_parent(case)
    _assert_audit_then_normal(case, monkeypatch, "b" * 32, case.rolled_back)


@pytest.mark.integration
def test_changed_password_hash_during_rollback_should_keep_installation_blocked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    case = _ready_case(tmp_path, monkeypatch)
    try:

        def child_kill() -> None:
            real_fence = case.session.provider.fence

            def fence_then_die(**kwargs: Any) -> Any:
                real_fence(**kwargs)
                os._exit(9)

            case.session.provider.fence = fence_then_die
            case.service.apply_recovery(case.request_id, previous_admin=case.actor, target_admin_proof=case.proof)

        assert _child(child_kill) == 9
    finally:
        _close_parent(case)

    real_plan = recovery_service.apply_fixed_activation_plan

    def change_hash_during_rollback(*args: Any, **kwargs: Any) -> Any:
        from src.services.auth_service import hash_password

        result = real_plan(*args, **kwargs)
        connection = sqlite3.connect(case.config.db_path)
        try:
            connection.execute(
                'UPDATE "user" SET hashed_password = ? WHERE id = 1',
                (hash_password("changed-pass-2"),),
            )
            connection.commit()
        finally:
            connection.close()
        return result

    monkeypatch.setattr(recovery_service, "apply_fixed_activation_plan", change_hash_during_rollback)
    blocked = _boot_recovered(case.config, monkeypatch, "b" * 32)
    try:
        assert blocked.mode == "blocked", (blocked.mode, blocked.reason_code)
        assert blocked.starts_business is False
        assert "account_mismatch" in caplog.text
        control = SystemRecoveryControl(case.config)
        try:
            assert control.get_request(case.request_id).phase == "rolling_back"
        finally:
            control.close()
    finally:
        blocked.shutdown()
    monkeypatch.setattr(recovery_service, "apply_fixed_activation_plan", real_plan)
    second = _boot_recovered(case.config, monkeypatch, "c" * 32)
    try:
        assert second.mode == "blocked", second.mode
    finally:
        second.shutdown()


@pytest.mark.unit
def test_readiness_adapter_should_refuse_target_direction(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    case = _ready_case(tmp_path, monkeypatch)
    try:
        context = RecoveryReadinessContext(
            direction="target",
            database_path=Path(case.config.db_path),
            request_id=case.request_id,
            binding_digest="a" * 64,
            state_digest="b" * 64,
            plan_sha256="c" * 64,
            generation=case.snapshot.generation,
            source_identity="d" * 64,
            proof_metadata=None,
            previous_admin=case.actor,
        )
        with pytest.raises(startup.StartupRecoveryRefused) as exc_info:
            startup.rollback_readiness(case.config, context)
        assert exc_info.value.reason_code == "direction_refused"
    finally:
        _close_parent(case)


@pytest.mark.integration
def test_two_failed_attempts_should_stay_blocked_on_next_start(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    case = _ready_case(tmp_path, monkeypatch)
    try:

        def child_kill() -> None:
            real_fence = case.session.provider.fence

            def fence_then_die(**kwargs: Any) -> Any:
                real_fence(**kwargs)
                os._exit(9)

            case.session.provider.fence = fence_then_die
            case.service.apply_recovery(case.request_id, previous_admin=case.actor, target_admin_proof=case.proof)

        assert _child(child_kill) == 9
    finally:
        _close_parent(case)

    def fail_transform(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError("injected rollback transform failure")

    monkeypatch.setattr(recovery_service, "apply_fixed_activation_plan", fail_transform)
    for identity in ("b" * 32, "c" * 32):
        failed = _boot_recovered(case.config, monkeypatch, identity)
        try:
            assert failed.mode == "blocked", failed.mode
        finally:
            failed.shutdown()
    control = SystemRecoveryControl(case.config)
    try:
        assert control.get_request(case.request_id).phase == "blocked"
        attempts = control.list_attempts(case.request_id)
        assert len(attempts) == 2 and all(item.status == "failed" for item in attempts)
    finally:
        control.close()
    third = _boot_recovered(case.config, monkeypatch, "d" * 32)
    try:
        assert third.mode == "blocked", third.mode
    finally:
        third.shutdown()
    control = SystemRecoveryControl(case.config)
    try:
        assert control.get_request(case.request_id).phase == "blocked"
    finally:
        control.close()


@pytest.mark.integration
def test_callbacks_should_not_be_used_outside_the_startup_scope(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    case = _ready_case(tmp_path, monkeypatch)
    _close_parent(case)
    blocked = run_application(case.config)
    try:
        assert blocked.mode == "blocked", blocked.mode
        assert blocked.reason_code == "callbacks_missing"
        control = SystemRecoveryControl(case.config)
        try:
            assert control.get_request(case.request_id).phase == "staged_verified"
        finally:
            control.close()
    finally:
        blocked.shutdown()


@pytest.mark.integration
def test_application_start_should_finish_the_rollback_without_ordinary_startup_work(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import main

    case = _ready_case(tmp_path, monkeypatch)
    _kill_after_fence(case)
    monkeypatch.setattr(recovery_control, "current_process_instance_id", lambda: "b" * 32)
    events: list[str] = []
    _install_main_stubs(monkeypatch, case.config, events)
    with TestClient(main.app, raise_server_exceptions=False):
        session = main.app.state.recovery_session
        assert session.mode == "recovery_audit", session.reason_code
        assert _project_state(case.config) == case.rolled_back
    assert events == []
    with TestClient(main.app, raise_server_exceptions=False):
        assert main.app.state.recovery_session.mode == "normal"
    assert events[:3] == ["init_db", "status", "start_jobs"]


@pytest.mark.integration
def test_blocked_application_start_should_log_only_the_reason_code(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    import main

    case = _ready_case(tmp_path, monkeypatch)
    _close_parent(case)
    Path(case.config.db_path).unlink()
    _install_main_stubs(monkeypatch, case.config, [])
    with TestClient(main.app, raise_server_exceptions=False):
        assert main.app.state.recovery_session.mode == "blocked"
    assert "callback_failed" in caplog.text
    assert "active_missing_before_fence" in caplog.text
    for private in (str(tmp_path), case.actor.username, case.request_id):
        assert private not in "\n".join(record.getMessage() for record in caplog.records)


@pytest.mark.integration
@pytest.mark.parametrize("problem", ["phase", "account"])
def test_auth_part_should_refuse_an_unproven_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, problem: str
) -> None:
    case = _ready_case(tmp_path, monkeypatch)
    state = startup._ResumeState(request_id=case.request_id)
    context = bootstrap.StartupRecoveryContext(case.config, generation.inspect_installation(case.config), "normal")
    try:
        if problem == "account":
            case.service.abort_before_switch(case.request_id)
            assert startup._StartupAuth(state).verify_readiness(context).direction == "pre_fence_abort"
            connection = sqlite3.connect(case.config.db_path)
            connection.execute('UPDATE "user" SET is_admin = 0 WHERE id = 1')
            connection.commit()
            connection.close()
        with pytest.raises(startup.StartupRecoveryRefused) as caught:
            startup._StartupAuth(state).verify_readiness(context)
        assert caught.value.reason_code == {"phase": "request_phase_refused", "account": "readiness_failed"}[problem]
    finally:
        _close_parent(case)


@pytest.mark.integration
def test_ordinary_start_should_not_need_the_restore_code(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = make_lifecycle_config(tmp_path / "install")
    for name in ("startup", "service", "retention"):
        monkeypatch.setitem(sys.modules, f"src.services.system_recovery_{name}", None)
    session = _boot_recovered(config, monkeypatch, "b" * 32)
    try:
        assert session.mode == "normal", session.reason_code
    finally:
        session.shutdown()


@pytest.mark.integration
def test_missing_restore_code_should_keep_an_interrupted_recovery_blocked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    case = _ready_case(tmp_path, monkeypatch)
    _close_parent(case)
    monkeypatch.setitem(sys.modules, "src.services.system_recovery_startup", None)
    blocked = _boot_recovered(case.config, monkeypatch, "b" * 32)
    try:
        assert (blocked.mode, blocked.reason_code) == ("blocked", "callbacks_unavailable")
    finally:
        blocked.shutdown()


@pytest.mark.unit
def test_bootstrap_should_import_on_a_platform_without_fcntl() -> None:
    script = (
        "import sys; sys.modules['fcntl'] = None\n"
        "from src.services import system_recovery_bootstrap as b\n"
        "assert b.fcntl is None"
    )
    completed = subprocess.run(
        [sys.executable, "-c", script],
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr


@pytest.mark.integration
def test_fresh_start_on_windows_should_run_ordinary_startup_without_recovery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import main

    config = make_lifecycle_config(tmp_path / "fresh")
    events: list[str] = []
    _install_main_stubs(monkeypatch, config, events)
    monkeypatch.setattr(bootstrap.sys, "platform", "win32")
    monkeypatch.setattr(bootstrap, "fcntl", None)
    with TestClient(main.app, raise_server_exceptions=False):
        session = main.app.state.recovery_session
        assert (session.mode, session.reason_code) == ("normal_unavailable", "unsupported_platform")
    assert events[:3] == ["init_db", "status", "start_jobs"]


@pytest.mark.integration
@pytest.mark.parametrize("problem", ["auth_version", "missing_admin", "target_proof", "other_protection"])
def test_readiness_adapter_should_refuse_an_unproven_administrator(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, problem: str
) -> None:
    case = _ready_case(tmp_path, monkeypatch)
    try:
        artifact = case.control.get_protection_artifact(case.request_id)
        context = RecoveryReadinessContext(
            direction="rollback",
            database_path=Path(case.config.db_path),
            request_id=case.request_id,
            binding_digest="a" * 64,
            state_digest="b" * 64,
            plan_sha256="c" * 64,
            generation=case.snapshot.generation,
            source_identity=artifact.manifest_sha256,
            proof_metadata=None,
            previous_admin=case.actor,
        )
        assert startup.rollback_readiness(case.config, context).principal_user_id == case.actor.user_id
        change, reason = {
            "auth_version": (
                {"previous_admin": replace(case.actor, auth_version=case.actor.auth_version + 1)},
                "account_mismatch",
            ),
            "missing_admin": ({"previous_admin": None}, "previous_admin_missing"),
            "target_proof": ({"proof_metadata": case.proof}, "previous_admin_missing"),
            "other_protection": ({"source_identity": "d" * 64}, "protection_mismatch"),
        }[problem]
        with pytest.raises(startup.StartupRecoveryRefused) as caught:
            startup.rollback_readiness(case.config, replace(context, **change))
        assert caught.value.reason_code == reason
    finally:
        _close_parent(case)


@pytest.mark.integration
def test_explicit_callbacks_should_win_inside_the_startup_scope(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    case = _ready_case(tmp_path, monkeypatch)
    _close_parent(case)
    with bootstrap.recovery_startup_scope():
        blocked = run_application(case.config, callbacks=bootstrap.RecoveryStartupCallbacks())
    try:
        assert (blocked.mode, blocked.reason_code) == ("blocked", "callbacks_missing")
    finally:
        blocked.shutdown()
    assert bootstrap._startup_scope.get() is False


@pytest.mark.integration
def test_prepared_but_uncommitted_fence_should_abort_and_serve_in_audit_mode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    case = _ready_case(tmp_path, monkeypatch)

    def child_kill() -> None:
        generation._write_marker = lambda *_args, **_kwargs: os._exit(9)
        case.service.apply_recovery(case.request_id, previous_admin=case.actor, target_admin_proof=case.proof)

    try:
        assert _child(child_kill) == 9
        assert generation.inspect_installation(case.config).pending_fence == "prepare_unfenced"
    finally:
        _close_parent(case)
    _assert_audit_then_normal(case, monkeypatch, "b" * 32, case.before)


@pytest.mark.integration
@pytest.mark.parametrize("problem", ["request_unknown", "active_missing"])
def test_auth_part_should_name_what_is_missing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, problem: str) -> None:
    case = _ready_case(tmp_path, monkeypatch)
    context = bootstrap.StartupRecoveryContext(case.config, generation.inspect_installation(case.config), "normal")
    state = startup._ResumeState(request_id=None if problem == "request_unknown" else case.request_id)
    try:
        case.service.abort_before_switch(case.request_id)
        if problem == "active_missing":
            live = Path(case.config.db_path)
            live.rename(live.with_name("plain-moved-away"))
        with pytest.raises(startup.StartupRecoveryRefused) as caught:
            startup._StartupAuth(state).verify_readiness(context)
        assert caught.value.reason_code == problem
    finally:
        _close_parent(case)


@pytest.mark.unit
def test_readiness_adapter_should_refuse_an_administrator_of_another_type(tmp_path: Path) -> None:
    config = make_lifecycle_config(tmp_path / "install")
    context = RecoveryReadinessContext(
        direction="rollback",
        database_path=Path(config.db_path),
        request_id="1" * 32,
        binding_digest="a" * 64,
        state_digest="b" * 64,
        plan_sha256="c" * 64,
        generation="d" * 64,
        source_identity="e" * 64,
        proof_metadata=None,
        previous_admin=SimpleNamespace(user_id=1, username="admin", auth_version=7),
    )
    with pytest.raises(startup.StartupRecoveryRefused) as caught:
        startup.rollback_readiness(config, context)
    assert caught.value.reason_code == "previous_admin_missing"


@pytest.mark.integration
def test_missing_live_database_without_an_unfinished_request_should_not_start_a_resume(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    case = _ready_case(tmp_path, monkeypatch)
    try:
        case.service.abort_before_switch(case.request_id)
    finally:
        _close_parent(case)
    live = Path(case.config.db_path)
    live.rename(live.with_name("plain-moved-away"))
    calls: list[str] = []
    monkeypatch.setattr(startup, "startup_callbacks", lambda: calls.append("loaded"))
    blocked = _boot_recovered(case.config, monkeypatch, "b" * 32)
    try:
        assert blocked.mode == "blocked", blocked.mode
    finally:
        blocked.shutdown()
    assert calls == []
