"""C8 B-final slice 1a: recognised leftovers at startup, resume and provider load."""

from __future__ import annotations

import importlib
import os
import shutil
import sqlite3
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from src.config import AppConfig
from src.services import system_recovery_control as recovery_control
from src.services import system_recovery_generation as generation
from src.services import system_recovery_service as recovery_service
from src.services.system_recovery_artifact_inventory import (
    inventory_recovery_artifacts as real_inventory_recovery_artifacts,
)
from src.services.system_recovery_bootstrap import RecoveryStartupCallbacks
from src.services.system_recovery_control import SystemRecoveryControl
from src.services.system_recovery_errors import SystemRecoveryError
from src.services.system_recovery_service import (
    _step_id,
    resume_incomplete_recovery,
)
from src.services.system_recovery_types import MAX_PROJECTION_PAGE
from tests.recovery_control_helpers import direct_control_connect
from tests.recovery_lifecycle_helpers import (
    StagedCallbacks,
    enable_synthetic_production,
    initialize_installation,
    make_lifecycle_config,
    run_application,
    seed_full_set_review_metadata,
    write_business_db_placeholder,
)
from tests.test_system_recovery_switch import (
    _close_case,
    _prepare_service_case,
    _startup_context,
)


def _retention_module() -> Any:
    try:
        return importlib.import_module("src.services.system_recovery_retention")
    except ModuleNotFoundError as exc:
        pytest.fail(f"system_recovery_retention is missing: {exc}")


def _inspect_startup(config: AppConfig) -> Any:
    function = getattr(generation, "inspect_startup", None)
    assert function is not None, "generation.inspect_startup is missing"
    return function(config)


def _child(function: Callable[[], None]) -> int:
    pid = os.fork()
    if pid == 0:
        code = 4
        try:
            function()
            code = 3
        finally:
            os._exit(code)
    return os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])


def _sqlite_wal(config: AppConfig) -> None:
    connection = sqlite3.connect(config.db_path)
    try:
        assert connection.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
        connection.execute("UPDATE project SET version = '1.0' WHERE id = 1")
        connection.commit()
    finally:
        connection.close()


def _artifact_path(config: AppConfig, role: str, kind: str, token: str, companion: str | None = None) -> Path:
    db_path = Path(config.db_path)
    if role == "database":
        return db_path.with_name(db_path.name + f".crf-recovery-{kind}-{token}{companion or ''}")
    upload = Path(config.upload_path)
    if role == "logos":
        return upload / f"logos.crf-recovery-{kind}-{token}{companion or ''}"
    if role == "organization_logos":
        return upload / f"organization-logos.crf-recovery-{kind}-{token}{companion or ''}"
    assert role == "history_objects"
    return Path(config.design_history_path) / f"objects.crf-recovery-{kind}-{token}{companion or ''}"


def _write_regular(path: Path, data: bytes = b"artifact", mode: int = 0o600) -> None:
    path.write_bytes(data)
    path.chmod(mode)


def _protection_dir(config: AppConfig, role: str, protection_id: str) -> Path:
    return _artifact_path(config, role, "protection", protection_id)


def _marker_temp_path(config: AppConfig, token: str = "b" * 32) -> Path:
    return Path(config.db_path).parent / (".crf-recovery-installation.json.tmp-" + token)


def _marker_identity(config: AppConfig) -> tuple[str, str, int]:
    marker = generation.read_marker(config)
    assert marker is not None
    return marker.installation_id, marker.control_id, marker.fence_counter


def _marker_payload(installation_id: str, control_id: str, counter: int) -> bytes:
    from src.services.system_recovery_types import canonical_bytes

    return canonical_bytes(
        {
            "version": 1,
            "installation_id": installation_id,
            "control_id": control_id,
            "fence_counter": counter,
        }
    )


