"""C7A control: durable external catalog — policy/due/request/idempotency/phases/ownership/pins."""

from __future__ import annotations

import os
import sqlite3
import stat
import threading
from pathlib import Path

import pytest

from src.config import AppConfig, DatabaseConfig, StorageConfig
from src.services import system_backup_control as control
from src.services.system_backup_errors import SystemBackupError
from src.services.system_backup_types import BackupLimits, RunIdentity, SetDescriptor


def _config(tmp_path: Path) -> AppConfig:
    return AppConfig(
        database=DatabaseConfig(path=str(tmp_path / "data" / "crf_editor.db")),
        storage=StorageConfig(upload_path=str(tmp_path / "uploads")),
    )


@pytest.fixture()
def store(tmp_path: Path) -> control.ControlStore:
    return control.ControlStore(_config(tmp_path))


def _actor(name: str = "admin") -> control.Principal:
    return control.Principal(user_id=1, username=name, auth_version=3)


# --- schema / isolation ----------------------------------------------------


def test_control_db_lives_outside_business_db(store: control.ControlStore, tmp_path: Path) -> None:
    store.initialize()
    assert store.path == (tmp_path / "data" / "system_backups" / "control.sqlite3").resolve()
    assert store.path.is_file()


def test_initialize_is_idempotent(store: control.ControlStore) -> None:
    store.initialize()
    store.initialize()
    assert store.get_policy().generation == 0


# --- policy ----------------------------------------------------------------


def test_default_policy(store: control.ControlStore) -> None:
    store.initialize()
    current = store.get_policy()
    assert current.generation == 0
    policy = current.policy
    assert policy.schedule_enabled is True
    assert policy.schedule_time == "02:00"
    assert policy.age_enabled is True
    assert policy.age_days == 30
    assert policy.size_enabled is False
    assert policy.size_bytes is None


def test_save_policy_requires_matching_generation(store: control.ControlStore) -> None:
    store.initialize()
    current = store.get_policy()
    updated = current.policy.with_changes(age_days=45)
    saved = store.save_policy(expected_generation=0, policy=updated)
    assert saved.generation == 1
    with pytest.raises(SystemBackupError) as exc:
        store.save_policy(expected_generation=0, policy=updated)
    assert exc.value.status_code == 409


def test_policy_validation_rejects_invalid(store: control.ControlStore) -> None:
    store.initialize()
    with pytest.raises(SystemBackupError):
        store.save_policy(expected_generation=0, policy=store.get_policy().policy.with_changes(schedule_time="25:00"))
    with pytest.raises(SystemBackupError):
        store.save_policy(expected_generation=0, policy=store.get_policy().policy.with_changes(age_days=0))
    with pytest.raises(SystemBackupError):
        store.save_policy(
            expected_generation=0,
            policy=store.get_policy().policy.with_changes(size_enabled=True, size_bytes=None),
        )


def test_disabled_size_may_retain_positive_bytes(store: control.ControlStore) -> None:
    store.initialize()
    saved = store.save_policy(
        expected_generation=0,
        policy=store.get_policy().policy.with_changes(size_enabled=False, size_bytes=123),
    )
    assert saved.policy.size_bytes == 123


def test_policy_cannot_rewind_generation(store: control.ControlStore) -> None:
    store.initialize()
    store.save_policy(expected_generation=0, policy=store.get_policy().policy.with_changes(age_days=10))
    with pytest.raises(SystemBackupError):
        store.save_policy(expected_generation=5, policy=store.get_policy().policy.with_changes(age_days=11))


# --- manual request idempotency -------------------------------------------


def test_claim_manual_creates_run(store: control.ControlStore) -> None:
    store.initialize()
    claim = store.claim_manual(_actor(), request_id="a" * 32, input_hash="b" * 64)
    assert claim.replayed is False
    run = store.get_run(claim.run_id)
    assert run.status == "accepted"
    assert run.origin == "manual"


def test_claim_manual_replay_returns_same_run(store: control.ControlStore) -> None:
    store.initialize()
    first = store.claim_manual(_actor(), request_id="a" * 32, input_hash="b" * 64)
    again = store.claim_manual(_actor(), request_id="a" * 32, input_hash="b" * 64)
    assert again.replayed is True
    assert again.run_id == first.run_id


def test_claim_manual_changed_input_conflicts(store: control.ControlStore) -> None:
    store.initialize()
    store.claim_manual(_actor(), request_id="a" * 32, input_hash="b" * 64)
    with pytest.raises(SystemBackupError) as exc:
        store.claim_manual(_actor(), request_id="a" * 32, input_hash="c" * 64)
    assert exc.value.status_code == 409
    assert exc.value.code == "SYSTEM_BACKUP_REQUEST_CONFLICT"


def test_claim_manual_busy_when_active_other_run(store: control.ControlStore) -> None:
    store.initialize()
    store.claim_manual(_actor(), request_id="a" * 32, input_hash="b" * 64)
    with pytest.raises(SystemBackupError) as exc:
        store.claim_manual(_actor(), request_id="d" * 32, input_hash="e" * 64)
    assert exc.value.code == "SYSTEM_BACKUP_BUSY"


