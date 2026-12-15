"""C7-C concurrency: real WAL/two-connection capture protection and post-capture file edits."""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

import pytest
from sqlalchemy import event
from sqlalchemy.orm import Session

from src.config import AppConfig, DatabaseConfig, StorageConfig
from src.models import Base
from src.services import design_baseline_state_service, design_revision_service
from src.services import system_backup_control as control
from src.services import system_backup_guard as guard
from src.services import system_backup_inventory as inventory
from src.services import system_backup_service as service
from src.services import system_backup_storage as storage
from src.services.logo_storage_service import prepare_new_file


def _valid_png(*, red: int = 0) -> bytes:
    """Smallest valid 1x1 PNG, so a Logo change is a real byte change."""
    import struct
    import zlib

    def chunk(tag: bytes, payload: bytes) -> bytes:
        body = tag + payload
        return struct.pack(">I", len(payload)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    header = b"\x89PNG\r\n\x1a\n"
    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    raw = bytes([0, red, 0, 0])
    idat = zlib.compress(raw)
    return header + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


def _config(tmp_path: Path, db: Path) -> AppConfig:
    return AppConfig(
        database=DatabaseConfig(path=str(db)),
        storage=StorageConfig(
            upload_path=str(tmp_path / "uploads"),
            design_history_path=str(tmp_path / "design_history"),
            system_backup_path=str(tmp_path / "backups"),
        ),
    )


def _build(tmp_path: Path) -> tuple[Path, str]:
    db = tmp_path / "live" / "crf_editor.db"
    db.parent.mkdir(parents=True)
    from sqlalchemy import create_engine

    engine = create_engine(f"sqlite+pysqlite:///{db}", connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def _configure(connection, _record):
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    design_revision_service.initialize_design_state(engine)
    design_baseline_state_service.initialize_design_baselines(engine)
    from src.models import (
        DesignQuickSafetyState,
        FieldDefinition,
        Form,
        FormField,
        Project,
        User,
        Visit,
        VisitForm,
    )

    with Session(engine) as session:
        session.add(User(id=1, username="synthetic-c-admin", is_admin=True))
        session.flush()
        session.add(Project(id=1, name="项目甲", version="1", owner_id=1, company_logo_path=None))
        session.flush()
        session.add_all(
            [
                Form(id=1, project_id=1, name="表单一", code="F1", domain="临床", order_index=1),
                Visit(id=1, project_id=1, name="访视", sequence=1),
                FieldDefinition(id=1, project_id=1, variable_name="FIELD", label="字段", field_type="文本"),
            ]
        )
        session.flush()
        session.add_all(
            [
                FormField(id=1, form_id=1, field_definition_id=1, order_index=1),
                VisitForm(id=1, visit_id=1, form_id=1, sequence=1),
                DesignQuickSafetyState(id=1, scheduled_limit_bytes=1000000, protection_limit_bytes=1000000),
            ]
        )
        session.commit()
    engine.dispose()
    store = control.ControlStore(_config(tmp_path, db))
    store.initialize()
    due = store.claim_due(
        local_date="2026-12-13",
        provenance=control.DueProvenance(zone="CST", offset_minutes=480, time="02:00"),
    )
    return db, due.run_id


@pytest.mark.integration
def test_should_release_protection_before_rendering(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db, run_id = _build(tmp_path)
    config = _config(tmp_path, db)
    store = control.ControlStore(config)
    store.initialize()
    observed: dict[str, bool] = {}

    from src.services import frozen_render_service as frozen

    real = frozen.render_frozen_pair

    def probe(inputs, directory, **kwargs):
        # During rendering, a managed removal must be admitted immediately.
        entered = False
        try:
            with guard.removal_slot(timeout=0.5):
                entered = True
        except guard.RemovalBlocked:
            entered = False
        observed["removal_admitted"] = entered
        return real(inputs, directory, **kwargs)

    monkeypatch.setattr(frozen, "render_frozen_pair", probe)
    service.run_full_backup(config, run_id, stop=lambda: False, control=store)
    assert observed["removal_admitted"] is True


@pytest.mark.integration
def test_should_block_managed_removal_while_capture_holds_protection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db, run_id = _build(tmp_path)
    config = _config(tmp_path, db)
    store = control.ControlStore(config)
    store.initialize()
    observed: dict[str, bool] = {}

    real_capture = inventory.capture_inventory

    def probe(*args, **kwargs):
        try:
            with guard.removal_slot(timeout=0.2):
                observed["removal_admitted"] = True
        except guard.RemovalBlocked:
            observed["removal_admitted"] = False
        return real_capture(*args, **kwargs)

    monkeypatch.setattr(inventory, "capture_inventory", probe)
    service.run_full_backup(config, run_id, stop=lambda: False, control=store)
    assert observed["removal_admitted"] is False


@pytest.mark.integration
def test_should_allow_ordinary_write_during_capture(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db, run_id = _build(tmp_path)
    config = _config(tmp_path, db)
    store = control.ControlStore(config)
    store.initialize()

    real_capture = inventory.capture_inventory
    wrote = {"ok": False}

    def probe(*args, **kwargs):
        writer = sqlite3.connect(db, timeout=5)
        try:
            writer.execute("PRAGMA busy_timeout=5000")
            writer.execute("UPDATE project SET name='捕获期间写入' WHERE id=1")
            writer.commit()
            wrote["ok"] = True
        finally:
            writer.close()
        return real_capture(*args, **kwargs)

    monkeypatch.setattr(inventory, "capture_inventory", probe)
    service.run_full_backup(config, run_id, stop=lambda: False, control=store)
    assert wrote["ok"] is True


@pytest.mark.integration
def test_should_not_include_files_edited_after_capture_in_the_set(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db, run_id = _build(tmp_path)
    config = _config(tmp_path, db)
    store = control.ControlStore(config)
    store.initialize()
    from src.services import system_backup_inventory as inventory_module  # noqa: F401
    import src.services.logo_storage_service as logo_storage

    monkeypatch.setattr(logo_storage, "get_config", lambda: config)
    original_logo = _valid_png()
    edited_logo = _valid_png(red=255)
    rel = prepare_new_file(logo_storage.PROJECT_NAMESPACE, original_logo, "png")
    writer = sqlite3.connect(db)
    writer.execute("UPDATE project SET company_logo_path=? WHERE id=1", (rel,))
    writer.commit()
    writer.close()

    real_copy = service._copy_captured_files
    state = {"swapped": False}

    def probe(context, files):
        real_copy(context, files)
        # After copy, replace the source file; the sealed set must keep the captured bytes.
        (Path(config.upload_path) / "logos" / rel).write_bytes(edited_logo)
        state["swapped"] = True

    monkeypatch.setattr(service, "_copy_captured_files", probe)
    descriptor = service.run_full_backup(config, run_id, stop=lambda: False, control=store)
    assert state["swapped"] is True
    set_dir = storage.set_directory(config, descriptor.set_id)
    copied = (set_dir / "logos" / rel).read_bytes()
    assert copied == original_logo


@pytest.mark.integration
def test_should_keep_captured_design_when_live_project_is_purged(tmp_path: Path) -> None:
    db, run_id = _build(tmp_path)
    config = _config(tmp_path, db)
    store = control.ControlStore(config)
    descriptor = service.run_full_backup(config, run_id, stop=lambda: False, control=store)
    # Purge the live project entirely after the set is sealed.
    writer = sqlite3.connect(db)
    writer.execute("PRAGMA foreign_keys=OFF")
    for table in (
        "form_field",
        "visit_form",
        "visit",
        "form",
        "field_definition",
        "project_design_state",
        "project",
    ):
        writer.execute(f"DELETE FROM {table}")
    writer.commit()
    writer.close()
    set_dir = storage.set_directory(config, descriptor.set_id)
    copy = sqlite3.connect(f"file:{set_dir / 'database' / 'main.sqlite3'}?mode=ro", uri=True)
    assert copy.execute("SELECT COUNT(*) FROM design_baseline WHERE status='complete'").fetchone()[0] >= 1
    copy.close()


@pytest.mark.integration
def test_should_settle_stop_without_falsely_cancelled_worker(tmp_path: Path) -> None:
    db, run_id = _build(tmp_path)
    config = _config(tmp_path, db)
    store = control.ControlStore(config)
    stop = threading.Event()
    stop.set()
    with pytest.raises(inventory.BackupStopped):
        service.run_full_backup(config, run_id, stop=stop.is_set, control=store)
    # No detached worker keeps writing into a durable complete set.
    assert store.latest_usable_set() is None