def _finish_case(tmp_path: Path, monkeypatch: Any, *, outcome: str, wal: bool) -> SimpleNamespace:
    config, _current, _source, _snapshot, session, control, service, request_id, actor, proof = _prepare_service_case(
        tmp_path, monkeypatch
    )
    try:
        if wal:
            _sqlite_wal(config)
        if outcome == "abort_early":

            def run_child() -> None:
                type(control).complete_protection = lambda *args, **kwargs: os._exit(9)
                service.create_pre_protection(request_id)

            assert _child(run_child) == 9
            resume_incomplete_recovery(
                _startup_context(config),
                callbacks=service._callbacks,
                process_instance_id="c" * 32,
            )
        else:
            service.create_pre_protection(request_id)
            if outcome != "abort_protected":
                service.stage_target(request_id)
            if outcome.startswith("abort"):
                service.abort_before_switch(request_id)
            else:
                service.prepare_activation_plans(request_id)
                if outcome == "rolled_back":
                    real_switch = service.__class__._switch_resources

                    def failing_switch(self: Any, *args: Any, **kwargs: Any) -> Any:
                        real_switch(self, *args, **kwargs)
                        raise RuntimeError("after switch")

                    with monkeypatch.context() as scoped:
                        scoped.setattr(service.__class__, "_switch_resources", failing_switch)
                        result = service.apply_recovery(
                            request_id,
                            previous_admin=actor,
                            target_admin_proof=proof,
                        )
                else:
                    result = service.apply_recovery(
                        request_id,
                        previous_admin=actor,
                        target_admin_proof=proof,
                    )
                assert result.phase == outcome, result.phase
        expected_phase = "aborted_before_switch" if outcome.startswith("abort") else outcome
        assert control.get_request(request_id).phase == expected_phase
        snapshot = session.provider.snapshot()
        protection = control.get_protection_artifact(request_id)
        protection_id = protection.protection_id if protection is not None else None
    finally:
        _close_case(session, control)
    return SimpleNamespace(
        config=config,
        request_id=request_id,
        protection_id=protection_id,
        snapshot=snapshot,
        outcome=outcome,
        wal=wal,
    )


def _assert_normal_restart(case: SimpleNamespace) -> None:
    config = case.config
    before = generation.inspect_installation(config)
    assert before.state == "blocked_artifacts"
    assert _inspect_startup(config).artifact_count == before.artifact_count > 0
    session = run_application(config)
    try:
        assert session.mode == "normal", (session.mode, session.reason_code)
        assert session.starts_business is True
        assert session.snapshot == case.snapshot
    finally:
        session.shutdown()
    assert generation.inspect_installation(config).state == "blocked_artifacts"


def _delete_switch_record(case: SimpleNamespace, label: str) -> None:
    connection = direct_control_connect(case.config)
    try:
        deleted = connection.execute(
            "DELETE FROM recovery_switch_intent WHERE request_id = ? AND step_id = ?",
            (case.request_id, _step_id(case.request_id, label, 0)),
        )
        assert deleted.rowcount == 1
    finally:
        connection.close()


def _baseline_then_mutate(
    tmp_path: Path,
    monkeypatch: Any,
    *,
    outcome: str,
    wal: bool,
    mutate: Callable[[SimpleNamespace], None],
) -> SimpleNamespace:
    case = _finish_case(tmp_path, monkeypatch, outcome=outcome, wal=wal)
    baseline = run_application(case.config)
    try:
        assert baseline.mode == "normal", (baseline.mode, baseline.reason_code)
        assert baseline.snapshot == case.snapshot
    finally:
        baseline.shutdown()
    mutate(case)
    blocked = run_application(case.config)
    try:
        assert blocked.mode == "blocked", (blocked.mode, blocked.reason_code)
        assert blocked.starts_business is False
    finally:
        blocked.shutdown()
    return case


def _restart_blocked(config: AppConfig) -> Any:
    session = run_application(config)
    assert session.mode == "blocked", (session.mode, session.reason_code)
    assert session.starts_business is False
    return session


# --- normal restart after each finished outcome, both journal modes --------


@pytest.mark.parametrize("wal", [False, True], ids=["delete", "wal"])
@pytest.mark.parametrize(
    "outcome",
    ["completed", "rolled_back", "abort_protected", "abort_staged", "abort_early"],
)
def test_finished_outcome_should_restart_normally(tmp_path: Path, monkeypatch: Any, outcome: str, wal: bool) -> None:
    case = _finish_case(tmp_path, monkeypatch, outcome=outcome, wal=wal)
    _assert_normal_restart(case)


def test_aborted_partial_stage_should_restart_normally(tmp_path: Path, monkeypatch: Any) -> None:
    case = _finish_case(tmp_path, monkeypatch, outcome="abort_staged", wal=False)
    stage_dir = _artifact_path(case.config, "logos", "stage", case.request_id)
    shutil.rmtree(stage_dir)
    _assert_normal_restart(case)


