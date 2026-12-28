"""Synthetic filesystems and databases for C8 storage/protection/switch tests.

Only explicit temporary ``AppConfig`` roots and synthetic credentials/data are used;
no real config, database, credentials, services or paths are touched.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine

from src.config import AppConfig, DatabaseConfig, StorageConfig
from src.models import Base
from src.services import system_backup_manifest as manifest_module
from src.services import system_backup_storage as backup_storage
from src.services.design_baseline_state_service import initialize_design_baselines
from src.services.design_quick_state_service import initialize_design_quick_history
from src.services.design_revision_service import initialize_design_state

PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"synthetic-logo-bytes"
DOCX_ECRF = b"synthetic-ecrf-docx-bytes"
DOCX_ACRF = b"synthetic-acrf-docx-bytes"


@dataclass(frozen=True)
class BusinessFixture:
    config: AppConfig
    db_path: Path
    project_ids: tuple[int, ...]
    logo_name: str
    org_logo_name: str
    history_key: str
    baseline_id: str
    logo_bytes: bytes
    org_logo_bytes: bytes
    ecrf_bytes: bytes
    acrf_bytes: bytes
    history_logo_bytes: bytes | None


def make_config(root: Path, *, db_name: str = "crf_editor.db") -> AppConfig:
    root.mkdir(parents=True, exist_ok=True)
    os.chmod(root, 0o700)
    return AppConfig(
        database=DatabaseConfig(path=str(root / "data" / db_name)),
        storage=StorageConfig(
            upload_path=str(root / "uploads"),
            design_history_path=str(root / "design_history"),
            system_backup_path=str(root / "system_backups"),
        ),
    )


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _write_private(path: Path, data: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)
    path.write_bytes(data)
    os.chmod(path, 0o600)
    return path


def create_schema_database(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)
    engine = create_engine(f"sqlite:///{path}")
    try:
        Base.metadata.create_all(engine)
        initialize_design_state(engine)
        initialize_design_baselines(engine)
        initialize_design_quick_history(engine)
    finally:
        engine.dispose()
    os.chmod(path, 0o600)


def seed_business_database(
    config: AppConfig,
    *,
    project_revisions: dict[int, int] | None = None,
    project_incarnations: dict[int, str] | None = None,
    include_logo: bool = True,
    include_org_logo: bool = True,
    include_history: bool = True,
    include_agent: bool = True,
    target_admin: bool = True,
    extra_logo_file: bytes | None = None,
) -> BusinessFixture:
    db_path = Path(config.db_path)
    create_schema_database(db_path)
    upload = Path(config.upload_path)
    history = Path(config.design_history_path)
    (upload / "logos").mkdir(parents=True, exist_ok=True)
    (upload / "organization-logos").mkdir(parents=True, exist_ok=True)
    (history / "objects").mkdir(parents=True, exist_ok=True)
    for directory in (upload, upload / "logos", upload / "organization-logos", history, history / "objects"):
        os.chmod(directory, 0o700)
    revisions = project_revisions or {1: 5}
    incarnations = project_incarnations or {pid: f"{pid:x}" * 32 for pid in revisions}
    logo_name = "logo-a.png"
    org_logo_name = "org-a.png"
    history_key = "a1" * 16
    baseline_id = "b2" * 16
    logo_bytes = PNG_BYTES + b"-project"
    org_logo_bytes = PNG_BYTES + b"-org"
    history_logo_bytes = PNG_BYTES + b"-history" if include_history else None
    if include_logo:
        _write_private(upload / "logos" / logo_name, logo_bytes)
    else:
        logo_bytes = b""
    if include_org_logo:
        _write_private(upload / "organization-logos" / org_logo_name, org_logo_bytes)
    else:
        org_logo_bytes = b""
    if extra_logo_file is not None:
        _write_private(upload / "logos" / "orphan-extra.png", extra_logo_file)
    ecrf_bytes = DOCX_ECRF
    acrf_bytes = DOCX_ACRF
    if include_history:
        object_dir = history / "objects" / history_key
        object_dir.mkdir(parents=True, exist_ok=True)
        os.chmod(object_dir, 0o700)
        _write_private(object_dir / "ecrf.docx", ecrf_bytes)
        _write_private(object_dir / "acrf.docx", acrf_bytes)
        _write_private(object_dir / "logo.bitmap", history_logo_bytes or b"")
    connection = sqlite3.connect(str(db_path), isolation_level=None)
    connection.execute("PRAGMA foreign_keys = OFF")
    try:
        connection.execute(
            "INSERT INTO user(id,username,hashed_password,is_admin,auth_version) VALUES(1,'admin','synthetic-hash-admin',1,7)"
        )
        if target_admin:
            connection.execute(
                "INSERT INTO user(id,username,hashed_password,is_admin,auth_version) VALUES(2,'backup-admin','synthetic-hash-backup',1,3)"
            )
        for pid, revision in revisions.items():
            deleted = "2026-01-01 00:00:00" if pid == max(revisions) and len(revisions) > 1 else None
            connection.execute(
                "INSERT INTO project(id,name,version,created_at,owner_id,company_logo_path,deleted_at)"
                " VALUES(?,?,?,?,?,?,?)",
                (pid, f"Project {pid}", "1.0", "2026-01-01 00:00:00", 1, logo_name if include_logo else None, deleted),
            )
            connection.execute(
                "UPDATE project_design_state SET incarnation=?, revision=? WHERE project_id=?",
                (incarnations[pid], revision, pid),
            )
        if include_org_logo:
            connection.execute(
                "INSERT INTO organization_preset(id,name,data_management_unit,logo_path) VALUES(1,'Org','Unit',?)",
                (org_logo_name,),
            )
        if include_history:
            connection.execute(
                "INSERT INTO design_baseline_artifact(baseline_id,kind,relative_name,byte_count,sha256)"
                " VALUES(?,?,?,?,?)",
                (baseline_id, "ecrf", "ecrf.docx", len(ecrf_bytes), _sha(ecrf_bytes)),
            )
            connection.execute(
                "INSERT INTO design_baseline_artifact(baseline_id,kind,relative_name,byte_count,sha256)"
                " VALUES(?,?,?,?,?)",
                (baseline_id, "acrf", "acrf.docx", len(acrf_bytes), _sha(acrf_bytes)),
            )
            connection.execute(
                "INSERT INTO design_baseline(id,project_id,creator_user_id,creator_name,created_at,label,remark,"
                "source_revision,snapshot_schema,snapshot_json,content_hash,layout_json,layout_hash,asset_hash,"
                "storage_key,app_version,render_version,kind,origin,storage_source,status)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    baseline_id,
                    min(revisions),
                    1,
                    "admin",
                    "2026-01-01 00:00:00",
                    "label",
                    "",
                    "rev",
                    1,
                    "{}",
                    "c" * 64,
                    "{}",
                    "d" * 64,
                    _sha(history_logo_bytes) if history_logo_bytes is not None else None,
                    history_key,
                    "test",
                    "test",
                    "formal_pair",
                    "manual",
                    "live_history",
                    "complete",
                ),
            )
        if include_agent:
            connection.execute(
                "INSERT INTO agent_credential(id,project_id,owner_id,name,token_hash,permission,auth_version,"
                "expires_at,revoked,created_at) VALUES(1,?,1,'agent-a',?,'read_write',7,'2099-01-01 00:00:00',0,"
                "'2026-01-01 00:00:00')",
                (min(revisions), "e" * 64),
            )
            connection.execute(
                "INSERT INTO agent_operation(id,credential_id,project_id,request_id,tool_name,input_digest,status,"
                "result_json,created_at,updated_at) VALUES(1,1,?, 'req-1','get_project',?,'done',?,"
                "'2026-01-01 00:00:00','2026-01-01 00:00:00')",
                (min(revisions), "f" * 64, '{"ok":true}'),
            )
        connection.execute("PRAGMA foreign_keys = ON")
    finally:
        connection.close()
    return BusinessFixture(
        config=config,
        db_path=db_path,
        project_ids=tuple(sorted(revisions)),
        logo_name=logo_name,
        org_logo_name=org_logo_name,
        history_key=history_key,
        baseline_id=baseline_id,
        logo_bytes=logo_bytes,
        org_logo_bytes=org_logo_bytes,
        ecrf_bytes=ecrf_bytes,
        acrf_bytes=acrf_bytes,
        history_logo_bytes=history_logo_bytes,
    )


def read_sqlite(path: Path, query: str, params: tuple[Any, ...] = ()) -> list[sqlite3.Row]:
    connection = sqlite3.connect(str(path))
    connection.row_factory = sqlite3.Row
    try:
        return connection.execute(query, params).fetchall()
    finally:
        connection.close()


def exec_sqlite(path: Path, statements: list[tuple[str, tuple[Any, ...]]]) -> None:
    connection = sqlite3.connect(str(path), isolation_level=None)
    try:
        connection.execute("PRAGMA foreign_keys = OFF")
        for statement, params in statements:
            connection.execute(statement, params)
    finally:
        connection.close()


def config_schema_fingerprint(path: Path) -> str:
    connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        rows = connection.execute("SELECT type,name,tbl_name,sql FROM sqlite_master ORDER BY type,name").fetchall()
    finally:
        connection.close()
    payload = json.dumps(rows, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def configured_installation_id(config: AppConfig) -> str:
    return hashlib.sha256(os.path.abspath(config.system_backup_root).encode("utf-8")).hexdigest()[:32]


def app_version() -> str:
    root = Path(__file__).resolve().parents[2]
    return json.loads((root / "frontend" / "package.json").read_text(encoding="utf-8"))["version"]


def entry_for(logical_name: str, data: bytes) -> manifest_module.ManifestEntry:
    return manifest_module.ManifestEntry(logical_name=logical_name, byte_count=len(data), sha256=_sha(data))


def write_sealed_full_set(
    config: AppConfig,
    source: BusinessFixture,
    *,
    set_id: str,
    run_id: str | None = None,
    usable: bool = True,
    register: bool = True,
    app_version_override: str | None = None,
    schema_fingerprint_override: str | None = None,
    installation_id_override: str | None = None,
    extra_entries: list[tuple[str, bytes]] | None = None,
    mutate_files: dict[str, bytes] | None = None,
) -> Path:
    root = backup_storage.backup_root(config)
    directory = root / "sets" / set_id
    directory.mkdir(parents=True, exist_ok=False)
    os.chmod(directory, 0o700)
    db_bytes = source.db_path.read_bytes()
    entries_data: dict[str, bytes] = {"database/main.sqlite3": db_bytes}
    if source.logo_bytes:
        entries_data[f"logos/{source.logo_name}"] = source.logo_bytes
    if source.org_logo_bytes:
        entries_data[f"organization-logos/{source.org_logo_name}"] = source.org_logo_bytes
    if source.history_logo_bytes is not None:
        entries_data[f"history/objects/{source.history_key}/ecrf.docx"] = source.ecrf_bytes
        entries_data[f"history/objects/{source.history_key}/acrf.docx"] = source.acrf_bytes
        entries_data[f"history/objects/{source.history_key}/logo.bitmap"] = source.history_logo_bytes
    if extra_entries:
        for name, data in extra_entries:
            entries_data[name] = data
    if mutate_files:
        entries_data.update(mutate_files)
    manifest_entries: list[manifest_module.ManifestEntry] = []
    for logical, data in sorted(entries_data.items()):
        target = directory / logical
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        os.chmod(target, 0o600)
        manifest_entries.append(entry_for(logical, data))
    provenance = manifest_module.Provenance(
        installation_id=installation_id_override or configured_installation_id(config),
        renderer_version="synthetic-renderer",
        actor_kind="manual",
        actor_user_id=1,
        actor_username="admin",
        auth_version=7,
        schedule_local_date=None,
        schedule_time=None,
        schedule_zone=None,
        schedule_offset_minutes=None,
        capture_started_at="2026-12-17T12:00:00Z",
        source_database_sha256=_sha(db_bytes),
        source_database_bytes=len(db_bytes),
        projects=tuple(
            manifest_module.ProjectProvenance(
                project_id=pid,
                deleted=False,
                incarnation=f"{pid:x}" * 32,
                records_count=0,
            )
            for pid in source.project_ids
        ),
    )
    manifest = manifest_module.build_manifest(
        set_id=set_id,
        run_id=run_id or "c" * 32,
        origin="manual",
        captured_at="2026-12-17T12:00:00Z",
        completed_at="2026-12-17T12:01:00Z",
        app_version=app_version_override or app_version(),
        schema_fingerprint=schema_fingerprint_override or config_schema_fingerprint(source.db_path),
        database_entry="database/main.sqlite3",
        database_sha256=_sha(db_bytes),
        database_bytes=len(db_bytes),
        entries=tuple(manifest_entries),
        records=(),
        provenance=provenance,
    )
    blob = manifest.to_bytes()
    (directory / "manifest.json").write_bytes(blob)
    os.chmod(directory / "manifest.json", 0o600)
    if register:
        from src.services.system_backup_control import ControlStore
        from src.services.system_backup_types import SetDescriptor

        store = ControlStore(config)
        try:
            store.register_set(
                SetDescriptor(
                    set_id=set_id,
                    run_id=run_id or "c" * 32,
                    origin="manual",
                    captured_at="2026-12-17T12:00:00Z",
                    completed_at="2026-12-17T12:01:00Z",
                    byte_count=sum(entry.byte_count for entry in manifest_entries),
                    project_count=len(source.project_ids),
                    active_project_count=len(source.project_ids),
                    manifest_sha256=_sha(blob),
                    usable=usable,
                )
            )
            if usable:
                store.pin_set(set_id, purpose="recovery_request")
        finally:
            store.close()
    return directory


def manifest_sha256(set_directory: Path) -> str:
    return _sha((set_directory / "manifest.json").read_bytes())


def set_h2_budget(
    db_path: Path,
    *,
    scheduled_limit: int | None,
    protection_limit: int | None,
    scheduled_stored: int = 0,
    protection_stored: int = 0,
    break_pair: bool = False,
) -> None:
    connection = sqlite3.connect(str(db_path), isolation_level=None)
    try:
        if break_pair:
            connection.execute("PRAGMA ignore_check_constraints = ON")
        connection.execute(
            "UPDATE design_quick_safety_state SET scheduled_limit_bytes=?, protection_limit_bytes=?,"
            " scheduled_stored_bytes=?, protection_stored_bytes=? WHERE id=1",
            (scheduled_limit, protection_limit, scheduled_stored, protection_stored),
        )
    finally:
        connection.close()
