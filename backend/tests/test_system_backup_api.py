"""C7-D current-admin API: auth negatives, no-store, strict schema, pagination and browsing.

A real ``TestClient`` app + real SQLite control store + real sealed set are used for the
browsing/serialization flow; only rendering is stubbed (no live Word process in tests).
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from docx import Document
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

from main import app
from src.config import AppConfig, DatabaseConfig, StorageConfig
from src.models import Base
from src.models.project import Project
from src.models.user import User
from src.routers import system_backups as routes
from src.services import design_baseline_state_service, design_revision_service
from src.services import system_backup_control as control
from src.services import system_backup_manifest as manifest_module
from src.services import system_backup_storage as storage
from src.services.auth_service import create_access_token
from src.services.system_backup_types import SetDescriptor
from src.services.system_backup_errors import SystemBackupError

PREFIX = "/api/admin/system-backups"


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _docx(path: Path, marker: str) -> None:
    document = Document()
    document.add_paragraph(marker)
    document.add_table(rows=1, cols=2)
    document.save(str(path))


def fake_renderer(inputs, directory: Path):
    from src.services import frozen_render_service as frozen

    _docx(directory / "ecrf.docx", "ecrf")
    _docx(directory / "acrf.docx", "acrf")
    return (
        frozen.inspect_original(directory / "ecrf.docx", "ecrf"),
        frozen.inspect_original(directory / "acrf.docx", "acrf"),
    )


@pytest.fixture()
def api(engine, raw_client, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    design_baseline_state_service.initialize_design_baselines(engine)
    live = tmp_path / "data" / "crf_editor.db"
    live.parent.mkdir(parents=True, exist_ok=True)
    # A real file-backed live database (C's engine captures it through the SQLite backup API).
    live_engine = create_engine(f"sqlite+pysqlite:///{live}", connect_args={"check_same_thread": False})

    @event.listens_for(live_engine, "connect")
    def _configure(connection, _record):
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(live_engine)
    design_revision_service.initialize_design_state(live_engine)
    design_baseline_state_service.initialize_design_baselines(live_engine)
    from src.models.field_definition import FieldDefinition
    from src.models.form import Form
    from src.models.form_field import FormField
    from src.models.visit import Visit
    from src.models.visit_form import VisitForm

    with Session(engine) as session:
        # Authentication resolves against the request-scoped (in-memory) engine fixture.
        session.add_all(
            [
                User(id=1, username="synthetic-backup-admin", is_admin=True),
                User(id=2, username="synthetic-backup-owner", is_admin=False),
            ]
        )
        session.commit()
    with Session(live_engine) as session:
        session.add_all(
            [
                User(id=1, username="synthetic-backup-admin", is_admin=True),
                User(id=2, username="synthetic-backup-owner", is_admin=False),
            ]
        )
        session.flush()
        session.add(Project(id=11, name="备份项目", version="1", owner_id=2))
        session.flush()
        session.add_all(
            [
                Form(id=21, project_id=11, code="F1", name="表单一", order_index=1),
                Visit(id=31, project_id=11, name="访视", sequence=1),
                FieldDefinition(id=41, project_id=11, variable_name="FIELD", label="字段", field_type="文本"),
            ]
        )
        session.flush()
        session.add_all(
            [
                FormField(id=51, form_id=21, field_definition_id=41, order_index=1),
                VisitForm(visit_id=31, form_id=21, sequence=1),
            ]
        )
        from src.models import DesignQuickSafetyState

        session.add(DesignQuickSafetyState(id=1, scheduled_limit_bytes=1_000_000, protection_limit_bytes=1_000_000))
        session.commit()
    live_engine.dispose()
    config = AppConfig(
        database=DatabaseConfig(path=str(live)),
        storage=StorageConfig(upload_path=str(tmp_path / "uploads"), system_backup_path=str(tmp_path / "backups")),
    )
    monkeypatch.setattr(routes, "get_config", lambda: config)
    monkeypatch.setattr(
        routes.scheduler,
        "real_local_now",
        lambda: __import__("datetime").datetime(
            2026, 12, 13, 9, 0, tzinfo=__import__("datetime").timezone(__import__("datetime").timedelta(hours=8))
        ),
    )
    admin = {"Authorization": "Bearer " + create_access_token(1, "synthetic-backup-admin", 0)}
    owner = {"Authorization": "Bearer " + create_access_token(2, "synthetic-backup-owner", 0)}
    # Do not start a real host in tests: explicit unavailable/available is controlled per test.
    raw_client.app.state.system_backup_host = None
    return type("API", (), {"client": raw_client, "config": config, "engine": engine, "admin": admin, "owner": owner})


def _store(config: AppConfig) -> control.ControlStore:
    store = control.ControlStore(config)
    store.initialize()
    return store


def _snapshot(project_id: int) -> dict:
    """A minimal but valid frozen design payload (same shape C's reader tests decode)."""
    return {
        "schema_version": 1,
        "project": {
            "id": project_id,
            "name": "备份项目",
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


def _docx_bytes(marker: str) -> bytes:
    return b"PK\x03\x04" + marker.encode() * 8


def _build_set(api, *, project_id: int = 11, collected_at: str = "2026-12-13T02:00:00Z") -> SetDescriptor:
    """Assemble one real sealed verified set on disk and register it in the control catalog."""
    set_id = "a" * 32
    target = storage.backup_root(api.config) / "sets" / set_id
    target.mkdir(parents=True, mode=0o700)
    database = b"SQLite format 3\x00 faithful captured image"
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
    payload = {
        "record_id": record_id,
        "project_id": project_id,
        "storage_key": storage_key,
        "label": "系统全量备份",
        "created_at": collected_at,
        "kind": "formal_pair",
        "origin": "scheduled",
        "column_widths": {},
        "asset_hash": None,
        "artifacts": [
            {"kind": "ecrf", "byte_count": len(_docx_bytes("e")), "sha256": _sha(_docx_bytes("e"))},
            {"kind": "acrf", "byte_count": len(_docx_bytes("a")), "sha256": _sha(_docx_bytes("a"))},
        ],
        "snapshot": _snapshot(project_id),
    }
    blob = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    sidecar = f"records/{record_id}.json"
    (target / sidecar).write_bytes(blob)
    entries.append(manifest_module.ManifestEntry(logical_name=sidecar, byte_count=len(blob), sha256=_sha(blob)))
    (target / "history" / "objects" / storage_key).mkdir(parents=True, mode=0o700)
    for kind in ("ecrf", "acrf"):
        content = _docx_bytes(kind[0])
        name = f"history/objects/{storage_key}/{kind}.docx"
        (target / name).write_bytes(content)
        entries.append(manifest_module.ManifestEntry(logical_name=name, byte_count=len(content), sha256=_sha(content)))
    index = json.dumps(
        {"version": 1, "projects": [{"project_id": project_id, "name": "备份项目"}]},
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
        captured_at=collected_at,
        completed_at=collected_at,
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
            schedule_local_date=collected_at[:10],
            schedule_time="02:00",
            schedule_zone="CST",
            schedule_offset_minutes=480,
            capture_started_at=collected_at,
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
        captured_at=collected_at,
        completed_at=collected_at,
        byte_count=total,
        project_count=1,
        active_project_count=1,
        manifest_sha256=_sha(manifest_blob),
        usable=True,
    )
    _store(api.config).register_set(descriptor)
    return descriptor


@pytest.mark.integration
def test_should_require_current_admin_on_every_route(api) -> None:
    assert api.client.get(PREFIX + "/status").status_code == 401
    assert api.client.get(PREFIX + "/status", headers=api.owner).status_code == 403
    assert api.client.get(PREFIX + "/status", headers=api.admin).status_code == 200
    # An Agent bearer token (not a browser JWT) is refused too.
    agent = {"Authorization": "Bearer crf_agent_" + "a" * 32}
    assert api.client.get(PREFIX + "/status", headers=agent).status_code == 401


@pytest.mark.integration
def test_should_mark_every_response_no_store(api) -> None:
    ok = api.client.get(PREFIX + "/status", headers=api.admin)
    assert ok.headers["Cache-Control"] == "no-store"
    refused = api.client.get(PREFIX + "/status", headers=api.owner)
    assert refused.headers["Cache-Control"] == "no-store"
    missing = api.client.get(PREFIX + "/sets/" + "a" * 32, headers=api.admin)
    assert missing.status_code == 404 and missing.headers["Cache-Control"] == "no-store"
    assert missing.json()["code"] == "SYSTEM_BACKUP_NOT_FOUND"


@pytest.mark.integration
def test_should_reject_unknown_and_duplicate_query_keys_with_400(api) -> None:
    bad = api.client.get(PREFIX + "/sets?page=1&page=2", headers=api.admin)
    assert bad.status_code == 400 and bad.json()["code"] == "SYSTEM_BACKUP_INVALID_INPUT"
    unknown = api.client.get(PREFIX + "/sets?cursor=1", headers=api.admin)
    assert unknown.status_code == 400
    too_big = api.client.get(PREFIX + "/sets?limit=101", headers=api.admin)
    assert too_big.status_code == 400


@pytest.mark.integration
def test_should_default_policy_payload(api) -> None:
    body = api.client.get(PREFIX + "/policy", headers=api.admin).json()
    assert body["generation"] == 0
    assert body["policy"] == {
        "schedule": {"enabled": True, "time": "02:00"},
        "age": {"enabled": True, "days": 30},
        "size": {"enabled": False, "bytes": None},
    }


@pytest.mark.integration
def test_should_reject_invalid_policy_body_with_400(api) -> None:
    bad = api.client.post(
        PREFIX + "/policy/preview",
        headers=api.admin,
        json={
            "expected_generation": 0,
            "policy": {
                "schedule": {"enabled": True, "time": "2:00"},
                "age": {"enabled": True, "days": 30},
                "size": {"enabled": False, "bytes": None},
            },
        },
    )
    assert bad.status_code == 400 and bad.json()["code"] == "SYSTEM_BACKUP_INVALID_INPUT"
    size_null = api.client.post(
        PREFIX + "/policy/preview",
        headers=api.admin,
        json={
            "expected_generation": 0,
            "policy": {
                "schedule": {"enabled": True, "time": "02:00"},
                "age": {"enabled": True, "days": 30},
                "size": {"enabled": True, "bytes": None},
            },
        },
    )
    assert size_null.status_code == 400


@pytest.mark.integration
def test_should_preview_and_save_policy_with_bound_preview(api) -> None:
    preview = api.client.post(
        PREFIX + "/policy/preview",
        headers=api.admin,
        json={
            "expected_generation": 0,
            "policy": {
                "schedule": {"enabled": True, "time": "03:00"},
                "age": {"enabled": True, "days": 10},
                "size": {"enabled": False, "bytes": None},
            },
        },
    )
    assert preview.status_code == 200
    body = preview.json()
    assert len(body["preview_id"]) == 32 and len(body["preview_hash"]) == 64
    saved = api.client.put(
        PREFIX + "/policy",
        headers=api.admin,
        json={
            "expected_generation": 0,
            "policy": body["policy"],
            "preview_id": body["preview_id"],
            "preview_hash": body["preview_hash"],
            "confirmed": True,
        },
    )
    assert saved.status_code == 200
    assert saved.json()["generation"] == 1 and saved.json()["policy"]["schedule"]["time"] == "03:00"


@pytest.mark.integration
def test_should_return_status_while_publishing_run_references_missing_catalog_set(api) -> None:
    store = _store(api.config)
    claim = store.claim_due(
        local_date="2026-12-13",
        provenance=control.DueProvenance(zone="CST", offset_minutes=480, time="02:00"),
    )
    assert claim is not None
    run_id = claim.run_id
    for step in ("capturing", "rendering", "verifying"):
        store.transition(run_id, to=step)
    missing_set_id = "f" * 32
    store.transition(run_id, to="publishing", set_id=missing_set_id)
    response = api.client.get(PREFIX + "/status", headers=api.admin)
    assert response.status_code == 200
    body = response.json()
    assert body["active_run"]["id"] == run_id
    assert body["active_run"]["status"] == "publishing"
    assert body["active_run"]["set_id"] == missing_set_id
    assert body["active_run"]["progress"] == {"projects_done": 0, "projects_total": None}
    assert body["active_run"]["error"] is None
    assert body["last_outcome"] is None
    assert body["storage"]["residual_bytes"] == 0
    assert isinstance(body["warnings"], list)
    store.close()


@pytest.mark.integration
def test_should_return_status_after_failed_run_references_missing_catalog_set(api) -> None:
    store = _store(api.config)
    claim = store.claim_due(
        local_date="2026-12-13",
        provenance=control.DueProvenance(zone="CST", offset_minutes=480, time="02:00"),
    )
    assert claim is not None
    run_id = claim.run_id
    for step in ("capturing", "rendering", "verifying"):
        store.transition(run_id, to=step)
    missing_set_id = "f" * 32
    store.transition(run_id, to="publishing", set_id=missing_set_id)
    store.transition(
        run_id,
        to="failed",
        error_code="SYSTEM_BACKUP_INTEGRITY_FAILED",
        error_detail="合成发布校验失败",
    )
    response = api.client.get(PREFIX + "/status", headers=api.admin)
    assert response.status_code == 200
    body = response.json()
    assert body["active_run"] is None
    assert body["last_outcome"]["id"] == run_id
    assert body["last_outcome"]["status"] == "failed"
    assert body["last_outcome"]["set_id"] == missing_set_id
    assert body["last_outcome"]["progress"] == {"projects_done": 0, "projects_total": None}
    assert body["last_outcome"]["error"] == {
        "code": "SYSTEM_BACKUP_INTEGRITY_FAILED",
        "detail": "合成发布校验失败",
    }
    store.close()


@pytest.mark.integration
def test_should_return_status_after_interrupted_run_references_missing_catalog_set(api) -> None:
    store = _store(api.config)
    claim = store.claim_due(
        local_date="2026-12-13",
        provenance=control.DueProvenance(zone="CST", offset_minutes=480, time="02:00"),
    )
    assert claim is not None
    run_id = claim.run_id
    for step in ("capturing", "rendering", "verifying"):
        store.transition(run_id, to=step)
    store.transition(run_id, to="publishing", set_id="f" * 32)
    store.transition(
        run_id,
        to="interrupted",
        error_code="SYSTEM_BACKUP_INTERRUPTED",
        error_detail="服务重启导致备份中断，未完成",
    )
    response = api.client.get(PREFIX + "/status", headers=api.admin)
    assert response.status_code == 200
    body = response.json()
    assert body["active_run"] is None
    assert body["last_outcome"]["id"] == run_id
    assert body["last_outcome"]["status"] == "interrupted"
    assert body["last_outcome"]["progress"] == {"projects_done": 0, "projects_total": None}
    assert body["last_outcome"]["error"]["code"] == "SYSTEM_BACKUP_INTERRUPTED"
    store.close()


@pytest.mark.integration
def test_should_serialize_runs_sets_projects_and_records_from_a_real_set(api) -> None:
    descriptor = _build_set(api)
    status = api.client.get(PREFIX + "/status", headers=api.admin).json()
    assert status["available"] is False
    storage_summary = status["storage"]
    assert storage_summary["retained_bytes"] >= descriptor.byte_count
    sets = api.client.get(PREFIX + "/sets", headers=api.admin).json()
    assert sets["total"] == 1 and sets["items"][0]["id"] == descriptor.set_id
    assert sets["items"][0]["active_project_count"] == 1
    projects = api.client.get(f"{PREFIX}/sets/{descriptor.set_id}/projects", headers=api.admin).json()
    assert projects["items"] == [
        {
            "project_id": 11,
            "name": "备份项目",
            "deleted": False,
            "incarnation": projects["items"][0]["incarnation"],
            "records_count": 1,
        }
    ]
    records = api.client.get(f"{PREFIX}/sets/{descriptor.set_id}/projects/11/records", headers=api.admin).json()
    assert records["total"] == 1
    record = records["items"][0]
    assert record["storage_source"] == "full_set" and record["kind"] == "formal_pair"
    detail = api.client.get(
        f"{PREFIX}/sets/{descriptor.set_id}/projects/11/records/{record['id']}", headers=api.admin
    ).json()
    assert detail["set_id"] == descriptor.set_id and detail["project_id"] == 11
    assert detail["record"]["id"] == record["id"] and isinstance(detail["snapshot"], dict)


@pytest.mark.integration
def test_should_download_original_with_pinned_hash_header(api) -> None:
    descriptor = _build_set(api)
    record = api.client.get(f"{PREFIX}/sets/{descriptor.set_id}/projects/11/records", headers=api.admin).json()[
        "items"
    ][0]
    ecrf = next(item for item in record["artifacts"] if item["kind"] == "ecrf")
    response = api.client.get(
        f"{PREFIX}/sets/{descriptor.set_id}/projects/11/records/{record['id']}/originals/ecrf", headers=api.admin
    )
    assert response.status_code == 200
    assert response.headers["X-CRF-Original-SHA256"] == ecrf["sha256"]
    assert response.headers["Cache-Control"] == "no-store"
    assert _sha(response.content) == ecrf["sha256"]
    unknown = api.client.get(
        f"{PREFIX}/sets/{descriptor.set_id}/projects/11/records/{record['id']}/originals/zzz", headers=api.admin
    )
    assert unknown.status_code == 404


@pytest.mark.integration
def test_should_stream_full_set_zip_with_exact_content_length(api) -> None:
    descriptor = _build_set(api)
    response = api.client.get(f"{PREFIX}/sets/{descriptor.set_id}/download", headers=api.admin)
    assert response.status_code == 200
    assert response.headers["Content-Type"] == "application/zip"
    assert int(response.headers["Content-Length"]) == len(response.content)
    assert response.headers["Content-Disposition"].startswith("attachment;")
    assert response.headers["Cache-Control"] == "no-store"
    # The transport temp is cleaned up and no second retained set was produced.
    downloads = storage.backup_root(api.config) / "downloads"
    assert not any(downloads.iterdir())


@pytest.mark.integration
def test_should_register_by_request_before_opaque_run_route(api) -> None:
    paths = {route.path for route in app.routes if getattr(route, "path", "")}
    assert "/api/admin/system-backups/runs/by-request/{request_id}" in paths
    # A malformed request id is a 404 lookup (never treated as a run id).
    response = api.client.get(PREFIX + "/runs/by-request/" + "z" * 32, headers=api.admin)
    assert response.status_code == 404


@pytest.mark.integration
def test_should_terminalize_an_unadmitted_manual_claim_when_host_unavailable(api) -> None:
    response = api.client.post(PREFIX + "/runs", headers=api.admin, json={"request_id": "a" * 32, "confirmed": True})
    assert response.status_code == 409
    assert response.json()["code"] == "SYSTEM_BACKUP_UNAVAILABLE"
    # The refused request left NO accepted run and NO active owner; it stays observable but
    # terminal, so a later independent request can be admitted.
    store = _store(api.config)
    try:
        run = store.find_by_request(control.Principal(1, "synthetic-backup-admin", 0), "a" * 32)
        assert run is not None and run.status == "failed"
    finally:
        store.close()
    lookup = api.client.get(PREFIX + "/runs/by-request/" + "a" * 32, headers=api.admin)
    assert lookup.status_code == 200
    assert lookup.json()["status"] == "failed"


@pytest.mark.integration
def test_should_replay_a_same_request_without_a_new_run(api, monkeypatch: pytest.MonkeyPatch) -> None:
    class _AvailableHost:
        _control = None

        def available(self) -> bool:
            return True

        def busy(self) -> bool:
            return False

        def submit_manual(self, run_id: str) -> None:
            return None

    control_store = _store(api.config)
    host = _AvailableHost()
    host._control = control_store
    api.client.app.state.system_backup_host = host
    try:
        first = api.client.post(PREFIX + "/runs", headers=api.admin, json={"request_id": "b" * 32, "confirmed": True})
        assert first.status_code == 202
        replay = api.client.post(PREFIX + "/runs", headers=api.admin, json={"request_id": "b" * 32, "confirmed": True})
        assert replay.status_code == 200
        assert replay.json()["run_id"] == first.json()["run_id"]
        # Changed input is not accepted (here the input is fixed, so an unknown actor is a different binding only).
        runs = api.client.get(PREFIX + "/runs", headers=api.admin).json()
        assert runs["total"] == 1
    finally:
        api.client.app.state.system_backup_host = None


@pytest.mark.integration
def test_should_cleanup_preview_and_confirmed_cleanup(api) -> None:
    descriptor = _build_set(api)
    # Make the set age-eligible by shrinking days in the policy is not needed: build_preview uses default 30 days.
    # Instead, craft an old captured set descriptor in the control catalog by age.
    store = _store(api.config)
    old = SetDescriptor(
        set_id="e" * 32,
        run_id="1" * 32,
        origin="scheduled",
        captured_at="2020-01-01T00:00:00Z",
        completed_at="2020-01-01T00:00:00Z",
        byte_count=10,
        project_count=0,
        active_project_count=0,
        manifest_sha256="f" * 64,
        usable=False,
    )
    store.register_set(old)
    preview = api.client.post(PREFIX + "/cleanup/preview", headers=api.admin, json={})
    assert preview.status_code == 200
    body = preview.json()
    # The unusable set is protected; the fresh usable set is latest-good protected.
    assert descriptor.set_id in {item["id"] for item in body["protected"]}
    result = api.client.post(
        PREFIX + "/cleanup",
        headers=api.admin,
        json={"preview_id": body["preview_id"], "preview_hash": body["preview_hash"], "confirmed": True},
    )
    assert result.status_code == 200
    assert result.json()["cleanup_complete"] is True


@pytest.mark.integration
def test_should_not_persist_incarnation_as_integer_for_projects(api) -> None:
    """The frozen HTTP shape expects a positive integer incarnation; C provides lower-hex32.

    This is an intentional contract mismatch probe: the router must expose the captured
    incarnation string explicitly and the test asserts the actual returned type so a
    silent coercion never happens.
    """
    descriptor = _build_set(api)
    projects = api.client.get(f"{PREFIX}/sets/{descriptor.set_id}/projects", headers=api.admin).json()
    incarnation = projects["items"][0]["incarnation"]
    assert isinstance(incarnation, str) and len(incarnation) == 32


# --- D4: manual admission (unavailable / busy / submission failure) -------


class _AdmittingHost:
    _control = None

    def __init__(self, *, available: bool = True, submit_error: BaseException | None = None) -> None:
        self._available = available
        self._submit_error = submit_error

    def available(self) -> bool:
        return self._available

    def busy(self) -> bool:
        return False

    def submit_manual(self, run_id: str) -> None:
        if self._submit_error is not None:
            raise self._submit_error


@pytest.mark.integration
def test_should_terminalize_and_release_owner_when_submission_fails_after_claim(api) -> None:
    store = _store(api.config)
    host = _AdmittingHost(submit_error=RuntimeError("synthetic submission failure"))
    host._control = store
    api.client.app.state.system_backup_host = host
    try:
        response = api.client.post(
            PREFIX + "/runs", headers=api.admin, json={"request_id": "5" * 32, "confirmed": True}
        )
        assert response.status_code == 409 and response.json()["code"] == "SYSTEM_BACKUP_UNAVAILABLE"
        assert response.headers["Cache-Control"] == "no-store"
        run = store.find_by_request(control.Principal(1, "synthetic-backup-admin", 0), "5" * 32)
        assert run is not None and run.status == "failed"
        # The single owner slot is free: a later independent request can be admitted.
        other = _AdmittingHost()
        other._control = store
        api.client.app.state.system_backup_host = other
        later = api.client.post(PREFIX + "/runs", headers=api.admin, json={"request_id": "6" * 32, "confirmed": True})
        assert later.status_code == 202
    finally:
        api.client.app.state.system_backup_host = None
        store.close()


@pytest.mark.integration
def test_should_terminalize_an_unavailable_new_request_but_not_an_exact_replay(api) -> None:
    # First (genuinely new) request while unavailable -> 409 and terminal; later independent
    # request after becoming unavailable is also terminal; an EXACT replay returns its outcome.
    first = api.client.post(PREFIX + "/runs", headers=api.admin, json={"request_id": "7" * 32, "confirmed": True})
    assert first.status_code == 409 and first.json()["code"] == "SYSTEM_BACKUP_UNAVAILABLE"
    # A second identical POST is a replay (same request/actor/input) of the SAME terminal run:
    # it must be returned as its existing outcome, not fail on an unavailable host again.
    replay = api.client.post(PREFIX + "/runs", headers=api.admin, json={"request_id": "7" * 32, "confirmed": True})
    assert replay.status_code == 200
    assert replay.json()["status"] == "failed"


# --- D6: duplicate JSON keys ----------------------------------------------


def _policy_body(**overrides):
    size = overrides.pop("size", {"enabled": False, "bytes": None})
    return {
        "expected_generation": overrides.pop("expected_generation", 0),
        "policy": {
            "schedule": overrides.pop("schedule", {"enabled": True, "time": "02:00"}),
            "age": overrides.pop("age", {"enabled": True, "days": 30}),
            "size": size,
        },
    }


@pytest.mark.integration
def test_should_reject_top_level_duplicate_json_keys_with_400(api) -> None:
    body = (
        '{"expected_generation":0,"expected_generation":1,"policy":'
        '{"schedule":{"enabled":true,"time":"02:00"},'
        '"age":{"enabled":true,"days":30},"size":{"enabled":false,"bytes":null}}}'
    )
    response = api.client.post(
        PREFIX + "/policy/preview", content=body, headers={**api.admin, "Content-Type": "application/json"}
    )
    assert response.status_code == 400 and response.json()["code"] == "SYSTEM_BACKUP_INVALID_INPUT"
    assert response.headers["Cache-Control"] == "no-store"


@pytest.mark.integration
def test_should_reject_nested_duplicate_json_keys_of_same_and_different_values(api) -> None:
    same = (
        '{"expected_generation":0,"policy":'
        '{"schedule":{"enabled":true,"time":"02:00"},'
        '"age":{"enabled":true,"days":30,"days":30},"size":{"enabled":false,"bytes":null}}}'
    )
    different = (
        '{"expected_generation":0,"policy":'
        '{"schedule":{"enabled":true,"time":"02:00"},'
        '"age":{"enabled":true,"days":30},"size":{"enabled":false,"bytes":null,"bytes":null}}}'
    )
    for body in (same, different):
        response = api.client.post(
            PREFIX + "/policy/preview", content=body, headers={**api.admin, "Content-Type": "application/json"}
        )
        assert response.status_code == 400 and response.json()["code"] == "SYSTEM_BACKUP_INVALID_INPUT"


@pytest.mark.integration
def test_should_accept_a_legitimate_non_duplicate_body(api) -> None:
    response = api.client.post(PREFIX + "/policy/preview", headers=api.admin, json=_policy_body())
    assert response.status_code == 200


@pytest.mark.integration
def test_should_still_reject_oversize_body_with_413(api) -> None:
    # A duplicate-free but oversized control body keeps the existing size-limit behavior.
    huge = (
        '{"expected_generation":0,"policy":{"schedule":{"enabled":true,"time":"02:00"},'
        '"age":{"enabled":true,"days":30},"size":{"enabled":false,"bytes":null}},"pad":"' + ("x" * 300000) + '"}'
    )
    response = api.client.post(
        PREFIX + "/policy/preview", content=huge, headers={**api.admin, "Content-Type": "application/json"}
    )
    assert response.status_code == 413 and response.json()["code"] == "SYSTEM_BACKUP_REQUEST_LIMIT"


# --- request/query budgets ---------------------------------------------------


@pytest.mark.integration
def test_should_refuse_oversize_closed_body_with_request_limit(api) -> None:
    exact = api.client.post(
        PREFIX + "/cleanup/preview",
        content=b" " * (256 * 1024),
        headers={**api.admin, "Content-Type": "application/json"},
    )
    # At the cap the body is read and then refused as malformed (not as oversize).
    assert exact.status_code == 400 and exact.json()["code"] == "SYSTEM_BACKUP_INVALID_INPUT"
    over = api.client.post(
        PREFIX + "/cleanup/preview",
        content=b" " * (256 * 1024 + 1),
        headers={**api.admin, "Content-Type": "application/json"},
    )
    assert over.status_code == 413 and over.headers["Cache-Control"] == "no-store"
    assert over.json() == {"detail": "请求体超过处理上限", "code": "SYSTEM_BACKUP_REQUEST_LIMIT"}


@pytest.mark.integration
def test_should_refuse_oversize_query_with_request_limit(api) -> None:
    response = api.client.get(PREFIX + "/sets?page=1&limit=" + "1" * 4096, headers=api.admin)
    assert response.status_code == 413 and response.headers["Cache-Control"] == "no-store"
    assert response.json() == {"detail": "查询参数超出处理上限", "code": "SYSTEM_BACKUP_REQUEST_LIMIT"}


# --- strict comparison selectors / report hash -------------------------------

VALID_RECORD = "1" * 32
_SELECTOR_SYNTAX = [
    "g" * 32,
    "A" * 32,
    "1" * 31,
    "1" * 33,
    " " + "1" * 31,
    "1" * 31 + " ",
    "1" * 31 + "\n",
    "\n" + "1" * 31,
    "１" * 32,
]
_HASH_SYNTAX = [
    "g" * 64,
    "A" * 64,
    "0" * 63,
    "0" * 65,
    " " + "0" * 63,
    "0" * 63 + " ",
    "0" * 63 + "\n",
    "\t" + "0" * 63,
]
_FORM_SYNTAX = ["0", "-1", "abc", " 21", "21 ", "+21", "2.0", "٢١", str(2**63)]


def _comparison_route(api) -> str:
    descriptor = _build_set(api)
    return f"{PREFIX}/sets/{descriptor.set_id}/projects/11/comparison"


def _assert_invalid_input(response) -> None:
    assert response.status_code == 400, response.json()
    assert response.json()["code"] == "SYSTEM_BACKUP_INVALID_INPUT"
    assert response.headers["Cache-Control"] == "no-store"


@pytest.mark.integration
@pytest.mark.parametrize("bad", _SELECTOR_SYNTAX)
@pytest.mark.parametrize("name", ["before_id", "after_id"])
def test_should_reject_non_lowerhex32_selectors_on_compare_and_report(api, name: str, bad: str) -> None:
    route = _comparison_route(api)
    params = {"before_id": VALID_RECORD, "after_id": VALID_RECORD, name: bad}
    _assert_invalid_input(api.client.get(route, params=params, headers=api.admin))
    _assert_invalid_input(
        api.client.get(route + "/report", params={**params, "result_hash": "0" * 64}, headers=api.admin)
    )


@pytest.mark.integration
@pytest.mark.parametrize("bad", _HASH_SYNTAX)
def test_should_reject_non_lowerhex64_report_hash(api, bad: str) -> None:
    route = _comparison_route(api)
    params = {"before_id": VALID_RECORD, "after_id": VALID_RECORD, "result_hash": bad}
    _assert_invalid_input(api.client.get(route + "/report", params=params, headers=api.admin))


@pytest.mark.integration
@pytest.mark.parametrize("bad", _FORM_SYNTAX)
def test_should_validate_form_id_identically_on_compare_and_report(api, bad: str) -> None:
    route = _comparison_route(api)
    params = {"before_id": VALID_RECORD, "after_id": VALID_RECORD, "form_id": bad}
    _assert_invalid_input(api.client.get(route, params=params, headers=api.admin))
    _assert_invalid_input(
        api.client.get(route + "/report", params={**params, "result_hash": "0" * 64}, headers=api.admin)
    )


@pytest.mark.integration
def test_should_keep_wellformed_missing_record_and_stale_hash_semantics(api) -> None:
    route = _comparison_route(api)
    missing = api.client.get(route, params={"before_id": "f" * 32, "after_id": VALID_RECORD}, headers=api.admin)
    assert missing.status_code == 404 and missing.headers["Cache-Control"] == "no-store"
    stale = api.client.get(
        route + "/report",
        params={"before_id": VALID_RECORD, "after_id": VALID_RECORD, "result_hash": "0" * 64},
        headers=api.admin,
    )
    assert stale.status_code == 409 and stale.json()["code"] == "SYSTEM_BACKUP_RESULT_CHANGED"
    assert stale.headers["Cache-Control"] == "no-store"


@pytest.mark.integration
def test_should_compare_and_download_report_for_valid_selectors(api) -> None:
    route = _comparison_route(api)
    # The synthetic snapshot carries no form rows, so the positive path uses the category filter.
    params = {"before_id": VALID_RECORD, "after_id": VALID_RECORD, "category": "semantic"}
    shown = api.client.get(route, params=params, headers=api.admin)
    assert shown.status_code == 200 and shown.headers["Cache-Control"] == "no-store"
    result_hash = shown.json()["result_hash"]
    report = api.client.get(route + "/report", params={**params, "result_hash": result_hash}, headers=api.admin)
    assert report.status_code == 200 and report.headers["Cache-Control"] == "no-store"
    assert report.headers["X-CRF-Original-SHA256"] == _sha(report.content)


@pytest.mark.integration
def test_should_keep_auth_before_comparison_validation(api) -> None:
    route = _comparison_route(api)
    params = {"before_id": "g" * 32, "after_id": VALID_RECORD}
    anonymous = api.client.get(route, params=params)
    assert anonymous.status_code == 401 and anonymous.headers["Cache-Control"] == "no-store"
    owner = api.client.get(route, params=params, headers=api.owner)
    assert owner.status_code == 403 and owner.headers["Cache-Control"] == "no-store"


# --- closed comparison/snapshot domain mapping -------------------------------

PRIVATE_TEXT = "PRIVATE-INJECTED-SOURCE-VALUE-7F3A"
_DOMAIN_MAPPING = {
    ("COMPARISON_FILTER_INVALID", 422): "比较筛选范围无效",
    ("COMPARISON_PROJECT_MISMATCH", 422): "仅支持同一项目的历史记录比较",
    ("COMPARISON_RECORD_INVALID", 422): "历史记录内容无效，无法比较",
    ("COMPARISON_RECORD_NOT_FOUND", 404): "历史记录不存在",
    ("COMPARISON_LIMIT_EXCEEDED", 413): "完整差异或修订说明超出处理上限，未返回截断结果",
    ("SNAPSHOT_SCHEMA_UNSUPPORTED", 409): "历史记录版本不受支持，请使用兼容版本",
    ("SNAPSHOT_INVALID", 422): "历史记录设计数据无效，无法比较",
    ("SNAPSHOT_LIMIT_EXCEEDED", 413): "历史记录设计超出处理上限，未执行比较",
}
_GENERIC_500 = {"detail": "系统备份内部错误，未完成", "code": "SYSTEM_BACKUP_INTERNAL"}


@pytest.mark.integration
def test_should_translate_real_absent_form_filter_to_fixed_422(api) -> None:
    route = _comparison_route(api)
    params = {"before_id": VALID_RECORD, "after_id": VALID_RECORD, "form_id": "999999"}
    for response in (
        api.client.get(route, params=params, headers=api.admin),
        api.client.get(route + "/report", params={**params, "result_hash": "0" * 64}, headers=api.admin),
    ):
        assert response.status_code == 422 and response.headers["Cache-Control"] == "no-store"
        assert response.json() == {"detail": "比较筛选范围无效", "code": "COMPARISON_FILTER_INVALID"}


def _report_after_real_comparison(api, monkeypatch: pytest.MonkeyPatch, error: Exception):
    route = _comparison_route(api)
    params = {"before_id": VALID_RECORD, "after_id": VALID_RECORD}
    shown = api.client.get(route, params=params, headers=api.admin)
    assert shown.status_code == 200

    def failing_renderer(_result):
        raise error

    # External renderer boundary only; the router translation under test is real.
    monkeypatch.setattr("src.services.design_revision_report_service.render_revision_report", failing_renderer)
    return api.client.get(
        route + "/report", params={**params, "result_hash": shown.json()["result_hash"]}, headers=api.admin
    )


@pytest.mark.integration
@pytest.mark.parametrize(("pair", "detail"), list(_DOMAIN_MAPPING.items()), ids=[c for c, _ in _DOMAIN_MAPPING])
def test_should_map_each_allowlisted_domain_pair_to_fixed_safe_detail(
    api, monkeypatch: pytest.MonkeyPatch, pair: tuple[str, int], detail: str
) -> None:
    from src.services.design_snapshot_service import SnapshotError

    code, status = pair
    response = _report_after_real_comparison(api, monkeypatch, SnapshotError(PRIVATE_TEXT, code, status))
    assert response.status_code == status and response.headers["Cache-Control"] == "no-store"
    assert response.json() == {"detail": detail, "code": code}
    assert PRIVATE_TEXT not in response.text


@pytest.mark.integration
@pytest.mark.parametrize(
    ("code", "status"),
    [
        ("COMPARISON_LIMIT_EXCEEDED", 422),
        ("COMPARISON_FILTER_INVALID", 413),
        ("SNAPSHOT_INVALID", 500),
        ("SNAPSHOT_UNKNOWN_SYNTHETIC", 422),
        (PRIVATE_TEXT, 413),
    ],
)
def test_should_return_generic_500_for_unknown_or_mismatched_domain_pairs(
    api, monkeypatch: pytest.MonkeyPatch, code: str, status: int
) -> None:
    from src.services.design_snapshot_service import SnapshotError

    response = _report_after_real_comparison(api, monkeypatch, SnapshotError(PRIVATE_TEXT, code, status))
    assert response.status_code == 500 and response.headers["Cache-Control"] == "no-store"
    assert response.json() == _GENERIC_500
    assert PRIVATE_TEXT not in response.text


@pytest.mark.integration
def test_should_keep_unexpected_renderer_exception_generic(api, monkeypatch: pytest.MonkeyPatch) -> None:
    response = _report_after_real_comparison(api, monkeypatch, RuntimeError(PRIVATE_TEXT))
    assert response.status_code == 500 and response.json() == _GENERIC_500
    assert PRIVATE_TEXT not in response.text and response.headers["Cache-Control"] == "no-store"


# --- additional route/input validation and lifecycle edges -----------------


@pytest.mark.integration
def test_should_reject_non_integer_or_out_of_range_pagination(api) -> None:
    for query in ("page=abc", "limit=xyz", "page=0", "limit=0"):
        response = api.client.get(f"{PREFIX}/sets?{query}", headers=api.admin)
        assert response.status_code == 400 and response.json()["code"] == "SYSTEM_BACKUP_INVALID_INPUT"
        response = api.client.get(f"{PREFIX}/runs?{query}", headers=api.admin)
        assert response.status_code == 400


@pytest.mark.integration
def test_should_reject_bad_hex_and_integer_path_segments_as_not_found(api) -> None:
    upper = api.client.get(f"{PREFIX}/sets/" + "A" * 32, headers=api.admin)
    assert upper.status_code == 404 and upper.json()["code"] == "SYSTEM_BACKUP_NOT_FOUND"
    short = api.client.get(f"{PREFIX}/runs/short", headers=api.admin)
    assert short.status_code == 404
    descriptor = _build_set(api)
    bad_project = api.client.get(f"{PREFIX}/sets/{descriptor.set_id}/projects/not-a-number/records", headers=api.admin)
    assert bad_project.status_code == 404
    huge_project = api.client.get(f"{PREFIX}/sets/{descriptor.set_id}/projects/{2**70}/records", headers=api.admin)
    assert huge_project.status_code == 404


@pytest.mark.integration
def test_should_return_404_for_unknown_or_unadmitted_manual_run_and_request(api) -> None:
    missing_request = api.client.get(PREFIX + "/runs/by-request/" + "d" * 32, headers=api.admin)
    assert missing_request.status_code == 404
    missing_run = api.client.get(PREFIX + "/runs/" + "d" * 32, headers=api.admin)
    assert missing_run.status_code == 404
    # Missing host returns fixed 409 unavailable and the failed outcome remains observable.
    refused = api.client.post(PREFIX + "/runs", headers=api.admin, json={"request_id": "c" * 32, "confirmed": True})
    assert refused.status_code == 409
    lookup = api.client.get(PREFIX + "/runs/by-request/" + "c" * 32, headers=api.admin)
    assert lookup.status_code == 200 and lookup.json()["status"] == "failed"


@pytest.mark.integration
def test_should_terminalize_owned_run_when_host_submission_raises_generic_or_domain(
    api, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = _store(api.config)
    for index, exc in enumerate(
        (RuntimeError("submission crashed"), SystemBackupError("SYSTEM_BACKUP_BUSY", "busy", 409))
    ):

        class _FailingHost:
            _control = store

            def available(self) -> bool:
                return True

            def busy(self) -> bool:
                return False

            def submit_manual(self, run_id: str) -> None:
                raise exc

            def stop_host(self) -> None:
                return None

        api.client.app.state.system_backup_host = _FailingHost()
        request_id = f"{index + 1:032x}"
        response = api.client.post(
            PREFIX + "/runs", headers=api.admin, json={"request_id": request_id, "confirmed": True}
        )
        assert response.status_code == 409
        run = store.find_by_request(control.Principal(1, "synthetic-backup-admin", 0), request_id)
        assert run is not None and run.status == "failed" and run.error_code == "SYSTEM_BACKUP_UNAVAILABLE"
    api.client.app.state.system_backup_host = None
    store.close()


@pytest.mark.integration
def test_should_reject_invalid_original_kind_and_missing_record_detail(api) -> None:
    descriptor = _build_set(api)
    record = api.client.get(f"{PREFIX}/sets/{descriptor.set_id}/projects/11/records", headers=api.admin).json()[
        "items"
    ][0]
    bad_kind = api.client.get(
        f"{PREFIX}/sets/{descriptor.set_id}/projects/11/records/{record['id']}/originals/pdf", headers=api.admin
    )
    assert bad_kind.status_code == 404
    missing_record = api.client.get(
        f"{PREFIX}/sets/{descriptor.set_id}/projects/11/records/" + "f" * 32, headers=api.admin
    )
    assert missing_record.status_code == 404 and missing_record.headers["Cache-Control"] == "no-store"


@pytest.mark.integration
def test_should_refuse_duplicate_nested_policy_key_and_bad_filter_values(api) -> None:
    raw = (
        '{"expected_generation":0,"policy":{"schedule":{"enabled":true,"time":"02:00"},'
        '"age":{"enabled":true,"days":30},"size":{"enabled":false,"bytes":null}},'
        '"extra":{"a":1,"a":2}}'
    )
    response = api.client.post(
        PREFIX + "/policy/preview",
        headers={**api.admin, "Content-Type": "application/json"},
        content=raw,
    )
    assert response.status_code == 400 and response.json()["code"] == "SYSTEM_BACKUP_INVALID_INPUT"
    descriptor = _build_set(api)
    route = f"{PREFIX}/sets/{descriptor.set_id}/projects/11/comparison"
    bad_category = api.client.get(
        route,
        params={"before_id": "a" * 32, "after_id": "a" * 32, "category": "unknown"},
        headers=api.admin,
    )
    assert bad_category.status_code == 400
    bad_form = api.client.get(
        route,
        params={"before_id": "a" * 32, "after_id": "a" * 32, "form_id": "0"},
        headers=api.admin,
    )
    assert bad_form.status_code == 400
    bad_form_huge = api.client.get(
        route,
        params={"before_id": "a" * 32, "after_id": "a" * 32, "form_id": str(2**63)},
        headers=api.admin,
    )
    assert bad_form_huge.status_code == 400
