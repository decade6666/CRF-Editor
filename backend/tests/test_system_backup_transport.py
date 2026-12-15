"""C7-D full-set transport: bounded spool, exact headers, pinned source, cleanup, faults."""

from __future__ import annotations

import hashlib
import io
import json
import os
import sqlite3
import zipfile
from pathlib import Path

import pytest

from src.config import AppConfig, DatabaseConfig, StorageConfig
from src.services import system_backup_admin as admin
from src.services import system_backup_control as control
from src.services import system_backup_manifest as manifest_module
from src.services import system_backup_storage as storage
from src.services.system_backup_errors import SystemBackupError
from src.services.system_backup_types import MAX_SET_BYTES, SetDescriptor


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _seed_safety(db: Path, *, protection_limit, protection_stored: int = 0) -> None:
    """Create a live DB with a valid C6 safety ledger (explicit unconfigured => 0 reserve)."""
    db.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db) as connection:
        connection.execute(
            "CREATE TABLE IF NOT EXISTS design_quick_safety_state (id INTEGER PRIMARY KEY,"
            " accounting_version, scheduled_limit_bytes, protection_limit_bytes,"
            " scheduled_stored_bytes, protection_stored_bytes,"
            " scheduled_snapshot_count, protection_snapshot_count)"
        )
        connection.execute(
            "INSERT OR REPLACE INTO design_quick_safety_state VALUES(1,1,?,?,0,?,0,0)",
            (protection_limit, protection_limit, protection_stored),
        )
        connection.commit()


def _config(tmp_path: Path) -> AppConfig:
    # Side-effect free: no live DB is created here so an external reproduction can seed its
    # own safety ledger. Tests that reach the reserve check call ``_seed_safety`` explicitly.
    return AppConfig(
        database=DatabaseConfig(path=str(tmp_path / "data" / "crf-editor.db")),
        storage=StorageConfig(upload_path=str(tmp_path / "uploads"), system_backup_path=str(tmp_path / "backups")),
    )


def _config_with_ledger(tmp_path: Path, *, protection_limit=None, protection_stored: int = 0) -> AppConfig:
    config = _config(tmp_path)
    # Valid but explicitly unconfigured C6 ledger by default (protection_limit NULL => 0 reserve).
    _seed_safety(Path(config.db_path), protection_limit=protection_limit, protection_stored=protection_stored)
    return config


def _store(config: AppConfig) -> control.ControlStore:
    store = control.ControlStore(config)
    store.initialize()
    return store


def _snapshot(project_id: int) -> dict:
    return {
        "schema_version": 1,
        "project": {
            "id": project_id,
            "name": "传输项目",
            "version": "1",
            "db_type": "其他",
            "order_index": 1,
            "trial_name": None,
            "crf_version": "v1",
            "crf_version_date": None,
            "protocol_number": None,
            "screening_number_format": None,
            "sponsor": None,
            "data_management_unit": None,
        },
        "tables": {
            name: []
            for name in (
                "unit",
                "codelist",
                "codelist_option",
                "field_definition",
                "form",
                "form_field",
                "field",
                "visit",
                "visit_form",
            )
        },
        "asset_references": {"company_logo": None},
    }


