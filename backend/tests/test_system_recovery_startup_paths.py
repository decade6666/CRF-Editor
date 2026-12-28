"""Ordinary startup on unsupported layouts and fail-closed lock checks."""

from __future__ import annotations

import errno
import logging
import os
import sqlite3
import stat
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

import src.config as config_module
from src.config import AppConfig, DatabaseConfig, StorageConfig
from src.services import system_backup_control as backup_control
from src.services import system_recovery_auth as auth
from src.services import system_recovery_bootstrap as bootstrap
from src.services.auth_service import hash_password
from src.services.system_backup_control import ControlStore
from src.services.system_backup_worker import BackupHost
from src.services.system_recovery_control import SystemRecoveryControl
from tests.recovery_lifecycle_helpers import (
    enable_synthetic_production,
    initialize_installation,
    isolated_engine,
    make_lifecycle_config,
    prepare_private_dir,
    run_application,
    snapshot_tree,
    write_business_db_placeholder,
)

from tests.recovery_storage_helpers import seed_business_database, write_sealed_full_set

pytestmark = pytest.mark.integration


def _foreign_owner(monkeypatch: pytest.MonkeyPatch, path: Path) -> None:
    identity = path.stat()
    real = os.fstat

    def inspect(fd: int) -> os.stat_result:
        info = real(fd)
        if os.path.samestat(identity, info):
            return os.stat_result((*info[:4], os.geteuid() + 1, *info[5:]))
        return info

    monkeypatch.setattr(os, "fstat", inspect)


def _assert_mode(config: AppConfig, blocked: bool, reason: str) -> None:
    session = run_application(config)
    try:
        if blocked:
            assert session.mode == "blocked"
            assert session.reason_code == reason
            assert not session.starts_business
            return
        assert (session.mode, session.state, session.reason_code) == ("normal_unavailable", "unavailable", reason)
        assert session.starts_business and session.lock is None and not session.capability.available
        assert session.bind_recovery_auth().resolve().mode == auth.MODE_LEGACY_UNAVAILABLE
        with pytest.raises(bootstrap.RecoveryCapabilityUnavailable):
            session.require_recovery_capability()
    finally:
        assert session.shutdown().closed


@pytest.mark.parametrize("initialized", [False, True])
@pytest.mark.parametrize("layout", ["foreign", "shared", "data_link", "logos_link", "lock", "backup", "overlap"])
def test_layout_refusal_should_spare_only_pre_recovery_installs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, initialized: bool, layout: str
) -> None:
    root = tmp_path / "install"
    config = make_lifecycle_config(root)
    db = write_business_db_placeholder(config)
    if initialized:
        initialize_installation(config)
    if layout == "shared":
        root.chmod(0o775)
    elif layout == "foreign":
        _foreign_owner(monkeypatch, root)
    elif layout == "data_link":
        db.parent.rename(root / "actual")
        db.parent.symlink_to(root / "actual", target_is_directory=True)
    elif layout == "logos_link":
        (prepare_private_dir(root / "uploads") / "logos").symlink_to(db.parent, target_is_directory=True)
    elif layout == "lock":
        lock = db.parent / bootstrap.LOCK_NAME
        lock.touch(mode=0o600)
        _foreign_owner(monkeypatch, lock)
    elif layout == "backup":
        _foreign_owner(monkeypatch, prepare_private_dir(Path(config.system_backup_root)))
    else:
        config.storage.system_backup_path = str(root / "uploads" / "logos" / "backups")
    before = set(root.rglob("*"))
    _assert_mode(config, initialized, "path_overlap" if layout == "overlap" else "unsafe_path")
    assert set(root.rglob("*")) == before


@pytest.mark.parametrize("partial", [False, True])
@pytest.mark.parametrize("error", [errno.ENOSPC, errno.EACCES])
def test_storage_failure_should_release_lock_only_before_preparation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, partial: bool, error: int
) -> None:
    config = make_lifecycle_config(tmp_path / "install")
    db = write_business_db_placeholder(config)

    def fail(*args: Any, **kwargs: Any) -> None:
        raise OSError(error, "storage unavailable")

    monkeypatch.setattr(bootstrap.generation, "_write_marker" if partial else "_run_legacy_initialize", fail)
    _assert_mode(config, partial, "initialize_failed")
    assert not (db.parent / bootstrap.MARKER_NAME).exists()
    assert (Path(config.system_backup_root) / "control.sqlite3").exists() == partial
    bootstrap.acquire_process_lock(db).release()


@pytest.mark.parametrize("evidence", ["c7", "c8", "broken", "recovery", "data", "uploads", "history", "marker"])
def test_linked_layout_should_check_real_control_and_all_artifact_parents(tmp_path: Path, evidence: str) -> None:
    root = tmp_path / "install"
    config = make_lifecycle_config(root, history_dir="history")
    data = prepare_private_dir(root / "actual")
    (root / "data").symlink_to(data, target_is_directory=True)
    backup = prepare_private_dir(Path(config.system_backup_root))
    control = backup / "control.sqlite3"
    if evidence in {"c7", "c8", "recovery"}:
        store = ControlStore(config)
        try:
            store.initialize()
        finally:
            store.close()
        if evidence == "c8":
            with closing(sqlite3.connect(control)) as connection:
                connection.execute("CREATE TABLE recovery_install(id INTEGER)")
        elif evidence == "recovery":
            (backup / "recovery").mkdir()
    elif evidence == "broken":
        control.write_bytes(b"not a database")
    elif evidence == "marker":
        (data / bootstrap.MARKER_NAME).touch()
    else:
        parent = data if evidence == "data" else prepare_private_dir(root / evidence)
        (parent / "objects.crf-recovery-stage-leftover").mkdir()
    before = set(root.rglob("*"))
    _assert_mode(config, evidence != "c7", "unsafe_path")
    assert set(root.rglob("*")) == before


