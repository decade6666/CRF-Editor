"""C8 refusal and failure branches: receipts, anchors and API boundary.

Continues ``test_system_recovery_service_refusals`` with real SQLite files,
real directories and real service objects under ``tmp_path`` only.
"""

from __future__ import annotations

import asyncio
import json
import shutil
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Iterator

import pytest

import src.background_jobs as jobs
import src.routers.system_recovery as routes
import src.services.system_recovery_service as service_module
from src.services import system_recovery_auth as recovery_auth
from src.services.auth_service import hash_password
from src.services.system_backup_errors import SystemBackupError
from src.services.system_recovery_bootstrap import StartupRecoveryContext
from src.services.system_recovery_coordinator import RecoveryCoordinator
from src.services.system_recovery_errors import (
    SYSTEM_RECOVERY_BLOCKED,
    SYSTEM_RECOVERY_GENERATION_MISMATCH,
    SYSTEM_RECOVERY_INTEGRITY_FAILED,
    SYSTEM_RECOVERY_INTERNAL,
    SystemRecoveryError,
)
from src.services.system_recovery_generation import inspect_installation
from src.services.system_recovery_service import (
    RecoverySecurityCallbacks,
    SystemRecoveryService,
    SystemRecoveryStartupStorage,
    resume_incomplete_recovery,
)
from src.services.system_recovery_storage import build_layout, path_identity
from src.services.system_recovery_types import GenerationSnapshot, canonical_bytes
from tests import test_system_recovery_api as api_tests
from tests import test_system_recovery_review_creation as reviews
from tests.recovery_control_helpers import direct_control_connect
from tests.recovery_lifecycle_helpers import isolated_engine
from tests.test_system_recovery_crash_files import _apply
from tests.test_system_recovery_rebind import _install_jobs
from tests.test_system_recovery_service_refusals import (
    _completed_case,
    _control_exec,
    _control_rows,
    _expect,
    _fence_crashed_case,
    _fresh_service,
    _prepared,
    _project_rows,
    _protection_manifest,
    _read_marker,
    _ready_case,
    _receipt_path,
    _rolled_back_case,
    _set_prepared_fence,
    _tamper_generation,
    _tamper_manifest_provenance,
    _write_marker,
    _write_private,
)
from tests.test_system_recovery_switch import _readiness_hook, _revoke_hook

pytestmark = pytest.mark.integration


# --- authoritative terminal receipt validation -----------------------------


def test_read_receipt_should_return_authoritative_projection(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with _completed_case(tmp_path, monkeypatch) as case:
        projection = case.service.read_authoritative_receipt(
            case.request_id,
            expected_outcome="completed",
            expected_direction="target",
        )
        assert projection is not None
        assert projection["authority"] == "authoritative"
        assert projection["control_phase"] == "completed"
        assert projection["outcome"] == "completed"
        assert projection["rollback_attempt"] is None
        again = case.service.read_authoritative_receipt(case.request_id, expected_generation=projection["generation"])
        assert again == projection


@pytest.mark.parametrize(
    ("kind", "detail"),
    [
        ("invalid-json", "恢复回执不是合法 JSON"),
        ("noncanonical", "恢复回执不是规范编码"),
        ("missing-field", "恢复回执字段不合法"),
        ("format", "恢复回执格式不受支持"),
        ("outcome", "恢复回执结果或方向与终态不一致"),
        ("request-id", "恢复回执请求标识不一致"),
        ("protection-id", "恢复回执保护集标识不合法"),
        ("digest", "恢复回执摘要字段不合法"),
        ("rollback-attempt", "恢复回执回滚尝试字段不合法"),
        ("authority", "恢复回执权威标记不合法"),
        ("control-phase", "恢复回执控制阶段不合法"),
        ("authoritative-phase", "恢复回执权威阶段与终态不一致"),
        ("tentative-phase", "暂定恢复回执阶段与终态前驱不一致"),
        ("created-at", "恢复回执时间字段不合法"),
        ("plan-mismatch", "恢复回执与独立授权记录不一致"),
    ],
)
def test_read_receipt_should_refuse_tampered_completed_receipt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str, detail: str
) -> None:
    with _completed_case(tmp_path, monkeypatch) as case:
        path = _receipt_path(case.config, case.request_id, "completed")
        document = json.loads(path.read_text(encoding="utf-8"))
        if kind == "invalid-json":
            payload = b"{not-json"
        elif kind == "noncanonical":
            payload = json.dumps(document, indent=1).encode("utf-8")
        else:
            if kind == "missing-field":
                document.pop("created_at")
            elif kind == "format":
                document["format"] = "other-format"
            elif kind == "outcome":
                document["outcome"] = "rolled_back"
            elif kind == "request-id":
                document["request_id"] = "2" * 32
            elif kind == "protection-id":
                document["protection_id"] = "bad"
            elif kind == "digest":
                document["plan_sha256"] = "bad"
            elif kind == "rollback-attempt":
                document["rollback_attempt"] = 1
            elif kind == "authority":
                document["authority"] = "unknown"
            elif kind == "control-phase":
                document["control_phase"] = "x" * 65
            elif kind == "authoritative-phase":
                document["control_phase"] = "verifying"
            elif kind == "tentative-phase":
                document["authority"] = "tentative"
                document["control_phase"] = "completed"
            elif kind == "created-at":
                document["created_at"] = ""
            elif kind == "plan-mismatch":
                document["plan_sha256"] = "a" * 64
            payload = canonical_bytes(document)
        _write_private(path, payload)
        before = case.live.read_bytes()
        _expect(
            lambda: case.service.read_authoritative_receipt(case.request_id),
            SYSTEM_RECOVERY_INTEGRITY_FAILED,
            422,
            detail,
        )
        assert case.live.read_bytes() == before
        assert path.read_bytes() == payload


