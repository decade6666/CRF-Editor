"""C8 K1 crash-safe files: staged sidecar writes, staged DB activation and incomplete bundles."""

from __future__ import annotations

import json
import os
import sqlite3
import sys
import traceback
from pathlib import Path
from types import SimpleNamespace

import pytest

import src.services.system_recovery_control as recovery_control_module
import src.services.system_recovery_protection as protection_module
import src.services.system_recovery_service as recovery_service_module
import src.services.system_recovery_storage as storage_module
import src.services.system_recovery_verify as verify_module
from src.services.design_revision_service import apply_fixed_activation_plan
from src.services.system_recovery_errors import (
    SYSTEM_RECOVERY_INTEGRITY_FAILED,
    SYSTEM_RECOVERY_STORAGE_INVALID,
    SystemRecoveryError,
)
from src.services.system_recovery_protection import capture_protection, protection_artifact_paths
from src.services.system_recovery_service import resume_incomplete_recovery
from src.services.system_recovery_storage import ensure_private_dir
from src.services.system_recovery_types import canonical_bytes
from tests.recovery_lifecycle_helpers import enable_synthetic_production, initialize_installation
from tests.recovery_storage_helpers import make_config, read_sqlite, seed_business_database
from tests.test_system_recovery_review_creation import (
    _assert_nothing_published,
    _assert_still_publishes,
    _attempt_states,
    _binding,
    _expect,
    _full_set_case,
    _selector,
)
from tests.test_system_recovery_switch import (
    _close_case,
    _prepare_service_case,
    _ready_service_case,
    _revoke_hook,
    _startup_context,
)


def _scratch_paths(tmp_path: Path) -> tuple[Path, Path]:
    scratch = ensure_private_dir(tmp_path / "scratch")
    target = tmp_path / "plans" / "evidence.json"
    return scratch, target


def _child(action) -> int:
    pid = os.fork()
    if pid == 0:
        completed = False
        try:
            action()
            completed = True
        finally:
            if not completed:
                traceback.print_exception(*sys.exc_info())
            os._exit(3 if completed else 4)
    return os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])


def _identity(value: str) -> None:
    recovery_control_module.current_process_instance_id = lambda: value * 32


def _ready(case: SimpleNamespace):
    case.service.create_pre_protection(case.request_id)
    case.service.stage_target(case.request_id)
    case.service.prepare_activation_plans(case.request_id)


def _apply(case: SimpleNamespace):
    return case.service.apply_recovery(case.request_id, previous_admin=case.actor, target_admin_proof=case.proof)


def _kill_in_activation(kind: str) -> None:
    real = recovery_service_module.apply_fixed_activation_plan

    def run(path, plan, hook, *, expected_plan_sha256):
        if plan.plan_kind == kind:

            def dying(connection):
                hook(connection)
                os._exit(9)

            return real(path, plan, dying, expected_plan_sha256=expected_plan_sha256)
        return real(path, plan, hook, expected_plan_sha256=expected_plan_sha256)

    recovery_service_module.apply_fixed_activation_plan = run


def _kill_after_switch() -> None:
    recovery_service_module.SystemRecoveryService._finalize_target = lambda *args, **kwargs: os._exit(9)


@pytest.fixture(params=[pytest.param("delete", id="delete"), pytest.param("wal", id="wal")])
def live_case(request, tmp_path: Path, monkeypatch):
    monkeypatch.setattr(
        recovery_control_module, "current_process_instance_id", recovery_control_module.current_process_instance_id
    )
    config, _current, _source, snapshot, session, control, service, request_id, actor, proof = _prepare_service_case(
        tmp_path, monkeypatch
    )
    try:
        if request.param == "wal":
            writer = sqlite3.connect(config.db_path, isolation_level=None)
            try:
                assert writer.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
                writer.execute("UPDATE project SET version='1.0' WHERE id=1")
            finally:
                writer.close()
        yield SimpleNamespace(
            config=config,
            snapshot=snapshot,
            session=session,
            control=control,
            service=service,
            request_id=request_id,
            actor=actor,
            proof=proof,
            mode=request.param,
        )
    finally:
        _close_case(session, control)