@pytest.mark.parametrize("shared", [True, False])
def test_lifespan_should_keep_login_and_ordinary_requests_working(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, shared: bool
) -> None:
    import main
    from src import background_jobs

    root = tmp_path / "install"
    config = make_lifecycle_config(root)
    prepare_private_dir(Path(config.db_path).parent)
    if shared:
        root.chmod(0o775)
    monkeypatch.setattr(main.config_module, "get_config", lambda: config)
    monkeypatch.setattr(main, "get_config", lambda: config)
    monkeypatch.setattr(main, "_setup_app_logging", lambda: None)
    started = []
    start = background_jobs.start_background_jobs

    def observe(app: Any) -> None:
        started.append(app)
        start(app)

    monkeypatch.setattr(background_jobs, "start_background_jobs", observe)
    with isolated_engine(monkeypatch, config), TestClient(main.app) as client:
        session = main.app.state.recovery_session
        assert session.mode == ("normal_unavailable" if shared else "normal")
        assert started == [main.app]
        password = "-".join(("synthetic", "fixture", "pass"))
        with closing(sqlite3.connect(config.db_path, isolation_level=None)) as connection:
            connection.execute(
                "INSERT INTO user(username,hashed_password,is_admin,auth_version) VALUES('fixture',?,1,1)",
                (hash_password(password),),
            )
        login = client.post("/api/auth/login", json={"username": "fixture", "password": password})
        assert login.status_code == 200
        headers = {"Authorization": "Bearer " + login.json()["access_token"]}
        assert client.get("/api/projects", headers=headers).status_code == 200
        if shared:
            base = "/api/admin/system-recovery"
            result = client.get(base + "/capability", headers=headers)
            assert result.status_code == 200
            assert result.json()["available"] is False and result.json()["reason"] == "unsafe_path"
            target = {"target_kind": "full_set", "target_id": "1" * 32, "expected_manifest_sha256": "2" * 64}
            preview = dict(target, admin_username="fixture", admin_password=password)
            confirm = dict(
                target,
                review_id="3" * 32,
                request_id="4" * 32,
                token="fixture",
                compatibility_digest="5" * 64,
                contract_digest="6" * 64,
                confirmed=True,
            )
            for action, body in (("preview", preview), ("confirm", confirm)):
                assert client.post(f"{base}/{action}", headers=headers, json=body).status_code == 409
            assert not Path(config.system_backup_root).exists()
        else:
            _fail_once(monkeypatch, session.lock.fd, errno.EMFILE)
            denied = client.get("/api/projects", headers=headers)
            assert denied.status_code == 503 and denied.headers["cache-control"] == "no-store"
            assert client.get("/api/projects", headers=headers).status_code == 200


def _fail_once(monkeypatch: pytest.MonkeyPatch, descriptor: int, error: int) -> None:
    real = os.fstat

    def check(fd: int) -> os.stat_result:
        if fd == descriptor:
            monkeypatch.setattr(os, "fstat", real)
            raise OSError(error, "lock check failed")
        return real(fd)

    monkeypatch.setattr(os, "fstat", check)


@pytest.mark.parametrize("error", [errno.EMFILE, errno.ENFILE, errno.ENOMEM, errno.EINTR, errno.EIO, None])
def test_lock_checks_should_only_recover_from_transient_resource_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: int | None
) -> None:
    config = make_lifecycle_config(tmp_path / "install")
    initialize_installation(config)
    session = run_application(config)
    try:
        binding = session.bind_recovery_auth()
        before = binding.resolve()
        path = session.lock.path
        if error is None:
            path.rename(path.with_suffix(".original"))
            path.touch(mode=0o600)
        else:
            _fail_once(monkeypatch, session.lock.fd, error)
        with pytest.raises(auth.RecoveryAuthError):
            binding.resolve()
        if error in (None, errno.EIO):
            if error is None:
                path.rename(path.with_suffix(".replacement"))
                path.with_suffix(".original").rename(path)
            assert not session.controller.snapshot().admission_open
            with pytest.raises(auth.RecoveryAuthError):
                binding.resolve()
        else:
            assert session.controller.snapshot().admission_open
            assert binding.resolve() == before
    finally:
        assert session.shutdown().closed


@pytest.mark.parametrize("unreadable", ["uploads", "backup"])
def test_unreadable_state_directory_should_block_fresh_layout(tmp_path: Path, unreadable: str) -> None:
    root = tmp_path / "install"
    config = make_lifecycle_config(root)
    write_business_db_placeholder(config)
    target = prepare_private_dir(root / "uploads")
    if unreadable == "backup":
        target = prepare_private_dir(Path(config.system_backup_root))
    data = Path(config.db_path).parent
    data.rename(root / "actual")
    data.symlink_to(root / "actual", target_is_directory=True)
    target.chmod(0o000)
    try:
        _assert_mode(config, True, "unsafe_path")
    finally:
        target.chmod(0o700)


