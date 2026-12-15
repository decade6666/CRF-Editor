"""C7-C publication: atomic seal/move/catalog and crash/fault reconciliation."""

from __future__ import annotations

import dataclasses
import hashlib
import sqlite3
from pathlib import Path

import pytest
from sqlalchemy import event
from sqlalchemy.orm import Session

from src.config import AppConfig, DatabaseConfig, StorageConfig
from src.models import Base
from src.services import design_baseline_state_service, design_revision_service
from src.services import system_backup_control as control
from src.services import system_backup_service as service
from src.services.system_backup_errors import SystemBackupError
from src.services.system_backup_types import BackupLimits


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
def test_should_leave_no_set_dir_when_move_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db, run_id = _build(tmp_path)
    config = _config(tmp_path, db)
    store = control.ControlStore(config)

    def failing_rename(src, dst):
        raise OSError("simulated move failure")

    monkeypatch.setattr(service.os, "rename", failing_rename)
    with pytest.raises(SystemBackupError):
        service.run_full_backup(config, run_id, stop=lambda: False, control=store)
    assert store.get_run(run_id).status == "failed"
    assert list((Path(config.system_backup_root) / "sets").iterdir()) == []


@pytest.mark.integration
def test_should_not_catalog_when_catalog_insert_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db, run_id = _build(tmp_path)
    config = _config(tmp_path, db)
    store = control.ControlStore(config)

    def failing_register(descriptor):
        raise SystemBackupError("SYSTEM_BACKUP_INTERNAL", "合成目录写入失败", 500)

    monkeypatch.setattr(store, "register_set", failing_register)
    with pytest.raises(SystemBackupError):
        service.run_full_backup(config, run_id, stop=lambda: False, control=store)
    assert store.get_run(run_id).status == "failed"
    # The set directory may exist (moved) but is never cataloged/usable.
    assert store.latest_usable_set() is None


