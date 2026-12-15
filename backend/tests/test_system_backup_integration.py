"""C7 integration: actual engine -> sealed set -> verified reader/transport/admin/retention.

These tests drive the returned production modules over throwaway synthetic databases and
files (no real runtime data, service, browser or Word/WPS acceptance). Where an external
Word renderer boundary is needed it is the real contained frozen renderer; the retained
synthetic sets prove member/control-flow/hash behavior, not native restore acceptance.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import struct
import zlib
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import create_engine, event, insert
from sqlalchemy.orm import Session

from src.config import AppConfig, DatabaseConfig, StorageConfig
from src.models import Base
from src.models.agent_access import AgentAuditEvent, AgentCredential, AgentOperation
from src.models.design_baseline import DesignBaseline, DesignBaselineArtifact
from src.models.field_definition import FieldDefinition
from src.models.form import Form
from src.models.form_field import FormField
from src.models.organization_preset import OrganizationPreset
from src.models.project import Project
from src.models.user import User
from src.models.visit import Visit
from src.models.visit_form import VisitForm
from src.routers import system_backups as routes
from src.services import design_baseline_state_service, design_revision_service
from src.services import system_backup_admin as admin
from src.services import system_backup_control as control
from src.services import system_backup_manifest as manifest_module
from src.services import system_backup_reader as reader
from src.services import system_backup_retention as retention
from src.services import system_backup_service as service
from src.services import system_backup_storage as storage
from src.services.auth_service import create_access_token
from src.services.database_export_service import (
    export_full_database,
    export_project_database,
    export_user_projects_database,
)
from src.services.design_baseline_state_service import HISTORY_PRIVATE_TABLES
from src.services.design_quick_state_service import initialize_design_quick_history
from src.services.design_snapshot_service import capture_project_design
from src.services.system_backup_errors import SystemBackupError
from src.services.system_backup_types import SetDescriptor
from tests.quick_history_helpers import configure_budgets, seed_quick_history

MARKER = "C7_FULL_SET_PRIVATE_MARKER_4B81E7"
ACTOR = control.Principal(user_id=1, username="synthetic-backup-admin", auth_version=0)
HEX_LOWER = set("0123456789abcdef")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _bitmap(*, red: int = 0) -> bytes:
    """Smallest valid 1x1 PNG, so captured/rendered Logos are real bitmap bytes."""

    def chunk(tag: bytes, payload: bytes) -> bytes:
        body = tag + payload
        return struct.pack(">I", len(payload)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    header = b"\x89PNG\r\n\x1a\n"
    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    idat = zlib.compress(bytes([0, red, 0, 0]))
    return header + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


def _docx_bytes(marker: str) -> bytes:
    """Retained synthetic original bytes; the package layer verifies exact size/hash, not DOCX XSD."""
    return b"PK\x03\x04" + marker.encode("utf-8") * 8


@dataclass
class Case:
    """One throwaway live database plus its private backup configuration and first set."""

    config: AppConfig
    live: Path
    uploads: Path
    history: Path
    store: control.ControlStore
    descriptor: SetDescriptor
    existing: dict[int, dict[str, Any]]
    run_id: str
    manifest: manifest_module.BackupManifest

    @property
    def set_dir(self) -> Path:
        return storage.set_directory(self.config, self.descriptor.set_id)


def _config(tmp_path: Path) -> AppConfig:
    return AppConfig(
        database=DatabaseConfig(path=str(tmp_path / "live" / "crf_editor.db")),
        storage=StorageConfig(
            upload_path=str(tmp_path / "uploads"),
            design_history_path=str(tmp_path / "design_history"),
            system_backup_path=str(tmp_path / "backups"),
        ),
    )


def _seed_live(
    config: AppConfig, *, active: tuple[int, ...], recycled: tuple[int, ...], existing: tuple[int, ...]
) -> dict[int, dict[str, Any]]:
    """Create users/projects/design/private state and retained existing formal records.

    Project 1 carries a Logo and an existing formal pair, project 3 is recycled with its own
    captured record, and the remaining active projects are unowned/owned with no history.
    """
    live = Path(config.db_path)
    live.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(f"sqlite+pysqlite:///{live}", connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def _configure(connection: Any, _record: Any) -> None:
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    design_revision_service.initialize_design_state(engine)
    design_baseline_state_service.initialize_design_baselines(engine)
    initialize_design_quick_history(engine)
    configure_budgets(engine, 1_000_000, 1_000_000)
    uploads = Path(config.upload_path)
    (uploads / "logos").mkdir(parents=True, exist_ok=True)
    (uploads / "organization-logos").mkdir(parents=True, exist_ok=True)
    project_logo = _bitmap(red=0)
    organization_logo = _bitmap(red=64)
    (uploads / "logos" / "p1.png").write_bytes(project_logo)
    (uploads / "organization-logos" / "org.png").write_bytes(organization_logo)
    history_root = Path(config.design_history_path)
    retained: dict[int, dict[str, Any]] = {}

    with Session(engine) as session:
        session.add_all(
            [
                User(id=1, username="synthetic-backup-admin", is_admin=True),
                User(id=2, username="synthetic-backup-owner", is_admin=False),
            ]
        )
        session.flush()
        session.add_all([Project(id=1, name="项目甲", version="1", owner_id=2, company_logo_path="p1.png")])
        session.add(Project(id=2, name="无主项目", version="1", owner_id=None))
        session.add(
            Project(id=3, name="  回收 名称 MiXeD\n ", version="1", owner_id=2, deleted_at=datetime(2026, 1, 1))
        )
        session.add(Project(id=4, name="空表单项目", version="1", owner_id=None))
        session.add(OrganizationPreset(id=1, name="合成机构", logo_path="org.png"))
        session.flush()
        forms: list[Form] = []
        for project_id in (1, 2, 4):
            forms.append(
                Form(id=20 + project_id, project_id=project_id, name=f"表单{project_id}", code=f"F{project_id}")
            )
        session.add_all(forms)
        session.flush()
        definitions = [
            FieldDefinition(
                id=40 + project_id,
                project_id=project_id,
                variable_name=f"FIELD{project_id}",
                label=f"字段{project_id}",
                field_type="文本",
            )
            for project_id in (1, 2, 4)
        ]
        session.add_all(definitions)
        session.flush()
        visits = [
            Visit(id=60 + project_id, project_id=project_id, name=f"访视{project_id}", sequence=1)
            for project_id in (1, 2, 4)
        ]
        session.add_all(visits)
        session.flush()
        session.add_all(
            [
                FormField(
                    id=80 + project_id, form_id=20 + project_id, field_definition_id=40 + project_id, order_index=1
                )
                for project_id in (1, 2, 4)
            ]
        )
        session.add_all(
            [VisitForm(visit_id=60 + project_id, form_id=20 + project_id, sequence=1) for project_id in (1, 2, 4)]
        )
        session.commit()

        credential = AgentCredential(
            id=1,
            project_id=1,
            owner_id=2,
            name=MARKER,
            token_hash=_sha((MARKER + "-token").encode()),
            permission="read",
            auth_version=0,
            expires_at=datetime.utcnow() + timedelta(days=1),
            revoked=False,
        )
        session.add(credential)
        session.flush()
        session.add(
            AgentOperation(
                id=1,
                credential_id=1,
                project_id=1,
                request_id=MARKER,
                tool_name="read_design",
                input_digest=_sha(MARKER.encode()),
                status="done",
                result_json=json.dumps({"marker": MARKER}),
            )
        )
        session.add(
            AgentAuditEvent(
                id=1,
                credential_id=1,
                project_id=1,
                tool_name="read_design",
                result_code="ok",
                summary_json=json.dumps({"marker": MARKER}),
            )
        )
        session.commit()

    seed_quick_history(engine, 1, MARKER, global_status=True)

    with Session(engine) as session:
        for project_id in existing:
            design = design_revision_service.read_design_revision(session, project_id)
            snapshot = capture_project_design(session, project_id)
            key = f"{project_id + 100:032x}"
            logo = project_logo if project_id == 1 else None
            target = history_root / "objects" / key
            target.mkdir(parents=True, mode=0o700)
            artifact_rows = []
            for kind in ("ecrf", "acrf"):
                content = _docx_bytes(f"{kind}-existing-{project_id}")
                (target / f"{kind}.docx").write_bytes(content)
                artifact_rows.append((kind, len(content), _sha(content)))
            asset_hash = None
            if logo is not None:
                (target / "logo.bitmap").write_bytes(logo)
                asset_hash = _sha(logo)
            for kind, count, digest in artifact_rows:
                session.execute(
                    insert(DesignBaselineArtifact).values(
                        baseline_id=f"{project_id + 200:032x}",
                        kind=kind,
                        relative_name=f"{kind}.docx",
                        byte_count=count,
                        sha256=digest,
                    )
                )
            session.execute(
                insert(DesignBaseline).values(
                    id=f"{project_id + 200:032x}",
                    project_id=project_id,
                    creator_user_id=1,
                    creator_name="synthetic-backup-admin",
                    created_at=datetime(2026, 11, 1),
                    label=f"已有留档{project_id}",
                    remark="",
                    source_revision=design,
                    snapshot_schema=1,
                    snapshot_json=snapshot.payload_json,
                    content_hash=snapshot.content_hash,
                    layout_json="{}",
                    layout_hash=_sha(b"{}"),
                    asset_hash=asset_hash,
                    storage_key=key,
                    app_version="synthetic",
                    render_version="frozen-word-v1",
                    kind="formal_pair",
                    origin="manual",
                    storage_source="live_history",
                    status="complete",
                )
            )
            retained[project_id] = {"key": key, "asset_hash": asset_hash}
        session.commit()
    engine.dispose()
    return retained


def _build_case(
    tmp_path: Path,
    *,
    active: tuple[int, ...] = (1, 2, 4),
    recycled: tuple[int, ...] = (3,),
    existing: tuple[int, ...] = (1, 3),
) -> Case:
    config = _config(tmp_path)
    retained = _seed_live(config, active=active, recycled=recycled, existing=existing)
    if not active:
        # Zero-active scenario: every captured project is recycled before the run.
        with sqlite3.connect(config.db_path) as connection:
            connection.execute("UPDATE project SET deleted_at='2026-12-13 00:00:00' WHERE deleted_at IS NULL")
    store = control.ControlStore(config)
    store.initialize()
    due = store.claim_due(
        local_date="2026-12-13",
        provenance=control.DueProvenance(zone="CST", offset_minutes=480, time="02:00"),
    )
    assert due is not None
    descriptor = service.run_full_backup(config, due.run_id, stop=lambda: False, control=store)
    with reader.open_package(
        storage.set_directory(config, descriptor.set_id), expected_manifest_sha256=descriptor.manifest_sha256
    ) as package:
        manifest = package.manifest
    return Case(
        config=config,
        live=Path(config.db_path),
        uploads=Path(config.upload_path),
        history=Path(config.design_history_path),
        store=store,
        descriptor=descriptor,
        existing=retained,
        run_id=due.run_id,
        manifest=manifest,
    )


def _ro(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    return connection


@pytest.mark.integration
def test_should_build_one_verified_set_with_new_pairs_and_all_private_state(tmp_path: Path) -> None:
    case = _build_case(tmp_path)
    set_dir = case.set_dir

    # N active captures produce exactly N new snapshots and 2N new originals; recycled data
    # is retained (its existing pair) without being newly rendered.
    with _ro(set_dir / "database" / "main.sqlite3") as database:
        generated_ids = {
            row[0]
            for row in database.execute(
                "SELECT id FROM design_baseline WHERE creator_user_id=0 AND creator_name='系统定时备份'"
            )
        }
    assert len(generated_ids) == 3
    by_id = {record.record_id: record for record in case.manifest.records}
    assert generated_ids <= set(by_id)
    assert {by_id[record_id].project_id for record_id in generated_ids} == {1, 2, 4}
    with _ro(set_dir / "database" / "main.sqlite3") as database:
        assert database.execute("SELECT COUNT(*) FROM design_baseline").fetchone()[0] == 5
        assert database.execute("SELECT COUNT(*) FROM user").fetchone()[0] == 2
        assert database.execute("SELECT name FROM agent_credential WHERE name=?", (MARKER,)).fetchone()[0] == MARKER
        assert (
            database.execute("SELECT request_id FROM agent_operation WHERE request_id=?", (MARKER,)).fetchone()[0]
            == MARKER
        )
        assert database.execute("SELECT summary_json FROM agent_audit_event").fetchone()[0].find(MARKER) >= 0
        assert database.execute("SELECT label FROM design_quick_snapshot ORDER BY capture_seq").fetchone()[0] == MARKER
        assert (
            database.execute("SELECT scheduled_limit_bytes FROM design_quick_safety_state WHERE id=1").fetchone()[0]
            == 1_000_000
        )
        triggers = {row[0] for row in database.execute("SELECT name FROM sqlite_master WHERE type='trigger'")}
        assert any(name.startswith("crf_design_v1_") for name in triggers)
        assert any(name.startswith("crf_baseline_v1_quick_") for name in triggers)
        assert any(
            name.startswith("crf_baseline_v1_") and not name.startswith("crf_baseline_v1_quick_") for name in triggers
        )
        assert not (set_dir / "database" / "main.sqlite3-wal").exists()

    entries = {entry.logical_name for entry in case.manifest.entries}
    for record_id in generated_ids:
        record = by_id[record_id]
        sidecar = json.loads((set_dir / record.sidecar_name).read_bytes())
        for kind in ("ecrf", "acrf"):
            assert f"history/objects/{sidecar['storage_key']}/{kind}.docx" in entries
    assert len(generated_ids) == sum(1 for _ in generated_ids)
    assert "logos/p1.png" in entries and "organization-logos/org.png" in entries
    assert f"history/objects/{case.existing[1]['key']}/ecrf.docx" in entries
    assert f"history/objects/{case.existing[3]['key']}/ecrf.docx" in entries

    with reader.open_package(set_dir, expected_manifest_sha256=case.descriptor.manifest_sha256) as package:
        projects = {item.project_id: item for item in package.list_projects()}
        assert set(projects) == {1, 2, 3, 4}
        assert projects[3].deleted is True and projects[3].name == "  回收 名称 MiXeD\n "
        assert projects[3].records_count == 1
        assert projects[1].records_count == 2 and projects[2].records_count == 1 and projects[4].records_count == 1
        assert sum(item.records_count for item in projects.values()) == len(package.manifest.records) == 5
        for project_id, info in projects.items():
            assert len(info.incarnation) == 32 and set(info.incarnation) <= HEX_LOWER
            page = package.record_page(project_id, page=1, limit=100)
            assert page.total == info.records_count
            for record in page.items:
                assert record.info.id in {item.record_id for item in package.manifest.records}
                for artifact in record.info.artifacts:
                    descriptor = package.original(project_id, record.info.id, artifact.kind)
                    with descriptor.open() as stream:
                        data = stream.read()
                    assert len(data) == artifact.byte_count and _sha(data) == artifact.sha256

        # The generated records compare normally inside the sealed set.
        project_records = package.record_page(1, page=1, limit=100).items
        assert len(project_records) == 2
        comparison = package.compare(1, project_records[0].info.id, project_records[1].info.id)
        assert comparison.result_hash and len(comparison.result_hash) == 64

        # Provenance: source image hash differs from the final recovery image hash; the
        # system actor has no real account and the observed schedule is recorded.
        assert case.manifest.provenance.actor_kind == "system"
        assert case.manifest.provenance.actor_user_id is None
        assert case.manifest.provenance.schedule_local_date == "2026-12-13"
        assert case.manifest.provenance.source_database_sha256 != case.manifest.database_sha256
        assert case.manifest.provenance.source_database_bytes > 0
        with _ro(case.live) as live:
            for project in case.manifest.provenance.projects:
                live_incarnation = live.execute(
                    "SELECT incarnation FROM project_design_state WHERE project_id=?", (project.project_id,)
                ).fetchone()[0]
                assert project.incarnation == live_incarnation
        assert (
            case.descriptor.byte_count
            == sum(entry.byte_count for entry in case.manifest.entries) + (set_dir / "manifest.json").stat().st_size
        )

    # Product exchange strips private state; the faithful image keeps it byte-for-byte.
    raw = case.live.read_bytes()
    outputs = [
        export_full_database(str(case.live)),
        export_project_database(str(case.live), 1, "项目"),
        export_user_projects_database(str(case.live), 2),
    ]
    for output in outputs:
        with sqlite3.connect(output) as connection:
            names = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert not set(HISTORY_PRIVATE_TABLES).intersection(names)
        assert not {"agent_credential", "agent_operation", "agent_audit_event"}.intersection(names)
        assert MARKER.encode() not in Path(output).read_bytes()
    assert case.live.read_bytes() == raw

    # Bounded transport is an independent pinned copy: exact members, no second retained set.
    package, _descriptor = admin.open_verified(case.config, case.store, case.descriptor.set_id)
    target = None
    try:
        target = admin.spool_transport(case.config, package, os.urandom(16).hex())
        size = target.stat().st_size
        chunks = b"".join(admin.stream_spool(target, package))
        assert len(chunks) == size
        import io
        import zipfile

        archive = zipfile.ZipFile(io.BytesIO(chunks))
        names = set(archive.namelist())
        assert names == {"manifest.json", *entries}
        assert archive.read("manifest.json") == (set_dir / "manifest.json").read_bytes()
    finally:
        if target is not None and target.exists():
            admin.cleanup_transport(target)
        package.close()
    assert not any((storage.backup_root(case.config) / "downloads").iterdir())
    assert [item.name for item in (storage.backup_root(case.config) / "sets").iterdir()] == [case.descriptor.set_id]


def _api_fixture(case: Case, raw_client: Any, engine: Any, monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    with Session(engine) as session:
        session.merge(User(id=1, username="synthetic-backup-admin", is_admin=True))
        session.merge(User(id=2, username="synthetic-backup-owner", is_admin=False))
        session.commit()
    monkeypatch.setattr(routes, "get_config", lambda: case.config)
    raw_client.app.state.system_backup_host = None
    return {
        "admin": {"Authorization": "Bearer " + create_access_token(1, "synthetic-backup-admin", 0)},
        "owner": {"Authorization": "Bearer " + create_access_token(2, "synthetic-backup-owner", 0)},
        "agent": {"Authorization": "Bearer crf_agent_" + "a" * 32},
    }


@pytest.mark.integration
def test_should_serve_current_admin_no_store_and_read_the_sealed_set_after_live_purge(
    tmp_path: Path, raw_client: Any, engine: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    case = _build_case(tmp_path, active=(1,), recycled=(3,))
    headers = _api_fixture(case, raw_client, engine, monkeypatch)
    prefix = "/api/admin/system-backups"

    for response in (
        raw_client.get(prefix + "/status"),
        raw_client.get(prefix + "/status", headers=headers["owner"]),
        raw_client.get(prefix + "/status", headers=headers["agent"]),
        raw_client.get(prefix + "/sets/" + case.descriptor.set_id, headers=headers["admin"]),
    ):
        assert response.headers["Cache-Control"] == "no-store"
    assert raw_client.get(prefix + "/status").status_code == 401
    assert raw_client.get(prefix + "/status", headers=headers["owner"]).status_code == 403
    assert raw_client.get(prefix + "/status", headers=headers["agent"]).status_code == 401
    status = raw_client.get(prefix + "/status", headers=headers["admin"])
    assert status.status_code == 200 and status.json()["available"] is False

    listing = raw_client.get(prefix + "/sets", headers=headers["admin"]).json()
    assert listing["total"] == 1 and listing["items"][0]["id"] == case.descriptor.set_id
    projects = raw_client.get(f"{prefix}/sets/{case.descriptor.set_id}/projects", headers=headers["admin"]).json()
    by_id = {item["project_id"]: item for item in projects["items"]}
    assert by_id[1]["records_count"] == 2
    assert len(by_id[1]["incarnation"]) == 32 and set(by_id[1]["incarnation"]) <= HEX_LOWER
    records = raw_client.get(
        f"{prefix}/sets/{case.descriptor.set_id}/projects/1/records", headers=headers["admin"]
    ).json()
    assert records["total"] == 2 and records["limit"] == 20
    first, second = records["items"][0]["id"], records["items"][1]["id"]
    detail = raw_client.get(
        f"{prefix}/sets/{case.descriptor.set_id}/projects/1/records/{first}", headers=headers["admin"]
    )
    assert detail.status_code == 200 and detail.json()["record"]["id"] == first
    assert detail.json()["set_id"] == case.descriptor.set_id

    original = raw_client.get(
        f"{prefix}/sets/{case.descriptor.set_id}/projects/1/records/{first}/originals/ecrf", headers=headers["admin"]
    )
    assert original.status_code == 200 and original.headers["Cache-Control"] == "no-store"
    assert _sha(original.content) == original.headers["X-CRF-Original-SHA256"]

    comparison = raw_client.get(
        f"{prefix}/sets/{case.descriptor.set_id}/projects/1/comparison?before_id={first}&after_id={second}",
        headers=headers["admin"],
    )
    assert comparison.status_code == 200 and len(comparison.json()["result_hash"]) == 64
    result_hash = comparison.json()["result_hash"]
    report = raw_client.get(
        f"{prefix}/sets/{case.descriptor.set_id}/projects/1/comparison/report"
        f"?before_id={first}&after_id={second}&result_hash={result_hash}",
        headers=headers["admin"],
    )
    assert report.status_code == 200 and report.headers["Content-Type"].startswith("application/vnd.openxmlformats")
    assert report.headers["Cache-Control"] == "no-store"

    download = raw_client.get(f"{prefix}/sets/{case.descriptor.set_id}/download", headers=headers["admin"])
    assert download.status_code == 200 and download.headers["Content-Type"] == "application/zip"
    assert int(download.headers["Content-Length"]) == len(download.content)
    assert download.headers["Cache-Control"] == "no-store"
    assert not any((storage.backup_root(case.config) / "downloads").iterdir())

    # Live purge removes the project/Logo/history source files, never the sealed copy.
    with sqlite3.connect(case.live) as connection:
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("DELETE FROM project WHERE id=1")
        connection.commit()
    (case.uploads / "logos" / "p1.png").unlink()
    import shutil

    shutil.rmtree(case.history / "objects" / case.existing[1]["key"])

    projects_after = raw_client.get(f"{prefix}/sets/{case.descriptor.set_id}/projects", headers=headers["admin"]).json()
    # The captured set still contains every captured project including the deleted live one.
    assert {item["project_id"] for item in projects_after["items"]} == {1, 2, 3, 4}
    after_detail = raw_client.get(
        f"{prefix}/sets/{case.descriptor.set_id}/projects/1/records/{first}", headers=headers["admin"]
    )
    assert after_detail.status_code == 200 and after_detail.json()["record"]["id"] == first
    after_original = raw_client.get(
        f"{prefix}/sets/{case.descriptor.set_id}/projects/1/records/{first}/originals/ecrf", headers=headers["admin"]
    )
    assert after_original.status_code == 200
    assert _sha(after_original.content) == after_original.headers["X-CRF-Original-SHA256"]


def _synthetic_set(case: Case, set_id: str, captured: str, marker: bytes, *, corrupt: bool = False) -> SetDescriptor:
    """Build one real sealed scheduled set with a faithful manifest and exact members."""
    target = storage.backup_root(case.config) / "sets" / set_id
    target.mkdir(parents=True, mode=0o700)
    database = b"SQLite format 3\x00" + marker
    (target / "database").mkdir(mode=0o700)
    (target / "database" / "main.sqlite3").write_bytes(database)
    entry = manifest_module.ManifestEntry(
        logical_name="database/main.sqlite3", byte_count=len(database), sha256=_sha(database)
    )
    built = manifest_module.BackupManifest(
        set_id=set_id,
        run_id=("9" * 31) + set_id[0],
        origin="scheduled",
        captured_at=captured,
        completed_at=captured,
        app_version="synthetic",
        schema_fingerprint="d" * 64,
        database_entry="database/main.sqlite3",
        database_sha256=_sha(database),
        database_bytes=len(database),
        entries=(entry,),
        records=(),
        provenance=manifest_module.Provenance(
            installation_id="synthetic-install",
            renderer_version="frozen-word-v1",
            actor_kind="system",
            actor_user_id=None,
            actor_username=None,
            auth_version=None,
            schedule_local_date=captured[:10],
            schedule_time="02:00",
            schedule_zone="CST",
            schedule_offset_minutes=480,
            capture_started_at=captured,
            source_database_sha256="e" * 64,
            source_database_bytes=len(database),
            projects=(),
        ),
    )
    blob = built.to_bytes()
    (target / "manifest.json").write_bytes(blob)
    descriptor = SetDescriptor(
        set_id=set_id,
        run_id=built.run_id,
        origin="scheduled",
        captured_at=captured,
        completed_at=captured,
        byte_count=len(blob) + len(database),
        project_count=0,
        active_project_count=0,
        manifest_sha256=_sha(blob),
        usable=True,
    )
    case.store.register_set(descriptor)
    if corrupt:
        (target / "database" / "main.sqlite3").write_bytes(b"corrupted synthetic member")
    return descriptor


@pytest.mark.integration
def test_should_protect_real_last_good_and_never_delete_corrupt_old_sets(tmp_path: Path) -> None:
    case = _build_case(tmp_path, active=(1,), recycled=(3,))
    now = datetime.now(timezone.utc)
    old = now - timedelta(days=40)
    captured = old.replace(microsecond=0).isoformat().replace("+00:00", "Z")
    old_set = _synthetic_set(case, "1" * 32, captured, b"old-scheduled")
    corrupt_set = _synthetic_set(case, "2" * 32, captured, b"corrupt-scheduled", corrupt=True)

    # A held reader lease blocks the confirmed removal rather than deleting underneath it.
    package = reader.open_package(
        storage.backup_root(case.config) / "sets" / old_set.set_id,
        expected_manifest_sha256=old_set.manifest_sha256,
    )
    try:
        preview = retention.build_preview(
            case.store,
            retention.CleanupPolicy(),
            actor=ACTOR,
            operation="delete",
            target_set_id=old_set.set_id,
            now=now,
        )
        with pytest.raises(SystemBackupError) as blocked:
            retention.cleanup(
                case.config,
                case.store,
                actor=ACTOR,
                preview_id=preview.preview_id,
                preview_hash_value=preview.preview_hash,
                operation="delete",
                target_set_id=old_set.set_id,
            )
        assert blocked.value.status == 409
        assert (storage.backup_root(case.config) / "sets" / old_set.set_id).exists()
    finally:
        package.close()

    preview = retention.build_preview(case.store, retention.CleanupPolicy(), actor=ACTOR, operation="cleanup", now=now)
    eligible = {item["id"] for item in preview.eligible}
    protected = {item["id"] for item in preview.protected}
    assert old_set.set_id in eligible
    assert corrupt_set.set_id not in eligible and corrupt_set.set_id in protected
    assert case.descriptor.set_id in protected
    assert any(item["code"] == "SYSTEM_BACKUP_INTEGRITY_FAILED" for item in preview.warnings)
    result = retention.cleanup(
        case.config, case.store, actor=ACTOR, preview_id=preview.preview_id, preview_hash_value=preview.preview_hash
    )
    assert old_set.set_id in result["removed_ids"]
    assert (storage.backup_root(case.config) / "sets" / old_set.set_id).exists() is False
    assert (storage.backup_root(case.config) / "sets" / case.descriptor.set_id).exists()
    assert (storage.backup_root(case.config) / "sets" / corrupt_set.set_id).exists()

    # The automatic pass shares the same protection and removes only eligible scheduled sets.
    automatic_set = _synthetic_set(case, "3" * 32, captured, b"automatic-scheduled")
    automatic = retention.run_scheduled_retention(case.config, case.store, now=now)
    assert automatic.applied is True and automatic.cleanup_complete is True
    assert automatic_set.set_id in automatic.removed_ids
    assert (storage.backup_root(case.config) / "sets" / automatic_set.set_id).exists() is False
    assert (storage.backup_root(case.config) / "sets" / case.descriptor.set_id).exists()
    assert (storage.backup_root(case.config) / "sets" / corrupt_set.set_id).exists()

    # Corrupt/unknown data is described honestly and never becomes eligible merely because
    # the catalog once recorded it as usable.
    corrupt_preview = retention.build_preview(
        case.store, retention.CleanupPolicy(), actor=ACTOR, operation="cleanup", now=now
    )
    assert corrupt_set.set_id not in {item["id"] for item in corrupt_preview.eligible}
    assert corrupt_set.set_id in {item["id"] for item in corrupt_preview.protected}
    assert any(item["code"] == "SYSTEM_BACKUP_INTEGRITY_FAILED" for item in corrupt_preview.warnings)
    follow_up = retention.cleanup(
        case.config,
        case.store,
        actor=ACTOR,
        preview_id=corrupt_preview.preview_id,
        preview_hash_value=corrupt_preview.preview_hash,
    )
    assert corrupt_set.set_id not in follow_up["removed_ids"]
    assert (storage.backup_root(case.config) / "sets" / corrupt_set.set_id).exists()
    assert case.store.latest_usable_set().set_id == case.descriptor.set_id


@pytest.mark.integration
def test_should_fail_the_next_manual_run_without_losing_the_previous_usable_set(tmp_path: Path) -> None:
    case = _build_case(tmp_path, active=(1,), recycled=(3,))
    (case.history / "objects" / case.existing[1]["key"] / "ecrf.docx").unlink()
    authorized: list[bool] = []

    def authorize() -> bool:
        authorized.append(True)
        return True

    claim = case.store.claim_manual(ACTOR, request_id="a" * 32, input_hash="b" * 64)
    with pytest.raises(SystemBackupError):
        service.run_full_backup(
            case.config, claim.run_id, stop=lambda: False, control=case.store, authorize_manual=authorize
        )
    run = case.store.get_run(claim.run_id)
    assert run.status == "failed" and run.error_code == "SYSTEM_BACKUP_INTEGRITY_FAILED"
    assert authorized == [True]
    assert case.store.latest_usable_set().set_id == case.descriptor.set_id
    assert [item.name for item in (storage.backup_root(case.config) / "sets").iterdir()] == [case.descriptor.set_id]
    assert (case.set_dir / "manifest.json").is_file()


@pytest.mark.integration
def test_should_publish_zero_active_set_and_keep_fresh_policy_generation_zero_on_the_api(
    tmp_path: Path, raw_client: Any, engine: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    case = _build_case(tmp_path, active=(), recycled=(3,), existing=(3,))
    headers = _api_fixture(case, raw_client, engine, monkeypatch)
    prefix = "/api/admin/system-backups"
    admin_headers = headers["admin"]

    # Zero active projects is a valid set: no new baseline rows, existing recycled pair kept.
    with _ro(case.set_dir / "database" / "main.sqlite3") as database:
        assert database.execute("SELECT COUNT(*) FROM design_baseline").fetchone()[0] == 1
        assert database.execute("SELECT id FROM project WHERE deleted_at IS NULL").fetchall() == []
    assert case.manifest.provenance.projects and all(item.deleted for item in case.manifest.provenance.projects)
    assert {item.project_id for item in case.manifest.provenance.projects} == {1, 2, 3, 4}
    assert len(case.manifest.records) == 1
    assert case.manifest.records[0].project_id == 3
    with reader.open_package(
        storage.set_directory(case.config, case.descriptor.set_id),
        expected_manifest_sha256=case.descriptor.manifest_sha256,
    ) as package:
        projects = {item.project_id: item for item in package.list_projects()}
        assert projects[3].deleted is True and projects[3].records_count == 1
        assert projects[1].deleted is True and projects[1].records_count == 0
        assert projects[1].name == "项目甲"
        recycled_page = package.record_page(3, page=1, limit=100)
        assert recycled_page.items[0].info.label == "已有留档3"

    listing = raw_client.get(f"{prefix}/sets", headers=admin_headers)
    assert listing.status_code == 200 and listing.headers["Cache-Control"] == "no-store"
    summary = listing.json()["items"][0]
    assert summary["active_project_count"] == 0 and summary["project_count"] == 4
    assert summary["usable"] is True

    # Fresh control policy generation is zero and accepted through preview/save/reload.
    fresh = raw_client.get(f"{prefix}/policy", headers=admin_headers)
    assert fresh.status_code == 200 and fresh.json()["generation"] == 0
    assert fresh.json()["policy"] == {
        "schedule": {"enabled": True, "time": "02:00"},
        "age": {"enabled": True, "days": 30},
        "size": {"enabled": False, "bytes": None},
    }
    updated = {
        "schedule": {"enabled": True, "time": "03:30"},
        "age": {"enabled": True, "days": 30},
        "size": {"enabled": False, "bytes": None},
    }
    preview = raw_client.post(
        f"{prefix}/policy/preview",
        headers=admin_headers,
        json={"expected_generation": 0, "policy": updated},
    )
    assert preview.status_code == 200 and preview.json()["current_generation"] == 0
    body = preview.json()
    mismatched = raw_client.put(
        f"{prefix}/policy",
        headers=admin_headers,
        json={
            "expected_generation": 0,
            "policy": updated,
            "preview_id": body["preview_id"],
            "preview_hash": "0" * 64,
            "confirmed": True,
        },
    )
    assert mismatched.status_code == 409
    assert mismatched.json()["code"] == "SYSTEM_BACKUP_PREVIEW_MISMATCH"
    assert mismatched.headers["Cache-Control"] == "no-store"
    saved = raw_client.put(
        f"{prefix}/policy",
        headers=admin_headers,
        json={
            "expected_generation": 0,
            "policy": updated,
            "preview_id": body["preview_id"],
            "preview_hash": body["preview_hash"],
            "confirmed": True,
        },
    )
    assert saved.status_code == 200 and saved.json()["generation"] == 1
    reloaded = raw_client.get(f"{prefix}/policy", headers=admin_headers)
    assert reloaded.json()["generation"] == 1 and reloaded.json()["policy"]["schedule"]["time"] == "03:30"

    # Closed query handling: duplicate or unknown keys return fixed 400 and no-store.
    for url in (f"{prefix}/sets?page=1&page=2", f"{prefix}/sets?unknown=1"):
        response = raw_client.get(url, headers=admin_headers)
        assert response.status_code == 400
        assert response.json()["code"] == "SYSTEM_BACKUP_INVALID_INPUT"
        assert response.headers["Cache-Control"] == "no-store"
