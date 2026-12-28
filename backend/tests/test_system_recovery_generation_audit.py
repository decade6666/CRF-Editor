"""C8 audit-only anchor-bound inspection: point-in-time binding observation."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from src.config import AppConfig
from src.services import system_recovery_generation as generation
from src.services.system_recovery_control import SystemRecoveryControl
from src.services.system_recovery_errors import SYSTEM_RECOVERY_BLOCKED, SystemRecoveryError
from src.services.system_recovery_types import (
    AUDIT_ANCHORS_BOUND,
    BLOCKED_ACTIVE_MISSING,
    BLOCKED_ARTIFACTS,
    BLOCKED_COUNTER_MISMATCH,
    BLOCKED_INVALID_MARKER,
    BLOCKED_LOST_ANCHOR,
    BLOCKED_PARTIAL_INIT,
    BLOCKED_PATH,
    BLOCKED_SCAN,
    BLOCKED_UNKNOWN_ARTIFACT,
    INITIALIZED,
    PENDING_MARKER_ADVANCED,
    PENDING_PREPARE_UNFENCED,
    GenerationSnapshot,
    InstallationInspection,
    RecoveryActor,
    TargetAdminProof,
)
from tests.recovery_control_helpers import (
    FakeClock,
    make_config,
    prepare_private_dir,
    snapshot_tree,
    write_sentinel_db,
)

REQUEST_ID = "1" * 32
_CONTROL_SIDECARS = {"control.sqlite3-wal", "control.sqlite3-shm"}
_FAILURE = SystemRecoveryError("SYSTEM_RECOVERY_STORAGE_INVALID", "恢复控制存储不可用，请联系管理员", 500)


def _initialized(tmp_path: Path, name: str = "main") -> tuple[AppConfig, Path, GenerationSnapshot]:
    config = make_config(tmp_path / name)
    sentinel = write_sentinel_db(config)
    provider = generation.SystemRecoveryGenerationProvider(config)
    try:
        snapshot = provider.initialize()
    finally:
        provider.close()
    return config, sentinel, snapshot


def _db_artifact(config: AppConfig, *, kind: str = "old", token: str = "a" * 32, suffix: str = "") -> Path:
    data_dir = Path(config.db_path).parent
    prepare_private_dir(data_dir)
    path = data_dir / f"{Path(config.db_path).name}.crf-recovery-{kind}-{token}{suffix}"
    path.write_bytes(b"leftover")
    return path


def _upload_artifact(config: AppConfig, *, kind: str = "old", token: str = "f" * 32) -> Path:
    root = prepare_private_dir(Path(config.upload_path))
    path = root / f"logos.crf-recovery-{kind}-{token}"
    path.write_bytes(b"upload-leftover")
    return path


def _marker_file(config: AppConfig) -> Path:
    return Path(config.db_path).parent / ".crf-recovery-installation.json"


def _write_canonical_marker(config: AppConfig, *, installation_id: str, control_id: str, counter: int) -> None:
    path = _marker_file(config)
    path.write_bytes(
        json.dumps(
            {
                "version": 1,
                "installation_id": installation_id,
                "control_id": control_id,
                "fence_counter": counter,
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    )
    os.chmod(path, 0o600)


def _accepted_request(provider: generation.SystemRecoveryGenerationProvider, config: AppConfig, clock: FakeClock):
    snapshot = provider.snapshot()
    control = SystemRecoveryControl(config, clock=clock)
    actor = RecoveryActor(user_id=1, username="admin", auth_version=3, generation=snapshot.generation)
    proof = TargetAdminProof(
        target_user_id=7,
        target_username="backup-admin",
        verified_at="2026-12-17T12:00:00Z",
    )
    from tests.recovery_lifecycle_helpers import seed_full_set_review_metadata

    seed_full_set_review_metadata(config, "c" * 32)
    publication = control.publish_review(
        actor,
        target_kind="full_set",
        target_id="c" * 32,
        expected_manifest_sha256="d" * 64,
        compatibility_digest="e" * 64,
        contract_digest="f" * 64,
        proof=proof,
    )
    accepted = control.accept_request(
        actor,
        request_id=REQUEST_ID,
        review_id=publication.review.review_id,
        token=publication.token,
        target_kind="full_set",
        target_id="c" * 32,
        expected_manifest_sha256="d" * 64,
        compatibility_digest="e" * 64,
        contract_digest="f" * 64,
    )
    return control, accepted.request.request_id


def _failing_marker_write(*args, **kwargs):
    raise _FAILURE


@pytest.mark.integration
def test_should_return_audit_bound_inspection_for_initialized_installation_with_artifact(tmp_path: Path) -> None:
    config, _sentinel, initial = _initialized(tmp_path)
    artifact = _db_artifact(config)
    audit = generation.inspect_anchor_binding(config)
    assert audit == InstallationInspection(
        state=AUDIT_ANCHORS_BOUND,
        marker_present=True,
        control_present=True,
        c8_tables_present=True,
        pending_fence=None,
        artifact_count=1,
        active_request_pending=False,
        active_db_present=True,
        snapshot=initial,
    )
    assert audit.snapshot == initial
    legacy = generation.inspect_installation(config)
    assert legacy.state == BLOCKED_ARTIFACTS
    assert legacy.artifact_count == audit.artifact_count == 1
    assert legacy.snapshot is None
    with pytest.raises(SystemRecoveryError):
        generation.SystemRecoveryGenerationProvider(config).load()
    assert artifact.read_bytes() == b"leftover"


@pytest.mark.integration
def test_should_return_audit_bound_inspection_with_fenced_generation_snapshot(tmp_path: Path) -> None:
    config = make_config(tmp_path / "fenced")
    write_sentinel_db(config)
    provider = generation.SystemRecoveryGenerationProvider(config)
    initial = provider.initialize()
    fenced = provider.fence()
    provider.close()
    assert fenced.counter >= 1
    artifact = _db_artifact(config)
    audit = generation.inspect_anchor_binding(config)
    assert audit.state == AUDIT_ANCHORS_BOUND
    assert audit.snapshot == fenced
    assert audit.snapshot != initial
    assert audit.pending_fence is None
    assert audit.active_request_pending is False
    assert audit.active_db_present is True
    legacy = generation.inspect_installation(config)
    assert legacy.state == BLOCKED_ARTIFACTS
    assert legacy.artifact_count == audit.artifact_count == 1
    assert legacy.snapshot is None
    assert artifact.read_bytes() == b"leftover"


@pytest.mark.integration
def test_should_preserve_artifact_count_for_marker_temp_companion_and_upload_artifacts(tmp_path: Path) -> None:
    config, _sentinel, initial = _initialized(tmp_path, "multi")
    data_dir = Path(config.db_path).parent
    temp = data_dir / (".crf-recovery-installation.json.tmp-" + "b" * 32)
    temp.write_bytes(b"partial")
    _db_artifact(config, token="a" * 32)
    _db_artifact(config, token="a" * 32, suffix="-wal")
    _upload_artifact(config, token="e" * 32)
    audit = generation.inspect_anchor_binding(config)
    assert audit.state == AUDIT_ANCHORS_BOUND
    assert audit.artifact_count == 4
    assert audit.snapshot == initial
    legacy = generation.inspect_installation(config)
    assert legacy.state == BLOCKED_ARTIFACTS
    assert legacy.artifact_count == audit.artifact_count == 4
    assert legacy.snapshot is None


@pytest.mark.integration
def test_should_return_equal_initialized_inspection_when_no_artifacts_exist(tmp_path: Path) -> None:
    config, _sentinel, initial = _initialized(tmp_path)
    legacy = generation.inspect_installation(config)
    audit = generation.inspect_anchor_binding(config)
    assert audit == legacy
    assert audit.state == INITIALIZED
    assert audit.artifact_count == 0
    assert audit.snapshot == initial


@pytest.mark.integration
def test_should_keep_artifacts_blocked_when_prepare_fence_is_unfenced(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, _sentinel, _initial = _initialized(tmp_path, "prepare")
    provider = generation.SystemRecoveryGenerationProvider(config)
    provider.load()
    real_write = generation._write_marker
    monkeypatch.setattr(generation, "_write_marker", _failing_marker_write)
    with pytest.raises(SystemRecoveryError):
        provider.fence()
    monkeypatch.setattr(generation, "_write_marker", real_write)
    provider.close()
    pending = generation.inspect_installation(config)
    assert pending.state == INITIALIZED
    assert pending.pending_fence == PENDING_PREPARE_UNFENCED
    _db_artifact(config)
    legacy = generation.inspect_installation(config)
    audit = generation.inspect_anchor_binding(config)
    assert legacy.state == BLOCKED_ARTIFACTS
    assert audit == legacy
    assert audit.state != AUDIT_ANCHORS_BOUND


@pytest.mark.integration
def test_should_keep_artifacts_blocked_when_marker_advanced_pending(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, _sentinel, _initial = _initialized(tmp_path, "advanced")
    provider = generation.SystemRecoveryGenerationProvider(config)
    provider.load()
    original_complete = SystemRecoveryControl.complete_generation_fence

    def fail_complete(self, *args, **kwargs):
        raise _FAILURE

    monkeypatch.setattr(SystemRecoveryControl, "complete_generation_fence", fail_complete)
    with pytest.raises(SystemRecoveryError):
        provider.fence()
    monkeypatch.setattr(SystemRecoveryControl, "complete_generation_fence", original_complete)
    provider.close()
    pending = generation.inspect_installation(config)
    assert pending.state == INITIALIZED
    assert pending.pending_fence == PENDING_MARKER_ADVANCED
    _db_artifact(config)
    legacy = generation.inspect_installation(config)
    audit = generation.inspect_anchor_binding(config)
    assert legacy.state == BLOCKED_ARTIFACTS
    assert audit == legacy
    assert audit.state != AUDIT_ANCHORS_BOUND


@pytest.mark.integration
def test_should_return_equal_initialized_inspection_when_pending_fence_has_active_request_and_artifact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, _sentinel, initial = _initialized(tmp_path, "pending_active")
    clock = FakeClock()
    provider = generation.SystemRecoveryGenerationProvider(config, clock=clock)
    provider.load()
    control, _request_id = _accepted_request(provider, config, clock)
    monkeypatch.setattr(generation, "_write_marker", _failing_marker_write)
    with pytest.raises(SystemRecoveryError):
        provider.fence()
    monkeypatch.undo()
    control.close()
    _db_artifact(config)
    legacy = generation.inspect_installation(config)
    audit = generation.inspect_anchor_binding(config)
    assert audit == legacy
    assert audit.state == INITIALIZED
    assert audit.pending_fence == PENDING_PREPARE_UNFENCED
    assert audit.active_request_pending is True
    assert audit.artifact_count == 1
    assert audit.snapshot == initial
    provider.close()


def _prepare_non_audit_scenario(scenario: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    name = f"scenario-{scenario}"
    if scenario == "lost_marker":
        config, _sentinel, _initial = _initialized(tmp_path, name)
        artifact = _db_artifact(config)
        _marker_file(config).unlink()
        return config, artifact
    if scenario == "mismatched_marker_ids":
        config, _sentinel, _initial = _initialized(tmp_path, name)
        marker = generation.read_marker(config)
        assert marker is not None
        _write_canonical_marker(
            config,
            installation_id="9" * 32,
            control_id=marker.control_id,
            counter=marker.fence_counter,
        )
        artifact = _db_artifact(config)
        return config, artifact
    if scenario == "stale_control_copy":
        config, _sentinel, _initial = _initialized(tmp_path, name)
        control_path = Path(config.system_backup_root) / "control.sqlite3"
        original_bytes = control_path.read_bytes()
        provider = generation.SystemRecoveryGenerationProvider(config)
        provider.load()
        provider.fence()
        provider.close()
        control_path.write_bytes(original_bytes)
        os.chmod(control_path, 0o600)
        artifact = _db_artifact(config)
        return config, artifact
    if scenario == "marker_ahead":
        config, _sentinel, _initial = _initialized(tmp_path, name)
        marker = generation.read_marker(config)
        assert marker is not None
        _write_canonical_marker(
            config,
            installation_id=marker.installation_id,
            control_id=marker.control_id,
            counter=5,
        )
        artifact = _db_artifact(config)
        return config, artifact
    if scenario == "partial_init":
        config = make_config(tmp_path / name)
        _sentinel = write_sentinel_db(config)
        real_write = generation._write_marker
        monkeypatch.setattr(generation, "_write_marker", _failing_marker_write)
        provider = generation.SystemRecoveryGenerationProvider(config)
        with pytest.raises(SystemRecoveryError):
            provider.initialize()
        monkeypatch.setattr(generation, "_write_marker", real_write)
        provider.close()
        artifact = _db_artifact(config)
        return config, artifact
    if scenario == "missing_active_db":
        config, sentinel, _initial = _initialized(tmp_path, name)
        artifact = _db_artifact(config)
        sentinel.unlink()
        return config, artifact
    if scenario == "invalid_marker":
        config, _sentinel, _initial = _initialized(tmp_path, name)
        artifact = _db_artifact(config)
        marker_path = _marker_file(config)
        marker_path.write_bytes(b'{"version":1,"installation_id":"x"}')
        os.chmod(marker_path, 0o600)
        return config, artifact
    if scenario == "unknown_reserved":
        config, _sentinel, _initial = _initialized(tmp_path, name)
        artifact = _db_artifact(config)
        (Path(config.db_path).parent / ".crf-recovery-unlisted").write_bytes(b"x")
        return config, artifact
    if scenario == "scan_overflow":
        config, _sentinel, _initial = _initialized(tmp_path, name)
        artifact = _db_artifact(config)
        data_dir = Path(config.db_path).parent
        for index in range(3):
            (data_dir / f"entry-{index}").write_bytes(b"x")
        monkeypatch.setattr(generation, "PARENT_SCAN_LIMIT", 4)
        return config, artifact
    if scenario == "path_overlap":
        root = tmp_path / name
        config = make_config(root, db_dir="data", backup_path=str(root / "uploads" / "logos" / "backup"))
        write_sentinel_db(config)
        artifact = _db_artifact(config)
        return config, artifact
    if scenario == "fresh_with_artifact":
        config = make_config(tmp_path / name)
        write_sentinel_db(config)
        artifact = _db_artifact(config)
        return config, artifact
    raise AssertionError(f"unknown scenario: {scenario}")


@pytest.mark.integration
@pytest.mark.parametrize(
    ("scenario", "expected_state"),
    [
        ("lost_marker", BLOCKED_LOST_ANCHOR),
        ("mismatched_marker_ids", BLOCKED_LOST_ANCHOR),
        ("stale_control_copy", BLOCKED_COUNTER_MISMATCH),
        ("marker_ahead", BLOCKED_COUNTER_MISMATCH),
        ("partial_init", BLOCKED_PARTIAL_INIT),
        ("missing_active_db", BLOCKED_ACTIVE_MISSING),
        ("invalid_marker", BLOCKED_INVALID_MARKER),
        ("unknown_reserved", BLOCKED_UNKNOWN_ARTIFACT),
        ("scan_overflow", BLOCKED_SCAN),
        ("path_overlap", BLOCKED_PATH),
        ("fresh_with_artifact", BLOCKED_ARTIFACTS),
    ],
)
def test_should_return_equal_non_audit_inspection_for_blocked_state_with_artifact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scenario: str, expected_state: str
) -> None:
    config, artifact = _prepare_non_audit_scenario(scenario, tmp_path, monkeypatch)
    assert artifact.exists()
    legacy = generation.inspect_installation(config)
    audit = generation.inspect_anchor_binding(config)
    assert legacy.state == expected_state
    assert audit == legacy
    assert audit.state == expected_state
    assert audit.state != AUDIT_ANCHORS_BOUND


@pytest.mark.integration
def test_should_return_equal_initialized_inspection_when_active_request_has_artifact(tmp_path: Path) -> None:
    config, _sentinel, initial = _initialized(tmp_path, "active")
    clock = FakeClock()
    provider = generation.SystemRecoveryGenerationProvider(config, clock=clock)
    provider.load()
    control, _request_id = _accepted_request(provider, config, clock)
    control.close()
    _db_artifact(config)
    legacy = generation.inspect_installation(config)
    audit = generation.inspect_anchor_binding(config)
    assert audit == legacy
    assert audit.state == INITIALIZED
    assert audit.active_request_pending is True
    assert audit.artifact_count == 1
    assert audit.snapshot == initial
    assert audit.pending_fence is None
    provider.close()


@pytest.mark.integration
def test_should_return_audit_bound_after_terminal_request_transition_with_artifact(tmp_path: Path) -> None:
    config, _sentinel, initial = _initialized(tmp_path, "terminal")
    clock = FakeClock()
    provider = generation.SystemRecoveryGenerationProvider(config, clock=clock)
    provider.load()
    control, request_id = _accepted_request(provider, config, clock)
    control.transition_request(request_id, to_phase="aborted_before_switch")
    control.close()
    _db_artifact(config)
    audit = generation.inspect_anchor_binding(config)
    assert audit.state == AUDIT_ANCHORS_BOUND
    assert audit.active_request_pending is False
    assert audit.artifact_count == 1
    assert audit.snapshot == initial
    legacy = generation.inspect_installation(config)
    assert legacy.state == BLOCKED_ARTIFACTS
    assert legacy.artifact_count == audit.artifact_count
    assert legacy.snapshot is None
    provider.close()


def _byte_windows(config: AppConfig) -> dict[str, dict[str, tuple[bytes, int, int]]]:
    return {
        "db": snapshot_tree(Path(config.db_path).parent),
        "upload": snapshot_tree(Path(config.upload_path)),
        "history": snapshot_tree(Path(config.design_history_path)),
        "control": snapshot_tree(Path(config.system_backup_root)),
    }


def _assert_windows_unchanged(before: dict, after: dict, control_root: Path) -> None:
    assert after["db"] == before["db"]
    assert after["upload"] == before["upload"]
    assert after["history"] == before["history"]
    for name in _CONTROL_SIDECARS:
        if name in after["control"]:
            assert (control_root / name).lstat().st_mode & 0o777 == 0o600
    assert {key: value for key, value in after["control"].items() if key not in _CONTROL_SIDECARS} == {
        key: value for key, value in before["control"].items() if key not in _CONTROL_SIDECARS
    }


@pytest.mark.integration
def test_should_not_mutate_trees_during_audit_bound_inspection(tmp_path: Path) -> None:
    config, _sentinel, initial = _initialized(tmp_path, "audit-window")
    clock = FakeClock()
    provider = generation.SystemRecoveryGenerationProvider(config, clock=clock)
    provider.load()
    control, request_id = _accepted_request(provider, config, clock)
    control.transition_request(request_id, to_phase="aborted_before_switch")
    control.close()
    provider.close()
    artifact = _db_artifact(config)
    reader = SystemRecoveryControl(config, clock=clock)
    install, record = reader.read_install_and_generation()
    view = reader.get_request(request_id)
    requests = reader.list_requests()
    journal = reader.list_journal(request_id, limit=100)
    reader.close()
    assert install.state == "initialized"
    assert record.active_counter == initial.counter
    assert view.phase == "aborted_before_switch"
    assert requests.total == 1
    assert journal.items
    before = _byte_windows(config)
    audit = generation.inspect_anchor_binding(config)
    after = _byte_windows(config)
    assert audit.state == AUDIT_ANCHORS_BOUND
    assert audit.snapshot == initial
    _assert_windows_unchanged(before, after, Path(config.system_backup_root))
    assert artifact.read_bytes() == b"leftover"


@pytest.mark.integration
def test_should_not_mutate_trees_during_blocked_inspection(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config, _sentinel, _initial = _initialized(tmp_path, "blocked-window")
    clock = FakeClock()
    provider = generation.SystemRecoveryGenerationProvider(config, clock=clock)
    provider.load()
    control, request_id = _accepted_request(provider, config, clock)
    control.transition_request(request_id, to_phase="aborted_before_switch")
    control.close()
    real_write = generation._write_marker
    monkeypatch.setattr(generation, "_write_marker", _failing_marker_write)
    with pytest.raises(SystemRecoveryError):
        provider.fence()
    monkeypatch.setattr(generation, "_write_marker", real_write)
    provider.close()
    artifact = _db_artifact(config)
    legacy = generation.inspect_installation(config)
    assert legacy.state == BLOCKED_ARTIFACTS
    reader = SystemRecoveryControl(config, clock=clock)
    install, record = reader.read_install_and_generation()
    view = reader.get_request(request_id)
    requests = reader.list_requests()
    journal = reader.list_journal(request_id, limit=100)
    reader.close()
    assert install.state == "initialized"
    assert record.prepared_generation is not None
    assert view.phase == "aborted_before_switch"
    assert requests.total == 1
    assert journal.items
    before = _byte_windows(config)
    audit = generation.inspect_anchor_binding(config)
    after = _byte_windows(config)
    assert audit == legacy
    assert audit.state == BLOCKED_ARTIFACTS
    _assert_windows_unchanged(before, after, Path(config.system_backup_root))
    assert artifact.read_bytes() == b"leftover"


@pytest.mark.integration
def test_should_not_create_missing_control_root_when_fresh_installation_has_artifact(tmp_path: Path) -> None:
    config = make_config(tmp_path / "missing-control")
    _sentinel = write_sentinel_db(config)
    artifact = _db_artifact(config)
    root = Path(config.system_backup_root)
    data_dir = Path(config.db_path).parent
    assert not root.exists()
    db_before = snapshot_tree(data_dir)
    audit = generation.inspect_anchor_binding(config)
    db_after = snapshot_tree(data_dir)
    assert not root.exists()
    assert db_after == db_before
    legacy = generation.inspect_installation(config)
    assert audit == legacy
    assert audit.state == BLOCKED_ARTIFACTS
    assert audit.artifact_count == 1
    assert not root.exists()
    assert artifact.read_bytes() == b"leftover"


@pytest.mark.integration
def test_should_map_audit_bound_state_to_blocked_conflict_error(tmp_path: Path) -> None:
    config, _sentinel, _initial = _initialized(tmp_path, "error")
    _db_artifact(config)
    audit = generation.inspect_anchor_binding(config)
    assert audit.state == AUDIT_ANCHORS_BOUND
    error = generation._inspection_error(audit)
    assert error.code == SYSTEM_RECOVERY_BLOCKED
    assert error.status == 409
    assert error.status_code == 409