def _build(config: AppConfig, *, project_id: int = 11) -> SetDescriptor:
    set_id = "a" * 32
    target = storage.backup_root(config) / "sets" / set_id
    target.mkdir(parents=True, mode=0o700)
    database = b"SQLite format 3\x00 payload"
    (target / "database").mkdir(mode=0o700)
    (target / "database" / "main.sqlite3").write_bytes(database)
    entries = [
        manifest_module.ManifestEntry(
            logical_name="database/main.sqlite3", byte_count=len(database), sha256=_sha(database)
        )
    ]
    (target / "records").mkdir(mode=0o700)
    record_id = "1" * 32
    storage_key = "2" * 32
    doc = b"PK\x03\x04" + b"x" * 32
    payload = {
        "record_id": record_id,
        "project_id": project_id,
        "storage_key": storage_key,
        "label": "传输记录",
        "created_at": "2026-12-13T02:00:00Z",
        "kind": "formal_pair",
        "origin": "scheduled",
        "column_widths": {},
        "asset_hash": None,
        "artifacts": [
            {"kind": "ecrf", "byte_count": len(doc), "sha256": _sha(doc)},
            {"kind": "acrf", "byte_count": len(doc), "sha256": _sha(doc)},
        ],
        "snapshot": _snapshot(project_id),
    }
    blob = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    sidecar = f"records/{record_id}.json"
    (target / sidecar).write_bytes(blob)
    entries.append(manifest_module.ManifestEntry(logical_name=sidecar, byte_count=len(blob), sha256=_sha(blob)))
    (target / "history" / "objects" / storage_key).mkdir(parents=True, mode=0o700)
    for kind in ("ecrf", "acrf"):
        name = f"history/objects/{storage_key}/{kind}.docx"
        (target / name).write_bytes(doc)
        entries.append(manifest_module.ManifestEntry(logical_name=name, byte_count=len(doc), sha256=_sha(doc)))
    index = json.dumps(
        {"version": 1, "projects": [{"project_id": project_id, "name": "传输项目"}]},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode()
    (target / "records" / "projects.json").write_bytes(index)
    entries.append(
        manifest_module.ManifestEntry(logical_name="records/projects.json", byte_count=len(index), sha256=_sha(index))
    )
    built = manifest_module.BackupManifest(
        set_id=set_id,
        run_id="3" * 32,
        origin="scheduled",
        captured_at="2026-12-13T02:00:00Z",
        completed_at="2026-12-13T02:00:00Z",
        app_version="0.1.0",
        schema_fingerprint="d" * 64,
        database_entry="database/main.sqlite3",
        database_sha256=_sha(database),
        database_bytes=len(database),
        entries=tuple(entries),
        records=(
            manifest_module.RecordDescriptor(
                record_id=record_id,
                project_id=project_id,
                sidecar_name=sidecar,
                sidecar_sha256=_sha(blob),
                sidecar_bytes=len(blob),
            ),
        ),
        provenance=manifest_module.Provenance(
            installation_id="install-1",
            renderer_version="frozen-word-v1",
            actor_kind="system",
            actor_user_id=None,
            actor_username=None,
            auth_version=None,
            schedule_local_date="2026-12-13",
            schedule_time="02:00",
            schedule_zone="CST",
            schedule_offset_minutes=480,
            capture_started_at="2026-12-13T02:00:00Z",
            source_database_sha256="e" * 64,
            source_database_bytes=len(database),
            projects=(
                manifest_module.ProjectProvenance(
                    project_id=project_id, deleted=False, incarnation="6" * 32, records_count=1
                ),
            ),
        ),
    )
    manifest_blob = built.to_bytes()
    (target / "manifest.json").write_bytes(manifest_blob)
    total = sum(entry.byte_count for entry in entries) + len(manifest_blob)
    descriptor = SetDescriptor(
        set_id=set_id,
        run_id="3" * 32,
        origin="scheduled",
        captured_at="2026-12-13T02:00:00Z",
        completed_at="2026-12-13T02:00:00Z",
        byte_count=total,
        project_count=1,
        active_project_count=1,
        manifest_sha256=_sha(manifest_blob),
        usable=True,
    )
    _store(config).register_set(descriptor)
    return descriptor


@pytest.mark.unit
def test_should_spool_and_stream_a_valid_zip_with_exact_members(tmp_path: Path) -> None:
    config = _config_with_ledger(tmp_path)
    descriptor = _build(config)
    package, _descriptor = admin.open_verified(config, _store(config), descriptor.set_id)
    try:
        target = admin.spool_transport(config, package, "4" * 32)
        size = target.stat().st_size
        assert 0 < size <= MAX_SET_BYTES + admin.TRANSPORT_OVERHEAD_BYTES
        data = b"".join(admin.stream_spool(target, package))
        assert len(data) == size
        archive = zipfile.ZipFile(io.BytesIO(data))
        names = set(archive.namelist())
        assert "manifest.json" in names and "database/main.sqlite3" in names
    finally:
        package.close()
    # The owned temp dir was removed by stream_spool; no second retained set was produced.
    downloads = storage.backup_root(config) / "downloads"
    assert not any(downloads.iterdir())
    sets = storage.backup_root(config) / "sets"
    assert [item.name for item in sets.iterdir()] == [descriptor.set_id]


@pytest.mark.unit
def test_should_stream_members_in_bounded_chunks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = _config_with_ledger(tmp_path)
    descriptor = _build(config)
    package, _ = admin.open_verified(config, _store(config), descriptor.set_id)
    sizes: list[int] = []
    real_read = os.read

    def observed(fd, n):
        chunk = real_read(fd, n)
        sizes.append(len(chunk))
        return chunk

    monkeypatch.setattr(admin.os, "read", observed)
    try:
        target = admin.spool_transport(config, package, "5" * 32)
        list(admin.stream_spool(target, package))
    finally:
        package.close()
    assert sizes and max(sizes) <= admin._CHUNK


@pytest.mark.unit
def test_should_release_the_pin_and_remove_the_temp_when_streaming_fails(tmp_path: Path) -> None:
    config = _config_with_ledger(tmp_path)
    descriptor = _build(config)
    storage_root = storage.backup_root(config)
    package, _ = admin.open_verified(config, _store(config), descriptor.set_id)
    target = admin.spool_transport(config, package, "6" * 32)
    stream = admin.stream_spool(target, package)
    next(stream)  # consume one chunk
    stream.close()  # client disconnect mid-stream
    # The lease is released (so a removal can proceed) and the temp is gone.
    with storage.set_removal_lease(storage_root / "sets", descriptor.set_id, timeout=0):
        pass
    assert not (storage_root / "downloads" / ("6" * 32)).exists()


@pytest.mark.unit
def test_should_refuse_transport_when_space_insufficient(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = _config_with_ledger(tmp_path)
    descriptor = _build(config)
    package, _ = admin.open_verified(config, _store(config), descriptor.set_id)

    class _Stats:
        f_bavail = 1
        f_frsize = 1

    monkeypatch.setattr(admin.os, "statvfs", lambda _path: _Stats())
    try:
        with pytest.raises(SystemBackupError) as error:
            admin.spool_transport(config, package, "7" * 32)
        assert error.value.code == "SYSTEM_BACKUP_STORAGE_FULL"
    finally:
        package.close()
    # No partial spool directory was left behind.
    assert not (storage.backup_root(config) / "downloads" / ("7" * 32)).exists()


@pytest.mark.unit
def test_should_refuse_message_over_cap_without_a_second_retained_set(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config_with_ledger(tmp_path)
    descriptor = _build(config)
    package, _ = admin.open_verified(config, _store(config), descriptor.set_id)
    # Shrink both the payload envelope and header overhead so the tiny payload exceeds the bound.
    monkeypatch.setattr(admin, "MAX_SET_BYTES", 1)
    monkeypatch.setattr(admin, "TRANSPORT_OVERHEAD_BYTES", 1)
    try:
        with pytest.raises(SystemBackupError) as error:
            admin.spool_transport(config, package, "8" * 32)
        assert error.value.code == "SYSTEM_BACKUP_STORAGE_FULL"
    finally:
        package.close()
    assert len(list((storage.backup_root(config) / "sets").iterdir())) == 1


@pytest.mark.unit
def test_should_cleanup_owned_temp_on_failure(tmp_path: Path) -> None:
    config = _config_with_ledger(tmp_path)
    directory = storage.backup_root(config) / "downloads" / ("9" * 32)
    directory.mkdir(parents=True, mode=0o700)
    target = directory / "set.zip"
    target.write_bytes(b"partial")
    admin.cleanup_transport(target)
    assert not target.exists() and not directory.exists()


# --- D3: transport reserve / device identity ------------------------------


def _payload(config: AppConfig) -> int:
    descriptor = SetDescriptor(
        set_id="a" * 32,
        run_id="3" * 32,
        origin="scheduled",
        captured_at="2026-12-13T02:00:00Z",
        completed_at="2026-12-13T02:00:00Z",
        byte_count=0,
        project_count=1,
        active_project_count=1,
        manifest_sha256="0" * 64,
        usable=True,
    )
    package, _ = admin.open_verified(config, _store(config), descriptor.set_id)
    try:
        return sum(entry.byte_count for entry in package.manifest.entries) + (
            (Path(package.directory) / "manifest.json").stat().st_size
        )
    finally:
        package.close()


def _fake_statvfs(free: int):
    return lambda _path: type("S", (), {"f_bavail": free, "f_frsize": 1})()


@pytest.mark.unit
def test_should_require_the_same_volume_c6_headroom_on_top_of_floor_and_payload(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config_with_ledger(tmp_path)
    # Same-device live ledger with 2000 bytes of unused protection headroom (configured).
    _seed_safety(Path(config.db_path), protection_limit=2000, protection_stored=0)
    descriptor = _build(config)
    package, _ = admin.open_verified(config, _store(config), descriptor.set_id)
    payload = _payload(config)
    # Free exactly floor+payload+100: admitted only if the 2*2000 reserve were ignored.
    monkeypatch.setattr(admin.os, "statvfs", _fake_statvfs((1 << 30) + payload + 100))
    target = None
    try:
        with pytest.raises(SystemBackupError) as error:
            target = admin.spool_transport(config, package, "a" * 32)
        assert error.value.code == "SYSTEM_BACKUP_STORAGE_FULL"
    finally:
        if target is not None:
            admin.cleanup_transport(target)
        package.close()
    assert not (storage.backup_root(config) / "downloads" / ("a" * 32)).exists()


@pytest.mark.unit
def test_should_admit_transport_when_the_full_same_volume_reserve_is_met(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config_with_ledger(tmp_path)
    _seed_safety(Path(config.db_path), protection_limit=2000, protection_stored=0)
    descriptor = _build(config)
    package, _ = admin.open_verified(config, _store(config), descriptor.set_id)
    payload = _payload(config)
    required = (1 << 30) + 2 * 2000 + payload
    monkeypatch.setattr(admin.os, "statvfs", _fake_statvfs(required))
    try:
        target = admin.spool_transport(config, package, "b" * 32)
        assert target.exists()
        list(admin.stream_spool(target, package))
    finally:
        package.close()
    assert not (storage.backup_root(config) / "downloads" / ("b" * 32)).exists()


@pytest.mark.unit
def test_should_admit_a_device_proved_different_volume_with_only_floor_plus_payload(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config_with_ledger(tmp_path)
    _seed_safety(Path(config.db_path), protection_limit=100000, protection_stored=0)
    descriptor = _build(config)
    package, _ = admin.open_verified(config, _store(config), descriptor.set_id)
    payload = _payload(config)
    real_device = admin._device_id

    def different(path):
        if str(path).endswith("downloads") or str(path).endswith(("a" * 32, "c" * 32)):
            return real_device(Path(config.db_path).parent) + 1
        return real_device(path)

    monkeypatch.setattr(admin, "_device_id", different)
    # Different volume: floor+payload suffices even though the same-device reserve is large.
    monkeypatch.setattr(admin.os, "statvfs", _fake_statvfs((1 << 30) + payload))
    try:
        target = admin.spool_transport(config, package, "c" * 32)
        assert target.exists()
        list(admin.stream_spool(target, package))
    finally:
        package.close()


@pytest.mark.unit
def test_should_fail_closed_when_the_device_identity_is_unknown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config_with_ledger(tmp_path)
    descriptor = _build(config)
    package, _ = admin.open_verified(config, _store(config), descriptor.set_id)

    def broken(_path):
        raise OSError("synthetic unknown device")

    monkeypatch.setattr(admin, "_device_id", broken)
    try:
        with pytest.raises(SystemBackupError) as error:
            admin.spool_transport(config, package, "d" * 32)
        assert error.value.code == "SYSTEM_BACKUP_STORAGE_FULL"
    finally:
        package.close()
    assert not (storage.backup_root(config) / "downloads" / ("d" * 32)).exists()


@pytest.mark.unit
def test_should_fail_closed_when_the_reserve_ledger_row_is_missing(tmp_path: Path) -> None:
    config = _config_with_ledger(tmp_path)
    # Remove the ledger row entirely: unknown/broken accounting must not become a zero reserve.
    with sqlite3.connect(config.db_path) as connection:
        connection.execute("DELETE FROM design_quick_safety_state")
        connection.commit()
    descriptor = _build(config)
    package, _ = admin.open_verified(config, _store(config), descriptor.set_id)
    try:
        with pytest.raises(SystemBackupError) as error:
            admin.spool_transport(config, package, "e" * 32)
        assert error.value.code == "SYSTEM_BACKUP_STORAGE_FULL"
    finally:
        package.close()


@pytest.mark.unit
def test_should_fail_closed_when_the_reserve_ledger_is_corrupt(tmp_path: Path) -> None:
    config = _config_with_ledger(tmp_path)
    with sqlite3.connect(config.db_path) as connection:
        connection.execute("UPDATE design_quick_safety_state SET accounting_version=999, protection_limit_bytes=5000")
        connection.commit()
    descriptor = _build(config)
    package, _ = admin.open_verified(config, _store(config), descriptor.set_id)
    try:
        with pytest.raises(SystemBackupError) as error:
            admin.spool_transport(config, package, "f" * 32)
        assert error.value.code == "SYSTEM_BACKUP_STORAGE_FULL"
    finally:
        package.close()
