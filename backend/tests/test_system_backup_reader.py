"""C7-C pure verified package reader: manifest/sidecars only, survives live purge, no SQL."""

from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from src.services import system_backup_manifest as manifest_module
from src.services import system_backup_reader as reader
from src.services.system_backup_errors import SystemBackupError
from src.services.design_snapshot_service import SnapshotError
from src.services.system_backup_types import MAX_MANIFEST_BYTES


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _docx_bytes(marker: str) -> bytes:
    return b"PK\x03\x04" + marker.encode() * 4


def _build_set(tmp_path: Path, *, project_ids=(11, 12), active=(11,)) -> tuple[Path, manifest_module.BackupManifest]:
    """Assemble one sealed synthetic set with a faithful manifest + sidecars."""
    set_dir = tmp_path / "sets" / ("a" * 32)
    set_dir.mkdir(parents=True)
    database = b"SQLite format 3\x00 faithful captured image"
    (set_dir / "database").mkdir()
    (set_dir / "database" / "main.sqlite3").write_bytes(database)
    entries = [
        manifest_module.ManifestEntry(
            logical_name="database/main.sqlite3", byte_count=len(database), sha256=_sha(database)
        )
    ]
    (set_dir / "records").mkdir()
    records = []
    projects = []
    for project_id in project_ids:
        snapshot = {
            "schema_version": 1,
            "project": {
                "id": project_id,
                "name": f"项目{project_id}",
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
        record_id = f"{project_id:02d}" * 1 + "0" * 30
        record_id = record_id[:32].rjust(32, "0")
        payload = {
            "record_id": record_id,
            "project_id": project_id,
            "storage_key": ("b" * 31) + str(project_id % 10),
            "label": f"记录{project_id}",
            "created_at": "2026-12-13T02:00:00Z",
            "kind": "formal_pair",
            "origin": "scheduled",
            "column_widths": {},
            "asset_hash": None,
            "artifacts": [
                {"kind": "ecrf", "byte_count": len(_docx_bytes("e")), "sha256": _sha(_docx_bytes("e"))},
                {"kind": "acrf", "byte_count": len(_docx_bytes("a")), "sha256": _sha(_docx_bytes("a"))},
            ],
            "snapshot": snapshot,
        }
        blob = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
        name = f"records/{record_id}.json"
        (set_dir / name).write_bytes(blob)
        entries.append(manifest_module.ManifestEntry(logical_name=name, byte_count=len(blob), sha256=_sha(blob)))
        records.append(
            manifest_module.RecordDescriptor(
                record_id=record_id,
                project_id=project_id,
                sidecar_name=name,
                sidecar_sha256=_sha(blob),
                sidecar_bytes=len(blob),
            )
        )
        for kind in ("ecrf", "acrf"):
            original = _docx_bytes(kind[0])
            history_name = f"history/objects/{payload['storage_key']}/{kind}.docx"
            (set_dir / "history" / "objects" / payload["storage_key"]).mkdir(parents=True, exist_ok=True)
            (set_dir / history_name).write_bytes(original)
            entries.append(
                manifest_module.ManifestEntry(
                    logical_name=history_name, byte_count=len(original), sha256=_sha(original)
                )
            )
        projects.append(
            manifest_module.ProjectProvenance(
                project_id=project_id,
                deleted=project_id not in active,
                incarnation=f"{project_id:032x}",
                records_count=1,
            )
        )
    project_index = json.dumps(
        {"version": 1, "projects": [{"project_id": item, "name": f"项目{item}"} for item in project_ids]},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode()
    (set_dir / "records" / "projects.json").write_bytes(project_index)
    entries.append(
        manifest_module.ManifestEntry(
            logical_name="records/projects.json", byte_count=len(project_index), sha256=_sha(project_index)
        )
    )
    built = manifest_module.BackupManifest(
        set_id="a" * 32,
        run_id="c" * 32,
        origin="scheduled",
        captured_at="2026-12-13T02:00:00Z",
        completed_at="2026-12-13T02:05:00Z",
        app_version="0.1.0",
        schema_fingerprint="d" * 64,
        database_entry="database/main.sqlite3",
        database_sha256=_sha(database),
        database_bytes=len(database),
        entries=tuple(entries),
        records=tuple(records),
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
            projects=tuple(sorted(projects, key=lambda item: item.project_id)),
        ),
    )
    (set_dir / "manifest.json").write_bytes(built.to_bytes())
    return set_dir, built


@pytest.mark.unit
def test_should_open_verified_set_and_list_projects(tmp_path: Path) -> None:
    set_dir, built = _build_set(tmp_path)
    package = reader.open_package(set_dir, expected_manifest_sha256=_sha(built.to_bytes()))
    projects = package.list_projects()
    assert [item.project_id for item in projects] == [11, 12]
    recycled = next(item for item in projects if item.project_id == 12)
    assert recycled.deleted is True
    assert recycled.records_count == 1
    assert [item.name for item in projects] == ["项目11", "项目12"]


@pytest.mark.unit
@pytest.mark.parametrize(
    "payload",
    [
        {"version": 2, "projects": []},
        {"version": 1, "projects": [{"project_id": 11, "name": "名称"}]},
        {"version": 1, "projects": [{"project_id": 11, "name": "名称"}, {"project_id": 11, "name": "重复"}]},
        {"version": 1, "projects": [{"project_id": 11, "name": None}, {"project_id": 12, "name": "名称"}]},
    ],
)
def test_should_refuse_project_index_with_wrong_version_identity_or_name(tmp_path: Path, payload: dict) -> None:
    set_dir, built = _build_set(tmp_path)
    blob = json.dumps(payload, ensure_ascii=False).encode()
    (set_dir / "records" / "projects.json").write_bytes(blob)
    entries = tuple(
        dataclasses.replace(item, byte_count=len(blob), sha256=_sha(blob))
        if item.logical_name == "records/projects.json"
        else item
        for item in built.entries
    )
    altered = dataclasses.replace(built, entries=entries)
    (set_dir / "manifest.json").write_bytes(altered.to_bytes())
    with reader.open_package(set_dir, expected_manifest_sha256=_sha(altered.to_bytes())) as package:
        with pytest.raises(SystemBackupError):
            package.list_projects()


@pytest.mark.unit
def test_should_report_unsupported_project_names_for_a_package_without_index(tmp_path: Path) -> None:
    set_dir, built = _build_set(tmp_path)
    (set_dir / "records" / "projects.json").unlink()
    older = dataclasses.replace(
        built, entries=tuple(item for item in built.entries if item.logical_name != "records/projects.json")
    )
    (set_dir / "manifest.json").write_bytes(older.to_bytes())
    with reader.open_package(set_dir, expected_manifest_sha256=_sha(older.to_bytes())) as package:
        with pytest.raises(SystemBackupError) as error:
            package.list_projects()
        assert error.value.code == "SYSTEM_BACKUP_UNSUPPORTED"
        assert package.read_record(11, older.records[0].record_id).design.project_id == 11


@pytest.mark.unit
def test_should_reject_project_index_cap_before_reading_bytes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    set_dir, built = _build_set(tmp_path)
    with reader.open_package(set_dir, expected_manifest_sha256=_sha(built.to_bytes())) as package:
        monkeypatch.setattr(reader, "MAX_PROJECT_INDEX_BYTES", 1)
        real_read = reader.storage.read_file_verified

        def checked(path, **kwargs):
            assert Path(path).name != "projects.json", "oversized index must not be read"
            return real_read(path, **kwargs)

        monkeypatch.setattr(reader.storage, "read_file_verified", checked)
        with pytest.raises(SystemBackupError):
            package.list_projects()


@pytest.mark.unit
def test_should_list_and_detail_records_without_live_project(tmp_path: Path) -> None:
    set_dir, built = _build_set(tmp_path)
    package = reader.open_package(set_dir, expected_manifest_sha256=_sha(built.to_bytes()))
    records = package.list_records(11)
    assert [item.info.id for item in records] == [records[0].info.id]
    assert records[0].info.storage_source == "full_set"
    assert records[0].info.kind == "formal_pair"
    detail = package.read_record(11, records[0].info.id)
    assert detail.design.project_id == 11
    assert detail.column_widths_json is not None


@pytest.mark.unit
def test_should_refuse_unknown_project_or_record(tmp_path: Path) -> None:
    set_dir, built = _build_set(tmp_path)
    package = reader.open_package(set_dir, expected_manifest_sha256=_sha(built.to_bytes()))
    with pytest.raises(SystemBackupError):
        package.list_records(99)
    with pytest.raises(SystemBackupError):
        package.read_record(11, "f" * 32)


@pytest.mark.unit
def test_should_refuse_tampered_sidecar(tmp_path: Path) -> None:
    set_dir, built = _build_set(tmp_path)
    sidecar = next((set_dir / "records").iterdir())
    sidecar.write_bytes(sidecar.read_bytes() + b" ")
    with pytest.raises(SystemBackupError):
        reader.open_package(set_dir, expected_manifest_sha256=_sha(built.to_bytes()))


@pytest.mark.unit
def test_should_refuse_wrong_manifest_hash(tmp_path: Path) -> None:
    set_dir, _built = _build_set(tmp_path)
    with pytest.raises(SystemBackupError):
        reader.open_package(set_dir, expected_manifest_sha256="0" * 64)


@pytest.mark.unit
def test_should_stream_exact_original_bytes_and_refuse_hash_drift(tmp_path: Path) -> None:
    set_dir, built = _build_set(tmp_path)
    package = reader.open_package(set_dir, expected_manifest_sha256=_sha(built.to_bytes()))
    record = package.list_records(11)[0]
    artifact = next(item for item in record.info.artifacts if item.kind == "ecrf")
    descriptor = package.original(11, record.info.id, "ecrf")
    with descriptor.open() as stream:
        assert hashlib.sha256(stream.read()).hexdigest() == artifact.sha256
    original_path = set_dir / "history" / "objects" / descriptor.storage_key / "ecrf.docx"
    original_path.write_bytes(b"tampered")
    with pytest.raises(SystemBackupError):
        with package.original(11, record.info.id, "ecrf").open() as stream:
            stream.read()


@pytest.mark.unit
def test_should_survive_live_purge_because_it_never_reads_live_db(tmp_path: Path) -> None:
    set_dir, built = _build_set(tmp_path)
    sha = _sha(built.to_bytes())
    package = reader.open_package(set_dir, expected_manifest_sha256=sha)
    # No live DB is ever consulted; the set directory alone yields records.
    assert package.list_projects()
    assert package.list_records(11)
    package.close()
    with pytest.raises(SystemBackupError):
        package.list_projects()


@pytest.mark.unit
def test_should_hold_read_lease_against_removal(tmp_path: Path) -> None:
    set_dir, built = _build_set(tmp_path)
    digest = _sha(built.to_bytes())
    with reader.open_package(set_dir, expected_manifest_sha256=digest) as package:
        assert package.manifest.set_id == "a" * 32
    # Reopen succeeds because close released the lease.
    with reader.open_package(set_dir, expected_manifest_sha256=digest) as again:
        assert again.list_projects()


# --- round6 principal safety regressions (RED-first) --------------------------


@pytest.mark.unit
def test_should_acquire_lease_before_member_verification(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from src.services import system_backup_storage as storage

    set_dir, built = _build_set(tmp_path)
    digest = _sha(built.to_bytes())
    admitted: dict[str, bool] = {"removal": False}
    real_verify = reader._verify_sealed_members

    def observed_verify(directory: Path, manifest) -> None:
        # A matching removal lease must already be held during verification.
        try:
            with storage.set_removal_lease(set_dir.parent, set_dir.name, timeout=0):
                admitted["removal"] = True
        except SystemBackupError:
            admitted["removal"] = False
        real_verify(directory, manifest)

    monkeypatch.setattr(reader, "_verify_sealed_members", observed_verify)
    with reader.open_package(set_dir, expected_manifest_sha256=digest):
        pass
    assert admitted["removal"] is False


@pytest.mark.unit
def test_should_release_lease_when_member_verification_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from src.services import system_backup_storage as storage

    set_dir, built = _build_set(tmp_path)
    digest = _sha(built.to_bytes())

    def failing(directory: Path, manifest) -> None:
        raise SystemBackupError("SYSTEM_BACKUP_INTEGRITY_FAILED", "合成成员失败", 422)

    monkeypatch.setattr(reader, "_verify_sealed_members", failing)
    with pytest.raises(SystemBackupError):
        reader.open_package(set_dir, expected_manifest_sha256=digest)
    # The lease was released, so an exclusive removal is admitted immediately.
    with storage.set_removal_lease(set_dir.parent, set_dir.name, timeout=0):
        pass


@pytest.mark.unit
def test_should_verify_the_recovery_database_with_bounded_streamed_reads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Small fixture + a spy that rejects oversized reads: no whole-file materialization."""
    from src.services import system_backup_storage as storage

    set_dir, built = _build_set(tmp_path)
    digest = _sha(built.to_bytes())
    database_logical = "database/main.sqlite3"
    entry = next(item for item in built.entries if item.logical_name == database_logical)
    assert entry.byte_count < 1024

    real_read = storage.read_file_verified

    def spy_read(path, *, expected_sha256, expected_bytes):
        if Path(path).name == "main.sqlite3" and Path(path).parent.name == "database":
            raise AssertionError("whole-member read of the recovery database")
        return real_read(path, expected_sha256=expected_sha256, expected_bytes=expected_bytes)

    monkeypatch.setattr(storage, "read_file_verified", spy_read)
    with reader.open_package(set_dir, expected_manifest_sha256=digest):
        pass


@pytest.mark.unit
def test_should_enforce_manifest_size_cap_before_allocation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    set_dir, built = _build_set(tmp_path)
    digest = _sha(built.to_bytes())
    seen: dict[str, int] = {}
    real_open = reader.storage.read_file_verified

    def observed(path, *, expected_sha256, expected_bytes):
        if Path(path).name == "manifest.json":
            seen["requested"] = expected_bytes
        return real_open(path, expected_sha256=expected_sha256, expected_bytes=expected_bytes)

    monkeypatch.setattr(reader.storage, "read_file_verified", observed)
    with pytest.raises(SystemBackupError):
        reader.open_package(set_dir, expected_manifest_sha256=digest, max_manifest_bytes=8)
    # Refused on the descriptor size, before any read/JSON allocation.
    assert "requested" not in seen
    # A caller cannot raise the absolute cap above the closed manifest bound.
    seen.clear()
    with reader.open_package(set_dir, expected_manifest_sha256=digest, max_manifest_bytes=1 << 40):
        pass
    assert seen["requested"] <= MAX_MANIFEST_BYTES


@pytest.mark.unit
def test_should_enforce_sidecar_size_cap_before_allocation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    set_dir, built = _build_set(tmp_path)
    record = built.records[0]
    forged = dataclasses.replace(
        built,
        records=tuple(
            dataclasses.replace(item, sidecar_bytes=reader._MAX_SIDECAR_BYTES + 1)
            if item.record_id == record.record_id
            else item
            for item in built.records
        ),
    )
    (set_dir / "manifest.json").write_bytes(forged.to_bytes())
    reads: list[str] = []
    real_read = reader.storage.read_file_verified

    def observed(path, *, expected_sha256, expected_bytes):
        reads.append(Path(path).name)
        return real_read(path, expected_sha256=expected_sha256, expected_bytes=expected_bytes)

    monkeypatch.setattr(reader.storage, "read_file_verified", observed)
    digest = _sha(forged.to_bytes())
    # The sealed members themselves are unchanged, so the package still opens...
    package = reader.open_package(set_dir, expected_manifest_sha256=digest)
    # ...but the closed sidecar bound is enforced on the descriptor size BEFORE any read.
    with pytest.raises(SystemBackupError):
        package.list_records(11)
    assert f"{record.record_id}.json" not in reads
    with pytest.raises(SystemBackupError):
        package.read_record(11, record.record_id)
    package.close()


@pytest.mark.unit
def test_should_refuse_a_symlinked_member_original(tmp_path: Path) -> None:
    set_dir, built = _build_set(tmp_path)
    digest = _sha(built.to_bytes())
    package = reader.open_package(set_dir, expected_manifest_sha256=digest)
    record = package.list_records(11)[0]
    descriptor = package.original(11, record.info.id, "ecrf")
    original_path = set_dir / "history" / "objects" / descriptor.storage_key / "ecrf.docx"
    victim = tmp_path / "victim.docx"
    victim.write_bytes(original_path.read_bytes())
    original_path.unlink()
    original_path.symlink_to(victim)
    with pytest.raises(SystemBackupError):
        with package.original(11, record.info.id, "ecrf").open() as stream:
            stream.read()
    package.close()


@pytest.mark.unit
def test_should_refuse_fifo_manifest_without_blocking_or_deleting_it(tmp_path: Path) -> None:
    set_dir, built = _build_set(tmp_path)
    manifest_path = set_dir / "manifest.json"
    manifest_path.unlink()
    os.mkfifo(manifest_path, 0o600)
    script = """
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from src.services import system_backup_reader as reader
from src.services.system_backup_errors import SystemBackupError
try:
    reader.open_package(Path(sys.argv[2]), expected_manifest_sha256=sys.argv[3])
except SystemBackupError as exc:
    sys.exit(0 if exc.code == "SYSTEM_BACKUP_INTEGRITY_FAILED" else 1)
sys.exit(1)
"""
    result = subprocess.run(
        [
            sys.executable,
            "-I",
            "-c",
            script,
            str(Path(reader.__file__).resolve().parents[2]),
            str(set_dir),
            _sha(built.to_bytes()),
        ],
        capture_output=True,
        text=True,
        timeout=5,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert manifest_path.is_fifo()


@pytest.mark.unit
def test_should_refuse_symlinked_or_hardlinked_manifest_before_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.services import system_backup_storage as storage

    set_dir, built = _build_set(tmp_path)
    manifest_path = set_dir / "manifest.json"
    original = tmp_path / "original-manifest.json"
    manifest_path.rename(original)
    manifest_path.symlink_to(original)
    expected = _sha(built.to_bytes())
    with pytest.raises(SystemBackupError) as link_error:
        reader.open_package(set_dir, expected_manifest_sha256=expected)
    assert link_error.value.code == "SYSTEM_BACKUP_INTEGRITY_FAILED"
    manifest_path.unlink()
    os.link(original, manifest_path)

    def fail_open(*_args, **_kwargs):
        raise AssertionError("manifest entry reached open")

    monkeypatch.setattr(storage.os, "open", fail_open)
    with pytest.raises(SystemBackupError) as hardlink_error:
        reader.open_package(set_dir, expected_manifest_sha256=expected)
    assert hardlink_error.value.code == "SYSTEM_BACKUP_INTEGRITY_FAILED"
    assert manifest_path.lstat().st_nlink == 2


@pytest.mark.unit
def test_should_refuse_fifo_sealed_member_without_waiting_for_a_writer(tmp_path: Path) -> None:
    set_dir, built = _build_set(tmp_path)
    database = set_dir / "database" / "main.sqlite3"
    database.unlink()
    os.mkfifo(database, 0o600)
    script = """
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from src.services import system_backup_reader as reader
from src.services.system_backup_errors import SystemBackupError
from src.services.design_snapshot_service import SnapshotError
try:
    with reader.open_package(Path(sys.argv[2]), expected_manifest_sha256=sys.argv[3]):
        pass
except SystemBackupError:
    sys.exit(0)
sys.exit(1)
"""

    result = subprocess.run(
        [
            sys.executable,
            "-I",
            "-c",
            script,
            str(Path(reader.__file__).resolve().parents[2]),
            str(set_dir),
            _sha(built.to_bytes()),
        ],
        capture_output=True,
        text=True,
        timeout=5,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert database.is_fifo()


@pytest.mark.unit
def test_should_page_records_and_refuse_an_unbounded_full_listing(tmp_path: Path) -> None:
    set_dir, built = _build_set(tmp_path, project_ids=(11,), active=(11,))
    package = reader.open_package(set_dir, expected_manifest_sha256=_sha(built.to_bytes()))
    single = package.record_page(11)
    assert single.total == 1 and single.page == 1 and len(single.items) == 1
    assert package.list_records(11)[0].info.id == single.items[0].info.id
    # A project with more records than the bounded convenience listing decodes none of
    # the excess and asks the caller to page instead of accumulating every snapshot.
    descriptors = package._records_for(11)
    forged = [descriptors[0]] * (reader.MAX_LISTED_RECORDS + 1)
    package.manifest = dataclasses.replace(package.manifest, records=tuple(forged))
    with pytest.raises(SystemBackupError):
        package.list_records(11)
    paged = package.record_page(11, page=3, limit=50)
    assert paged.page == 3 and len(paged.items) == 1 and paged.total == reader.MAX_LISTED_RECORDS + 1
    with pytest.raises(SystemBackupError):
        package.record_page(11, page=0)
    with pytest.raises(SystemBackupError):
        package.record_page(11, limit=0)
    package.close()


def _rewrite_sidecar(
    set_dir: Path, built: manifest_module.BackupManifest, blob: bytes, **descriptor_overrides
) -> manifest_module.BackupManifest:
    record = built.records[0]
    (set_dir / record.sidecar_name).write_bytes(blob)
    entries = tuple(
        dataclasses.replace(item, byte_count=len(blob), sha256=_sha(blob))
        if item.logical_name == record.sidecar_name
        else item
        for item in built.entries
    )
    records = (
        dataclasses.replace(
            record,
            sidecar_bytes=len(blob),
            sidecar_sha256=_sha(blob),
            **descriptor_overrides,
        ),
    )
    altered = dataclasses.replace(built, entries=entries, records=records)
    (set_dir / "manifest.json").write_bytes(altered.to_bytes())
    return altered


def _encode_sidecar(payload: dict) -> bytes:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


@pytest.mark.unit
def test_should_reject_sidecar_identity_and_malformed_payloads(tmp_path: Path) -> None:
    set_dir, built = _build_set(tmp_path, project_ids=(11,), active=(11,))
    record = built.records[0]
    original_payload = json.loads((set_dir / record.sidecar_name).read_bytes())

    mismatched_project = dict(original_payload, project_id=99)
    altered = _rewrite_sidecar(set_dir, built, _encode_sidecar(mismatched_project))
    with reader.open_package(set_dir, expected_manifest_sha256=_sha(altered.to_bytes())) as package:
        with pytest.raises((SystemBackupError, SnapshotError)):
            package.read_record(11, record.record_id)
        with pytest.raises((SystemBackupError, SnapshotError)):
            package.original(11, record.record_id, "ecrf")

    wrong_record_id = dict(original_payload, record_id="f" * 32)
    altered = _rewrite_sidecar(set_dir, built, _encode_sidecar(wrong_record_id))
    with reader.open_package(set_dir, expected_manifest_sha256=_sha(altered.to_bytes())) as package:
        with pytest.raises((SystemBackupError, SnapshotError)):
            package.read_record(11, record.record_id)


@pytest.mark.unit
def test_should_validate_original_kind_and_storage_key(tmp_path: Path) -> None:
    set_dir, built = _build_set(tmp_path, project_ids=(11,), active=(11,))
    record = built.records[0]
    original_payload = json.loads((set_dir / record.sidecar_name).read_bytes())
    with reader.open_package(set_dir, expected_manifest_sha256=_sha(built.to_bytes())) as package:
        with pytest.raises(SystemBackupError) as wrong_kind:
            package.original(11, record.record_id, "layout")
        assert wrong_kind.value.code == "SYSTEM_BACKUP_INVALID_INPUT"

    for bad_key in ("z" * 32, "A" * 32, "b" * 31, 123):
        altered_payload = dict(original_payload, storage_key=bad_key)
        altered = _rewrite_sidecar(set_dir, built, _encode_sidecar(altered_payload))
        with reader.open_package(set_dir, expected_manifest_sha256=_sha(altered.to_bytes())) as package:
            with pytest.raises(SystemBackupError) as invalid_key:
                package.original(11, record.record_id, "ecrf")
            assert invalid_key.value.code == "SYSTEM_BACKUP_INTEGRITY_FAILED"


@pytest.mark.unit
def test_should_report_missing_original_for_a_data_only_captured_record(tmp_path: Path) -> None:
    set_dir, built = _build_set(tmp_path, project_ids=(11,), active=(11,))
    record = built.records[0]
    payload = json.loads((set_dir / record.sidecar_name).read_bytes())
    payload["kind"] = "data_only"
    payload["artifacts"] = []
    altered = _rewrite_sidecar(set_dir, built, _encode_sidecar(payload))
    with reader.open_package(set_dir, expected_manifest_sha256=_sha(altered.to_bytes())) as package:
        with pytest.raises((SystemBackupError, SnapshotError)):
            package.original(11, record.record_id, "acrf")


@pytest.mark.unit
def test_should_reject_non_json_or_non_dict_sidecar_before_original_load(tmp_path: Path) -> None:
    for raw in (b"{broken", b"[]"):
        case = tmp_path / ("json" if raw.startswith(b"{") else "array")
        set_dir, built = _build_set(case, project_ids=(11,), active=(11,))
        record = built.records[0]
        altered = _rewrite_sidecar(set_dir, built, raw)
        with reader.open_package(set_dir, expected_manifest_sha256=_sha(altered.to_bytes())) as package:
            with pytest.raises((SystemBackupError, SnapshotError)):
                package.original(11, record.record_id, "ecrf")
            with pytest.raises((SystemBackupError, SnapshotError)):
                package.read_record(11, record.record_id)


@pytest.mark.unit
def test_should_refuse_non_json_project_index(tmp_path: Path) -> None:
    for marker, payload in (("broken", b"{broken"), ("array", b"[]")):
        set_dir, built = _build_set(tmp_path / marker, project_ids=(11,), active=(11,))
        index = set_dir / "records" / "projects.json"
        index.write_bytes(payload)
        entries = tuple(
            dataclasses.replace(item, byte_count=len(payload), sha256=_sha(payload))
            if item.logical_name == "records/projects.json"
            else item
            for item in built.entries
        )
        altered = dataclasses.replace(built, entries=entries)
        (set_dir / "manifest.json").write_bytes(altered.to_bytes())
        with reader.open_package(set_dir, expected_manifest_sha256=_sha(altered.to_bytes())) as package:
            with pytest.raises((SystemBackupError, SnapshotError)):
                package.list_projects()


@pytest.mark.unit
def test_should_refuse_hardlinked_missing_or_directory_declared_member(tmp_path: Path) -> None:
    set_dir, built = _build_set(tmp_path / "hard", project_ids=(11,), active=(11,))
    database = set_dir / "database" / "main.sqlite3"
    alias = tmp_path / "alias.sqlite3"
    os.link(database, alias)
    with pytest.raises((SystemBackupError, SnapshotError)):
        reader.open_package(set_dir, expected_manifest_sha256=_sha(built.to_bytes()))

    set_dir, built = _build_set(tmp_path / "missing", project_ids=(11,), active=(11,))
    (set_dir / "database" / "main.sqlite3").unlink()
    with pytest.raises((SystemBackupError, SnapshotError)):
        reader.open_package(set_dir, expected_manifest_sha256=_sha(built.to_bytes()))

    set_dir, built = _build_set(tmp_path / "directory", project_ids=(11,), active=(11,))
    database = set_dir / "database" / "main.sqlite3"
    database.unlink()
    database.mkdir()
    with pytest.raises((SystemBackupError, SnapshotError)):
        reader.open_package(set_dir, expected_manifest_sha256=_sha(built.to_bytes()))


@pytest.mark.unit
def test_should_refuse_a_member_with_size_or_hash_mismatch(tmp_path: Path) -> None:
    for change in ("grow", "shrink", "rehash"):
        set_dir, built = _build_set(tmp_path / change, project_ids=(11,), active=(11,))
        database = set_dir / "database" / "main.sqlite3"
        if change == "grow":
            database.write_bytes(database.read_bytes() + b"x")
        elif change == "shrink":
            database.write_bytes(database.read_bytes()[:-1])
        else:
            data = bytearray(database.read_bytes())
            data[-1] ^= 0xFF
            database.write_bytes(bytes(data))
        with pytest.raises((SystemBackupError, SnapshotError)):
            reader.open_package(set_dir, expected_manifest_sha256=_sha(built.to_bytes()))


@pytest.mark.unit
def test_should_refuse_undeclared_extra_member(tmp_path: Path) -> None:
    set_dir, built = _build_set(tmp_path)
    (set_dir / "records" / "extra.json").write_bytes(b"{}")
    with pytest.raises((SystemBackupError, SnapshotError)):
        reader.open_package(set_dir, expected_manifest_sha256=_sha(built.to_bytes()))


@pytest.mark.unit
def test_should_refuse_symlinked_missing_or_misnamed_package_location(tmp_path: Path) -> None:
    set_dir, built = _build_set(tmp_path)
    digest = _sha(built.to_bytes())
    with pytest.raises((SystemBackupError, SnapshotError)):
        reader.open_package(set_dir, expected_manifest_sha256="short")
    with pytest.raises((SystemBackupError, SnapshotError)):
        reader.open_package(tmp_path / "missing", expected_manifest_sha256=digest)
    file_target = tmp_path / "plain.txt"
    file_target.write_bytes(b"x")
    with pytest.raises((SystemBackupError, SnapshotError)):
        reader.open_package(file_target, expected_manifest_sha256=digest)
    links = tmp_path / "links"
    links.mkdir()
    alias = links / set_dir.name
    alias.symlink_to(set_dir, target_is_directory=True)
    with pytest.raises((SystemBackupError, SnapshotError)):
        reader.open_package(alias, expected_manifest_sha256=digest)
    no_manifest = set_dir.parent / ("f" * 32)
    no_manifest.mkdir()
    with pytest.raises((SystemBackupError, SnapshotError)):
        reader.open_package(no_manifest, expected_manifest_sha256=digest)
    with pytest.raises((SystemBackupError, SnapshotError)):
        reader.open_package(set_dir, expected_manifest_sha256=digest, max_manifest_bytes=0)
    moved = tmp_path / ("e" * 32)
    set_dir.rename(moved)
    with pytest.raises((SystemBackupError, SnapshotError)):
        reader.open_package(moved, expected_manifest_sha256=digest)


@pytest.mark.unit
def test_should_reject_overread_and_post_close_original_access(tmp_path: Path) -> None:
    set_dir, built = _build_set(tmp_path, project_ids=(11,), active=(11,))
    package = reader.open_package(set_dir, expected_manifest_sha256=_sha(built.to_bytes()))
    record = package.list_records(11)[0]
    descriptor = package.original(11, record.info.id, "ecrf")
    with descriptor.open() as stream:
        assert len(stream.read()) == descriptor.byte_count
    raw_fd = os.open(descriptor.path, os.O_RDONLY)
    bounded = reader._VerifiedStream(raw_fd, expected_bytes=1, expected_sha256=descriptor.sha256)
    try:
        with pytest.raises((SystemBackupError, SnapshotError)):
            bounded.read(1024)
    finally:
        try:
            bounded._stream.close()
        finally:
            pass
    package.close()
    with pytest.raises(SystemBackupError) as closed:
        package.original(11, record.info.id, "ecrf")
    assert closed.value.code == "SYSTEM_BACKUP_NOT_FOUND"
    with pytest.raises(SystemBackupError):
        descriptor.open()


@pytest.mark.unit
def test_should_refuse_descriptor_open_failures_and_identity_mismatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    set_dir, built = _build_set(tmp_path, project_ids=(11,), active=(11,))
    package = reader.open_package(set_dir, expected_manifest_sha256=_sha(built.to_bytes()))
    record = package.list_records(11)[0]
    descriptor = package.original(11, record.info.id, "ecrf")
    real_open = reader.os.open

    def denied(path, flags, *args, **kwargs):
        if Path(path) == descriptor.path:
            raise PermissionError("denied")
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(reader.os, "open", denied)
    with pytest.raises(SystemBackupError):
        descriptor.open()
    monkeypatch.setattr(reader.os, "open", real_open)

    opened_descriptors: list[int] = []

    def capture_open(path, flags, *args, **kwargs):
        fd = real_open(path, flags, *args, **kwargs)
        if Path(path) == descriptor.path:
            opened_descriptors.append(fd)
        return fd

    class Foreign:
        st_dev = 0
        st_ino = 0
        st_size = 0

    monkeypatch.setattr(reader.os, "open", capture_open)
    monkeypatch.setattr(reader.os, "fstat", lambda _fd: Foreign())
    with pytest.raises(SystemBackupError):
        descriptor.open()
    assert opened_descriptors
    monkeypatch.undo()
    for fd in opened_descriptors:
        with pytest.raises(OSError):
            os.fstat(fd)
    package.close()


@pytest.mark.unit
def test_should_publish_project_record_reader_and_compare_methods(tmp_path: Path) -> None:
    set_dir, built = _build_set(tmp_path, project_ids=(11,), active=(11,))
    package = reader.open_package(set_dir, expected_manifest_sha256=_sha(built.to_bytes()))
    records = package.records_for(11)
    first = records.read(built.records[0].record_id)
    assert first.design.project_id == 11
    comparison = package.compare(11, first.info.id, first.info.id)
    assert comparison.before.id == comparison.after.id == first.info.id
    with pytest.raises(SystemBackupError):
        package.compare(99, first.info.id, first.info.id)
    package.close()


@pytest.mark.unit
def test_should_reject_unsafe_member_names_and_nonregular_descriptor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    set_dir, built = _build_set(tmp_path, project_ids=(11,), active=(11,))
    # An absolute or escaping member name cannot be opened beneath the set root.
    with pytest.raises(SystemBackupError):
        reader._open_member(set_dir, "/etc/passwd")
    # A FIFO passes the pre-open stat check as non-regular and is refused before open.
    fifo = set_dir / "database" / "fifo"
    os.mkfifo(fifo, 0o600)
    with pytest.raises(SystemBackupError):
        reader._open_member(set_dir, "database/fifo")
    # A descriptor whose post-open fstat reports a symlink/non-regular mode is closed.
    real_open = reader.os.open
    target = set_dir / "database" / "main.sqlite3"

    def capture(path, flags, *a, **kw):
        return real_open(path, flags, *a, **kw)

    class NonRegular:
        st_mode = 0o120000

    monkeypatch.setattr(reader.os, "open", capture)
    real_fstat = reader.os.fstat
    monkeypatch.setattr(
        reader.os,
        "fstat",
        lambda fd: NonRegular() if fd != 0 else real_fstat(fd),
    )

    # os.open may return fd 0 only under unusual pipe allocation; make the mode switch by descriptor
    # identity of the target path instead.
    class Reg:
        st_mode = 0o100600
        st_nlink = 1
        st_size = target.stat().st_size

    monkeypatch.setattr(reader.os, "stat", lambda *a, **kw: Reg())
    monkeypatch.setattr(reader.os, "fstat", lambda fd: NonRegular())
    try:
        with pytest.raises(SystemBackupError):
            reader._open_member(set_dir, "database/main.sqlite3")
    finally:
        pass


# --- Rg1 cooperative check and bounded name collection (RED-first) -----------------


class _Rg1Stop(Exception):
    """Custom sentinel raised through the cooperative check callback."""


def _rg1_snapshot(directory: Path) -> dict[str, tuple]:
    snapshot: dict[str, tuple] = {}
    for path in sorted(directory.rglob("*")):
        info = path.lstat()
        relative = path.relative_to(directory).as_posix()
        if path.is_symlink():
            snapshot[relative] = ("link", info.st_ino, info.st_mode, os.readlink(path))
        elif path.is_dir():
            snapshot[relative] = ("dir", info.st_ino, info.st_mode)
        else:
            snapshot[relative] = (
                "file",
                info.st_ino,
                info.st_nlink,
                info.st_mode,
                info.st_size,
                _sha(path.read_bytes()),
            )
    return snapshot


def _rg1_assert_removable(directory: Path) -> None:
    from src.services import system_backup_storage as storage

    with storage.set_removal_lease(directory.parent, directory.name, timeout=0):
        pass


def _rg1_public_results(package) -> tuple:
    projects = [
        (item.project_id, item.name, item.deleted, item.incarnation, item.records_count)
        for item in package.list_projects()
    ]
    records = package.list_records(11)
    record_ids = [record.info.id for record in records]
    record = package.read_record(11, record_ids[0])
    descriptor = package.original(11, record_ids[0], "ecrf")
    with descriptor.open() as stream:
        original = stream.read()
    return (projects, record_ids, record.info.id, descriptor.storage_key, descriptor.kind, original)


@pytest.mark.unit
def test_guarded_open_package_should_accept_optional_check_keyword_without_alias_change(tmp_path: Path) -> None:
    set_dir, built = _build_set(tmp_path, project_ids=(11,), active=(11,))
    digest = _sha(built.to_bytes())
    # Prove the fixture is valid before exercising the optional keyword argument.
    with reader.open_package(set_dir, expected_manifest_sha256=digest) as default_package:
        assert default_package.manifest.set_id == set_dir.name
    calls: list[str] = []
    with reader.open_package(set_dir, expected_manifest_sha256=digest, check=lambda: calls.append("check")) as package:
        assert package.manifest.set_id == set_dir.name
    assert calls
    reader.verify_sealed_members(set_dir, built)
    _rg1_assert_removable(set_dir)


@pytest.mark.parametrize("fault_type", [_Rg1Stop, OSError])
@pytest.mark.unit
def test_guarded_open_should_stop_after_first_real_member_chunk_with_unwrapped_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault_type
) -> None:
    import errno

    set_dir, built = _build_set(tmp_path, project_ids=(11,), active=(11,))
    digest = _sha(built.to_bytes())
    before = _rg1_snapshot(set_dir)
    real_open_member = reader._open_member
    real_read = os.read
    opened_names: list[str] = []
    database_fds: list[int] = []
    reads: list[tuple[int, int]] = []
    phases: list[str] = []
    failure = fault_type("synthetic stop after first real member chunk")

    def observing_open_member(base: Path, logical_name: str) -> int:
        opened_names.append(logical_name)
        descriptor = real_open_member(base, logical_name)
        if logical_name == "database/main.sqlite3":
            database_fds.append(descriptor)
        return descriptor

    def observing_read(descriptor: int, size: int) -> bytes:
        chunk = real_read(descriptor, size)
        if descriptor in database_fds:
            reads.append((len(chunk), size))
        return chunk

    def check() -> None:
        if reads:
            phases.append("after-first-real-chunk")
            raise failure

    monkeypatch.setattr(reader, "_STREAM_CHUNK", 4)
    monkeypatch.setattr(reader, "_open_member", observing_open_member)
    monkeypatch.setattr(os, "read", observing_read)
    with pytest.raises(fault_type) as error:
        reader.open_package(set_dir, expected_manifest_sha256=digest, check=check)
    assert error.value is failure
    assert opened_names == ["database/main.sqlite3"]
    assert reads == [(4, 4)]
    assert phases == ["after-first-real-chunk"]
    assert len(database_fds) == 1
    with pytest.raises(OSError) as closed:
        os.fstat(database_fds[0])
    assert closed.value.errno == errno.EBADF
    assert _rg1_snapshot(set_dir) == before
    _rg1_assert_removable(set_dir)


@pytest.mark.parametrize("fault_type", [_Rg1Stop, OSError])
@pytest.mark.unit
def test_guarded_hash_member_pre_open_check_error_should_propagate_unwrapped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault_type
) -> None:
    set_dir, built = _build_set(tmp_path, project_ids=(11,), active=(11,))
    digest = _sha(built.to_bytes())
    before = _rg1_snapshot(set_dir)
    real_hash = reader._hash_member
    real_open_member = reader._open_member
    failure = fault_type("synthetic pre-open member failure")
    state = {"in_hash": False}
    opened: list[str] = []

    def observing_hash(base: Path, entry: manifest_module.ManifestEntry, *args, **kwargs):
        state["in_hash"] = True
        try:
            return real_hash(base, entry, *args, **kwargs)
        finally:
            state["in_hash"] = False

    def observing_open_member(base: Path, logical_name: str) -> int:
        opened.append(logical_name)
        return real_open_member(base, logical_name)

    def check() -> None:
        if state["in_hash"] and not opened:
            raise failure

    monkeypatch.setattr(reader, "_hash_member", observing_hash)
    monkeypatch.setattr(reader, "_open_member", observing_open_member)
    with pytest.raises(fault_type) as error:
        reader.open_package(set_dir, expected_manifest_sha256=digest, check=check)
    assert error.value is failure
    assert opened == []
    assert _rg1_snapshot(set_dir) == before
    _rg1_assert_removable(set_dir)


def _rg1_phase_observers(
    set_dir: Path, monkeypatch: pytest.MonkeyPatch, phase: str, failure: Exception
) -> tuple[dict, object]:
    from contextlib import contextmanager

    from src.services import system_backup_storage as storage

    real_lease = storage.set_read_lease
    real_read_file = reader.storage.read_file_verified
    real_parse = reader.manifest_module.parse_manifest
    real_verify = reader._verify_sealed_members
    state: dict[str, object] = {
        "lease_active": False,
        "lease_entries": 0,
        "manifest_read": False,
        "parsed": False,
        "verified": False,
        "triggers": [],
        "busy_checked": [],
    }

    @contextmanager
    def observing_lease(root: Path, key: str):
        state["lease_entries"] = int(state["lease_entries"]) + 1
        with real_lease(root, key):
            state["lease_active"] = True
            try:
                yield
            finally:
                state["lease_active"] = False

    def observing_read_file(path, *, expected_sha256, expected_bytes):
        value = real_read_file(path, expected_sha256=expected_sha256, expected_bytes=expected_bytes)
        if Path(path).name == "manifest.json":
            state["manifest_read"] = True
        return value

    def observing_parse(blob, *, max_bytes=None):
        value = real_parse(blob, max_bytes=max_bytes)
        state["parsed"] = True
        return value

    def observing_verify(directory, manifest, *args, **kwargs):
        value = real_verify(directory, manifest, *args, **kwargs)
        state["verified"] = True
        return value

    predicates = {
        "before-lease": lambda: (
            not state["lease_active"] and not state["manifest_read"] and not state["parsed"] and not state["verified"]
        ),
        "after-lease": lambda: (
            state["lease_active"] and not state["manifest_read"] and not state["parsed"] and not state["verified"]
        ),
        "after-manifest-read": lambda: (
            state["lease_active"] and state["manifest_read"] and not state["parsed"] and not state["verified"]
        ),
        "after-parse": lambda: state["parsed"] and not state["verified"],
        "after-member-verification": lambda: state["verified"],
    }

    def check() -> None:
        if predicates[phase]():
            if phase == "after-lease":
                with (
                    pytest.raises(SystemBackupError) as busy,
                    storage.set_removal_lease(set_dir.parent, set_dir.name, timeout=0),
                ):
                    pass
                busy_checked = state["busy_checked"]
                assert isinstance(busy_checked, list)
                busy_checked.append(busy.value.code)
            triggers = state["triggers"]
            assert isinstance(triggers, list)
            triggers.append(phase)
            raise failure

    monkeypatch.setattr(storage, "set_read_lease", observing_lease)
    monkeypatch.setattr(reader.storage, "read_file_verified", observing_read_file)
    monkeypatch.setattr(reader.manifest_module, "parse_manifest", observing_parse)
    monkeypatch.setattr(reader, "_verify_sealed_members", observing_verify)
    return state, check


@pytest.mark.parametrize(
    "phase",
    ["before-lease", "after-lease", "after-manifest-read", "after-parse", "after-member-verification"],
)
@pytest.mark.unit
def test_guarded_open_should_release_lease_after_callback_failure_at_each_phase(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, phase: str
) -> None:
    set_dir, built = _build_set(tmp_path, project_ids=(11,), active=(11,))
    digest = _sha(built.to_bytes())
    before = _rg1_snapshot(set_dir)
    failure = _Rg1Stop(f"synthetic stop at {phase}")
    state, check = _rg1_phase_observers(set_dir, monkeypatch, phase, failure)
    with pytest.raises(_Rg1Stop) as error:
        reader.open_package(set_dir, expected_manifest_sha256=digest, check=check)
    assert error.value is failure
    assert state["triggers"] == [phase]
    assert state["lease_active"] is False
    assert _rg1_snapshot(set_dir) == before
    _rg1_assert_removable(set_dir)
    if phase == "before-lease":
        assert state["lease_entries"] == 0
    else:
        assert state["lease_entries"] == 1
    if phase == "after-lease":
        assert state["busy_checked"] == ["SYSTEM_BACKUP_BUSY"]


@pytest.mark.unit
def test_guarded_walk_should_stop_during_directory_name_iteration_before_any_hash(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    set_dir, built = _build_set(tmp_path, project_ids=(11,), active=(11,))
    digest = _sha(built.to_bytes())
    real_walk = reader.os.walk
    real_hash = reader._hash_member
    events: list[tuple[str, object]] = []
    hashes: list[str] = []

    def observing_walk(*args, **kwargs):
        try:
            for row in real_walk(*args, **kwargs):
                events.append(("yield", row[0]))
                yield row
        finally:
            events.append(("closed", None))

    def observing_hash(*args, **kwargs):
        hashes.append("hash")
        return real_hash(*args, **kwargs)

    def check() -> None:
        if any(kind == "yield" for kind, _ in events):
            events.append(("trigger", None))
            raise _Rg1Stop("synthetic stop during name iteration")

    monkeypatch.setattr(reader.os, "walk", observing_walk)
    monkeypatch.setattr(reader, "_hash_member", observing_hash)
    with pytest.raises(_Rg1Stop) as error:
        reader.open_package(set_dir, expected_manifest_sha256=digest, check=check)
    assert isinstance(error.value, _Rg1Stop)
    assert hashes == []
    yields = [value for kind, value in events if kind == "yield"]
    assert len(yields) == 1
    assert Path(yields[0]).resolve() == set_dir.resolve()
    assert ("trigger", None) in events
    assert events[-1] == ("closed", None)
    _rg1_assert_removable(set_dir)


@pytest.mark.unit
def test_guarded_walk_should_prune_undeclared_subtree_and_report_exact_extra_member(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    set_dir, built = _build_set(tmp_path, project_ids=(11,), active=(11,))
    digest = _sha(built.to_bytes())
    unknown = set_dir / "unknown" / "nested"
    unknown.mkdir(parents=True)
    (unknown / "secret.bin").write_bytes(b"not declared")
    real_walk = reader.os.walk
    yields: list[str] = []
    close_events: list[bool] = []

    def observing_walk(*args, **kwargs):
        try:
            for row in real_walk(*args, **kwargs):
                yields.append(row[0])
                yield row
        finally:
            close_events.append(True)

    monkeypatch.setattr(reader.os, "walk", observing_walk)
    calls: list[str] = []
    with pytest.raises(SystemBackupError) as error:
        reader.open_package(set_dir, expected_manifest_sha256=digest, check=lambda: calls.append("check"))
    assert error.value.code == "SYSTEM_BACKUP_INTEGRITY_FAILED"
    assert error.value.detail == "备份包含未声明的成员"
    assert calls
    relative_yields = [str(Path(item).relative_to(set_dir)) for item in yields]
    assert "unknown" not in relative_yields
    assert "unknown/nested" not in relative_yields
    assert close_events == [True]
    _rg1_assert_removable(set_dir)


@pytest.mark.parametrize("scenario", ["missing", "extra", "nested-extra", "missing-and-extra", "tampered"])
@pytest.mark.unit
def test_guarded_and_default_should_keep_same_member_failure_priority(tmp_path: Path, scenario: str) -> None:
    def build(root: Path) -> tuple[Path, str]:
        set_dir, built = _build_set(root, project_ids=(11,), active=(11,))
        digest = _sha(built.to_bytes())
        database = set_dir / "database" / "main.sqlite3"
        if scenario in {"missing", "missing-and-extra"}:
            database.unlink()
        if scenario in {"extra", "missing-and-extra"}:
            (set_dir / "records" / "extra.json").write_bytes(b"{}")
        if scenario == "nested-extra":
            target = set_dir / "undeclared" / "nested"
            target.mkdir(parents=True)
            (target / "extra.bin").write_bytes(b"x")
        if scenario == "tampered":
            data = bytearray(database.read_bytes())
            data[-1] ^= 0xFF
            database.write_bytes(bytes(data))
        return set_dir, digest

    default_dir, default_digest = build(tmp_path / "default")
    with pytest.raises(SystemBackupError) as default_error:
        reader.open_package(default_dir, expected_manifest_sha256=default_digest)
    guarded_dir, guarded_digest = build(tmp_path / "guarded")
    with pytest.raises(SystemBackupError) as guarded_error:
        reader.open_package(guarded_dir, expected_manifest_sha256=guarded_digest, check=lambda: None)
    assert (guarded_error.value.code, guarded_error.value.detail, guarded_error.value.status) == (
        default_error.value.code,
        default_error.value.detail,
        default_error.value.status,
    )
    if scenario in {"missing", "missing-and-extra"}:
        assert guarded_error.value.detail == "备份成员缺失"
    if scenario in {"extra", "nested-extra"}:
        assert guarded_error.value.detail == "备份包含未声明的成员"
    _rg1_assert_removable(guarded_dir)


@pytest.mark.parametrize("case", ["symlink", "hardlink", "fifo", "tamper", "wrong-manifest"])
@pytest.mark.unit
def test_guarded_noop_callback_should_keep_strict_member_rejections(tmp_path: Path, case: str) -> None:
    set_dir, built = _build_set(tmp_path, project_ids=(11,), active=(11,))
    digest = _sha(built.to_bytes())
    database = set_dir / "database" / "main.sqlite3"
    if case == "symlink":
        victim = tmp_path / "victim.sqlite3"
        victim.write_bytes(database.read_bytes())
        database.unlink()
        database.symlink_to(victim)
    elif case == "hardlink":
        alias = tmp_path / "alias.sqlite3"
        os.link(database, alias)
    elif case == "fifo":
        database.unlink()
        os.mkfifo(database, 0o600)
    elif case == "tamper":
        data = bytearray(database.read_bytes())
        data[-1] ^= 0xFF
        database.write_bytes(bytes(data))
    elif case == "wrong-manifest":
        digest = "0" * 64
    with pytest.raises(SystemBackupError) as error:
        reader.open_package(set_dir, expected_manifest_sha256=digest, check=lambda: None)
    assert error.value.code == "SYSTEM_BACKUP_INTEGRITY_FAILED"
    if case == "fifo":
        assert database.is_fifo()
    if case == "hardlink":
        assert database.lstat().st_nlink == 2
    if case == "symlink":
        assert database.is_symlink()
    _rg1_assert_removable(set_dir)


@pytest.mark.unit
def test_guarded_happy_path_should_match_default_and_close_every_tracked_descriptor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    set_dir, built = _build_set(tmp_path, project_ids=(11,), active=(11,))
    digest = _sha(built.to_bytes())
    before = _rg1_snapshot(set_dir)
    expected_names = [entry.logical_name for entry in built.entries]
    events: list[tuple] = []
    real_open_member = reader._open_member
    real_verify = reader._verify_sealed_members
    real_parse = reader.manifest_module.parse_manifest
    real_read_file = reader.storage.read_file_verified
    real_os_open = os.open
    real_os_close = os.close
    real_os_read = os.read
    tracker = {"serial": 0}
    active: dict[int, int] = {}
    closed_serials: set[int] = set()
    member_fds: set[int] = set()
    member_serials: list[int] = []
    member_opens: list[str] = []
    member_reads: list[tuple[int, int]] = []
    read_sizes: list[int] = []

    def tracking_open(*args, **kwargs):
        descriptor = real_os_open(*args, **kwargs)
        tracker["serial"] += 1
        active[descriptor] = tracker["serial"]
        return descriptor

    def tracking_close(descriptor: int) -> None:
        result = real_os_close(descriptor)
        serial = active.pop(descriptor, None)
        if serial is not None:
            closed_serials.add(serial)
        return result

    def observing_read_file(path, *, expected_sha256, expected_bytes):
        value = real_read_file(path, expected_sha256=expected_sha256, expected_bytes=expected_bytes)
        if Path(path).name == "manifest.json":
            events.append(("manifest-read",))
        return value

    def observing_parse(blob, *, max_bytes=None):
        value = real_parse(blob, max_bytes=max_bytes)
        events.append(("parsed",))
        return value

    def observing_verify(directory, manifest, *args, **kwargs):
        value = real_verify(directory, manifest, *args, **kwargs)
        events.append(("verify-done",))
        return value

    def observing_open_member(base: Path, logical_name: str) -> int:
        descriptor = real_open_member(base, logical_name)
        member_fds.add(descriptor)
        serial = active.get(descriptor)
        assert serial is not None
        member_serials.append(serial)
        member_opens.append(logical_name)
        events.append(("member-open", logical_name))
        return descriptor

    def observing_read(descriptor: int, size: int) -> bytes:
        chunk = real_os_read(descriptor, size)
        if descriptor in member_fds:
            read_sizes.append(size)
            member_reads.append((len(chunk), size))
            events.append(("member-read", descriptor, len(chunk)))
        return chunk

    def check() -> None:
        events.append(("check",))

    with monkeypatch.context() as scoped:
        scoped.setattr(os, "open", tracking_open)
        scoped.setattr(os, "close", tracking_close)
        scoped.setattr(os, "read", observing_read)
        scoped.setattr(reader, "_open_member", observing_open_member)
        scoped.setattr(reader, "_verify_sealed_members", observing_verify)
        scoped.setattr(reader.manifest_module, "parse_manifest", observing_parse)
        scoped.setattr(reader.storage, "read_file_verified", observing_read_file)
        guarded_package = reader.open_package(set_dir, expected_manifest_sha256=digest, check=check)
        assert active == {}
        assert set(member_serials) <= closed_serials
    with guarded_package as package:
        guarded_results = _rg1_public_results(package)
    assert active == {}
    expected_eof = sum(1 for length, _ in member_reads if length == 0)
    assert member_opens == expected_names
    assert expected_eof == len(member_opens)
    assert read_sizes and max(read_sizes) <= 1024 * 1024
    for index, event in enumerate(events):
        if event[0] in {"member-open", "member-read"}:
            assert index > 0 and events[index - 1] == ("check",)
    assert events[-1] == ("check",)
    check_count = sum(1 for event in events if event[0] == "check")
    assert check_count >= len(member_opens) + len(member_reads) + 1
    positions = {
        name: next(index for index, event in enumerate(events) if event[0] == name)
        for name in ("manifest-read", "parsed", "verify-done")
    }
    assert positions["manifest-read"] < positions["parsed"] < positions["verify-done"] < len(events) - 1
    assert any(event[0] == "check" for event in events[: positions["manifest-read"]])
    with reader.open_package(set_dir, expected_manifest_sha256=digest) as default_package:
        default_results = _rg1_public_results(default_package)
    assert guarded_results == default_results
    assert _rg1_snapshot(set_dir) == before
    _rg1_assert_removable(set_dir)


@pytest.mark.parametrize("digest", ["a" * 64, "invalid"])
@pytest.mark.unit
def test_rg1r1_entry_callback_should_refuse_before_path_stat_or_lease(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, digest: str
) -> None:
    sentinel = _Rg1Stop("rg1r1 synthetic entry refusal")
    calls: list[str] = []
    real_lstat = os.lstat
    real_abspath = os.path.abspath
    real_lease = reader.storage.set_read_lease

    def observing_lstat(*args, **kwargs):
        calls.append("lstat")
        return real_lstat(*args, **kwargs)

    def observing_abspath(*args, **kwargs):
        calls.append("abspath")
        return real_abspath(*args, **kwargs)

    def observing_lease(*args, **kwargs):
        calls.append("lease")
        return real_lease(*args, **kwargs)

    def check() -> None:
        calls.append("check")
        raise sentinel

    missing = tmp_path / "absent"
    assert not missing.exists()
    monkeypatch.setattr(os, "lstat", observing_lstat)
    monkeypatch.setattr(os.path, "abspath", observing_abspath)
    monkeypatch.setattr(reader.storage, "set_read_lease", observing_lease)
    with pytest.raises(_Rg1Stop) as error:
        reader.open_package(missing, expected_manifest_sha256=digest, check=check)
    assert error.value is sentinel
    assert type(error.value) is _Rg1Stop
    assert calls == ["check"]


@pytest.mark.unit
def test_rg1r1_verification_should_measure_exact_walk_and_hash_callback_boundaries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    set_dir, built = _build_set(tmp_path, project_ids=(11,), active=(11,))
    digest = _sha(built.to_bytes())
    before = _rg1_snapshot(set_dir)
    events: list[tuple] = []
    real_walk = reader.os.walk
    real_verify = reader._verify_sealed_members
    real_hash = reader._hash_member

    def observing_walk(*args, **kwargs):
        try:
            for dirpath, dirnames, filenames in real_walk(*args, **kwargs):
                events.append(("yield", dirpath, tuple(dirnames), tuple(filenames)))
                yield dirpath, dirnames, filenames
                events.append(("resumed", dirpath))
        finally:
            events.append(("walker_close",))

    def observing_verify(directory, manifest, *args, **kwargs):
        events.append(("verify_enter",))
        value = real_verify(directory, manifest, *args, **kwargs)
        events.append(("verify_return",))
        return value

    def observing_hash(base, entry, *args, **kwargs):
        events.append(("hash_enter", entry.logical_name))
        value = real_hash(base, entry, *args, **kwargs)
        events.append(("hash_return", entry.logical_name))
        return value

    def check() -> None:
        events.append(("check",))

    with monkeypatch.context() as scoped:
        scoped.setattr(reader.os, "walk", observing_walk)
        scoped.setattr(reader, "_verify_sealed_members", observing_verify)
        scoped.setattr(reader, "_hash_member", observing_hash)
        with reader.open_package(set_dir, expected_manifest_sha256=digest, check=check) as package:
            assert package.manifest.set_id == set_dir.name
    assert events.count(("verify_enter",)) == 1
    assert events.count(("verify_return",)) == 1
    assert events.count(("walker_close",)) == 1
    verify_enter_index = events.index(("verify_enter",))
    verify_return_index = events.index(("verify_return",))
    yield_indices = [index for index, event in enumerate(events) if event[0] == "yield"]
    assert yield_indices
    first_yield_index = yield_indices[0]
    expected_names = [entry.logical_name for entry in built.entries]
    expected_pre_walk_checks = sum(1 + (len(name.split("/")) - 1) for name in expected_names)
    pre_walk_events = events[verify_enter_index + 1 : first_yield_index]
    assert all(event == ("check",) for event in pre_walk_events)
    assert len(pre_walk_events) == expected_pre_walk_checks
    root_yield = events[first_yield_index]
    assert Path(root_yield[1]).resolve() == set_dir.resolve()
    assert root_yield[2]
    assert "manifest.json" in root_yield[3]
    for yield_index in yield_indices:
        yield_event = events[yield_index]
        next_yields = [index for index in yield_indices if index > yield_index]
        resumed_index = next(index for index in range(yield_index + 1, len(events)) if events[index][0] == "resumed")
        assert events[resumed_index][1] == yield_event[1]
        if next_yields:
            assert resumed_index < next_yields[0]
        between = events[yield_index + 1 : resumed_index]
        assert all(event == ("check",) for event in between)
        assert len(between) == 1 + len(yield_event[2]) + len(yield_event[3])
    hash_events = [(index, event) for index, event in enumerate(events) if event[0] in {"hash_enter", "hash_return"}]
    assert [event[0] for _, event in hash_events] == ["hash_enter", "hash_return"] * len(expected_names)
    assert [event[1] for _, event in hash_events] == [name for name in expected_names for _ in range(2)]
    walker_close_index = events.index(("walker_close",))
    first_hash_index = hash_events[0][0]
    assert events[walker_close_index + 1 : first_hash_index] == [("check",), ("check",)]
    for position in range(len(expected_names) - 1):
        previous_return_index = hash_events[2 * position + 1][0]
        next_enter_index = hash_events[2 * (position + 1)][0]
        assert events[previous_return_index + 1 : next_enter_index] == [("check",), ("check",)]
    for position, entry in enumerate(built.entries):
        enter_index = hash_events[2 * position][0]
        return_index = hash_events[2 * position + 1][0]
        internal = events[enter_index + 1 : return_index]
        assert internal
        assert all(event == ("check",) for event in internal)
        chunks = (entry.byte_count + reader._STREAM_CHUNK - 1) // reader._STREAM_CHUNK
        assert len(internal) == 4 + chunks
    assert verify_enter_index < walker_close_index < first_hash_index < hash_events[-1][0] < verify_return_index
    assert _rg1_snapshot(set_dir) == before
    _rg1_assert_removable(set_dir)


@pytest.mark.unit
def test_rg1r1_walk_should_stop_on_second_callback_after_real_root_yield(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    set_dir, built = _build_set(tmp_path, project_ids=(11,), active=(11,))
    digest = _sha(built.to_bytes())
    before = _rg1_snapshot(set_dir)
    failure = _Rg1Stop("rg1r1 synthetic stop on first name callback after root yield")
    events: list[tuple] = []
    real_walk = reader.os.walk
    real_hash = reader._hash_member
    hash_calls: list[str] = []
    state = {
        "root_yielded": False,
        "callbacks_after_root": 0,
        "root_dirnames": (),
        "root_filenames": (),
    }

    def observing_walk(*args, **kwargs):
        try:
            for dirpath, dirnames, filenames in real_walk(*args, **kwargs):
                if not state["root_yielded"]:
                    state["root_yielded"] = True
                    state["root_dirnames"] = tuple(dirnames)
                    state["root_filenames"] = tuple(filenames)
                    events.append(("root_yield", dirpath))
                yield dirpath, dirnames, filenames
        finally:
            events.append(("walker_close",))

    def observing_hash(base, entry, *args, **kwargs):
        hash_calls.append(entry.logical_name)
        return real_hash(base, entry, *args, **kwargs)

    def check() -> None:
        if not state["root_yielded"]:
            return
        state["callbacks_after_root"] += 1
        if state["callbacks_after_root"] == 2:
            events.append(("trigger", state["callbacks_after_root"]))
            raise failure

    monkeypatch.setattr(reader.os, "walk", observing_walk)
    monkeypatch.setattr(reader, "_hash_member", observing_hash)
    with pytest.raises(_Rg1Stop) as error:
        reader.open_package(set_dir, expected_manifest_sha256=digest, check=check)
    assert error.value is failure
    assert state["callbacks_after_root"] == 2
    assert events.count(("trigger", 2)) == 1
    root_yields = [event for event in events if event[0] == "root_yield"]
    assert len(root_yields) == 1
    assert Path(root_yields[0][1]).resolve() == set_dir.resolve()
    assert state["root_dirnames"]
    assert state["root_filenames"]
    assert "manifest.json" in state["root_filenames"]
    assert all((set_dir / name).is_dir() for name in state["root_dirnames"])
    assert all((set_dir / name).is_file() for name in state["root_filenames"])
    assert hash_calls == []
    assert events[-1] == ("walker_close",)
    assert _rg1_snapshot(set_dir) == before
    _rg1_assert_removable(set_dir)


@pytest.mark.parametrize("fault_type", [_Rg1Stop, OSError])
@pytest.mark.unit
def test_rg1r1_guarded_hash_should_stop_after_database_descriptor_before_first_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault_type
) -> None:
    import errno

    set_dir, built = _build_set(tmp_path, project_ids=(11,), active=(11,))
    digest = _sha(built.to_bytes())
    before = _rg1_snapshot(set_dir)
    failure = fault_type("rg1r1 synthetic stop after database descriptor acquisition")
    real_open_member = reader._open_member
    real_read = os.read
    opened_names: list[str] = []
    database_fds: list[int] = []
    member_reads: list[tuple[int, int]] = []
    triggers: list[str] = []

    def observing_open_member(base: Path, logical_name: str) -> int:
        descriptor = real_open_member(base, logical_name)
        opened_names.append(logical_name)
        if logical_name == "database/main.sqlite3":
            database_fds.append(descriptor)
        return descriptor

    def observing_read(descriptor: int, size: int) -> bytes:
        chunk = real_read(descriptor, size)
        if descriptor in database_fds:
            member_reads.append((len(chunk), size))
        return chunk

    def check() -> None:
        if database_fds and not member_reads:
            triggers.append("after-descriptor-before-first-read")
            raise failure

    monkeypatch.setattr(reader, "_open_member", observing_open_member)
    monkeypatch.setattr(os, "read", observing_read)
    with pytest.raises(fault_type) as error:
        reader.open_package(set_dir, expected_manifest_sha256=digest, check=check)
    assert error.value is failure
    assert opened_names == ["database/main.sqlite3"]
    assert len(database_fds) == 1
    assert member_reads == []
    assert triggers == ["after-descriptor-before-first-read"]
    with pytest.raises(OSError) as closed:
        os.fstat(database_fds[0])
    assert closed.value.errno == errno.EBADF
    assert _rg1_snapshot(set_dir) == before
    _rg1_assert_removable(set_dir)


def _rg1r1_phase_observers(
    set_dir: Path, monkeypatch: pytest.MonkeyPatch, phase: str, failure: Exception
) -> tuple[dict, object]:
    from contextlib import contextmanager

    from src.services import system_backup_storage as storage

    real_lease = storage.set_read_lease
    real_parse = reader.manifest_module.parse_manifest
    real_verify = reader._verify_sealed_members
    events: list[str] = []
    triggers: list[str] = []
    busy_codes: list[str] = []
    state: dict[str, object] = {
        "lease_active": False,
        "lease_entries": 0,
        "lease_exits": 0,
        "parsed": False,
        "verify_entered": False,
        "verified": False,
        "triggers": triggers,
        "busy_codes": busy_codes,
        "events": events,
    }

    @contextmanager
    def observing_lease(root: Path, key: str):
        state["lease_entries"] = int(state["lease_entries"]) + 1
        with real_lease(root, key):
            state["lease_active"] = True
            events.append("lease-enter")
            try:
                yield
            finally:
                state["lease_active"] = False
                state["lease_exits"] = int(state["lease_exits"]) + 1
                events.append("lease-exit")

    def observing_parse(blob, *, max_bytes=None):
        value = real_parse(blob, max_bytes=max_bytes)
        state["parsed"] = True
        events.append("parse-done")
        return value

    def observing_verify(directory, manifest, *args, **kwargs):
        state["verify_entered"] = True
        events.append("verify-enter")
        value = real_verify(directory, manifest, *args, **kwargs)
        state["verified"] = True
        events.append("verify-done")
        return value

    def check() -> None:
        if phase == "after-parse":
            matched = state["lease_active"] and state["parsed"] and not state["verify_entered"]
        else:
            matched = state["lease_active"] and state["verified"]
        if not matched:
            return
        with (
            pytest.raises(SystemBackupError) as busy,
            storage.set_removal_lease(set_dir.parent, set_dir.name, timeout=0),
        ):
            pass
        busy_codes.append(busy.value.code)
        triggers.append(phase)
        events.append(f"trigger:{phase}")
        raise failure

    monkeypatch.setattr(storage, "set_read_lease", observing_lease)
    monkeypatch.setattr(reader.manifest_module, "parse_manifest", observing_parse)
    monkeypatch.setattr(reader, "_verify_sealed_members", observing_verify)
    return state, check


@pytest.mark.parametrize("phase", ["after-parse", "after-member-verification"])
@pytest.mark.unit
def test_rg1r1_guarded_open_should_hold_busy_read_lease_at_exact_phase_trigger(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, phase: str
) -> None:
    set_dir, built = _build_set(tmp_path, project_ids=(11,), active=(11,))
    digest = _sha(built.to_bytes())
    before = _rg1_snapshot(set_dir)
    failure = _Rg1Stop(f"rg1r1 synthetic stop at {phase}")
    state, check = _rg1r1_phase_observers(set_dir, monkeypatch, phase, failure)
    with pytest.raises(_Rg1Stop) as error:
        reader.open_package(set_dir, expected_manifest_sha256=digest, check=check)
    assert error.value is failure
    assert state["triggers"] == [phase]
    assert state["busy_codes"] == ["SYSTEM_BACKUP_BUSY"]
    assert state["lease_entries"] == 1
    assert state["lease_exits"] == 1
    assert state["lease_active"] is False
    assert state["parsed"] is True
    if phase == "after-parse":
        assert state["verify_entered"] is False
        assert state["verified"] is False
        assert state["events"] == ["lease-enter", "parse-done", "trigger:after-parse", "lease-exit"]
    else:
        assert state["verify_entered"] is True
        assert state["verified"] is True
        assert state["events"] == [
            "lease-enter",
            "parse-done",
            "verify-enter",
            "verify-done",
            "trigger:after-member-verification",
            "lease-exit",
        ]
    assert _rg1_snapshot(set_dir) == before
    _rg1_assert_removable(set_dir)


@pytest.mark.parametrize("mode", ["default", "noop"])
@pytest.mark.parametrize(
    "scenario",
    ["tampered-only", "tampered-plus-undeclared", "tampered-plus-missing-later"],
)
@pytest.mark.unit
def test_rg1r1_hash_failure_should_precede_undeclared_or_later_missing_member(
    tmp_path: Path, mode: str, scenario: str
) -> None:
    set_dir, built = _build_set(tmp_path, project_ids=(11,), active=(11,))
    digest = _sha(built.to_bytes())
    assert built.entries[0].logical_name == built.database_entry
    assert built.database_entry == "database/main.sqlite3"
    later_entry = built.entries[1]
    assert later_entry.logical_name != built.database_entry
    later_path = set_dir / later_entry.logical_name
    assert later_path.is_file()
    database = set_dir / built.database_entry
    data = bytearray(database.read_bytes())
    data[-1] ^= 0xFF
    database.write_bytes(bytes(data))
    if scenario == "tampered-plus-undeclared":
        (set_dir / "records" / "undeclared-rg1r1.json").write_bytes(b"{}")
    elif scenario == "tampered-plus-missing-later":
        later_path.unlink()
    else:
        assert scenario == "tampered-only"
    after_mutation = _rg1_snapshot(set_dir)
    if mode == "default":
        with pytest.raises(SystemBackupError) as error:
            reader.open_package(set_dir, expected_manifest_sha256=digest)
    else:
        with pytest.raises(SystemBackupError) as error:
            reader.open_package(set_dir, expected_manifest_sha256=digest, check=lambda: None)
    assert error.value.code == "SYSTEM_BACKUP_INTEGRITY_FAILED"
    assert error.value.status == 422
    assert error.value.status_code == 422
    assert error.value.detail == "备份包缺失或校验失败"
    assert _rg1_snapshot(set_dir) == after_mutation
    _rg1_assert_removable(set_dir)


@pytest.mark.unit
def test_rg1r1_entry_callback_should_refuse_malformed_digest_before_existing_set_work(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    set_dir, _built = _build_set(tmp_path, project_ids=(11,), active=(11,))
    before = _rg1_snapshot(set_dir)
    sentinel = _Rg1Stop("rg1r1 synthetic malformed-digest refusal")
    calls: list[str] = []
    real_lstat = os.lstat
    real_abspath = os.path.abspath
    real_lease = reader.storage.set_read_lease

    def observing_lstat(*args, **kwargs):
        calls.append("lstat")
        return real_lstat(*args, **kwargs)

    def observing_abspath(*args, **kwargs):
        calls.append("abspath")
        return real_abspath(*args, **kwargs)

    def observing_lease(*args, **kwargs):
        calls.append("lease")
        return real_lease(*args, **kwargs)

    def check() -> None:
        calls.append("check")
        raise sentinel

    monkeypatch.setattr(os, "lstat", observing_lstat)
    monkeypatch.setattr(os.path, "abspath", observing_abspath)
    monkeypatch.setattr(reader.storage, "set_read_lease", observing_lease)
    with pytest.raises(_Rg1Stop) as error:
        reader.open_package(set_dir, expected_manifest_sha256="invalid", check=check)
    assert error.value is sentinel
    assert type(error.value) is _Rg1Stop
    assert calls == ["check"]
    assert _rg1_snapshot(set_dir) == before
    _rg1_assert_removable(set_dir)


@pytest.mark.unit
def test_rg1r1_default_hash_member_hook_should_receive_two_positional_args_and_delegate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    set_dir, built = _build_set(tmp_path, project_ids=(11,), active=(11,))
    digest = _sha(built.to_bytes())
    before = _rg1_snapshot(set_dir)
    real_hash = reader._hash_member
    calls: list[tuple] = []

    def observing_hash(*args, **kwargs):
        calls.append((args, kwargs))
        return real_hash(*args, **kwargs)

    monkeypatch.setattr(reader, "_hash_member", observing_hash)
    with reader.open_package(set_dir, expected_manifest_sha256=digest) as package:
        assert package.manifest.set_id == set_dir.name
    expected_names = [entry.logical_name for entry in built.entries]
    assert len(calls) == len(expected_names)
    assert all(len(args) == 2 and kwargs == {} for args, kwargs in calls)
    assert [args[1].logical_name for args, _ in calls] == expected_names
    for args, _ in calls:
        assert Path(args[0]).resolve() == set_dir.resolve()
        assert isinstance(args[1], manifest_module.ManifestEntry)
    assert _rg1_snapshot(set_dir) == before
    _rg1_assert_removable(set_dir)


@pytest.mark.unit
def test_rg1r1_guarded_hash_wrapper_should_observe_closed_database_fd_after_eof(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import errno

    set_dir, built = _build_set(tmp_path, project_ids=(11,), active=(11,))
    digest = _sha(built.to_bytes())
    before = _rg1_snapshot(set_dir)
    failure = _Rg1Stop("rg1r1 synthetic stop after database hash EOF before return")
    real_hash = reader._hash_member
    real_open_member = reader._open_member
    real_read = os.read
    database_fds: list[int] = []
    database_reads: list[tuple[int, int]] = []
    observations: list[tuple] = []

    def observing_open_member(base: Path, logical_name: str) -> int:
        descriptor = real_open_member(base, logical_name)
        if logical_name == built.database_entry:
            database_fds.append(descriptor)
        return descriptor

    def observing_read(descriptor: int, size: int) -> bytes:
        chunk = real_read(descriptor, size)
        if descriptor in database_fds:
            database_reads.append((len(chunk), size))
        return chunk

    def observing_hash(base, entry, *args, **kwargs):
        value = real_hash(base, entry, *args, **kwargs)
        if entry.logical_name == built.database_entry:
            try:
                os.fstat(database_fds[0])
            except OSError as exc:
                observations.append(("closed", exc.errno))
            else:
                observations.append(("open", None))
            observations.append(("eof", database_reads[-1] if database_reads else None))
            raise failure
        return value

    monkeypatch.setattr(reader, "_open_member", observing_open_member)
    monkeypatch.setattr(os, "read", observing_read)
    monkeypatch.setattr(reader, "_hash_member", observing_hash)
    with pytest.raises(_Rg1Stop) as error:
        reader.open_package(set_dir, expected_manifest_sha256=digest, check=lambda: None)
    assert error.value is failure
    assert database_fds
    assert database_reads and database_reads[-1][0] == 0
    assert observations == [("closed", errno.EBADF), ("eof", (0, reader._STREAM_CHUNK))]
    assert _rg1_snapshot(set_dir) == before
    _rg1_assert_removable(set_dir)
