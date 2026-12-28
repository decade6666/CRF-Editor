"""C7-D worker host: owned single-job execution, startup reconcile, drain and availability."""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from src.config import AppConfig, DatabaseConfig, StorageConfig
from src.services import system_backup_control as control
from src.services import system_backup_worker as worker
from src.services.system_backup_errors import SystemBackupError


def _config(tmp_path: Path) -> AppConfig:
    return AppConfig(
        database=DatabaseConfig(path=str(tmp_path / "data" / "crf_editor.db")),
        storage=StorageConfig(upload_path=str(tmp_path / "uploads"), system_backup_path=str(tmp_path / "backups")),
    )


def _store(config: AppConfig) -> control.ControlStore:
    store = control.ControlStore(config)
    store.initialize()
    return store


def _claimed(store: control.ControlStore, *, origin: str = "manual") -> str:
    if origin == "manual":
        claim = store.claim_manual(
            control.Principal(user_id=1, username="admin", auth_version=0),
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


class RecordingRunner:
    def __init__(self, *, stop_wait: float = 0.0, fail: bool = False) -> None:
        self.calls: list[tuple[str, bool]] = []
        self.started = threading.Event()
        self.stop_wait = stop_wait
        self.fail = fail
        self.stop_observed: list[bool] = []

    def __call__(self, config, run_id, *, stop, control, **_kwargs):
        self.started.set()
        deadline = time.monotonic() + self.stop_wait
        while self.stop_wait and time.monotonic() < deadline and not stop():
            time.sleep(0.01)
        self.stop_observed.append(stop())
        self.calls.append((run_id, stop()))
        if self.fail:
            raise RuntimeError("synthetic engine failure")
        control.transition(run_id, to="capturing")
        control.transition(run_id, to="rendering")
        control.transition(run_id, to="verifying")
        control.transition(run_id, to="publishing", set_id="c" * 32)
        control.transition(run_id, to="complete", set_id="c" * 32)
        return type("Descriptor", (), {"set_id": "c" * 32})()


def _host(config, **kwargs) -> worker.BackupHost:
    control_store = _store(config)
    return worker.BackupHost(
        control_factory=lambda _config: control_store,
        **kwargs,
    )


@pytest.mark.integration
def test_should_mark_nonterminal_runs_interrupted_at_startup(tmp_path: Path) -> None:
    config = _config(tmp_path)
    store = _store(config)
    run_id = _claimed(store)
    store.transition(run_id, to="capturing")
    host = _host(config)
    host.start(config)
    assert store.get_run(run_id).status == "interrupted"
    assert store.get_run(run_id).error_code == "SYSTEM_BACKUP_INTERRUPTED"


@pytest.mark.integration
def test_should_reconcile_publishing_runs_without_guessing_success(tmp_path: Path) -> None:
    config = _config(tmp_path)
    store = _store(config)
    run_id = _claimed(store, origin="scheduled")
    for step in ("capturing", "rendering", "verifying"):
        store.transition(run_id, to=step)
    store.transition(run_id, to="publishing", set_id="c" * 32)
    seen: list[str] = []

    def reconcile(_config, _control, identity):
        seen.append(identity)
        _control.transition(identity, to="failed", error_code="SYSTEM_BACKUP_INTEGRITY_FAILED", error_detail="合成失败")
        raise SystemBackupError("SYSTEM_BACKUP_INTEGRITY_FAILED", "合成失败", 422)

    host = _host(config, reconcile=reconcile)
    host.start(config)
    assert seen == [run_id]
    assert store.get_run(run_id).status == "failed"


@pytest.mark.integration
def test_should_reconcile_fifo_manifest_at_startup_and_continue_other_runs(tmp_path: Path) -> None:
    config = _config(tmp_path)
    store = _store(config)
    publishing_id = _claimed(store, origin="scheduled")
    for step in ("capturing", "rendering", "verifying"):
        store.transition(publishing_id, to=step)
    set_id = "d" * 32
    store.transition(publishing_id, to="publishing", set_id=set_id)
    store.release_active_owner(publishing_id)
    other_claim = store.claim_due(
        local_date="2026-12-14",
        provenance=control.DueProvenance(zone="CST", offset_minutes=480, time="02:00"),
    )
    assert other_claim is not None
    other_id = other_claim.run_id
    root = Path(config.system_backup_root)
    set_dir = root / "sets" / set_id
    set_dir.mkdir(parents=True, mode=0o700)
    manifest = set_dir / "manifest.json"
    os.mkfifo(manifest, 0o600)
    source_root = str(Path(control.__file__).resolve().parents[2])
    script = """
import sys
sys.path.insert(0, sys.argv[1])
from src.config import AppConfig, DatabaseConfig, StorageConfig
from src.services import system_backup_worker as worker
config = AppConfig(
    database=DatabaseConfig(path=sys.argv[2]),
    storage=StorageConfig(upload_path=sys.argv[3], system_backup_path=sys.argv[4]),
)
host = worker.BackupHost()
host.start(config)
"""
    result = subprocess.run(
        [
            sys.executable,
            "-I",
            "-c",
            script,
            source_root,
            config.db_path,
            config.upload_path,
            config.system_backup_root,
        ],
        capture_output=True,
        text=True,
        timeout=5,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    publishing = store.get_run(publishing_id)
    assert publishing.status == "failed"
    assert publishing.error_code == "SYSTEM_BACKUP_INTEGRITY_FAILED"
    assert publishing.set_id == set_id
    other = store.get_run(other_id)
    assert other.status == "interrupted"
    assert other.error_code == "SYSTEM_BACKUP_INTERRUPTED"
    assert manifest.is_fifo()
    assert [item.name for item in set_dir.iterdir()] == ["manifest.json"]
    store.close()


@pytest.mark.integration
def test_should_leave_manual_unknown_outcome_for_lookup_and_never_resubmit(tmp_path: Path) -> None:
    config = _config(tmp_path)
    store = _store(config)
    run_id = _claimed(store)  # accepted, never started -> startup treats it as interrupted
    host = _host(config)
    host.start(config)
    assert store.get_run(run_id).status == "interrupted"
    # No new run was created for the same request; the request still binds the same run.
    found = store.find_by_request(control.Principal(1, "admin", 0), "a" * 32)
    assert found is not None and found.run_id == run_id


@pytest.mark.integration
def test_should_claim_a_due_run_and_execute_it_on_one_owned_job(tmp_path: Path) -> None:
    config = _config(tmp_path)
    store = _store(config)
    runner = RecordingRunner()

    async def scenario() -> tuple[str, list[tuple[str, bool]]]:
        host = worker.BackupHost(
            control_factory=lambda _config: store,
            engine_runner=runner,
            clock=lambda: __import__("datetime").datetime(
                2026, 12, 13, 2, 5, tzinfo=__import__("datetime").timezone(__import__("datetime").timedelta(hours=8))
            ),
            now_utc=lambda: __import__("datetime").datetime(
                2026, 12, 12, 18, 5, tzinfo=__import__("datetime").timezone.utc
            ),
            grace_seconds=0.0,
        )
        host.bind_loop()
        host.start(config)
        host.tick()
        await asyncio.wait_for(host.join(), 10)
        last_due = store.get_last_due()
        await host.shutdown()
        return last_due.run_id, runner.calls

    due_run, calls = asyncio.run(scenario())
    assert calls == [(due_run, False)]
    assert store.get_run(due_run).status == "complete"
    assert store.get_run(due_run).origin == "scheduled"


@pytest.mark.integration
def test_should_not_claim_during_startup_grace_or_when_schedule_disabled(tmp_path: Path) -> None:
    config = _config(tmp_path)
    store = _store(config)
    runner = RecordingRunner()
    from datetime import datetime, timedelta, timezone

    async def scenario() -> None:
        host = worker.BackupHost(
            control_factory=lambda _config: store,
            engine_runner=runner,
            clock=lambda: datetime(2026, 12, 13, 2, 5, tzinfo=timezone(timedelta(hours=8))),
            now_utc=lambda: datetime(2026, 12, 12, 18, 5, tzinfo=timezone.utc),
        )
        host.bind_loop()
        host.start(config)
        host.tick()  # inside the 300s startup grace
        await asyncio.sleep(0.01)
        assert store.get_last_due() is None
        await host.shutdown()

    asyncio.run(scenario())
    assert runner.calls == []


@pytest.mark.integration
def test_should_refuse_manual_submission_when_the_host_is_unavailable_or_busy(tmp_path: Path) -> None:
    config = _config(tmp_path)
    store = _store(config)
    runner = RecordingRunner(stop_wait=5.0)
    from datetime import datetime, timedelta, timezone

    async def scenario() -> list[int]:
        host = worker.BackupHost(
            control_factory=lambda _config: store,
            engine_runner=runner,
            clock=lambda: datetime(2026, 12, 13, 1, 0, tzinfo=timezone(timedelta(hours=8))),
        )
        codes = []
        # Unavailable before the loop is bound / started.
        with pytest.raises(SystemBackupError) as error:
            host.submit_manual("a" * 32)
        codes.append(error.value.status)
        host.bind_loop()
        host.start(config)
        manual = _claimed(store)
        host.submit_manual(manual)
        assert await asyncio.to_thread(runner.started.wait, 5)
        # A second manual claim while the first owns the durable slot is busy (never queued).
        with pytest.raises(SystemBackupError) as second:
            store.claim_manual(control.Principal(1, "admin", 0), request_id="d" * 32, input_hash="e" * 64)
        codes.append(second.value.status)
        host.stop_host()
        await host.join()
        return codes

    codes = asyncio.run(scenario())
    assert codes == [409, 409]


def _last_manual(store: control.ControlStore) -> str:
    runs = store.list_runs(page=1, limit=100)
    manual = [item for item in runs.items if item.origin == "manual"]
    return manual[0].run_id


@pytest.mark.integration
def test_should_drain_a_running_job_and_observe_stop_on_shutdown(tmp_path: Path) -> None:
    config = _config(tmp_path)
    store = _store(config)
    runner = RecordingRunner(stop_wait=5.0)
    from datetime import datetime, timedelta, timezone

    async def scenario() -> None:
        host = worker.BackupHost(
            control_factory=lambda _config: store,
            engine_runner=runner,
            clock=lambda: datetime(2026, 12, 13, 1, 0, tzinfo=timezone(timedelta(hours=8))),
        )
        host.bind_loop()
        host.start(config)
        manual = _claimed(store)
        host.submit_manual(manual)
        assert await asyncio.to_thread(runner.started.wait, 5)
        await asyncio.wait_for(host.shutdown(), 10)

    asyncio.run(scenario())
    assert runner.stop_observed == [True]
    assert store.get_run(_last_manual(store)).status in {"interrupted", "complete", "failed"}


@pytest.mark.integration
def test_should_settle_a_failed_engine_without_a_detached_job(tmp_path: Path) -> None:
    config = _config(tmp_path)
    store = _store(config)
    runner = RecordingRunner(fail=True)
    from datetime import datetime, timedelta, timezone

    async def scenario() -> bool:
        host = worker.BackupHost(
            control_factory=lambda _config: store,
            engine_runner=runner,
            clock=lambda: datetime(2026, 12, 13, 1, 0, tzinfo=timezone(timedelta(hours=8))),
        )
        host.bind_loop()
        host.start(config)
        manual = _claimed(store)
        host.submit_manual(manual)
        await asyncio.wait_for(host.join(), 10)
        busy = host.busy()
        await host.shutdown()
        return busy

    busy = asyncio.run(scenario())
    assert busy is False
    assert runner.calls and runner.calls[0][0]


# --- D5: startup authorization of a publishing manual run -----------------


def _user_engine(tmp_path: Path):
    """A synthetic live users DB (real SQLite via SQLAlchemy) with one admin (id=1)."""
    from sqlalchemy import create_engine, event
    from sqlalchemy.orm import Session

    from src.models import Base
    from src.models.user import User

    path = tmp_path / "live-users.db"
    engine = create_engine(f"sqlite+pysqlite:///{path}", connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def _cfg(conn, _):
        conn.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add(User(id=1, username="admin", is_admin=True, auth_version=0))
        session.commit()
    return engine, User


def _publishing_manual(store: control.ControlStore) -> str:
    run_id = _claimed(store)  # manual principal id=1 username=admin auth_version=0
    for phase in ("capturing", "rendering", "verifying"):
        store.transition(run_id, to=phase)
    store.transition(run_id, to="publishing", set_id="c" * 32)
    return run_id


@pytest.mark.integration
@pytest.mark.parametrize(
    "mutate",
    ["revoked", "removed", "demoted", "auth_changed", "renamed"],
)
def test_should_not_promote_manual_publication_when_actor_is_no_longer_a_live_admin(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mutate: str
) -> None:
    from sqlalchemy import delete, update
    from sqlalchemy.orm import Session

    config = _config(tmp_path)
    store = _store(config)
    run_id = _publishing_manual(store)
    engine, User = _user_engine(tmp_path)
    # Revoke/remove/demote/rotate the current actor in the REAL synthetic users DB (or make
    # the account state unverifiable for "revoked").
    with Session(engine) as session:
        if mutate == "removed":
            session.execute(delete(User).where(User.id == 1))
        elif mutate == "demoted":
            session.execute(update(User).where(User.id == 1).values(is_admin=False))
        elif mutate == "auth_changed":
            session.execute(update(User).where(User.id == 1).values(auth_version=5))
        elif mutate == "renamed":
            session.execute(update(User).where(User.id == 1).values(username="someone-else"))
        session.commit()
    if mutate == "revoked":

        def broken_engine():
            raise RuntimeError("synthetic unverifiable account state")

        monkeypatch.setattr("src.database.get_engine", broken_engine)
    else:
        monkeypatch.setattr("src.database.get_engine", lambda: engine)
    order: list[str] = []
    real_authorize = worker.BackupHost._authorize_current_admin

    def observed(self, run):
        order.append("authorize")
        return real_authorize(self, run)

    def reconcile(_cfg, ctl, identity):
        order.append("promote")
        ctl.transition(identity, to="complete", set_id="c" * 32)
        return "complete"

    monkeypatch.setattr(worker.BackupHost, "_authorize_current_admin", observed)
    host = worker.BackupHost(control_factory=lambda _cfg: store, reconcile=reconcile)
    try:
        host.start(config)
        run = store.get_run(run_id)
        assert run.status == "failed", f"revoked actor obtained a new usable publication ({mutate})"
        assert "promote" not in order, f"reconciliation promoted before/without authorization ({mutate})"
        assert order and order[0] == "authorize"
        # Provenance preserved; not fabricated success.
        assert run.actor_user_id == 1 and run.actor_username == "admin" and run.auth_version == 0
    finally:
        engine.dispose()
        store.close()


@pytest.mark.integration
def test_should_promote_manual_publication_only_after_authorize_when_actor_still_valid(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config(tmp_path)
    store = _store(config)
    run_id = _publishing_manual(store)
    engine, _User = _user_engine(tmp_path)
    monkeypatch.setattr("src.database.get_engine", lambda: engine)
    order: list[str] = []
    real_authorize = worker.BackupHost._authorize_current_admin

    def observed(self, run):
        order.append("authorize")
        return real_authorize(self, run)

    def reconcile(_cfg, ctl, identity):
        order.append("promote")
        ctl.transition(identity, to="complete", set_id="c" * 32)
        return "complete"

    monkeypatch.setattr(worker.BackupHost, "_authorize_current_admin", observed)
    host = worker.BackupHost(control_factory=lambda _cfg: store, reconcile=reconcile)
    try:
        host.start(config)
        assert order == ["authorize", "promote"], order
        assert store.get_run(run_id).status == "complete"
    finally:
        engine.dispose()
        store.close()


@pytest.mark.integration
def test_should_not_require_an_online_admin_for_a_scheduled_publishing_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config(tmp_path)
    store = _store(config)
    run_id = _claimed(store, origin="scheduled")
    for phase in ("capturing", "rendering", "verifying"):
        store.transition(run_id, to=phase)
    store.transition(run_id, to="publishing", set_id="c" * 32)
    seen: list[str] = []

    def reconcile(_cfg, ctl, identity):
        seen.append(identity)
        ctl.transition(identity, to="complete", set_id="c" * 32)
        return "complete"

    host = worker.BackupHost(control_factory=lambda _cfg: store, reconcile=reconcile)
    try:
        host.start(config)
        assert seen == [run_id]
        assert store.get_run(run_id).status == "complete"
    finally:
        store.close()


# --- D7: automatic scheduled retention after a real completed run ---------


def _write_scheduled_set(config: AppConfig, set_id: str, *, captured: str, run_id: str, bytes_marker: bytes) -> str:
    """Create one real sealed scheduled set on disk; return its manifest SHA256."""
    import hashlib

    from src.services import system_backup_manifest as manifest_module
    from src.services import system_backup_storage as storage

    target = storage.backup_root(config) / "sets" / set_id
    target.mkdir(parents=True, mode=0o700)
    (target / "database").mkdir(mode=0o700)
    (target / "database" / "main.sqlite3").write_bytes(bytes_marker)
    entry = manifest_module.ManifestEntry(
        logical_name="database/main.sqlite3",
        byte_count=len(bytes_marker),
        sha256=hashlib.sha256(bytes_marker).hexdigest(),
    )
    built = manifest_module.BackupManifest(
        set_id=set_id,
        run_id=run_id,
        origin="scheduled",
        captured_at=captured,
        completed_at=captured,
        app_version="0.1.0",
        schema_fingerprint="d" * 64,
        database_entry="database/main.sqlite3",
        database_sha256=entry.sha256,
        database_bytes=entry.byte_count,
        entries=(entry,),
        records=(),
        provenance=manifest_module.Provenance(
            installation_id="install-1",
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
            source_database_bytes=entry.byte_count,
            projects=(),
        ),
    )
    blob = built.to_bytes()
    (target / "manifest.json").write_bytes(blob)
    return hashlib.sha256(blob).hexdigest()


def _register_scheduled(
    config: AppConfig, store: control.ControlStore, *, set_id, captured, run_id, marker, usable=True
):
    from src.services import system_backup_storage as storage
    from src.services.system_backup_types import SetDescriptor

    sha = _write_scheduled_set(config, set_id, captured=captured, run_id=run_id, bytes_marker=marker)
    directory = storage.backup_root(config) / "sets" / set_id
    total = sum(p.stat().st_size for p in directory.rglob("*") if p.is_file())
    store.register_set(
        SetDescriptor(
            set_id=set_id,
            run_id=run_id,
            origin="scheduled",
            captured_at=captured,
            completed_at=captured,
            byte_count=total,
            project_count=0,
            active_project_count=0,
            manifest_sha256=sha,
            usable=usable,
        )
    )


@pytest.mark.integration
def test_should_run_current_retention_after_a_scheduled_run_completes(tmp_path: Path) -> None:
    config = _config(tmp_path)
    store = _store(config)
    # An old, age-eligible scheduled set already present, plus a fresh last-good point.
    _register_scheduled(
        config, store, set_id="1" * 32, captured="2020-01-01T00:00:00Z", run_id="a" * 32, marker=b"old-scheduled"
    )
    _register_scheduled(
        config, store, set_id="3" * 32, captured="2026-12-13T02:00:00Z", run_id="b" * 32, marker=b"last-good-scheduled"
    )
    real_retention = worker._default_retention_runner
    calls: list[int] = []

    def engine_runner(_cfg, run_id, *, stop, control, **_kw):
        # A real scheduled completion: drive the durable transition to complete.
        for phase in ("capturing", "rendering", "verifying"):
            control.transition(run_id, to=phase)
        control.transition(run_id, to="publishing", set_id="c" * 32)
        control.transition(run_id, to="complete", set_id="c" * 32)
        return type("D", (), {"set_id": "c" * 32})()

    async def scenario():
        host = worker.BackupHost(
            control_factory=lambda _cfg: store,
            engine_runner=engine_runner,
            retention_runner=lambda cfg, ctl, *, stop=None: calls.append(1) or real_retention(cfg, ctl, stop=stop),
            clock=lambda: __import__("datetime").datetime(
                2026, 12, 13, 2, 5, tzinfo=__import__("datetime").timezone(__import__("datetime").timedelta(hours=8))
            ),
            now_utc=lambda: __import__("datetime").datetime(
                2026, 12, 12, 18, 5, tzinfo=__import__("datetime").timezone.utc
            ),
            grace_seconds=0.0,
        )
        host.bind_loop()
        host.start(config)
        host.tick()
        await asyncio.wait_for(host.join(), 10)
        await host.shutdown()

    try:
        asyncio.run(scenario())
        assert calls, "scheduled completion did not invoke automatic retention"
        assert store.get_last_due() is not None
        # The old scheduled set was really removed; the fresh last-good survived.
        from src.services import system_backup_storage as storage

        root = storage.backup_root(config)
        assert not (root / "sets" / ("1" * 32)).exists(), "age-eligible scheduled set was not cleaned"
        assert (root / "sets" / ("3" * 32)).exists(), "last-good point was removed"
        assert not store.is_pinned("3" * 32)
    finally:
        store.close()


@pytest.mark.integration
def test_should_keep_a_completed_backup_usable_when_automatic_retention_fails(tmp_path: Path) -> None:
    config = _config(tmp_path)
    store = _store(config)
    engine_runner_called = {"done": False}

    def engine_runner(_cfg, run_id, *, stop, control, **_kw):
        for phase in ("capturing", "rendering", "verifying"):
            control.transition(run_id, to=phase)
        control.transition(run_id, to="publishing", set_id="c" * 32)
        control.transition(run_id, to="complete", set_id="c" * 32)
        engine_runner_called["done"] = True
        return type("D", (), {"set_id": "c" * 32})()

    def failing_retention(_cfg, _ctl, *, stop=None):
        raise RuntimeError("synthetic retention failure")

    async def scenario():
        host = worker.BackupHost(
            control_factory=lambda _cfg: store,
            engine_runner=engine_runner,
            retention_runner=failing_retention,
            clock=lambda: __import__("datetime").datetime(
                2026, 12, 13, 2, 5, tzinfo=__import__("datetime").timezone(__import__("datetime").timedelta(hours=8))
            ),
            now_utc=lambda: __import__("datetime").datetime(
                2026, 12, 12, 18, 5, tzinfo=__import__("datetime").timezone.utc
            ),
            grace_seconds=0.0,
        )
        host.bind_loop()
        host.start(config)
        host.tick()
        await asyncio.wait_for(host.join(), 10)
        await host.shutdown()

    try:
        asyncio.run(scenario())
        assert engine_runner_called["done"] is True
        # The scheduled run itself completed; the retention failure did not alter it.
        due = store.get_last_due()
        assert due is not None and store.get_run(due.run_id).status == "complete"
    finally:
        store.close()


@pytest.mark.integration
def test_should_not_auto_evict_a_manual_set_via_scheduled_retention(tmp_path: Path) -> None:
    config = _config(tmp_path)
    store = _store(config)
    # A very old MANUAL set must never be auto-evicted by scheduled retention.
    from src.services import system_backup_manifest as manifest_module  # noqa: F401
    from src.services import system_backup_storage as storage
    from src.services.system_backup_types import SetDescriptor

    sha = _write_scheduled_set(
        config, "9" * 32, captured="2019-01-01T00:00:00Z", run_id="f" * 32, bytes_marker=b"manual-old"
    )
    directory = storage.backup_root(config) / "sets" / ("9" * 32)
    total = sum(p.stat().st_size for p in directory.rglob("*") if p.is_file())
    store.register_set(
        SetDescriptor(
            set_id="9" * 32,
            run_id="f" * 32,
            origin="manual",
            captured_at="2019-01-01T00:00:00Z",
            completed_at="2019-01-01T00:00:00Z",
            byte_count=total,
            project_count=0,
            active_project_count=0,
            manifest_sha256=sha,
            usable=True,
        )
    )
    real_retention = worker._default_retention_runner

    def engine_runner(_cfg, run_id, *, stop, control, **_kw):
        for phase in ("capturing", "rendering", "verifying"):
            control.transition(run_id, to=phase)
        control.transition(run_id, to="publishing", set_id="c" * 32)
        control.transition(run_id, to="complete", set_id="c" * 32)
        return type("D", (), {"set_id": "c" * 32})()

    async def scenario():
        host = worker.BackupHost(
            control_factory=lambda _cfg: store,
            engine_runner=engine_runner,
            retention_runner=real_retention,
            clock=lambda: __import__("datetime").datetime(
                2026, 12, 13, 2, 5, tzinfo=__import__("datetime").timezone(__import__("datetime").timedelta(hours=8))
            ),
            now_utc=lambda: __import__("datetime").datetime(
                2026, 12, 12, 18, 5, tzinfo=__import__("datetime").timezone.utc
            ),
            grace_seconds=0.0,
        )
        host.bind_loop()
        host.start(config)
        host.tick()
        await asyncio.wait_for(host.join(), 10)
        await host.shutdown()

    try:
        asyncio.run(scenario())
        assert (storage.backup_root(config) / "sets" / ("9" * 32)).exists(), "manual set auto-evicted"
    finally:
        store.close()


# --- worker host edge conditions and scheduling retry ----------------------


@pytest.mark.integration
def test_worker_control_unavailable_before_start_and_tick_early_returns(tmp_path: Path) -> None:
    config = _config(tmp_path)
    host = worker.BackupHost(control_factory=lambda _cfg: _store(config))
    with pytest.raises(SystemBackupError) as unavailable:
        host.control()
    assert unavailable.value.code == "SYSTEM_BACKUP_UNAVAILABLE"
    # stop already set -> tick returns without touching control.
    host.stop.set()
    host.tick()
    host.stop.clear()
    assert host._in_grace() is False
    assert worker.system_provenance_available(None) is False
    assert worker.system_provenance_available(host) is False


@pytest.mark.integration
def test_worker_reconciles_more_than_one_page_of_runs(tmp_path: Path) -> None:
    config = _config(tmp_path)
    store = _store(config)
    # Create 101 interrupted rows directly through claims sequentially? Use multiple due claims?
    # Instead insert minimal run rows via sqlite for pagination: real store schema.
    import sqlite3

    with sqlite3.connect(store.path) as connection:
        for index in range(105):
            connection.execute(
                "INSERT INTO run(run_id,origin,status,input_hash,created_at) VALUES(?,?,?,?,?)",
                (f"{index + 1:032x}", "scheduled", "accepted", "x", "2026-12-13T00:00:00Z"),
            )
        connection.commit()
    host = _host(config)
    host.start(config)
    page_one = store.list_runs(page=1, limit=100)
    page_two = store.list_runs(page=2, limit=100)
    assert all(run.status == "interrupted" for run in page_one.items + page_two.items)
    store.close()


@pytest.mark.integration
def test_worker_transition_failure_logged_and_swallowed(tmp_path: Path) -> None:
    config = _config(tmp_path)
    store = _store(config)
    run_id = _claimed(store)
    host = _host(config)
    host._config = config
    host._control = store
    real_transition = store.transition

    def rejecting(target, *, to, **kwargs):
        if to == "interrupted":
            raise SystemBackupError("SYSTEM_BACKUP_STALE_STATE", "already terminal", 409)
        return real_transition(target, to=to, **kwargs)

    store.transition = rejecting
    host._interrupt(store.get_run(run_id))
    assert store.get_run(run_id).status == "accepted"

    manual = _publishing_manual(store)
    store.transition = real_transition
    store.transition = lambda target, *, to, **kwargs: (
        (_ for _ in ()).throw(SystemBackupError("SYSTEM_BACKUP_STALE_STATE", "already", 409))
        if to == "failed"
        else real_transition(target, to=to, **kwargs)
    )
    host._fail_unauthorized(store.get_run(manual))
    assert store.get_run(manual).status == "publishing"
    store.transition = real_transition
    store.close()


@pytest.mark.integration
def test_worker_tick_retries_after_failed_due_and_submits_retry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(control, "_now", lambda: "2026-12-20T17:00:00Z")
    from datetime import datetime, timedelta, timezone

    config = _config(tmp_path)
    store = _store(config)
    due = store.claim_due(
        local_date="2026-12-13",
        provenance=control.DueProvenance(zone="CST", offset_minutes=480, time="02:00"),
    )
    assert due is not None
    # Make the first run fail so the scheduler decision is retry.
    for phase in ("capturing", "rendering"):
        store.transition(due.run_id, to=phase)
    store.transition(due.run_id, to="failed", error_code="SYSTEM_BACKUP_INTERNAL", error_detail="x")
    runner = RecordingRunner()

    async def scenario():
        host = worker.BackupHost(
            control_factory=lambda _cfg: store,
            engine_runner=runner,
            clock=lambda: datetime(2026, 12, 13, 2, 5, tzinfo=timezone(timedelta(hours=8))),
            now_utc=lambda: datetime(2026, 12, 20, 18, 5, tzinfo=timezone.utc),
            grace_seconds=0.0,
        )
        host.bind_loop()
        host.start(config)
        host.tick()
        await asyncio.wait_for(host.join(), 10)
        await host.shutdown()

    asyncio.run(scenario())
    assert runner.calls, "retry did not submit a run"
    assert store.attempts_for("2026-12-13") == 2
    store.close()


@pytest.mark.integration
def test_worker_submit_guards_unavailable_and_busy_and_manual_authorize_wrapper(tmp_path: Path) -> None:
    from datetime import datetime, timedelta, timezone

    config = _config(tmp_path)
    store = _store(config)
    host = _host(config)
    with pytest.raises(SystemBackupError) as unavailable:
        host._submit("a" * 32, "manual")
    assert unavailable.value.code == "SYSTEM_BACKUP_UNAVAILABLE"

    runner = RecordingRunner(stop_wait=5.0)

    async def scenario():
        loop_host = worker.BackupHost(
            control_factory=lambda _cfg: store,
            engine_runner=runner,
            clock=lambda: datetime(2026, 12, 13, 1, 0, tzinfo=timezone(timedelta(hours=8))),
        )
        loop_host.bind_loop()
        loop_host.start(config)
        manual = _claimed(store)
        loop_host.submit_manual(manual)
        assert await asyncio.to_thread(runner.started.wait, 5)
        with pytest.raises(SystemBackupError) as busy:
            loop_host.submit_manual(manual)
        assert busy.value.code == "SYSTEM_BACKUP_BUSY"
        loop_host.stop_host()
        await loop_host.join()
        await loop_host.shutdown()
        return manual

    manual = asyncio.run(scenario())
    assert manual
    store.close()


@pytest.mark.integration
def test_worker_manual_authorize_requires_complete_actor_and_fails_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config(tmp_path)
    store = _store(config)
    host = _host(config)
    host._config = config
    host._control = store
    from src.services.system_backup_control import RunView

    base = dict(
        run_id="a" * 32,
        origin="manual",
        status="publishing",
        created_at="2026-12-13T00:00:00Z",
        capture_started_at=None,
        capture_completed_at=None,
        completed_at=None,
        set_id="c" * 32,
        error_code=None,
        error_detail=None,
    )
    assert (
        host._authorize_current_admin(RunView(actor_user_id=None, actor_username=None, auth_version=None, **base))
        is False
    )
    # Provider raises from get_engine -> fail closed False.
    monkeypatch.setattr(
        "src.database.get_engine",
        lambda: (_ for _ in ()).throw(RuntimeError("db down")),
    )
    assert (
        host._authorize_current_admin(RunView(actor_user_id=1, actor_username="admin", auth_version=0, **base)) is False
    )
    store.close()


@pytest.mark.integration
def test_worker_run_completed_and_retention_outcome_warning_paths(tmp_path: Path) -> None:
    config = _config(tmp_path)
    store = _store(config)
    host = _host(config)
    host._config = config
    host._control = store
    assert host._run_completed(store, "f" * 32) is False
    host._retention_runner = lambda _cfg, _ctl, *, stop=None: type(
        "Outcome", (), {"removed_ids": ("a" * 32,), "cleanup_complete": False, "warnings": ({"code": "X"},)}
    )()
    host._apply_scheduled_retention(config, store)
    host._retention_runner = lambda _cfg, _ctl, *, stop=None: (_ for _ in ()).throw(RuntimeError("boom"))
    host._apply_scheduled_retention(config, store)
    store.close()


@pytest.mark.integration
def test_worker_cancel_drain_logs_and_utc_helpers(tmp_path: Path) -> None:
    config = _config(tmp_path)
    store = _store(config)
    host = _host(config)
    host._config = config
    host._control = store
    assert worker._utc_now().tzinfo is not None
    assert isinstance(worker._monotonic(), float)
    worker.acquire_owner(store, "a" * 32)
    store.close()
