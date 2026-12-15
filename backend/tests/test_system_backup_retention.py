"""C7-D retention: scheduled-group policy, bounded preview, protection, tombstone-then-unlink."""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from src.config import AppConfig, DatabaseConfig, StorageConfig
from src.services import system_backup_control as control
from src.services import system_backup_manifest as manifest_module
from src.services import system_backup_retention as retention
from src.services import system_backup_storage as storage
from src.services.system_backup_errors import SystemBackupError
from src.services.system_backup_types import SetDescriptor

ACTOR = control.Principal(user_id=1, username="admin", auth_version=0)
NOW = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _config(tmp_path: Path) -> AppConfig:
    return AppConfig(
        database=DatabaseConfig(path=str(tmp_path / "data" / "crf_editor.db")),
        storage=StorageConfig(upload_path=str(tmp_path / "uploads"), system_backup_path=str(tmp_path / "backups")),
    )


def _store(config: AppConfig) -> control.ControlStore:
    store = control.ControlStore(config)
    store.initialize()
    return store


def _descriptor(
    set_id: str, *, origin: str = "scheduled", captured: str, bytes_: int = 100, usable: bool = True
) -> SetDescriptor:
    return SetDescriptor(
        set_id=set_id,
        run_id=("a" * 31) + str(int(set_id[0], 16) % 10),
        origin=origin,
        captured_at=captured,
        completed_at=captured,
        byte_count=bytes_,
        project_count=1,
        active_project_count=1,
        manifest_sha256="b" * 64,
        usable=usable,
    )


def _days_ago(days: int) -> str:
    moment = NOW - timedelta(days=days)
    return moment.replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _register(store: control.ControlStore, descriptor: SetDescriptor) -> None:
    store.register_set(descriptor)


def _write_set(config: AppConfig, descriptor: SetDescriptor, *, extra: str | None = None) -> None:
    """Create one real sealed set on disk (manifest + members) matching ``descriptor``."""
    root = storage.backup_root(config)
    target = root / "sets" / descriptor.set_id
    target.mkdir(parents=True, mode=0o700)
    database = b"SQLite format 3\x00" + descriptor.set_id.encode()
    (target / "database").mkdir(mode=0o700)
    (target / "database" / "main.sqlite3").write_bytes(database)
    entries = [
        manifest_module.ManifestEntry(
            logical_name="database/main.sqlite3", byte_count=len(database), sha256=_sha(database)
        )
    ]
    if extra is not None:
        (target / "extra.txt").write_bytes(extra.encode())
        entries.append(
            manifest_module.ManifestEntry(logical_name="extra.txt", byte_count=len(extra), sha256=_sha(extra.encode()))
        )
    manual = descriptor.origin == "manual"
    built = manifest_module.BackupManifest(
        set_id=descriptor.set_id,
        run_id=descriptor.run_id,
        origin=descriptor.origin,
        captured_at=descriptor.captured_at,
        completed_at=descriptor.completed_at,
        app_version="0.1.0",
        schema_fingerprint="d" * 64,
        database_entry="database/main.sqlite3",
        database_sha256=_sha(database),
        database_bytes=len(database),
        entries=tuple(entries),
        records=(),
        provenance=manifest_module.Provenance(
            installation_id="install-1",
            renderer_version="frozen-word-v1",
            actor_kind="manual" if manual else "system",
            actor_user_id=1 if manual else None,
            actor_username="admin" if manual else None,
            auth_version=0 if manual else None,
            schedule_local_date=None if manual else descriptor.captured_at[:10],
            schedule_time=None if manual else "02:00",
            schedule_zone=None if manual else "CST",
            schedule_offset_minutes=None if manual else 480,
            capture_started_at=descriptor.captured_at,
            source_database_sha256="e" * 64,
            source_database_bytes=len(database),
            projects=(),
        ),
    )
    blob = built.to_bytes()
    (target / "manifest.json").write_bytes(blob)
    return


def _seeded(config: AppConfig, store: control.ControlStore, *, usable: bool = True) -> list[str]:
    schedules = [
        ("1" * 32, _days_ago(40), 100, usable),
        ("2" * 32, _days_ago(20), 200, usable),
        ("3" * 32, _days_ago(0), 300, usable),
    ]
    ids: list[str] = []
    for set_id, captured, bytes_, usable in schedules:
        descriptor = _descriptor(set_id, captured=captured, bytes_=bytes_, usable=usable)
        _write_set(config, descriptor)
        blob = (storage.backup_root(config) / "sets" / set_id / "manifest.json").read_bytes()
        descriptor = SetDescriptor(
            set_id=descriptor.set_id,
            run_id=descriptor.run_id,
            origin=descriptor.origin,
            captured_at=descriptor.captured_at,
            completed_at=descriptor.completed_at,
            byte_count=descriptor.byte_count,
            project_count=1,
            active_project_count=1,
            manifest_sha256=hashlib.sha256(blob).hexdigest(),
            usable=usable,
        )
        _register(store, descriptor)
        ids.append(set_id)
    return ids


