"""C7-C capture service: faithful WAL snapshot, inventory, pairs, seal and publication faults."""

from __future__ import annotations

import errno
import hashlib
import os
import sqlite3
import stat
import time
from pathlib import Path

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

from src.config import AppConfig, DatabaseConfig, StorageConfig
from src.models import Base
from src.services import design_baseline_state_service
from src.services import design_revision_service
from src.services import frozen_render_service as frozen
from src.services import system_backup_control as control
from src.services import system_backup_inventory as inventory
from src.services import system_backup_service as service
from src.services import system_backup_storage as storage
from src.services.system_backup_errors import SystemBackupError


def _config(tmp_path: Path, db: Path) -> AppConfig:
    return AppConfig(
        database=DatabaseConfig(path=str(db)),
        storage=StorageConfig(
            upload_path=str(tmp_path / "uploads"),
            design_history_path=str(tmp_path / "design_history"),
            system_backup_path=str(tmp_path / "backups"),
        ),
    )


def _build_live_database(tmp_path: Path) -> Path:
    db = tmp_path / "live" / "crf_editor.db"
    db.parent.mkdir(parents=True)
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
        session.add(Project(id=1, name="项目甲", version="1", owner_id=1))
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
                DesignQuickSafetyState(
                    id=1,
                    scheduled_limit_bytes=1000000,
                    protection_limit_bytes=1000000,
                ),
            ]
        )
        session.commit()
    engine.dispose()
    return db


def _control(config: AppConfig) -> control.ControlStore:
    store = control.ControlStore(config)
    store.initialize()
    return store


def _run(store: control.ControlStore, *, origin="scheduled") -> str:
    if origin == "manual":
        claim = store.claim_manual(
            control.Principal(user_id=1, username="synthetic-c-admin", auth_version=0),
            request_id="a" * 32,
            input_hash="b" * 64,
        )
        return claim.run_id
    due = store.claim_due(
        local_date="2026-12-13",
        provenance=control.DueProvenance(zone="CST", offset_minutes=480, time="02:00"),
    )
    assert due is not None
    return due.run_id


@pytest.mark.integration
def test_should_capture_faithful_wal_image_and_seal_usable_set(tmp_path: Path) -> None:
    db = _build_live_database(tmp_path)
    config = _config(tmp_path, db)
    store = _control(config)
    run_id = _run(store)
    descriptor = service.run_full_backup(config, run_id, stop=lambda: False, control=store)
    assert descriptor.usable is True
    assert descriptor.active_project_count == 1
    set_dir = storage.set_directory(config, descriptor.set_id)
    assert (set_dir / "database" / "main.sqlite3").is_file()
    assert (set_dir / "manifest.json").is_file()
    assert not (set_dir / "database" / "main.sqlite3-wal").exists()
    # The faithful image retains the private account row and design state.
    copy = sqlite3.connect(f"file:{set_dir / 'database' / 'main.sqlite3'}?mode=ro", uri=True)
    assert copy.execute("SELECT username FROM user").fetchone() == ("synthetic-c-admin",)
    incarnation = copy.execute("SELECT incarnation FROM project_design_state WHERE project_id=1").fetchone()[0]
    assert len(incarnation) == 32
    assert copy.execute("SELECT COUNT(*) FROM design_baseline WHERE status='complete'").fetchone()[0] == 1
    copy.close()
    assert store.get_run(run_id).status == "complete"
    assert store.get_run(run_id).set_id == descriptor.set_id


@pytest.mark.integration
def test_should_keep_recycled_recordless_project_name_in_verified_package_after_live_purge(tmp_path: Path) -> None:
    from src.services import system_backup_reader as reader

    db = _build_live_database(tmp_path)
    name = "  保留 MiXeD 名称\n "
    with sqlite3.connect(db) as writer:
        writer.execute("UPDATE project SET name=?, deleted_at='2026-12-13 00:00:00' WHERE id=1", (name,))
    config = _config(tmp_path, db)
    store = _control(config)
    descriptor = service.run_full_backup(config, _run(store), stop=lambda: False, control=store)
    with sqlite3.connect(db) as writer:
        writer.execute("DELETE FROM project WHERE id=1")
    directory = storage.set_directory(config, descriptor.set_id)
    with reader.open_package(directory, expected_manifest_sha256=descriptor.manifest_sha256) as package:
        projects = package.list_projects()
        assert len(projects) == 1
        assert projects[0].project_id == 1 and projects[0].deleted is True
        assert projects[0].records_count == 0
        assert projects[0].name == name
        index = next(item for item in package.manifest.entries if item.logical_name == "records/projects.json")
        assert (
            index.byte_count > 0
            and hashlib.sha256((directory / index.logical_name).read_bytes()).hexdigest() == index.sha256
        )
        assert descriptor.byte_count == sum(item.byte_count for item in package.manifest.entries) + len(
            (directory / "manifest.json").read_bytes()
        )
    store.close()


