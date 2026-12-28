"""C8 dual-anchor initialization, non-rewound generation fence and verified cache."""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path

import pytest

from src.services import system_recovery_generation as generation
from src.services.system_backup_control import ControlStore
from src.services.system_recovery_control import SystemRecoveryControl
from src.services.system_recovery_errors import SystemRecoveryError
from src.services.system_recovery_types import (
    BLOCKED_ACTIVE_MISSING,
    BLOCKED_ARTIFACTS,
    BLOCKED_COUNTER_MISMATCH,
    BLOCKED_INVALID_CONTROL,
    BLOCKED_INVALID_MARKER,
    BLOCKED_LOST_ANCHOR,
    BLOCKED_PARTIAL_INIT,
    BLOCKED_PATH,
    BLOCKED_SCAN,
    BLOCKED_UNKNOWN_ARTIFACT,
    FRESH,
    INITIALIZED,
    ActivationPlanDescriptor,
)
from tests.recovery_control_helpers import (
    FakeClock,
    direct_control_connect,
    make_config,
    prepare_private_dir,
    snapshot_tree,
    write_sentinel_db,
)


def _hex32() -> str:
    return "1" * 32


def _hex64() -> str:
    return "2" * 64


def _plan(kind: str, plan_id: str) -> ActivationPlanDescriptor:
    return ActivationPlanDescriptor(
        plan_kind=kind,
        plan_id=plan_id,
        plan_sha256="a" * 64,
        byte_length=1024,
        binding_digest="b" * 64,
    )


def _accepted_request(provider: generation.SystemRecoveryGenerationProvider, tmp_path: Path, clock: FakeClock):
    config = make_config(tmp_path)
    snapshot = provider.snapshot()
    control = SystemRecoveryControl(config, clock=clock)
    from src.services.system_recovery_types import RecoveryActor, TargetAdminProof

    actor = RecoveryActor(
        user_id=1,
        username="admin",
        auth_version=3,
        generation=snapshot.generation,
    )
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
        request_id=_hex32(),
        review_id=publication.review.review_id,
        token=publication.token,
        target_kind="full_set",
        target_id="c" * 32,
        expected_manifest_sha256="d" * 64,
        compatibility_digest="e" * 64,
        contract_digest="f" * 64,
    )
    return control, accepted.request.request_id


@pytest.mark.integration
def test_should_initialize_fresh_installation_with_marker_control_and_verified_generation(tmp_path: Path) -> None:
    clock = FakeClock()
    config = make_config(tmp_path)
    sentinel = write_sentinel_db(config)
    before = sentinel.read_bytes()
    provider = generation.SystemRecoveryGenerationProvider(config, clock=clock)
    assert provider.inspect().state == FRESH
    snapshot = provider.initialize()
    assert snapshot.counter == 0
    assert len(snapshot.installation_id) == 32
    assert len(snapshot.control_id) == 32
    assert len(snapshot.generation) == 64
    assert provider.snapshot() == snapshot

    marker = generation.read_marker(config)
    assert marker is not None
    assert marker.installation_id == snapshot.installation_id
    assert marker.control_id == snapshot.control_id
    assert marker.fence_counter == 0
    marker_path = Path(config.db_path).parent / ".crf-recovery-installation.json"
    info = marker_path.lstat()
    assert info.st_mode & 0o777 == 0o600
    assert info.st_nlink == 1
    assert sentinel.read_bytes() == before
    assert sorted(p.name for p in Path(config.db_path).parent.iterdir()) == [
        ".crf-recovery-installation.json",
        "crf_editor.db",
        "system_backups",
    ]
    # C7 schema remains intact in the same control database.
    c7 = ControlStore(config)
    assert c7.get_policy().generation == 0
    c7.close()
    provider.close()


