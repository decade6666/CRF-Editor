"""Synthetic helpers for C8 lifecycle tests (no real paths, data, or credentials)."""

from __future__ import annotations

import asyncio
import json
import os
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Iterator

from src.config import AppConfig, DatabaseConfig, StorageConfig


def make_lifecycle_config(
    root: Path,
    *,
    db_dir: str = "data",
    upload_dir: str = "uploads",
    history_dir: str | None = None,
    backup_root: Path | None = None,
) -> AppConfig:
    """Build a synthetic AppConfig whose roots are all inside ``root``."""
    root.mkdir(parents=True, exist_ok=True)
    os.chmod(root, 0o700)
    storage_kwargs: dict[str, str] = {"upload_path": str(root / upload_dir)}
    if backup_root is not None:
        storage_kwargs["system_backup_path"] = str(backup_root)
    if history_dir is not None:
        storage_kwargs["design_history_path"] = str(root / history_dir)
    return AppConfig(
        database=DatabaseConfig(path=str(root / db_dir / "crf_editor.db")),
        storage=StorageConfig(**storage_kwargs),
    )


def prepare_private_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    os.chmod(path, 0o700)
    return path


def write_business_db_placeholder(config: AppConfig, content: bytes = b"synthetic-business-db") -> Path:
    db_path = Path(config.db_path)
    prepare_private_dir(db_path.parent)
    db_path.write_bytes(content)
    os.chmod(db_path, 0o600)
    return db_path


def snapshot_tree(directory: Path) -> dict[str, tuple[bytes, int, int, str]]:
    """Snapshot immediate file entries (bytes, inode, nlink, mode) for mutation checks."""
    result: dict[str, tuple[bytes, int, int, str]] = {}
    if not directory.exists():
        return result
    for entry in sorted(directory.iterdir()):
        info = entry.lstat()
        target = entry if entry.is_symlink() else entry
        if target.is_file() and not target.is_symlink():
            data = target.read_bytes()
        elif target.is_symlink():
            data = os.readlink(target).encode()
        else:
            data = b""
        result[entry.name] = (data, info.st_ino, info.st_nlink, oct(info.st_mode))
    return result


def enable_synthetic_production(monkeypatch: Any) -> None:
    """Enable the documented recovery capability for hermetic synthetic tests only.

    Uses no real config/secret values; the session auth secret comes from conftest.
    """
    import sys

    monkeypatch.setenv("CRF_ENV", "production")
    monkeypatch.setattr(sys, "argv", ["main.py"])


def initialize_installation(config: AppConfig) -> Any:
    """Create a real SQLite placeholder DB and initialize anchors via the real provider."""
    db_path = Path(config.db_path)
    prepare_private_dir(db_path.parent)
    if not db_path.exists():
        connection = sqlite3.connect(str(db_path))
        connection.close()
        os.chmod(db_path, 0o600)
    from src.services.system_recovery_bootstrap import initialize_hermetic_installation

    return initialize_hermetic_installation(config)


def create_accepted_request(config: AppConfig, request_id: str = "a" * 32) -> str:
    """Create one real accepted restore request in the hermetic control DB."""
    from src.services import system_recovery_generation as generation
    from src.services import system_recovery_types as recovery_types
    from src.services.system_recovery_control import SystemRecoveryControl

    inspection = generation.inspect_installation(config)
    assert inspection.snapshot is not None
    actor = recovery_types.RecoveryActor(
        user_id=1,
        username="admin",
        auth_version=3,
        generation=inspection.snapshot.generation,
    )
    proof = recovery_types.TargetAdminProof(
        target_user_id=7,
        target_username="backup-admin",
        verified_at="2026-12-17T12:00:00Z",
    )
    control = SystemRecoveryControl(config)
    try:
        seed_full_set_review_metadata(config, "c" * 32)
        publication = control.publish_review(
            actor,
            target_kind="full_set",
            target_id="c" * 32,
            expected_manifest_sha256="d" * 64,
            compatibility_digest="e" * 64,
            contract_digest="f" * 64,
            proof=proof,
        )
        accepted = control.accept_request(
            actor,
            request_id=request_id,
            review_id=publication.review.review_id,
            token=publication.token,
            target_kind="full_set",
            target_id="c" * 32,
            expected_manifest_sha256="d" * 64,
            compatibility_digest="e" * 64,
            contract_digest="f" * 64,
        )
    finally:
        control.close()
    return accepted.request.request_id