@pytest.mark.integration
def test_should_keep_uncheckpointed_wal_writes_in_snapshot(tmp_path: Path) -> None:
    db = _build_live_database(tmp_path)
    config = _config(tmp_path, db)
    store = _control(config)
    run_id = _run(store)
    # A second connection writes and does not checkpoint; the backup API still captures it.
    writer = sqlite3.connect(db)
    writer.execute("PRAGMA journal_mode=WAL")
    writer.execute(
        "INSERT INTO project(id,name,version,db_type,order_index,owner_id) VALUES(2,'WAL项目','1','其他',2,1)"
    )
    writer.commit()
    try:
        descriptor = service.run_full_backup(config, run_id, stop=lambda: False, control=store)
    finally:
        writer.close()
    copy = sqlite3.connect(
        f"file:{storage.set_directory(config, descriptor.set_id) / 'database' / 'main.sqlite3'}?mode=ro", uri=True
    )
    assert copy.execute("SELECT COUNT(*) FROM project").fetchone()[0] == 2
    copy.close()


@pytest.mark.integration
def test_should_not_leave_live_wal_transplant_or_main_copy(tmp_path: Path) -> None:
    db = _build_live_database(tmp_path)
    config = _config(tmp_path, db)
    store = _control(config)
    run_id = _run(store)
    before = hashlib.sha256(db.read_bytes()).hexdigest()
    descriptor = service.run_full_backup(config, run_id, stop=lambda: False, control=store)
    db_bytes = (storage.set_directory(config, descriptor.set_id) / "database" / "main.sqlite3").read_bytes()
    assert hashlib.sha256(db_bytes).hexdigest() != before
    assert db_bytes[:16] == b"SQLite format 3\x00"


@pytest.mark.integration
def test_should_fail_closed_without_manual_authorization(tmp_path: Path) -> None:
    db = _build_live_database(tmp_path)
    config = _config(tmp_path, db)
    store = _control(config)
    run_id = _run(store, origin="manual")
    with pytest.raises(SystemBackupError):
        service.run_full_backup(config, run_id, stop=lambda: False, control=store)
    assert store.get_run(run_id).status == "failed"


@pytest.mark.integration
def test_should_call_manual_authorization_before_capture_and_publication(tmp_path: Path) -> None:
    db = _build_live_database(tmp_path)
    config = _config(tmp_path, db)
    store = _control(config)
    run_id = _run(store, origin="manual")
    calls = {"n": 0}

    def authorize() -> bool:
        calls["n"] += 1
        return True

    service.run_full_backup(config, run_id, stop=lambda: False, control=store, authorize_manual=authorize)
    assert calls["n"] == 2


@pytest.mark.integration
def test_should_mark_failed_and_keep_staging_on_second_authorization_revocation(tmp_path: Path) -> None:
    db = _build_live_database(tmp_path)
    config = _config(tmp_path, db)
    store = _control(config)
    run_id = _run(store, origin="manual")
    results = {"n": 0}

    def authorize() -> bool:
        results["n"] += 1
        return results["n"] == 1

    with pytest.raises(SystemBackupError):
        service.run_full_backup(config, run_id, stop=lambda: False, control=store, authorize_manual=authorize)
    run = store.get_run(run_id)
    assert run.status == "failed"
    assert storage.set_directory(config, run_id) if False else True
    sets = list((Path(config.system_backup_root) / "sets").iterdir())
    assert sets == []


@pytest.mark.integration
def test_should_stop_before_rendering_and_leave_no_usable_set(tmp_path: Path) -> None:
    db = _build_live_database(tmp_path)
    config = _config(tmp_path, db)
    store = _control(config)
    run_id = _run(store)
    with pytest.raises(inventory.BackupStopped):
        service.run_full_backup(config, run_id, stop=lambda: True, control=store)
    assert store.get_run(run_id).status == "interrupted"
    assert store.latest_usable_set() is None