def test_aborted_incomplete_protection_should_restart_normally(tmp_path: Path, monkeypatch: Any) -> None:
    case = _finish_case(tmp_path, monkeypatch, outcome="abort_early", wal=False)
    assert case.protection_id is not None
    shutil.rmtree(_protection_dir(case.config, "logos", case.protection_id))
    _assert_normal_restart(case)


# --- refusals, each with an accepted baseline -------------------------------


@pytest.mark.parametrize("kind", ["protection", "stage", "old"])
def test_unknown_token_should_block_startup(tmp_path: Path, monkeypatch: Any, kind: str) -> None:
    def mutate(case: SimpleNamespace) -> None:
        _write_regular(_artifact_path(case.config, "database", kind, "f" * 32), b"unknown")

    _baseline_then_mutate(tmp_path, monkeypatch, outcome="abort_staged", wal=False, mutate=mutate)


def test_missing_whole_protection_should_block_startup(tmp_path: Path, monkeypatch: Any) -> None:
    def mutate(case: SimpleNamespace) -> None:
        assert case.protection_id is not None
        _protection_dir(case.config, "database", case.protection_id).unlink()
        for role in ("logos", "organization_logos", "history_objects"):
            shutil.rmtree(_protection_dir(case.config, role, case.protection_id))

    _baseline_then_mutate(tmp_path, monkeypatch, outcome="completed", wal=False, mutate=mutate)


def test_missing_role_should_block_startup(tmp_path: Path, monkeypatch: Any) -> None:
    def mutate(case: SimpleNamespace) -> None:
        assert case.protection_id is not None
        shutil.rmtree(_protection_dir(case.config, "logos", case.protection_id))

    _baseline_then_mutate(tmp_path, monkeypatch, outcome="completed", wal=False, mutate=mutate)


def test_link_should_block_startup(tmp_path: Path, monkeypatch: Any) -> None:
    def mutate(case: SimpleNamespace) -> None:
        assert case.protection_id is not None
        target = _protection_dir(case.config, "logos", case.protection_id)
        replacement = Path(case.config.upload_path) / "plain-link-target"
        replacement.mkdir(mode=0o700)
        shutil.rmtree(target)
        target.symlink_to(replacement, target_is_directory=True)

    _baseline_then_mutate(tmp_path, monkeypatch, outcome="abort_staged", wal=False, mutate=mutate)


@pytest.mark.parametrize(
    "wrong_type", ["protection_dir_is_file", "protection_db_is_dir", "stage_dir_is_file", "stage_db_hard_link"]
)
def test_wrong_type_should_block_startup(tmp_path: Path, monkeypatch: Any, wrong_type: str) -> None:
    def mutate(case: SimpleNamespace) -> None:
        assert case.protection_id is not None
        if wrong_type == "protection_dir_is_file":
            path = _protection_dir(case.config, "logos", case.protection_id)
            shutil.rmtree(path)
            _write_regular(path, b"not-a-directory")
        elif wrong_type == "protection_db_is_dir":
            path = _protection_dir(case.config, "database", case.protection_id)
            path.unlink()
            path.mkdir(mode=0o700)
        elif wrong_type == "stage_db_hard_link":
            os.link(
                _artifact_path(case.config, "database", "stage", case.request_id),
                Path(case.config.db_path).parent / "plain-second-name",
            )
        else:
            path = _artifact_path(case.config, "logos", "stage", case.request_id)
            shutil.rmtree(path)
            _write_regular(path, b"not-a-directory")

    _baseline_then_mutate(tmp_path, monkeypatch, outcome="abort_staged", wal=False, mutate=mutate)


def test_old_without_verified_record_should_block_startup(tmp_path: Path, monkeypatch: Any) -> None:
    def mutate(case: SimpleNamespace) -> None:
        _delete_switch_record(case, "db-main-park")

    _baseline_then_mutate(tmp_path, monkeypatch, outcome="completed", wal=False, mutate=mutate)