def replace_lifecycle_lock(db_path: str | Path, lock_name: str = "crf-recovery-lifecycle.lock") -> None:
    """Replace the lock path with a fresh inode (synthetic same-UID tamper for tests)."""
    lock_path = Path(db_path).parent / lock_name
    lock_path.unlink()
    descriptor = os.open(lock_path, os.O_RDWR | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
    os.close(descriptor)


def run_application(config: AppConfig, callbacks: Any = None) -> Any:
    """Run B's async application bootstrap synchronously."""
    from src.services.system_recovery_bootstrap import start_application

    return asyncio.run(start_application(config, callbacks=callbacks))


def wait_until(predicate: Callable[[], bool], *, timeout: float = 2.0, interval: float = 0.005) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(interval)
    if not predicate():
        raise AssertionError("condition was not met before timeout")


class BlockingWorker:
    """Real thread job that blocks until released and records lifecycle events."""

    def __init__(self) -> None:
        self.started = threading.Event()
        self.release = threading.Event()
        self.finished = threading.Event()
        self.thread: threading.Thread | None = None

    def __call__(self) -> str:
        self.started.set()
        self.release.wait(timeout=10.0)
        self.finished.set()
        return "done"


@contextmanager
def isolated_engine(monkeypatch: Any, config: AppConfig) -> Iterator[Any]:
    """Temporarily point ``src.database`` at ``config`` and restore its engine global."""
    import src.database as database

    previous_engine = database._engine
    previous_stats = getattr(database, "_engine_stats", None)
    previous_counts = getattr(database, "_engine_fd_sources", None)
    database._engine = None
    if hasattr(database, "_engine_stats"):
        database._engine_stats = None
    if hasattr(database, "_engine_fd_sources"):
        database._engine_fd_sources = None
    monkeypatch.setattr(database, "get_config", lambda: config)
    try:
        yield database
    finally:
        current = database._engine
        if current is not None:
            current.dispose()
        database._engine = previous_engine
        if hasattr(database, "_engine_stats"):
            database._engine_stats = previous_stats
        if hasattr(database, "_engine_fd_sources"):
            database._engine_fd_sources = previous_counts


def open_raw_sqlite_handle(db_path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(str(db_path), timeout=5.0, isolation_level=None)
    connection.execute("SELECT 1").fetchone()
    return connection


def json_body(response: Any) -> dict[str, Any]:
    data = response.content
    return json.loads(data.decode("utf-8"))


class StagedCallbacks:
    """Fake C/D callbacks with explicit behavior for startup recovery seam tests."""

    def __init__(
        self, *, storage: Callable[[Any], Any] | None = None, auth: Callable[[Any], Any] | None = None
    ) -> None:
        self.storage_calls: list[Any] = []
        self.auth_calls: list[Any] = []
        self._storage = storage
        self._auth = auth

    async def resume_startup(self, context: Any) -> Any:
        self.storage_calls.append(context)
        if self._storage is None:
            return None
        return self._storage(context)

    async def verify_readiness(self, context: Any) -> Any:
        self.auth_calls.append(context)
        if self._auth is None:
            return None
        return self._auth(context)


def seed_full_set_review_metadata(
    config: AppConfig,
    set_id: str,
    *,
    manifest_sha256: str = "d" * 64,
    run_id: str | None = None,
    origin: str = "manual",
) -> None:
    """Test-only synthetic complete run + sealed catalog metadata; no pin, owner, file or origin claim."""
    import hashlib

    from src.services.system_backup_control import ControlStore
    from src.services.system_backup_types import SetDescriptor
    from tests.recovery_control_helpers import direct_control_connect

    control_path = Path(os.path.abspath(config.system_backup_root)) / "control.sqlite3"
    assert control_path.is_file(), "initialized control required before seeding review metadata"
    synthetic_run_id = (
        run_id
        if run_id is not None
        else hashlib.sha256(b"synthetic-review-run:" + set_id.encode("utf-8")).hexdigest()[:32]
    )
    captured_at = "2026-12-17T12:00:00Z"
    completed_at = "2026-12-17T12:01:00Z"
    input_hash = "c" * 64
    expected_catalog = (
        set_id,
        synthetic_run_id,
        origin,
        captured_at,
        completed_at,
        10,
        0,
        0,
        manifest_sha256,
        1,
        "[]",
        1,
    )
    expected_run = (
        synthetic_run_id,
        origin,
        "complete",
        None,
        None,
        None,
        None,
        input_hash,
        captured_at,
        None,
        None,
        completed_at,
        set_id,
        None,
        None,
    )
    connection = direct_control_connect(config)
    try:
        tables = {row["name"] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        required_tables = {
            "policy",
            "run",
            "owner",
            "due",
            "set_catalog",
            "pin",
            "tombstone",
            "recovery_install",
            "recovery_generation",
        }
        assert required_tables <= tables, "initialized control schema required"
        install = connection.execute("SELECT state FROM recovery_install WHERE id = 1").fetchone()
        generation = connection.execute("SELECT active_generation FROM recovery_generation WHERE id = 1").fetchone()
        policy = connection.execute("SELECT id FROM policy WHERE id = 1").fetchone()
        assert install is not None and install["state"] == "initialized"
        assert generation is not None and policy is not None
        tombstone = connection.execute("SELECT set_id FROM tombstone WHERE set_id = ? LIMIT 1", (set_id,)).fetchone()
        assert tombstone is None, "contradictory tombstone row for synthetic review metadata"
        catalog_rows = connection.execute(
            "SELECT set_id, run_id, origin, captured_at, completed_at, byte_count, project_count,"
            " active_project_count, manifest_sha256, usable, protected_reasons, cleanup_complete"
            " FROM set_catalog WHERE set_id = ?",
            (set_id,),
        ).fetchall()
        assert len(catalog_rows) <= 1, "duplicate catalog rows for synthetic review metadata"
        if catalog_rows:
            assert tuple(catalog_rows[0]) == expected_catalog, "contradictory catalog row for synthetic metadata"
        run_rows = connection.execute(
            "SELECT run_id, origin, status, actor_user_id, actor_username, auth_version, request_id,"
            " input_hash, created_at, capture_started_at, capture_completed_at, completed_at, set_id,"
            " error_code, error_detail FROM run WHERE run_id = ?",
            (synthetic_run_id,),
        ).fetchall()
        assert len(run_rows) <= 1, "duplicate run rows for synthetic review metadata"
        if run_rows:
            assert tuple(run_rows[0]) == expected_run, "contradictory run row for synthetic metadata"
        assert bool(catalog_rows) == bool(run_rows), "partial synthetic review metadata"
        if not run_rows:
            connection.execute(
                "INSERT INTO run(run_id, origin, status, actor_user_id, actor_username, auth_version,"
                " request_id, input_hash, created_at, capture_started_at, capture_completed_at,"
                " completed_at, set_id, error_code, error_detail)"
                " VALUES(?, ?, 'complete', NULL, NULL, NULL, NULL, ?, ?, NULL, NULL, ?, ?, NULL, NULL)",
                (synthetic_run_id, origin, input_hash, captured_at, completed_at, set_id),
            )
    finally:
        connection.close()
    if not catalog_rows:
        store = ControlStore(config)
        try:
            store.register_set(
                SetDescriptor(
                    set_id=set_id,
                    run_id=synthetic_run_id,
                    origin=origin,
                    captured_at=captured_at,
                    completed_at=completed_at,
                    byte_count=10,
                    project_count=0,
                    active_project_count=0,
                    manifest_sha256=manifest_sha256,
                    usable=True,
                )
            )
        finally:
            store.close()


def admit_registered_full_set(config: AppConfig, set_id: str) -> None:
    """Test-only: add one matching complete synthetic run to an already registered sealed catalog."""
    from tests.recovery_control_helpers import direct_control_connect

    control_path = Path(os.path.abspath(config.system_backup_root)) / "control.sqlite3"
    assert control_path.is_file(), "initialized control required before admitting registered set"
    connection = direct_control_connect(config)
    try:
        tables = {row["name"] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        required_tables = {
            "policy",
            "run",
            "owner",
            "due",
            "set_catalog",
            "pin",
            "tombstone",
            "recovery_install",
            "recovery_generation",
        }
        assert required_tables <= tables, "initialized control schema required"
        install = connection.execute("SELECT state FROM recovery_install WHERE id = 1").fetchone()
        generation = connection.execute("SELECT active_generation FROM recovery_generation WHERE id = 1").fetchone()
        policy = connection.execute("SELECT id FROM policy WHERE id = 1").fetchone()
        assert install is not None and install["state"] == "initialized"
        assert generation is not None and policy is not None
        tombstone = connection.execute("SELECT set_id FROM tombstone WHERE set_id = ? LIMIT 1", (set_id,)).fetchone()
        assert tombstone is None, "registered full set is tombstoned"
        catalog_rows = connection.execute(
            "SELECT set_id, run_id, origin, manifest_sha256, captured_at, completed_at, usable,"
            " cleanup_complete FROM set_catalog WHERE set_id = ?",
            (set_id,),
        ).fetchall()
        assert len(catalog_rows) == 1, "sealed catalog registration required before run admission"
        catalog = catalog_rows[0]
        assert catalog["usable"] == 1 and catalog["cleanup_complete"] == 1
        run_id = catalog["run_id"]
        origin = catalog["origin"]
        captured_at = catalog["captured_at"]
        completed_at = catalog["completed_at"]
        input_hash = "c" * 64
        expected_run = (
            run_id,
            origin,
            "complete",
            None,
            None,
            None,
            None,
            input_hash,
            captured_at,
            None,
            None,
            completed_at,
            set_id,
            None,
            None,
        )
        run_rows = connection.execute(
            "SELECT run_id, origin, status, actor_user_id, actor_username, auth_version, request_id,"
            " input_hash, created_at, capture_started_at, capture_completed_at, completed_at, set_id,"
            " error_code, error_detail FROM run WHERE run_id = ?",
            (run_id,),
        ).fetchall()
        assert len(run_rows) <= 1, "duplicate run rows for registered full set"
        if run_rows:
            assert tuple(run_rows[0]) == expected_run, "conflicting run row for registered full set"
        else:
            connection.execute(
                "INSERT INTO run(run_id, origin, status, actor_user_id, actor_username, auth_version,"
                " request_id, input_hash, created_at, capture_started_at, capture_completed_at,"
                " completed_at, set_id, error_code, error_detail)"
                " VALUES(?, ?, 'complete', NULL, NULL, NULL, NULL, ?, ?, NULL, NULL, ?, ?, NULL, NULL)",
                (run_id, origin, input_hash, captured_at, completed_at, set_id),
            )
    finally:
        connection.close()


@contextmanager
def protection_ready_full_set_service(
    tmp_path: Path, monkeypatch: Any, *, set_id: str = "a" * 32, request_id: str = "2" * 32
) -> Iterator[tuple[Any, ...]]:
    """Yield a real synthetic protection_verified full-set recovery service case.

    Composes existing shared helpers and real control/types/service APIs only; no
    existing test modules are imported. Yields (config, control, service, request_id,
    set_id, session). Closes owned control then shuts the session down even on failure;
    performs no file deletion.
    """
    from src.services.system_recovery_control import SystemRecoveryControl
    from src.services.system_recovery_service import RecoverySecurityCallbacks, SystemRecoveryService
    from src.services.system_recovery_types import RecoveryActor, TargetAdminProof
    from src.services.system_recovery_verify import configured_installation_id
    from tests.recovery_storage_helpers import (
        make_config,
        manifest_sha256,
        seed_business_database,
        write_sealed_full_set,
    )

    config = make_config(tmp_path / "current")
    seed_business_database(config, project_revisions={1: 5}, target_admin=False)
    source_config = make_config(tmp_path / "source")
    source = seed_business_database(source_config, project_revisions={1: 9, 2: 3}, target_admin=True)
    enable_synthetic_production(monkeypatch)
    snapshot = initialize_installation(config)
    directory = write_sealed_full_set(
        config,
        source,
        set_id=set_id,
        installation_id_override=configured_installation_id(config),
    )
    digest = manifest_sha256(directory)
    session = run_application(config)
    control = None
    try:
        assert session.mode == "normal", session.reason_code
        control = SystemRecoveryControl(config)
        admit_registered_full_set(config, set_id)
        actor = RecoveryActor(user_id=1, username="synthetic-admin", auth_version=7, generation=snapshot.generation)
        proof = TargetAdminProof(target_user_id=2, target_username="backup-admin", verified_at="2026-12-17T12:00:00Z")
        publication = control.publish_review(
            actor,
            target_kind="full_set",
            target_id=set_id,
            expected_manifest_sha256=digest,
            compatibility_digest="e" * 64,
            contract_digest="d" * 64,
            proof=proof,
        )
        control.accept_request(
            actor,
            request_id=request_id,
            review_id=publication.review.review_id,
            token=publication.token,
            target_kind="full_set",
            target_id=set_id,
            expected_manifest_sha256=digest,
            compatibility_digest="e" * 64,
            contract_digest="d" * 64,
        )
        control.transition_request(request_id, to_phase="admission_closed")
        control.transition_request(request_id, to_phase="quiescent")

        def inert_callback(*args: Any, **kwargs: Any) -> Any:
            raise AssertionError("staging unexpectedly invoked activation security callback")

        callbacks = RecoverySecurityCallbacks(
            soft_revoke_agent_credentials=inert_callback,
            verify_admin_readiness=inert_callback,
        )
        service = SystemRecoveryService(config, session=session, control=control, callbacks=callbacks)
        protection = service.create_pre_protection(request_id)
        assert protection.protection_id
        yield config, control, service, request_id, set_id, session
    finally:
        try:
            if control is not None:
                control.close()
        finally:
            session.shutdown()