@pytest.mark.parametrize("c8", [True, False])
def test_active_control_wal_should_only_block_for_c8_tables(tmp_path: Path, c8: bool) -> None:
    root = tmp_path / "install"
    config = make_lifecycle_config(root)
    write_business_db_placeholder(config)
    store = ControlStore(config)
    try:
        store.initialize()
    finally:
        store.close()
    control = Path(config.system_backup_root) / "control.sqlite3"
    connection = sqlite3.connect(str(control), isolation_level=None)
    try:
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA wal_autocheckpoint=0")
        if c8:
            connection.execute("CREATE TABLE recovery_install(id INTEGER)")
        data = Path(config.db_path).parent
        data.rename(root / "actual")
        data.symlink_to(root / "actual", target_is_directory=True)
        immutable = sqlite3.connect(control.as_uri() + "?mode=ro&immutable=1", uri=True)
        try:
            tables = {row[0] for row in immutable.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        finally:
            immutable.close()
        assert "recovery_install" not in tables
        assert Path(str(control) + "-wal").exists()
        before = set(root.rglob("*"))
        assert bootstrap._recovery_state_present(config) is c8
        assert set(root.rglob("*")) == before
        _assert_mode(config, c8, "unsafe_path")
        assert set(root.rglob("*")) == before
    finally:
        connection.close()


def test_second_start_after_normal_unavailable_should_not_keep_a_lock(tmp_path: Path) -> None:
    root = tmp_path / "install"
    config = make_lifecycle_config(root)
    write_business_db_placeholder(config)
    root.chmod(0o775)
    try:
        for _ in range(2):
            session = run_application(config)
            try:
                assert (session.mode, session.state, session.reason_code) == (
                    "normal_unavailable",
                    "unavailable",
                    "unsafe_path",
                )
                assert session.lock is None
            finally:
                assert session.shutdown().closed
        assert not (Path(config.db_path).parent / bootstrap.MARKER_NAME).exists()
        assert not Path(config.system_backup_root).exists()
    finally:
        root.chmod(0o700)
    session = run_application(config)
    try:
        assert session.mode == "normal"
    finally:
        assert session.shutdown().closed


@pytest.mark.parametrize("evidence", [None, "recovery", "control_c8"])
def test_symlinked_backup_root_should_be_inspected_through_link(tmp_path: Path, evidence: str | None) -> None:
    root = tmp_path / "install"
    actual = prepare_private_dir(root / "actual_backups")
    config = make_lifecycle_config(root, backup_root=root / "linked_backups")
    write_business_db_placeholder(config)
    (root / "linked_backups").symlink_to(actual, target_is_directory=True)
    if evidence == "recovery":
        (actual / "recovery").mkdir()
    elif evidence == "control_c8":
        connection = sqlite3.connect(str(actual / "control.sqlite3"))
        try:
            connection.execute("CREATE TABLE recovery_install(id INTEGER)")
            connection.commit()
        finally:
            connection.close()
    before = set(root.rglob("*"))
    _assert_mode(config, evidence is not None, "unsafe_path")
    assert set(root.rglob("*")) == before


@pytest.mark.parametrize("error", [errno.EMFILE, errno.ENFILE, errno.ENOMEM, errno.EINTR])
def test_transient_lock_error_should_refuse_verify_and_startup_without_replacing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: int
) -> None:
    config = make_lifecycle_config(tmp_path / "install")
    initialize_installation(config)
    handle = bootstrap.acquire_process_lock(config.db_path)
    try:
        _fail_once(monkeypatch, handle.fd, error)
        with pytest.raises(bootstrap.ProcessLockCheckUnavailable) as exc_info:
            handle.verify()
        assert exc_info.value.reason_code == "lock_check_unavailable"
        handle.verify()
    finally:
        handle.release()

    real_acquire = bootstrap.acquire_process_lock

    def acquire_and_fail(db_path: Any) -> Any:
        acquired = real_acquire(db_path)
        _fail_once(monkeypatch, acquired.fd, error)
        return acquired

    monkeypatch.setattr(bootstrap, "acquire_process_lock", acquire_and_fail)
    session = run_application(config)
    try:
        assert session.mode == "blocked"
        assert session.reason_code == "lock_check_unavailable"
        assert not session.starts_business
    finally:
        assert session.shutdown().closed
    monkeypatch.setattr(bootstrap, "acquire_process_lock", real_acquire)
    again = run_application(config)
    try:
        assert again.mode == "normal"
    finally:
        assert again.shutdown().closed


def _paths_under(base: Path) -> AppConfig:
    return AppConfig(
        database=DatabaseConfig(path=str(base / "data" / "crf_editor.db")),
        storage=StorageConfig(
            upload_path=str(base / "uploads"),
            design_history_path=str(base / "history"),
            system_backup_path=str(base / "backups"),
        ),
    )


@pytest.mark.parametrize("kind", ["ancestor", "chain", "relative", "loop", "backup_root"])
def test_broken_link_in_configured_path_should_be_uncertain(tmp_path: Path, kind: str) -> None:
    root = prepare_private_dir(tmp_path / "install")
    if kind == "backup_root":
        config = make_lifecycle_config(root)
        write_business_db_placeholder(config)
        backup_link = root / "backup_link"
        backup_link.symlink_to(tmp_path / "missing_disk" / "backups", target_is_directory=True)
        config.storage.system_backup_path = str(backup_link / "system_backups")
        assert bootstrap._recovery_state_present(config) is True
        _assert_mode(config, True, "unsafe_path")
        return
    base = root / "linked"
    if kind == "ancestor":
        base.symlink_to(tmp_path / "missing_disk" / "crf", target_is_directory=True)
    elif kind == "chain":
        (root / "second").symlink_to(tmp_path / "missing_disk" / "crf", target_is_directory=True)
        base.symlink_to(root / "second", target_is_directory=True)
    elif kind == "relative":
        base.symlink_to(Path("missing_dir") / "crf", target_is_directory=True)
    else:
        other = root / "other"
        base.symlink_to(other, target_is_directory=True)
        other.symlink_to(base, target_is_directory=True)
    config = _paths_under(base)
    assert bootstrap._recovery_state_present(config) is True
    if kind == "loop":
        assert bootstrap._unresolved_symlink(Path(config.database.path) / "data" / "crf_editor.db") is True
        return
    _assert_mode(config, True, "unsafe_path")
    assert not (tmp_path / "missing_disk").exists()