@pytest.mark.parametrize(
    ("kind", "detail"),
    [
        ("deleted", "保留恢复代际活动记录不唯一"),
        ("protection", "保留恢复代际记录与终态不一致"),
        ("generation", "保留恢复代际记录与终态不一致"),
    ],
)
def test_read_receipt_should_refuse_broken_retained_pair(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str, detail: str
) -> None:
    with _completed_case(tmp_path, monkeypatch) as case:
        if kind == "deleted":
            _control_exec(
                case.config, [("DELETE FROM recovery_retained_pair WHERE request_id = ?", (case.request_id,))]
            )
        elif kind == "protection":
            _control_exec(
                case.config,
                [
                    (
                        "UPDATE recovery_retained_pair SET protection_id = ? WHERE request_id = ?",
                        ("0" * 32, case.request_id),
                    )
                ],
            )
        else:
            _control_exec(
                case.config,
                [
                    (
                        "UPDATE recovery_retained_pair SET old_generation_id = ? WHERE request_id = ?",
                        ("0" * 32, case.request_id),
                    )
                ],
            )
        _expect(
            lambda: case.service.read_authoritative_receipt(case.request_id),
            SYSTEM_RECOVERY_INTEGRITY_FAILED,
            422,
            detail,
        )


def test_read_receipt_should_refuse_attempt_on_completed_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _completed_case(tmp_path, monkeypatch) as case:
        _control_exec(
            case.config,
            [
                (
                    "INSERT INTO recovery_attempt(request_id, attempt_no, process_instance_id, status,"
                    " detail_code, started_at, deadline_at, finished_at) VALUES (?,?,?,?,?,?,?,?)",
                    (
                        case.request_id,
                        1,
                        "9" * 32,
                        "failed",
                        "rollback_failed",
                        "2026-12-17T12:00:00Z",
                        "2026-12-17T12:01:00Z",
                        None,
                    ),
                )
            ],
        )
        _expect(
            lambda: case.service.read_authoritative_receipt(case.request_id),
            SYSTEM_RECOVERY_INTEGRITY_FAILED,
            422,
            "已完成请求不应存在回滚尝试",
        )


def test_read_receipt_should_return_rolled_back_projection(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with _rolled_back_case(tmp_path, monkeypatch) as case:
        projection = case.service.read_authoritative_receipt(
            case.request_id, expected_outcome="rolled_back", expected_direction="rollback"
        )
        assert projection is not None
        assert projection["authority"] == "authoritative"
        assert projection["control_phase"] == "rolled_back"
        assert projection["rollback_attempt"] == 1


@pytest.mark.parametrize(
    ("kind", "detail"),
    [
        ("attempt-zero", "恢复回执回滚尝试字段不合法"),
        ("attempt-gap", "回滚尝试记录不连续或超出上限"),
        ("status", "回滚尝试记录不合法"),
        ("unverified", "回滚终态缺少唯一已验证尝试"),
        ("attempt-mismatch", "恢复回执回滚尝试与已验证记录不一致"),
    ],
)
def test_read_receipt_should_refuse_tampered_rollback_evidence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str, detail: str
) -> None:
    with _rolled_back_case(tmp_path, monkeypatch) as case:
        path = _receipt_path(case.config, case.request_id, "rolled_back")
        if kind == "attempt-zero":
            document = json.loads(path.read_text(encoding="utf-8"))
            document["rollback_attempt"] = 0
            _write_private(path, canonical_bytes(document))
        elif kind == "attempt-gap":
            _control_exec(
                case.config,
                [("UPDATE recovery_attempt SET attempt_no = 2 WHERE request_id = ?", (case.request_id,))],
            )
        elif kind == "status":
            _control_exec(
                case.config,
                [("UPDATE recovery_attempt SET status = 'running' WHERE request_id = ?", (case.request_id,))],
                ignore_checks=True,
            )
        elif kind == "unverified":
            _control_exec(
                case.config,
                [("UPDATE recovery_attempt SET status = 'failed' WHERE request_id = ?", (case.request_id,))],
            )
        else:
            document = json.loads(path.read_text(encoding="utf-8"))
            document["rollback_attempt"] = 2
            _write_private(path, canonical_bytes(document))
        _expect(
            lambda: case.service.read_authoritative_receipt(case.request_id),
            SYSTEM_RECOVERY_INTEGRITY_FAILED,
            422,
            detail,
        )


@pytest.mark.parametrize(
    ("kind", "detail"),
    [
        ("install-missing", "恢复安装锚点不可确认"),
        ("probe-error", "恢复安装锚点不可确认"),
        ("prepared-generation", "恢复终态存在未解决代际准备记录"),
        ("protection-missing", "恢复终态保护集证据不可确认"),
        ("configured", "恢复保护集不属于当前安装"),
        ("installation", "恢复保护集安装身份与当前锚点不一致"),
        ("control", "恢复保护集安装身份与当前锚点不一致"),
        ("generation", "恢复保护集代际与请求不一致"),
        ("view-generation", "恢复请求代际不合法"),
    ],
)
def test_read_receipt_should_refuse_inconsistent_anchor_or_fence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str, detail: str
) -> None:
    with _completed_case(tmp_path, monkeypatch) as case:
        generation = _control_rows(case.config, "SELECT * FROM recovery_generation WHERE id = 1")[0]
        active_counter = int(generation["active_counter"])
        if kind == "install-missing":
            _control_exec(case.config, [("DELETE FROM recovery_install WHERE id = 1", ())])
        elif kind == "probe-error":

            def failing_probe(_config: Any) -> Any:
                raise SystemRecoveryError(SYSTEM_RECOVERY_BLOCKED, "synthetic control failure", 409)

            monkeypatch.setattr(service_module, "probe_control", failing_probe)
        elif kind == "prepared-generation":
            _set_prepared_fence(case.config, request_id=case.request_id, counter=active_counter + 1)
        elif kind == "protection-missing":
            path, _manifest = _protection_manifest(case.config, case.request_id)
            path.rename(tmp_path / "manifest-away.json")
        elif kind in {"configured", "installation", "control", "generation"}:
            value = {
                "configured": ("configured_installation_id", "0" * 32),
                "installation": ("installation_id", "0" * 32),
                "control": ("control_id", "0" * 32),
                "generation": ("generation", "9" * 64),
            }[kind]
            _tamper_manifest_provenance(case.config, case.request_id, **{value[0]: value[1]})
        else:
            _control_exec(
                case.config,
                [("UPDATE recovery_request SET generation = ? WHERE request_id = ?", ("bad", case.request_id))],
                ignore_checks=True,
            )
        _expect(
            lambda: case.service.read_authoritative_receipt(case.request_id),
            SYSTEM_RECOVERY_INTEGRITY_FAILED,
            422,
            detail,
        )