def test_claim_manual_replay_works_even_when_previous_terminal(store: control.ControlStore) -> None:
    store.initialize()
    first = store.claim_manual(_actor(), request_id="a" * 32, input_hash="b" * 64)
    store.transition(first.run_id, to="failed", error_code="X", error_detail="boom")
    replay = store.claim_manual(_actor(), request_id="a" * 32, input_hash="b" * 64)
    assert replay.run_id == first.run_id
    assert replay.replayed is True


def test_lookup_by_request_scoped_to_actor(store: control.ControlStore) -> None:
    store.initialize()
    claim = store.claim_manual(_actor("alice"), request_id="a" * 32, input_hash="b" * 64)
    found = store.find_by_request(_actor("alice"), "a" * 32)
    assert found is not None and found.run_id == claim.run_id
    assert store.find_by_request(_actor("bob"), "a" * 32) is None


def test_claim_manual_stores_actor_identity_not_token(store: control.ControlStore) -> None:
    store.initialize()
    claim = store.claim_manual(_actor("admin"), request_id="a" * 32, input_hash="b" * 64)
    run = store.get_run(claim.run_id)
    assert run.actor_username == "admin"
    assert run.actor_user_id == 1


# --- single active full owner ---------------------------------------------


def test_only_one_active_full_owner(store: control.ControlStore) -> None:
    store.initialize()
    store.acquire_active_owner(control.OperationOwner(kind="full", run_id="f" * 32))
    with pytest.raises(SystemBackupError):
        store.acquire_active_owner(control.OperationOwner(kind="full", run_id="g" * 32))


def test_owner_released_on_terminal(store: control.ControlStore) -> None:
    store.initialize()
    owner = control.OperationOwner(kind="full", run_id="f" * 32)
    store.acquire_active_owner(owner)
    store.release_active_owner("f" * 32)
    store.acquire_active_owner(control.OperationOwner(kind="full", run_id="g" * 32))


# --- phase transitions -----------------------------------------------------


def test_phase_transitions_are_ordered(store: control.ControlStore) -> None:
    store.initialize()
    claim = store.claim_manual(_actor(), request_id="a" * 32, input_hash="b" * 64)
    store.transition(claim.run_id, to="capturing")
    store.transition(claim.run_id, to="rendering")
    store.transition(claim.run_id, to="verifying")
    store.transition(claim.run_id, to="publishing")
    store.transition(claim.run_id, to="complete", set_id="c" * 32)
    with pytest.raises(SystemBackupError):
        store.transition(claim.run_id, to="capturing")


def test_cannot_skip_phases(store: control.ControlStore) -> None:
    store.initialize()
    claim = store.claim_manual(_actor(), request_id="a" * 32, input_hash="b" * 64)
    with pytest.raises(SystemBackupError):
        store.transition(claim.run_id, to="complete", set_id="c" * 32)


def test_terminal_is_final(store: control.ControlStore) -> None:
    store.initialize()
    claim = store.claim_manual(_actor(), request_id="a" * 32, input_hash="b" * 64)
    store.transition(claim.run_id, to="cancelled")
    with pytest.raises(SystemBackupError):
        store.transition(claim.run_id, to="capturing")


# --- due-date identity -----------------------------------------------------


def test_claim_due_unique_per_date(store: control.ControlStore) -> None:
    store.initialize()
    first = store.claim_due(
        local_date="2026-12-13", provenance=control.DueProvenance(zone="UTC", offset_minutes=0, time="02:00")
    )
    assert first is not None
    again = store.claim_due(
        local_date="2026-12-13", provenance=control.DueProvenance(zone="UTC", offset_minutes=0, time="02:00")
    )
    assert again is None  # already claimed, no new run


def test_next_due_advances_past_claimed(store: control.ControlStore) -> None:
    store.initialize()
    store.claim_due(
        local_date="2026-12-13", provenance=control.DueProvenance(zone="UTC", offset_minutes=0, time="02:00")
    )
    record = store.get_last_due()
    assert record.local_date == "2026-12-13"


def test_due_attempts_bounded(store: control.ControlStore) -> None:
    store.initialize()
    claim = store.claim_due(
        local_date="2026-12-13", provenance=control.DueProvenance(zone="UTC", offset_minutes=0, time="02:00")
    )
    assert claim is not None
    store.transition(claim.run_id, to="failed", error_code="X", error_detail="boom")
    retry = store.claim_due_retry(local_date="2026-12-13")
    assert retry is not None
    assert store.attempts_for("2026-12-13") == 2


# --- sets / pins / tombstones ---------------------------------------------


def _descriptor(set_id: str = "c" * 32, *, bytes_: int = 2048) -> SetDescriptor:
    return SetDescriptor(
        set_id=set_id,
        run_id="1" * 32,
        origin="manual",
        captured_at="2026-12-13T02:00:00Z",
        completed_at="2026-12-13T02:05:00Z",
        byte_count=bytes_,
        project_count=2,
        active_project_count=2,
        manifest_sha256="4" * 64,
        usable=True,
    )


