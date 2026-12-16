"""C7A manifest: canonical closed format, strict path/link/case rules, bounded bytes, verify."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import pytest

from src.services import system_backup_manifest as manifest
from src.services.system_backup_errors import SystemBackupError


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _entry(name: str, data: bytes) -> manifest.ManifestEntry:
    return manifest.ManifestEntry(logical_name=name, byte_count=len(data), sha256=_sha(data))


def _provenance(**over) -> manifest.Provenance:
    fields = dict(
        installation_id="install-1",
        renderer_version="frozen-word-v1",
        actor_kind="manual",
        actor_user_id=1,
        actor_username="admin",
        auth_version=3,
        schedule_local_date=None,
        schedule_time=None,
        schedule_zone=None,
        schedule_offset_minutes=None,
        capture_started_at="2026-12-13T02:00:00Z",
        source_database_sha256="5" * 64,
        source_database_bytes=900,
        projects=(),
    )
    fields.update(over)
    return manifest.Provenance(**fields)


def _system_provenance(**over) -> manifest.Provenance:
    fields = dict(
        actor_kind="system",
        actor_user_id=None,
        actor_username=None,
        auth_version=None,
        schedule_local_date="2026-12-13",
        schedule_time="02:00",
        schedule_zone="CST",
        schedule_offset_minutes=480,
    )
    fields.update(over)
    return _provenance(**fields)


def _base_manifest(**over) -> manifest.BackupManifest:
    fields = dict(
        set_id="0" * 32,
        run_id="1" * 32,
        origin="manual",
        captured_at="2026-12-13T02:00:00Z",
        completed_at="2026-12-13T02:05:00Z",
        app_version="test",
        schema_fingerprint="2" * 64,
        database_entry="database/main.sqlite3",
        database_sha256="3" * 64,
        database_bytes=1024,
        entries=(_entry("database/main.sqlite3", b"x" * 1024),),
        records=(),
        provenance=_provenance(),
    )
    fields.update(over)
    return manifest.BackupManifest(**fields)


# --- canonical build/parse -------------------------------------------------


def test_round_trip_is_canonical_and_stable() -> None:
    built = _base_manifest()
    blob = built.to_bytes()
    parsed = manifest.parse_manifest(blob)
    assert parsed == built
    assert parsed.to_bytes() == blob  # deterministic canonical encoding


def test_format_version_exposed() -> None:
    assert manifest.MANIFEST_FORMAT == "system-full-v1"
    blob = _base_manifest().to_bytes()
    assert json.loads(blob)["format"] == "system-full-v1"


def test_parse_rejects_unknown_keys() -> None:
    payload = json.loads(_base_manifest().to_bytes())
    payload["surprise"] = 1
    with pytest.raises(SystemBackupError):
        manifest.parse_manifest(json.dumps(payload).encode())


def test_parse_rejects_wrong_format() -> None:
    payload = json.loads(_base_manifest().to_bytes())
    payload["format"] = "system-full-v0"
    with pytest.raises(SystemBackupError):
        manifest.parse_manifest(json.dumps(payload).encode())


def test_parse_rejects_malformed_json() -> None:
    with pytest.raises(SystemBackupError):
        manifest.parse_manifest(b"{not json")


def test_parse_rejects_oversize_manifest() -> None:
    blob = _base_manifest().to_bytes()
    with pytest.raises(SystemBackupError):
        manifest.parse_manifest(blob, max_bytes=len(blob) - 1)


# --- logical names / aliases / links --------------------------------------


@pytest.mark.parametrize(
    "name",
    [
        "../escape",
        "/abs/path",
        "a/../../b",
        "back\\slash",
        "",
        "a//b",
        "./x",
        "x/",
    ],
)
def test_reject_bad_logical_names(name: str) -> None:
    with pytest.raises(SystemBackupError):
        manifest.validate_logical_name(name)


def test_reject_overlong_member_name() -> None:
    with pytest.raises(SystemBackupError):
        manifest.validate_logical_name("a" * 257)


def test_accept_fixed_namespace_names() -> None:
    for name in (
        "database/main.sqlite3",
        "history/objects/" + "a" * 32 + "/ecrf.docx",
        "logos/" + "b" * 32 + ".png",
        "records/" + "c" * 32 + ".json",
    ):
        assert manifest.validate_logical_name(name) == name


def test_reject_duplicate_entries() -> None:
    dup = (_entry("database/main.sqlite3", b"x" * 1024), _entry("database/main.sqlite3", b"x" * 1024))
    with pytest.raises(SystemBackupError):
        manifest.build_manifest(
            set_id="0" * 32,
            run_id="1" * 32,
            origin="manual",
            captured_at="2026-12-13T02:00:00Z",
            completed_at="2026-12-13T02:05:00Z",
            app_version="test",
            schema_fingerprint="2" * 64,
            database_entry="database/main.sqlite3",
            database_sha256="3" * 64,
            database_bytes=1024,
            entries=dup,
            records=(),
            provenance=_provenance(),
        )


def test_reject_case_colliding_entries() -> None:
    entries = (_entry("logos/a.png", b"x"), _entry("logos/A.png", b"y"))
    with pytest.raises(SystemBackupError):
        manifest.build_manifest(
            set_id="0" * 32,
            run_id="1" * 32,
            origin="manual",
            captured_at="2026-12-13T02:00:00Z",
            completed_at="2026-12-13T02:05:00Z",
            app_version="test",
            schema_fingerprint="2" * 64,
            database_entry="logos/a.png",
            database_sha256=_sha(b"x"),
            database_bytes=1,
            entries=entries,
            records=(),
            provenance=_provenance(),
        )


def test_database_entry_must_be_present() -> None:
    with pytest.raises(SystemBackupError):
        _base_manifest(database_entry="database/missing.sqlite3")


def test_require_fixed_format_fields() -> None:
    with pytest.raises(SystemBackupError):
        _base_manifest(origin="bogus")


# --- member verification against a real tree ------------------------------


def _materialize(root: Path, entries) -> None:
    for entry in entries:
        path = root / entry.logical_name
        path.parent.mkdir(parents=True, exist_ok=True)
        data = b"payload"
        # caller passes real bytes matching the entry in these tests
        path.write_bytes(data)


def test_verify_members_accepts_matching_tree(tmp_path: Path) -> None:
    data = b"payload"
    entries = (_entry("database/main.sqlite3", data),)
    for entry in entries:
        (tmp_path / entry.logical_name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / entry.logical_name).write_bytes(data)
    built = _base_manifest(entries=entries, database_bytes=len(data), database_sha256=_sha(data))
    manifest.verify_members(tmp_path, built)


def test_verify_members_rejects_missing(tmp_path: Path) -> None:
    built = _base_manifest()
    with pytest.raises(SystemBackupError):
        manifest.verify_members(tmp_path, built)


def test_verify_members_rejects_hash_mismatch(tmp_path: Path) -> None:
    data = b"payload"
    entries = (_entry("database/main.sqlite3", data),)
    (tmp_path / "database").mkdir()
    (tmp_path / "database/main.sqlite3").write_bytes(b"different!")
    built = _base_manifest(entries=entries, database_bytes=len(data), database_sha256=_sha(data))
    with pytest.raises(SystemBackupError):
        manifest.verify_members(tmp_path, built)


def test_verify_members_rejects_symlink(tmp_path: Path) -> None:
    data = b"payload"
    entries = (_entry("database/main.sqlite3", data),)
    (tmp_path / "database").mkdir()
    outside = tmp_path / "outside.bin"
    outside.write_bytes(data)
    (tmp_path / "database/main.sqlite3").symlink_to(outside)
    built = _base_manifest(entries=entries, database_bytes=len(data), database_sha256=_sha(data))
    with pytest.raises(SystemBackupError):
        manifest.verify_members(tmp_path, built)


def test_verify_members_rejects_hardlink(tmp_path: Path) -> None:
    data = b"payload"
    entries = (_entry("database/main.sqlite3", data),)
    (tmp_path / "database").mkdir()
    outside = tmp_path / "outside.bin"
    outside.write_bytes(data)
    os.link(outside, tmp_path / "database/main.sqlite3")
    built = _base_manifest(entries=entries, database_bytes=len(data), database_sha256=_sha(data))
    with pytest.raises(SystemBackupError):
        manifest.verify_members(tmp_path, built)


def test_verify_members_rejects_unexpected_member(tmp_path: Path) -> None:
    data = b"payload"
    entries = (_entry("database/main.sqlite3", data),)
    (tmp_path / "database").mkdir()
    (tmp_path / "database/main.sqlite3").write_bytes(data)
    (tmp_path / "database/extra.bin").write_bytes(b"surprise")
    built = _base_manifest(entries=entries, database_bytes=len(data), database_sha256=_sha(data))
    with pytest.raises(SystemBackupError):
        manifest.verify_members(tmp_path, built)


# --- F2: closed capture provenance contract -------------------------------


def test_provenance_round_trips_canonical() -> None:
    built = _base_manifest()
    parsed = manifest.parse_manifest(built.to_bytes())
    assert parsed.provenance == built.provenance
    assert parsed.provenance.installation_id == "install-1"
    assert parsed.provenance.renderer_version == "frozen-word-v1"


def test_provenance_distinguishes_source_and_final_db_identity() -> None:
    built = _base_manifest()
    assert built.provenance.source_database_sha256 == "5" * 64
    assert built.database_sha256 == "3" * 64
    assert built.provenance.source_database_sha256 != built.database_sha256


def test_system_provenance_records_schedule_and_no_account() -> None:
    built = _base_manifest(origin="scheduled", provenance=_system_provenance())
    parsed = manifest.parse_manifest(built.to_bytes())
    assert parsed.provenance.actor_kind == "system"
    assert parsed.provenance.actor_user_id is None
    assert parsed.provenance.schedule_local_date == "2026-12-13"
    assert parsed.provenance.schedule_offset_minutes == 480


def test_zero_active_and_recycled_projects_are_representable() -> None:
    projects = (
        manifest.ProjectProvenance(project_id=1, deleted=False, incarnation="a" * 32, records_count=2),
        manifest.ProjectProvenance(project_id=2, deleted=True, incarnation="b" * 32, records_count=0),
    )
    built = _base_manifest(provenance=_provenance(projects=projects))
    parsed = manifest.parse_manifest(built.to_bytes())
    assert [p.deleted for p in parsed.provenance.projects] == [False, True]
    empty = _base_manifest(provenance=_provenance(projects=()))
    assert manifest.parse_manifest(empty.to_bytes()).provenance.projects == ()


def test_parse_rejects_missing_provenance() -> None:
    payload = json.loads(_base_manifest().to_bytes())
    del payload["provenance"]
    with pytest.raises(SystemBackupError):
        manifest.parse_manifest(json.dumps(payload).encode())


def test_parse_rejects_unknown_provenance_key() -> None:
    payload = json.loads(_base_manifest().to_bytes())
    payload["provenance"]["extra"] = 1
    with pytest.raises(SystemBackupError):
        manifest.parse_manifest(json.dumps(payload).encode())


def test_parse_rejects_missing_inner_provenance_key() -> None:
    payload = json.loads(_base_manifest().to_bytes())
    del payload["provenance"]["actor"]["username"]
    with pytest.raises(SystemBackupError):
        manifest.parse_manifest(json.dumps(payload).encode())


def test_system_actor_cannot_bind_real_account() -> None:
    with pytest.raises(SystemBackupError):
        _base_manifest(origin="scheduled", provenance=_system_provenance(actor_user_id=1))


def test_manual_actor_requires_identity() -> None:
    with pytest.raises(SystemBackupError):
        _base_manifest(provenance=_provenance(actor_username=None))
    with pytest.raises(SystemBackupError):
        _base_manifest(provenance=_provenance(actor_user_id=0))


def test_actor_kind_must_match_origin() -> None:
    with pytest.raises(SystemBackupError):
        _base_manifest(origin="manual", provenance=_system_provenance())
    with pytest.raises(SystemBackupError):
        _base_manifest(origin="scheduled", provenance=_provenance())


def test_system_must_declare_schedule_provenance() -> None:
    with pytest.raises(SystemBackupError):
        _base_manifest(origin="scheduled", provenance=_system_provenance(schedule_local_date=None))


def test_manual_must_not_claim_schedule_provenance() -> None:
    with pytest.raises(SystemBackupError):
        _base_manifest(provenance=_provenance(schedule_local_date="2026-12-13"))


def test_duplicate_project_lifecycle_rejected() -> None:
    dup = (
        manifest.ProjectProvenance(project_id=1, deleted=False, incarnation="a" * 32, records_count=1),
        manifest.ProjectProvenance(project_id=1, deleted=True, incarnation="b" * 32, records_count=0),
    )
    with pytest.raises(SystemBackupError):
        _base_manifest(provenance=_provenance(projects=dup))


def test_invalid_project_incarnation_rejected() -> None:
    bad = (manifest.ProjectProvenance(project_id=1, deleted=False, incarnation="short", records_count=1),)
    with pytest.raises(SystemBackupError):
        _base_manifest(provenance=_provenance(projects=bad))


def test_oversized_identifier_without_truncation_rejected() -> None:
    with pytest.raises(SystemBackupError):
        _base_manifest(provenance=_provenance(installation_id="i" * 129))


# --- additional closed validation and member verification boundaries -------


def test_reject_unknown_member_namespace() -> None:
    with pytest.raises(SystemBackupError):
        manifest.validate_logical_name("other/file.bin")


@pytest.mark.parametrize(
    "bad_entry",
    [
        manifest.ManifestEntry(logical_name="database/main.sqlite3", byte_count=-1, sha256="a" * 64),
        manifest.ManifestEntry(logical_name="database/main.sqlite3", byte_count=1, sha256="short"),
        manifest.ManifestEntry(logical_name="database/main.sqlite3", byte_count=True, sha256="a" * 64),
    ],
)
def test_reject_invalid_manifest_entry_values(bad_entry: manifest.ManifestEntry) -> None:
    with pytest.raises(SystemBackupError):
        _base_manifest(entries=(bad_entry,))


def test_reject_non_entry_in_entries_and_non_provenance_objects() -> None:
    with pytest.raises(SystemBackupError):
        _base_manifest(entries=("database/main.sqlite3",))
    with pytest.raises(SystemBackupError):
        _base_manifest(provenance="not-provenance")


@pytest.mark.parametrize(
    "bad_record",
    [
        manifest.RecordDescriptor(
            record_id="a" * 32, project_id=1, sidecar_name="history/x.json", sidecar_sha256="b" * 64, sidecar_bytes=1
        ),
        manifest.RecordDescriptor(
            record_id="a" * 32, project_id=0, sidecar_name="records/x.json", sidecar_sha256="b" * 64, sidecar_bytes=1
        ),
        manifest.RecordDescriptor(
            record_id="a" * 32, project_id=1, sidecar_name="records/x.json", sidecar_sha256="b" * 64, sidecar_bytes=-1
        ),
    ],
)
def test_reject_invalid_record_descriptor_namespace_or_bounds(bad_record: manifest.RecordDescriptor) -> None:
    with pytest.raises(SystemBackupError):
        _base_manifest(records=(bad_record,))


def test_reject_non_record_descriptor_and_case_collision_in_entries() -> None:
    with pytest.raises(SystemBackupError):
        _base_manifest(records=("record",))
    entries = (
        _entry("database/main.sqlite3", b"x"),
        _entry("database/MAIN.sqlite3", b"y"),
    )
    with pytest.raises(SystemBackupError):
        _base_manifest(entries=entries)


def test_reject_bad_provenance_fields() -> None:
    for over in (
        {"renderer_version": "x" * 129},
        {"capture_started_at": " bad "},
        {"source_database_sha256": "Z" * 64},
        {"source_database_bytes": -1},
        {"actor_kind": "robot"},
        {"auth_version": -1},
    ):
        with pytest.raises(SystemBackupError):
            _base_manifest(provenance=_provenance(**over))


def test_reject_bad_system_schedule_offset() -> None:
    with pytest.raises(SystemBackupError):
        _base_manifest(origin="scheduled", provenance=_system_provenance(schedule_offset_minutes=24 * 60 + 1))
    with pytest.raises(SystemBackupError):
        _base_manifest(origin="scheduled", provenance=_system_provenance(schedule_offset_minutes=True))


@pytest.mark.parametrize(
    "bad_project",
    [
        "project",
        manifest.ProjectProvenance(project_id=0, deleted=False, incarnation="a" * 32, records_count=0),
        manifest.ProjectProvenance(project_id=1, deleted=1, incarnation="a" * 32, records_count=0),
        manifest.ProjectProvenance(project_id=1, deleted=False, incarnation="a" * 32, records_count=-1),
    ],
)
def test_reject_invalid_project_provenance_types_and_values(bad_project) -> None:
    with pytest.raises(SystemBackupError):
        _base_manifest(provenance=_provenance(projects=(bad_project,)))


def test_parse_requires_bytes_and_mapping_payload() -> None:
    with pytest.raises(SystemBackupError):
        manifest.parse_manifest("not-bytes")  # type: ignore[arg-type]
    with pytest.raises(SystemBackupError):
        manifest.parse_manifest(b"[]")


def test_parse_rejects_bad_database_mapping_and_entry_types() -> None:
    payload = json.loads(_base_manifest().to_bytes())
    payload["database"] = {"logical_name": "database/main.sqlite3"}
    with pytest.raises(SystemBackupError):
        manifest.parse_manifest(json.dumps(payload).encode())

    payload = json.loads(_base_manifest().to_bytes())
    payload["entries"] = ["not-a-mapping"]
    with pytest.raises(SystemBackupError):
        manifest.parse_manifest(json.dumps(payload).encode())

    payload = json.loads(_base_manifest().to_bytes())
    payload["provenance"]["projects"] = "not-a-list"
    with pytest.raises(SystemBackupError):
        manifest.parse_manifest(json.dumps(payload).encode())


def test_verify_members_wraps_missing_file_open_error(tmp_path: Path) -> None:
    data = b"payload"
    entries = (_entry("database/main.sqlite3", data),)
    built = _base_manifest(entries=entries, database_bytes=len(data), database_sha256=_sha(data))
    (tmp_path / "database").mkdir()
    # The declared path is a dangling symlink: os.open raises FileNotFoundError.
    (tmp_path / "database/main.sqlite3").symlink_to(tmp_path / "absent.bin")
    with pytest.raises(SystemBackupError):
        manifest.verify_members(tmp_path, built)


def test_verify_members_rejects_same_size_hash_and_stream_size_drift(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = b"payload"
    other = b"different"[: len(data)]
    altered = (tmp_path / "hash").resolve()
    altered.mkdir()
    (altered / "database").mkdir()
    (altered / "database/main.sqlite3").write_bytes(other)
    built = _base_manifest(
        entries=(_entry("database/main.sqlite3", data),), database_bytes=len(data), database_sha256=_sha(data)
    )
    with pytest.raises(SystemBackupError):
        manifest.verify_members(altered, built)

    # Simulate a file growing between the descriptor stat and the final stream check.
    grown = (tmp_path / "grow").resolve()
    grown.mkdir()
    (grown / "database").mkdir()
    (grown / "database/main.sqlite3").write_bytes(data)
    real_fdopen = manifest.os.fdopen

    class Growing:
        def __init__(self, inner):
            self._inner = inner

        def __enter__(self):
            self._inner.__enter__()
            return self

        def __exit__(self, *exc):
            return self._inner.__exit__(*exc)

        def read(self, *args):
            return self._inner.read(*args)

        def fileno(self):
            return self._inner.fileno()

    def fdopen(*args, **kwargs):
        stream = real_fdopen(*args, **kwargs)

        class _St:
            pass

        fake = real_fstat(stream.fileno())

        class _After:
            def __init__(self):
                self.st_size = fake.st_size + 1

        monkeypatch.setattr(manifest.os, "fstat", lambda fd: _After() if fd == stream.fileno() else real_fstat(fd))
        return stream

    real_fstat = manifest.os.fstat
    monkeypatch.setattr(manifest.os, "fdopen", fdopen)
    try:
        with pytest.raises(SystemBackupError):
            manifest.verify_members(grown, built)
    finally:
        monkeypatch.setattr(manifest.os, "fstat", real_fstat)