# --- protection metadata provenance, abort and startup adapter -------------


@pytest.mark.parametrize(
    ("kind", "detail"),
    [
        ("configured", "保护集不属于当前安装"),
        ("installation", "保护集安装身份与当前锚点不一致"),
        ("control", "保护集安装身份与当前锚点不一致"),
        ("same-counter-generation", "保护集同代际标识与可信快照不一致"),
    ],
)
def test_stage_target_should_refuse_tampered_protection_provenance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str, detail: str
) -> None:
    with _prepared(tmp_path, monkeypatch) as case:
        case.service.create_pre_protection(case.request_id)
        if kind == "configured":
            _tamper_manifest_provenance(case.config, case.request_id, configured_installation_id="0" * 32)
        elif kind == "installation":
            _tamper_manifest_provenance(case.config, case.request_id, installation_id="0" * 32)
        elif kind == "control":
            _tamper_manifest_provenance(case.config, case.request_id, control_id="0" * 32)
        else:
            _tamper_manifest_provenance(case.config, case.request_id, generation="9" * 64)
        before = case.live.read_bytes()
        _expect(
            lambda: case.service.stage_target(case.request_id),
            SYSTEM_RECOVERY_INTEGRITY_FAILED,
            422,
            detail,
        )
        assert case.live.read_bytes() == before
        assert case.control.get_request(case.request_id).phase == "protection_verified"


def test_stage_target_should_refuse_reused_generation_after_counter_advance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _prepared(tmp_path, monkeypatch) as case:
        case.service.create_pre_protection(case.request_id)
        generation = _control_rows(case.config, "SELECT * FROM recovery_generation WHERE id = 1")[0]
        counter = int(generation["active_counter"])
        _tamper_generation(case.config, active_counter=counter + 1)
        marker = _read_marker(case.config)
        marker["fence_counter"] = counter + 1
        _write_marker(case.config, marker)
        before = case.live.read_bytes()
        _expect(
            lambda: case.service.stage_target(case.request_id),
            SYSTEM_RECOVERY_INTEGRITY_FAILED,
            422,
            "保护集历史代际标识与当前代际重复",
        )
        assert case.live.read_bytes() == before
        assert case.control.get_request(case.request_id).phase == "protection_verified"


def test_create_pre_protection_should_refuse_changed_request_generation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _prepared(tmp_path, monkeypatch) as case:
        _control_exec(
            case.config,
            [("UPDATE recovery_request SET generation = ? WHERE request_id = ?", ("9" * 64, case.request_id))],
            ignore_checks=True,
        )
        before = case.live.read_bytes()
        _expect(
            lambda: case.service.create_pre_protection(case.request_id),
            SYSTEM_RECOVERY_GENERATION_MISMATCH,
            409,
            "恢复请求代际与当前代际不一致",
        )
        assert case.live.read_bytes() == before
        assert case.control.get_protection_artifact(case.request_id) is None
        assert case.control.get_request(case.request_id).phase == "quiescent"


def test_abort_before_switch_should_refuse_changed_provider_snapshot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _ready_case(tmp_path, monkeypatch) as case:
        provider = case.session.provider

        class _DriftedProvider:
            def __getattr__(self, name: str) -> Any:
                return getattr(provider, name)

            def snapshot(self) -> Any:
                real = provider.snapshot()
                return type(real)(
                    installation_id=real.installation_id,
                    control_id=real.control_id,
                    counter=real.counter + 1,
                    generation=real.generation,
                )

        monkeypatch.setattr(case.session, "provider", _DriftedProvider())
        before = case.live.read_bytes()
        _expect(
            lambda: case.service.abort_before_switch(case.request_id),
            SYSTEM_RECOVERY_GENERATION_MISMATCH,
            409,
            "恢复代际已变化，不能中止",
        )
        assert case.live.read_bytes() == before
        assert case.control.get_request(case.request_id).phase == "staged_verified"


def test_abort_before_switch_should_refuse_prepared_fence_for_another_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _ready_case(tmp_path, monkeypatch) as case:
        generation = _control_rows(case.config, "SELECT * FROM recovery_generation WHERE id = 1")[0]
        counter = int(generation["active_counter"])
        _set_prepared_fence(case.config, request_id="9" * 32, counter=counter + 1)
        before = case.live.read_bytes()
        _expect(
            lambda: case.service.abort_before_switch(case.request_id),
            SYSTEM_RECOVERY_BLOCKED,
            409,
            "存在其他未解决的代际准备记录",
        )
        assert case.live.read_bytes() == before
        assert case.control.get_request(case.request_id).phase == "staged_verified"


def test_resume_should_refuse_marker_counter_without_prepared_fence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _ready_case(tmp_path, monkeypatch) as case:
        generation = _control_rows(case.config, "SELECT * FROM recovery_generation WHERE id = 1")[0]
        counter = int(generation["active_counter"])
        marker = _read_marker(case.config)
        marker["fence_counter"] = counter + 1
        _write_marker(case.config, marker)
        before = case.live.read_bytes()
        _expect(
            lambda: resume_incomplete_recovery(
                StartupRecoveryContext(
                    config=case.config,
                    inspection=inspect_installation(case.config),
                    maintenance_status="recovery_in_progress",
                ),
                callbacks=case.service._callbacks,
            ),
            SYSTEM_RECOVERY_GENERATION_MISMATCH,
            409,
            "恢复代际计数不一致",
        )
        assert case.live.read_bytes() == before
        assert case.control.get_request(case.request_id).phase == "staged_verified"