@pytest.mark.integration
def test_should_keep_run_terminal_failed_and_not_publish_on_manifest_write_fault(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db, run_id = _build(tmp_path)
    config = _config(tmp_path, db)
    store = control.ControlStore(config)

    real_write = Path.write_bytes

    def failing_manifest(self, data):
        if self.name == "manifest.json":
            raise OSError("simulated manifest write failure")
        return real_write(self, data)

    monkeypatch.setattr(Path, "write_bytes", failing_manifest)
    with pytest.raises(Exception):
        service.run_full_backup(config, run_id, stop=lambda: False, control=store)
    assert store.get_run(run_id).status == "failed"
    assert store.latest_usable_set() is None


@pytest.mark.integration
def test_should_never_delete_older_complete_set(tmp_path: Path) -> None:
    db, run_id = _build(tmp_path)
    config = _config(tmp_path, db)
    store = control.ControlStore(config)
    first = service.run_full_backup(config, run_id, stop=lambda: False, control=store)
    second_run = store.claim_due(
        local_date="2026-12-14",
        provenance=control.DueProvenance(zone="CST", offset_minutes=480, time="02:00"),
    )
    second = service.run_full_backup(config, second_run.run_id, stop=lambda: False, control=store)
    assert first.set_id != second.set_id
    sets = {path.name for path in (Path(config.system_backup_root) / "sets").iterdir()}
    assert {first.set_id, second.set_id} <= sets
    listed = {item.set_id for item in store.list_sets(page=1, limit=10).items}
    assert {first.set_id, second.set_id} <= listed


@pytest.mark.integration
def test_should_persist_publication_intent_before_move(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db, run_id = _build(tmp_path)
    config = _config(tmp_path, db)
    store = control.ControlStore(config)
    phases: list[str] = []
    real_publish = service._publish

    def probe(context, descriptor):
        phases.append(store.get_run(context.run_id).status)
        return real_publish(context, descriptor)

    monkeypatch.setattr(service, "_publish", probe)
    service.run_full_backup(config, run_id, stop=lambda: False, control=store)
    assert phases == ["publishing"]
    assert store.get_run(run_id).status == "complete"


@pytest.mark.integration
def test_should_verify_final_database_foreign_keys(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db, run_id = _build(tmp_path)
    config = _config(tmp_path, db)
    store = control.ControlStore(config)
    real_finalize = service._finalize_database

    def broken_finalize(context, engine):
        engine.dispose()
        connection = sqlite3.connect(context.database)
        connection.execute("PRAGMA foreign_keys=OFF")
        connection.execute(
            "INSERT INTO field_definition(project_id,variable_name,label,field_type,is_multi_record,table_type) "
            "VALUES(9999,'X','孤儿','文本',0,'固定行')"
        )
        connection.commit()
        connection.close()
        return real_finalize(context, engine)

    # The generated FK check should reject the orphan row.
    monkeypatch.setattr(service, "_finalize_database", broken_finalize)
    with pytest.raises(SystemBackupError):
        service.run_full_backup(config, run_id, stop=lambda: False, control=store)
    assert store.latest_usable_set() is None


@pytest.mark.integration
def test_should_reconcile_move_before_catalog_crash_into_complete(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db, run_id = _build(tmp_path)
    config = _config(tmp_path, db)
    store = control.ControlStore(config)
    # Simulate a crash between the same-volume move and catalog/response: the sealed set
    # lands on disk, but the catalog insert and the final "complete" transition never run.
    real_register = control.ControlStore.register_set
    real_transition = control.ControlStore.transition

    def swallow_complete(self, target_run_id, *, to, **kwargs):
        if to == "complete":
            return self.get_run(target_run_id)
        return real_transition(self, target_run_id, to=to, **kwargs)

    monkeypatch.setattr(control.ControlStore, "register_set", lambda self, descriptor: None)
    monkeypatch.setattr(control.ControlStore, "transition", swallow_complete)
    descriptor = service.run_full_backup(config, run_id, stop=lambda: False, control=store)
    monkeypatch.setattr(control.ControlStore, "register_set", real_register)
    monkeypatch.setattr(control.ControlStore, "transition", real_transition)
    assert (Path(config.system_backup_root) / "sets" / descriptor.set_id / "manifest.json").is_file()
    assert store.get_run(run_id).status == "publishing"
    assert store.latest_usable_set() is None
    status = service.reconcile_publication(config, store, run_id)
    assert status == "complete"
    assert store.latest_usable_set() is not None


@pytest.mark.integration
def test_should_idempotently_reconcile_a_completed_publishing_run(tmp_path: Path) -> None:
    db, run_id = _build(tmp_path)
    config = _config(tmp_path, db)
    store = control.ControlStore(config)
    descriptor = service.run_full_backup(config, run_id, stop=lambda: False, control=store)
    # A complete run needs no reconciliation.
    assert service.reconcile_publication(config, store, run_id) == "complete"
    # Catalog still contains exactly one entry for that set.
    listed = [item.set_id for item in store.list_sets(page=1, limit=10).items]
    assert listed.count(descriptor.set_id) == 1


@pytest.mark.integration
def test_should_not_overwrite_existing_set_target(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db, run_id = _build(tmp_path)
    config = _config(tmp_path, db)
    store = control.ControlStore(config)
    real_seal = service._seal

    def probe(*args, **kwargs):
        descriptor = real_seal(*args, **kwargs)
        # A pre-existing target must cause a refusal, not an overwrite.
        target = Path(config.system_backup_root) / "sets" / descriptor.set_id
        target.mkdir(parents=True)
        (target / "sentinel").write_bytes(b"keep")
        return descriptor

    monkeypatch.setattr(service, "_seal", probe)
    with pytest.raises(SystemBackupError):
        service.run_full_backup(config, run_id, stop=lambda: False, control=store)
    assert store.get_run(run_id).status == "failed"


def _publishing_after_lost_catalog(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Run one backup but swallow the catalog insert and 'complete' transition."""
    db, run_id = _build(tmp_path)
    config = _config(tmp_path, db)
    store = control.ControlStore(config)
    real_register = store.register_set
    real_transition = store.transition
    store.register_set = lambda descriptor: None

    def swallow_complete(target_run, *, to, **kwargs):
        if to == "complete":
            return store.get_run(target_run)
        return real_transition(target_run, to=to, **kwargs)

    store.transition = swallow_complete
    descriptor = service.run_full_backup(config, run_id, stop=lambda: False, control=store)
    store.register_set = real_register
    store.transition = real_transition
    assert store.get_run(run_id).status == "publishing"
    return config, store, run_id, descriptor


@pytest.mark.integration
@pytest.mark.parametrize("verification_fails", [False, True])
def test_should_hold_reconcile_lease_through_verification_and_catalog_completion(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, verification_fails: bool
) -> None:
    from src.services import system_backup_storage as storage

    config, store, run_id, descriptor = _publishing_after_lost_catalog(tmp_path, monkeypatch)
    directory = Path(config.system_backup_root) / "sets" / descriptor.set_id
    observed: list[str] = []
    real_verify = service._verify_published_set
    real_register = store.register_set
    real_transition = store.transition

    def require_read_lease(phase: str) -> None:
        observed.append(phase)
        with pytest.raises(SystemBackupError):
            with storage.set_removal_lease(directory.parent, directory.name, timeout=0):
                pytest.fail("removal admitted during reconciliation")

    def verify(target, run):
        require_read_lease("verify")
        if verification_fails:
            raise SystemBackupError("SYSTEM_BACKUP_INTEGRITY_FAILED", "合成校验失败", 422)
        return real_verify(target, run)

    def register(item):
        require_read_lease("register")
        return real_register(item)

    def transition(target, *, to, **kwargs):
        if to == "complete":
            require_read_lease("complete")
        return real_transition(target, to=to, **kwargs)

    monkeypatch.setattr(service, "_verify_published_set", verify)
    monkeypatch.setattr(store, "register_set", register)
    monkeypatch.setattr(store, "transition", transition)
    try:
        if verification_fails:
            with pytest.raises(SystemBackupError):
                service.reconcile_publication(config, store, run_id)
            assert store.get_run(run_id).status == "failed"
            assert observed == ["verify"]
        else:
            assert service.reconcile_publication(config, store, run_id) == "complete"
            assert observed == ["verify", "register", "complete"]
        with storage.set_removal_lease(directory.parent, directory.name, timeout=0):
            pass  # Success and failure both release the owned read lease.
    finally:
        store.close()


def _recovery_db(config: AppConfig, descriptor) -> Path:
    return Path(config.system_backup_root) / "sets" / descriptor.set_id / "database" / "main.sqlite3"


@pytest.mark.integration
def test_should_refuse_to_promote_a_corrupt_recovery_db_on_reconcile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, store, run_id, descriptor = _publishing_after_lost_catalog(tmp_path, monkeypatch)
    recovery = _recovery_db(config, descriptor)
    before = hashlib.sha256(recovery.read_bytes()).hexdigest()
    recovery.write_bytes(b"synthetic corrupted recovery image")
    assert hashlib.sha256(recovery.read_bytes()).hexdigest() != before
    with pytest.raises(SystemBackupError):
        service.reconcile_publication(config, store, run_id)
    run = store.get_run(run_id)
    assert run.status == "failed"
    assert store.latest_usable_set() is None
    # Re-reconciling a terminal run must not re-create work or delete the old bytes.
    assert service.reconcile_publication(config, store, run_id) == "failed"
    assert recovery.read_bytes() == b"synthetic corrupted recovery image"
    store.close()


@pytest.mark.integration
def test_should_refuse_reconcile_when_a_member_is_missing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config, store, run_id, descriptor = _publishing_after_lost_catalog(tmp_path, monkeypatch)
    set_dir = Path(config.system_backup_root) / "sets" / descriptor.set_id
    manifest = service.manifest_module.parse_manifest((set_dir / "manifest.json").read_bytes())
    victim = next(entry for entry in manifest.entries if entry.logical_name.startswith("records/"))
    (set_dir / victim.logical_name).unlink()
    with pytest.raises(SystemBackupError):
        service.reconcile_publication(config, store, run_id)
    assert store.get_run(run_id).status == "failed"
    assert store.latest_usable_set() is None
    store.close()


@pytest.mark.integration
def test_should_refuse_reconcile_when_an_unexpected_member_appears(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, store, run_id, descriptor = _publishing_after_lost_catalog(tmp_path, monkeypatch)
    set_dir = Path(config.system_backup_root) / "sets" / descriptor.set_id
    stray = set_dir / "records" / "unexpected.txt"
    stray.write_bytes(b"unexpected")
    with pytest.raises(SystemBackupError):
        service.reconcile_publication(config, store, run_id)
    assert store.get_run(run_id).status == "failed"
    assert store.latest_usable_set() is None
    store.close()


@pytest.mark.integration
def test_should_refuse_reconcile_on_manifest_identity_mismatch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config, store, run_id, descriptor = _publishing_after_lost_catalog(tmp_path, monkeypatch)
    manifest_path = Path(config.system_backup_root) / "sets" / descriptor.set_id / "manifest.json"
    manifest = service.manifest_module.parse_manifest(manifest_path.read_bytes())
    forged = dataclasses.replace(manifest, run_id="f" * 32)
    manifest_path.write_bytes(forged.to_bytes())
    with pytest.raises(SystemBackupError):
        service.reconcile_publication(config, store, run_id)
    assert store.get_run(run_id).status == "failed"
    assert store.latest_usable_set() is None
    store.close()


@pytest.mark.integration
def test_should_reconcile_when_catalog_lookup_exceeds_first_page(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, store, run_id, descriptor = _publishing_after_lost_catalog(tmp_path, monkeypatch)
    # Simulate a crash AFTER cataloging but BEFORE 'complete', with >=100 newer sets
    # (e.g. successful later runs) that paginate ahead of this one.
    store.register_set(descriptor)
    for index in range(100):
        store.register_set(
            dataclasses.replace(
                descriptor,
                set_id=f"{index + 1:032x}",
                run_id=f"{index + 1:032x}",
                captured_at=f"2099-01-01T00:00:{index % 60:02d}Z",
            )
        )
    first_page = {item.set_id for item in store.list_sets(page=1, limit=100).items}
    assert descriptor.set_id not in first_page
    status = service.reconcile_publication(config, store, run_id)
    assert status == "complete"
    assert store.list_sets(page=1, limit=100).total == 101
    cataloged = [item.set_id for page in (1, 2) for item in store.list_sets(page=page, limit=100).items]
    assert cataloged.count(descriptor.set_id) == 1
    store.close()


# --- prepublication bounds on the EXACT sealed output ------------------------


def _zero_active(tmp_path: Path) -> tuple[AppConfig, control.ControlStore, str]:
    """Synthetic live database whose only project is recycled (no renderer involvement)."""
    db, run_id = _build(tmp_path)
    with sqlite3.connect(db) as connection:
        connection.execute("UPDATE project SET deleted_at='2026-12-13 00:00:00' WHERE deleted_at IS NULL")
    config = _config(tmp_path, db)
    return config, control.ControlStore(config), run_id


def _next_run(store: control.ControlStore, local_date: str) -> str:
    due = store.claim_due(
        local_date=local_date,
        provenance=control.DueProvenance(zone="CST", offset_minutes=480, time="02:00"),
    )
    assert due is not None
    return due.run_id


def _manifest_blob(config: AppConfig, set_id: str) -> bytes:
    return (Path(config.system_backup_root) / "sets" / set_id / "manifest.json").read_bytes()


class _PublicationSpy:
    """Call-through observers: manifest writes and publication moves during one run."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.manifest_writes = 0
        self.publishes = 0
        real_write = Path.write_bytes
        real_publish = service._publish

        def write(path, data):
            if path.name == "manifest.json":
                self.manifest_writes += 1
            return real_write(path, data)

        def publish(context, descriptor):
            self.publishes += 1
            return real_publish(context, descriptor)

        monkeypatch.setattr(Path, "write_bytes", write)
        monkeypatch.setattr(service, "_publish", publish)


def _assert_refused_before_publication(
    config: AppConfig, store: control.ControlStore, run_id: str, prior, spy: _PublicationSpy
) -> None:
    run = store.get_run(run_id)
    assert run.status == "failed" and run.set_id is None
    assert spy.manifest_writes == 0 and spy.publishes == 0
    assert list((Path(config.system_backup_root) / "staging").glob("*/manifest.json")) == []
    # The prior usable point, its files and the catalog are untouched.
    assert store.latest_usable_set() == prior
    assert {path.name for path in (Path(config.system_backup_root) / "sets").iterdir()} == {prior.set_id}
    assert [item.set_id for item in store.list_sets(page=1, limit=10).items] == [prior.set_id]


@pytest.mark.integration
def test_should_refuse_manifest_one_byte_over_injected_bound_and_accept_equality(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, store, run_id = _zero_active(tmp_path)
    prior = service.run_full_backup(config, run_id, stop=lambda: False, control=store)
    exact = len(_manifest_blob(config, prior.set_id))
    assert exact > 512  # the triage-sized bound is genuinely exceeded by this tiny set

    spy = _PublicationSpy(monkeypatch)
    refused_run = _next_run(store, "2026-12-14")
    with pytest.raises(SystemBackupError) as exc:
        service.run_full_backup(
            config, refused_run, stop=lambda: False, control=store, limits=BackupLimits(max_manifest_bytes=exact - 1)
        )
    assert exc.value.code == "SYSTEM_BACKUP_STORAGE_FULL"
    _assert_refused_before_publication(config, store, refused_run, prior, spy)
    monkeypatch.undo()

    accepted_run = _next_run(store, "2026-12-15")
    accepted = service.run_full_backup(
        config, accepted_run, stop=lambda: False, control=store, limits=BackupLimits(max_manifest_bytes=exact)
    )
    # The same deterministic shape yields the same canonical length: equality is admitted.
    assert len(_manifest_blob(config, accepted.set_id)) == exact
    assert accepted.usable and store.get_run(accepted_run).status == "complete"
    store.close()


@pytest.mark.integration
def test_should_count_every_final_member_plus_manifest_against_max_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, store, run_id = _zero_active(tmp_path)
    prior = service.run_full_backup(config, run_id, stop=lambda: False, control=store)
    members = service.manifest_module.parse_manifest(_manifest_blob(config, prior.set_id)).entries
    final_files = len(members) + 1  # recovery DB + project index (+ any copies/sidecars) + manifest
    assert {entry.logical_name for entry in members} >= {"database/main.sqlite3", "records/projects.json"}

    spy = _PublicationSpy(monkeypatch)
    refused_run = _next_run(store, "2026-12-14")
    with pytest.raises(SystemBackupError) as exc:
        service.run_full_backup(
            config, refused_run, stop=lambda: False, control=store, limits=BackupLimits(max_files=final_files - 1)
        )
    assert exc.value.code == "SYSTEM_BACKUP_STORAGE_FULL"
    _assert_refused_before_publication(config, store, refused_run, prior, spy)
    monkeypatch.undo()

    accepted_run = _next_run(store, "2026-12-15")
    accepted = service.run_full_backup(
        config, accepted_run, stop=lambda: False, control=store, limits=BackupLimits(max_files=final_files)
    )
    entries = service.manifest_module.parse_manifest(_manifest_blob(config, accepted.set_id)).entries
    assert len(entries) + 1 == final_files and accepted.usable
    store.close()


def test_should_admit_normalized_record_count_at_bound_and_refuse_one_over() -> None:
    service._check_record_count(0)
    service._check_record_count(100000)
    with pytest.raises(SystemBackupError) as exc:
        service._check_record_count(100001)
    assert exc.value.code == "SYSTEM_BACKUP_STORAGE_FULL"
    service._check_record_count(3, limit=3)
    with pytest.raises(SystemBackupError):
        service._check_record_count(4, limit=3)


def _seeded_records_case(tmp_path: Path) -> tuple[AppConfig, control.ControlStore, str]:
    from tests.test_system_backup_integration import _config as seeded_config
    from tests.test_system_backup_integration import _seed_live

    config = seeded_config(tmp_path)
    # Captured formal records for active project 1 and recycled project 3; projects 1/2/4 are
    # active and each gains one newly generated pair.
    _seed_live(config, active=(1, 2, 4), recycled=(3,), existing=(1, 3))
    store = control.ControlStore(config)
    store.initialize()
    return config, store, _next_run(store, "2026-12-13")


@pytest.mark.integration
def test_should_validate_all_final_formal_descriptors_on_the_seal_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, store, run_id = _seeded_records_case(tmp_path)
    observed: list[tuple[int, dict]] = []
    real_check = service._check_record_count

    def spy(count, **kwargs):
        observed.append((count, kwargs))
        return real_check(count, **kwargs)

    monkeypatch.setattr(service, "_check_record_count", spy)
    descriptor = service.run_full_backup(config, run_id, stop=lambda: False, control=store)
    records = service.manifest_module.parse_manifest(_manifest_blob(config, descriptor.set_id)).records
    # 2 captured (active + recycled) + 3 generated records, each once, at the production default.
    assert len(records) == 5 and {item.project_id for item in records} == {1, 2, 3, 4}
    assert observed == [(len(records), {})]
    store.close()


@pytest.mark.integration
def test_should_refuse_publication_when_record_validator_refuses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, store, run_id = _seeded_records_case(tmp_path)
    prior = service.run_full_backup(config, run_id, stop=lambda: False, control=store)
    real_check = service._check_record_count

    def tighter(count, **_kwargs):
        # Calls through the real validator with a per-call bound one below the actual count.
        return real_check(count, limit=count - 1)

    monkeypatch.setattr(service, "_check_record_count", tighter)
    spy = _PublicationSpy(monkeypatch)
    refused_run = _next_run(store, "2026-12-14")
    with pytest.raises(SystemBackupError) as exc:
        service.run_full_backup(config, refused_run, stop=lambda: False, control=store)
    assert exc.value.code == "SYSTEM_BACKUP_STORAGE_FULL"
    _assert_refused_before_publication(config, store, refused_run, prior, spy)
    store.close()
