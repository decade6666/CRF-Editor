"""C8 refusal and failure branches of the whole-system restore service.

Real SQLite files, real directories and real service objects in ``tmp_path`` only;
no real paths, credentials, services, ports or databases are touched.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import src.services.system_recovery_rollback_proof as proof_module
import src.services.system_recovery_service as service_module
from src.services.design_revision_service import build_activation_plans
from src.services.system_recovery_bootstrap import StartupRecoveryContext
from src.services.system_recovery_control import SystemRecoveryControl
from src.services.system_recovery_errors import (
    SYSTEM_RECOVERY_BLOCKED,
    SYSTEM_RECOVERY_GENERATION_MISMATCH,
    SYSTEM_RECOVERY_INTEGRITY_FAILED,
    SYSTEM_RECOVERY_NOT_FOUND,
    SYSTEM_RECOVERY_OUTCOME_UNKNOWN,
    SYSTEM_RECOVERY_STALE_STATE,
    SYSTEM_RECOVERY_STORAGE_INVALID,
    SystemRecoveryError,
    outcome_unknown,
)
from src.services.system_recovery_generation import inspect_installation, marker_path
from src.services.system_recovery_service import (
    RecoveryReadinessProof,
    RecoverySecurityCallbacks,
    SystemRecoveryService,
    resume_incomplete_recovery,
)
from src.services.system_recovery_storage import WorkGuard, build_layout, ensure_private_dir
from src.services.system_recovery_types import (
    ActivationPlanDescriptor,
    canonical_bytes,
    plan_descriptor_digest,
)
from tests.recovery_control_helpers import direct_control_connect
from tests.recovery_storage_helpers import make_config, seed_business_database
from tests.test_system_recovery_crash_files import _apply, _ready
from tests.test_system_recovery_switch import (
    _close_case,
    _prepare_service_case,
    _readiness_hook,
    _revoke_hook,
)

pytestmark = pytest.mark.integration


# --- helpers ---------------------------------------------------------------


@contextmanager
def _prepared(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str = "case") -> Iterator[SimpleNamespace]:
    built = _prepare_service_case(tmp_path / name, monkeypatch)
    config, _current, _source, snapshot, session, control, service, request_id, actor, proof = built
    case = SimpleNamespace(
        config=config,
        live=Path(config.db_path),
        snapshot=snapshot,
        session=session,
        control=control,
        service=service,
        request_id=request_id,
        actor=actor,
        proof=proof,
    )
    try:
        yield case
    finally:
        _close_case(session, control)


@contextmanager
def _ready_case(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str = "case") -> Iterator[SimpleNamespace]:
    with _prepared(tmp_path, monkeypatch, name) as case:
        _ready(case)
        yield case


@contextmanager
def _completed_case(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str = "case") -> Iterator[SimpleNamespace]:
    with _ready_case(tmp_path, monkeypatch, name) as case:
        outcome = _apply(case)
        assert outcome.phase == "completed"
        yield case


@contextmanager
def _rolled_back_case(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str = "case") -> Iterator[SimpleNamespace]:
    with _ready_case(tmp_path, monkeypatch, name) as case:

        def target_readiness_fails(context: Any) -> RecoveryReadinessProof:
            if context.direction == "target":
                raise RuntimeError("synthetic target readiness failure")
            return _readiness_hook(context)

        callbacks = RecoverySecurityCallbacks(
            soft_revoke_agent_credentials=_revoke_hook,
            verify_admin_readiness=target_readiness_fails,
        )
        service = _fresh_service(case, callbacks)
        outcome = service.apply_recovery(case.request_id, previous_admin=case.actor, target_admin_proof=case.proof)
        assert outcome.phase == "rolled_back"
        case.service = service
        yield case


def _fresh_service(case: SimpleNamespace, callbacks: Any = None) -> SystemRecoveryService:
    return SystemRecoveryService(
        case.config,
        session=case.session,
        control=case.control,
        callbacks=callbacks or case.service._callbacks,
    )


def _control_exec(config: Any, statements: list[tuple[str, tuple[Any, ...]]], *, ignore_checks: bool = False) -> None:
    connection = direct_control_connect(config)
    try:
        if ignore_checks:
            connection.execute("PRAGMA ignore_check_constraints = ON")
        for sql, params in statements:
            connection.execute(sql, params)
    finally:
        connection.close()


def _control_rows(config: Any, sql: str, params: tuple[Any, ...] = ()) -> list[sqlite3.Row]:
    connection = direct_control_connect(config)
    try:
        return connection.execute(sql, params).fetchall()
    finally:
        connection.close()


def _db_exec(path: Path, sql: str, params: tuple[Any, ...] = (), *, ignore_checks: bool = False) -> None:
    connection = sqlite3.connect(str(path), isolation_level=None)
    try:
        if ignore_checks:
            connection.execute("PRAGMA ignore_check_constraints = ON")
        connection.execute(sql, params)
    finally:
        connection.close()


def _plans_dir(config: Any) -> Path:
    return ensure_private_dir(Path(config.system_backup_root) / "recovery" / "plans")


def _sidecar_path(config: Any, request_id: str, name: str) -> Path:
    return _plans_dir(config) / name


def _write_private(path: Path, data: bytes) -> None:
    path.write_bytes(data)
    os.chmod(path, 0o600)


def _protection_manifest(config: Any, request_id: str) -> tuple[Path, dict[str, Any]]:
    directory = Path(config.system_backup_root) / "recovery" / "protection"
    for path in sorted(directory.glob("*.json")):
        value = json.loads(path.read_text(encoding="utf-8"))
        if value.get("request_id") == request_id:
            return path, value
    raise AssertionError("protection manifest not found")


def _write_protection_manifest(path: Path, value: dict[str, Any]) -> None:
    _write_private(path, canonical_bytes(value))


def _read_marker(config: Any) -> dict[str, Any]:
    return json.loads(marker_path(config).read_text(encoding="utf-8"))


def _write_marker(config: Any, value: dict[str, Any]) -> None:
    _write_private(marker_path(config), canonical_bytes(value))


def _receipt_path(config: Any, request_id: str, outcome: str) -> Path:
    return Path(config.system_backup_root) / "recovery" / "receipts" / f"{request_id}-{outcome}.json"


def _rewrite_receipt(path: Path, mutate: Callable[[dict[str, Any]], None]) -> None:
    value = json.loads(path.read_text(encoding="utf-8"))
    mutate(value)
    _write_private(path, canonical_bytes(value))


def _expect(call: Callable[[], Any], code: str, status: int, detail: str | None = None) -> SystemRecoveryError:
    with pytest.raises(SystemRecoveryError) as caught:
        call()
    assert caught.value.code == code, (caught.value.code, caught.value.detail)
    assert caught.value.status == status, (caught.value.status, caught.value.detail)
    if detail is not None:
        assert detail in caught.value.detail, caught.value.detail
    return caught.value


def _design_states(db_path: Path) -> dict[int, tuple[str, int]]:
    connection = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        rows = connection.execute("SELECT project_id, incarnation, revision FROM project_design_state").fetchall()
    finally:
        connection.close()
    return {int(pid): (str(incarnation), int(revision)) for pid, incarnation, revision in rows}


def _tamper_manifest_provenance(config: Any, request_id: str, **changes: Any) -> Path:
    path, manifest = _protection_manifest(config, request_id)
    manifest["provenance"].update(changes)
    _write_protection_manifest(path, manifest)
    return path


def _tamper_generation(config: Any, **changes: Any) -> None:
    columns = ", ".join(f"{name} = ?" for name in changes)
    _control_exec(config, [(f"UPDATE recovery_generation SET {columns} WHERE id = 1", tuple(changes.values()))])


def _resume(config: Any, callbacks: Any, *, process_instance_id: str | None = None) -> Any:
    inspection = inspect_installation(config)
    context = StartupRecoveryContext(config=config, inspection=inspection, maintenance_status="recovery_in_progress")
    return resume_incomplete_recovery(context, callbacks=callbacks, process_instance_id=process_instance_id)


# --- storage and sidecar validation ----------------------------------------


@pytest.mark.parametrize("kind", ["wrong-mode", "symlink"])
def test_sidecar_plans_directory_must_stay_private(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str) -> None:
    with _ready_case(tmp_path, monkeypatch) as case:
        plans = _plans_dir(case.config)
        if kind == "wrong-mode":
            os.chmod(plans, 0o755)
        else:
            moved = plans.with_name("plans-real")
            plans.rename(moved)
            plans.symlink_to(moved)
        try:
            error = _expect(
                lambda: case.service.check_before_fence(case.request_id, previous_admin=case.actor),
                SYSTEM_RECOVERY_STORAGE_INVALID,
                500,
                "恢复辅助目录不可安全访问",
            )
            assert error.detail
            assert case.control.get_request(case.request_id).phase == "staged_verified"
        finally:
            if kind == "wrong-mode":
                os.chmod(plans, 0o700)
            else:
                plans.unlink()
                plans.with_name("plans-real").rename(plans)
        # Restoring the private directory lets the same valid request continue.
        assert case.service.check_before_fence(case.request_id, previous_admin=case.actor) is None


def test_apply_recovery_should_refuse_symlinked_database_companion(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _ready_case(tmp_path, monkeypatch) as case:
        companion = Path(f"{case.live}-wal")
        target = tmp_path / "synthetic-wal-target"
        target.write_bytes(b"synthetic-wal")
        companion.symlink_to(target)
        before = case.live.read_bytes()
        _expect(
            lambda: _apply(case),
            SYSTEM_RECOVERY_INTEGRITY_FAILED,
            422,
            "数据库伴随文件不合法",
        )
        assert case.live.read_bytes() == before
        assert companion.is_symlink()
        assert case.control.get_request(case.request_id).phase == "staged_verified"
        assert case.control.list_switch_intents(case.request_id) == ()
        layout = build_layout(case.config)
        assert not os.path.lexists(layout.db.artifact_path("old", case.request_id))


@pytest.mark.parametrize("artifact", ["stage_db", "stage_logos"])
def test_fresh_service_should_refuse_non_regular_stage_artifacts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, artifact: str
) -> None:
    with _ready_case(tmp_path, monkeypatch) as case:
        layout = build_layout(case.config)
        if artifact == "stage_db":
            stage = layout.db.artifact_path("stage", case.request_id)
            moved = stage.with_name(stage.name + "-moved")
            stage.rename(moved)
            stage.symlink_to(moved)
            detail = "暂存数据库缺失"
        else:
            stage = layout.spec("logos").artifact_path("stage", case.request_id)
            moved = stage.with_name(stage.name + "-moved")
            stage.rename(moved)
            stage.symlink_to(moved)
            detail = "暂存命名空间目录缺失"
        before = case.live.read_bytes()
        fresh = _fresh_service(case)
        _expect(
            lambda: fresh.apply_recovery(case.request_id, previous_admin=case.actor, target_admin_proof=case.proof),
            SYSTEM_RECOVERY_INTEGRITY_FAILED,
            422,
            detail,
        )
        assert case.live.read_bytes() == before
        assert case.control.get_request(case.request_id).phase == "staged_verified"
        assert case.control.list_switch_intents(case.request_id) == ()


def test_live_database_sizing_should_refuse_unreadable_companion(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _prepared(tmp_path, monkeypatch) as case:
        real_lstat = os.lstat

        def lstat(path: Any, *args: Any, **kwargs: Any) -> os.stat_result:
            if str(path).endswith("-shm"):
                raise PermissionError("synthetic companion permission error")
            return real_lstat(path, *args, **kwargs)

        monkeypatch.setattr(service_module.os, "lstat", lstat)
        _expect(
            lambda: case.service.create_pre_protection(case.request_id),
            SYSTEM_RECOVERY_STORAGE_INVALID,
            500,
            "恢复路径不可访问",
        )
        assert case.control.get_protection_artifact(case.request_id) is None
        assert case.control.get_request(case.request_id).phase == "quiescent"


def test_prepare_plans_should_refuse_missing_design_state_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _prepared(tmp_path, monkeypatch) as case:
        case.service.create_pre_protection(case.request_id)
        case.service.stage_target(case.request_id)
        layout = build_layout(case.config)
        stage = layout.db.artifact_path("stage", case.request_id)
        stage.unlink()
        _expect(
            lambda: case.service.prepare_activation_plans(case.request_id),
            SYSTEM_RECOVERY_INTEGRITY_FAILED,
            422,
            "设计状态数据库不可读取",
        )
        assert case.control.get_request(case.request_id).phase == "staged_verified"
        assert case.control.list_activation_plans(case.request_id) == ()


def test_prepare_plans_should_refuse_unreadable_design_state_query(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _prepared(tmp_path, monkeypatch) as case:
        case.service.create_pre_protection(case.request_id)
        case.service.stage_target(case.request_id)
        layout = build_layout(case.config)
        stage = layout.db.artifact_path("stage", case.request_id)
        _db_exec(stage, "ALTER TABLE project_design_state RENAME TO synthetic_state")
        _expect(
            lambda: case.service.prepare_activation_plans(case.request_id),
            SYSTEM_RECOVERY_INTEGRITY_FAILED,
            422,
            "设计状态数据库不可读取",
        )
        assert case.control.get_request(case.request_id).phase == "staged_verified"


@pytest.mark.parametrize(
    ("column", "value", "detail"),
    [
        ("incarnation", "'short'", "项目在线设计状态损坏"),
        ("revision", "'not-an-int'", "项目在线设计修订号损坏"),
    ],
)
def test_prepare_plans_should_refuse_corrupt_design_state_rows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, column: str, value: str, detail: str
) -> None:
    with _prepared(tmp_path, monkeypatch) as case:
        case.service.create_pre_protection(case.request_id)
        case.service.stage_target(case.request_id)
        layout = build_layout(case.config)
        stage = layout.db.artifact_path("stage", case.request_id)
        _db_exec(stage, f"UPDATE project_design_state SET {column} = {value}", ignore_checks=True)
        _expect(
            lambda: case.service.prepare_activation_plans(case.request_id),
            SYSTEM_RECOVERY_INTEGRITY_FAILED,
            422,
            detail,
        )
        assert case.control.list_activation_plans(case.request_id) == ()


def test_create_review_should_translate_sqlite_failure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tests import test_system_recovery_review_creation as reviews

    with reviews._full_set_case(tmp_path, monkeypatch) as case, reviews._binding(case):

        def fail(*_args: Any, **_kwargs: Any) -> Any:
            raise sqlite3.OperationalError("synthetic disk I/O error")

        monkeypatch.setattr(SystemRecoveryControl, "publish_review", fail)
        _expect(
            lambda: case.service.create_review(case.actor, **reviews._selector(case)),
            SYSTEM_RECOVERY_STORAGE_INVALID,
            500,
            "恢复预览数据库不可读取",
        )
        assert reviews._review_rows(case.config) == []
        assert not service_module._REVIEW_LOCK.locked()


def test_review_size_hints_should_stay_bounded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tests import test_system_recovery_review_creation as reviews

    with reviews._full_set_case(tmp_path, monkeypatch) as case, reviews._binding(case):
        case.session._recovery_sizes = {f"{index:064x}": None for index in range(service_module.MAX_GLOBAL_REVIEWS)}
        oldest = next(iter(case.session._recovery_sizes))
        created = case.service.create_review(case.actor, **reviews._selector(case))
        assert created.publication.review.review_id
        assert len(case.session._recovery_sizes) == service_module.MAX_GLOBAL_REVIEWS
        assert oldest not in case.session._recovery_sizes
        assert case.digest in case.session._recovery_sizes


# --- activation plans, staging and switch-plan sidecars --------------------


def _update_plan_record(config: Any, request_id: str, kind: str, **fields: Any) -> None:
    columns = ", ".join(f"{name} = ?" for name in fields)
    _control_exec(
        config,
        [
            (
                f"UPDATE recovery_plan SET {columns} WHERE request_id = ? AND plan_kind = ?",
                (*fields.values(), request_id, kind),
            )
        ],
    )


def _plan_record(case: SimpleNamespace, kind: str) -> Any:
    records = {record.plan_kind: record for record in case.control.list_activation_plans(case.request_id)}
    return records[kind]


def _descriptor_digest(kind: str, plan_id: str, sha: str, length: int, binding: str) -> str:
    return plan_descriptor_digest(
        ActivationPlanDescriptor(
            plan_kind=kind,
            plan_id=plan_id,
            plan_sha256=sha,
            byte_length=length,
            binding_digest=binding,
        )
    )


@pytest.mark.parametrize(
    ("tamper", "detail"),
    [
        ("kind", "激活计划方向不完整"),
        ("length", "激活计划记录字段不合法"),
        ("descriptor", "激活计划描述摘要不一致"),
    ],
)
def test_check_before_fence_should_refuse_tampered_plan_records(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, tamper: str, detail: str
) -> None:
    with _ready_case(tmp_path, monkeypatch) as case:
        before = case.live.read_bytes()
        if tamper == "kind":
            _control_exec(
                case.config,
                [("UPDATE recovery_plan SET plan_kind = 'other' WHERE plan_kind = 'rollback'", ())],
                ignore_checks=True,
            )
        elif tamper == "length":
            _update_plan_record(case.config, case.request_id, "target", byte_length=0)
        else:
            _update_plan_record(case.config, case.request_id, "target", descriptor_sha256="0" * 64)
        _expect(
            lambda: case.service.check_before_fence(case.request_id, previous_admin=case.actor),
            SYSTEM_RECOVERY_INTEGRITY_FAILED,
            422,
            detail,
        )
        assert case.live.read_bytes() == before
        assert case.control.get_request(case.request_id).phase == "staged_verified"


@pytest.mark.parametrize(
    ("tamper", "detail"),
    [
        ("unparsable", "激活计划无法解析"),
        ("mismatched", "激活计划与记录不一致"),
        ("binding", "激活计划绑定与恢复请求不一致"),
    ],
)
def test_check_before_fence_should_refuse_tampered_plan_sidecars(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, tamper: str, detail: str
) -> None:
    with _ready_case(tmp_path, monkeypatch) as case:
        before = case.live.read_bytes()
        target = _plan_record(case, "target")
        rollback = _plan_record(case, "rollback")
        if tamper == "unparsable":
            payload = b"not-json"
            _write_private(_plans_dir(case.config) / f"{target.plan_id}.json", payload)
            sha = hashlib.sha256(payload).hexdigest()
            _update_plan_record(
                case.config,
                case.request_id,
                "target",
                plan_sha256=sha,
                byte_length=len(payload),
                descriptor_sha256=_descriptor_digest(
                    "target", target.plan_id, sha, len(payload), target.binding_digest
                ),
            )
        elif tamper == "mismatched":
            payload = (_plans_dir(case.config) / f"{target.plan_id}.json").read_bytes()
            _write_private(_plans_dir(case.config) / f"{rollback.plan_id}.json", payload)
            sha = hashlib.sha256(payload).hexdigest()
            _update_plan_record(
                case.config,
                case.request_id,
                "rollback",
                plan_sha256=sha,
                byte_length=len(payload),
                descriptor_sha256=_descriptor_digest(
                    "rollback", rollback.plan_id, sha, len(payload), rollback.binding_digest
                ),
            )
        else:
            layout = build_layout(case.config)
            artifact = case.control.get_protection_artifact(case.request_id)
            assert artifact is not None
            pre_states = _design_states(layout.db.artifact_path("protection", artifact.protection_id))
            target_states = _design_states(layout.db.artifact_path("stage", case.request_id))
            binding = "0" * 64
            new_target, new_rollback = build_activation_plans(
                case.request_id, pre_states, target_states, binding_digest=binding
            )
            for plan, record in ((new_target, target), (new_rollback, rollback)):
                payload = plan.to_bytes()
                _write_private(_plans_dir(case.config) / f"{plan.plan_id}.json", payload)
                _update_plan_record(
                    case.config,
                    case.request_id,
                    plan.plan_kind,
                    plan_id=plan.plan_id,
                    plan_sha256=plan.sha256,
                    byte_length=len(payload),
                    binding_digest=binding,
                    descriptor_sha256=_descriptor_digest(
                        plan.plan_kind, plan.plan_id, plan.sha256, len(payload), binding
                    ),
                )
        _expect(
            lambda: case.service.check_before_fence(case.request_id, previous_admin=case.actor),
            SYSTEM_RECOVERY_INTEGRITY_FAILED,
            422,
            detail,
        )
        assert case.live.read_bytes() == before
        assert case.control.get_request(case.request_id).phase == "staged_verified"


def test_prepare_activation_plans_should_refuse_partial_plan_records(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _ready_case(tmp_path, monkeypatch) as case:
        before = case.live.read_bytes()
        _control_exec(
            case.config,
            [("DELETE FROM recovery_plan WHERE request_id = ? AND plan_kind = 'rollback'", (case.request_id,))],
        )
        _expect(
            lambda: case.service.prepare_activation_plans(case.request_id),
            SYSTEM_RECOVERY_STALE_STATE,
            409,
            "激活计划记录不完整",
        )
        assert [record.plan_kind for record in case.control.list_activation_plans(case.request_id)] == ["target"]
        assert case.live.read_bytes() == before
        assert case.control.get_request(case.request_id).phase == "staged_verified"


def test_prepare_activation_plans_should_refuse_out_of_range_revision(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _prepared(tmp_path, monkeypatch) as case:
        case.service.create_pre_protection(case.request_id)
        case.service.stage_target(case.request_id)
        layout = build_layout(case.config)
        stage = layout.db.artifact_path("stage", case.request_id)
        _db_exec(stage, "UPDATE project_design_state SET revision = ?", ((1 << 63) - 1,))
        before = case.live.read_bytes()
        _expect(
            lambda: case.service.prepare_activation_plans(case.request_id),
            SYSTEM_RECOVERY_INTEGRITY_FAILED,
            422,
            "无法生成合法激活计划",
        )
        assert case.control.list_activation_plans(case.request_id) == ()
        assert case.live.read_bytes() == before
        assert case.control.get_request(case.request_id).phase == "staged_verified"


@pytest.mark.parametrize("artifact", ["stage_db", "stage_logos"])
def test_stage_target_should_refuse_existing_stage_artifacts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, artifact: str
) -> None:
    with _prepared(tmp_path, monkeypatch) as case:
        case.service.create_pre_protection(case.request_id)
        layout = build_layout(case.config)
        before = case.live.read_bytes()
        if artifact == "stage_db":
            path = layout.db.artifact_path("stage", case.request_id)
            _write_private(path, b"synthetic-stage-placeholder")
            sentinel = path.read_bytes()
        else:
            path = layout.spec("logos").artifact_path("stage", case.request_id)
            path.mkdir(mode=0o700)
            sentinel = None
        _expect(
            lambda: case.service.stage_target(case.request_id),
            SYSTEM_RECOVERY_STALE_STATE,
            409,
            "目标暂存产物已存在",
        )
        assert case.control.get_request(case.request_id).phase == "protection_verified"
        assert case.live.read_bytes() == before
        assert case.control.list_activation_plans(case.request_id) == ()
        if sentinel is not None:
            assert path.read_bytes() == sentinel
        else:
            assert path.is_dir()


def test_stage_target_should_refuse_preexisting_stage_companion(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _prepared(tmp_path, monkeypatch) as case:
        case.service.create_pre_protection(case.request_id)
        layout = build_layout(case.config)
        companion = layout.db.artifact_path("stage", case.request_id, companion="-wal")
        _write_private(companion, b"")
        before = case.live.read_bytes()
        _expect(
            lambda: case.service.stage_target(case.request_id),
            SYSTEM_RECOVERY_INTEGRITY_FAILED,
            422,
            "暂存数据库包含不允许的伴随文件",
        )
        assert companion.exists() and companion.read_bytes() == b""
        assert case.live.read_bytes() == before
        assert case.control.get_request(case.request_id).phase == "protection_verified"
        assert case.control.list_activation_plans(case.request_id) == ()


def test_fresh_service_should_refuse_stage_companion_on_disk(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with _ready_case(tmp_path, monkeypatch) as case:
        layout = build_layout(case.config)
        companion = layout.db.artifact_path("stage", case.request_id, companion="-wal")
        _write_private(companion, b"")
        before = case.live.read_bytes()
        fresh = _fresh_service(case)
        _expect(
            lambda: fresh.apply_recovery(case.request_id, previous_admin=case.actor, target_admin_proof=case.proof),
            SYSTEM_RECOVERY_INTEGRITY_FAILED,
            422,
            "暂存数据库包含不允许的伴随文件",
        )
        assert case.live.read_bytes() == before
        assert case.control.get_request(case.request_id).phase == "staged_verified"
        assert case.control.list_switch_intents(case.request_id) == ()
        assert case.control.list_attempts(case.request_id) == ()
        assert _read_marker(case.config)["fence_counter"] == case.snapshot.counter


@pytest.mark.parametrize(
    ("payload", "detail"),
    [
        (b"not-json", "切换前态清单损坏"),
        (b'{"a": 1}', "切换前态清单不是规范编码"),
        (canonical_bytes({}), "切换前态清单与当前前态不一致"),
    ],
    ids=["garbage", "noncanonical", "mismatch"],
)
def test_apply_recovery_should_refuse_tampered_switch_plan_sidecar(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, payload: bytes, detail: str
) -> None:
    with _ready_case(tmp_path, monkeypatch) as case:
        path = _sidecar_path(case.config, case.request_id, f"switch-{case.request_id}.json")
        _write_private(path, payload)
        before = case.live.read_bytes()
        _expect(
            lambda: _apply(case),
            SYSTEM_RECOVERY_INTEGRITY_FAILED,
            422,
            detail,
        )
        assert case.live.read_bytes() == before
        assert case.control.get_request(case.request_id).phase == "staged_verified"
        assert _read_marker(case.config)["fence_counter"] == case.snapshot.counter
        assert case.control.list_attempts(case.request_id) == ()
        pairs = case.control.list_retained_pairs().items
        assert [(item.request_id, item.state) for item in pairs] == [(case.request_id, "incomplete")]
        assert path.read_bytes() == payload


def test_retry_after_pre_fence_refusal_should_reuse_switch_plan_sidecar(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _ready_case(tmp_path, monkeypatch) as case:
        path = _sidecar_path(case.config, case.request_id, f"switch-{case.request_id}.json")
        before = case.live.read_bytes()

        def refuse_fence() -> None:
            raise RuntimeError("synthetic stop before the fence")

        with pytest.raises(RuntimeError, match="synthetic stop before the fence"):
            case.service.apply_recovery(
                case.request_id,
                previous_admin=case.actor,
                target_admin_proof=case.proof,
                enter_fence=refuse_fence,
            )
        assert path.is_file()
        assert case.live.read_bytes() == before
        assert case.control.get_request(case.request_id).phase == "staged_verified"
        assert _read_marker(case.config)["fence_counter"] == case.snapshot.counter
        assert _apply(case).phase == "completed"
        assert case.control.get_request(case.request_id).phase == "completed"


def test_apply_recovery_should_refuse_corrupt_activation_intent_and_roll_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _ready_case(tmp_path, monkeypatch) as case:
        path = _sidecar_path(case.config, case.request_id, f"intent-{case.request_id}-target.json")
        _write_private(path, b"not-json")
        before = _project_rows(case.live)
        outcome = _apply(case)
        assert outcome.phase == "rolled_back"
        assert case.control.get_request(case.request_id).phase == "rolled_back"
        assert _project_rows(case.live) == before
        attempts = case.control.list_attempts(case.request_id)
        assert [(item.attempt_no, item.status) for item in attempts] == [(1, "verified")]
        assert path.read_bytes() == b"not-json"
        receipt = json.loads(_receipt_path(case.config, case.request_id, "rolled_back").read_text(encoding="utf-8"))
        assert (receipt["authority"], receipt["control_phase"]) == ("authoritative", "rolled_back")


def _project_rows(live: Path) -> list[tuple[Any, ...]]:
    connection = sqlite3.connect(f"file:{live}?mode=ro", uri=True)
    try:
        return connection.execute("SELECT id, name, owner_id FROM project ORDER BY id").fetchall()
    finally:
        connection.close()


# --- readiness callbacks, revocation and post-fence rollback failures -----


def test_rollback_should_remove_new_namespace_when_previous_directory_was_absent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _ready_case(tmp_path, monkeypatch) as case:
        layout = build_layout(case.config)
        active_org = layout.spec("organization_logos").active
        active_org.rename(active_org.with_name("organization-logos-absent"))

        def target_fails(context: Any) -> RecoveryReadinessProof:
            if context.direction == "target":
                raise RuntimeError("synthetic target readiness failure")
            return _readiness_hook(context)

        callbacks = RecoverySecurityCallbacks(
            soft_revoke_agent_credentials=_revoke_hook,
            verify_admin_readiness=target_fails,
        )
        service = _fresh_service(case, callbacks)
        before = _project_rows(case.live)
        outcome = service.apply_recovery(case.request_id, previous_admin=case.actor, target_admin_proof=case.proof)
        assert outcome.phase == "rolled_back"
        assert case.control.get_request(case.request_id).phase == "rolled_back"
        assert _project_rows(case.live) == before
        assert not active_org.exists()
        assert layout.spec("organization_logos").artifact_path("stage", case.request_id).is_dir()


@pytest.mark.parametrize(
    ("kind", "detail"),
    [
        ("not-proof", "管理员就绪证明不可确认"),
        ("wrong-principal", "管理员就绪证明与激活方向不一致"),
    ],
)
def test_rollback_should_refuse_untrusted_readiness_proof(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str, detail: str
) -> None:
    with _ready_case(tmp_path, monkeypatch) as case:

        def bad_readiness(context: Any) -> Any:
            if kind == "not-proof":
                return object()
            principal = context.proof_metadata.target_user_id if context.proof_metadata else 1
            return RecoveryReadinessProof(
                direction=context.direction,
                verified=True,
                binding_digest=context.binding_digest,
                state_digest=context.state_digest,
                principal_user_id=principal + 1,
            )

        callbacks = RecoverySecurityCallbacks(
            soft_revoke_agent_credentials=_revoke_hook,
            verify_admin_readiness=bad_readiness,
        )
        service = _fresh_service(case, callbacks)
        before = _project_rows(case.live)
        _expect(
            lambda: service.apply_recovery(case.request_id, previous_admin=case.actor, target_admin_proof=case.proof),
            SYSTEM_RECOVERY_INTEGRITY_FAILED,
            422,
            detail,
        )
        assert _project_rows(case.live) == before
        assert case.control.get_request(case.request_id).phase == "rolling_back"
        attempts = case.control.list_attempts(case.request_id)
        assert [(item.attempt_no, item.status) for item in attempts] == [(1, "failed")]


def test_target_with_unrevoked_credentials_after_switch_should_roll_back_and_finish(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _ready_case(tmp_path, monkeypatch) as case:
        real_switch = SystemRecoveryService._switch_resources

        def unrevoke_after_switch(self: Any, *args: Any, **kwargs: Any) -> None:
            real_switch(self, *args, **kwargs)
            _db_exec(case.live, "UPDATE agent_credential SET revoked = 0")

        monkeypatch.setattr(SystemRecoveryService, "_switch_resources", unrevoke_after_switch)
        _expect(
            lambda: _apply(case),
            SYSTEM_RECOVERY_INTEGRITY_FAILED,
            422,
            "当前数据库身份与切换记录不一致",
        )
        assert _unrevoked(case.live) == 1
        assert case.control.get_request(case.request_id).phase == "rolling_back"
        attempts = case.control.list_attempts(case.request_id)
        assert [(item.attempt_no, item.status, item.detail_code) for item in attempts] == [
            (1, "failed", "rollback_failed")
        ]
        layout = build_layout(case.config)
        assert layout.db.artifact_path("old", case.request_id).is_file()


def test_rollback_with_unrevoked_credentials_after_plan_should_fail_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _ready_case(tmp_path, monkeypatch) as case:

        def target_fails(context: Any) -> RecoveryReadinessProof:
            if context.direction == "target":
                raise RuntimeError("synthetic target readiness failure")
            return _readiness_hook(context)

        real_plan = service_module.apply_fixed_activation_plan

        def unrevoke_after_rollback_plan(path: Any, plan: Any, hook: Any, *, expected_plan_sha256: str) -> Any:
            result = real_plan(path, plan, hook, expected_plan_sha256=expected_plan_sha256)
            if plan.plan_kind == "rollback":
                _db_exec(Path(path), "UPDATE agent_credential SET revoked = 0")
            return result

        callbacks = RecoverySecurityCallbacks(
            soft_revoke_agent_credentials=_revoke_hook,
            verify_admin_readiness=target_fails,
        )
        service = _fresh_service(case, callbacks)
        monkeypatch.setattr(service_module, "apply_fixed_activation_plan", unrevoke_after_rollback_plan)
        before = _project_rows(case.live)
        _expect(
            lambda: service.apply_recovery(case.request_id, previous_admin=case.actor, target_admin_proof=case.proof),
            SYSTEM_RECOVERY_INTEGRITY_FAILED,
            422,
            "回滚后仍有未撤销 Agent 凭据",
        )
        assert _project_rows(case.live) == before
        assert case.control.get_request(case.request_id).phase == "rolling_back"
        attempts = case.control.list_attempts(case.request_id)
        assert [(item.attempt_no, item.status, item.detail_code) for item in attempts] == [
            (1, "failed", "rollback_failed")
        ]
        assert _unrevoked(case.live) == 1


def _unrevoked(live: Path) -> int:
    connection = sqlite3.connect(f"file:{live}?mode=ro", uri=True)
    try:
        return int(connection.execute("SELECT COUNT(*) FROM agent_credential WHERE revoked = 0").fetchone()[0])
    finally:
        connection.close()


def test_apply_recovery_should_roll_back_when_target_plan_application_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.services.design_revision_service import ActivationPlanError

    with _ready_case(tmp_path, monkeypatch) as case:
        real = service_module.apply_fixed_activation_plan

        def fail_target(path: Any, plan: Any, hook: Any, *, expected_plan_sha256: str) -> Any:
            if plan.plan_kind == "target":
                raise ActivationPlanError("synthetic target plan failure")
            return real(path, plan, hook, expected_plan_sha256=expected_plan_sha256)

        monkeypatch.setattr(service_module, "apply_fixed_activation_plan", fail_target)
        before = _project_rows(case.live)
        outcome = _apply(case)
        assert outcome.phase == "rolled_back"
        assert case.control.get_request(case.request_id).phase == "rolled_back"
        assert _project_rows(case.live) == before
        attempts = case.control.list_attempts(case.request_id)
        assert [(item.attempt_no, item.status) for item in attempts] == [(1, "verified")]


def test_rollback_should_refuse_rollback_plan_application_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.services.design_revision_service import ActivationPlanError
    from src.services.system_recovery_errors import SYSTEM_RECOVERY_BUSY

    with _ready_case(tmp_path, monkeypatch) as case:
        real_transition = case.control.transition_request

        def fail_completion(request_id: str, *, to_phase: str) -> Any:
            if to_phase == "completed":
                raise SystemRecoveryError(SYSTEM_RECOVERY_BUSY, "synthetic completion write fault", 409)
            return real_transition(request_id, to_phase=to_phase)

        real_plan = service_module.apply_fixed_activation_plan

        def fail_rollback(path: Any, plan: Any, hook: Any, *, expected_plan_sha256: str) -> Any:
            if plan.plan_kind == "rollback":
                raise ActivationPlanError("synthetic rollback plan failure")
            return real_plan(path, plan, hook, expected_plan_sha256=expected_plan_sha256)

        monkeypatch.setattr(case.control, "transition_request", fail_completion)
        monkeypatch.setattr(service_module, "apply_fixed_activation_plan", fail_rollback)
        before = _project_rows(case.live)
        _expect(
            lambda: _apply(case),
            SYSTEM_RECOVERY_INTEGRITY_FAILED,
            422,
            "回滚激活计划应用失败",
        )
        assert _project_rows(case.live) == before
        assert case.control.get_request(case.request_id).phase == "rolling_back"
        attempts = case.control.list_attempts(case.request_id)
        assert [(item.attempt_no, item.status, item.detail_code) for item in attempts] == [
            (1, "failed", "rollback_failed")
        ]


def test_rollback_failure_should_not_be_masked_by_attempt_update_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.services.design_revision_service import ActivationPlanError
    from src.services.system_recovery_errors import SYSTEM_RECOVERY_BUSY

    with _ready_case(tmp_path, monkeypatch) as case:
        real_transition = case.control.transition_request

        def fail_completion(request_id: str, *, to_phase: str) -> Any:
            if to_phase == "completed":
                raise SystemRecoveryError(SYSTEM_RECOVERY_BUSY, "synthetic completion write fault", 409)
            return real_transition(request_id, to_phase=to_phase)

        real_plan = service_module.apply_fixed_activation_plan

        def fail_rollback(path: Any, plan: Any, hook: Any, *, expected_plan_sha256: str) -> Any:
            if plan.plan_kind == "rollback":
                raise ActivationPlanError("synthetic rollback plan failure")
            return real_plan(path, plan, hook, expected_plan_sha256=expected_plan_sha256)

        def fail_attempt(*_args: Any, **_kwargs: Any) -> Any:
            raise RuntimeError("synthetic attempt update failure")

        monkeypatch.setattr(case.control, "transition_request", fail_completion)
        monkeypatch.setattr(service_module, "apply_fixed_activation_plan", fail_rollback)
        monkeypatch.setattr(case.control, "fail_rollback_attempt", fail_attempt)
        _expect(
            lambda: _apply(case),
            SYSTEM_RECOVERY_INTEGRITY_FAILED,
            422,
            "回滚激活计划应用失败",
        )
        assert case.control.get_request(case.request_id).phase == "rolling_back"
        attempts = case.control.list_attempts(case.request_id)
        assert [(item.attempt_no, item.status) for item in attempts] == [(1, "in_progress")]


# --- phases, actor, generation and finalize/rollback outcomes --------------


def test_check_actor_should_refuse_stale_generation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from src.services.system_recovery_types import RecoveryActor

    with _prepared(tmp_path, monkeypatch) as case:
        stale = RecoveryActor(
            user_id=case.actor.user_id,
            username=case.actor.username,
            auth_version=case.actor.auth_version,
            generation="0" * 64,
        )
        _expect(
            lambda: case.service.check_actor(stale),
            SYSTEM_RECOVERY_STALE_STATE,
            409,
            "当前管理员会话已失效",
        )
        assert case.control.get_request(case.request_id).phase == "quiescent"


def test_check_before_fence_should_refuse_wrong_phase(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with _prepared(tmp_path, monkeypatch) as case:
        _expect(
            lambda: case.service.check_before_fence(case.request_id, previous_admin=case.actor),
            SYSTEM_RECOVERY_STALE_STATE,
            409,
            "当前请求不在目标已验证阶段",
        )
        assert case.control.get_request(case.request_id).phase == "quiescent"


def test_check_before_fence_should_refuse_transformed_column_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _ready_case(tmp_path, monkeypatch) as case:
        _db_exec(case.live, "UPDATE project_design_state SET revision = revision + 1 WHERE project_id = 1")
        changed = _design_states(case.live)
        _expect(
            lambda: case.service.check_before_fence(case.request_id, previous_admin=case.actor),
            SYSTEM_RECOVERY_STALE_STATE,
            409,
            "保护完成后业务数据库又有变化，恢复已停止",
        )
        assert _design_states(case.live) == changed
        assert case.control.get_request(case.request_id).phase == "staged_verified"
        assert case.control.list_switch_intents(case.request_id) == ()


def test_apply_recovery_should_refuse_already_fenced_wrong_phase(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _ready_case(tmp_path, monkeypatch) as case:
        before = case.live.read_bytes()
        _expect(
            lambda: case.service.apply_recovery(
                case.request_id,
                previous_admin=case.actor,
                target_admin_proof=case.proof,
                already_fenced=True,
            ),
            SYSTEM_RECOVERY_STALE_STATE,
            409,
            "当前请求不在已认证栅栏阶段",
        )
        assert case.live.read_bytes() == before
        assert case.control.get_request(case.request_id).phase == "staged_verified"
        assert _read_marker(case.config)["fence_counter"] == case.snapshot.counter
        assert case.control.list_attempts(case.request_id) == ()


def test_apply_recovery_should_refuse_non_staged_phase(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with _ready_case(tmp_path, monkeypatch) as case:
        _control_exec(
            case.config,
            [("UPDATE recovery_request SET phase = 'protection_verified' WHERE request_id = ?", (case.request_id,))],
        )
        before = case.live.read_bytes()
        _expect(
            lambda: _apply(case),
            SYSTEM_RECOVERY_STALE_STATE,
            409,
            "当前请求不在目标已验证阶段",
        )
        assert case.live.read_bytes() == before
        assert _read_marker(case.config)["fence_counter"] == case.snapshot.counter
        assert case.control.list_attempts(case.request_id) == ()


def test_apply_recovery_should_refuse_changed_provider_generation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from dataclasses import replace

    with _ready_case(tmp_path, monkeypatch) as case:
        changed = replace(case.snapshot, counter=case.snapshot.counter + 1, generation="f" * 64)
        monkeypatch.setattr(case.session.provider, "snapshot", lambda: changed)
        before = case.live.read_bytes()
        _expect(
            lambda: _apply(case),
            SYSTEM_RECOVERY_GENERATION_MISMATCH,
            409,
            "恢复代际已变化，请重新验证",
        )
        assert case.live.read_bytes() == before
        assert case.control.get_request(case.request_id).phase == "staged_verified"
        assert _read_marker(case.config)["fence_counter"] == case.snapshot.counter
        assert case.control.list_attempts(case.request_id) == ()


def test_completed_phase_after_write_error_should_not_roll_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.services.system_recovery_errors import SYSTEM_RECOVERY_BUSY

    with _ready_case(tmp_path, monkeypatch) as case:
        real_transition = case.control.transition_request

        def commit_then_fail(request_id: str, *, to_phase: str) -> Any:
            result = real_transition(request_id, to_phase=to_phase)
            if to_phase == "completed":
                raise SystemRecoveryError(SYSTEM_RECOVERY_BUSY, "synthetic completion response fault", 409)
            return result

        monkeypatch.setattr(case.control, "transition_request", commit_then_fail)
        outcome = _apply(case)
        assert outcome.phase == "completed"
        assert case.control.get_request(case.request_id).phase == "completed"
        assert case.control.list_attempts(case.request_id) == ()
        receipt = json.loads(_receipt_path(case.config, case.request_id, "completed").read_text(encoding="utf-8"))
        assert (receipt["authority"], receipt["control_phase"]) == ("authoritative", "completed")


def test_unknown_completion_without_durable_phase_should_report_outcome_unknown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _ready_case(tmp_path, monkeypatch) as case:
        real_transition = case.control.transition_request

        def uncertain_completion(request_id: str, *, to_phase: str) -> Any:
            if to_phase == "completed":
                raise outcome_unknown()
            return real_transition(request_id, to_phase=to_phase)

        monkeypatch.setattr(case.control, "transition_request", uncertain_completion)
        _expect(
            lambda: _apply(case),
            SYSTEM_RECOVERY_OUTCOME_UNKNOWN,
            500,
            "恢复结果未确认，请检查当前状态",
        )
        assert case.control.get_request(case.request_id).phase == "verifying"
        assert case.control.list_attempts(case.request_id) == ()
        receipt = json.loads(_receipt_path(case.config, case.request_id, "completed").read_text(encoding="utf-8"))
        assert (receipt["authority"], receipt["control_phase"]) == ("tentative", "verifying")
        assert case.service.read_authoritative_receipt(case.request_id) is None


def test_rollback_completion_unknown_after_commit_should_return_rolled_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.services.system_recovery_errors import SYSTEM_RECOVERY_BUSY

    with _ready_case(tmp_path, monkeypatch) as case:
        real_transition = case.control.transition_request

        def fail_completion(request_id: str, *, to_phase: str) -> Any:
            if to_phase == "completed":
                raise SystemRecoveryError(SYSTEM_RECOVERY_BUSY, "synthetic completion write fault", 409)
            return real_transition(request_id, to_phase=to_phase)

        real_complete = case.control.complete_rollback_attempt

        def commit_then_unknown(*args: Any, **kwargs: Any) -> Any:
            real_complete(*args, **kwargs)
            raise outcome_unknown()

        monkeypatch.setattr(case.control, "transition_request", fail_completion)
        monkeypatch.setattr(case.control, "complete_rollback_attempt", commit_then_unknown)
        before = _project_rows(case.live)
        outcome = _apply(case)
        assert outcome.phase == "rolled_back"
        assert case.control.get_request(case.request_id).phase == "rolled_back"
        assert _project_rows(case.live) == before
        attempts = case.control.list_attempts(case.request_id)
        assert [(item.attempt_no, item.status) for item in attempts] == [(1, "verified")]
        receipt = json.loads(_receipt_path(case.config, case.request_id, "rolled_back").read_text(encoding="utf-8"))
        assert receipt["authority"] == "authoritative"


def test_pair_registration_failure_should_record_pair_during_rollback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _ready_case(tmp_path, monkeypatch) as case:
        real_record = case.control.record_retained_pair
        calls: list[int] = []

        def fail_once(request_id: str) -> Any:
            calls.append(1)
            if len(calls) == 1:
                raise RuntimeError("synthetic pair registration failure")
            return real_record(request_id)

        monkeypatch.setattr(case.control, "record_retained_pair", fail_once)
        before = _project_rows(case.live)
        outcome = _apply(case)
        assert outcome.phase == "rolled_back"
        assert case.control.get_request(case.request_id).phase == "rolled_back"
        assert _project_rows(case.live) == before
        pairs = case.control.list_retained_pairs().items
        assert [(item.request_id, item.state) for item in pairs] == [(case.request_id, "active")]
        assert len(calls) == 2


def test_finalize_read_failure_should_still_roll_back(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from src.services.system_recovery_errors import SYSTEM_RECOVERY_BUSY

    with _ready_case(tmp_path, monkeypatch) as case:
        real_transition = case.control.transition_request
        real_get = case.control.get_request
        failed = {"value": False}

        def fail_completion(request_id: str, *, to_phase: str) -> Any:
            if to_phase == "completed":
                failed["value"] = True
                raise SystemRecoveryError(SYSTEM_RECOVERY_BUSY, "synthetic completion write fault", 409)
            return real_transition(request_id, to_phase=to_phase)

        def fail_get(request_id: str) -> Any:
            if failed["value"]:
                raise SystemRecoveryError(SYSTEM_RECOVERY_STORAGE_INVALID, "synthetic control read failure", 500)
            return real_get(request_id)

        monkeypatch.setattr(case.control, "transition_request", fail_completion)
        monkeypatch.setattr(case.control, "get_request", fail_get)
        before = _project_rows(case.live)
        outcome = _apply(case)
        assert outcome.phase == "rolled_back"
        assert _project_rows(case.live) == before
        attempts = case.control.list_attempts(case.request_id)
        assert [(item.attempt_no, item.status) for item in attempts] == [(1, "verified")]


@pytest.mark.parametrize("kind", ["extra-file", "changed-bytes"])
def test_finalize_should_refuse_changed_target_namespace_and_roll_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    with _ready_case(tmp_path, monkeypatch) as case:
        layout = build_layout(case.config)
        logos = layout.spec("logos").active
        real_switch = SystemRecoveryService._switch_resources

        def tamper_after_switch(self: Any, *args: Any, **kwargs: Any) -> None:
            real_switch(self, *args, **kwargs)
            if kind == "extra-file":
                extra = logos / "synthetic-extra.png"
                _write_private(extra, b"synthetic-extra")
            else:
                target = logos / "logo-a.png"
                _write_private(target, target.read_bytes() + b"-tampered")

        monkeypatch.setattr(SystemRecoveryService, "_switch_resources", tamper_after_switch)
        before = _project_rows(case.live)
        outcome = _apply(case)
        assert outcome.phase == "rolled_back"
        assert case.control.get_request(case.request_id).phase == "rolled_back"
        assert _project_rows(case.live) == before
        assert sorted(item.name for item in logos.iterdir()) == ["logo-a.png", "orphan-extra.png"]


def test_finalize_should_refuse_changed_design_states_and_roll_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _ready_case(tmp_path, monkeypatch) as case:
        real_switch = SystemRecoveryService._switch_resources

        def add_project_after_switch(self: Any, *args: Any, **kwargs: Any) -> None:
            real_switch(self, *args, **kwargs)
            _db_exec(
                case.live,
                "INSERT INTO project(id, name, version, created_at, owner_id) VALUES(50, 'Late', '1.0',"
                " '2026-01-01 00:00:00', 1)",
            )

        monkeypatch.setattr(SystemRecoveryService, "_switch_resources", add_project_after_switch)
        _expect(
            lambda: _apply(case),
            SYSTEM_RECOVERY_INTEGRITY_FAILED,
            422,
            "当前数据库身份与切换记录不一致",
        )
        assert [row[0] for row in _project_rows(case.live)] == [1, 2, 50]
        assert case.control.get_request(case.request_id).phase == "rolling_back"
        attempts = case.control.list_attempts(case.request_id)
        assert [(item.attempt_no, item.status, item.detail_code) for item in attempts] == [
            (1, "failed", "rollback_failed")
        ]
        layout = build_layout(case.config)
        assert layout.db.artifact_path("old", case.request_id).is_file()


# --- rollback proof files and comparison -----------------------------------


def test_check_interrupted_files_should_refuse_symlinked_companion(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = make_config(tmp_path / "symlink")
    seed_business_database(config)
    live = Path(config.db_path)
    target = tmp_path / "synthetic-wal-target"
    target.write_bytes(b"synthetic-wal")
    companion = Path(f"{live}-wal")
    companion.symlink_to(target)
    before = live.read_bytes()
    _expect(
        lambda: proof_module.check_interrupted_files(live, {}, WorkGuard()),
        SYSTEM_RECOVERY_INTEGRITY_FAILED,
        409,
        "回滚数据库文件不可读取",
    )
    assert live.read_bytes() == before
    assert companion.is_symlink()


def test_check_interrupted_files_should_refuse_invalid_database_header(tmp_path: Path) -> None:
    config = make_config(tmp_path / "header")
    seed_business_database(config)
    live = Path(config.db_path)
    data = bytearray(live.read_bytes())
    data[18:20] = b"\x03\x03"
    live.write_bytes(bytes(data))
    before = live.read_bytes()
    _expect(
        lambda: proof_module.check_interrupted_files(live, {}, WorkGuard()),
        SYSTEM_RECOVERY_INTEGRITY_FAILED,
        409,
        "回滚数据库文件头不合法",
    )
    assert live.read_bytes() == before


def test_discard_private_copy_should_refuse_unexpected_scratch_entry(tmp_path: Path) -> None:
    config = make_config(tmp_path / "scratch")
    scratch = ensure_private_dir(Path(config.system_backup_root) / "recovery" / "scratch")
    request_id = "a" * 32
    directory = scratch / request_id
    directory.mkdir(mode=0o700)
    extra = directory / "unexpected.bin"
    _write_private(extra, b"synthetic-leftover")
    _expect(
        lambda: proof_module.discard_private_copy(config, request_id),
        SYSTEM_RECOVERY_STORAGE_INVALID,
        409,
        "回滚核对目录不可安全使用",
    )
    assert extra.read_bytes() == b"synthetic-leftover"
    assert directory.is_dir()


def test_private_copy_should_refuse_unexpected_entry_created_during_proof(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = make_config(tmp_path / "proof")
    seed_business_database(config)
    live = Path(config.db_path)
    protection = tmp_path / "protection.sqlite3"
    protection.write_bytes(live.read_bytes())
    os.chmod(protection, 0o600)
    real_copy = proof_module.copy_file_verified

    def copy_then_leave_extra(*args: Any, **kwargs: Any) -> Any:
        result = real_copy(*args, **kwargs)
        destination = Path(args[1])
        extra = destination.parent / "unexpected.bin"
        _write_private(extra, b"synthetic-leftover")
        return result

    monkeypatch.setattr(proof_module, "copy_file_verified", copy_then_leave_extra)
    plan = SimpleNamespace(request_id="a" * 32, states=())
    before_live = live.read_bytes()
    before_protection = protection.read_bytes()
    _expect(
        lambda: proof_module.prove_interrupted_rollback(
            config, live_db=live, protection_db=protection, plan=plan, guard=WorkGuard()
        ),
        SYSTEM_RECOVERY_STORAGE_INVALID,
        409,
        "回滚核对目录不可安全使用",
    )
    assert live.read_bytes() == before_live
    assert protection.read_bytes() == before_protection
    scratch_request = Path(config.system_backup_root) / "recovery" / "scratch" / plan.request_id
    assert (scratch_request / "unexpected.bin").read_bytes() == b"synthetic-leftover"


def _comparison_pair(root: Path, *, rows: int, columns: int = 16) -> tuple[Path, Path]:
    paths = [root / "live.sqlite3", root / "protection.sqlite3"]
    names = ", ".join(f"c{index} TEXT" for index in range(columns))
    placeholders = ", ".join("?" for _ in range(columns + 1))
    records = [(index, *(f"value-{index}-{column}" for column in range(columns))) for index in range(rows)]
    for path in paths:
        connection = sqlite3.connect(str(path), isolation_level=None)
        try:
            connection.execute(f"CREATE TABLE item(id INTEGER PRIMARY KEY, {names})")
            connection.executemany(f"INSERT INTO item VALUES({placeholders})", records)
        finally:
            connection.close()
    return paths[0], paths[1]


def test_compare_with_protection_should_report_cancellation_during_rows(tmp_path: Path) -> None:
    live, protection = _comparison_pair(tmp_path, rows=2000)
    plan = SimpleNamespace(states=())
    calls: list[int] = []

    def clock() -> float:
        calls.append(1)
        return 0.0 if len(calls) <= 5 else 10.0

    before_live, before_protection = live.read_bytes(), protection.read_bytes()
    _expect(
        lambda: proof_module.compare_with_protection(live, protection, plan, WorkGuard(deadline=0.5, clock=clock)),
        SYSTEM_RECOVERY_INTEGRITY_FAILED,
        409,
        "回滚数据库核对被取消或超时",
    )
    assert len(calls) > 5
    assert live.read_bytes() == before_live
    assert protection.read_bytes() == before_protection


def test_compare_with_protection_should_translate_sqlite_error(tmp_path: Path) -> None:
    live, protection = _comparison_pair(tmp_path, rows=2)
    protection.write_bytes(b"not a sqlite database")
    plan = SimpleNamespace(states=())
    before_live = live.read_bytes()
    _expect(
        lambda: proof_module.compare_with_protection(live, protection, plan, WorkGuard()),
        SYSTEM_RECOVERY_INTEGRITY_FAILED,
        409,
        "回滚数据库不可核对",
    )
    assert live.read_bytes() == before_live


# --- startup resume refusals -----------------------------------------------


def test_resume_incomplete_recovery_should_refuse_invalid_arguments(tmp_path: Path) -> None:
    config = make_config(tmp_path / "cfg")
    context = StartupRecoveryContext(config=config, inspection=SimpleNamespace(), maintenance_status=None)
    callbacks = RecoverySecurityCallbacks(
        soft_revoke_agent_credentials=lambda _connection: None,
        verify_admin_readiness=lambda _context: None,
    )
    _expect(
        lambda: resume_incomplete_recovery(SimpleNamespace(config=config), callbacks=callbacks),
        "SYSTEM_RECOVERY_INVALID_INPUT",
        400,
        "启动恢复上下文不合法",
    )
    _expect(
        lambda: resume_incomplete_recovery(context, callbacks=object()),
        "SYSTEM_RECOVERY_INVALID_INPUT",
        400,
        "缺少恢复安全回调",
    )
    _expect(
        lambda: resume_incomplete_recovery(
            context,
            callbacks=RecoverySecurityCallbacks(
                soft_revoke_agent_credentials=None, verify_admin_readiness=lambda _c: None
            ),
        ),
        "SYSTEM_RECOVERY_INVALID_INPUT",
        400,
        "缺少恢复安全回调",
    )
    _expect(
        lambda: resume_incomplete_recovery(context, callbacks=callbacks, process_instance_id="short"),
        "SYSTEM_RECOVERY_INVALID_INPUT",
        400,
        "启动进程标识不合法",
    )
    assert not (tmp_path / "cfg" / "system_backups").exists()


@pytest.mark.parametrize("kind", ["missing-control-root", "missing-marker", "marker-identity"])
def test_resume_should_refuse_missing_or_mismatched_anchor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    with _prepared(tmp_path, monkeypatch) as case:
        callbacks = case.service._callbacks
        before = case.live.read_bytes()
        if kind == "missing-control-root":
            config = case.config.model_copy(deep=True)
            config.storage.system_backup_path = str(tmp_path / "missing-backups")
            _expect(
                lambda: _resume(config, callbacks),
                SYSTEM_RECOVERY_BLOCKED,
                409,
                "恢复安装状态不安全",
            )
        else:
            if kind == "missing-marker":
                marker_path(case.config).rename(tmp_path / "marker-away.json")
                detail = "恢复锚点缺失"
            else:
                marker = _read_marker(case.config)
                marker["installation_id"] = "0" * 32
                _write_marker(case.config, marker)
                detail = "恢复锚点身份不一致"
            _expect(
                lambda: _resume(case.config, callbacks),
                SYSTEM_RECOVERY_BLOCKED,
                409,
                detail,
            )
        assert case.live.read_bytes() == before
        assert case.control.get_request(case.request_id).phase == "quiescent"


def _set_prepared_fence(config: Any, *, request_id: str, counter: int, generation: str = "f" * 64) -> None:
    _tamper_generation(
        config,
        prepared_generation=generation,
        prepared_counter=counter,
        prepared_at="2026-12-17T12:00:00Z",
        prepared_request_id=request_id,
    )


def test_resume_should_refuse_marker_counter_neither_active_nor_prepared(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _prepared(tmp_path, monkeypatch) as case:
        row = _control_rows(case.config, "SELECT active_counter FROM recovery_generation WHERE id = 1")[0]
        active = int(row["active_counter"])
        _set_prepared_fence(case.config, request_id=case.request_id, counter=active + 1)
        marker = _read_marker(case.config)
        marker["fence_counter"] = active + 5
        _write_marker(case.config, marker)
        _expect(
            lambda: _resume(case.config, case.service._callbacks),
            SYSTEM_RECOVERY_GENERATION_MISMATCH,
            409,
            "恢复代际计数不一致",
        )
        assert case.control.get_request(case.request_id).phase == "quiescent"


def test_resume_should_refuse_prepared_fence_for_another_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _ready_case(tmp_path, monkeypatch) as case:
        row = _control_rows(case.config, "SELECT active_counter FROM recovery_generation WHERE id = 1")[0]
        active = int(row["active_counter"])
        _set_prepared_fence(case.config, request_id="9" * 32, counter=active + 1)
        marker = _read_marker(case.config)
        marker["fence_counter"] = active + 1
        _write_marker(case.config, marker)
        before = case.live.read_bytes()
        _expect(
            lambda: _resume(case.config, case.service._callbacks),
            SYSTEM_RECOVERY_BLOCKED,
            409,
            "待提交代际栅栏属于其他请求",
        )
        assert case.live.read_bytes() == before
        assert case.control.get_request(case.request_id).phase == "staged_verified"


def test_resume_should_refuse_advanced_fence_without_active_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _completed_case(tmp_path, monkeypatch) as case:
        row = _control_rows(case.config, "SELECT active_counter FROM recovery_generation WHERE id = 1")[0]
        active = int(row["active_counter"])
        _set_prepared_fence(case.config, request_id=case.request_id, counter=active + 1)
        marker = _read_marker(case.config)
        marker["fence_counter"] = active + 1
        _write_marker(case.config, marker)
        before = case.live.read_bytes()
        _expect(
            lambda: _resume(case.config, case.service._callbacks),
            SYSTEM_RECOVERY_BLOCKED,
            409,
            "存在恢复产物但没有活动请求",
        )
        assert case.live.read_bytes() == before
        assert case.control.get_request(case.request_id).phase == "completed"


@contextmanager
def _fence_crashed_case(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[SimpleNamespace]:
    with _ready_case(tmp_path, monkeypatch) as case:
        real_fence = case.session.provider.fence

        def crash_after_fence(*, request_id: str | None = None) -> Any:
            real_fence(request_id=request_id)
            raise RuntimeError("synthetic process death after fence")

        monkeypatch.setattr(case.session.provider, "fence", crash_after_fence)
        with pytest.raises(RuntimeError, match="synthetic process death after fence"):
            _apply(case)
        assert case.control.get_request(case.request_id).phase == "auth_fenced"
        yield case


def test_resume_should_refuse_inconsistent_fence_counter(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with _fence_crashed_case(tmp_path, monkeypatch) as case:
        _tamper_generation(case.config, active_counter=3)
        marker = _read_marker(case.config)
        marker["fence_counter"] = 3
        _write_marker(case.config, marker)
        before = case.live.read_bytes()
        _expect(
            lambda: _resume(case.config, case.service._callbacks),
            SYSTEM_RECOVERY_BLOCKED,
            409,
            "恢复栅栏身份不一致",
        )
        assert case.live.read_bytes() == before
        assert case.control.get_request(case.request_id).phase == "auth_fenced"


@pytest.mark.parametrize(
    ("kind", "detail"),
    [
        ("configured", "恢复保护集与请求前态身份不一致"),
        ("installation", "恢复保护集与请求前态身份不一致"),
        ("control", "恢复保护集与请求前态身份不一致"),
        ("generation", "恢复前态身份不一致"),
    ],
)
def test_resume_should_refuse_manifest_identity_mismatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str, detail: str
) -> None:
    with _prepared(tmp_path, monkeypatch) as case:
        case.service.create_pre_protection(case.request_id)
        assert case.control.get_request(case.request_id).phase == "protection_verified"
        before = case.live.read_bytes()
        if kind == "configured":
            _tamper_manifest_provenance(case.config, case.request_id, configured_installation_id="0" * 32)
        elif kind == "installation":
            _tamper_manifest_provenance(case.config, case.request_id, installation_id="0" * 32)
        elif kind == "control":
            _tamper_manifest_provenance(case.config, case.request_id, control_id="0" * 32)
        else:
            _tamper_manifest_provenance(case.config, case.request_id, generation="9" * 64)
            _control_exec(
                case.config,
                [("UPDATE recovery_request SET generation = ? WHERE request_id = ?", ("9" * 64, case.request_id))],
            )
        _expect(
            lambda: _resume(case.config, case.service._callbacks),
            SYSTEM_RECOVERY_BLOCKED,
            409,
            detail,
        )
        assert case.live.read_bytes() == before
        assert case.control.get_request(case.request_id).phase == "protection_verified"


def test_resume_should_refuse_missing_protection_before_fence(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with _ready_case(tmp_path, monkeypatch) as case:
        path, _manifest = _protection_manifest(case.config, case.request_id)
        path.rename(tmp_path / "manifest-away.json")
        before = case.live.read_bytes()
        _expect(
            lambda: _resume(case.config, case.service._callbacks),
            SYSTEM_RECOVERY_NOT_FOUND,
            404,
            "恢复请求缺少唯一的保护集",
        )
        assert case.live.read_bytes() == before
        assert case.control.get_request(case.request_id).phase == "staged_verified"


@pytest.mark.parametrize(
    ("kind", "detail"),
    [
        ("noncanonical", "恢复切换前态清单不合法"),
        ("identity", "恢复切换前态清单身份不一致"),
        ("namespaces", "恢复切换前态清单命名空间不合法"),
        ("namespace-entry", "恢复切换前态清单命名空间不合法"),
        ("present-type", "恢复切换前态清单命名空间不合法"),
        ("present-digest", "恢复切换前态清单摘要不合法"),
        ("absent-digest", "恢复切换前态清单摘要不合法"),
        ("companions", "恢复切换前态伴随文件不合法"),
        ("companion-digest", "恢复切换前态伴随摘要不合法"),
    ],
)
def test_resume_should_refuse_tampered_switch_sidecar(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str, detail: str
) -> None:
    with _fence_crashed_case(tmp_path, monkeypatch) as case:
        path = _sidecar_path(case.config, case.request_id, f"switch-{case.request_id}.json")
        document = json.loads(path.read_text(encoding="utf-8"))
        if kind == "noncanonical":
            payload = json.dumps(document, indent=1).encode("utf-8")
        else:
            if kind == "identity":
                document["request_id"] = "9" * 32
            elif kind == "namespaces":
                document["namespaces"].pop("logos")
            elif kind == "namespace-entry":
                document["namespaces"]["logos"] = {"present": True}
            elif kind == "present-type":
                document["namespaces"]["logos"]["present"] = 1
            elif kind == "present-digest":
                document["namespaces"]["logos"] = {"present": True, "digest": "bad"}
            elif kind == "absent-digest":
                document["namespaces"]["logos"] = {"present": False, "digest": "0" * 64}
            elif kind == "companions":
                document["db_companions"] = ["-wal"]
            elif kind == "companion-digest":
                document["db_companions"] = {"-wal": "bad"}
            payload = canonical_bytes(document)
        _write_private(path, payload)
        before = case.live.read_bytes()
        _expect(
            lambda: _resume(case.config, case.service._callbacks),
            SYSTEM_RECOVERY_BLOCKED,
            409,
            detail,
        )
        assert case.live.read_bytes() == before
        assert path.read_bytes() == payload
        assert case.control.get_request(case.request_id).phase == "auth_fenced"