def test_startup_storage_should_refuse_missing_security_callbacks() -> None:
    with pytest.raises(SystemRecoveryError) as caught:
        SystemRecoveryStartupStorage(callbacks=object())
    assert (caught.value.code, caught.value.status) == ("SYSTEM_RECOVERY_INVALID_INPUT", 400)
    assert "缺少恢复安全回调" in caught.value.detail


def test_prepare_plans_should_refuse_corrupt_design_state_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _prepared(tmp_path, monkeypatch) as case:
        case.service.create_pre_protection(case.request_id)
        case.service.stage_target(case.request_id)
        stage = build_layout(case.config).db.artifact_path("stage", case.request_id)
        stage.write_bytes(b"not a sqlite database")
        _expect(
            lambda: case.service.prepare_activation_plans(case.request_id),
            SYSTEM_RECOVERY_INTEGRITY_FAILED,
            422,
            "设计状态数据库不可读取",
        )
        assert case.control.list_activation_plans(case.request_id) == ()


def test_stage_target_should_refuse_changed_provider_snapshot(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with _prepared(tmp_path, monkeypatch) as case:
        case.service.create_pre_protection(case.request_id)
        provider = case.session.provider

        class _DriftedProvider:
            def __getattr__(self, name: str) -> Any:
                return getattr(provider, name)

            def snapshot(self) -> Any:
                real = provider.snapshot()
                return GenerationSnapshot(
                    installation_id=real.installation_id,
                    control_id=real.control_id,
                    counter=real.counter + 1,
                    generation=real.generation,
                )

        monkeypatch.setattr(case.session, "provider", _DriftedProvider())
        before = case.live.read_bytes()
        _expect(
            lambda: case.service.stage_target(case.request_id),
            SYSTEM_RECOVERY_GENERATION_MISMATCH,
            409,
            "恢复代际已变化，请重新验证",
        )
        assert case.live.read_bytes() == before
        assert case.control.get_request(case.request_id).phase == "protection_verified"


def test_finalize_should_publish_completed_outcome_after_post_commit_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _ready_case(tmp_path, monkeypatch) as case:
        real_transition = case.control.transition_request

        def commit_then_fail(request_id: str, *, to_phase: str) -> Any:
            result = real_transition(request_id, to_phase=to_phase)
            if to_phase == "completed":
                raise RuntimeError("synthetic post-commit fault")
            return result

        monkeypatch.setattr(case.control, "transition_request", commit_then_fail)
        outcome = _apply(case)
        assert outcome.phase == "completed"
        assert case.control.get_request(case.request_id).phase == "completed"
        projection = case.service.read_authoritative_receipt(case.request_id)
        assert projection is not None
        assert projection["authority"] == "authoritative"
        assert projection["control_phase"] == "completed"


def test_already_fenced_rollback_should_refuse_changed_provider_generation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _fence_crashed_case(tmp_path, monkeypatch) as case:
        provider = case.session.provider
        real = provider.snapshot()

        class _DriftedProvider:
            def __getattr__(self, name: str) -> Any:
                return getattr(provider, name)

            def snapshot(self) -> Any:
                return GenerationSnapshot(
                    installation_id=real.installation_id,
                    control_id=real.control_id,
                    counter=real.counter + 1,
                    generation=real.generation,
                )

        monkeypatch.setattr(case.session, "provider", _DriftedProvider())
        before = case.live.read_bytes()
        _expect(
            lambda: case.service.apply_recovery(
                case.request_id,
                previous_admin=case.actor,
                target_admin_proof=case.proof,
                already_fenced=True,
            ),
            SYSTEM_RECOVERY_GENERATION_MISMATCH,
            409,
            "恢复代际栅栏状态不一致",
        )
        assert case.live.read_bytes() == before
        assert case.control.get_request(case.request_id).phase == "auth_fenced"


def _clone_accepted_request(config: Any, source_id: str, new_id: str) -> None:
    connection = direct_control_connect(config)
    try:
        row = connection.execute("SELECT * FROM recovery_request WHERE request_id = ?", (source_id,)).fetchone()
        columns = list(row.keys())
        values = dict(zip(columns, row, strict=True))
        values.update(request_id=new_id, phase="accepted", outcome=None)
        connection.execute(
            f"INSERT INTO recovery_request({','.join(columns)}) VALUES({','.join('?' for _ in columns)})",
            [values[column] for column in columns],
        )
        connection.execute(
            "INSERT INTO recovery_journal(request_id, seq, event_code, occurred_at) VALUES(?,?,?,?)",
            (new_id, 1, "accepted", values["created_at"]),
        )
    finally:
        connection.close()


def test_resume_should_refuse_multiple_active_requests(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with _ready_case(tmp_path, monkeypatch) as case:
        _clone_accepted_request(case.config, case.request_id, "2" * 32)
        before = case.live.read_bytes()
        _expect(
            lambda: resume_incomplete_recovery(
                StartupRecoveryContext(
                    config=case.config,
                    inspection=inspect_installation(case.config),
                    maintenance_status="recovery_in_progress",
                ),
                callbacks=case.service._callbacks,
            ),
            SYSTEM_RECOVERY_BLOCKED,
            409,
            "存在多个活动恢复请求",
        )
        assert case.live.read_bytes() == before
        assert case.control.get_request(case.request_id).phase == "staged_verified"


@pytest.mark.parametrize(
    ("kind", "detail"),
    [
        ("old-companion", "旧数据库伴随产物已存在"),
        ("old-db", "旧数据库产物已存在"),
        ("old-namespace", "旧命名空间产物已存在"),
    ],
)
def test_switch_should_refuse_preexisting_artifacts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str, detail: str
) -> None:
    with _ready_case(tmp_path, monkeypatch) as case:
        layout = build_layout(case.config)
        if kind == "old-companion":
            _write_private(layout.db.artifact_path("old", case.request_id, companion="-wal"), b"synthetic-wal")
        elif kind == "old-db":
            _write_private(layout.db.artifact_path("old", case.request_id), b"synthetic-old-db")
        else:
            old_namespace = layout.spec("logos").artifact_path("old", case.request_id)
            old_namespace.mkdir(mode=0o700)
            _write_private(old_namespace / "old.png", b"synthetic-old")
        before = _project_rows(case.live)
        with pytest.raises(SystemRecoveryError) as caught:
            _apply(case)
        assert caught.value.code == SYSTEM_RECOVERY_INTEGRITY_FAILED
        assert case.control.get_request(case.request_id).phase == "rolling_back"
        assert _project_rows(case.live) == before


def _target_failing_service(case: SimpleNamespace) -> SystemRecoveryService:
    def target_fails(context: Any) -> Any:
        if context.direction == "target":
            raise RuntimeError("synthetic target readiness failure")
        return _readiness_hook(context)

    callbacks = RecoverySecurityCallbacks(
        soft_revoke_agent_credentials=_revoke_hook,
        verify_admin_readiness=target_fails,
    )
    return _fresh_service(case, callbacks)


def _tampered_rollback(
    case: SimpleNamespace,
    monkeypatch: pytest.MonkeyPatch,
    tamper: Any,
    *,
    initial_wal: bool = False,
) -> SystemRecoveryError:
    if initial_wal:
        _write_private(Path(str(case.live) + "-wal"), b"synthetic-original-wal")
    real_switch = SystemRecoveryService._switch_resources

    def switch_and_tamper(self: Any, *args: Any, **kwargs: Any) -> None:
        real_switch(self, *args, **kwargs)
        tamper(self, *args, **kwargs)

    monkeypatch.setattr(SystemRecoveryService, "_switch_resources", switch_and_tamper)
    service = _target_failing_service(case)
    with pytest.raises(SystemRecoveryError) as caught:
        service.apply_recovery(case.request_id, previous_admin=case.actor, target_admin_proof=case.proof)
    assert caught.value.code == SYSTEM_RECOVERY_INTEGRITY_FAILED
    assert case.control.get_request(case.request_id).phase == "rolling_back"
    return caught.value


@pytest.mark.parametrize(
    ("kind", "detail"),
    [
        ("missing-old-and-active", "回滚数据库前态缺失"),
        ("old-companion-unrecorded", "回滚数据库伴随证据未记录"),
        ("active-companion-missing-old", "回滚数据库伴随移动缺少既有记录证明"),
        ("companion-missing", "回滚数据库伴随前态缺失"),
        ("old-companion-modified", "旧产物身份与切换记录不一致"),
        ("old-and-active", "回滚数据库伴随路径状态存在歧义"),
        ("active-and-old", "回滚数据库伴随路径状态存在歧义"),
        ("old-unrecorded", "回滚数据库伴随证据未记录"),
        ("active-unknown", "回滚数据库伴随状态存在未知产物"),
        ("stage-only", "回滚数据库伴随移动缺少既有记录证明"),
        ("parked-verified", "回滚数据库伴随身份无法由记录证明"),
        ("parked-failed-mismatch", "回滚数据库伴随身份与切换记录不一致"),
        ("parked-content-mismatch", "回滚数据库伴随文件前态不一致"),
        ("stage-missing-previous", "回滚数据库伴随前态缺失"),
        ("companion-previous-missing", "回滚数据库伴随前态缺失"),
    ],
)
def test_rollback_should_refuse_tampered_database_companions(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    kind: str,
    detail: str,
) -> None:
    with _ready_case(tmp_path, monkeypatch) as case:
        layout = build_layout(case.config)
        old_db = layout.db.artifact_path("old", case.request_id)
        active_wal = Path(str(case.live) + "-wal")
        old_wal = layout.db.artifact_path("old", case.request_id, companion="-wal")
        stage_wal = layout.db.artifact_path("stage", case.request_id, companion="-wal")

        def tamper(_self: Any, *_args: Any, **_kwargs: Any) -> None:
            if kind == "missing-old-and-active":
                old_db.unlink()
                case.live.unlink()
            elif kind == "old-companion-unrecorded":
                _write_private(old_wal, b"synthetic-old-wal")
            elif kind == "active-companion-missing-old":
                old_wal.unlink()
                _write_private(active_wal, b"synthetic-new-active-wal")
            elif kind == "companion-missing":
                old_wal.unlink()
            elif kind == "old-companion-modified":
                _write_private(old_wal, old_wal.read_bytes() + b"-tampered")
            elif kind == "old-and-active":
                case.live.unlink()
                _write_private(active_wal, b"synthetic-active-wal")
                _write_private(stage_wal, b"synthetic-stage-wal")
            elif kind == "active-and-old":
                case.live.unlink()
                _write_private(active_wal, b"synthetic-active-wal")
                _write_private(old_wal, b"synthetic-old-wal")
            elif kind == "old-unrecorded":
                case.live.unlink()
                _write_private(old_wal, b"synthetic-old-wal")
            elif kind == "active-unknown":
                case.live.unlink()
                _write_private(active_wal, b"synthetic-active-wal")
            elif kind == "stage-only":
                case.live.unlink()
                _write_private(stage_wal, b"synthetic-stage-wal")
            elif kind == "parked-verified":
                case.live.unlink()
                old_wal.unlink()
                _write_private(active_wal, b"synthetic-new-active-wal")
            elif kind == "parked-failed-mismatch":
                case.live.unlink()
                old_identity = path_identity(old_wal)
                old_wal.unlink()
                _write_private(active_wal, b"synthetic-new-active-wal")
                _control_exec(
                    case.config,
                    [
                        (
                            "UPDATE recovery_switch_intent SET result_code = 'failed'"
                            " WHERE request_id = ? AND expected_identity_sha256 = ?",
                            (case.request_id, old_identity),
                        )
                    ],
                )
            elif kind == "parked-content-mismatch":
                case.live.unlink()
                old_identity = path_identity(old_wal)
                old_wal.unlink()
                _write_private(active_wal, b"synthetic-new-active-wal")
                _control_exec(
                    case.config,
                    [
                        (
                            "UPDATE recovery_switch_intent SET result_code = 'failed', expected_identity_sha256 = ?"
                            " WHERE request_id = ? AND expected_identity_sha256 = ?",
                            (path_identity(active_wal), case.request_id, old_identity),
                        )
                    ],
                )
            elif kind == "stage-missing-previous":
                case.live.unlink()
                old_wal.unlink()
                _write_private(stage_wal, b"synthetic-stage-wal")
            else:
                case.live.unlink()
                old_wal.unlink()

        initial_wal = kind not in {
            "missing-old-and-active",
            "old-companion-unrecorded",
            "old-and-active",
            "active-and-old",
            "old-unrecorded",
            "active-unknown",
            "stage-only",
        }
        error = _tampered_rollback(case, monkeypatch, tamper, initial_wal=initial_wal)
        assert detail in error.detail


def test_rollback_should_refuse_parked_companion_identity_in_absent_active_branch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _ready_case(tmp_path, monkeypatch) as case:
        layout = build_layout(case.config)
        old_wal = layout.db.artifact_path("old", case.request_id, companion="-wal")

        def tamper(_self: Any, *_args: Any, **_kwargs: Any) -> None:
            case.live.unlink()
            _write_private(old_wal, old_wal.read_bytes() + b"-tampered")

        error = _tampered_rollback(case, monkeypatch, tamper, initial_wal=True)
        assert "旧产物身份与切换记录不一致" in error.detail


def test_rollback_should_refuse_missing_parked_database_before_restore(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _ready_case(tmp_path, monkeypatch) as case:
        layout = build_layout(case.config)
        old_db = layout.db.artifact_path("old", case.request_id)

        def tamper(_self: Any, *_args: Any, **_kwargs: Any) -> None:
            old_db.unlink()

        error = _tampered_rollback(case, monkeypatch, tamper)
        assert "恢复数据库状态无法由记录证明" in error.detail


@pytest.mark.parametrize(
    ("kind", "detail"),
    [
        ("old-namespace-modified", "回滚后的旧命名空间内容不一致"),
        ("stage-namespace-ambiguous", "回滚命名空间路径状态存在歧义"),
        ("old-namespace-missing", "回滚命名空间前态缺失"),
    ],
)
def test_rollback_should_refuse_tampered_previous_namespaces(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str, detail: str
) -> None:
    with _ready_case(tmp_path, monkeypatch) as case:
        layout = build_layout(case.config)
        old_logos = layout.spec("logos").artifact_path("old", case.request_id)
        active_logos = layout.spec("logos").active
        stage_logos = layout.spec("logos").artifact_path("stage", case.request_id)

        def tamper(_self: Any, *_args: Any, **_kwargs: Any) -> None:
            if kind == "old-namespace-modified":
                _write_private(old_logos / "synthetic-extra.png", b"synthetic-extra")
            elif kind == "stage-namespace-ambiguous":
                stage_logos.mkdir(mode=0o700)
            else:
                shutil.rmtree(old_logos)
                shutil.rmtree(active_logos)

        error = _tampered_rollback(case, monkeypatch, tamper)
        assert detail in error.detail


# --- additional rollback intent branches -----------------------------------


def test_switch_should_refuse_stage_companion_created_during_plan_and_roll_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _ready_case(tmp_path, monkeypatch) as case:
        stage_wal = build_layout(case.config).db.artifact_path("stage", case.request_id, companion="-wal")
        real_plan = service_module.apply_fixed_activation_plan

        def create_stage_companion(path: Any, plan: Any, hook: Any, *, expected_plan_sha256: str) -> Any:
            result = real_plan(path, plan, hook, expected_plan_sha256=expected_plan_sha256)
            if plan.plan_kind == "target":
                _write_private(stage_wal, b"synthetic-stage-wal")
            return result

        monkeypatch.setattr(service_module, "apply_fixed_activation_plan", create_stage_companion)
        before = _project_rows(case.live)
        with pytest.raises(SystemRecoveryError) as caught:
            _apply(case)
        assert caught.value.code == SYSTEM_RECOVERY_INTEGRITY_FAILED
        assert case.control.get_request(case.request_id).phase == "rolling_back"
        assert _project_rows(case.live) == before


def test_rollback_should_complete_pending_park_intent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with _ready_case(tmp_path, monkeypatch) as case:
        old_db = build_layout(case.config).db.artifact_path("old", case.request_id)

        def tamper(_self: Any, *_args: Any, **_kwargs: Any) -> None:
            _control_exec(
                case.config,
                [
                    (
                        "UPDATE recovery_switch_intent SET result_code = 'intent',"
                        " actual_identity_sha256 = NULL, completed_at = NULL"
                        " WHERE request_id = ? AND resource_kind = 'database' AND action = 'park_old'"
                        " AND expected_identity_sha256 = ?",
                        (case.request_id, path_identity(old_db)),
                    )
                ],
            )

        outcome = _apply_with_target_failure(case, monkeypatch, tamper)
        assert outcome.phase == "rolled_back"
        assert case.control.get_request(case.request_id).phase == "rolled_back"


def test_rollback_should_refuse_unprovable_parked_database_identity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _ready_case(tmp_path, monkeypatch) as case:
        old_db = build_layout(case.config).db.artifact_path("old", case.request_id)

        def tamper(_self: Any, *_args: Any, **_kwargs: Any) -> None:
            _control_exec(
                case.config,
                [
                    (
                        "UPDATE recovery_switch_intent SET result_code = 'failed',"
                        " expected_identity_sha256 = ?, actual_identity_sha256 = ?"
                        " WHERE request_id = ? AND resource_kind = 'database' AND action = 'park_old'"
                        " AND expected_identity_sha256 = ?",
                        ("0" * 64, "0" * 64, case.request_id, path_identity(old_db)),
                    )
                ],
            )

        error = _tampered_rollback(case, monkeypatch, tamper)
        assert "旧产物身份无法由切换记录证明" in error.detail


@pytest.mark.parametrize("result_code", ["intent", "failed"])
def test_rollback_should_reconcile_target_active_intent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, result_code: str
) -> None:
    with _ready_case(tmp_path, monkeypatch) as case:

        def tamper(_self: Any, *_args: Any, **_kwargs: Any) -> None:
            active_identity = path_identity(case.live)
            _control_exec(
                case.config,
                [
                    (
                        "UPDATE recovery_switch_intent SET result_code = ?,"
                        " expected_identity_sha256 = ?, actual_identity_sha256 = ?, completed_at = NULL"
                        " WHERE request_id = ? AND resource_kind = 'database' AND action = 'activate_staged'"
                        " AND expected_identity_sha256 = ?",
                        (
                            result_code,
                            active_identity,
                            None if result_code == "intent" else active_identity,
                            case.request_id,
                            active_identity,
                        ),
                    )
                ],
            )

        outcome = _apply_with_target_failure(case, monkeypatch, tamper)
        assert outcome.phase == "rolled_back"
        assert case.control.get_request(case.request_id).phase == "rolled_back"


def _apply_with_target_failure(case: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, tamper: Any) -> Any:
    real_switch = SystemRecoveryService._switch_resources

    def switch_and_tamper(self: Any, *args: Any, **kwargs: Any) -> None:
        real_switch(self, *args, **kwargs)
        tamper(self, *args, **kwargs)

    monkeypatch.setattr(SystemRecoveryService, "_switch_resources", switch_and_tamper)
    service = _target_failing_service(case)
    return service.apply_recovery(case.request_id, previous_admin=case.actor, target_admin_proof=case.proof)


def test_rollback_should_restore_parked_companion_when_active_database_is_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _ready_case(tmp_path, monkeypatch) as case:
        before = _project_rows(case.live)
        real_switch = SystemRecoveryService._switch_resources

        def remove_active_after_switch(self: Any, *args: Any, **kwargs: Any) -> None:
            real_switch(self, *args, **kwargs)
            case.live.unlink()

        monkeypatch.setattr(SystemRecoveryService, "_switch_resources", remove_active_after_switch)
        _write_private(Path(str(case.live) + "-wal"), b"synthetic-original-wal")
        service = _target_failing_service(case)
        outcome = service.apply_recovery(case.request_id, previous_admin=case.actor, target_admin_proof=case.proof)
        assert outcome.phase == "rolled_back"
        assert case.control.get_request(case.request_id).phase == "rolled_back"
        assert _project_rows(case.live) == before


# --- coordinator and router boundary ---------------------------------------


REQUEST = "7" * 32


@contextmanager
def _accepted_for_coordinator(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[SimpleNamespace]:
    with reviews._full_set_case(tmp_path, monkeypatch) as case, isolated_engine(monkeypatch, case.config):
        connection = sqlite3.connect(case.config.db_path, isolation_level=None)
        connection.execute("UPDATE user SET hashed_password=? WHERE id=1", (hash_password("synthetic-pass-1"),))
        connection.close()
        case.session.bind_recovery_auth()
        publication = case.service.create_review(case.actor, **reviews._selector(case)).publication
        case.control.accept_request(
            case.actor,
            request_id=REQUEST,
            review_id=publication.review.review_id,
            token=publication.token,
            target_kind="full_set",
            target_id=case.set_id,
            expected_manifest_sha256=case.digest,
            compatibility_digest=reviews.COMPAT,
            contract_digest=reviews.CONTRACT,
        )
        case.hosts = []
        _install_jobs(monkeypatch, case.hosts)
        yield case


def _run_coordinator(case: SimpleNamespace) -> Any:
    async def scenario() -> Any:
        app = SimpleNamespace(state=SimpleNamespace())
        jobs.start_background_jobs(app)
        await asyncio.sleep(0)
        coordinator = RecoveryCoordinator(
            app,
            case.session,
            case.config,
            loop=asyncio.get_running_loop(),
            drain_seconds=20.0,
        )
        coordinator.start(REQUEST)
        assert await asyncio.to_thread(coordinator.join, 60)
        state = case.session.controller.snapshot()
        await jobs.stop_background_jobs(app)
        return state

    return asyncio.run(scenario())


def test_drain_interrupted_by_stop_should_mark_blocked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with _accepted_for_coordinator(tmp_path, monkeypatch) as case:
        entered = asyncio.Event()

        class _SlowAdapter:
            name = "synthetic-slow"

            async def stop_and_drain(self, _timeout: float) -> Any:
                entered.set()
                await asyncio.Event().wait()

        case.session.controller.register_drain_adapter(_SlowAdapter())

        async def scenario() -> Any:
            app = SimpleNamespace(state=SimpleNamespace())
            jobs.start_background_jobs(app)
            await asyncio.sleep(0)
            coordinator = RecoveryCoordinator(
                app,
                case.session,
                case.config,
                loop=asyncio.get_running_loop(),
                drain_seconds=20.0,
            )
            coordinator.start(REQUEST)
            for _ in range(1000):
                if entered.is_set():
                    break
                await asyncio.sleep(0.01)
            assert entered.is_set()
            coordinator.request_stop()
            assert await asyncio.to_thread(coordinator.join, 30)
            await jobs.stop_background_jobs(app)
            return coordinator

        asyncio.run(scenario())
        state = case.session.controller.snapshot()
        assert (state.state, state.admission_open, state.engine_allowed) == ("blocked", False, False)
        assert case.control.get_request(REQUEST).phase == "aborted_before_switch"


def test_post_fence_failure_should_leave_rolling_back_without_abort_transition(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    with _accepted_for_coordinator(tmp_path, monkeypatch) as case:
        real_switch = SystemRecoveryService._switch_resources

        def unrevoke_after_switch(self: Any, *args: Any, **kwargs: Any) -> None:
            real_switch(self, *args, **kwargs)
            connection = sqlite3.connect(case.config.db_path, isolation_level=None)
            connection.execute("UPDATE agent_credential SET revoked = 0")
            connection.close()

        monkeypatch.setattr(SystemRecoveryService, "_switch_resources", unrevoke_after_switch)
        state = _run_coordinator(case)
        assert (state.state, state.admission_open) == ("blocked", False)
        assert case.control.get_request(REQUEST).phase == "rolling_back"
        assert "system recovery stopped" not in caplog.text


@pytest.mark.parametrize(
    ("error", "status", "code"),
    [
        (
            recovery_auth.RecoveryAuthError(recovery_auth.RECOVERY_AUTH_PROOF_INPUT_INVALID),
            400,
            "SYSTEM_RECOVERY_INVALID_INPUT",
        ),
        (
            recovery_auth.RecoveryAuthError(recovery_auth.RECOVERY_AUTH_LIFECYCLE_LOST),
            409,
            "SYSTEM_RECOVERY_UNAVAILABLE",
        ),
        (SystemBackupError("SYSTEM_BACKUP_BUSY", "synthetic busy", 409), 409, "SYSTEM_RECOVERY_BUSY"),
    ],
)
def test_router_translate_should_map_boundary_failures(error: Exception, status: int, code: str) -> None:
    response = routes._translate(error)
    assert response.status_code == status
    assert json.loads(response.body)["code"] == code
    assert response.headers["content-type"].startswith("application/json")


def test_seconds_until_should_handle_invalid_and_naive_timestamps() -> None:
    assert routes._seconds_until("not-a-timestamp") == 0
    assert routes._seconds_until("2000-01-01T00:00:00") == 0
    future = (datetime.now(timezone.utc) + timedelta(seconds=30)).replace(tzinfo=None).isoformat()
    assert routes._seconds_until(future) > 0


def test_capability_should_report_not_production_when_capability_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with api_tests._application(tmp_path, monkeypatch) as api:
        monkeypatch.setattr(api.app.state.recovery_session, "capability", SimpleNamespace(available=False))
        capability = api_tests._call(api, "GET", "/capability")
        assert (capability.status_code, capability.json()["reason"]) == (200, "not_production")
        refused = api_tests._call(api, "POST", "/preview", json=api_tests._preview_body(api))
        assert (refused.status_code, refused.json()["code"]) == (409, "SYSTEM_RECOVERY_UNSUPPORTED")


def test_capability_should_report_unavailable_without_recovery_loop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with api_tests._application(tmp_path, monkeypatch) as api:
        monkeypatch.setattr(api.app.state, "recovery_loop", None, raising=False)
        capability = api_tests._call(api, "GET", "/capability")
        assert (capability.status_code, capability.json()["reason"]) == (200, "unavailable")
        refused = api_tests._call(api, "POST", "/preview", json=api_tests._preview_body(api))
        assert (refused.status_code, refused.json()["code"]) == (409, "SYSTEM_RECOVERY_UNSUPPORTED")


def test_confirm_should_refuse_missing_coordinator_without_accepting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with api_tests._application(tmp_path, monkeypatch) as api:
        preview = api_tests._previewed(api)
        monkeypatch.setattr(routes, "recovery_coordinator", lambda _app, _session: None)
        refused = api_tests._call(api, "POST", "/confirm", json=api_tests._confirm_body(preview))
        assert (refused.status_code, refused.json()["code"]) == (409, "SYSTEM_RECOVERY_UNSUPPORTED")
        assert api_tests._call(api, "GET", "/requests").json()["total"] == 0


def test_failed_start_and_abort_transition_should_report_outcome_unknown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with api_tests._application(tmp_path, monkeypatch) as api:
        preview = api_tests._previewed(api)

        def fail_start(_self: Any, _request_id: str) -> None:
            raise RuntimeError("synthetic thread failure")

        def fail_transition(_self: Any, _request_id: str, *, to_phase: str) -> None:
            raise RuntimeError("synthetic transition failure")

        monkeypatch.setattr(RecoveryCoordinator, "start", fail_start)
        monkeypatch.setattr(api_tests.SystemRecoveryControl, "transition_request", fail_transition)
        response = api_tests._call(api, "POST", "/confirm", json=api_tests._confirm_body(preview))
        assert (response.status_code, response.json()["code"]) == (500, "SYSTEM_RECOVERY_OUTCOME_UNKNOWN")
        assert api_tests._phase(api) == "accepted"


def test_router_service_readiness_callbacks_should_refuse_internal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with api_tests._application(tmp_path, monkeypatch) as api:
        control = api_tests.SystemRecoveryControl(api.case.config)
        try:
            service = routes._service(api.app.state.recovery_session, control)
            for callback in (
                service._callbacks.soft_revoke_agent_credentials,
                service._callbacks.verify_admin_readiness,
            ):
                with pytest.raises(SystemRecoveryError) as caught:
                    callback(None)
                assert (caught.value.code, caught.value.status, caught.value.detail) == (
                    SYSTEM_RECOVERY_INTERNAL,
                    500,
                    routes.INTERNAL_DETAIL,
                )
        finally:
            control.close()