@pytest.mark.parametrize("result_code", ["intent", "failed", "mismatch"])
def test_old_with_unverified_record_should_block_startup(tmp_path: Path, monkeypatch: Any, result_code: str) -> None:
    def mutate(case: SimpleNamespace) -> None:
        connection = direct_control_connect(case.config)
        try:
            updated = connection.execute(
                "UPDATE recovery_switch_intent SET result_code = ? WHERE request_id = ? AND step_id = ?",
                (result_code, case.request_id, _step_id(case.request_id, "logos-park", 0)),
            )
            assert updated.rowcount == 1
        finally:
            connection.close()

    _baseline_then_mutate(tmp_path, monkeypatch, outcome="completed", wal=False, mutate=mutate)


@pytest.mark.parametrize("outcome", ["rolled_back", "abort_staged"])
def test_stage_companion_without_record_should_block_startup(tmp_path: Path, monkeypatch: Any, outcome: str) -> None:
    def mutate(case: SimpleNamespace) -> None:
        _write_regular(_artifact_path(case.config, "database", "stage", case.request_id, "-journal"))

    _baseline_then_mutate(tmp_path, monkeypatch, outcome=outcome, wal=False, mutate=mutate)


def test_old_with_record_of_another_action_should_block_startup(tmp_path: Path, monkeypatch: Any) -> None:
    def mutate(case: SimpleNamespace) -> None:
        connection = direct_control_connect(case.config)
        try:
            updated = connection.execute(
                "UPDATE recovery_switch_intent SET action = 'restore_old' WHERE request_id = ? AND step_id = ?",
                (case.request_id, _step_id(case.request_id, "logos-park", 0)),
            )
            assert updated.rowcount == 1
        finally:
            connection.close()

    _baseline_then_mutate(tmp_path, monkeypatch, outcome="completed", wal=False, mutate=mutate)


@pytest.mark.parametrize(
    ("outcome", "suffix", "attempt"),
    [
        *((outcome, suffix, 0) for outcome in ("completed", "rolled_back") for suffix in ("-wal", "-shm", "-journal")),
        ("rolled_back", "-wal", 1),
        ("rolled_back", "-wal", 2),
    ],
)
def test_recorded_database_companion_should_restart_normally(
    tmp_path: Path, monkeypatch: Any, outcome: str, suffix: str, attempt: int
) -> None:
    case = _finish_case(tmp_path, monkeypatch, outcome=outcome, wal=False)
    kind, action, label = {
        "completed": ("old", "park_old", f"db{suffix[1:]}-park"),
        "rolled_back": ("stage", "restore_staged", f"db-{suffix[1:]}-restore-staged"),
    }[outcome]
    path = _artifact_path(case.config, "database", kind, case.request_id, suffix)
    assert not path.exists()
    _write_regular(path)
    connection = direct_control_connect(case.config)
    try:
        connection.execute(
            "INSERT INTO recovery_switch_intent(request_id,intent_seq,resource_kind,action,"
            "expected_identity_sha256,actual_identity_sha256,result_code,created_at,completed_at,step_id)"
            " SELECT request_id,MAX(intent_seq)+1,'database',?,?,?,'verified',created_at,created_at,?"
            " FROM recovery_switch_intent WHERE request_id = ?",
            (action, "a" * 64, "a" * 64, _step_id(case.request_id, label, attempt), case.request_id),
        )
    finally:
        connection.close()
    _assert_normal_restart(case)


def test_companion_without_verified_record_should_block_startup(tmp_path: Path, monkeypatch: Any) -> None:
    def mutate(case: SimpleNamespace) -> None:
        _delete_switch_record(case, "dbwal-park")

    _baseline_then_mutate(tmp_path, monkeypatch, outcome="completed", wal=True, mutate=mutate)


def test_stage_beside_completed_should_block_startup(tmp_path: Path, monkeypatch: Any) -> None:
    def mutate(case: SimpleNamespace) -> None:
        _write_regular(_artifact_path(case.config, "database", "stage", case.request_id), b"stage")

    _baseline_then_mutate(tmp_path, monkeypatch, outcome="completed", wal=False, mutate=mutate)


def _failing(*_args: Any, **_kwargs: Any) -> Any:
    raise RuntimeError("simulated failure")