def test_register_and_list_sets(store: control.ControlStore) -> None:
    store.initialize()
    store.register_set(_descriptor())
    page = store.list_sets(page=1, limit=20)
    assert page.total == 1
    assert page.items[0].set_id == "c" * 32


def test_list_runs_is_paged(store: control.ControlStore) -> None:
    store.initialize()
    store.claim_manual(_actor(), request_id="a" * 32, input_hash="b" * 64)
    page = store.list_runs(page=1, limit=20)
    assert page.total == 1
    assert page.items[0].origin == "manual"
    with pytest.raises(SystemBackupError):
        store.list_runs(page=1, limit=0)


def test_set_pin_blocks_and_releases(store: control.ControlStore) -> None:
    store.initialize()
    store.register_set(_descriptor())
    pin = store.pin_set("c" * 32, purpose="reader")
    assert store.is_pinned("c" * 32)
    store.release_pin(pin)
    assert not store.is_pinned("c" * 32)


def test_tombstone_then_reconcile(store: control.ControlStore) -> None:
    store.initialize()
    store.register_set(_descriptor())
    store.tombstone_set("c" * 32)
    assert store.list_sets(page=1, limit=20).total == 0
    tombstones = store.pending_tombstones()
    assert "c" * 32 in tombstones
    store.reconcile_tombstone("c" * 32, residual_bytes=0)
    assert "c" * 32 not in store.pending_tombstones()


def test_latest_good_protection_point(store: control.ControlStore) -> None:
    store.initialize()
    store.register_set(_descriptor("c" * 32, bytes_=100))
    store.register_set(_descriptor("d" * 32, bytes_=200))
    latest = store.latest_usable_set()
    assert latest is not None and latest.set_id == "d" * 32


def test_run_identity_and_limits_are_data(store: control.ControlStore) -> None:
    store.initialize()
    ident = RunIdentity(run_id="1" * 32, origin="manual", input_hash="b" * 64)
    assert ident.origin == "manual"
    assert BackupLimits().max_files == 100000


def test_control_survives_process_restart(tmp_path: Path) -> None:
    cfg = _config(tmp_path)
    store = control.ControlStore(cfg)
    store.initialize()
    claim = store.claim_manual(_actor(), request_id="a" * 32, input_hash="b" * 64)
    reopened = control.ControlStore(cfg)
    reopened.initialize()
    assert reopened.get_run(claim.run_id) is not None