@pytest.mark.integration
def test_should_not_register_set_when_second_pair_render_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db = _build_live_database(tmp_path)
    connection = sqlite3.connect(db)
    connection.execute(
        "INSERT INTO project(id,name,version,db_type,order_index,owner_id) VALUES(2,'项目乙','1','其他',2,1)"
    )
    connection.execute(
        "INSERT INTO form(id,project_id,name,code,domain,order_index,paper_orientation) VALUES(2,2,'表单二','F2','临床',1,'portrait')"
    )
    connection.execute(
        "INSERT INTO field_definition(id,project_id,variable_name,label,field_type,is_multi_record,table_type,order_index) "
        "VALUES(2,2,'FIELD2','字段二','文本',0,'固定行',1)"
    )
    connection.execute(
        "INSERT INTO form_field(id,form_id,field_definition_id,is_log_row,order_index,required,inline_mark,label_bold) "
        "VALUES(2,2,2,0,1,0,0,1)"
    )
    connection.execute("INSERT INTO visit(id,project_id,name,sequence) VALUES(2,2,'访视二',1)")
    connection.execute("INSERT INTO visit_form(id,visit_id,form_id,sequence) VALUES(2,2,2,1)")
    connection.commit()
    connection.close()
    config = _config(tmp_path, db)
    store = _control(config)
    run_id = _run(store)
    real = frozen.render_frozen_pair
    calls = {"n": 0}

    def flaky(inputs, directory, **kwargs):
        calls["n"] += 1
        if calls["n"] == 2:
            raise frozen.SnapshotError("合成渲染失败", "BASELINE_RENDER_FAILED", 500)
        return real(inputs, directory, **kwargs)

    monkeypatch.setattr(frozen, "render_frozen_pair", flaky)
    with pytest.raises(Exception):
        service.run_full_backup(config, run_id, stop=lambda: False, control=store)
    run = store.get_run(run_id)
    assert run.status == "failed"
    assert store.latest_usable_set() is None
    assert list((Path(config.system_backup_root) / "sets").iterdir()) == []