def test_request_blocked_after_two_failed_rollbacks_should_be_refused(tmp_path: Path, monkeypatch: Any) -> None:
    config, _current, _source, _snapshot, session, control, service, request_id, actor, proof = _prepare_service_case(
        tmp_path, monkeypatch
    )
    try:
        service.create_pre_protection(request_id)
        service.stage_target(request_id)
        service.prepare_activation_plans(request_id)
        # Nothing is renamed, so the files alone look like an aborted restore.
        monkeypatch.setattr(service.__class__, "_switch_resources", _failing)
        monkeypatch.setattr(service.__class__, "_restore_previous_resources", _failing)
        with pytest.raises(SystemRecoveryError, match="恢复回滚失败"):
            service.apply_recovery(request_id, previous_admin=actor, target_admin_proof=proof)
        monkeypatch.setattr(recovery_control, "current_process_instance_id", lambda: "c" * 32)
        with pytest.raises(SystemRecoveryError, match="恢复回滚失败"):
            resume_incomplete_recovery(
                _startup_context(config), callbacks=service._callbacks, process_instance_id="c" * 32
            )
        assert control.get_request(request_id).phase == "blocked"
    finally:
        _close_case(session, control)
    bound = generation.inspect_anchor_binding(config)
    assert bound.state == "audit_anchors_bound"
    assert _retention_module().leftovers_recognised(config, bound.snapshot) is False
    assert _inspect_startup(config).state == "blocked_artifacts"


@pytest.mark.parametrize("wal", [False, True], ids=["delete", "wal"])
def test_rollback_finished_by_second_attempt_should_restart_normally(
    tmp_path: Path, monkeypatch: Any, wal: bool
) -> None:
    config, _current, _source, _snapshot, session, control, service, request_id, actor, proof = _prepare_service_case(
        tmp_path, monkeypatch
    )

    def die(*_args: Any, **_kwargs: Any) -> Any:
        os._exit(9)

    def resume(process_id: str) -> None:
        recovery_control.current_process_instance_id = lambda: process_id
        resume_incomplete_recovery(
            _startup_context(config), callbacks=service._callbacks, process_instance_id=process_id
        )

    def first() -> None:
        service.__class__._finalize_target = die
        service.apply_recovery(request_id, previous_admin=actor, target_admin_proof=proof)

    def second() -> None:
        recovery_service.apply_fixed_activation_plan = die
        resume("b" * 32)

    monkeypatch.setattr(recovery_control, "current_process_instance_id", recovery_control.current_process_instance_id)
    try:
        if wal:
            _sqlite_wal(config)
        service.create_pre_protection(request_id)
        service.stage_target(request_id)
        service.prepare_activation_plans(request_id)
        assert _child(first) == 9
        assert _child(second) == 9
        resume("c" * 32)
        assert control.get_request(request_id).phase == "rolled_back"
        assert len(control.list_attempts(request_id)) == 2
        snapshot = generation.inspect_anchor_binding(config).snapshot
    finally:
        _close_case(session, control)
    _assert_normal_restart(SimpleNamespace(config=config, snapshot=snapshot))


def test_resumed_abort_with_leftovers_should_start_in_audit_mode(tmp_path: Path, monkeypatch: Any) -> None:
    config, _current, _source, _snapshot, session, control, service, request_id, _actor, _proof = _prepare_service_case(
        tmp_path, monkeypatch
    )

    def run_child() -> None:
        type(control).complete_protection = lambda *args, **kwargs: os._exit(9)
        service.create_pre_protection(request_id)

    try:
        assert _child(run_child) == 9
    finally:
        _close_case(session, control)
    outcomes: list[Any] = []

    def resume(context: Any) -> Any:
        outcomes.append(resume_incomplete_recovery(context, callbacks=service._callbacks))
        return outcomes[-1]

    resumed = run_application(
        config,
        callbacks=RecoveryStartupCallbacks(
            storage=StagedCallbacks(storage=resume), auth=StagedCallbacks(auth=lambda _context: outcomes[-1])
        ),
    )
    try:
        assert resumed.mode == "recovery_audit", resumed.reason_code
    finally:
        resumed.shutdown()
    assert generation.inspect_installation(config).state == "blocked_artifacts"


def test_blocked_request_should_block_startup(tmp_path: Path, monkeypatch: Any) -> None:
    def mutate(case: SimpleNamespace) -> None:
        connection = direct_control_connect(case.config)
        try:
            connection.execute(
                "UPDATE recovery_request SET phase = 'blocked', outcome = 'blocked' WHERE request_id = ?",
                (case.request_id,),
            )
        finally:
            connection.close()

    _baseline_then_mutate(tmp_path, monkeypatch, outcome="abort_protected", wal=False, mutate=mutate)