@pytest.mark.integration
def test_should_initialize_over_existing_c7_control_without_changing_c7_policy(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    c7 = ControlStore(config)
    c7.initialize()
    updated = c7.save_policy(expected_generation=0, policy=c7.get_policy().policy.with_changes(age_days=17))
    c7.close()
    provider = generation.SystemRecoveryGenerationProvider(config)
    assert provider.inspect().state == FRESH
    snapshot = provider.initialize()
    assert snapshot.counter == 0
    reopened = ControlStore(config)
    policy = reopened.get_policy()
    assert policy.generation == updated.generation
    assert policy.policy.age_days == 17
    reopened.initialize()
    reopened.close()
    provider.close()


@pytest.mark.integration
def test_should_refuse_first_initialize_when_marker_exists_without_control(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    prepare_private_dir(Path(config.db_path).parent)
    marker_path = Path(config.db_path).parent / ".crf-recovery-installation.json"
    marker_path.write_text(
        json.dumps(
            {
                "version": 1,
                "installation_id": "1" * 32,
                "control_id": "2" * 32,
                "fence_counter": 0,
            },
            sort_keys=True,
            separators=(",", ":"),
        ),
        encoding="utf-8",
    )
    os.chmod(marker_path, 0o600)
    provider = generation.SystemRecoveryGenerationProvider(config)
    inspection = provider.inspect()
    assert inspection.state == BLOCKED_LOST_ANCHOR
    with pytest.raises(SystemRecoveryError):
        provider.initialize()
    with pytest.raises(SystemRecoveryError):
        provider.load()
    assert not Path(config.system_backup_root).exists()


@pytest.mark.integration
def test_should_block_partial_init_when_marker_write_fails_after_prepared_record(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = make_config(tmp_path)

    def fail_marker(*args, **kwargs):
        raise SystemRecoveryError("SYSTEM_RECOVERY_STORAGE_INVALID", "恢复控制存储不可用，请联系管理员", 500)

    monkeypatch.setattr(generation, "_write_marker", fail_marker)
    provider = generation.SystemRecoveryGenerationProvider(config)
    with pytest.raises(SystemRecoveryError):
        provider.initialize()
    monkeypatch.undo()
    inspection = generation.inspect_installation(config)
    assert inspection.state == BLOCKED_PARTIAL_INIT
    assert inspection.marker_present is False
    assert (
        Path(config.db_path).parent.exists() is False
        or not (Path(config.db_path).parent / ".crf-recovery-installation.json").exists()
    )
    # A new process refuses to silently repeat or finish the partial first init.
    again = generation.SystemRecoveryGenerationProvider(config)
    with pytest.raises(SystemRecoveryError):
        again.initialize()
    with pytest.raises(SystemRecoveryError):
        again.load()
    with SystemRecoveryControl(config)._connect(write=False) as connection:
        row = connection.execute("SELECT state, initialized_at FROM recovery_install WHERE id=1").fetchone()
    assert row["state"] == "prepared"
    assert row["initialized_at"] is None


@pytest.mark.integration
def test_should_block_partial_init_when_marker_exists_but_active_commit_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = make_config(tmp_path)
    original = SystemRecoveryControl.commit_install_initialized

    def fail_commit(self, *args, **kwargs):
        raise SystemRecoveryError("SYSTEM_RECOVERY_OUTCOME_UNKNOWN", "恢复结果未确认", 500)

    monkeypatch.setattr(SystemRecoveryControl, "commit_install_initialized", fail_commit)
    provider = generation.SystemRecoveryGenerationProvider(config)
    with pytest.raises(SystemRecoveryError):
        provider.initialize()
    monkeypatch.setattr(SystemRecoveryControl, "commit_install_initialized", original)
    marker = generation.read_marker(config)
    assert marker is not None
    inspection = generation.inspect_installation(config)
    assert inspection.state == BLOCKED_PARTIAL_INIT
    assert inspection.marker_present is True
    again = generation.SystemRecoveryGenerationProvider(config)
    with pytest.raises(SystemRecoveryError):
        again.initialize()
    with pytest.raises(SystemRecoveryError):
        again.load()
    with SystemRecoveryControl(config)._connect(write=False) as connection:
        row = connection.execute("SELECT state FROM recovery_install WHERE id=1").fetchone()
    assert row["state"] == "prepared"


@pytest.mark.integration
def test_should_refuse_first_initialize_with_leftover_stage_old_or_protection_artifacts(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    data_dir = prepare_private_dir(Path(config.db_path).parent)
    artifact = data_dir / ("crf_editor.db.crf-recovery-old-" + "a" * 32)
    artifact.write_bytes(b"leftover")
    provider = generation.SystemRecoveryGenerationProvider(config)
    inspection = provider.inspect()
    assert inspection.state == BLOCKED_ARTIFACTS
    assert inspection.artifact_count >= 1
    with pytest.raises(SystemRecoveryError):
        provider.initialize()
    assert artifact.read_bytes() == b"leftover"
    assert not (data_dir / ".crf-recovery-installation.json").exists()
    assert not Path(config.system_backup_root).exists()


@pytest.mark.integration
def test_should_refuse_first_initialize_with_unknown_reserved_artifact_name(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    data_dir = prepare_private_dir(Path(config.db_path).parent)
    unknown = data_dir / ".crf-recovery-not-a-canonical-name"
    unknown.write_bytes(b"x")
    inspection = generation.inspect_installation(config)
    assert inspection.state == BLOCKED_UNKNOWN_ARTIFACT
    with pytest.raises(SystemRecoveryError):
        generation.SystemRecoveryGenerationProvider(config).initialize()


@pytest.mark.integration
def test_should_refuse_first_initialize_with_leftover_marker_temp(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    data_dir = prepare_private_dir(Path(config.db_path).parent)
    temp = data_dir / (".crf-recovery-installation.json.tmp-" + "b" * 32)
    temp.write_bytes(b"partial")
    inspection = generation.inspect_installation(config)
    assert inspection.state not in {FRESH, INITIALIZED}
    with pytest.raises(SystemRecoveryError):
        generation.SystemRecoveryGenerationProvider(config).initialize()


@pytest.mark.integration
def test_should_refuse_scan_overflow_without_truncating_evidence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = make_config(tmp_path)
    data_dir = prepare_private_dir(Path(config.db_path).parent)
    for index in range(4):
        (data_dir / f"entry-{index}").write_bytes(b"x")
    monkeypatch.setattr(generation, "PARENT_SCAN_LIMIT", 3)
    provider = generation.SystemRecoveryGenerationProvider(config)
    inspection = provider.inspect()
    assert inspection.state == BLOCKED_SCAN
    with pytest.raises(SystemRecoveryError):
        provider.initialize()
    assert not (data_dir / ".crf-recovery-installation.json").exists()


@pytest.mark.unit
def test_should_refuse_marker_that_overlaps_managed_db_file(tmp_path: Path) -> None:
    db_path = Path(tmp_path) / "data" / ".crf-recovery-installation.json"
    from src.config import AppConfig, DatabaseConfig, StorageConfig

    overlapping = AppConfig(
        database=DatabaseConfig(path=str(db_path)),
        storage=StorageConfig(upload_path=str(tmp_path / "uploads")),
    )
    provider = generation.SystemRecoveryGenerationProvider(overlapping)
    assert provider.inspect().state == BLOCKED_PATH
    with pytest.raises(SystemRecoveryError):
        provider.initialize()


@pytest.mark.integration
@pytest.mark.parametrize("mode", ["symlink", "mode", "malformed", "hardlink"])
def test_should_block_invalid_marker_without_touching_it(tmp_path: Path, mode: str) -> None:
    config = make_config(tmp_path)
    provider = generation.SystemRecoveryGenerationProvider(config)
    provider.initialize()
    provider.close()
    marker_path = Path(config.db_path).parent / ".crf-recovery-installation.json"
    marker_path.unlink()
    if mode == "symlink":
        target = tmp_path / "marker-target.json"
        target.write_bytes(b"{}")
        marker_path.symlink_to(target)
    elif mode == "mode":
        marker_path.write_bytes(b"{}")
        os.chmod(marker_path, 0o644)
    elif mode == "malformed":
        marker_path.write_bytes(b'{"version":1,"installation_id":"x"}')
        os.chmod(marker_path, 0o600)
    else:
        other = tmp_path / "marker-hardlink.json"
        other.write_bytes(b"{}")
        os.link(other, marker_path)
    before = marker_path.lstat()
    inspection = generation.inspect_installation(config)
    assert inspection.state == BLOCKED_INVALID_MARKER
    with pytest.raises(SystemRecoveryError):
        generation.SystemRecoveryGenerationProvider(config).load()
    assert marker_path.lstat().st_ino == before.st_ino


@pytest.mark.integration
def test_should_load_initialized_generation_and_reject_missing_control_without_recreating(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    provider = generation.SystemRecoveryGenerationProvider(config)
    snapshot = provider.initialize()
    provider.close()
    control_path = Path(config.system_backup_root) / "control.sqlite3"
    control_path.unlink()
    marker_before = generation.read_marker(config)
    assert marker_before is not None
    inspection = generation.inspect_installation(config)
    assert inspection.state == BLOCKED_LOST_ANCHOR
    second = generation.SystemRecoveryGenerationProvider(config)
    with pytest.raises(SystemRecoveryError):
        second.load()
    with pytest.raises(SystemRecoveryError):
        second.initialize()
    assert not control_path.exists()
    assert generation.read_marker(config) == marker_before
    assert snapshot.counter == 0


@pytest.mark.integration
def test_should_refuse_missing_marker_after_initialization_and_never_recreate(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    provider = generation.SystemRecoveryGenerationProvider(config)
    provider.initialize()
    provider.close()
    marker_path = Path(config.db_path).parent / ".crf-recovery-installation.json"
    marker_path.unlink()
    root = Path(config.system_backup_root)
    before = snapshot_tree(root)
    second = generation.SystemRecoveryGenerationProvider(config)
    assert second.inspect().state == BLOCKED_LOST_ANCHOR
    with pytest.raises(SystemRecoveryError):
        second.load()
    with pytest.raises(SystemRecoveryError):
        second.initialize()
    assert not marker_path.exists()
    after = snapshot_tree(root)
    sidecars = {"control.sqlite3-wal", "control.sqlite3-shm"}
    for name in sidecars:
        if name in after:
            assert (root / name).lstat().st_mode & 0o777 == 0o600
    assert {k: v for k, v in after.items() if k not in sidecars} == {
        k: v for k, v in before.items() if k not in sidecars
    }


@pytest.mark.integration
def test_should_advance_generation_with_non_rewound_counter_and_marker_replacement(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    write_sentinel_db(config)
    clock = FakeClock()
    provider = generation.SystemRecoveryGenerationProvider(config, clock=clock)
    initial = provider.initialize()
    first = provider.fence()
    second = provider.fence()
    assert [initial.counter, first.counter, second.counter] == [0, 1, 2]
    assert len({initial.generation, first.generation, second.generation}) == 3
    assert provider.snapshot() == second
    marker = generation.read_marker(config)
    assert marker is not None and marker.fence_counter == 2
    assert marker.installation_id == initial.installation_id
    assert marker.control_id == initial.control_id
    assert not list(Path(config.db_path).parent.glob(".crf-recovery-installation.json.tmp-*"))
    provider.close()


@pytest.mark.integration
def test_should_resolve_crash_between_prepare_and_marker_without_advancing_counter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = make_config(tmp_path)
    write_sentinel_db(config)
    provider = generation.SystemRecoveryGenerationProvider(config)
    initial = provider.initialize()
    real_write = generation._write_marker

    def fail_write(*args, **kwargs):
        raise SystemRecoveryError("SYSTEM_RECOVERY_STORAGE_INVALID", "恢复控制存储不可用，请联系管理员", 500)

    monkeypatch.setattr(generation, "_write_marker", fail_write)
    with pytest.raises(SystemRecoveryError):
        provider.fence()
    with pytest.raises(SystemRecoveryError):
        provider.snapshot()  # admission closed on failure
    monkeypatch.setattr(generation, "_write_marker", real_write)
    inspection = generation.inspect_installation(config)
    assert inspection.state == INITIALIZED
    assert inspection.pending_fence == "prepare_unfenced"
    second = generation.SystemRecoveryGenerationProvider(config)
    resolved = second.load()
    assert resolved.counter == 0
    assert resolved.generation == initial.generation
    assert generation.read_marker(config).fence_counter == 0
    assert generation.inspect_installation(config).pending_fence is None
    advanced = second.fence()
    assert advanced.counter == 1
    second.close()
    provider.close()


@pytest.mark.integration
def test_should_complete_proven_prepare_when_marker_advanced_before_active_commit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = make_config(tmp_path)
    write_sentinel_db(config)
    provider = generation.SystemRecoveryGenerationProvider(config)
    initial = provider.initialize()
    original = SystemRecoveryControl.complete_generation_fence

    def fail_complete(self, *args, **kwargs):
        raise SystemRecoveryError("SYSTEM_RECOVERY_OUTCOME_UNKNOWN", "恢复结果未确认", 500)

    monkeypatch.setattr(SystemRecoveryControl, "complete_generation_fence", fail_complete)
    with pytest.raises(SystemRecoveryError):
        provider.fence()
    monkeypatch.setattr(SystemRecoveryControl, "complete_generation_fence", original)
    inspection = generation.inspect_installation(config)
    assert inspection.state == INITIALIZED
    assert inspection.pending_fence == "marker_advanced"
    marker = generation.read_marker(config)
    assert marker is not None and marker.fence_counter == 1
    control = SystemRecoveryControl(config)
    _install, row = control.read_install_and_generation()
    prepared_generation = row.prepared_generation
    assert prepared_generation is not None and prepared_generation != initial.generation
    second = generation.SystemRecoveryGenerationProvider(config)
    resolved = second.load()
    assert resolved.counter == 1
    assert resolved.generation == prepared_generation
    _install, updated = control.read_install_and_generation()
    assert updated.active_generation == prepared_generation
    assert updated.active_counter == 1
    assert updated.prepared_generation is None
    assert generation.inspect_installation(config).pending_fence is None
    second.close()
    control.close()
    provider.close()


@pytest.mark.integration
def test_should_serialize_concurrent_fences_under_lifecycle_lock(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    write_sentinel_db(config)
    provider = generation.SystemRecoveryGenerationProvider(config)
    provider.initialize()
    observed: list[int] = []
    failures: list[str] = []
    barrier = threading.Barrier(2)

    def worker() -> None:
        barrier.wait()
        try:
            snapshot = provider.fence()
            observed.append(snapshot.counter)
        except SystemRecoveryError as exc:
            failures.append(exc.code)

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert failures == []
    assert sorted(observed) == [1, 2]
    marker = generation.read_marker(config)
    assert marker is not None and marker.fence_counter == 2
    _install, row = SystemRecoveryControl(config).read_install_and_generation()
    assert row.active_counter == 2
    provider.close()


@pytest.mark.integration
def test_should_require_both_activation_plans_before_request_bound_fence(tmp_path: Path) -> None:
    clock = FakeClock()
    config = make_config(tmp_path)
    write_sentinel_db(config)
    provider = generation.SystemRecoveryGenerationProvider(config, clock=clock)
    initial = provider.initialize()
    control, request_id = _accepted_request(provider, tmp_path, clock)
    for phase in ("admission_closed", "quiescent", "protection_verified", "staged_verified"):
        control.transition_request(request_id, to_phase=phase)
    with pytest.raises(SystemRecoveryError) as exc:
        provider.fence(request_id=request_id)
    assert exc.value.code == "SYSTEM_RECOVERY_PLAN_REQUIRED"
    assert generation.read_marker(config).fence_counter == 0
    assert provider.snapshot() == initial
    control.record_activation_plan(request_id, _plan("target", "a" * 32))
    with pytest.raises(SystemRecoveryError):
        provider.fence(request_id=request_id)
    control.record_activation_plan(request_id, _plan("rollback", "b" * 32))
    advanced = provider.fence(request_id=request_id)
    assert advanced.counter == 1
    journal = control.list_journal(request_id, limit=100)
    codes = [entry.event_code for entry in journal.items]
    assert "fence_prepared" in codes and "fence_committed" in codes
    control.close()
    provider.close()


@pytest.mark.integration
def test_should_block_counter_mismatch_and_stale_control_copy_without_changing_files(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    write_sentinel_db(config)
    provider = generation.SystemRecoveryGenerationProvider(config)
    provider.initialize()
    control_path = Path(config.system_backup_root) / "control.sqlite3"
    original_bytes = control_path.read_bytes()
    provider.fence()
    provider.close()
    marker_path = Path(config.db_path).parent / ".crf-recovery-installation.json"
    marker = generation.read_marker(config)
    assert marker is not None and marker.fence_counter == 1
    control_path.write_bytes(original_bytes)
    os.chmod(control_path, 0o600)
    before_control = control_path.read_bytes()
    before_marker = marker_path.read_bytes()
    inspection = generation.inspect_installation(config)
    assert inspection.state == BLOCKED_COUNTER_MISMATCH
    with pytest.raises(SystemRecoveryError):
        generation.SystemRecoveryGenerationProvider(config).load()
    assert control_path.read_bytes() == before_control
    assert marker_path.read_bytes() == before_marker


@pytest.mark.integration
def test_should_block_marker_ahead_without_matching_prepared_record(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    provider = generation.SystemRecoveryGenerationProvider(config)
    provider.initialize()
    provider.close()
    marker_path = Path(config.db_path).parent / ".crf-recovery-installation.json"
    marker = generation.read_marker(config)
    assert marker is not None
    canonical = json.dumps(
        {
            "version": 1,
            "installation_id": marker.installation_id,
            "control_id": marker.control_id,
            "fence_counter": 5,
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    marker_path.write_bytes(canonical)
    os.chmod(marker_path, 0o600)
    assert generation.inspect_installation(config).state == BLOCKED_COUNTER_MISMATCH
    with pytest.raises(SystemRecoveryError):
        generation.SystemRecoveryGenerationProvider(config).load()


@pytest.mark.integration
def test_should_block_installation_id_mismatch_between_marker_and_control(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    provider = generation.SystemRecoveryGenerationProvider(config)
    provider.initialize()
    provider.close()
    marker_path = Path(config.db_path).parent / ".crf-recovery-installation.json"
    marker = generation.read_marker(config)
    assert marker is not None
    canonical = json.dumps(
        {
            "version": 1,
            "installation_id": "9" * 32,
            "control_id": marker.control_id,
            "fence_counter": 0,
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    marker_path.write_bytes(canonical)
    os.chmod(marker_path, 0o600)
    assert generation.inspect_installation(config).state == BLOCKED_LOST_ANCHOR
    with pytest.raises(SystemRecoveryError):
        generation.SystemRecoveryGenerationProvider(config).load()


@pytest.mark.integration
def test_should_block_artifacts_without_valid_journal_and_missing_active_db(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    sentinel = write_sentinel_db(config)
    provider = generation.SystemRecoveryGenerationProvider(config)
    provider.initialize()
    provider.close()
    data_dir = sentinel.parent
    artifact = data_dir / ("crf_editor.db.crf-recovery-old-" + "a" * 32)
    artifact.write_bytes(b"old")
    inspection = generation.inspect_installation(config)
    assert inspection.state == BLOCKED_ARTIFACTS
    sentinel.unlink()
    inspection_missing = generation.inspect_installation(config)
    assert inspection_missing.state == BLOCKED_ACTIVE_MISSING
    with pytest.raises(SystemRecoveryError):
        generation.SystemRecoveryGenerationProvider(config).load()


@pytest.mark.integration
def test_should_refuse_legacy_initialize_when_control_root_is_unexpectedly_nonempty(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    root = prepare_private_dir(Path(config.system_backup_root))
    (root / "leftover.bin").write_bytes(b"x")
    provider = generation.SystemRecoveryGenerationProvider(config)
    assert provider.inspect().state == BLOCKED_INVALID_CONTROL
    with pytest.raises(SystemRecoveryError):
        provider.initialize()
    assert not (root / "control.sqlite3").exists()


@pytest.mark.integration
def test_should_invalidate_and_reload_verified_cache(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    write_sentinel_db(config)
    provider = generation.SystemRecoveryGenerationProvider(config)
    with pytest.raises(SystemRecoveryError):
        provider.snapshot()
    snapshot = provider.initialize()
    assert provider.snapshot() == snapshot
    provider.invalidate()
    with pytest.raises(SystemRecoveryError):
        provider.snapshot()
    reloaded = provider.load()
    assert reloaded == snapshot
    assert provider.snapshot() == snapshot
    provider.close()


# --- round 1 consolidated repair regressions -------------------------------


def _staged_with_plans(provider, tmp_path: Path, clock: FakeClock, config):
    control, request_id = _accepted_request(provider, tmp_path, clock)
    for phase in ("admission_closed", "quiescent", "protection_verified", "staged_verified"):
        control.transition_request(request_id, to_phase=phase)
    control.record_activation_plan(request_id, _plan("target", "a" * 32))
    control.record_activation_plan(request_id, _plan("rollback", "b" * 32))
    return control, request_id


@pytest.mark.integration
def test_should_fail_closed_when_initialized_business_db_is_missing_and_never_bootstrap_empty(
    tmp_path: Path,
) -> None:
    config = make_config(tmp_path)
    sentinel = write_sentinel_db(config)
    provider = generation.SystemRecoveryGenerationProvider(config)
    snapshot = provider.initialize()
    provider.close()
    sentinel.unlink()
    second = generation.SystemRecoveryGenerationProvider(config)
    assert second.inspect().state == BLOCKED_ACTIVE_MISSING
    with pytest.raises(SystemRecoveryError):
        second.load()
    with pytest.raises(SystemRecoveryError):
        second.initialize()
    assert not sentinel.exists()
    assert generation.read_marker(config).fence_counter == snapshot.counter


@pytest.mark.integration
def test_should_reject_db_or_marker_inside_switched_subtrees_or_backup_root(tmp_path: Path) -> None:
    configs = [
        make_config(tmp_path / "logos", db_dir="uploads/logos/data"),
        make_config(tmp_path / "org-logos", db_dir="uploads/organization-logos/data"),
        make_config(
            tmp_path / "history",
            db_dir="hist/objects/data",
            design_history_path=tmp_path / "history" / "hist",
        ),
        make_config(tmp_path / "backup-root", db_dir="data", backup_path=str(tmp_path / "backup-root" / "data")),
        make_config(
            tmp_path / "backup-subtree",
            db_dir="data",
            backup_path=str(tmp_path / "backup-subtree" / "uploads" / "logos" / "backup"),
        ),
    ]
    for config in configs:
        write_sentinel_db(config)
        provider = generation.SystemRecoveryGenerationProvider(config)
        assert provider.inspect().state == BLOCKED_PATH
        with pytest.raises(SystemRecoveryError):
            provider.initialize()
        assert not (Path(config.db_path).parent / ".crf-recovery-installation.json").exists()
        provider.close()


@pytest.mark.integration
@pytest.mark.parametrize(
    ("db_dir", "backup_name"),
    [("uploads", "external_backups"), ("design_history", "system_backups")],
)
def test_should_allow_marker_at_unswitched_upload_or_history_parent(
    tmp_path: Path, db_dir: str, backup_name: str
) -> None:
    backup_path = tmp_path / backup_name if backup_name != "system_backups" else None
    config = make_config(tmp_path, db_dir=db_dir, backup_path=str(backup_path) if backup_path else None)
    write_sentinel_db(config)
    provider = generation.SystemRecoveryGenerationProvider(config)
    try:
        snapshot = provider.initialize()
        assert snapshot.counter == 0
        marker = Path(config.db_path).parent / ".crf-recovery-installation.json"
        assert marker.is_file()
    finally:
        provider.close()


@pytest.mark.integration
def test_should_commit_fence_and_auth_fenced_phase_in_one_transaction_then_resolve_on_load(
    tmp_path: Path,
) -> None:
    clock = FakeClock()
    config = make_config(tmp_path)
    write_sentinel_db(config)
    provider = generation.SystemRecoveryGenerationProvider(config, clock=clock)
    provider.initialize()
    control, request_id = _staged_with_plans(provider, tmp_path, clock, config)
    raw = direct_control_connect(config)
    try:
        raw.execute(
            "CREATE TRIGGER fail_phase BEFORE UPDATE OF phase ON recovery_request"
            " BEGIN SELECT RAISE(ABORT, 'synthetic'); END"
        )
    finally:
        raw.close()
    with pytest.raises(SystemRecoveryError):
        provider.fence(request_id=request_id)
    marker = generation.read_marker(config)
    assert marker is not None and marker.fence_counter == 1
    _install, pending = control.read_install_and_generation()
    assert pending.active_counter == 0 and pending.prepared_counter == 1
    assert pending.prepared_request_id == request_id
    assert control.get_request(request_id).phase == "staged_verified"
    events = [entry.event_code for entry in control.list_journal(request_id, limit=100).items]
    assert "fence_prepared" in events and "fence_committed" not in events
    raw = direct_control_connect(config)
    try:
        raw.execute("DROP TRIGGER fail_phase")
    finally:
        raw.close()
    second = generation.SystemRecoveryGenerationProvider(config, clock=clock)
    resolved = second.load()
    assert resolved.counter == 1
    assert control.get_request(request_id).phase == "auth_fenced"
    events = [entry.event_code for entry in control.list_journal(request_id, limit=100).items]
    assert events[-2:] == ["fence_committed", "auth_fenced"]
    with pytest.raises(SystemRecoveryError):
        control.transition_request(request_id, to_phase="aborted_before_switch")
    second.close()
    control.close()
    provider.close()


@pytest.mark.integration
def test_should_refuse_request_bound_fence_with_wrong_phase_owner_or_generation_without_mutation(
    tmp_path: Path,
) -> None:
    clock = FakeClock()
    config = make_config(tmp_path)
    write_sentinel_db(config)
    provider = generation.SystemRecoveryGenerationProvider(config, clock=clock)
    provider.initialize()
    control, accepted_id = _accepted_request(provider, tmp_path, clock)
    control.record_activation_plan(accepted_id, _plan("target", "a" * 32))
    control.record_activation_plan(accepted_id, _plan("rollback", "b" * 32))
    with pytest.raises(SystemRecoveryError):
        provider.fence(request_id=accepted_id)
    _install, pending = control.read_install_and_generation()
    assert pending.prepared_generation is None and pending.active_counter == 0
    assert generation.read_marker(config).fence_counter == 0
    assert control.get_request(accepted_id).phase == "accepted"
    for phase in ("admission_closed", "quiescent", "protection_verified", "staged_verified"):
        control.transition_request(accepted_id, to_phase=phase)
    provider.load()
    raw = direct_control_connect(config)
    try:
        raw.execute("DELETE FROM owner WHERE id=1")
    finally:
        raw.close()
    with pytest.raises(SystemRecoveryError):
        provider.fence(request_id=accepted_id)
    _install, pending = control.read_install_and_generation()
    assert pending.prepared_generation is None and pending.active_counter == 0
    assert control.get_request(accepted_id).phase == "staged_verified"
    control.close()
    provider.close()


@pytest.mark.integration
def test_should_refuse_request_bound_fence_for_old_generation_and_terminal_request(tmp_path: Path) -> None:
    clock = FakeClock()
    config = make_config(tmp_path)
    write_sentinel_db(config)
    provider = generation.SystemRecoveryGenerationProvider(config, clock=clock)
    provider.initialize()
    control, request_id = _staged_with_plans(provider, tmp_path, clock, config)
    provider.fence()
    with pytest.raises(SystemRecoveryError):
        provider.fence(request_id=request_id)
    _install, pending = control.read_install_and_generation()
    assert pending.active_counter == 1 and pending.prepared_generation is None
    assert generation.read_marker(config).fence_counter == 1
    control.close()
    provider.close()
    other = make_config(tmp_path / "terminal")
    write_sentinel_db(other)
    clock2 = FakeClock()
    provider2 = generation.SystemRecoveryGenerationProvider(other, clock=clock2)
    provider2.initialize()
    from src.services.system_recovery_types import RecoveryActor, TargetAdminProof

    snapshot = provider2.snapshot()
    actor = RecoveryActor(1, "admin", 3, snapshot.generation)
    from tests.recovery_lifecycle_helpers import seed_full_set_review_metadata

    seed_full_set_review_metadata(other, "c" * 32)
    publication = SystemRecoveryControl(other, clock=clock2).publish_review(
        actor,
        target_kind="full_set",
        target_id="c" * 32,
        expected_manifest_sha256="d" * 64,
        compatibility_digest="e" * 64,
        contract_digest="f" * 64,
        proof=TargetAdminProof(7, "backup-admin", "2026-12-17T12:00:00Z"),
    )
    control2 = SystemRecoveryControl(other, clock=clock2)
    accepted = control2.accept_request(
        actor,
        request_id="9" * 32,
        review_id=publication.review.review_id,
        token=publication.token,
        target_kind="full_set",
        target_id="c" * 32,
        expected_manifest_sha256="d" * 64,
        compatibility_digest="e" * 64,
        contract_digest="f" * 64,
    )
    control2.transition_request(accepted.request.request_id, to_phase="aborted_before_switch")
    with pytest.raises(SystemRecoveryError):
        provider2.fence(request_id=accepted.request.request_id)
    assert generation.read_marker(other).fence_counter == 0
    control2.close()
    provider2.close()


@pytest.mark.integration
def test_should_verify_and_fsync_marker_before_committing_advanced_marker_control_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = FakeClock()
    config = make_config(tmp_path)
    write_sentinel_db(config)
    provider = generation.SystemRecoveryGenerationProvider(config, clock=clock)
    provider.initialize()
    control, request_id = _staged_with_plans(provider, tmp_path, clock, config)
    original_complete = SystemRecoveryControl.complete_generation_fence

    def fail_complete(self, *args, **kwargs):
        raise SystemRecoveryError("SYSTEM_RECOVERY_OUTCOME_UNKNOWN", "恢复结果未确认，请检查当前状态", 500)

    monkeypatch.setattr(SystemRecoveryControl, "complete_generation_fence", fail_complete)
    with pytest.raises(SystemRecoveryError):
        provider.fence(request_id=request_id)
    monkeypatch.setattr(SystemRecoveryControl, "complete_generation_fence", original_complete)
    inspection = generation.inspect_installation(config)
    assert inspection.pending_fence == "marker_advanced"
    real_fsync = generation.os.fsync
    monkeypatch.setattr(generation.os, "fsync", lambda fd: (_ for _ in ()).throw(OSError("synthetic fsync")))
    second = generation.SystemRecoveryGenerationProvider(config, clock=clock)
    with pytest.raises(SystemRecoveryError):
        second.load()
    with pytest.raises(SystemRecoveryError):
        second.snapshot()
    _install, pending = control.read_install_and_generation()
    assert pending.active_counter == 0 and pending.prepared_counter == 1
    assert control.get_request(request_id).phase == "staged_verified"
    monkeypatch.setattr(generation.os, "fsync", real_fsync)
    events: list[str] = []

    def record_fsync(fd: int) -> None:
        events.append("fsync")
        real_fsync(fd)

    def record_complete(self, *args, **kwargs):
        events.append("complete")
        return original_complete(self, *args, **kwargs)

    monkeypatch.setattr(generation.os, "fsync", record_fsync)
    monkeypatch.setattr(SystemRecoveryControl, "complete_generation_fence", record_complete)
    resolved = second.load()
    assert resolved.counter == 1
    assert events.count("fsync") >= 2
    assert events.index("complete") > max(index for index, item in enumerate(events) if item == "fsync")
    assert control.get_request(request_id).phase == "auth_fenced"
    second.close()
    control.close()
    provider.close()