def test_concurrent_claims_single_winner(tmp_path: Path) -> None:
    import threading

    store = control.ControlStore(_config(tmp_path))
    store.initialize()
    results: list[bool] = []
    barrier = threading.Barrier(2)

    def attempt(request_id: str) -> None:
        barrier.wait()
        try:
            store.claim_manual(_actor(), request_id=request_id, input_hash="b" * 64)
            results.append(True)
        except SystemBackupError:
            results.append(False)

    threads = [threading.Thread(target=attempt, args=(rid,)) for rid in ("a" * 32, "d" * 32)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert results.count(True) == 1


# --- F1: control initialization must not bypass the validated private root --


def test_control_initialize_refuses_symlinked_backup_root(tmp_path: Path) -> None:
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    link.symlink_to(real, target_is_directory=True)
    cfg = AppConfig(
        database=DatabaseConfig(path=str(tmp_path / "data" / "crf_editor.db")),
        storage=StorageConfig(upload_path=str(tmp_path / "uploads"), system_backup_path=str(link)),
    )
    store = control.ControlStore(cfg)
    with pytest.raises(SystemBackupError):
        store.initialize()
    assert not (real / "control.sqlite3").exists()
    assert list(real.iterdir()) == []


def test_control_initialize_refuses_symlinked_control_file(tmp_path: Path) -> None:
    root = tmp_path / "data" / "system_backups"
    root.mkdir(parents=True, mode=0o700)
    os.chmod(root, 0o700)
    target = tmp_path / "target.sqlite3"
    sqlite3.connect(str(target)).execute("CREATE TABLE keep(x)").connection.close()
    original = target.read_bytes()
    (root / "control.sqlite3").symlink_to(target)
    with pytest.raises(SystemBackupError):
        control.ControlStore(_config(tmp_path)).initialize()
    assert target.read_bytes() == original


def test_control_initialize_refuses_hardlinked_control_file(tmp_path: Path) -> None:
    root = tmp_path / "data" / "system_backups"
    root.mkdir(parents=True, mode=0o700)
    os.chmod(root, 0o700)
    outside = tmp_path / "shared.sqlite3"
    sqlite3.connect(str(outside)).execute("CREATE TABLE keep(x)").connection.close()
    original = outside.read_bytes()
    os.link(outside, root / "control.sqlite3")
    with pytest.raises(SystemBackupError):
        control.ControlStore(_config(tmp_path)).initialize()
    assert outside.read_bytes() == original


def test_control_initialize_refuses_nonregular_control_file(tmp_path: Path) -> None:
    root = tmp_path / "data" / "system_backups"
    root.mkdir(parents=True, mode=0o700)
    os.chmod(root, 0o700)
    (root / "control.sqlite3").mkdir()  # directory, not a regular file
    with pytest.raises(SystemBackupError):
        control.ControlStore(_config(tmp_path)).initialize()


def test_control_initialize_rejects_root_overlapping_upload(tmp_path: Path) -> None:
    upload = tmp_path / "uploads"
    upload.mkdir()
    cfg = AppConfig(
        database=DatabaseConfig(path=str(tmp_path / "data" / "crf_editor.db")),
        storage=StorageConfig(upload_path=str(upload), system_backup_path=str(upload / "backups")),
    )
    with pytest.raises(SystemBackupError):
        control.ControlStore(cfg).initialize()
    assert not (upload / "backups").exists()


def test_control_initialize_creates_private_control_file(tmp_path: Path) -> None:
    store = control.ControlStore(_config(tmp_path))
    store.initialize()
    info = store.path.lstat()
    assert stat.S_ISREG(info.st_mode)
    assert stat.S_IMODE(info.st_mode) == 0o600
    assert info.st_nlink == 1


# --- F3: one shared full/C8-restore owner slot ----------------------------


def _restore_owner(run_id: str = "9" * 32) -> control.OperationOwner:
    return control.OperationOwner(kind="restore", run_id=run_id)


def test_restore_owner_blocks_manual_full_claim(store: control.ControlStore) -> None:
    store.initialize()
    store.acquire_active_owner(_restore_owner())
    with pytest.raises(SystemBackupError) as exc:
        store.claim_manual(_actor(), request_id="a" * 32, input_hash="b" * 64)
    assert exc.value.status_code == 409
    assert store.list_runs(page=1, limit=20).total == 0


def test_full_owner_blocks_restore_claim(store: control.ControlStore) -> None:
    store.initialize()
    store.claim_manual(_actor(), request_id="a" * 32, input_hash="b" * 64)
    with pytest.raises(SystemBackupError) as exc:
        store.acquire_active_owner(_restore_owner())
    assert exc.value.status_code == 409


def test_restore_owner_blocks_scheduled_due_claim(store: control.ControlStore) -> None:
    store.initialize()
    store.acquire_active_owner(_restore_owner())
    with pytest.raises(SystemBackupError) as exc:
        store.claim_due(
            local_date="2026-12-13", provenance=control.DueProvenance(zone="UTC", offset_minutes=0, time="02:00")
        )
    assert exc.value.status_code == 409


def test_restore_owner_blocks_due_retry(store: control.ControlStore) -> None:
    store.initialize()
    claim = store.claim_due(
        local_date="2026-12-13", provenance=control.DueProvenance(zone="UTC", offset_minutes=0, time="02:00")
    )
    store.transition(claim.run_id, to="failed", error_code="X", error_detail="boom")
    store.acquire_active_owner(_restore_owner())
    with pytest.raises(SystemBackupError) as exc:
        store.claim_due_retry(local_date="2026-12-13")
    assert exc.value.status_code == 409
    assert store.attempts_for("2026-12-13") == 1  # no orphan retry attempt recorded


def test_terminal_releases_owner_for_new_claim(store: control.ControlStore) -> None:
    store.initialize()
    first = store.claim_manual(_actor(), request_id="a" * 32, input_hash="b" * 64)
    store.transition(first.run_id, to="failed", error_code="X", error_detail="boom")
    second = store.claim_manual(_actor(), request_id="d" * 32, input_hash="e" * 64)
    assert second.run_id != first.run_id
    assert second.replayed is False


def test_same_owner_reacquire_is_idempotent_replay(store: control.ControlStore) -> None:
    store.initialize()
    owner = _restore_owner()
    store.acquire_active_owner(owner)
    store.acquire_active_owner(owner)  # no error, no duplicate


def test_release_only_by_owning_run(store: control.ControlStore) -> None:
    store.initialize()
    store.acquire_active_owner(_restore_owner())
    assert store.release_active_owner("8" * 32) is False
    with pytest.raises(SystemBackupError):
        store.acquire_active_owner(control.OperationOwner(kind="full", run_id="7" * 32))
    assert store.release_active_owner("9" * 32) is True
    store.acquire_active_owner(control.OperationOwner(kind="full", run_id="7" * 32))


def test_owner_kind_must_be_closed(store: control.ControlStore) -> None:
    store.initialize()
    with pytest.raises(SystemBackupError):
        store.acquire_active_owner(control.OperationOwner(kind="other", run_id="1" * 32))


def test_cross_kind_owner_conflict_on_separate_connections(tmp_path: Path) -> None:
    import threading

    cfg = _config(tmp_path)
    first = control.ControlStore(cfg)
    second = control.ControlStore(cfg)
    first.initialize()
    outcome: list[str] = []

    def claim_restore() -> None:
        try:
            first.acquire_active_owner(_restore_owner())
            outcome.append("restore")
        except SystemBackupError:
            outcome.append("blocked")

    def claim_manual() -> None:
        try:
            second.claim_manual(_actor(), request_id="a" * 32, input_hash="b" * 64)
            outcome.append("manual")
        except SystemBackupError:
            outcome.append("blocked")

    threads = [threading.Thread(target=claim_restore), threading.Thread(target=claim_manual)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert outcome.count("blocked") == 1
    assert len(set(outcome)) == 2


# --- F1 round2: every subsequent access re-validates root/control-file identity --


def _backup_config(tmp_path: Path, root: Path) -> AppConfig:
    return AppConfig(
        database=DatabaseConfig(path=str(tmp_path / "data" / "crf_editor.db")),
        storage=StorageConfig(upload_path=str(tmp_path / "uploads"), system_backup_path=str(root)),
    )


def _initialized_decoy(tmp_path: Path) -> Path:
    """A genuinely initialized control DB in its own root, used as a substitution target."""
    decoy_root = tmp_path / "decoy-root"
    decoy_store = control.ControlStore(_backup_config(tmp_path, decoy_root))
    decoy_store.initialize()
    return decoy_root


def _snapshot(directory: Path) -> dict[str, tuple[bytes, int, int]]:
    result: dict[str, tuple[bytes, int, int]] = {}
    for entry in sorted(directory.iterdir()):
        info = entry.lstat()
        if stat.S_ISREG(info.st_mode):
            result[entry.name] = (entry.read_bytes(), info.st_ino, info.st_nlink)
        else:
            result[entry.name] = (b"", info.st_ino, info.st_nlink)
    return result


def test_should_refuse_save_policy_after_root_swapped_to_symlink(tmp_path: Path) -> None:
    """The original main repro: swap the validated root for a symlink after init."""
    store = control.ControlStore(_config(tmp_path))
    store.initialize()
    root = Path(store.path).parent
    preserved = tmp_path / "preserved-root"
    root.rename(preserved)
    preserved_before = _snapshot(preserved)
    decoy_root = _initialized_decoy(tmp_path)
    before = _snapshot(decoy_root)
    root.symlink_to(decoy_root, target_is_directory=True)
    with pytest.raises(SystemBackupError):
        store.save_policy(expected_generation=0, policy=store.get_policy().policy.with_changes(age_days=9))
    assert _snapshot(decoy_root) == before
    with pytest.raises(SystemBackupError):
        store.get_policy()
    assert _snapshot(preserved) == preserved_before


def test_should_refuse_access_after_root_renamed_away(tmp_path: Path) -> None:
    store = control.ControlStore(_config(tmp_path))
    store.initialize()
    root = Path(store.path).parent
    before = _snapshot(root)
    root.rename(tmp_path / "moved-root")
    with pytest.raises(SystemBackupError):
        store.get_policy()
    assert _snapshot(tmp_path / "moved-root") == before


def test_should_refuse_access_after_ancestor_replaced_by_symlink(tmp_path: Path) -> None:
    data = tmp_path / "data"
    root = data / "system_backups"
    cfg = _backup_config(tmp_path, root)
    store = control.ControlStore(cfg)
    store.initialize()
    data.rename(tmp_path / "data-preserved")
    decoy_dir = tmp_path / "decoy-data"
    decoy_dir.mkdir()
    (decoy_dir / "system_backups").mkdir(mode=0o700)
    decoy_store = control.ControlStore(
        AppConfig(
            database=DatabaseConfig(path=str(tmp_path / "other" / "crf_editor.db")),
            storage=StorageConfig(
                upload_path=str(tmp_path / "other-uploads"),
                system_backup_path=str(decoy_dir / "system_backups"),
            ),
        )
    )
    decoy_store.initialize()
    before = _snapshot(decoy_dir / "system_backups")
    data.symlink_to(decoy_dir, target_is_directory=True)
    with pytest.raises(SystemBackupError):
        store.get_policy()
    assert _snapshot(decoy_dir / "system_backups") == before


def test_should_refuse_after_control_file_swapped_for_symlink(tmp_path: Path) -> None:
    store = control.ControlStore(_config(tmp_path))
    store.initialize()
    root = Path(store.path).parent
    decoy_root = _initialized_decoy(tmp_path)
    target = decoy_root / "control.sqlite3"
    before = target.read_bytes()
    (root / "control.sqlite3").unlink()
    (root / "control.sqlite3").symlink_to(target)
    with pytest.raises(SystemBackupError):
        store.get_policy()
    assert target.read_bytes() == before


def test_should_refuse_after_control_file_replaced_by_hardlink(tmp_path: Path) -> None:
    store = control.ControlStore(_config(tmp_path))
    store.initialize()
    root = Path(store.path).parent
    outside = _initialized_decoy(tmp_path) / "control.sqlite3"
    before = outside.read_bytes()
    (root / "control.sqlite3").unlink()
    os.link(outside, root / "control.sqlite3")
    with pytest.raises(SystemBackupError):
        store.get_policy()
    assert outside.read_bytes() == before


def test_should_refuse_after_control_file_replaced_by_fresh_copy(tmp_path: Path) -> None:
    store = control.ControlStore(_config(tmp_path))
    store.initialize()
    root = Path(store.path).parent
    decoy_root = _initialized_decoy(tmp_path)
    (root / "control.sqlite3").unlink()
    (root / "control.sqlite3").write_bytes((decoy_root / "control.sqlite3").read_bytes())
    os.chmod(root / "control.sqlite3", 0o600)
    with pytest.raises(SystemBackupError):
        store.get_policy()


def test_should_refuse_after_control_file_removed(tmp_path: Path) -> None:
    store = control.ControlStore(_config(tmp_path))
    store.initialize()
    (Path(store.path).parent / "control.sqlite3").unlink()
    with pytest.raises(SystemBackupError):
        store.get_policy()
    assert not (Path(store.path)).exists()


def test_should_refuse_nonregular_or_permissive_control_file(tmp_path: Path) -> None:
    store = control.ControlStore(_config(tmp_path))
    store.initialize()
    path = Path(store.path)
    os.chmod(path, 0o644)
    with pytest.raises(SystemBackupError):
        store.get_policy()
    os.chmod(path, 0o600)
    path.rename(path.parent / "aside.sqlite3")
    path.mkdir()
    with pytest.raises(SystemBackupError):
        store.get_policy()


def test_should_refuse_symlinked_wal_companion_before_sqlite_opens(tmp_path: Path) -> None:
    store = control.ControlStore(_config(tmp_path))
    store.initialize()
    root = Path(store.path).parent
    for suffix in ("-wal", "-shm", "-journal"):
        stale = root / ("control.sqlite3" + suffix)
        if stale.exists():
            stale.unlink()
    victim = tmp_path / "victim.bin"
    victim.write_bytes(b"do not touch")
    (root / "control.sqlite3-wal").symlink_to(victim)
    with pytest.raises(SystemBackupError):
        store.get_policy()
    assert victim.read_bytes() == b"do not touch"


def test_should_allow_safe_unchanged_repeated_and_concurrent_access(tmp_path: Path) -> None:
    store = control.ControlStore(_config(tmp_path))
    store.initialize()
    for _ in range(5):
        assert store.get_policy().generation == 0
    outcomes: list[bool] = []
    barrier = threading.Barrier(4)

    def read() -> None:
        barrier.wait()
        try:
            store.get_policy()
            outcomes.append(True)
        except SystemBackupError:
            outcomes.append(False)

    threads = [threading.Thread(target=read) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert outcomes == [True] * 4


def test_should_allow_reconnect_with_unchanged_identity(tmp_path: Path) -> None:
    cfg = _config(tmp_path)
    first = control.ControlStore(cfg)
    first.initialize()
    claim = first.claim_manual(_actor(), request_id="a" * 32, input_hash="b" * 64)
    second = control.ControlStore(cfg)
    second.initialize()
    assert second.get_run(claim.run_id).run_id == claim.run_id
    assert second.save_policy(expected_generation=0, policy=second.get_policy().policy.with_changes(age_days=12))


# --- round3: terminal close, WAL+FULL, companion privacy, crash recovery ---


def test_close_is_terminal_and_idempotent(tmp_path: Path) -> None:
    store = control.ControlStore(_config(tmp_path))
    store.initialize()
    assert store.get_policy().generation == 0
    store.close()
    store.close()  # idempotent
    with pytest.raises(SystemBackupError):
        store.get_policy()
    with pytest.raises(SystemBackupError):
        store.save_policy(expected_generation=0, policy=control.Policy())


def test_fresh_store_after_close_is_independently_usable(tmp_path: Path) -> None:
    cfg = _config(tmp_path)
    first = control.ControlStore(cfg)
    first.initialize()
    first.close()
    second = control.ControlStore(cfg)
    second.initialize()
    assert second.get_policy().generation == 0


def test_concurrent_access_then_close(tmp_path: Path) -> None:
    store = control.ControlStore(_config(tmp_path))
    store.initialize()
    outcomes: list[bool] = []
    barrier = threading.Barrier(3)

    def read() -> None:
        barrier.wait()
        try:
            store.get_policy()
            outcomes.append(True)
        except SystemBackupError:
            outcomes.append(False)

    threads = [threading.Thread(target=read) for _ in range(3)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert outcomes == [True] * 3
    store.close()


def test_each_connection_uses_wal_and_synchronous_full(tmp_path: Path) -> None:
    store = control.ControlStore(_config(tmp_path))
    store.initialize()
    # Drive several independent connections (read + write) through the store.
    store.get_policy()
    store.save_policy(expected_generation=0, policy=store.get_policy().policy.with_changes(age_days=5))
    observed: list[tuple[str, int]] = []
    for _ in range(2):
        with store._connect(write=False) as connection:
            journal = connection.execute("PRAGMA journal_mode").fetchone()[0]
            sync = int(connection.execute("PRAGMA synchronous").fetchone()[0])
            observed.append((journal.lower(), sync))
    assert observed == [("wal", 2), ("wal", 2)]  # 2 == synchronous=FULL


def _companion_snapshot(root: Path) -> dict[str, tuple[int, int]]:
    result: dict[str, tuple[int, int]] = {}
    for name in sorted(os.listdir(root)):
        info = os.stat(root / name, follow_symlinks=False)
        result[name] = (stat.S_IMODE(info.st_mode), info.st_uid)
    return result


def test_sqlite_companions_are_private_without_umask_mutation(tmp_path: Path) -> None:
    """Genuine WAL/SHM creation stays 0600 without changing the process-global umask."""
    before_umask = os.umask(0o022)
    os.umask(before_umask)
    store = control.ControlStore(_config(tmp_path))
    store.initialize()
    root = Path(store.path).parent
    store.claim_manual(_actor(), request_id="a" * 32, input_hash="b" * 64)
    observed = _companion_snapshot(root)
    assert os.umask(0o022) == before_umask  # unchanged process umask
    os.umask(before_umask)
    for name in ("control.sqlite3", "control.sqlite3-wal", "control.sqlite3-shm"):
        if name in observed:
            assert observed[name][0] == 0o600
            assert observed[name][1] == os.geteuid()


def test_existing_unsafe_companions_refused_before_connect(tmp_path: Path) -> None:
    store = control.ControlStore(_config(tmp_path))
    store.initialize()
    root = Path(store.path).parent
    for suffix in ("-wal", "-shm", "-journal"):
        stale = root / ("control.sqlite3" + suffix)
        if stale.exists():
            stale.unlink()
    (root / "control.sqlite3-shm").write_bytes(b"")
    os.chmod(root / "control.sqlite3-shm", 0o644)
    with pytest.raises(SystemBackupError):
        store.get_policy()


def test_wal_crash_recovery_preserves_state(tmp_path: Path) -> None:
    """A synthetic subprocess abrupt exit leaves committed WAL; reopen recovers it intact.

    This is synthetic process-crash recovery, NOT physical power-failure proof.
    """
    import subprocess
    import sys

    cfg = _config(tmp_path)
    store = control.ControlStore(cfg)
    store.initialize()
    store.close()
    script = (
        "import os,sys,sqlite3\n"
        "from src.config import AppConfig, DatabaseConfig, StorageConfig\n"
        "from src.services import system_backup_control as control\n"
        f"cfg=AppConfig(database=DatabaseConfig(path={str(tmp_path / 'data' / 'crf_editor.db')!r}),"
        f" storage=StorageConfig(upload_path={str(tmp_path / 'uploads')!r},"
        f" system_backup_path={str(Path(cfg.system_backup_root))!r}))\n"
        "s=control.ControlStore(cfg); s.initialize()\n"
        "s.close()\n"
        # Hold a read connection open so the committed WAL cannot be checkpointed away,
        # then exit abruptly: the committed-but-uncheckpointed WAL is on disk at exit.
        f"keeper=sqlite3.connect(os.path.join({str(Path(cfg.system_backup_root))!r}, 'control.sqlite3'))\n"
        "keeper.execute('PRAGMA journal_mode=WAL'); keeper.execute('BEGIN')\n"
        "keeper.execute('SELECT 1 FROM policy').fetchone()\n"
        "s2=control.ControlStore(cfg); s2.initialize()\n"
        "cl=s2.claim_manual(control.Principal(1,'admin',3), request_id='a'*32, input_hash='b'*64)\n"
        "s2.transition(cl.run_id, to='capturing')\n"
        "os._exit(9)\n"
    )
    backend = Path(__file__).resolve().parents[1]
    env = dict(os.environ)
    for key in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY", "all_proxy", "ALL_PROXY"):
        env.pop(key, None)
    env["PYTHONPATH"] = str(backend)
    completed = subprocess.run(
        [sys.executable, "-c", script], cwd=str(backend), env=env, capture_output=True, timeout=60
    )
    assert completed.returncode == 9, completed.stderr
    wal = Path(cfg.system_backup_root) / "control.sqlite3-wal"
    assert wal.exists() and wal.stat().st_size > 0  # committed but not checkpointed
    reopened = control.ControlStore(cfg)
    reopened.initialize()
    run = reopened.find_by_request(control.Principal(1, "admin", 3), "a" * 32)
    assert run is not None and run.status == "capturing"
    assert run.actor_username == "admin" and run.actor_user_id == 1  # request/actor/provenance
    with reopened._connect(write=False) as connection:
        owner = connection.execute("SELECT kind, run_id FROM owner WHERE id = 1").fetchone()
        assert owner is not None and tuple(owner) == ("full", run.run_id)  # durable ownership
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


@pytest.mark.unit
def test_should_validate_policy_shape_limits_and_missing_row(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from src.schemas.system_backup import policy_to_control
    from src.schemas.system_backup import PolicyBody

    store = control.ControlStore(_config(tmp_path))
    store.initialize()
    base = store.get_policy().policy
    body = PolicyBody.model_validate(
        {
            "schedule": {"enabled": True, "time": "02:00"},
            "age": {"enabled": True, "days": 30},
            "size": {"enabled": False, "bytes": None},
        }
    )
    mapped = policy_to_control(body)
    assert (mapped.schedule_enabled, mapped.schedule_time, mapped.age_days) == (True, "02:00", 30)

    with pytest.raises(SystemBackupError):
        control._validate_policy("not-policy")  # type: ignore[arg-type]
    with pytest.raises(SystemBackupError):
        store.save_policy(expected_generation=0, policy=base.with_changes(schedule_time=None))
    with pytest.raises(SystemBackupError):
        store.save_policy(expected_generation=0, policy=base.with_changes(schedule_time="ab:cd"))
    with pytest.raises(SystemBackupError):
        store.save_policy(expected_generation=0, policy=base.with_changes(size_enabled=False, size_bytes=0))
    with pytest.raises(SystemBackupError):
        store.save_policy(expected_generation=0, policy=base.with_changes(schedule_time="24:00"))

    with sqlite3.connect(store.path) as connection:
        connection.execute("DELETE FROM policy")
        connection.commit()
    with pytest.raises(SystemBackupError):
        store.get_policy()
    store.close()


@pytest.mark.unit
def test_should_validate_control_operations_and_refuse_missing_targets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.services.system_backup_control import DueProvenance, OperationOwner

    store = control.ControlStore(_config(tmp_path))
    store.initialize()
    actor = _actor()
    with pytest.raises(SystemBackupError):
        store.claim_manual("bad", request_id="a" * 32, input_hash="b" * 64)  # type: ignore[arg-type]
    with pytest.raises(SystemBackupError):
        store.claim_manual(actor, request_id="", input_hash="b" * 64)
    with pytest.raises(SystemBackupError):
        store.acquire_active_owner(OperationOwner(kind="other", run_id="a" * 32))
    with pytest.raises(SystemBackupError):
        store.transition("missing", to="capturing")
    with pytest.raises(SystemBackupError):
        store.transition("missing", to="invalid")
    with pytest.raises(SystemBackupError):
        store.claim_due(local_date="", provenance=DueProvenance(zone="CST", offset_minutes=480, time="02:00"))
    with pytest.raises(SystemBackupError):
        store.claim_due(local_date="2026-12-13", provenance="bad")  # type: ignore[arg-type]
    assert store.claim_due_retry(local_date="2099-01-01") is None
    with pytest.raises(SystemBackupError):
        store.register_set("not-descriptor")  # type: ignore[arg-type]
    with pytest.raises(SystemBackupError):
        store.list_sets(page=0, limit=10)
    with pytest.raises(SystemBackupError):
        store.list_sets(page=1, limit=0)
    with pytest.raises(SystemBackupError):
        store.list_runs(page=0, limit=10)
    store.initialize()
    descriptor = SetDescriptor(
        set_id="a" * 32,
        run_id="b" * 32,
        origin="manual",
        captured_at="2026-12-13T00:00:00Z",
        completed_at="2026-12-13T00:00:00Z",
        byte_count=1,
        project_count=0,
        active_project_count=0,
        manifest_sha256="c" * 64,
        usable=True,
    )
    store.register_set(descriptor)
    pin = store.pin_set(descriptor.set_id, purpose="test")
    with pytest.raises(SystemBackupError) as protected:
        store.tombstone_set(descriptor.set_id)
    assert protected.value.code == "SYSTEM_BACKUP_PROTECTED"
    store.release_pin(pin)
    with pytest.raises(SystemBackupError):
        store.reconcile_tombstone(descriptor.set_id, residual_bytes=-1)

    # Root path mismatch vs re-validated backup root is refused.
    config = _config(tmp_path / "other")
    changed_root = tmp_path / "other" / "moved"
    store2 = control.ControlStore(config)
    store2._root = changed_root
    monkeypatch.setattr(
        "src.services.system_backup_storage.backup_root",
        lambda _config: changed_root,
    )
    with pytest.raises(SystemBackupError):
        store2.initialize()
    store2.close()
    store.close()


@pytest.mark.unit
def test_should_wrap_close_sqlite_errors_and_pragma_failures(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store = control.ControlStore(_config(tmp_path))
    store.initialize()
    real_close = os.close

    def broken_close(fd: int) -> None:
        if store._guard_fd is not None and fd == store._guard_fd:
            raise OSError("synthetic close")
        real_close(fd)

    monkeypatch.setattr(control.os, "close", broken_close)
    store.close()
    monkeypatch.undo()

    # SQLite failure during a connection is wrapped as a safe store-invalid error.
    store2 = control.ControlStore(_config(tmp_path / "sql"))
    store2.initialize()
    real_connect = sqlite3.connect

    class BrokenConnection:
        row_factory = None

        def execute(self, *args, **kwargs):
            raise sqlite3.OperationalError("synthetic")

        def close(self):
            return None

    monkeypatch.setattr(control.sqlite3, "connect", lambda *a, **kw: BrokenConnection())
    with pytest.raises(SystemBackupError):
        store2.get_policy()
    monkeypatch.setattr(control.sqlite3, "connect", real_connect)
    store2.close()