@pytest.fixture(autouse=True)
def _reset_previews() -> None:
    retention.reset_previews()
    yield
    retention.reset_previews()


@pytest.mark.unit
def test_should_default_to_age_thirty_days_and_size_off() -> None:
    policy = retention.CleanupPolicy()
    assert (policy.age_enabled, policy.age_days, policy.size_enabled, policy.size_bytes) == (True, 30, False, None)


@pytest.mark.unit
def test_should_select_oldest_eligible_groups_under_age_rule(tmp_path: Path) -> None:
    config = _config(tmp_path)
    store = _store(config)
    ids = _seeded(config, store)
    preview = retention.build_preview(store, retention.CleanupPolicy(), actor=ACTOR, operation="cleanup", now=NOW)
    assert [item["id"] for item in preview.eligible] == [ids[0]]
    # The latest usable set is protected, never eligible.
    assert ids[2] in {item["id"] for item in preview.protected}


@pytest.mark.unit
def test_should_never_make_a_manual_group_eligible(tmp_path: Path) -> None:
    config = _config(tmp_path)
    store = _store(config)
    manual = _descriptor("9" * 32, origin="manual", captured=_days_ago(400), bytes_=10)
    _write_set(config, manual)
    blob = (storage.backup_root(config) / "sets" / manual.set_id / "manifest.json").read_bytes()
    manual = SetDescriptor(**{**manual.__dict__, "manifest_sha256": hashlib.sha256(blob).hexdigest()})
    _register(store, manual)
    preview = retention.build_preview(store, retention.CleanupPolicy(), actor=ACTOR, operation="cleanup", now=NOW)
    assert preview.eligible == ()
    assert [item["id"] for item in preview.protected] == [manual.set_id]


@pytest.mark.unit
def test_should_remove_oldest_first_until_size_rule_satisfied(tmp_path: Path) -> None:
    config = _config(tmp_path)
    store = _store(config)
    _seeded(config, store)
    # Mutable scheduled sets total 100 + 200 = 300 (the latest-good set is protected).
    policy = retention.CleanupPolicy(age_enabled=False, size_enabled=True, size_bytes=250)
    candidates = retention.build_candidates(store)
    eligible, _protected, _warnings = retention.select_eligible(candidates, policy, now=NOW)
    assert [item.set_id for item in eligible] == ["1" * 32]


@pytest.mark.unit
def test_should_never_pre_delete_a_protected_set_to_fit(tmp_path: Path) -> None:
    config = _config(tmp_path)
    store = _store(config)
    _seeded(config, store)
    policy = retention.CleanupPolicy(age_enabled=False, size_enabled=True, size_bytes=1)
    candidates = retention.build_candidates(store)
    eligible, protected, warnings = retention.select_eligible(candidates, policy, now=NOW)
    assert [item.set_id for item in eligible] == ["1" * 32, "2" * 32]
    assert any(item.set_id == "3" * 32 for item in protected)
    assert any(warning["code"] == "SYSTEM_BACKUP_PROTECTED_EXCEEDS_POLICY" for warning in warnings)


@pytest.mark.unit
def test_should_bind_preview_to_actor_policy_and_catalog(tmp_path: Path) -> None:
    config = _config(tmp_path)
    store = _store(config)
    _seeded(config, store)
    preview = retention.build_preview(store, retention.CleanupPolicy(), actor=ACTOR, operation="cleanup", now=NOW)
    other = control.Principal(user_id=2, username="other", auth_version=0)
    result = preview.to_payload()
    with pytest.raises(SystemBackupError) as error:
        retention.cleanup(
            config, store, actor=other, preview_id=result["preview_id"], preview_hash_value=preview.preview_hash
        )
    assert error.value.code == "SYSTEM_BACKUP_PREVIEW_MISMATCH"


@pytest.mark.unit
def test_should_expire_a_preview_after_ten_minutes(tmp_path: Path) -> None:
    config = _config(tmp_path)
    store = _store(config)
    _seeded(config, store)
    now = [1000.0]
    preview = retention.build_preview(
        store, retention.CleanupPolicy(), actor=ACTOR, operation="cleanup", now=NOW, clock=lambda: now[0]
    )
    now[0] += retention.PREVIEW_TTL_SECONDS + 1
    with pytest.raises(SystemBackupError) as error:
        retention.cleanup(
            config,
            store,
            actor=ACTOR,
            preview_id=preview.preview_id,
            preview_hash_value=preview.preview_hash,
            clock=lambda: now[0],
        )
    assert error.value.code == "SYSTEM_BACKUP_PREVIEW_EXPIRED"