@pytest.mark.parametrize("missing_dir", [False, True])
def test_symlink_database_file_with_missing_target_should_block(tmp_path: Path, missing_dir: bool) -> None:
    root = prepare_private_dir(tmp_path / "install")
    config = make_lifecycle_config(root)
    data = prepare_private_dir(Path(config.db_path).parent)
    target = tmp_path / "missing_disk" / "crf_editor.db" if missing_dir else data / "missing_target.db"
    Path(config.db_path).symlink_to(target)
    assert bootstrap._recovery_state_present(config) is True
    _assert_mode(config, True, "unsafe_path")


def test_symlink_database_file_with_marker_beside_real_file_should_block(tmp_path: Path) -> None:
    root = prepare_private_dir(tmp_path / "install")
    config = make_lifecycle_config(root)
    prepare_private_dir(Path(config.db_path).parent)
    real = prepare_private_dir(root / "real_data")
    real_db = real / "crf_editor.db"
    real_db.write_bytes(b"synthetic-business-db")
    os.chmod(real_db, 0o600)
    marker = real / bootstrap.MARKER_NAME
    marker.write_text("{}")
    os.chmod(marker, 0o600)
    Path(config.db_path).symlink_to(real_db)
    assert bootstrap._recovery_state_present(config) is True
    _assert_mode(config, True, "unsafe_path")


def test_absent_paths_without_links_should_not_count_as_recovery_state(tmp_path: Path) -> None:
    root = prepare_private_dir(tmp_path / "install")
    config = make_lifecycle_config(root)
    assert bootstrap._recovery_state_present(config) is False
    config.storage.system_backup_path = str(root / "absent" / "backups")
    assert bootstrap._recovery_state_present(config) is False


def test_existing_link_with_absent_child_should_not_count_as_recovery_state(tmp_path: Path) -> None:
    root = prepare_private_dir(tmp_path / "install")
    real = prepare_private_dir(root / "real")
    base = root / "linked"
    base.symlink_to(real, target_is_directory=True)
    config = _paths_under(base)
    assert bootstrap._recovery_state_present(config) is False


class _ConnectionProxy:
    def __init__(self, real: sqlite3.Connection, fault: str) -> None:
        object.__setattr__(self, "_real", real)
        object.__setattr__(self, "_fault", fault)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._real, name)

    def __setattr__(self, name: str, value: Any) -> None:
        setattr(self._real, name, value)

    def execute(self, sql: str, *args: Any) -> Any:
        if self._fault == "first_write" and sql.strip().upper().startswith("PRAGMA JOURNAL_MODE"):
            raise sqlite3.OperationalError("database or disk is full")
        return self._real.execute(sql, *args)

    def executescript(self, script: str) -> Any:
        if self._fault == "partial_c7":
            statements = [part.strip() for part in script.split(";") if part.strip()]
            self._real.executescript(";".join(statements[:2]) + ";")
            raise sqlite3.OperationalError("database or disk is full")
        return self._real.executescript(script)


class _SqliteShim:
    def __init__(self, fault: str) -> None:
        self._fault = fault
        self.inodes: list[int] = []

    def __getattr__(self, name: str) -> Any:
        return getattr(sqlite3, name)

    def connect(self, *args: Any, **kwargs: Any) -> Any:
        connection = sqlite3.connect(*args, **kwargs)
        self.inodes.append(os.stat(args[0]).st_ino)
        return _ConnectionProxy(connection, self._fault)


def _fault_control_creation(monkeypatch: pytest.MonkeyPatch, fault: str) -> None:
    monkeypatch.setattr(backup_control, "sqlite3", _SqliteShim(fault))


def test_failed_initialization_after_prepared_record_should_block_untouched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = make_lifecycle_config(tmp_path / "install")
    write_business_db_placeholder(config)

    def fail_marker(*args: Any, **kwargs: Any) -> None:
        raise sqlite3.OperationalError("database or disk is full")

    monkeypatch.setattr(bootstrap.generation, "_write_marker", fail_marker)
    _assert_mode(config, True, "initialize_failed")
    control = Path(config.system_backup_root) / "control.sqlite3"
    assert control.exists()
    before = (control.stat().st_ino, control.read_bytes())
    assert not (Path(config.db_path).parent / bootstrap.MARKER_NAME).exists()
    monkeypatch.undo()
    _assert_mode(config, True, "inspection_blocked")
    assert (control.stat().st_ino, control.read_bytes()) == before


