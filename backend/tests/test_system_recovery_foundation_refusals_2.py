"""Additional refusal and failure branch tests for C8 recovery foundation modules.

Complements ``test_system_recovery_foundation_refusals.py`` with generation,
protection, control and auth refusal states built from real synthetic SQLite
databases, directories and anchors under ``tmp_path``.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

import pytest

from src.config import AppConfig, DatabaseConfig, StorageConfig
from src.services import system_recovery_errors as recovery_errors
from src.services import system_recovery_generation as generation_module
from src.services import system_recovery_protection as protection_module
from src.services.system_backup_types import MAX_SET_BYTES
from src.services.system_recovery_control import SystemRecoveryControl, probe_control
from src.services.system_recovery_storage import build_layout
from src.services.system_recovery_generation import SystemRecoveryGenerationProvider
from src.services.system_recovery_protection import (
    capture_protection,
    load_protection,
    read_protection_snapshot,
    read_request_protection_metadata,
)
from src.services.system_recovery_types import (
    BLOCKED_COUNTER_MISMATCH,
    BLOCKED_INVALID_CONTROL,
    BLOCKED_INVALID_MARKER,
    BLOCKED_PATH,
    BLOCKED_PARTIAL_INIT,
    FRESH,
    INITIALIZED,
    MAX_MARKER_BYTES,
    PENDING_MARKER_ADVANCED,
    ActivationPlanDescriptor,
    GenerationSnapshot,
    RecoveryActor,
    TargetAdminProof,
    canonical_bytes,
)
from tests.recovery_control_helpers import FakeClock, direct_control_connect
from tests.recovery_lifecycle_helpers import (
    enable_synthetic_production,
    initialize_installation,
    seed_full_set_review_metadata,
)
from tests.recovery_storage_helpers import (
    configured_installation_id,
    make_config,
    seed_business_database,
)


def _assert_error(
    action: Callable[[], Any],
    code: str,
    detail: str | None = None,
    status: int | None = None,
) -> recovery_errors.SystemRecoveryError:
    with pytest.raises(recovery_errors.SystemRecoveryError) as caught:
        action()
    error = caught.value
    assert error.code == code
    if detail is not None:
        assert error.detail == detail
    if status is not None:
        assert error.status == status
    return error


def _config(root: Path, *, design_history_path: Path | None = None) -> AppConfig:
    root.mkdir(parents=True, exist_ok=True)
    os.chmod(root, 0o700)
    return AppConfig(
        database=DatabaseConfig(path=str(root / "data" / "crf_editor.db")),
        storage=StorageConfig(
            upload_path=str(root / "uploads"),
            design_history_path=str(design_history_path or (root / "design_history")),
            system_backup_path=str(root / "system_backups"),
        ),
    )


def _initialized(root: Path) -> tuple[AppConfig, FakeClock, Any, SystemRecoveryControl]:
    clock = FakeClock()
    config = _config(root)
    db_path = Path(config.db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(db_path.parent, 0o700)
    if not db_path.exists():
        connection = sqlite3.connect(str(db_path))
        connection.close()
        os.chmod(db_path, 0o600)
    provider = SystemRecoveryGenerationProvider(config, clock=clock)
    snapshot = provider.initialize()
    provider.close()
    control = SystemRecoveryControl(config, clock=clock)
    return config, clock, snapshot, control


def _protection_setup(root: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[AppConfig, Any, Any]:
    config = make_config(root)
    fixture = seed_business_database(config, project_revisions={1: 5})
    enable_synthetic_production(monkeypatch)
    snapshot = initialize_installation(config)
    return config, fixture, snapshot


def _protection_manifest_path(config: AppConfig, protection_id: str) -> Path:
    return Path(os.path.abspath(config.system_backup_root)) / "recovery" / "protection" / f"{protection_id}.json"


def _write_protection_manifest(config: AppConfig, protection_id: str, value: Any) -> str:
    path = _protection_manifest_path(config, protection_id)
    blob = canonical_bytes(value)
    path.write_bytes(blob)
    os.chmod(path, 0o600)
    return hashlib.sha256(blob).hexdigest()


def _synthetic_protection_manifest(
    config: AppConfig,
    protection_id: str = "2" * 32,
    request_id: str = "1" * 32,
) -> dict[str, Any]:
    return {
        "format": protection_module.PROTECTION_FORMAT,
        "protection_id": protection_id,
        "request_id": request_id,
        "created_at": "2026-12-17T12:00:00Z",
        "provenance": {
            "configured_installation_id": configured_installation_id(config),
            "installation_id": "a" * 32,
            "control_id": "b" * 32,
            "counter": 0,
            "generation": "c" * 64,
            "app_version": "1.0.0",
            "schema_fingerprint": "d" * 64,
        },
        "database": {
            "logical_name": "database/main.sqlite3",
            "sha256": "e" * 64,
            "bytes": 1,
        },
        "files": [],
        "projects": [],
    }


def _prepare_manifest_directory(config: AppConfig) -> None:
    root = Path(os.path.abspath(config.system_backup_root))
    directory = root / "recovery" / "protection"
    directory.mkdir(parents=True, exist_ok=True)
    for path in (root, root / "recovery", directory):
        os.chmod(path, 0o700)


# --- system_recovery_generation --------------------------------------------


@pytest.mark.parametrize("case", ["ancestor_unsearchable", "unreadable_directory", "symlink_namespace"])
def test_should_report_path_error_when_generation_namespace_is_unsafe(
    tmp_path: Path,
    case: str,
) -> None:
    root = tmp_path / "app"
    if case == "ancestor_unsearchable":
        blocked = root / "blocked"
        blocked.mkdir(parents=True)
        os.chmod(blocked, 0o000)
        config = _config(root, design_history_path=blocked / "history")
        try:
            inspection = generation_module.inspect_installation(config)
            assert inspection.state == BLOCKED_PATH
        finally:
            os.chmod(blocked, 0o700)
        assert generation_module.inspect_installation(config).state == FRESH
    elif case == "unreadable_directory":
        config = _config(root)
        uploads = root / "uploads"
        uploads.mkdir(parents=True)
        os.chmod(uploads, 0o000)
        try:
            inspection = generation_module.inspect_installation(config)
            assert inspection.state == BLOCKED_PATH
        finally:
            os.chmod(uploads, 0o700)
        assert generation_module.inspect_installation(config).state == FRESH
    else:
        config = _config(root)
        real = root / "history-real"
        real.mkdir()
        os.chmod(real, 0o700)
        (root / "design_history").symlink_to(real, target_is_directory=True)
        assert generation_module.inspect_installation(config).state == BLOCKED_PATH
        (root / "design_history").unlink()
        real.rmdir()
        assert generation_module.inspect_installation(config).state == FRESH


@pytest.mark.parametrize(
    "damage",
    ["non_dict", "bad_version", "bad_ids", "bad_counter", "non_canonical", "oversized", "unsafe_mode"],
)
def test_should_refuse_invalid_marker_and_allow_valid_retry(
    tmp_path: Path,
    damage: str,
) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path / "app")
    try:
        marker = generation_module.marker_path(config)
        original = marker.read_bytes()
        if damage == "non_dict":
            marker.write_bytes(b"[]")
        elif damage == "bad_version":
            payload = json.loads(original.decode("utf-8"))
            payload["version"] = 2
            marker.write_bytes(canonical_bytes(payload))
        elif damage == "bad_ids":
            payload = json.loads(original.decode("utf-8"))
            payload["installation_id"] = "z" * 32
            marker.write_bytes(canonical_bytes(payload))
        elif damage == "bad_counter":
            payload = json.loads(original.decode("utf-8"))
            payload["fence_counter"] = -1
            marker.write_bytes(canonical_bytes(payload))
        elif damage == "non_canonical":
            payload = json.loads(original.decode("utf-8"))
            marker.write_text(json.dumps(payload), encoding="utf-8")
        elif damage == "oversized":
            marker.write_bytes(b"x" * (MAX_MARKER_BYTES + 1))
        else:
            os.chmod(marker, 0o644)
        os.chmod(marker, 0o600 if damage != "unsafe_mode" else 0o644)

        inspection = generation_module.inspect_installation(config)
        assert inspection.state == BLOCKED_INVALID_MARKER
        _assert_error(
            lambda: SystemRecoveryGenerationProvider(config).load(),
            recovery_errors.SYSTEM_RECOVERY_ANCHOR_INVALID,
            "系统恢复安装锚点不合法",
            409,
        )
        marker.write_bytes(original)
        os.chmod(marker, 0o600)
        restored = generation_module.inspect_installation(config)
        assert restored.state == INITIALIZED
        assert restored.snapshot == snapshot
    finally:
        control.close()


def test_should_refuse_marker_when_parent_anchor_directory_is_unsafe(tmp_path: Path) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path / "app")
    try:
        marker = generation_module.marker_path(config)
        parent = marker.parent
        os.chmod(parent, 0o777)
        try:
            inspection = generation_module.inspect_installation(config)
            assert inspection.state == BLOCKED_INVALID_MARKER
        finally:
            os.chmod(parent, 0o700)
        restored = generation_module.inspect_installation(config)
        assert restored.state == INITIALIZED and restored.snapshot == snapshot
    finally:
        control.close()


def test_should_refuse_marker_when_reading_anchor_raises_os_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path / "app")
    real_read = generation_module.os.read
    try:

        def failing_read(fd: int, size: int) -> bytes:
            raise OSError("synthetic marker read failure")

        monkeypatch.setattr(generation_module.os, "read", failing_read)
        inspection = generation_module.inspect_installation(config)
        assert inspection.state == BLOCKED_INVALID_MARKER
        monkeypatch.setattr(generation_module.os, "read", real_read)
        restored = generation_module.inspect_installation(config)
        assert restored.state == INITIALIZED and restored.snapshot == snapshot
    finally:
        control.close()


def test_should_read_marker_as_absent_when_parent_does_not_exist(tmp_path: Path) -> None:
    config = _config(tmp_path / "app")
    assert generation_module.read_marker(config) is None
    assert generation_module.inspect_installation(config).state == FRESH


def test_should_cleanup_marker_and_report_partial_init_when_initial_marker_write_fails(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = _config(tmp_path / "app")
    provider = SystemRecoveryGenerationProvider(config)
    real_write = generation_module.os.write
    monkeypatch.setattr(generation_module.os, "write", lambda fd, data: 0)
    try:
        _assert_error(
            provider.initialize,
            recovery_errors.SYSTEM_RECOVERY_STORAGE_INVALID,
            "恢复控制存储不可用，请联系管理员",
            500,
        )
        marker = generation_module.marker_path(config)
        assert not marker.exists()
        assert generation_module.inspect_installation(config).state == BLOCKED_PARTIAL_INIT
        _assert_error(
            provider.snapshot,
            recovery_errors.SYSTEM_RECOVERY_NOT_INITIALIZED,
            "系统恢复代际尚未验证或已失效",
            409,
        )
    finally:
        monkeypatch.setattr(generation_module.os, "write", real_write)
        provider.close()


def test_should_cleanup_failed_fence_marker_and_recover_on_load(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path / "app")
    provider = SystemRecoveryGenerationProvider(config)
    try:
        assert provider.load() == snapshot
        marker = generation_module.marker_path(config)
        original = marker.read_bytes()
        real_write = generation_module.os.write
        monkeypatch.setattr(generation_module.os, "write", lambda fd, data: 0)
        try:
            _assert_error(
                provider.fence,
                recovery_errors.SYSTEM_RECOVERY_STORAGE_INVALID,
                "恢复控制存储不可用，请联系管理员",
                500,
            )
            assert marker.read_bytes() == original
            temps = [
                entry
                for entry in marker.parent.iterdir()
                if entry.name.startswith(generation_module.MARKER_TEMP_PREFIX)
            ]
            assert temps == []
        finally:
            monkeypatch.setattr(generation_module.os, "write", real_write)
        recovered = provider.load()
        assert recovered == snapshot
        committed = provider.fence()
        assert committed.counter == snapshot.counter + 1
    finally:
        provider.close()
        control.close()


def _prepare_pending_marker_advanced(
    config: AppConfig,
    monkeypatch: pytest.MonkeyPatch,
) -> SystemRecoveryGenerationProvider:
    provider = SystemRecoveryGenerationProvider(config)
    provider.load()
    real_complete = SystemRecoveryControl.complete_generation_fence
    state = {"failed": False}

    def flaky_complete(self: Any, *args: Any, **kwargs: Any) -> Any:
        if not state["failed"]:
            state["failed"] = True
            raise recovery_errors.SystemRecoveryError(
                recovery_errors.SYSTEM_RECOVERY_STORAGE_INVALID,
                "synthetic fence commit failure",
                500,
            )
        return real_complete(self, *args, **kwargs)

    monkeypatch.setattr(SystemRecoveryControl, "complete_generation_fence", flaky_complete)
    with pytest.raises(recovery_errors.SystemRecoveryError):
        provider.fence()
    assert generation_module.inspect_installation(config).pending_fence == PENDING_MARKER_ADVANCED
    return provider


@pytest.mark.parametrize(
    "tamper",
    ["missing", "directory", "mode", "oversized", "parse_mismatch", "open_error", "parent_unsafe"],
)
def test_should_refuse_marker_changed_before_pending_fence_completion(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    tamper: str,
) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path / "app")
    try:
        provider = _prepare_pending_marker_advanced(config, monkeypatch)
        marker = generation_module.marker_path(config)
        original = marker.read_bytes()
        real_read = SystemRecoveryControl.read_install_and_generation
        real_open = generation_module.os.open
        state: dict[str, Any] = {"patched_open": False}

        def tampered_read(self: Any) -> Any:
            result = real_read(self)
            if tamper == "missing":
                marker.unlink()
            elif tamper == "directory":
                marker.unlink()
                marker.mkdir()
                os.chmod(marker, 0o600)
            elif tamper == "mode":
                os.chmod(marker, 0o644)
            elif tamper == "oversized":
                marker.write_bytes(b"x" * (MAX_MARKER_BYTES + 1))
                os.chmod(marker, 0o600)
            elif tamper == "parse_mismatch":
                payload = json.loads(original.decode("utf-8"))
                payload["fence_counter"] = payload["fence_counter"] + 1
                marker.write_bytes(canonical_bytes(payload))
                os.chmod(marker, 0o600)
            elif tamper == "parent_unsafe":
                os.chmod(marker.parent, 0o777)
            else:

                def failing_open(path: Any, *args: Any, **kwargs: Any) -> int:
                    if path == generation_module.MARKER_NAME:
                        raise PermissionError("synthetic marker open failure")
                    return real_open(path, *args, **kwargs)

                monkeypatch.setattr(generation_module.os, "open", failing_open)
                state["patched_open"] = True
            return result

        monkeypatch.setattr(SystemRecoveryControl, "read_install_and_generation", tampered_read)
        if tamper == "parent_unsafe":
            _assert_error(
                provider.load,
                recovery_errors.SYSTEM_RECOVERY_STORAGE_INVALID,
                "恢复控制存储不可用，请联系管理员",
                500,
            )
            os.chmod(marker.parent, 0o700)
        else:
            _assert_error(
                provider.load,
                recovery_errors.SYSTEM_RECOVERY_ANCHOR_INVALID,
                "恢复安装锚点不合法",
                500,
            )
        monkeypatch.setattr(SystemRecoveryControl, "read_install_and_generation", real_read)
        if state["patched_open"]:
            monkeypatch.setattr(generation_module.os, "open", real_open)
        if tamper == "directory":
            marker.rmdir()
            marker.write_bytes(original)
            os.chmod(marker, 0o600)
        elif tamper == "missing":
            marker.write_bytes(original)
            os.chmod(marker, 0o600)
        elif tamper in {"mode", "oversized", "parse_mismatch"}:
            marker.write_bytes(original)
            os.chmod(marker, 0o600)
        assert provider.load().counter == snapshot.counter + 1
        assert generation_module.inspect_installation(config).pending_fence is None
    finally:
        control.close()


def test_should_refuse_inspect_when_generation_control_row_is_missing(tmp_path: Path) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path / "app")
    try:
        raw = direct_control_connect(config)
        try:
            raw.execute("DELETE FROM recovery_generation WHERE id = 1")
        finally:
            raw.close()
        inspection = generation_module.inspect_installation(config)
        assert inspection.state == BLOCKED_INVALID_CONTROL
        _assert_error(
            lambda: SystemRecoveryGenerationProvider(config).load(),
            recovery_errors.SYSTEM_RECOVERY_STORAGE_INVALID,
            "恢复控制存储状态不合法",
            409,
        )
        assert snapshot is not None
    finally:
        control.close()


def test_should_refuse_inspect_when_prepared_generation_counter_is_inconsistent(tmp_path: Path) -> None:
    config, _clock, _snapshot, control = _initialized(tmp_path / "app")
    try:
        raw = direct_control_connect(config)
        try:
            active = raw.execute("SELECT active_counter FROM recovery_generation WHERE id = 1").fetchone()[0]
            raw.execute(
                "UPDATE recovery_generation SET prepared_generation=?, prepared_counter=?, prepared_at=?,"
                " prepared_request_id=NULL WHERE id = 1",
                ("e" * 64, active + 5, "2026-12-17T12:00:00Z"),
            )
        finally:
            raw.close()
        inspection = generation_module.inspect_installation(config)
        assert inspection.state == BLOCKED_COUNTER_MISMATCH
        _assert_error(
            lambda: SystemRecoveryGenerationProvider(config).load(),
            recovery_errors.SYSTEM_RECOVERY_COUNTER_MISMATCH,
            "系统恢复代际计数不一致",
            409,
        )
    finally:
        control.close()


def test_should_refuse_orphan_c8_control_tables_without_install_row(tmp_path: Path) -> None:
    config, _clock, _snapshot, control = _initialized(tmp_path / "app")
    try:
        generation_module.marker_path(config).unlink()
        raw = direct_control_connect(config)
        try:
            raw.execute("DELETE FROM recovery_install WHERE id = 1")
        finally:
            raw.close()
        inspection = generation_module.inspect_installation(config)
        assert inspection.state == BLOCKED_INVALID_CONTROL
        _assert_error(
            lambda: SystemRecoveryGenerationProvider(config).load(),
            recovery_errors.SYSTEM_RECOVERY_STORAGE_INVALID,
            "恢复控制存储状态不合法",
            409,
        )
    finally:
        control.close()


def test_should_refuse_fresh_and_stale_generation_provider_calls(tmp_path: Path) -> None:
    fresh_config = _config(tmp_path / "fresh")
    fresh_provider = SystemRecoveryGenerationProvider(fresh_config)
    _assert_error(
        fresh_provider.load,
        recovery_errors.SYSTEM_RECOVERY_NOT_INITIALIZED,
        "系统恢复尚未初始化",
        409,
    )
    _assert_error(
        fresh_provider.fence,
        recovery_errors.SYSTEM_RECOVERY_NOT_INITIALIZED,
        "系统恢复代际尚未验证或已失效",
        409,
    )
    fresh_provider.close()

    config, _clock, snapshot, control = _initialized(tmp_path / "app")
    provider_a = SystemRecoveryGenerationProvider(config)
    provider_b = SystemRecoveryGenerationProvider(config)
    try:
        assert provider_a.load() == snapshot
        _assert_error(
            lambda: provider_a.fence(request_id="bad"),
            recovery_errors.SYSTEM_RECOVERY_GENERATION_MISMATCH,
            "恢复请求标识不合法",
            400,
        )
        provider_b.load()
        advanced = provider_b.fence()
        assert advanced.counter == snapshot.counter + 1
        _assert_error(
            provider_a.fence,
            recovery_errors.SYSTEM_RECOVERY_GENERATION_MISMATCH,
            "系统恢复代际已变化，请重新验证",
            409,
        )
        assert provider_a.load() == advanced
        assert provider_a.fence().counter == advanced.counter + 1
    finally:
        provider_a.close()
        provider_b.close()
        control.close()


# --- system_recovery_protection -------------------------------------------


def _manifest_case_values(config: AppConfig) -> dict[str, tuple[Any, str]]:
    pid = "2" * 32
    request_id = "1" * 32
    cases: dict[str, tuple[Any, str]] = {}

    def mutated(mutate: Callable[[dict[str, Any]], None]) -> Any:
        value = _synthetic_protection_manifest(config, pid, request_id)
        mutate(value)
        return value

    cases["bad_logical_name"] = (
        mutated(lambda v: v["files"].append({"logical_name": "bad\\name", "byte_count": 1, "sha256": "a" * 64})),
        "保护集文件逻辑名不合法",
    )
    cases["bad_org_logo_name"] = (
        mutated(
            lambda v: v["files"].append(
                {"logical_name": "organization-logos/sub/x.png", "byte_count": 1, "sha256": "a" * 64}
            )
        ),
        "机构 Logo 名称不合法",
    )
    cases["bad_history_name"] = (
        mutated(
            lambda v: v["files"].append(
                {"logical_name": "history/objects/bad/ecrf.docx", "byte_count": 1, "sha256": "a" * 64}
            )
        ),
        "历史原件逻辑名不合法",
    )
    cases["unknown_namespace"] = (
        mutated(lambda v: v["files"].append({"logical_name": "other/file.bin", "byte_count": 1, "sha256": "a" * 64})),
        "保护集包含未知逻辑命名空间",
    )
    cases["database_as_file"] = (
        mutated(
            lambda v: v["files"].append({"logical_name": "database/main.sqlite3", "byte_count": 1, "sha256": "a" * 64})
        ),
        "保护集包含未知逻辑命名空间",
    )
    cases["oversized_payload"] = (
        mutated(
            lambda v: v["files"].append(
                {
                    "logical_name": "logos/logo.png",
                    "byte_count": MAX_SET_BYTES + 1,
                    "sha256": "a" * 64,
                }
            )
        ),
        "保护集负载超出上限",
    )
    cases["bad_project_item"] = (
        mutated(lambda v: v["projects"].append({"project_id": 1})),
        "保护集项目项不合法",
    )
    return cases


@pytest.mark.parametrize(
    "case",
    [
        "non_dict",
        "bad_logical_name",
        "bad_org_logo_name",
        "bad_history_name",
        "unknown_namespace",
        "database_as_file",
        "oversized_payload",
        "bad_project_item",
    ],
)
def test_should_refuse_malformed_protection_manifest_structure(tmp_path: Path, case: str) -> None:
    config = _config(tmp_path / "app")
    _prepare_manifest_directory(config)
    pid = "2" * 32
    if case == "non_dict":
        value: Any = []
        detail = "保护集清单结构不合法"
    else:
        value, detail = _manifest_case_values(config)[case]
    digest = _write_protection_manifest(config, pid, value)
    snapshot = GenerationSnapshot("a" * 32, "b" * 32, 0, "c" * 64)

    _assert_error(
        lambda: load_protection(config, pid, digest, snapshot=snapshot),
        recovery_errors.SYSTEM_RECOVERY_INTEGRITY_FAILED,
        detail,
        422,
    )


@pytest.mark.parametrize(
    ("case", "detail"),
    [
        ("identity", "恢复代际快照身份不合法"),
        ("generation", "恢复代际快照标识不合法"),
        ("counter", "恢复代际快照计数不合法"),
    ],
)
def test_should_refuse_malformed_snapshot_shape_before_loading_protection(
    tmp_path: Path,
    case: str,
    detail: str,
) -> None:
    config = _config(tmp_path / "app")
    _prepare_manifest_directory(config)
    pid = "2" * 32
    value = _synthetic_protection_manifest(config, pid)
    digest = _write_protection_manifest(config, pid, value)
    if case == "identity":
        snapshot = GenerationSnapshot("bad", "b" * 32, 0, "c" * 64)
    elif case == "generation":
        snapshot = GenerationSnapshot("a" * 32, "b" * 32, 0, "bad")
    else:
        snapshot = GenerationSnapshot("a" * 32, "b" * 32, -1, "c" * 64)

    _assert_error(
        lambda: load_protection(config, pid, digest, snapshot=snapshot),
        recovery_errors.SYSTEM_RECOVERY_INTEGRITY_FAILED,
        detail,
        422,
    )


def test_should_refuse_non_snapshot_and_manifest_identity_mismatch(tmp_path: Path) -> None:
    config = _config(tmp_path / "app")
    _prepare_manifest_directory(config)
    pid = "2" * 32
    value = _synthetic_protection_manifest(config, pid)
    digest = _write_protection_manifest(config, pid, value)

    _assert_error(
        lambda: load_protection(config, pid, digest, snapshot="not-a-snapshot"),
        recovery_errors.SYSTEM_RECOVERY_INTEGRITY_FAILED,
        "恢复代际快照不合法",
        422,
    )
    value["protection_id"] = "3" * 32
    digest = _write_protection_manifest(config, pid, value)
    snapshot = GenerationSnapshot("a" * 32, "b" * 32, 0, "c" * 64)
    _assert_error(
        lambda: load_protection(config, pid, digest, snapshot=snapshot),
        recovery_errors.SYSTEM_RECOVERY_INTEGRITY_FAILED,
        "保护集标识不一致",
        422,
    )
    _assert_error(
        lambda: read_protection_snapshot(config, pid),
        recovery_errors.SYSTEM_RECOVERY_INTEGRITY_FAILED,
        "保护集标识不一致",
        422,
    )
    value["protection_id"] = pid
    value["provenance"]["configured_installation_id"] = "f" * 32
    digest = _write_protection_manifest(config, pid, value)
    _assert_error(
        lambda: load_protection(config, pid, digest, snapshot=snapshot),
        recovery_errors.SYSTEM_RECOVERY_INTEGRITY_FAILED,
        "保护集不属于当前安装",
        422,
    )


def test_should_refuse_protection_anchor_and_snapshot_mismatch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config, _fixture, snapshot = _protection_setup(tmp_path / "app", monkeypatch)
    marker = generation_module.marker_path(config)
    os.chmod(marker, 0o644)
    try:
        _assert_error(
            lambda: capture_protection(
                config,
                request_id="1" * 32,
                protection_id="2" * 32,
                snapshot=snapshot,
            ),
            recovery_errors.SYSTEM_RECOVERY_INTEGRITY_FAILED,
            "恢复安装锚点不可用",
            422,
        )
    finally:
        os.chmod(marker, 0o600)
    for bad_snapshot, detail in (
        (
            GenerationSnapshot("f" * 32, snapshot.control_id, snapshot.counter, snapshot.generation),
            "恢复代际快照与当前安装不一致",
        ),
        (
            GenerationSnapshot(snapshot.installation_id, snapshot.control_id, snapshot.counter, "f" * 64),
            "恢复代际快照与当前安装不一致",
        ),
    ):
        _assert_error(
            lambda bad=bad_snapshot: capture_protection(
                config,
                request_id="1" * 32,
                protection_id="2" * 32,
                snapshot=bad,
            ),
            recovery_errors.SYSTEM_RECOVERY_INTEGRITY_FAILED,
            detail,
            422,
        )
    descriptor = capture_protection(
        config,
        request_id="1" * 32,
        protection_id="2" * 32,
        snapshot=snapshot,
    )
    assert descriptor.protection_id == "2" * 32


def test_should_refuse_prepared_generation_incomplete_during_protection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, _fixture, snapshot = _protection_setup(tmp_path / "app", monkeypatch)
    raw = direct_control_connect(config)
    try:
        raw.execute(
            "UPDATE recovery_generation SET prepared_generation=?, prepared_counter=?, prepared_at=? WHERE id=1",
            (snapshot.generation, snapshot.counter + 1, "2026-12-17T12:00:00Z"),
        )
    finally:
        raw.close()
    _assert_error(
        lambda: capture_protection(
            config,
            request_id="1" * 32,
            protection_id="2" * 32,
            snapshot=snapshot,
        ),
        recovery_errors.SYSTEM_RECOVERY_INTEGRITY_FAILED,
        "恢复代际准备记录不完整",
        422,
    )


def test_should_refuse_protection_manifest_identity_provenance_and_historical_generation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config, _fixture, snapshot = _protection_setup(tmp_path / "app", monkeypatch)
    pid = "2" * 32
    descriptor = capture_protection(config, request_id="1" * 32, protection_id=pid, snapshot=snapshot)

    value = json.loads(_protection_manifest_path(config, pid).read_text(encoding="utf-8"))
    value["provenance"]["installation_id"] = "f" * 32
    digest = _write_protection_manifest(config, pid, value)
    _assert_error(
        lambda: load_protection(config, pid, digest, snapshot=snapshot),
        recovery_errors.SYSTEM_RECOVERY_INTEGRITY_FAILED,
        "保护集安装或控制身份与当前安装不一致",
        422,
    )

    value = json.loads(_protection_manifest_path(config, pid).read_text(encoding="utf-8"))
    value["provenance"]["installation_id"] = snapshot.installation_id
    value["provenance"]["generation"] = "f" * 64
    digest = _write_protection_manifest(config, pid, value)
    _assert_error(
        lambda: load_protection(config, pid, digest, snapshot=snapshot),
        recovery_errors.SYSTEM_RECOVERY_INTEGRITY_FAILED,
        "保护集同代际标识与可信快照不一致",
        422,
    )

    value = json.loads(_protection_manifest_path(config, pid).read_text(encoding="utf-8"))
    value["provenance"]["generation"] = snapshot.generation
    value["provenance"]["counter"] = snapshot.counter
    _write_protection_manifest(config, pid, value)
    marker = generation_module.marker_path(config)
    payload = json.loads(marker.read_text(encoding="utf-8"))
    payload["fence_counter"] = snapshot.counter + 1
    marker.write_bytes(canonical_bytes(payload))
    os.chmod(marker, 0o600)
    raw = direct_control_connect(config)
    try:
        raw.execute("UPDATE recovery_generation SET active_counter = ? WHERE id = 1", (snapshot.counter + 1,))
    finally:
        raw.close()
    trusted = GenerationSnapshot(
        snapshot.installation_id, snapshot.control_id, snapshot.counter + 1, snapshot.generation
    )
    _assert_error(
        lambda: load_protection(config, pid, descriptor.manifest_sha256, snapshot=trusted),
        recovery_errors.SYSTEM_RECOVERY_INTEGRITY_FAILED,
        "保护集历史代际标识与当前代际重复",
        422,
    )


@pytest.mark.parametrize("kind", ["file", "symlink"])
def test_should_refuse_protection_namespace_directory_replacement_and_renamed_file(
    tmp_path: Path,
    kind: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config, fixture, snapshot = _protection_setup(tmp_path / "app", monkeypatch)
    pid = "2" * 32
    descriptor = capture_protection(config, request_id="1" * 32, protection_id=pid, snapshot=snapshot)
    layout = build_layout(config)
    logos_dir = layout.spec("logos").artifact_path("protection", pid)
    if kind == "file":
        logos_dir.rename(logos_dir.parent / "saved-dir")
        logos_dir.write_bytes(b"not-a-directory")
        try:
            _assert_error(
                lambda: load_protection(config, pid, descriptor.manifest_sha256, snapshot=snapshot),
                recovery_errors.SYSTEM_RECOVERY_INTEGRITY_FAILED,
                "保护集命名空间目录不合法",
                422,
            )
        finally:
            logos_dir.unlink()
            (logos_dir.parent / "saved-dir").rename(logos_dir)
    else:
        logos_dir.rename(logos_dir.parent / "saved-dir")
        logos_dir.symlink_to(logos_dir.parent / "saved-dir", target_is_directory=True)
        try:
            _assert_error(
                lambda: load_protection(config, pid, descriptor.manifest_sha256, snapshot=snapshot),
                recovery_errors.SYSTEM_RECOVERY_INTEGRITY_FAILED,
                "保护集命名空间目录不合法",
                422,
            )
        finally:
            logos_dir.unlink()
            (logos_dir.parent / "saved-dir").rename(logos_dir)
    original = logos_dir / fixture.logo_name
    renamed = logos_dir / "renamed.png"
    original.rename(renamed)
    try:
        _assert_error(
            lambda: load_protection(config, pid, descriptor.manifest_sha256, snapshot=snapshot),
            recovery_errors.SYSTEM_RECOVERY_INTEGRITY_FAILED,
            "保护集包含未声明文件",
            422,
        )
    finally:
        renamed.rename(original)
    assert load_protection(config, pid, descriptor.manifest_sha256, snapshot=snapshot).source_id == pid


def test_should_refuse_unreadable_manifest_and_keep_unsafe_manifest_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, _fixture, snapshot = _protection_setup(tmp_path / "app", monkeypatch)
    pid = "2" * 32
    descriptor = capture_protection(config, request_id="1" * 32, protection_id=pid, snapshot=snapshot)
    manifest_path = _protection_manifest_path(config, pid)
    original = manifest_path.read_bytes()
    manifest_path.unlink()
    manifest_path.mkdir()
    os.chmod(manifest_path, 0o600)
    try:
        _assert_error(
            lambda: load_protection(config, pid, descriptor.manifest_sha256, snapshot=snapshot),
            recovery_errors.SYSTEM_RECOVERY_INTEGRITY_FAILED,
            "恢复辅助文件不可读取或校验失败",
            422,
        )
    finally:
        manifest_path.rmdir()
        manifest_path.write_bytes(original)
        os.chmod(manifest_path, 0o600)
    assert load_protection(config, pid, descriptor.manifest_sha256, snapshot=snapshot).source_id == pid


def test_should_refuse_protection_capture_when_database_cannot_be_captured(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config, _fixture, snapshot = _protection_setup(tmp_path / "app", monkeypatch)
    db_path = Path(config.db_path)
    original = db_path.read_bytes()
    db_path.unlink()
    try:
        _assert_error(
            lambda: capture_protection(config, request_id="1" * 32, protection_id="2" * 32, snapshot=snapshot),
            recovery_errors.SYSTEM_RECOVERY_INTEGRITY_FAILED,
            "当前业务数据库不可读取",
            422,
        )
    finally:
        db_path.write_bytes(original)
        os.chmod(db_path, 0o600)
    db_path.write_bytes(b"not-a-sqlite-database")
    try:
        _assert_error(
            lambda: capture_protection(config, request_id="1" * 32, protection_id="2" * 32, snapshot=snapshot),
            recovery_errors.SYSTEM_RECOVERY_INTEGRITY_FAILED,
            "无法捕获一致的业务数据库副本",
            422,
        )
    finally:
        db_path.write_bytes(original)
    descriptor = capture_protection(config, request_id="1" * 32, protection_id="2" * 32, snapshot=snapshot)
    assert descriptor.protection_id == "2" * 32


def test_should_cancel_protection_capture_on_stop_and_allow_retry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, _fixture, snapshot = _protection_setup(tmp_path / "app", monkeypatch)
    calls = {"n": 0}

    def stop() -> bool:
        calls["n"] += 1
        return calls["n"] >= 15

    _assert_error(
        lambda: capture_protection(
            config,
            request_id="1" * 32,
            protection_id="2" * 32,
            snapshot=snapshot,
            stop=stop,
        ),
        recovery_errors.SYSTEM_RECOVERY_INTEGRITY_FAILED,
        "恢复操作已取消",
        409,
    )
    layout = build_layout(config)
    assert not layout.db.artifact_path("protection", "2" * 32).exists()
    assert not _protection_manifest_path(config, "2" * 32).exists()
    descriptor = capture_protection(config, request_id="1" * 32, protection_id="2" * 32, snapshot=snapshot)
    assert descriptor.protection_id == "2" * 32


def test_should_cleanup_created_protection_artifacts_when_chmod_or_mkdir_fails(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config, _fixture, snapshot = _protection_setup(tmp_path / "app", monkeypatch)
    pid = "2" * 32
    real_chmod = protection_module.os.chmod

    def failing_chmod(path: Any, mode: int) -> None:
        if str(path).endswith("db.sqlite3"):
            raise OSError("synthetic chmod failure")
        real_chmod(path, mode)

    monkeypatch.setattr(protection_module.os, "chmod", failing_chmod)
    _assert_error(
        lambda: capture_protection(config, request_id="1" * 32, protection_id=pid, snapshot=snapshot),
        recovery_errors.SYSTEM_RECOVERY_STORAGE_INVALID,
        "无法设置保护集数据库权限",
        500,
    )
    monkeypatch.setattr(protection_module.os, "chmod", real_chmod)

    upload = Path(config.upload_path)
    upload.mkdir(parents=True, exist_ok=True)
    os.chmod(upload, 0o700)
    os.chmod(upload, 0o500)
    try:
        _assert_error(
            lambda: capture_protection(config, request_id="1" * 32, protection_id=pid, snapshot=snapshot),
            recovery_errors.SYSTEM_RECOVERY_STORAGE_INVALID,
            "无法创建保护集目录",
            500,
        )
    finally:
        os.chmod(upload, 0o700)
    layout = build_layout(config)
    assert not layout.db.artifact_path("protection", pid).exists()
    assert not _protection_manifest_path(config, pid).exists()
    descriptor = capture_protection(config, request_id="1" * 32, protection_id=pid, snapshot=snapshot)
    assert descriptor.protection_id == pid


def test_should_return_capture_when_scratch_cleanup_fails(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config, _fixture, snapshot = _protection_setup(tmp_path / "app", monkeypatch)
    calls = {"n": 0}

    def failing_rmtree(path: Any, *args: Any, **kwargs: Any) -> None:
        calls["n"] += 1
        raise OSError("synthetic scratch cleanup failure")

    monkeypatch.setattr(protection_module.shutil, "rmtree", failing_rmtree)
    descriptor = capture_protection(
        config,
        request_id="1" * 32,
        protection_id="2" * 32,
        snapshot=snapshot,
    )
    assert descriptor.protection_id == "2" * 32
    assert calls["n"] == 1


def test_should_refuse_protection_lookup_with_symlinked_or_unreadable_directory(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config, _fixture, _snapshot = _protection_setup(tmp_path / "app", monkeypatch)
    root = Path(os.path.abspath(config.system_backup_root))
    directory = root / "recovery" / "protection"
    directory.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(root, 0o700)
    os.chmod(root / "recovery", 0o700)
    real = root / "recovery" / "real-protection"
    real.mkdir()
    os.chmod(real, 0o700)
    directory.symlink_to(real, target_is_directory=True)
    _assert_error(
        lambda: read_request_protection_metadata(config, "1" * 32),
        recovery_errors.SYSTEM_RECOVERY_INTEGRITY_FAILED,
        "保护集目录不可安全访问",
        422,
    )
    directory.unlink()
    directory.mkdir()
    os.chmod(directory, 0o700)
    real_listdir = protection_module.os.listdir

    def failing_listdir(path: Any) -> list[str]:
        raise OSError("synthetic listdir failure")

    monkeypatch.setattr(protection_module.os, "listdir", failing_listdir)
    try:
        _assert_error(
            lambda: read_request_protection_metadata(config, "1" * 32),
            recovery_errors.SYSTEM_RECOVERY_INTEGRITY_FAILED,
            "保护集目录不可读取",
            422,
        )
    finally:
        monkeypatch.setattr(protection_module.os, "listdir", real_listdir)
    _assert_error(
        lambda: read_request_protection_metadata(config, "1" * 32),
        recovery_errors.SYSTEM_RECOVERY_NOT_FOUND,
        "恢复请求缺少唯一的保护集",
        404,
    )


def test_should_refuse_protection_directory_manifest_name_mismatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, _fixture, snapshot = _protection_setup(tmp_path / "app", monkeypatch)
    pid = "2" * 32
    capture_protection(config, request_id="1" * 32, protection_id=pid, snapshot=snapshot)
    value = json.loads(_protection_manifest_path(config, pid).read_text(encoding="utf-8"))
    value["protection_id"] = "3" * 32
    _write_protection_manifest(config, pid, value)
    _assert_error(
        lambda: read_request_protection_metadata(config, "1" * 32),
        recovery_errors.SYSTEM_RECOVERY_INTEGRITY_FAILED,
        "保护集清单命名不一致",
        422,
    )


# --- system_recovery_control ----------------------------------------------


def _actor(generation: str, **overrides: Any) -> RecoveryActor:
    values: dict[str, Any] = {
        "user_id": 1,
        "username": "admin",
        "auth_version": 3,
        "generation": generation,
    }
    values.update(overrides)
    return RecoveryActor(**values)


def _proof(**overrides: Any) -> TargetAdminProof:
    values: dict[str, Any] = {
        "target_user_id": 7,
        "target_username": "backup-admin",
        "verified_at": "2026-12-17T12:00:00Z",
    }
    values.update(overrides)
    return TargetAdminProof(**values)


def _publish(
    control: SystemRecoveryControl,
    config: AppConfig,
    actor: RecoveryActor,
    *,
    target_id: str = "c" * 32,
    manifest: str = "d" * 64,
    proof: Any | None = None,
) -> Any:
    seed_full_set_review_metadata(config, target_id, manifest_sha256=manifest)
    return control.publish_review(
        actor,
        target_kind="full_set",
        target_id=target_id,
        expected_manifest_sha256=manifest,
        compatibility_digest="e" * 64,
        contract_digest="f" * 64,
        proof=_proof() if proof is None else proof,
    )


def _accept_kwargs(publication: Any, **overrides: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "request_id": "1" * 32,
        "review_id": publication.review.review_id,
        "token": publication.token,
        "target_kind": "full_set",
        "target_id": "c" * 32,
        "expected_manifest_sha256": "d" * 64,
        "compatibility_digest": "e" * 64,
        "contract_digest": "f" * 64,
    }
    values.update(overrides)
    return values


def _accepted_request(
    control: SystemRecoveryControl,
    config: AppConfig,
    actor: RecoveryActor,
    request_id: str = "1" * 32,
) -> Any:
    publication = _publish(control, config, actor)
    return control.accept_request(actor, **_accept_kwargs(publication, request_id=request_id))


def _exec_control_sql(config: AppConfig, statements: list[tuple[str, tuple[Any, ...]]]) -> None:
    connection = direct_control_connect(config)
    try:
        connection.execute("PRAGMA ignore_check_constraints = ON")
        connection.execute("PRAGMA foreign_keys = OFF")
        for statement, params in statements:
            connection.execute(statement, params)
    finally:
        connection.close()


def test_should_validate_actor_and_proof_fields_before_publishing_review(tmp_path: Path) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path / "app")
    try:
        actor = _actor(snapshot.generation)
        invalid_actors = (
            _actor(snapshot.generation, user_id=0),
            _actor(snapshot.generation, auth_version=-1),
        )
        for bad_actor in invalid_actors:
            _assert_error(
                lambda bad=bad_actor: control.publish_review(
                    bad,
                    target_kind="full_set",
                    target_id="c" * 32,
                    expected_manifest_sha256="d" * 64,
                    compatibility_digest="e" * 64,
                    contract_digest="f" * 64,
                    proof=_proof(),
                ),
                recovery_errors.SYSTEM_RECOVERY_INVALID_INPUT,
                "恢复操作参数不合法",
                400,
            )
        for bad_proof in (
            object(),
            _proof(target_user_id=0),
            _proof(target_username=""),
            _proof(verified_at=""),
        ):
            _assert_error(
                lambda bad=bad_proof: control.publish_review(
                    actor,
                    target_kind="full_set",
                    target_id="c" * 32,
                    expected_manifest_sha256="d" * 64,
                    compatibility_digest="e" * 64,
                    contract_digest="f" * 64,
                    proof=bad,
                ),
                recovery_errors.SYSTEM_RECOVERY_INVALID_INPUT,
                "恢复操作参数不合法",
                400,
            )
        publication = _publish(control, config, actor)
        assert publication.review.actor_user_id == 1
    finally:
        control.close()


def test_should_reject_invalid_token_plan_switch_and_rollback_arguments(tmp_path: Path) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path / "app")
    try:
        actor = _actor(snapshot.generation)
        _assert_error(
            lambda: control.accept_request(
                actor,
                request_id="1" * 32,
                review_id="2" * 32,
                token="",
                target_kind="full_set",
                target_id="c" * 32,
                expected_manifest_sha256="d" * 64,
                compatibility_digest="e" * 64,
                contract_digest="f" * 64,
            ),
            recovery_errors.SYSTEM_RECOVERY_INVALID_INPUT,
            "恢复操作参数不合法",
            400,
        )
        _assert_error(
            lambda: control.record_activation_plan("1" * 32, "not-a-plan"),
            recovery_errors.SYSTEM_RECOVERY_INVALID_INPUT,
            "恢复操作参数不合法",
            400,
        )
        bad_plan = ActivationPlanDescriptor(
            plan_kind="unknown",
            plan_id="a" * 32,
            plan_sha256="b" * 64,
            byte_length=10,
            binding_digest="c" * 64,
        )
        _assert_error(
            lambda: control.record_activation_plan("1" * 32, bad_plan),
            recovery_errors.SYSTEM_RECOVERY_INVALID_INPUT,
            "恢复操作参数不合法",
            400,
        )
        _assert_error(
            lambda: control.complete_switch_intent(
                "1" * 32,
                0,
                actual_identity_sha256="a" * 64,
                verified=True,
            ),
            recovery_errors.SYSTEM_RECOVERY_INVALID_INPUT,
            "恢复操作参数不合法",
            400,
        )
        _assert_error(
            lambda: control.complete_switch_intent(
                "1" * 32,
                1,
                actual_identity_sha256="a" * 64,
                verified="yes",
            ),
            recovery_errors.SYSTEM_RECOVERY_INVALID_INPUT,
            "恢复操作参数不合法",
            400,
        )
        _assert_error(
            lambda: control.fail_rollback_attempt("1" * 32, 0, detail_code="rollback_failed"),
            recovery_errors.SYSTEM_RECOVERY_INVALID_INPUT,
            "恢复操作参数不合法",
            400,
        )
        _assert_error(
            lambda: control.complete_rollback_attempt("1" * 32, 0),
            recovery_errors.SYSTEM_RECOVERY_INVALID_INPUT,
            "恢复操作参数不合法",
            400,
        )
        accepted = _accepted_request(control, config, actor)
        request_id = accepted.request.request_id
        plan = ActivationPlanDescriptor(
            plan_kind="target",
            plan_id="a" * 32,
            plan_sha256="b" * 64,
            byte_length=10,
            binding_digest="c" * 64,
        )
        recorded = control.record_activation_plan(request_id, plan)
        assert recorded.plan_kind == "target"
    finally:
        control.close()


def test_should_normalize_naive_clock_in_control_operations(tmp_path: Path) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path / "app")
    control.close()
    naive = SystemRecoveryControl(config, clock=lambda: datetime(2026, 12, 17, 12, 0, 0))
    try:
        publication = _publish(naive, config, _actor(snapshot.generation))
        assert publication.review.created_at == "2026-12-17T12:00:00Z"
    finally:
        naive.close()


def test_should_reject_invalid_proof_actor_ids_and_reserve_valid_slot(tmp_path: Path) -> None:
    _config_obj, _clock, _snapshot, control = _initialized(tmp_path / "app")
    try:
        _assert_error(
            lambda: control.check_proof_allowed(0),
            recovery_errors.SYSTEM_RECOVERY_INVALID_INPUT,
            "恢复操作参数不合法",
            400,
        )
        _assert_error(
            lambda: control.reserve_proof_attempt(0),
            recovery_errors.SYSTEM_RECOVERY_INVALID_INPUT,
            "恢复操作参数不合法",
            400,
        )
        _assert_error(
            lambda: control.release_proof_reservation(0, actor_user_id=1),
            recovery_errors.SYSTEM_RECOVERY_INVALID_INPUT,
            "恢复操作参数不合法",
            400,
        )
        _assert_error(
            lambda: control.record_proof_failure(0),
            recovery_errors.SYSTEM_RECOVERY_INVALID_INPUT,
            "恢复操作参数不合法",
            400,
        )
        reservation = control.reserve_proof_attempt(1)
        control.release_proof_reservation(reservation.reservation_id, actor_user_id=1)
        assert control.reserve_proof_attempt(1).actor_user_id == 1
    finally:
        control.close()


@pytest.mark.parametrize(
    "mutation",
    [
        "install_state",
        "install_ids",
        "active_generation",
        "active_counter",
        "prepared_stray",
        "prepared_same",
        "prepared_request",
    ],
)
def test_should_refuse_corrupt_install_generation_rows_in_request_fence(
    tmp_path: Path,
    mutation: str,
) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path / "app")
    try:
        actor = _actor(snapshot.generation)
        accepted = _accepted_request(control, config, actor)
        request_id = accepted.request.request_id
        marker = generation_module.marker_path(config)
        marker_before = marker.read_bytes()
        statements = {
            "install_state": [("UPDATE recovery_install SET state='prepared' WHERE id=1", ())],
            "install_ids": [("UPDATE recovery_install SET installation_id='bad' WHERE id=1", ())],
            "active_generation": [("UPDATE recovery_generation SET active_generation='bad' WHERE id=1", ())],
            "active_counter": [("UPDATE recovery_generation SET active_counter=-1 WHERE id=1", ())],
            "prepared_stray": [("UPDATE recovery_generation SET prepared_counter=1 WHERE id=1", ())],
            "prepared_same": [
                (
                    "UPDATE recovery_generation SET prepared_generation=active_generation,"
                    " prepared_counter=active_counter+1, prepared_at='2026-12-17T12:00:00Z' WHERE id=1",
                    (),
                )
            ],
            "prepared_request": [
                (
                    "UPDATE recovery_generation SET prepared_generation=?, prepared_counter=active_counter+1,"
                    " prepared_at='2026-12-17T12:00:00Z', prepared_request_id='bad' WHERE id=1",
                    ("e" * 64,),
                )
            ],
        }[mutation]
        _exec_control_sql(config, statements)
        _assert_error(
            lambda: control.get_request_fence(request_id),
            recovery_errors.SYSTEM_RECOVERY_STORAGE_INVALID,
            "恢复控制存储不可用，请联系管理员",
            500,
        )
        assert marker.read_bytes() == marker_before
    finally:
        control.close()


@pytest.mark.parametrize(
    "mutation",
    [
        "install_state",
        "install_ids",
        "active_generation",
        "active_counter",
        "prepared_generation",
        "prepared_counter",
    ],
)
def test_should_refuse_corrupt_control_rows_in_probe(tmp_path: Path, mutation: str) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path / "app")
    try:
        statements = {
            "install_state": [("UPDATE recovery_install SET state='invalid' WHERE id=1", ())],
            "install_ids": [("UPDATE recovery_install SET control_id='bad' WHERE id=1", ())],
            "active_generation": [("UPDATE recovery_generation SET active_generation='bad' WHERE id=1", ())],
            "active_counter": [("UPDATE recovery_generation SET active_counter=-1 WHERE id=1", ())],
            "prepared_generation": [
                (
                    "UPDATE recovery_generation SET prepared_generation='bad', prepared_counter=1,"
                    " prepared_at='2026-12-17T12:00:00Z' WHERE id=1",
                    (),
                )
            ],
            "prepared_counter": [
                (
                    "UPDATE recovery_generation SET prepared_generation=?, prepared_counter=-1,"
                    " prepared_at='2026-12-17T12:00:00Z' WHERE id=1",
                    ("e" * 64,),
                )
            ],
        }[mutation]
        _exec_control_sql(config, statements)
        _assert_error(
            lambda: probe_control(config),
            recovery_errors.SYSTEM_RECOVERY_STORAGE_INVALID,
            "恢复控制存储不可用，请联系管理员",
            500,
        )
        assert snapshot is not None
    finally:
        control.close()


@pytest.mark.parametrize("case", ["empty_root", "symlink_root", "control_symlink", "control_mode"])
def test_should_probe_empty_and_unsafe_control_layout(tmp_path: Path, case: str) -> None:
    config = _config(tmp_path / "app")
    root = Path(os.path.abspath(config.system_backup_root))
    if case == "empty_root":
        root.mkdir(parents=True)
        os.chmod(root, 0o700)
        probe = probe_control(config)
        assert probe.present is False and probe.c7_present is False
        return
    if case == "symlink_root":
        real = tmp_path / "real-backups"
        real.mkdir()
        os.chmod(real, 0o700)
        root.symlink_to(real, target_is_directory=True)
        _assert_error(
            lambda: probe_control(config),
            recovery_errors.SYSTEM_RECOVERY_STORAGE_INVALID,
            "恢复控制根目录不可安全访问",
            500,
        )
        return
    root.mkdir(parents=True)
    os.chmod(root, 0o700)
    if case == "control_symlink":
        target = tmp_path / "real-control.sqlite3"
        target.write_bytes(b"x")
        os.chmod(target, 0o600)
        (root / "control.sqlite3").symlink_to(target)
        _assert_error(
            lambda: probe_control(config),
            recovery_errors.SYSTEM_RECOVERY_STORAGE_INVALID,
            "恢复控制文件不合法",
            500,
        )
        return
    control_file = root / "control.sqlite3"
    control_file.write_bytes(b"x")
    os.chmod(control_file, 0o644)
    _assert_error(
        lambda: probe_control(config),
        recovery_errors.SYSTEM_RECOVERY_STORAGE_INVALID,
        "恢复控制文件权限不安全",
        500,
    )


def test_should_reject_invalid_control_state_operations_and_missing_rows(tmp_path: Path) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path / "app")
    try:
        actor = _actor(snapshot.generation)
        accepted = _accepted_request(control, config, actor)
        request_id = accepted.request.request_id
        _exec_control_sql(config, [("UPDATE recovery_request SET phase='switching' WHERE request_id=?", (request_id,))])
        _assert_error(
            lambda: control.complete_switch_intent(
                request_id,
                1,
                actual_identity_sha256="a" * 64,
                verified=True,
            ),
            recovery_errors.SYSTEM_RECOVERY_NOT_FOUND,
            "恢复请求不存在",
            404,
        )
        _assert_error(
            lambda: control.activate_retained_pair("f" * 32, protection_id="a" * 32, old_generation_id="b" * 32),
            recovery_errors.SYSTEM_RECOVERY_NOT_FOUND,
            "恢复请求不存在",
            404,
        )
        _assert_error(
            control.create_prepared_install,
            recovery_errors.SYSTEM_RECOVERY_STALE_STATE,
            "恢复安装已初始化或部分初始化",
            409,
        )
        _assert_error(
            control.commit_install_initialized,
            recovery_errors.SYSTEM_RECOVERY_STALE_STATE,
            "恢复安装状态不允许初始提交",
            409,
        )
        _assert_error(
            control.abort_generation_fence,
            recovery_errors.SYSTEM_RECOVERY_STALE_STATE,
            "没有未完成的代际准备记录",
            409,
        )
        prepared = control.prepare_generation_fence()
        _assert_error(
            lambda: control.complete_generation_fence(expected_counter=prepared.counter + 5),
            recovery_errors.SYSTEM_RECOVERY_GENERATION_MISMATCH,
            "恢复代际计数与准备记录不一致",
            409,
        )
        _assert_error(
            lambda: control.complete_generation_fence(
                expected_counter=prepared.counter,
                expected_generation="0" * 64,
            ),
            recovery_errors.SYSTEM_RECOVERY_GENERATION_MISMATCH,
            "恢复代际标识与准备记录不一致",
            409,
        )
        committed = control.complete_generation_fence(
            expected_counter=prepared.counter,
            expected_generation=prepared.generation,
        )
        assert committed.counter == snapshot.counter + 1
        _assert_error(
            control.abort_generation_fence,
            recovery_errors.SYSTEM_RECOVERY_STALE_STATE,
            "没有未完成的代际准备记录",
            409,
        )
        _exec_control_sql(
            config,
            [
                (
                    "UPDATE recovery_generation SET prepared_generation=?, prepared_counter=active_counter+1,"
                    " prepared_at='2026-12-17T12:00:00Z', prepared_request_id=? WHERE id=1",
                    ("f" * 64, request_id),
                )
            ],
        )
        _exec_control_sql(
            config,
            [
                (
                    "UPDATE recovery_request SET phase='aborted_before_switch', outcome='aborted_before_switch'"
                    " WHERE request_id=?",
                    (request_id,),
                )
            ],
        )
        _assert_error(
            control.abort_generation_fence,
            recovery_errors.SYSTEM_RECOVERY_STALE_STATE,
            "恢复请求已进入终态，不能清除未完成的代际准备",
            409,
        )
        _exec_control_sql(config, [("DELETE FROM recovery_generation WHERE id=1", ())])
        _assert_error(
            control.read_install_and_generation,
            recovery_errors.SYSTEM_RECOVERY_NOT_INITIALIZED,
            "系统恢复尚未初始化",
            409,
        )
        _assert_error(
            control.commit_install_initialized,
            recovery_errors.SYSTEM_RECOVERY_STORAGE_INVALID,
            "恢复控制存储不可用，请联系管理员",
            500,
        )
        _assert_error(
            control.prepare_generation_fence,
            recovery_errors.SYSTEM_RECOVERY_NOT_INITIALIZED,
            "系统恢复尚未初始化",
            409,
        )
    finally:
        control.close()


def test_should_reject_generation_fence_when_install_not_initialized_or_prepared(tmp_path: Path) -> None:
    config, _clock, _snapshot, control = _initialized(tmp_path / "app")
    try:
        _exec_control_sql(config, [("UPDATE recovery_install SET state='prepared' WHERE id=1", ())])
        _assert_error(
            control.prepare_generation_fence,
            recovery_errors.SYSTEM_RECOVERY_NOT_INITIALIZED,
            "系统恢复尚未初始化",
            409,
        )
        _assert_error(
            control.complete_generation_fence,
            recovery_errors.SYSTEM_RECOVERY_NOT_INITIALIZED,
            "系统恢复尚未初始化",
            409,
        )
        _assert_error(
            control.abort_generation_fence,
            recovery_errors.SYSTEM_RECOVERY_NOT_INITIALIZED,
            "系统恢复尚未初始化",
            409,
        )
        _exec_control_sql(config, [("UPDATE recovery_install SET state='initialized' WHERE id=1", ())])
        _exec_control_sql(
            config,
            [
                (
                    "UPDATE recovery_generation SET prepared_generation=?, prepared_counter=active_counter+1,"
                    " prepared_at='2026-12-17T12:00:00Z' WHERE id=1",
                    ("e" * 64,),
                )
            ],
        )
        _assert_error(
            control.prepare_generation_fence,
            recovery_errors.SYSTEM_RECOVERY_STALE_STATE,
            "存在未解决的恢复代际准备记录",
            409,
        )
    finally:
        control.close()


def test_should_refuse_transition_and_request_fence_with_inconsistent_state(tmp_path: Path) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path / "app")
    try:
        actor = _actor(snapshot.generation)
        accepted = _accepted_request(control, config, actor)
        request_id = accepted.request.request_id
        _exec_control_sql(
            config,
            [
                (
                    "INSERT INTO recovery_attempt(request_id,attempt_no,process_instance_id,status,detail_code,"
                    "started_at,deadline_at,finished_at) VALUES(?,1,?,'in_progress',NULL,"
                    "'2026-12-17T12:00:00Z','2026-12-17T12:10:00Z',NULL)",
                    (request_id, "a" * 32),
                ),
                ("UPDATE recovery_request SET phase='switching' WHERE request_id=?", (request_id,)),
            ],
        )
        _assert_error(
            lambda: control.transition_request(request_id, to_phase="verifying"),
            recovery_errors.SYSTEM_RECOVERY_STALE_STATE,
            "回滚尝试进行中，不能推进请求阶段",
            409,
        )
        _exec_control_sql(config, [("DELETE FROM recovery_attempt WHERE request_id=?", (request_id,))])
        moved = control.transition_request(request_id, to_phase="verifying")
        assert moved.phase == "verifying"
        _exec_control_sql(config, [("UPDATE recovery_request SET generation='bad' WHERE request_id=?", (request_id,))])
        _assert_error(
            lambda: control.get_request_fence(request_id),
            recovery_errors.SYSTEM_RECOVERY_STORAGE_INVALID,
            "恢复控制存储不可用，请联系管理员",
            500,
        )
        _exec_control_sql(config, [("DELETE FROM owner WHERE id=1", ())])
        valid = _accepted_request(control, config, actor, request_id="2" * 32)
        assert control.get_request_fence(valid.request.request_id) is None
    finally:
        control.close()


def test_should_refuse_rollback_attempt_mutations_in_wrong_state(tmp_path: Path) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path / "app")
    try:
        actor = _actor(snapshot.generation)
        accepted = _accepted_request(control, config, actor)
        request_id = accepted.request.request_id
        _exec_control_sql(config, [("UPDATE recovery_request SET phase='switching' WHERE request_id=?", (request_id,))])
        attempt = control.begin_rollback_attempt(request_id)
        assert attempt.status == "in_progress"
        _assert_error(
            lambda: control.fail_rollback_attempt(
                request_id,
                attempt.attempt_no,
                detail_code="rollback_failed",
                process_instance_id="f" * 32,
            ),
            recovery_errors.SYSTEM_RECOVERY_STALE_STATE,
            "回滚尝试必须由当前进程完成",
            409,
        )
        _exec_control_sql(
            config,
            [("UPDATE recovery_request SET phase='accepted' WHERE request_id=?", (request_id,))],
        )
        _assert_error(
            lambda: control.fail_rollback_attempt(
                request_id,
                attempt.attempt_no,
                detail_code="rollback_failed",
            ),
            recovery_errors.SYSTEM_RECOVERY_STALE_STATE,
            "当前阶段不能更新回滚尝试",
            409,
        )
        _exec_control_sql(
            config,
            [("UPDATE recovery_request SET phase='rolling_back' WHERE request_id=?", (request_id,))],
        )
        _exec_control_sql(
            config,
            [
                (
                    "UPDATE recovery_attempt SET status='failed', detail_code='interrupted',"
                    " finished_at='2026-12-17T12:01:00Z' WHERE request_id=? AND attempt_no=?",
                    (request_id, attempt.attempt_no),
                )
            ],
        )
        _assert_error(
            lambda: control.fail_rollback_attempt(
                request_id,
                attempt.attempt_no,
                detail_code="rollback_failed",
            ),
            recovery_errors.SYSTEM_RECOVERY_STALE_STATE,
            "回滚尝试已结束",
            409,
        )
        _exec_control_sql(
            config,
            [
                (
                    "UPDATE recovery_attempt SET status='in_progress', detail_code=NULL, finished_at=NULL"
                    " WHERE request_id=? AND attempt_no=?",
                    (request_id, attempt.attempt_no),
                ),
                (
                    "INSERT INTO recovery_attempt(request_id,attempt_no,process_instance_id,status,detail_code,"
                    "started_at,deadline_at,finished_at) VALUES(?,2,?,'in_progress',NULL,"
                    "'2026-12-17T12:00:00Z','2026-12-17T12:10:00Z',NULL)",
                    (request_id, "b" * 32),
                ),
            ],
        )
        _assert_error(
            lambda: control.fail_rollback_attempt(
                request_id,
                attempt.attempt_no,
                detail_code="rollback_failed",
            ),
            recovery_errors.SYSTEM_RECOVERY_STALE_STATE,
            "只能更新最新的回滚尝试",
            409,
        )
        _exec_control_sql(config, [("DELETE FROM recovery_attempt WHERE request_id=? AND attempt_no=2", (request_id,))])
        failed = control.fail_rollback_attempt(
            request_id,
            attempt.attempt_no,
            detail_code="rollback_failed",
        )
        assert failed.status == "failed"
    finally:
        control.close()


def test_should_refuse_begin_rollback_when_request_is_blocked(tmp_path: Path) -> None:
    config, _clock, snapshot, control = _initialized(tmp_path / "app")
    try:
        actor = _actor(snapshot.generation)
        accepted = _accepted_request(control, config, actor)
        request_id = accepted.request.request_id
        _exec_control_sql(
            config,
            [("UPDATE recovery_request SET phase='blocked', outcome='blocked' WHERE request_id=?", (request_id,))],
        )
        _assert_error(
            lambda: control.begin_rollback_attempt(request_id),
            recovery_errors.SYSTEM_RECOVERY_STALE_STATE,
            "当前阶段不能开始回滚",
            409,
        )
    finally:
        control.close()