def _create_unfinished_request(config: AppConfig, snapshot: Any, request_id: str) -> None:
    from src.services.system_recovery_types import RecoveryActor, TargetAdminProof

    seed_full_set_review_metadata(config, "c" * 32)
    actor = RecoveryActor(1, "admin", 3, snapshot.generation)
    proof = TargetAdminProof(7, "backup-admin", "2026-12-17T12:00:00Z")
    control = SystemRecoveryControl(config)
    try:
        publication = control.publish_review(
            actor,
            target_kind="full_set",
            target_id="c" * 32,
            expected_manifest_sha256="d" * 64,
            compatibility_digest="e" * 64,
            contract_digest="f" * 64,
            proof=proof,
        )
        control.accept_request(
            actor,
            request_id=request_id,
            review_id=publication.review.review_id,
            token=publication.token,
            target_kind="full_set",
            target_id="c" * 32,
            expected_manifest_sha256="d" * 64,
            compatibility_digest="e" * 64,
            contract_digest="f" * 64,
        )
    finally:
        control.close()


def test_unfinished_request_should_block_startup(tmp_path: Path, monkeypatch: Any) -> None:
    case = _finish_case(tmp_path, monkeypatch, outcome="abort_staged", wal=False)
    baseline = run_application(case.config)
    try:
        assert baseline.mode == "normal", (baseline.mode, baseline.reason_code)
    finally:
        baseline.shutdown()
    _create_unfinished_request(case.config, case.snapshot, "b" * 32)
    blocked = run_application(case.config)
    try:
        assert blocked.mode == "blocked", (blocked.mode, blocked.reason_code)
    finally:
        blocked.shutdown()


@pytest.mark.parametrize("moment", ["between_reads", "after_reads"])
def test_state_changing_during_the_check_should_block_startup(tmp_path: Path, monkeypatch: Any, moment: str) -> None:
    case = _finish_case(tmp_path, monkeypatch, outcome="abort_staged", wal=False)
    baseline = run_application(case.config)
    try:
        assert baseline.mode == "normal", (baseline.mode, baseline.reason_code)
    finally:
        baseline.shutdown()
    import src.services.system_recovery_artifact_inventory as inventory_module

    calls = {"count": 0}

    def changing(config: AppConfig) -> Any:
        result = real_inventory_recovery_artifacts(config)
        calls["count"] += 1
        if calls["count"] == 1 and moment == "between_reads":
            # Same number of files, so only the comparison of the two reads can notice.
            stage = _artifact_path(config, "database", "stage", case.request_id)
            replacement = stage.with_name("plain-replacement")
            shutil.copy2(stage, replacement)
            os.replace(replacement, stage)
        if calls["count"] == 2 and moment == "after_reads":
            _write_regular(_marker_temp_path(config, "c" * 32), b"")
        return result

    monkeypatch.setattr(inventory_module, "inventory_recovery_artifacts", changing)
    blocked = _restart_blocked(case.config)
    try:
        assert calls["count"] == 2
    finally:
        blocked.shutdown()


def test_aborted_stage_without_protection_verified_should_block_startup(tmp_path: Path, monkeypatch: Any) -> None:
    def mutate(case: SimpleNamespace) -> None:
        _write_regular(_artifact_path(case.config, "database", "stage", case.request_id), b"stage")

    _baseline_then_mutate(tmp_path, monkeypatch, outcome="abort_early", wal=False, mutate=mutate)


def test_rolled_back_old_file_should_block_startup(tmp_path: Path, monkeypatch: Any) -> None:
    def mutate(case: SimpleNamespace) -> None:
        _write_regular(_artifact_path(case.config, "database", "old", case.request_id), b"old")

    _baseline_then_mutate(tmp_path, monkeypatch, outcome="rolled_back", wal=False, mutate=mutate)


def test_rolled_back_missing_stage_role_should_block_startup(tmp_path: Path, monkeypatch: Any) -> None:
    def mutate(case: SimpleNamespace) -> None:
        shutil.rmtree(_artifact_path(case.config, "history_objects", "stage", case.request_id))

    _baseline_then_mutate(tmp_path, monkeypatch, outcome="rolled_back", wal=False, mutate=mutate)