def test_failed_initialization_should_not_touch_pre_existing_control(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = make_lifecycle_config(tmp_path / "install")
    write_business_db_placeholder(config)
    store = ControlStore(config)
    try:
        store.initialize()
    finally:
        store.close()
    control = Path(config.system_backup_root) / "control.sqlite3"
    before = control.stat()

    def fail_prepare(self: Any) -> Any:
        raise sqlite3.OperationalError("database or disk is full")

    monkeypatch.setattr(SystemRecoveryControl, "create_prepared_install", fail_prepare)
    _assert_mode(config, False, "initialize_failed")
    assert control.exists()
    assert control.stat().st_ino == before.st_ino


def test_failed_initialization_after_marker_should_block_untouched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = make_lifecycle_config(tmp_path / "install")
    write_business_db_placeholder(config)

    def fail_commit(self: Any) -> Any:
        raise sqlite3.OperationalError("database or disk is full")

    monkeypatch.setattr(SystemRecoveryControl, "commit_install_initialized", fail_commit)
    _assert_mode(config, True, "initialize_failed")
    control = Path(config.system_backup_root) / "control.sqlite3"
    marker = Path(config.db_path).parent / bootstrap.MARKER_NAME
    assert control.exists() and marker.exists()
    before = (control.stat().st_ino, marker.stat().st_ino)
    monkeypatch.undo()
    _assert_mode(config, True, "inspection_blocked")
    assert (control.stat().st_ino, marker.stat().st_ino) == before


@pytest.mark.parametrize("mode", ["connect", "query"])
def test_failed_initialization_should_block_when_control_check_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    config = make_lifecycle_config(tmp_path / "install")
    write_business_db_placeholder(config)
    _fault_control_creation(monkeypatch, "partial_c7")

    class _BrokenSqlite:
        Error = sqlite3.Error

        @staticmethod
        def connect(*args: Any, **kwargs: Any) -> Any:
            if mode == "connect":
                raise sqlite3.OperationalError("database or disk is full")

            class _Connection:
                def execute(self, *a: Any, **k: Any) -> Any:
                    raise sqlite3.OperationalError("database or disk is full")

                def close(self) -> None:
                    pass

            return _Connection()

    monkeypatch.setattr(bootstrap, "sqlite3", _BrokenSqlite)
    _assert_mode(config, True, "initialize_failed")
    assert (Path(config.system_backup_root) / "control.sqlite3").exists()


def test_failed_initialization_should_block_when_release_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = make_lifecycle_config(tmp_path / "install")
    write_business_db_placeholder(config)
    _fault_control_creation(monkeypatch, "first_write")
    provider = bootstrap.generation.SystemRecoveryGenerationProvider
    real_close = provider.close
    calls = {"count": 0}

    def close(self: Any) -> None:
        calls["count"] += 1
        if calls["count"] == 1:
            raise RuntimeError("synthetic close failure")
        real_close(self)

    monkeypatch.setattr(provider, "close", close)
    _assert_mode(config, True, "initialize_failed")


def test_normal_unavailable_should_log_reason_without_paths(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    root = prepare_private_dir(tmp_path / "install")
    config = make_lifecycle_config(root)
    write_business_db_placeholder(config)
    root.chmod(0o775)
    try:
        with caplog.at_level(logging.WARNING, logger=bootstrap.logger.name):
            _assert_mode(config, False, "unsafe_path")
    finally:
        root.chmod(0o700)
    records = [record for record in caplog.records if record.name == bootstrap.logger.name]
    assert len(records) == 1
    message = records[0].getMessage()
    assert "unsafe_path" in message
    assert str(tmp_path) not in message


def test_failed_initialization_should_log_reason_and_exception_class(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    config = make_lifecycle_config(tmp_path / "install")
    write_business_db_placeholder(config)

    def fail(*args: Any, **kwargs: Any) -> None:
        raise OSError(errno.ENOSPC, "sensitive storage detail")

    monkeypatch.setattr(bootstrap.generation, "_run_legacy_initialize", fail)
    with caplog.at_level(logging.WARNING, logger=bootstrap.logger.name):
        _assert_mode(config, False, "initialize_failed")
    records = [record for record in caplog.records if record.name == bootstrap.logger.name]
    assert len(records) == 1
    message = records[0].getMessage()
    assert "initialize_failed" in message and "OSError" in message
    assert str(tmp_path) not in message and "sensitive" not in message


_RESIDUES = ("layout", "empty", "main", "pair", "short", "wal", "shm", "one_table", "no_policy")


def _residue(tmp_path: Path, kind: str) -> AppConfig:
    config = make_lifecycle_config(tmp_path / "install")
    write_business_db_placeholder(config)
    root = prepare_private_dir(Path(config.system_backup_root))
    for name in ("sets", "staging", "downloads"):
        prepare_private_dir(root / name)
    if kind == "layout":
        return config
    control = root / "control.sqlite3"
    control.touch(mode=0o600)
    if kind == "empty":
        return config
    with closing(sqlite3.connect(control)) as db:
        assert db.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
        if kind in ("one_table", "no_policy"):
            db.executescript(backup_control._SCHEMA.split(";")[0] if kind == "one_table" else backup_control._SCHEMA)
            return config
    assert control.stat().st_size == 4096
    if kind in ("wal", "pair", "short"):
        (root / "control.sqlite3-wal").touch(mode=0o600)
    if kind in ("shm", "pair", "short"):
        shm = root / "control.sqlite3-shm"
        shm.touch(mode=0o600)
        shm.write_bytes(bytes(8192 if kind == "short" else 32768))
    return config


@contextmanager
def _unchanged(config: AppConfig) -> Iterator[None]:
    root = Path(config.db_path).parent.parent
    backup = Path(config.system_backup_root)
    control = backup / "control.sqlite3"
    bootstrap.acquire_process_lock(config.db_path).release()

    def snapshot() -> dict[Path, tuple[bytes, int, int, str]]:
        return {
            Path(folder) / name: value
            for folder, _, _ in os.walk(root)
            for name, value in snapshot_tree(Path(folder)).items()
        }

    before = snapshot()
    yield
    after = snapshot()
    if control in before and before[control][0]:
        # SQLite may rebuild the WAL index or create/remove an empty WAL on read-only open.
        shm = backup / "control.sqlite3-shm"
        wal = backup / "control.sqlite3-wal"
        for tree in (before, after):
            tree.pop(shm, None)
            if wal in tree and not tree[wal][0]:
                tree.pop(wal)
    assert after == before


def _start_host(config: AppConfig, *, full: bool = False) -> None:
    host = BackupHost()
    try:
        if full:
            with pytest.raises(bootstrap.SystemBackupError):
                host.start(config)
        else:
            host.start(config)
            assert host.control().get_policy().generation == 0
    finally:
        host.stop_host()
        host.control().close()


def _assert_normal(config: AppConfig) -> None:
    session = run_application(config)
    try:
        assert session.mode == "normal" and session.starts_business
    finally:
        assert session.shutdown().closed


@pytest.mark.parametrize("kind", _RESIDUES)
def test_incomplete_c7_should_wait_for_host_to_complete_it(tmp_path: Path, kind: str) -> None:
    config = _residue(tmp_path, kind)
    with _unchanged(config):
        _assert_mode(config, False, "initialize_failed")
    _start_host(config)
    _assert_normal(config)


@pytest.mark.parametrize("kind", _RESIDUES)
@pytest.mark.parametrize("evidence", ["sets", "marker", "recovery", "reserved"])
def test_incomplete_c7_with_data_or_anchors_should_block(tmp_path: Path, kind: str, evidence: str) -> None:
    config = _residue(tmp_path, kind)
    backup = Path(config.system_backup_root)
    if evidence == "marker":
        (Path(config.db_path).parent / bootstrap.MARKER_NAME).touch(mode=0o600)
    elif evidence == "sets":
        (backup / "sets" / "saved").write_bytes(b"existing")
    else:
        (backup / ("recovery" if evidence == "recovery" else ".crf-recovery-stage-old")).mkdir()
    with _unchanged(config):
        _assert_mode(config, True, "inspection_blocked")


@pytest.mark.parametrize("name", ["downloads", "staging", "sets"])
@pytest.mark.parametrize("kind", ["entry", "file", "link"])
def test_missing_control_should_block_for_data_or_uncertain_layout(tmp_path: Path, name: str, kind: str) -> None:
    config = make_lifecycle_config(tmp_path / "install")
    write_business_db_placeholder(config)
    path = prepare_private_dir(Path(config.system_backup_root)) / name
    if kind == "file":
        path.touch()
    elif kind == "link":
        path.symlink_to(prepare_private_dir(tmp_path / "empty"))
    else:
        (prepare_private_dir(path) / "item").touch()
    with _unchanged(config):
        _assert_mode(config, True, "inspection_blocked")


@pytest.mark.parametrize("state", ["fresh", "c7", "initialized"])
def test_public_backup_root_should_only_block_after_recovery_install(tmp_path: Path, state: str) -> None:
    config = make_lifecycle_config(tmp_path / "install")
    if state == "c7":
        write_sealed_full_set(config, seed_business_database(config), set_id="c" * 32)
    else:
        write_business_db_placeholder(config)
        if state == "initialized":
            initialize_installation(config)
    prepare_private_dir(Path(config.system_backup_root)).chmod(0o755)
    with _unchanged(config):
        _assert_mode(config, state == "initialized", "inspection_blocked" if state == "initialized" else "unsafe_path")


@pytest.mark.parametrize("kind", ["empty", "layout", "main"])
@pytest.mark.parametrize("suffix", ["-wal", "-journal"])
def test_unpaired_companion_with_data_should_be_preserved(tmp_path: Path, suffix: str, kind: str) -> None:
    config = _residue(tmp_path, kind)
    companion = Path(config.system_backup_root) / ("control.sqlite3" + suffix)
    companion.touch(mode=0o600)
    companion.write_bytes(b"evidence")
    with _unchanged(config):
        _assert_mode(config, True, "inspection_blocked")


def test_lost_found_should_survive_host_and_recovery_initialization(tmp_path: Path) -> None:
    config = make_lifecycle_config(tmp_path / "install")
    write_business_db_placeholder(config)
    backup = prepare_private_dir(Path(config.system_backup_root))
    unrelated = prepare_private_dir(backup / "lost+found")
    (unrelated / "item").write_bytes(b"existing")
    before = snapshot_tree(unrelated)
    with _unchanged(config):
        _assert_mode(config, False, "initialize_failed")
    _start_host(config)
    _assert_normal(config)
    assert snapshot_tree(unrelated) == before


@pytest.mark.parametrize("platform", ["linux", "darwin"])
def test_incomplete_c7_on_unsupported_system_should_allow_business(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, platform: str
) -> None:
    config = _residue(tmp_path, "one_table")
    monkeypatch.setattr(bootstrap.sys, "platform", platform)
    monkeypatch.setattr(bootstrap, "_read_mountinfo", lambda: None)
    with _unchanged(config):
        _assert_mode(config, False, "initialize_failed" if platform == "linux" else "unsupported_platform")


def test_link_target_parent_should_follow_intermediate_link_before_dotdot(tmp_path: Path) -> None:
    local = prepare_private_dir(tmp_path / "local")
    external = prepare_private_dir(tmp_path / "external")
    (local / "sub").symlink_to(prepare_private_dir(external / "dir"))
    (local / "link").symlink_to("sub/../real")
    (prepare_private_dir(external / "real") / "data").symlink_to("missing")
    config = _paths_under(local / "link")
    _assert_mode(config, True, "unsafe_path")


@pytest.mark.parametrize("fault", ["first_write", "partial_c7"])
def test_host_should_reuse_control_across_two_full_starts_and_one_free(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    config = make_lifecycle_config(tmp_path / "install")
    write_business_db_placeholder(config)
    control = Path(config.system_backup_root) / "control.sqlite3"
    shim = _SqliteShim(fault)
    monkeypatch.setattr(backup_control, "sqlite3", shim)
    for attempt in range(3):
        if attempt == 2:
            monkeypatch.undo()
        session = run_application(config)
        try:
            assert session.mode == "normal_unavailable"
            assert session.starts_business
            assert control.stat().st_ino == shim.inodes[0]
            assert not (Path(config.db_path).parent / bootstrap.MARKER_NAME).exists()
            _start_host(config, full=attempt < 2)
            assert control.stat().st_ino == shim.inodes[0]
        finally:
            assert session.shutdown().closed
    assert len(shim.inodes) == 3 and len(set(shim.inodes)) == 1
    _assert_normal(config)
    assert control.stat().st_ino == shim.inodes[0]


@pytest.mark.parametrize("kind", ["short", "c8"])
@pytest.mark.parametrize("fail_main", [False, True])
def test_probe_io_failure_should_require_readable_main_without_recovery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str, fail_main: bool
) -> None:
    config = _residue(tmp_path, "short" if kind == "short" else "main")
    if kind == "c8":
        with closing(sqlite3.connect(Path(config.system_backup_root) / "control.sqlite3")) as db:
            db.execute("CREATE TABLE recovery_install(id INTEGER)")
    connect = sqlite3.connect
    reads = []

    class DiskError(sqlite3.Connection):
        def execute(self, sql: str, *args: Any) -> Any:
            raise sqlite3.OperationalError("disk I/O error")

    def open_control(path: str, *args: Any, **kwargs: Any) -> sqlite3.Connection:
        if "control.sqlite3" in str(path):
            immutable = "immutable=1" in str(path)
            reads.append(immutable)
            if not immutable or fail_main:
                kwargs["factory"] = DiskError
        return connect(path, *args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", open_control)
    with _unchanged(config):
        blocked = fail_main or kind == "c8"
        _assert_mode(config, blocked, "inspection_blocked" if blocked else "initialize_failed")
    assert reads == [False, True]


def test_scan_overflow_should_stay_blocked_and_log_only_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    config = _residue(tmp_path, "main")
    monkeypatch.setattr(bootstrap.generation, "PARENT_SCAN_LIMIT", 1)
    with caplog.at_level(logging.WARNING, logger=bootstrap.logger.name), _unchanged(config):
        _assert_mode(config, True, "inspection_blocked")
    assert bootstrap.recovery_types.BLOCKED_SCAN in caplog.text
    assert str(tmp_path) not in caplog.text


def test_nested_initialization_error_should_log_only_root_class_and_errno(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    config = make_lifecycle_config(tmp_path / "install")
    write_business_db_placeholder(config)

    def fail(*args: Any, **kwargs: Any) -> None:
        raise OSError(errno.ENOSPC, "sensitive detail", str(tmp_path))

    monkeypatch.setattr(backup_control.sqlite3, "connect", fail)
    with caplog.at_level(logging.WARNING, logger=bootstrap.logger.name):
        _assert_mode(config, False, "initialize_failed")
    assert "error=OSError" in caplog.text and f"errno={errno.ENOSPC}" in caplog.text
    assert "sensitive" not in caplog.text and str(tmp_path) not in caplog.text


@pytest.mark.parametrize("companion", ["-journal", "-shm", "-wal", None])
def test_empty_control_should_never_be_opened(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, companion: str | None
) -> None:
    config = _residue(tmp_path, "empty")
    if companion:
        (Path(config.system_backup_root) / ("control.sqlite3" + companion)).touch(mode=0o600)
    opened = []
    connect = sqlite3.connect

    def track(path: str, *args: Any, **kwargs: Any) -> sqlite3.Connection:
        opened.append(path)
        return connect(path, *args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", track)
    with _unchanged(config):
        _assert_mode(config, bool(companion), "inspection_blocked" if companion else "initialize_failed")
    assert not opened


@pytest.mark.parametrize("failure", ["stat", "scan"])
def test_unreadable_backup_data_should_be_uncertain(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    config = _residue(tmp_path, "empty")
    path = Path(config.system_backup_root) / "downloads"
    target = Path if failure == "stat" else os
    name = "lstat" if failure == "stat" else "scandir"
    original = getattr(target, name)

    def unavailable(location: Any, *args: Any, **kwargs: Any) -> Any:
        if location == path:
            raise PermissionError(errno.EACCES, "unreadable")
        return original(location, *args, **kwargs)

    with _unchanged(config), monkeypatch.context() as patch:
        patch.setattr(target, name, unavailable)
        _assert_mode(config, True, "inspection_blocked")


def _tree_state(root: Path) -> dict[str, tuple[int, Any, int, int, int]]:
    """Record every entry under root (type, content or link target, inode, links, mode)."""
    entries: dict[str, tuple[int, Any, int, int, int]] = {}
    for current, dirnames, filenames in os.walk(root, followlinks=False):
        for name in dirnames + filenames:
            path = Path(current) / name
            info = path.lstat()
            if stat.S_ISLNK(info.st_mode):
                content: Any = os.readlink(path)
            elif stat.S_ISREG(info.st_mode):
                content = path.read_bytes()
            else:
                content = None
            entries[str(path.relative_to(root))] = (
                stat.S_IFMT(info.st_mode),
                content,
                info.st_ino,
                info.st_nlink,
                stat.S_IMODE(info.st_mode),
            )
    return entries


def _assert_blocked_untouched(config: AppConfig, root: Path) -> None:
    before = _tree_state(root)
    session = run_application(config)
    try:
        assert session.mode == "blocked"
        assert session.reason_code == "unsafe_path"
        assert not session.starts_business
        assert session.lock is None
    finally:
        assert session.shutdown().closed
    assert _tree_state(root) == before


def test_relative_database_path_through_dangling_link_should_block_untouched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = prepare_private_dir(tmp_path / "app")
    mount = tmp_path / "disk"
    (base / "database").symlink_to(mount / "database", target_is_directory=True)
    config = AppConfig(
        database=DatabaseConfig(path="./database/crf_editor.db"),
        storage=StorageConfig(upload_path="./uploads"),
    )
    monkeypatch.setattr(config_module, "_CONFIG_DIR", base)

    _assert_blocked_untouched(config, tmp_path)
    assert not mount.exists()


def test_relative_paths_should_block_when_link_target_disappears_and_recover_when_restored(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = prepare_private_dir(tmp_path / "app")
    mounted = prepare_private_dir(tmp_path / "disk")
    target = prepare_private_dir(mounted / "database")
    (base / "database").symlink_to(target, target_is_directory=True)
    config = AppConfig(
        database=DatabaseConfig(path="./database/crf_editor.db"),
        storage=StorageConfig(upload_path="./database/uploads"),
    )
    monkeypatch.setattr(config_module, "_CONFIG_DIR", base)
    write_business_db_placeholder(config)

    first = run_application(config)
    try:
        assert first.mode == "normal", first.reason_code
        identity = first.snapshot.installation_id
        control = first.snapshot.control_id
    finally:
        assert first.shutdown().closed

    unmounted = prepare_private_dir(tmp_path / "unmounted")
    target.rename(unmounted / "database")
    try:
        _assert_blocked_untouched(config, tmp_path)
    finally:
        if not target.exists():
            (unmounted / "database").rename(target)

    restored = run_application(config)
    try:
        assert restored.mode == "normal", restored.reason_code
        assert restored.snapshot.installation_id == identity
        assert restored.snapshot.control_id == control
    finally:
        assert restored.shutdown().closed


@pytest.mark.parametrize(
    ("setting", "name"),
    [("upload_path", "uploads"), ("design_history_path", "history"), ("system_backup_path", "backups")],
)
def test_relative_storage_path_through_dangling_link_should_block(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, setting: str, name: str
) -> None:
    base = prepare_private_dir(tmp_path / "app")
    mount = tmp_path / "disk"
    (base / name).symlink_to(mount / name, target_is_directory=True)
    config = AppConfig(
        database=DatabaseConfig(path="./data/crf_editor.db"),
        storage=StorageConfig(upload_path="./uploads", design_history_path="./history", system_backup_path="./backups"),
    )
    setattr(config.storage, setting, f"./{name}")
    monkeypatch.setattr(config_module, "_CONFIG_DIR", base)

    _assert_blocked_untouched(config, tmp_path)
    assert not mount.exists()


def test_relative_paths_through_resolving_links_should_start_normally(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = prepare_private_dir(tmp_path / "app")
    real_data = prepare_private_dir(tmp_path / "disk" / "data")
    real_uploads = prepare_private_dir(tmp_path / "disk" / "uploads")
    (base / "database").symlink_to(real_data, target_is_directory=True)
    (base / "uploads").symlink_to(real_uploads, target_is_directory=True)
    config = AppConfig(
        database=DatabaseConfig(path="./database/crf_editor.db"),
        storage=StorageConfig(upload_path="./uploads"),
    )
    monkeypatch.setattr(config_module, "_CONFIG_DIR", base)
    enable_synthetic_production(monkeypatch)

    session = run_application(config)
    try:
        assert session.mode == "normal", session.reason_code
        assert session.starts_business
        assert session.capability.available
        assert session.snapshot is not None
    finally:
        assert session.shutdown().closed
    assert (real_data / bootstrap.MARKER_NAME).exists()
    assert (real_data / "system_backups" / "control.sqlite3").exists()


@pytest.mark.parametrize(
    ("setting", "raw"),
    [
        ("database", "./jump/../data/crf_editor.db"),
        ("upload_path", "./jump/../uploads"),
        ("design_history_path", "./jump/../history"),
        ("system_backup_path", "./jump/../backups"),
    ],
)
@pytest.mark.parametrize("dangling", [False, True])
def test_relative_dotdot_after_link_should_depend_on_link_target(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, setting: str, raw: str, dangling: bool
) -> None:
    base = prepare_private_dir(tmp_path / "app")
    real_root = prepare_private_dir(tmp_path / "disk")
    nested = prepare_private_dir(real_root / "nested")
    target = tmp_path / "missing" / "nested" if dangling else nested
    (base / "jump").symlink_to(target, target_is_directory=True)
    config = AppConfig(
        database=DatabaseConfig(path="./data/crf_editor.db"),
        storage=StorageConfig(upload_path="./uploads", design_history_path="./history", system_backup_path="./backups"),
    )
    if setting == "database":
        config.database.path = raw
    else:
        setattr(config.storage, setting, raw)
    monkeypatch.setattr(config_module, "_CONFIG_DIR", base)

    if dangling:
        _assert_blocked_untouched(config, tmp_path)
        assert not (tmp_path / "missing").exists()
        return
    session = run_application(config)
    try:
        assert session.mode == "normal", session.reason_code
        assert session.starts_business
    finally:
        assert session.shutdown().closed


def test_relative_missing_directories_without_links_should_start_fresh(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = prepare_private_dir(tmp_path / "app")
    config = AppConfig(
        database=DatabaseConfig(path="./database/crf_editor.db"),
        storage=StorageConfig(upload_path="./uploads"),
    )
    monkeypatch.setattr(config_module, "_CONFIG_DIR", base)

    session = run_application(config)
    try:
        assert session.mode == "normal", session.reason_code
        assert session.starts_business
        assert session.snapshot is not None
    finally:
        assert session.shutdown().closed
    assert (base / "database" / bootstrap.MARKER_NAME).exists()
    assert (base / "database" / "system_backups" / "control.sqlite3").exists()