@pytest.fixture
def wal_case(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(
        recovery_control_module, "current_process_instance_id", recovery_control_module.current_process_instance_id
    )
    config, _current, _source, snapshot, session, control, service, request_id, actor, proof = _prepare_service_case(
        tmp_path, monkeypatch
    )
    try:
        writer = sqlite3.connect(config.db_path, isolation_level=None)
        try:
            assert writer.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
            writer.execute("UPDATE project SET version='1.0' WHERE id=1")
        finally:
            writer.close()
        yield SimpleNamespace(
            config=config,
            snapshot=snapshot,
            session=session,
            control=control,
            service=service,
            request_id=request_id,
            actor=actor,
            proof=proof,
            mode="wal",
        )
    finally:
        _close_case(session, control)


def test_should_remove_staged_and_final_file_when_rename_fails_after_moving(tmp_path: Path, monkeypatch) -> None:
    scratch, target = _scratch_paths(tmp_path)
    real_rename = storage_module.rename_durable
    calls: list[tuple[Path, Path]] = []

    def rename_then_fail(source: Path, destination: Path) -> None:
        calls.append((Path(source), Path(destination)))
        real_rename(source, destination)
        raise OSError(5, "injected rename result loss")

    monkeypatch.setattr(storage_module, "rename_durable", rename_then_fail)
    with pytest.raises(SystemRecoveryError) as caught:
        storage_module.write_immutable_file(target, b"synthetic-payload", scratch=scratch)
    assert caught.value.code == SYSTEM_RECOVERY_STORAGE_INVALID
    assert caught.value.status == 500
    assert len(calls) == 1
    assert calls[0][0].parent == scratch and calls[0][1] == target
    assert not target.exists() and not target.is_symlink()
    assert list(scratch.iterdir()) == []


def test_should_keep_existing_final_file_bytes_when_scratch_write_is_refused(tmp_path: Path, monkeypatch) -> None:
    scratch, target = _scratch_paths(tmp_path)
    storage_module.write_immutable_file(target, b"synthetic-existing")
    rename_calls: list[tuple[Path, Path]] = []

    def unexpected_rename(source: Path, destination: Path) -> None:
        rename_calls.append((Path(source), Path(destination)))
        raise AssertionError("existing final file must be refused before rename")

    monkeypatch.setattr(storage_module, "rename_durable", unexpected_rename)
    with pytest.raises(SystemRecoveryError) as caught:
        storage_module.write_immutable_file(target, b"synthetic-replacement", scratch=scratch)
    assert caught.value.code == SYSTEM_RECOVERY_STORAGE_INVALID
    assert caught.value.status == 409
    assert target.read_bytes() == b"synthetic-existing"
    assert rename_calls == []
    assert list(scratch.iterdir()) == []


def test_should_remove_staged_file_when_rename_fails_before_moving(tmp_path: Path, monkeypatch) -> None:
    scratch, target = _scratch_paths(tmp_path)

    def fail_before_rename(source: Path, destination: Path) -> None:
        assert Path(source).parent == scratch
        assert not target.exists()
        raise OSError(5, "injected rename fault")

    monkeypatch.setattr(storage_module, "rename_durable", fail_before_rename)
    with pytest.raises(SystemRecoveryError) as caught:
        storage_module.write_immutable_file(target, b"synthetic-payload", scratch=scratch)
    assert caught.value.code == SYSTEM_RECOVERY_STORAGE_INVALID
    assert caught.value.status == 500
    assert not target.exists() and not target.is_symlink()
    assert list(scratch.iterdir()) == []


def test_should_keep_final_file_that_appears_before_the_rename(tmp_path: Path, monkeypatch) -> None:
    scratch, target = _scratch_paths(tmp_path)
    real_rename = storage_module.rename_durable

    def rename_after_other_writer(source: Path, destination: Path) -> None:
        Path(destination).write_bytes(b"synthetic-other-writer")
        real_rename(source, destination)

    monkeypatch.setattr(storage_module, "rename_durable", rename_after_other_writer)
    with pytest.raises(SystemRecoveryError):
        storage_module.write_immutable_file(target, b"synthetic-payload", scratch=scratch)
    assert target.read_bytes() == b"synthetic-other-writer"
    assert list(scratch.iterdir()) == []


def test_should_rethrow_storage_error_after_removing_new_target(tmp_path: Path, monkeypatch) -> None:
    scratch, target = _scratch_paths(tmp_path)
    real_rename = storage_module.rename_durable

    def rename_then_storage_error(source: Path, destination: Path) -> None:
        real_rename(source, destination)
        raise SystemRecoveryError(SYSTEM_RECOVERY_STORAGE_INVALID, "无法同步恢复目录", 500)

    monkeypatch.setattr(storage_module, "rename_durable", rename_then_storage_error)
    with pytest.raises(SystemRecoveryError) as caught:
        storage_module.write_immutable_file(target, b"synthetic-payload", scratch=scratch)
    assert caught.value.code == SYSTEM_RECOVERY_STORAGE_INVALID
    assert caught.value.detail == "无法同步恢复目录"
    assert not target.exists() and not target.is_symlink()
    assert list(scratch.iterdir()) == []


def test_should_remove_protection_artifacts_when_manifest_rename_fails_after_moving(
    tmp_path: Path, monkeypatch
) -> None:
    config = make_config(tmp_path / "app")
    seed_business_database(config, project_revisions={1: 5})
    enable_synthetic_production(monkeypatch)
    snapshot = initialize_installation(config)
    layout = storage_module.build_layout(config)
    request_id = "1" * 32
    protection_id = "2" * 32
    paths = protection_artifact_paths(config, layout, protection_id)
    manifest_path = paths[0]
    real_rename = storage_module.rename_durable
    calls: list[Path] = []

    def rename_manifest_then_fail(source: Path, destination: Path) -> None:
        real_rename(source, destination)
        if Path(destination) == manifest_path:
            calls.append(Path(destination))
            raise OSError(5, "injected manifest rename result loss")

    monkeypatch.setattr(storage_module, "rename_durable", rename_manifest_then_fail)
    with pytest.raises(SystemRecoveryError) as caught:
        capture_protection(config, request_id=request_id, protection_id=protection_id, snapshot=snapshot)
    assert caught.value.code == SYSTEM_RECOVERY_STORAGE_INVALID
    assert caught.value.status == 500
    assert calls == [manifest_path]
    for path in paths:
        assert not path.exists() and not path.is_symlink()
    scratch = Path(config.system_backup_root) / "recovery" / "scratch"
    assert not scratch.exists() or list(scratch.iterdir()) == []


def test_should_refuse_wal_mode_staged_database_for_target_activation_plan(live_case: SimpleNamespace) -> None:
    _ready(live_case)
    layout = storage_module.build_layout(live_case.config)
    stage_db = layout.db.artifact_path("stage", live_case.request_id)
    pair = live_case.service._load_plan_pair(live_case.request_id)
    connection = sqlite3.connect(str(stage_db), isolation_level=None)
    try:
        assert connection.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
    finally:
        connection.close()
    hook_calls: list[object] = []
    with pytest.raises(SystemRecoveryError) as caught:
        apply_fixed_activation_plan(
            stage_db, pair.target, hook_calls.append, expected_plan_sha256=pair.target_record.plan_sha256
        )
    assert caught.value.code == SYSTEM_RECOVERY_INTEGRITY_FAILED
    assert caught.value.status == 409
    assert hook_calls == []


def test_should_use_memory_journal_for_target_plan_and_keep_on_disk_journal_for_rollback(
    live_case: SimpleNamespace, tmp_path: Path
) -> None:
    _ready(live_case)
    layout = storage_module.build_layout(live_case.config)
    stage_db = layout.db.artifact_path("stage", live_case.request_id)
    pair = live_case.service._load_plan_pair(live_case.request_id)
    seen: list[str] = []

    def target_hook(active: sqlite3.Connection) -> None:
        seen.append(str(active.execute("PRAGMA journal_mode").fetchone()[0]).lower())
        live_case.service._callbacks.soft_revoke_agent_credentials(active)

    apply_fixed_activation_plan(stage_db, pair.target, target_hook, expected_plan_sha256=pair.target_record.plan_sha256)
    assert seen == ["memory"]
    rollback_copy = tmp_path / "rollback-copy.sqlite3"
    rollback_copy.write_bytes(layout.db.active.read_bytes())
    rollback_copy.chmod(0o600)
    rollback_seen: list[str] = []

    def rollback_hook(active: sqlite3.Connection) -> None:
        rollback_seen.append(str(active.execute("PRAGMA journal_mode").fetchone()[0]).lower())
        live_case.service._callbacks.soft_revoke_agent_credentials(active)

    apply_fixed_activation_plan(
        rollback_copy, pair.rollback, rollback_hook, expected_plan_sha256=pair.rollback_record.plan_sha256
    )
    assert rollback_seen == ["delete" if live_case.mode == "delete" else "wal"]


def test_should_roll_back_after_death_inside_target_activation_transaction(live_case: SimpleNamespace) -> None:
    _ready(live_case)
    layout = storage_module.build_layout(live_case.config)
    stage_db = layout.db.artifact_path("stage", live_case.request_id)

    def first() -> None:
        _kill_in_activation("target")
        _apply(live_case)

    assert _child(first) == 9
    assert not Path(str(stage_db) + "-journal").exists()
    assert live_case.control.get_request(live_case.request_id).phase == "switching"

    _identity("b")
    outcome = resume_incomplete_recovery(
        _startup_context(live_case.config),
        callbacks=live_case.service._callbacks,
        process_instance_id="b" * 32,
    )
    assert outcome.direction == "rollback" and outcome.detail_code == "rolled_back"
    assert live_case.control.get_request(live_case.request_id).phase == "rolled_back"
    rows = read_sqlite(Path(live_case.config.db_path), "SELECT COUNT(*) FROM agent_credential WHERE revoked=0")
    assert [tuple(row) for row in rows] == [(0,)]


def _torn_immutable_file(match) -> None:
    real = storage_module.write_immutable_file

    def run(path, payload, *, scratch=None):
        if match(Path(path)):
            real_write = os.write

            def half_write(descriptor: int, data: bytes) -> int:
                real_write(descriptor, bytes(data)[: max(1, len(data) // 2)])
                os._exit(9)

            os.write = half_write
        if scratch is None:
            return real(path, payload)
        return real(path, payload, scratch=scratch)

    for module in (storage_module, recovery_service_module, protection_module):
        if hasattr(module, "write_immutable_file"):
            module.write_immutable_file = run


def _rollback_intent_path(config, request_id: str) -> Path:
    return Path(config.system_backup_root) / "recovery" / "plans" / f"intent-{request_id}-rollback.json"


def test_should_abort_before_switch_after_death_halfway_through_protection_manifest(
    live_case: SimpleNamespace,
) -> None:
    protection_dir = Path(live_case.config.system_backup_root) / "recovery" / "protection"

    def first() -> None:
        _torn_immutable_file(lambda path: path.parent == protection_dir)
        live_case.service.create_pre_protection(live_case.request_id)

    assert _child(first) == 9
    assert [path for path in protection_dir.iterdir() if path.suffix == ".json"] == []
    _identity("b")
    outcome = resume_incomplete_recovery(
        _startup_context(live_case.config),
        callbacks=live_case.service._callbacks,
        process_instance_id="b" * 32,
    )
    assert outcome.direction == "pre_fence_abort" and outcome.detail_code == ""
    assert live_case.control.get_request(live_case.request_id).phase == "aborted_before_switch"


def test_should_roll_back_after_death_halfway_through_rollback_intent(live_case: SimpleNamespace) -> None:
    _ready(live_case)
    intent_path = _rollback_intent_path(live_case.config, live_case.request_id)

    def first() -> None:
        _kill_after_switch()
        _apply(live_case)

    assert _child(first) == 9
    assert not intent_path.exists()

    def second() -> None:
        _identity("b")
        _torn_immutable_file(lambda path: path.name == intent_path.name)
        resume_incomplete_recovery(
            _startup_context(live_case.config),
            callbacks=live_case.service._callbacks,
            process_instance_id="b" * 32,
        )

    assert _child(second) == 9
    assert not intent_path.exists()
    _identity("c")
    outcome = resume_incomplete_recovery(
        _startup_context(live_case.config),
        callbacks=live_case.service._callbacks,
        process_instance_id="c" * 32,
    )
    assert outcome.direction == "rollback" and outcome.detail_code == "rolled_back"
    assert live_case.control.get_request(live_case.request_id).phase == "rolled_back"
    rows = read_sqlite(Path(live_case.config.db_path), "SELECT COUNT(*) FROM agent_credential WHERE revoked=0")
    assert [tuple(row) for row in rows] == [(0,)]


def test_should_not_open_live_database_after_fence_before_rollback_intent_exists(
    live_case: SimpleNamespace, monkeypatch
) -> None:
    _ready(live_case)
    live_db = Path(live_case.config.db_path)
    intent_path = _rollback_intent_path(live_case.config, live_case.request_id)

    def first() -> None:
        _kill_after_switch()
        _apply(live_case)

    assert _child(first) == 9
    assert not intent_path.exists()

    def second() -> None:
        _identity("b")
        real_rename = storage_module.rename_durable
        seen = {"n": 0}

        def kill_after_second(source, target, *args, **kwargs):
            real_rename(source, target, *args, **kwargs)
            seen["n"] += 1
            if seen["n"] == 2:
                os._exit(9)

        storage_module.rename_durable = kill_after_second
        resume_incomplete_recovery(
            _startup_context(live_case.config),
            callbacks=live_case.service._callbacks,
            process_instance_id="b" * 32,
        )

    assert _child(second) == 9
    assert not intent_path.exists()

    real_connect = sqlite3.connect
    events: list[tuple[str, bool]] = []

    def recording_connect(database, *args, **kwargs):
        target = os.fspath(database) if isinstance(database, (str, os.PathLike)) else str(database)
        events.append((target, intent_path.exists()))
        return real_connect(database, *args, **kwargs)

    monkeypatch.setattr(recovery_service_module.sqlite3, "connect", recording_connect)
    _identity("c")
    outcome = resume_incomplete_recovery(
        _startup_context(live_case.config),
        callbacks=live_case.service._callbacks,
        process_instance_id="c" * 32,
    )
    assert outcome.direction == "rollback" and outcome.detail_code == "rolled_back"
    assert live_case.control.get_request(live_case.request_id).phase == "rolled_back"
    live_opens = [flag for target, flag in events if str(live_db) in target]
    assert live_opens, "the resumed rollback must open the live database"
    assert all(live_opens), f"live database opened before the rollback intent existed: {events}"


@pytest.mark.parametrize("parked", ["empty", "non-empty"])
@pytest.mark.parametrize("number", [2, 3, 4])
def test_should_roll_back_after_death_directly_after_wal_rollback_rename(
    wal_case: SimpleNamespace, parked: str, number: int
) -> None:
    _ready(wal_case)
    layout = storage_module.build_layout(wal_case.config)
    active_db = layout.db.active
    if parked == "non-empty":
        main_before = active_db.read_bytes()
        writer = sqlite3.connect(str(active_db), isolation_level=None)
        try:
            writer.execute("PRAGMA journal_mode=WAL")
            writer.execute("PRAGMA wal_autocheckpoint=0")
            writer.execute("UPDATE project SET version='wal-sentinel' WHERE id=1")
            wal_bytes = Path(str(active_db) + "-wal").read_bytes()
            shm_bytes = Path(str(active_db) + "-shm").read_bytes()
        finally:
            writer.close()
        assert len(wal_bytes) > 0
        active_db.write_bytes(main_before)
        for suffix, data in (("-wal", wal_bytes), ("-shm", shm_bytes)):
            path = Path(str(active_db) + suffix)
            path.write_bytes(data)
            path.chmod(0o600)

    def first() -> None:
        _kill_after_switch()
        _apply(wal_case)

    assert _child(first) == 9

    def second() -> None:
        _identity("b")
        real_rename = storage_module.rename_durable
        seen = {"n": 0}

        def kill_after_rename(source, target, *args, **kwargs):
            real_rename(source, target, *args, **kwargs)
            seen["n"] += 1
            if seen["n"] == number:
                os._exit(9)

        storage_module.rename_durable = kill_after_rename
        resume_incomplete_recovery(
            _startup_context(wal_case.config),
            callbacks=wal_case.service._callbacks,
            process_instance_id="b" * 32,
        )

    assert _child(second) == 9
    _identity("c")
    outcome = resume_incomplete_recovery(
        _startup_context(wal_case.config),
        callbacks=wal_case.service._callbacks,
        process_instance_id="c" * 32,
    )
    assert outcome.direction == "rollback" and outcome.detail_code == "rolled_back"
    assert wal_case.control.get_request(wal_case.request_id).phase == "rolled_back"
    rows = read_sqlite(Path(wal_case.config.db_path), "SELECT COUNT(*) FROM agent_credential WHERE revoked=0")
    assert [tuple(row) for row in rows] == [(0,)]
    if parked == "non-empty":
        version = read_sqlite(Path(wal_case.config.db_path), "SELECT version FROM project WHERE id=1")
        assert version[0][0] == "wal-sentinel"


def test_should_refuse_wal_mode_source_at_review_without_publishing(tmp_path: Path, monkeypatch) -> None:
    with (
        _full_set_case(tmp_path / "wal", monkeypatch, source_statements=(("PRAGMA journal_mode=WAL", ()),)) as case,
        _binding(case),
    ):
        error = _expect(
            lambda: case.service.create_review(case.actor, **_selector(case)),
            SYSTEM_RECOVERY_INTEGRITY_FAILED,
            422,
        )
        assert error.detail == "恢复候选数据库日志模式不受支持"
        assert _attempt_states(case.config) == []
        _assert_nothing_published(case)
        stage_dir = Path(case.config.db_path).parent
        assert list(stage_dir.glob("*crf-recovery-stage*")) == []
    with _full_set_case(tmp_path / "delete", monkeypatch) as case, _binding(case):
        _assert_still_publishes(case)


@pytest.mark.parametrize(
    "variant",
    [
        "missing",
        "altered:format",
        "altered:request_id",
        "altered:plan_kind",
        "altered:plan_id",
        "altered:plan_sha256",
        "altered:state_digest",
        "altered:generation",
        "altered:created_at",
        "non_canonical",
        "extra_key",
        "old_main",
        "old_companion:-wal",
        "old_companion:-shm",
        "old_companion:-journal",
    ],
)
def test_should_not_open_database_for_unusable_rollback_intent(tmp_path: Path, monkeypatch, variant: str) -> None:
    config, _snapshot, session, control, service, request_id, _actor, _proof = _ready_service_case(
        tmp_path / "case", monkeypatch
    )
    try:
        layout = storage_module.build_layout(config)
        pair = service._load_plan_pair(request_id)
        plan = pair.rollback
        intent_path = Path(config.system_backup_root) / "recovery" / "plans" / f"intent-{request_id}-rollback.json"
        if variant != "missing":
            service._write_activation_intent(
                request_id, plan, pair.rollback_record, pair.rollback_record.binding_digest
            )
        if variant.startswith("altered:"):
            field = variant.partition(":")[2]
            document = json.loads(intent_path.read_text(encoding="utf-8"))
            document[field] = {"generation": "", "created_at": ""}.get(field, "0" * len(document[field]))
            intent_path.write_bytes(canonical_bytes(document))
        elif variant == "non_canonical":
            document = json.loads(intent_path.read_text(encoding="utf-8"))
            intent_path.write_bytes(json.dumps(document, indent=2, sort_keys=True).encode("utf-8"))
        elif variant == "extra_key":
            document = json.loads(intent_path.read_text(encoding="utf-8"))
            document["extra"] = 1
            intent_path.write_bytes(canonical_bytes(document))
        elif variant == "old_main":
            old_main = layout.db.artifact_path("old", request_id)
            old_main.write_bytes(b"synthetic-parked-old-main")
            old_main.chmod(0o600)
        elif variant.startswith("old_companion:"):
            old_companion = layout.db.artifact_path("old", request_id, companion=variant.partition(":")[2])
            old_companion.write_bytes(b"synthetic-parked-old-wal")
            old_companion.chmod(0o600)
        events: list[str] = []
        real_connect = sqlite3.connect

        def recording_connect(database, *args, **kwargs):
            events.append(os.fspath(database) if isinstance(database, (str, os.PathLike)) else str(database))
            return real_connect(database, *args, **kwargs)

        monkeypatch.setattr(recovery_service_module.sqlite3, "connect", recording_connect)
        assert service._active_matches_rollback_states(layout, plan) is False
        assert [target for target in events if str(layout.db.active) in target] == []
    finally:
        _close_case(session, control)


def test_should_open_database_when_valid_rollback_intent_exists_and_no_old_artifact_remains(
    tmp_path: Path, monkeypatch
) -> None:
    config, _snapshot, session, control, service, request_id, _actor, _proof = _ready_service_case(
        tmp_path, monkeypatch
    )
    try:
        layout = storage_module.build_layout(config)
        pair = service._load_plan_pair(request_id)
        plan = pair.rollback
        service._write_activation_intent(request_id, plan, pair.rollback_record, pair.rollback_record.binding_digest)
        apply_fixed_activation_plan(
            layout.db.active, plan, _revoke_hook, expected_plan_sha256=pair.rollback_record.plan_sha256
        )
        events: list[str] = []
        real_connect = sqlite3.connect

        def recording_connect(database, *args, **kwargs):
            events.append(os.fspath(database) if isinstance(database, (str, os.PathLike)) else str(database))
            return real_connect(database, *args, **kwargs)

        monkeypatch.setattr(recovery_service_module.sqlite3, "connect", recording_connect)
        assert service._active_matches_rollback_states(layout, plan) is True
        assert any(str(layout.db.active) in target for target in events)
    finally:
        _close_case(session, control)


@pytest.mark.parametrize("name", ["first plan", "second plan", "intent-{}-target.json", "switch-{}.json"])
def test_should_leave_no_partial_plan_file_after_death_while_writing_it(live_case: SimpleNamespace, name: str) -> None:
    plans = Path(live_case.config.system_backup_root) / "recovery" / "plans"
    plan_number = {"first plan": 1, "second plan": 2}.get(name)
    seen: list[Path] = []

    def match(path: Path) -> bool:
        if path.parent != plans:
            return False
        seen.append(path)
        # The two activation plans are the first files written here; their names are plan ids.
        return len(seen) == plan_number if plan_number else path.name == name.format(live_case.request_id)

    def first() -> None:
        _torn_immutable_file(match)
        _ready(live_case)
        _apply(live_case)

    assert _child(first) == 9
    complete = [path for path in plans.iterdir() if path.name != name.format(live_case.request_id)]
    assert len(complete) == len(list(plans.iterdir()))
    assert len(complete) == {"first plan": 0, "second plan": 1, "switch-{}.json": 2, "intent-{}-target.json": 3}[name]


def test_should_finish_rollback_committed_before_death_after_a_full_switch(live_case: SimpleNamespace) -> None:
    _ready(live_case)

    def first() -> None:
        _kill_after_switch()
        _apply(live_case)

    def second() -> None:
        _identity("b")
        real = recovery_service_module.apply_fixed_activation_plan

        def commit_then_die(*args, **kwargs):
            real(*args, **kwargs)
            os._exit(9)

        recovery_service_module.apply_fixed_activation_plan = commit_then_die
        resume_incomplete_recovery(
            _startup_context(live_case.config),
            callbacks=live_case.service._callbacks,
            process_instance_id="b" * 32,
        )

    assert _child(first) == 9
    assert _child(second) == 9
    assert _rollback_intent_path(live_case.config, live_case.request_id).is_file()
    _identity("c")
    outcome = resume_incomplete_recovery(
        _startup_context(live_case.config),
        callbacks=live_case.service._callbacks,
        process_instance_id="c" * 32,
    )
    assert outcome.direction == "rollback" and outcome.detail_code == "rolled_back"
    rows = read_sqlite(Path(live_case.config.db_path), "SELECT COUNT(*) FROM agent_credential WHERE revoked=0")
    assert [tuple(row) for row in rows] == [(0,)]


def test_should_write_protection_database_without_wal_mode(live_case: SimpleNamespace) -> None:
    """A review refuses a WAL-mode source, so a protection must never be one."""
    descriptor = live_case.service.create_pre_protection(live_case.request_id)
    layout = storage_module.build_layout(live_case.config)
    header = layout.db.artifact_path("protection", descriptor.protection_id).read_bytes()[:20]
    assert (header[18], header[19]) == (1, 1)
    live_header = layout.db.active.read_bytes()[:20]
    assert (live_header[18], live_header[19]) == ((2, 2) if live_case.mode == "wal" else (1, 1))


def test_should_refuse_target_plan_when_sqlite_keeps_an_on_disk_journal(
    live_case: SimpleNamespace, monkeypatch
) -> None:
    _ready(live_case)
    layout = storage_module.build_layout(live_case.config)
    stage_db = layout.db.artifact_path("stage", live_case.request_id)
    pair = live_case.service._load_plan_pair(live_case.request_id)
    before = stage_db.read_bytes()

    class KeepsJournal(sqlite3.Connection):
        def execute(self, sql, *args):
            return super().execute("PRAGMA journal_mode" if sql == "PRAGMA journal_mode=MEMORY" else sql, *args)

    real_connect = sqlite3.connect
    monkeypatch.setattr(
        sqlite3, "connect", lambda database, **kwargs: real_connect(database, **{**kwargs, "factory": KeepsJournal})
    )
    hook_calls: list[object] = []
    with pytest.raises(SystemRecoveryError) as caught:
        apply_fixed_activation_plan(
            stage_db, pair.target, hook_calls.append, expected_plan_sha256=pair.target_record.plan_sha256
        )
    assert caught.value.code == SYSTEM_RECOVERY_INTEGRITY_FAILED
    assert hook_calls == []
    assert stage_db.read_bytes() == before


@pytest.mark.parametrize("offset", [18, 19])
def test_should_refuse_source_header_before_sqlite_opens_the_copy(tmp_path: Path, monkeypatch, offset: int) -> None:
    with _full_set_case(tmp_path / "case", monkeypatch) as case, _binding(case):
        real_copy = verify_module.copy_file_verified

        def copy_with_wal_byte(source, target, **kwargs):
            result = real_copy(source, target, **kwargs)
            if Path(target).name == "candidate.sqlite3":
                with Path(target).open("r+b") as handle:
                    handle.seek(offset)
                    handle.write(b"\x02")
            return result

        opened: list[str] = []
        real_connect = sqlite3.connect

        def recording_connect(database, *args, **kwargs):
            opened.append(str(database))
            return real_connect(database, *args, **kwargs)

        monkeypatch.setattr(verify_module, "copy_file_verified", copy_with_wal_byte)
        monkeypatch.setattr(sqlite3, "connect", recording_connect)
        error = _expect(
            lambda: case.service.create_review(case.actor, **_selector(case)), SYSTEM_RECOVERY_INTEGRITY_FAILED, 422
        )
        assert error.detail == "恢复候选数据库日志模式不受支持"
        assert opened and not any("candidate.sqlite3" in name for name in opened)


def test_should_refuse_a_source_copy_that_cannot_be_read(tmp_path: Path, monkeypatch) -> None:
    with _full_set_case(tmp_path / "case", monkeypatch) as case, _binding(case):
        real_open = Path.open

        def refuse_candidate(self: Path, mode: str = "r", *args, **kwargs):
            if self.name == "candidate.sqlite3" and mode == "rb":
                raise OSError(5, "synthetic read failure")
            return real_open(self, mode, *args, **kwargs)

        with monkeypatch.context() as patch:
            patch.setattr(Path, "open", refuse_candidate)
            error = _expect(
                lambda: case.service.create_review(case.actor, **_selector(case)), SYSTEM_RECOVERY_INTEGRITY_FAILED, 422
            )
        assert error.detail == "恢复候选数据库不可读取"
        _assert_nothing_published(case)
        _assert_still_publishes(case)