@pytest.mark.parametrize("missing", ["database", "wal", "logos"])
def test_missing_old_file_should_block_startup(tmp_path: Path, monkeypatch: Any, missing: str) -> None:
    def mutate(case: SimpleNamespace) -> None:
        if missing == "logos":
            shutil.rmtree(_artifact_path(case.config, "logos", "old", case.request_id))
        else:
            _artifact_path(
                case.config, "database", "old", case.request_id, "-wal" if missing == "wal" else None
            ).unlink()

    _baseline_then_mutate(tmp_path, monkeypatch, outcome="completed", wal=True, mutate=mutate)


def test_completed_restore_without_main_park_record_and_file_should_block_startup(
    tmp_path: Path, monkeypatch: Any
) -> None:
    def mutate(case: SimpleNamespace) -> None:
        _artifact_path(case.config, "database", "old", case.request_id).unlink()
        _delete_switch_record(case, "db-main-park")

    _baseline_then_mutate(tmp_path, monkeypatch, outcome="completed", wal=False, mutate=mutate)


def test_many_earlier_requests_should_not_block_startup(tmp_path: Path, monkeypatch: Any) -> None:
    case = _finish_case(tmp_path, monkeypatch, outcome="completed", wal=False)
    connection = direct_control_connect(case.config)
    try:
        columns = [row[1] for row in connection.execute("PRAGMA table_info(recovery_request)")]
        template = dict(zip(columns, connection.execute("SELECT * FROM recovery_request").fetchone(), strict=True))
        placeholders = ",".join("?" for _ in columns)
        for index in range(MAX_PROJECTION_PAGE):
            request = dict(
                template,
                request_id=f"{index:032x}",
                phase="aborted_before_switch",
                outcome="aborted_before_switch",
            )
            connection.execute(
                f"INSERT INTO recovery_request({','.join(columns)}) VALUES({placeholders})",
                [request[column] for column in columns],
            )
            connection.executemany(
                "INSERT INTO recovery_journal(request_id, seq, event_code, occurred_at) VALUES(?,?,?,?)",
                [
                    (request["request_id"], 1, "accepted", request["created_at"]),
                    (request["request_id"], 2, "aborted_before_switch", request["updated_at"]),
                ],
            )
        total = connection.execute("SELECT COUNT(*) FROM recovery_request").fetchone()[0]
        assert total == MAX_PROJECTION_PAGE + 1
    finally:
        connection.close()
    _assert_normal_restart(case)


def test_leftovers_should_be_refused_for_another_snapshot(tmp_path: Path, monkeypatch: Any) -> None:
    case = _finish_case(tmp_path, monkeypatch, outcome="completed", wal=False)
    recognised = _retention_module().leftovers_recognised
    assert recognised(case.config, case.snapshot) is True
    assert recognised(case.config, replace(case.snapshot, generation="9" * 64)) is False


@pytest.mark.parametrize(
    "change", [{"status": "incomplete"}, {"unknown_reserved_count": 1}], ids=["partial", "unknown"]
)
def test_incomplete_or_unknown_inventory_should_be_refused(tmp_path: Path, monkeypatch: Any, change: Any) -> None:
    import src.services.system_recovery_artifact_inventory as inventory_module

    config = make_lifecycle_config(tmp_path / "clean")
    write_business_db_placeholder(config)
    enable_synthetic_production(monkeypatch)
    snapshot = initialize_installation(config)
    _write_regular(_marker_temp_path(config), b"")
    recognised = _retention_module().leftovers_recognised
    assert recognised(config, snapshot) is True
    monkeypatch.setattr(
        inventory_module,
        "inventory_recovery_artifacts",
        lambda checked: replace(real_inventory_recovery_artifacts(checked), **change),
    )
    assert recognised(config, snapshot) is False


# --- marker temp file acceptance and refusals -------------------------------


