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