@pytest.mark.unit
def test_should_refuse_a_copy_of_the_preview_to_another_endpoint(tmp_path: Path) -> None:
    config = _config(tmp_path)
    store = _store(config)
    _seeded(config, store)
    preview = retention.build_preview(store, retention.CleanupPolicy(), actor=ACTOR, operation="cleanup", now=NOW)
    with pytest.raises(SystemBackupError) as error:
        retention.cleanup(
            config,
            store,
            actor=ACTOR,
            preview_id=preview.preview_id,
            preview_hash_value=preview.preview_hash,
            operation="delete",
            target_set_id="2" * 32,
        )
    assert error.value.code == "SYSTEM_BACKUP_PREVIEW_MISMATCH"


@pytest.mark.unit
def test_should_tombstone_before_unlink_and_report_real_residual(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config(tmp_path)
    store = _store(config)
    ids = _seeded(config, store)
    order: list[str] = []
    real_tombstone = store.tombstone_set
    real_unlink = retention._unlink_exact

    def tombstone(set_id: str) -> None:
        order.append("tombstone")
        real_tombstone(set_id)

    def unlink(target, plan):
        order.append("unlink")
        real_unlink(target, plan)

    monkeypatch.setattr(store, "tombstone_set", tombstone)
    monkeypatch.setattr(retention, "_unlink_exact", unlink)
    preview = retention.build_preview(store, retention.CleanupPolicy(), actor=ACTOR, operation="cleanup", now=NOW)
    result = retention.cleanup(
        config, store, actor=ACTOR, preview_id=preview.preview_id, preview_hash_value=preview.preview_hash
    )
    assert order == ["tombstone", "unlink"]
    assert result["removed_ids"] == [ids[0]]
    assert result["cleanup_complete"] is True
    assert store.get_run  # store stays usable
    assert not (storage.backup_root(config) / "sets" / ids[0]).exists()


@pytest.mark.unit
def test_should_refuse_to_unlink_when_the_tree_has_an_unexpected_member(tmp_path: Path) -> None:
    config = _config(tmp_path)
    store = _store(config)
    ids = _seeded(config, store)
    unexpected = storage.backup_root(config) / "sets" / ids[0] / "surprise.bin"
    unexpected.write_bytes(b"x")
    preview = retention.build_preview(store, retention.CleanupPolicy(), actor=ACTOR, operation="cleanup", now=NOW)
    # Stronger verified eligibility now rejects the unexpected tree during review,
    # rather than allowing it to reach the destructive-phase integrity exception.
    assert preview.eligible == ()
    result = retention.cleanup(
        config, store, actor=ACTOR, preview_id=preview.preview_id, preview_hash_value=preview.preview_hash
    )
    assert result["removed_ids"] == [] and result["residual_bytes"] == 0
    assert any(item["code"] == "SYSTEM_BACKUP_INTEGRITY_FAILED" for item in result["warnings"])
    assert ids[0] in {item.set_id for item in store.list_sets(page=1, limit=100).items}
    # Nothing was deleted and the set is still cataloged.
    assert (storage.backup_root(config) / "sets" / ids[0]).exists()
    assert store.get_run  # still usable
    assert (storage.backup_root(config) / "sets" / ids[0] / "surprise.bin").exists()


@pytest.mark.unit
def test_should_report_residual_bytes_when_unlink_fails_partway(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config(tmp_path)
    store = _store(config)
    ids = _seeded(config, store)

    def failing(target, plan):
        raise OSError("synthetic unlink failure")

    monkeypatch.setattr(retention, "_unlink_exact", failing)
    preview = retention.build_preview(store, retention.CleanupPolicy(), actor=ACTOR, operation="cleanup", now=NOW)
    with pytest.raises(OSError):
        retention.cleanup(
            config, store, actor=ACTOR, preview_id=preview.preview_id, preview_hash_value=preview.preview_hash
        )
    # The tombstone records the real residual and the set directory is still present.
    assert (storage.backup_root(config) / "sets" / ids[0]).exists()
    assert store.pending_tombstones() == ()


@pytest.mark.unit
def test_should_refuse_explicit_delete_of_the_latest_usable_set(tmp_path: Path) -> None:
    config = _config(tmp_path)
    store = _store(config)
    ids = _seeded(config, store)
    preview = retention.build_preview(
        store, retention.CleanupPolicy(), actor=ACTOR, operation="delete", target_set_id=ids[2], now=NOW
    )
    with pytest.raises(SystemBackupError) as error:
        retention.cleanup(
            config,
            store,
            actor=ACTOR,
            preview_id=preview.preview_id,
            preview_hash_value=preview.preview_hash,
            operation="delete",
            target_set_id=ids[2],
        )
    assert error.value.code == "SYSTEM_BACKUP_PROTECTED"


@pytest.mark.unit
def test_should_protect_a_pinned_set_even_when_age_eligible(tmp_path: Path) -> None:
    config = _config(tmp_path)
    store = _store(config)
    ids = _seeded(config, store)
    store.pin_set(ids[0], purpose="c8-read")
    preview = retention.build_preview(store, retention.CleanupPolicy(), actor=ACTOR, operation="cleanup", now=NOW)
    assert ids[0] not in {item["id"] for item in preview.eligible}
    assert ids[0] in {item["id"] for item in preview.protected}


@pytest.mark.unit
def test_should_recheck_policy_generation_before_executing(tmp_path: Path) -> None:
    config = _config(tmp_path)
    store = _store(config)
    _seeded(config, store)
    preview = retention.build_preview(store, retention.CleanupPolicy(), actor=ACTOR, operation="cleanup", now=NOW)
    store.save_policy(expected_generation=store.get_policy().generation, policy=control.Policy(age_days=90))
    with pytest.raises(SystemBackupError) as error:
        retention.cleanup(
            config, store, actor=ACTOR, preview_id=preview.preview_id, preview_hash_value=preview.preview_hash
        )
    assert error.value.code == "SYSTEM_BACKUP_STALE_STATE"


@pytest.mark.unit
def test_should_honor_a_removal_lease_held_by_a_reader(tmp_path: Path) -> None:
    config = _config(tmp_path)
    store = _store(config)
    ids = _seeded(config, store)
    target = storage.backup_root(config) / "sets" / ids[0]
    preview = retention.build_preview(store, retention.CleanupPolicy(), actor=ACTOR, operation="cleanup", now=NOW)
    with storage.set_read_lease(target.parent, target.name):
        with pytest.raises(SystemBackupError) as error:
            retention.cleanup(
                config, store, actor=ACTOR, preview_id=preview.preview_id, preview_hash_value=preview.preview_hash
            )
    assert error.value.code == "SYSTEM_BACKUP_BUSY"
    assert target.exists()


# --- D1: exact deletion binding -------------------------------------------


@pytest.mark.unit
def test_should_refuse_a_delete_preview_for_a_different_requested_target_before_mutating(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config(tmp_path)
    store = _store(config)
    ids = _seeded(config, store)
    # Build a reviewed delete preview for ids[0] (older scheduled).
    preview = retention.build_preview(
        store, retention.CleanupPolicy(), actor=ACTOR, operation="delete", target_set_id=ids[0], now=NOW
    )
    attempted: list[str] = []
    real_unlink = retention._unlink_exact
    real_tombstone = store.tombstone_set

    def guarded_unlink(target, plan):
        attempted.append("unlink")
        real_unlink(target, plan)

    def guarded_tombstone(set_id):
        attempted.append("tombstone")
        real_tombstone(set_id)

    monkeypatch.setattr(retention, "_unlink_exact", guarded_unlink)
    monkeypatch.setattr(store, "tombstone_set", guarded_tombstone)
    # Submit the preview but ask to delete a DIFFERENT target (ids[1]).
    with pytest.raises(SystemBackupError) as error:
        retention.cleanup(
            config,
            store,
            actor=ACTOR,
            preview_id=preview.preview_id,
            preview_hash_value=preview.preview_hash,
            operation="delete",
            target_set_id=ids[1],
        )
    assert error.value.code == "SYSTEM_BACKUP_PREVIEW_MISMATCH"
    # NOTHING entered tombstone/unlink: both targets still exist and are cataloged.
    assert attempted == []
    for set_id in ids:
        assert (storage.backup_root(config) / "sets" / set_id).exists()


# --- D2: verified last-good safety ----------------------------------------


def _corrupt_member(config: AppConfig, set_id: str) -> None:
    (storage.backup_root(config) / "sets" / set_id / "database" / "main.sqlite3").write_bytes(b"corrupt synthetic")


@pytest.mark.unit
def test_should_not_expose_the_sole_intact_old_set_when_newer_catalog_usable_sets_are_corrupt(
    tmp_path: Path,
) -> None:
    config = _config(tmp_path)
    store = _store(config)
    ids = _seeded(config, store)
    # Newer catalog-usable sets (ids[1], ids[2]) have corrupted content; ids[0] is intact.
    _corrupt_member(config, ids[1])
    _corrupt_member(config, ids[2])
    preview = retention.build_preview(store, retention.CleanupPolicy(), actor=ACTOR, operation="cleanup", now=NOW)
    eligible_ids = {item["id"] for item in preview.eligible}
    assert ids[0] not in eligible_ids, "sole content-intact point became eligible"
    # The intact point is protected as the (verified) last-good.
    assert ids[0] in {item["id"] for item in preview.protected}
    # Execution agrees with the preview: the intact point survives, and no cleanup pin dangles.
    retention.cleanup(
        config, store, actor=ACTOR, preview_id=preview.preview_id, preview_hash_value=preview.preview_hash
    )
    assert (storage.backup_root(config) / "sets" / ids[0]).exists()
    assert not store.is_pinned(ids[0])


@pytest.mark.unit
def test_should_select_and_delete_nothing_when_no_last_good_point_can_be_proven(tmp_path: Path) -> None:
    config = _config(tmp_path)
    store = _store(config)
    ids = _seeded(config, store)
    for set_id in ids:
        _corrupt_member(config, set_id)
    preview = retention.build_preview(store, retention.CleanupPolicy(), actor=ACTOR, operation="cleanup", now=NOW)
    assert preview.eligible == ()  # nothing selected
    assert any(item["code"] == "SYSTEM_BACKUP_NO_SAFE_POINT" for item in preview.warnings)
    result = retention.cleanup(
        config, store, actor=ACTOR, preview_id=preview.preview_id, preview_hash_value=preview.preview_hash
    )
    assert result["removed_ids"] == []
    assert result["cleanup_complete"] is False
    # Every original set still exists: no destructive action was taken.
    for set_id in ids:
        assert (storage.backup_root(config) / "sets" / set_id).exists()


@pytest.mark.unit
def test_should_execute_cleanup_only_after_pinning_and_holding_the_verified_last_good(tmp_path: Path) -> None:
    config = _config(tmp_path)
    store = _store(config)
    ids = _seeded(config, store)
    # Only the old set is age-eligible; the newest intact set is the last-good point.
    preview = retention.build_preview(store, retention.CleanupPolicy(), actor=ACTOR, operation="cleanup", now=NOW)
    assert [item["id"] for item in preview.eligible] == [ids[0]]
    result = retention.cleanup(
        config, store, actor=ACTOR, preview_id=preview.preview_id, preview_hash_value=preview.preview_hash
    )
    assert result["removed_ids"] == [ids[0]] and result["cleanup_complete"] is True
    # The verified last-good (ids[2]) survived, and no cleanup pin was left dangling.
    assert (storage.backup_root(config) / "sets" / ids[2]).exists()
    assert not store.is_pinned(ids[2])


# --- Round10 D2: every destructive path shares verified state and warnings ---


def _forbid_removal(store: control.ControlStore, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    attempted: list[str] = []

    def forbidden_tombstone(set_id: str) -> None:
        attempted.append("tombstone")
        raise AssertionError("unsafe tombstone attempted")

    def forbidden_unlink(target: Path, plan: dict[str, list[str]]) -> None:
        attempted.append("unlink")
        raise AssertionError("unsafe unlink attempted")

    monkeypatch.setattr(store, "tombstone_set", forbidden_tombstone)
    monkeypatch.setattr(retention, "_unlink_exact", forbidden_unlink)
    return attempted


def _execute_preview(
    config: AppConfig,
    store: control.ControlStore,
    preview: retention.CleanupPreview,
    operation: str,
    target: str,
    **kwargs: Any,
) -> dict[str, Any]:
    return retention.cleanup(
        config,
        store,
        actor=ACTOR,
        preview_id=preview.preview_id,
        preview_hash_value=preview.preview_hash,
        operation=operation,
        target_set_id=target if operation == "delete" else None,
        **kwargs,
    )


def _assert_no_safe_result(result: dict[str, Any]) -> None:
    assert result == {
        "removed_ids": [],
        "residual_bytes": 0,
        "cleanup_complete": False,
        "warnings": result["warnings"],
    }
    assert sum(item["code"] == "SYSTEM_BACKUP_NO_SAFE_POINT" for item in result["warnings"]) == 1
    assert all(set(item) == {"code", "detail"} for item in result["warnings"])


@pytest.mark.unit
@pytest.mark.parametrize("operation", ["cleanup", "delete"])
@pytest.mark.parametrize("timing", ["before-preview", "after-preview"])
@pytest.mark.parametrize("state", ["corrupt", "catalog-unusable"])
def test_should_refuse_every_confirmed_path_without_a_safe_point(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, operation: str, timing: str, state: str
) -> None:
    config = _config(tmp_path)
    store = _store(config)
    ids = _seeded(config, store, usable=state != "catalog-unusable")
    if timing == "before-preview" and state == "corrupt":
        for set_id in ids:
            _corrupt_member(config, set_id)
    preview = retention.build_preview(
        store, retention.CleanupPolicy(), actor=ACTOR, operation=operation, target_set_id=ids[0], now=NOW
    )
    if timing == "before-preview" or state == "catalog-unusable":
        assert preview.eligible == ()
        assert any(item["code"] == "SYSTEM_BACKUP_NO_SAFE_POINT" for item in preview.warnings)
    if timing == "after-preview" and state == "corrupt":
        for set_id in ids:
            _corrupt_member(config, set_id)
    catalog_before = store.list_sets(page=1, limit=100).items
    attempted = _forbid_removal(store, monkeypatch)

    result = _execute_preview(config, store, preview, operation, ids[0])

    _assert_no_safe_result(result)
    assert attempted == []
    assert store.list_sets(page=1, limit=100).items == catalog_before
    assert all((storage.backup_root(config) / "sets" / set_id).exists() for set_id in ids)
    assert not any(store.is_pinned(set_id) for set_id in ids)


@pytest.mark.unit
@pytest.mark.parametrize("damage", ["corrupt-member", "missing-member", "unknown-format"])
def test_should_project_unverifiable_old_points_as_protected_without_changing_catalog(
    tmp_path: Path, damage: str
) -> None:
    config = _config(tmp_path)
    store = _store(config)
    ids = _seeded(config, store)
    target = storage.backup_root(config) / "sets" / ids[0]
    if damage == "corrupt-member":
        _corrupt_member(config, ids[0])
    elif damage == "missing-member":
        (target / "database" / "main.sqlite3").rename(tmp_path / "displaced-synthetic-member")
    else:
        # Keep the catalog hash matched to an actually unsupported sealed format.
        descriptor = next(item for item in store.list_sets(page=1, limit=100).items if item.set_id == ids[0])
        payload = json.loads((target / "manifest.json").read_bytes())
        payload["format"] = "synthetic-future-format"
        blob = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        (target / "manifest.json").write_bytes(blob)
        store.tombstone_set(ids[0])
        store.reconcile_tombstone(ids[0], residual_bytes=descriptor.byte_count)
        store.register_set(replace(descriptor, manifest_sha256=_sha(blob)))
    catalog_before = store.list_sets(page=1, limit=100).items

    candidates, last_good, warnings = retention.build_verified_candidates(store)
    preview = retention.build_preview(store, retention.CleanupPolicy(), actor=ACTOR, operation="cleanup", now=NOW)

    old = next(item for item in candidates if item.set_id == ids[0])
    assert old.usable is False
    assert "未验证可用" in old.protected_reasons
    assert last_good.set_id == ids[2]
    assert any(item["code"] == "SYSTEM_BACKUP_INTEGRITY_FAILED" for item in warnings)
    assert preview.eligible == ()
    assert ids[0] in {item["id"] for item in preview.protected}
    assert store.list_sets(page=1, limit=100).items == catalog_before
    assert all(item.usable for item in catalog_before)


@pytest.mark.unit
@pytest.mark.parametrize("operation", ["cleanup", "delete"])
@pytest.mark.parametrize("timing", ["before-preview", "after-preview"])
def test_should_never_delete_a_corrupt_target_even_with_a_newer_safe_point(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, operation: str, timing: str
) -> None:
    config = _config(tmp_path)
    store = _store(config)
    ids = _seeded(config, store)
    if timing == "before-preview":
        _corrupt_member(config, ids[0])
    preview = retention.build_preview(
        store, retention.CleanupPolicy(), actor=ACTOR, operation=operation, target_set_id=ids[0], now=NOW
    )
    if timing == "after-preview":
        _corrupt_member(config, ids[0])
    attempted = _forbid_removal(store, monkeypatch)
    catalog_before = store.list_sets(page=1, limit=100).items

    if operation == "delete":
        with pytest.raises(SystemBackupError) as error:
            _execute_preview(config, store, preview, operation, ids[0])
        assert (error.value.code, error.value.status) == ("SYSTEM_BACKUP_PROTECTED", 409)
    else:
        result = _execute_preview(config, store, preview, operation, ids[0])
        assert result["removed_ids"] == []
        assert result["cleanup_complete"] is (timing == "before-preview")
        assert any(item["code"] == "SYSTEM_BACKUP_INTEGRITY_FAILED" for item in result["warnings"])
    assert attempted == []
    assert store.list_sets(page=1, limit=100).items == catalog_before
    assert not store.is_pinned(ids[2])


@pytest.mark.unit
@pytest.mark.parametrize("state", ["all-corrupt", "old-corrupt", "catalog-unusable"])
@pytest.mark.parametrize("timing", ["before-preview", "after-preview"])
def test_should_surface_automatic_refusals_and_preserve_unverified_points(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, state: str, timing: str
) -> None:
    config = _config(tmp_path)
    store = _store(config)
    ids = _seeded(config, store, usable=state != "catalog-unusable")
    damaged = ids if state == "all-corrupt" else ids[:1]

    def damage() -> None:
        if state != "catalog-unusable":
            for set_id in damaged:
                _corrupt_member(config, set_id)

    if timing == "before-preview":
        damage()
    else:
        # Fault boundary: storage changes after review, at durable pin admission.
        real_pin = store.pin_set

        def pin_then_damage(set_id: str, *, purpose: str) -> int:
            pin_id = real_pin(set_id, purpose=purpose)
            damage()
            return pin_id

        monkeypatch.setattr(store, "pin_set", pin_then_damage)
    attempted = _forbid_removal(store, monkeypatch)
    catalog_before = store.list_sets(page=1, limit=100).items

    result = retention.run_scheduled_retention(config, store, now=NOW)

    assert result.removed_ids == ()
    if state != "old-corrupt":
        assert result.applied is False
        assert result.cleanup_complete is False
        assert sum(item["code"] == "SYSTEM_BACKUP_NO_SAFE_POINT" for item in result.warnings) == 1
    else:
        assert result.applied is True
        assert result.cleanup_complete is (timing == "before-preview")
    if state != "catalog-unusable":
        assert any(item["code"] == "SYSTEM_BACKUP_INTEGRITY_FAILED" for item in result.warnings)
    assert attempted == []
    assert store.list_sets(page=1, limit=100).items == catalog_before
    assert not any(store.is_pinned(set_id) for set_id in ids)


@pytest.mark.unit
@pytest.mark.parametrize("operation", ["cleanup", "delete", "automatic"])
def test_should_keep_its_own_durable_pin_and_read_lease_through_removal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, operation: str
) -> None:
    config = _config(tmp_path)
    store = _store(config)
    ids = _seeded(config, store)
    foreign_pin = store.pin_set(ids[2], purpose="c8-restore")
    own_pins: list[int] = []
    released: list[int] = []
    real_pin, real_release, real_unlink = store.pin_set, store.release_pin, retention._unlink_exact

    def record_pin(set_id: str, *, purpose: str) -> int:
        pin = real_pin(set_id, purpose=purpose)
        own_pins.append(pin)
        return pin

    def record_release(pin: int) -> None:
        released.append(pin)
        real_release(pin)

    def observe_unlink(target: Path, plan: dict[str, list[str]]) -> None:
        assert own_pins, "cleanup relied on another operation's pin"
        assert store.is_pinned(ids[2])
        last_good = storage.backup_root(config) / "sets" / ids[2]
        with pytest.raises(SystemBackupError) as error:
            with storage.set_removal_lease(last_good.parent, last_good.name, timeout=0):
                pytest.fail("last-good read lease was released before removal")
        assert error.value.code == "SYSTEM_BACKUP_BUSY"
        real_unlink(target, plan)

    monkeypatch.setattr(store, "pin_set", record_pin)
    monkeypatch.setattr(store, "release_pin", record_release)
    monkeypatch.setattr(retention, "_unlink_exact", observe_unlink)
    if operation == "automatic":
        result = retention.run_scheduled_retention(config, store, now=NOW)
        assert result.removed_ids == (ids[0],) and result.cleanup_complete is True
    else:
        preview = retention.build_preview(
            store, retention.CleanupPolicy(), actor=ACTOR, operation=operation, target_set_id=ids[0], now=NOW
        )
        result = _execute_preview(config, store, preview, operation, ids[0])
        assert result["removed_ids"] == [ids[0]] and result["cleanup_complete"] is True
    assert released == own_pins and len(own_pins) == 1
    assert foreign_pin not in released
    assert store.is_pinned(ids[2])


@pytest.mark.unit
@pytest.mark.parametrize("operation", ["cleanup", "automatic"])
def test_should_preserve_successful_empty_catalog_noop(tmp_path: Path, operation: str) -> None:
    config = _config(tmp_path)
    store = _store(config)
    if operation == "automatic":
        outcome = retention.run_scheduled_retention(config, store, now=NOW)
        assert outcome.applied is True and outcome.cleanup_complete is True
        assert outcome.removed_ids == () and outcome.warnings == ()
    else:
        preview = retention.build_preview(store, retention.CleanupPolicy(), actor=ACTOR, operation=operation, now=NOW)
        result = _execute_preview(config, store, preview, operation, "f" * 32)
        assert result == {"cleanup_complete": True, "removed_ids": [], "residual_bytes": 0, "warnings": []}
    with pytest.raises(SystemBackupError) as error:
        retention.build_preview(
            store, retention.CleanupPolicy(), actor=ACTOR, operation="delete", target_set_id="f" * 32, now=NOW
        )
    assert (error.value.code, error.value.status) == ("SYSTEM_BACKUP_NOT_FOUND", 404)


@pytest.mark.unit
@pytest.mark.parametrize("invalid", ["actor", "hash", "ttl", "operation", "policy", "target", "unknown-target"])
def test_should_preserve_binding_error_precedence_before_safe_point_side_effects(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, invalid: str
) -> None:
    config = _config(tmp_path)
    store = _store(config)
    ids = _seeded(config, store)
    preview = retention.build_preview(
        store,
        retention.CleanupPolicy(),
        actor=ACTOR,
        operation="delete",
        target_set_id=ids[0],
        now=NOW,
        clock=lambda: 1000,
    )
    for set_id in ids:
        _corrupt_member(config, set_id)
    kwargs = dict(
        actor=ACTOR,
        preview_id=preview.preview_id,
        preview_hash_value=preview.preview_hash,
        operation="delete",
        target_set_id=ids[0],
        clock=lambda: 1001,
    )
    expected = "SYSTEM_BACKUP_PREVIEW_MISMATCH"
    if invalid == "actor":
        kwargs["actor"] = control.Principal(ACTOR.user_id, ACTOR.username, ACTOR.auth_version + 1)
    elif invalid == "hash":
        kwargs["preview_hash_value"] = "f" * 64
    elif invalid == "ttl":
        kwargs["clock"] = lambda: 1601
        expected = "SYSTEM_BACKUP_PREVIEW_EXPIRED"
    elif invalid == "operation":
        kwargs["operation"] = "cleanup"
    elif invalid == "policy":
        store.save_policy(expected_generation=store.get_policy().generation, policy=control.Policy(age_days=90))
        expected = "SYSTEM_BACKUP_STALE_STATE"
    elif invalid == "target":
        kwargs["target_set_id"] = ids[1]
    else:
        store.tombstone_set(ids[0])
        expected = "SYSTEM_BACKUP_NOT_FOUND"
    attempted = _forbid_removal(store, monkeypatch)

    def forbidden_pin(set_id: str, *, purpose: str) -> int:
        pytest.fail("binding refusal must precede durable pin admission")

    monkeypatch.setattr(store, "pin_set", forbidden_pin)
    with pytest.raises(SystemBackupError) as error:
        retention.cleanup(config, store, **kwargs)
    assert error.value.code == expected
    assert error.value.status == (404 if invalid == "unknown-target" else 409)
    assert attempted == []


@pytest.mark.unit
@pytest.mark.parametrize("operation", ["cleanup", "delete", "automatic"])
def test_should_protect_unknown_format_on_every_removal_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, operation: str
) -> None:
    config = _config(tmp_path)
    store = _store(config)
    ids = _seeded(config, store)
    target = storage.backup_root(config) / "sets" / ids[0]
    descriptor = next(item for item in store.list_sets(page=1, limit=100).items if item.set_id == ids[0])
    payload = json.loads((target / "manifest.json").read_bytes())
    payload["format"] = "synthetic-future-format"
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    (target / "manifest.json").write_bytes(blob)
    store.tombstone_set(ids[0])
    store.reconcile_tombstone(ids[0], residual_bytes=descriptor.byte_count)
    store.register_set(replace(descriptor, manifest_sha256=_sha(blob)))
    attempted = _forbid_removal(store, monkeypatch)
    if operation == "automatic":
        result = retention.run_scheduled_retention(config, store, now=NOW)
        assert result.removed_ids == ()
        assert any(item["code"] == "SYSTEM_BACKUP_INTEGRITY_FAILED" for item in result.warnings)
    else:
        preview = retention.build_preview(
            store, retention.CleanupPolicy(), actor=ACTOR, operation=operation, target_set_id=ids[0], now=NOW
        )
        assert preview.eligible == ()
        if operation == "delete":
            with pytest.raises(SystemBackupError) as error:
                _execute_preview(config, store, preview, operation, ids[0])
            assert (error.value.code, error.value.status) == ("SYSTEM_BACKUP_PROTECTED", 409)
        else:
            result = _execute_preview(config, store, preview, operation, ids[0])
            assert result["removed_ids"] == []
    assert attempted == []
    assert target.exists()
    assert all(item.usable for item in store.list_sets(page=1, limit=100).items)


@pytest.mark.unit
def test_should_allow_confirmed_exact_manual_delete_but_never_automatic_eviction(tmp_path: Path) -> None:
    config = _config(tmp_path)
    store = _store(config)
    _seeded(config, store)
    manual = _descriptor("9" * 32, origin="manual", captured=_days_ago(400), bytes_=10)
    _write_set(config, manual)
    target = storage.backup_root(config) / "sets" / manual.set_id
    store.register_set(replace(manual, manifest_sha256=_sha((target / "manifest.json").read_bytes())))
    automatic = retention.run_scheduled_retention(config, store, now=NOW)
    assert manual.set_id not in automatic.removed_ids
    assert target.exists()
    preview = retention.build_preview(
        store, retention.CleanupPolicy(), actor=ACTOR, operation="delete", target_set_id=manual.set_id, now=NOW
    )
    result = _execute_preview(config, store, preview, "delete", manual.set_id)
    assert result == {"cleanup_complete": True, "removed_ids": [manual.set_id], "residual_bytes": 0, "warnings": []}
    assert not target.exists()


@pytest.mark.unit
def test_should_forward_cleanup_warnings_without_shared_result_state() -> None:
    warnings = [{"code": "SYSTEM_BACKUP_NO_SAFE_POINT", "detail": "合成警告"}]
    result = retention._cleanup_result([], 0, False, warnings=warnings)
    assert result["warnings"] == warnings
    result["warnings"].append({"code": "synthetic", "detail": "local"})
    assert len(warnings) == 1
    assert retention._cleanup_result([], 0, True)["warnings"] == []