@pytest.mark.parametrize("mode", ["complete", "half", "empty"])
def test_marker_temp_should_be_accepted_without_any_request(tmp_path: Path, monkeypatch: Any, mode: str) -> None:
    config = make_lifecycle_config(tmp_path / "clean")
    write_business_db_placeholder(config)
    enable_synthetic_production(monkeypatch)
    initialize_installation(config)
    installation_id, control_id, _counter = _marker_identity(config)
    payload = _marker_payload(installation_id, control_id, 1)
    if mode == "half":
        payload = payload[: len(payload) // 2]
    elif mode == "empty":
        payload = b""
    temp = _marker_temp_path(config)
    _write_regular(temp, payload)
    session = run_application(config)
    try:
        assert session.mode == "normal", (session.mode, session.reason_code)
    finally:
        session.shutdown()


def test_marker_temp_with_finished_leftovers_should_be_accepted(tmp_path: Path, monkeypatch: Any) -> None:
    case = _finish_case(tmp_path, monkeypatch, outcome="completed", wal=False)
    installation_id, control_id, counter = _marker_identity(case.config)
    assert counter == case.snapshot.counter == 1
    temp = _marker_temp_path(case.config)
    _write_regular(temp, _marker_payload(installation_id, control_id, 2))
    _assert_normal_restart(case)


def _add_marker_temp_variant(config: AppConfig, variant: str) -> None:
    temp = _marker_temp_path(config)
    installation_id, control_id, _counter = _marker_identity(config)
    valid = _marker_payload(installation_id, control_id, 1)
    if variant == "foreign_installation":
        _write_regular(temp, _marker_payload("9" * 32, "8" * 32, 1))
    elif variant == "extra_bytes":
        _write_regular(temp, valid + b"extra")
    elif variant == "counter_too_high":
        _write_regular(temp, _marker_payload(installation_id, control_id, 2))
    elif variant == "counter_zero":
        _write_regular(temp, _marker_payload(installation_id, control_id, 0))
    elif variant == "wrong_mode":
        _write_regular(temp, valid, mode=0o644)
    elif variant == "hard_link":
        backing = Path(config.db_path).parent / "plain-marker-backing"
        _write_regular(backing, valid)
        os.link(backing, temp)
    else:
        assert variant == "symlink"
        backing = Path(config.db_path).parent / "plain-marker-target"
        _write_regular(backing, valid)
        temp.symlink_to(backing)


@pytest.mark.parametrize(
    "variant",
    [
        "foreign_installation",
        "extra_bytes",
        "counter_too_high",
        "counter_zero",
        "wrong_mode",
        "hard_link",
        "symlink",
    ],
)
def test_invalid_marker_temp_should_block_startup(tmp_path: Path, monkeypatch: Any, variant: str) -> None:
    def mutate(case: SimpleNamespace) -> None:
        _add_marker_temp_variant(case.config, variant)

    _baseline_then_mutate(tmp_path, monkeypatch, outcome="abort_staged", wal=False, mutate=mutate)


# --- provider fence and clean startup ---------------------------------------


def test_provider_fence_without_request_should_refuse_leftovers(tmp_path: Path, monkeypatch: Any) -> None:
    case = _finish_case(tmp_path, monkeypatch, outcome="abort_staged", wal=False)
    provider = generation.SystemRecoveryGenerationProvider(case.config)
    try:
        assert provider.load() == case.snapshot
        with pytest.raises(SystemRecoveryError):
            provider.fence()
    finally:
        provider.close()


def test_clean_startup_should_not_run_leftovers_check(tmp_path: Path, monkeypatch: Any) -> None:
    config = make_lifecycle_config(tmp_path / "clean")
    write_business_db_placeholder(config)
    enable_synthetic_production(monkeypatch)
    initialize_installation(config)
    retention = _retention_module()
    calls: list[str] = []

    def fail_retention(*args: Any, **kwargs: Any) -> bool:
        calls.append("leftovers")
        raise AssertionError("leftovers check ran without leftovers")

    def fail_anchor(*args: Any, **kwargs: Any) -> Any:
        calls.append("anchor")
        raise AssertionError("anchor binding ran without leftovers")

    monkeypatch.setattr(retention, "leftovers_recognised", fail_retention)
    monkeypatch.setattr(generation, "inspect_anchor_binding", fail_anchor)
    inspection = _inspect_startup(config)
    assert inspection.state == "initialized"
    assert inspection.artifact_count == 0
    session = run_application(config)
    try:
        assert session.mode == "normal", (session.mode, session.reason_code)
    finally:
        session.shutdown()
    assert calls == []