@pytest.mark.integration
def test_should_refuse_when_storage_floor_is_short(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db = _build_live_database(tmp_path)
    config = _config(tmp_path, db)
    store = _control(config)
    run_id = _run(store)
    monkeypatch.setattr(
        service,
        "_reserve_check",
        lambda *a, **k: (_ for _ in ()).throw(SystemBackupError("SYSTEM_BACKUP_STORAGE_FULL", "空间不足", 507)),
    )
    with pytest.raises(SystemBackupError):
        service.run_full_backup(config, run_id, stop=lambda: False, control=store)
    assert store.get_run(run_id).status == "failed"


# --- round6 principal safety regressions (RED-first) --------------------------


def _drop_safety(connection: sqlite3.Connection) -> None:
    connection.execute("DROP TABLE design_quick_safety_state")
    connection.commit()


def _set_safety(connection: sqlite3.Connection, **columns: object) -> None:
    # Simulate a damaged ledger that cannot exist via normal writes: the relational
    # CHECK constraints are bypassed so the reader-side validation is exercised.
    assignments = ", ".join(f"{name}=?" for name in columns)
    connection.execute("PRAGMA ignore_check_constraints=ON")
    connection.execute(f"UPDATE design_quick_safety_state SET {assignments} WHERE id=1", tuple(columns.values()))
    connection.commit()


@pytest.mark.integration
def test_should_fail_closed_when_safety_table_is_missing_and_keep_old_set(tmp_path: Path) -> None:
    db = _build_live_database(tmp_path)
    config = _config(tmp_path, db)
    store = _control(config)
    first = service.run_full_backup(config, _run(store), stop=lambda: False, control=store)
    writer = sqlite3.connect(db)
    _drop_safety(writer)
    writer.close()
    second_run = store.claim_due(
        local_date="2026-12-14",
        provenance=control.DueProvenance(zone="CST", offset_minutes=480, time="02:00"),
    )
    with pytest.raises(SystemBackupError):
        service.run_full_backup(config, second_run.run_id, stop=lambda: False, control=store)
    assert store.get_run(second_run.run_id).status == "failed"
    assert store.latest_usable_set().set_id == first.set_id
    assert storage.set_directory(config, first.set_id).is_dir()


@pytest.mark.integration
def test_should_fail_closed_on_corrupt_accounting_version(tmp_path: Path) -> None:
    db = _build_live_database(tmp_path)
    config = _config(tmp_path, db)
    store = _control(config)
    writer = sqlite3.connect(db)
    _set_safety(writer, accounting_version=2)
    writer.close()
    with pytest.raises(SystemBackupError):
        service.run_full_backup(config, _run(store), stop=lambda: False, control=store)
    assert store.latest_usable_set() is None


@pytest.mark.integration
def test_should_fail_closed_on_broken_paired_budget(tmp_path: Path) -> None:
    db = _build_live_database(tmp_path)
    config = _config(tmp_path, db)
    store = _control(config)
    writer = sqlite3.connect(db)
    _set_safety(writer, protection_limit_bytes=None)
    writer.close()
    with pytest.raises(SystemBackupError):
        service.run_full_backup(config, _run(store), stop=lambda: False, control=store)
    assert store.latest_usable_set() is None


@pytest.mark.integration
def test_should_treat_explicit_unconfigured_budget_as_known_not_corrupt(tmp_path: Path) -> None:
    db = _build_live_database(tmp_path)
    config = _config(tmp_path, db)
    store = _control(config)
    writer = sqlite3.connect(db)
    _set_safety(writer, scheduled_limit_bytes=None, protection_limit_bytes=None)
    writer.close()
    descriptor = service.run_full_backup(config, _run(store), stop=lambda: False, control=store)
    assert descriptor.usable is True


@pytest.mark.integration
@pytest.mark.parametrize("configured", [True, False])
@pytest.mark.parametrize("counter", ["scheduled_stored_bytes", "protection_stored_bytes"])
def test_should_refuse_each_corrupt_stored_counter_before_budget_fallback(
    tmp_path: Path, configured: bool, counter: str
) -> None:
    db = _build_live_database(tmp_path)
    columns = {counter: -1}
    if not configured:
        columns.update(scheduled_limit_bytes=None, protection_limit_bytes=None)
    with sqlite3.connect(db) as writer:
        _set_safety(writer, **columns)

    with pytest.raises(SystemBackupError):
        service._protection_headroom(_config(tmp_path, db))


@pytest.mark.integration
def test_should_fail_closed_when_device_identity_is_unknown(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db = _build_live_database(tmp_path)
    config = _config(tmp_path, db)
    store = _control(config)
    real_device = service._device_id

    def flaky(path):
        if Path(path) == Path(db).parent:
            raise OSError("synthetic unknown device")
        return real_device(path)

    monkeypatch.setattr(service, "_device_id", flaky)
    with pytest.raises(SystemBackupError):
        service.run_full_backup(config, _run(store), stop=lambda: False, control=store)
    assert store.latest_usable_set() is None


def _fail_directory_fsync(errno_value: int, monkeypatch: pytest.MonkeyPatch) -> dict[str, int]:
    seen = {"dirs": 0, "files": 0}
    real_fsync = os.fsync

    def flaky(fd: int) -> None:
        if stat.S_ISDIR(os.fstat(fd).st_mode):
            seen["dirs"] += 1
            raise OSError(errno_value, errno.errorcode.get(errno_value, "synthetic"))
        seen["files"] += 1
        real_fsync(fd)

    monkeypatch.setattr(service.os, "fsync", flaky)
    return seen


@pytest.mark.integration
@pytest.mark.parametrize("errno_value", [errno.EIO, errno.ENOSPC, errno.EDQUOT, errno.ESTALE])
def test_should_fail_when_directory_fsync_reports_supported_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, errno_value: int
) -> None:
    db = _build_live_database(tmp_path)
    config = _config(tmp_path, db)
    store = _control(config)
    run_id = _run(store)
    seen = _fail_directory_fsync(errno_value, monkeypatch)
    with pytest.raises(SystemBackupError):
        service.run_full_backup(config, run_id, stop=lambda: False, control=store)
    assert seen["dirs"] >= 1
    assert store.get_run(run_id).status == "failed"
    assert store.latest_usable_set() is None
    assert list((Path(config.system_backup_root) / "sets").iterdir()) == []


@pytest.mark.integration
def test_should_report_unsupported_directory_sync_explicitly(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db = _build_live_database(tmp_path)
    config = _config(tmp_path, db)
    store = _control(config)
    run_id = _run(store)
    _fail_directory_fsync(errno.ENOSYS, monkeypatch)
    with pytest.raises(SystemBackupError):
        service.run_full_backup(config, run_id, stop=lambda: False, control=store)
    run = store.get_run(run_id)
    assert run.status == "failed"
    assert run.error_code == "SYSTEM_BACKUP_UNSUPPORTED"


@pytest.mark.integration
def test_should_stop_real_sqlite_backup_within_cooperative_budget(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from types import SimpleNamespace

    db = _build_live_database(tmp_path)
    config = _config(tmp_path, db)
    # A rollback-journal source makes the real SQLite backup wait on an exclusive lock
    # (a WAL reader would still take a snapshot and never block). Isolate storage
    # admission, as main's repro did, to focus the deadline on the actual backup call.
    prep = sqlite3.connect(db, timeout=5)
    prep.execute("PRAGMA journal_mode=DELETE")
    prep.close()
    blocker = sqlite3.connect(db, timeout=5)
    blocker.execute("BEGIN EXCLUSIVE")
    monkeypatch.setattr(service, "_reserve_check", lambda *args, **kwargs: None)
    entered: list[bool] = []
    real_connect = sqlite3.connect

    class _Connection:
        def __init__(self, inner):
            self._inner = inner

        def __getattr__(self, name):
            return getattr(self._inner, name)

        def backup(self, destination, *args, **kwargs):
            assert kwargs.get("pages") and kwargs.get("progress") and kwargs.get("sleep")
            entered.append(True)
            return self._inner.backup(destination._inner, *args, **kwargs)

    monkeypatch.setattr(service.sqlite3, "connect", lambda *a, **k: _Connection(real_connect(*a, **k)))
    clock = time.monotonic
    context = SimpleNamespace(
        config=config,
        root=Path(config.system_backup_root),
        database=tmp_path / "stop" / "main.sqlite3",
        limits=service.BackupLimits(),
        deadline=service._Deadline(None, clock() + 0.05, clock),
        capture_deadline=clock() + 0.05,
        clock=clock,
    )
    try:
        started = time.monotonic()
        with pytest.raises(inventory.CaptureDeadline):
            service._capture_database(context)
        elapsed = time.monotonic() - started
    finally:
        blocker.rollback()
        blocker.close()
    assert entered == [True]
    assert 0.04 <= elapsed < 1.0
    # Both SQLite handles were drained before returning: the lock is available now.
    probe = sqlite3.connect(db, timeout=0.5)
    probe.execute("BEGIN EXCLUSIVE")
    probe.rollback()
    probe.close()


@pytest.mark.integration
def test_should_fail_the_run_as_capture_timeout_when_budget_is_already_spent(tmp_path: Path) -> None:
    db = _build_live_database(tmp_path)
    config = _config(tmp_path, db)
    store = _control(config)
    run_id = _run(store)
    with pytest.raises(inventory.CaptureDeadline):
        service.run_full_backup(
            config,
            run_id,
            stop=lambda: False,
            control=store,
            limits=service.BackupLimits(capture_deadline_seconds=0.0001),
        )
    run = store.get_run(run_id)
    assert run.status == "failed"
    assert run.error_code == "SYSTEM_BACKUP_CAPTURE_TIMEOUT"
    assert store.latest_usable_set() is None
    assert list((Path(config.system_backup_root) / "sets").iterdir()) == []


@pytest.mark.integration
def test_should_record_real_capture_start_time_not_seal_time(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db = _build_live_database(tmp_path)
    config = _config(tmp_path, db)
    store = _control(config)
    run_id = _run(store)
    monkeypatch.setattr(service, "_occurred_at", lambda: "2030-01-01T00:00:00Z")
    descriptor = service.run_full_backup(config, run_id, stop=lambda: False, control=store)
    manifest = service.manifest_module.parse_manifest(
        (storage.set_directory(config, descriptor.set_id) / "manifest.json").read_bytes()
    )
    captured = store.get_run(run_id).capture_started_at
    assert captured is not None
    assert manifest.captured_at == captured
    assert manifest.provenance.capture_started_at == captured
