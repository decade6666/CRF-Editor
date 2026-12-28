"""Refusal and failure branch tests for the C8 recovery foundation modules.

All state is synthetic under ``tmp_path``: real SQLite files, real directories and
real objects. Faults are injected only at OS/SQLite boundaries or by corrupting
persisted control rows/files to model realistic refusal states.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
from pathlib import Path
from typing import Any, Callable

import pytest

from src.services import system_recovery_bootstrap as bootstrap_module
from src.services import system_recovery_storage as storage_module
from src.services import system_recovery_verify as verify_module
from src.services.system_backup_types import MAX_DB_BYTES, MAX_SET_BYTES
from src.services.system_recovery_bootstrap import MountRecord
from src.services.system_recovery_errors import (
    SYSTEM_RECOVERY_INTEGRITY_FAILED,
    SYSTEM_RECOVERY_NOT_FOUND,
    SYSTEM_RECOVERY_STORAGE_INVALID,
    SYSTEM_RECOVERY_UNSUPPORTED,
    SystemRecoveryError,
)
from src.services.system_recovery_types import (
    GenerationSnapshot,
)
from tests.recovery_control_helpers import (
    direct_control_connect,
    make_config as make_runtime_config,
)
from tests.recovery_lifecycle_helpers import (
    enable_synthetic_production,
    initialize_installation,
)
from tests.recovery_storage_helpers import (
    configured_installation_id,
    make_config,
    manifest_sha256,
    seed_business_database,
    write_sealed_full_set,
)

_GROWTH = b"g" * 64


def _assert_recovery_error(
    action: Callable[[], Any],
    code: str,
    detail: str | None = None,
    status: int | None = None,
) -> SystemRecoveryError:
    with pytest.raises(SystemRecoveryError) as caught:
        action()
    error = caught.value
    assert error.code == code
    if detail is not None:
        assert error.detail == detail
    if status is not None:
        assert error.status == status
    return error


def _fail_fsync(fd: int) -> None:
    raise OSError("synthetic fsync failure")


def _fail_unlink(path: Any, *args: Any, **kwargs: Any) -> None:
    raise OSError("synthetic unlink failure")


def _fail_read(fd: int, size: int) -> bytes:
    raise OSError("synthetic read failure")


def _app_layout_config(root: Path) -> Any:
    config = make_config(root)
    for directory in (
        root / "data",
        root / "uploads" / "logos",
        root / "uploads" / "organization-logos",
        root / "design_history" / "objects",
    ):
        directory.mkdir(parents=True, exist_ok=True)
        os.chmod(directory, 0o700)
    os.chmod(root / "uploads", 0o700)
    os.chmod(root / "design_history", 0o700)
    return config


def _use_trusted_devices(monkeypatch: pytest.MonkeyPatch, devices: dict[str, int]) -> None:
    monkeypatch.setattr(storage_module, "_trusted_report", lambda _config: devices)


def _append_bytes(path: Path, extra: bytes = _GROWTH) -> None:
    descriptor = os.open(str(path), os.O_WRONLY | os.O_APPEND)
    try:
        os.write(descriptor, extra)
    finally:
        os.close(descriptor)


def _truncate_file(path: Path) -> None:
    os.truncate(str(path), 100)


def _wrap_read_after_first_chunk(
    monkeypatch: pytest.MonkeyPatch,
    path: Path,
    mutate: Callable[[Path], None],
) -> None:
    real_read = storage_module.os.read
    calls = {"n": 0}

    def wrapped(fd: int, size: int) -> bytes:
        chunk = real_read(fd, size)
        calls["n"] += 1
        if calls["n"] == 1:
            mutate(path)
        return chunk

    monkeypatch.setattr(storage_module.os, "read", wrapped)


def _large_payload() -> bytes:
    return b"a" * (1024 * 1024 + 123)


# --- system_recovery_storage ------------------------------------------------


@pytest.mark.parametrize("failure", ["short_write", "fsync"])
def test_should_remove_new_immutable_file_when_write_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    target = tmp_path / "private" / "evidence.json"
    if failure == "short_write":
        monkeypatch.setattr(storage_module.os, "write", lambda fd, data: 0)
    else:
        monkeypatch.setattr(storage_module.os, "fsync", _fail_fsync)
    _assert_recovery_error(
        lambda: storage_module.write_immutable_file(target, b"payload"),
        SYSTEM_RECOVERY_STORAGE_INVALID,
        "写入恢复辅助文件失败",
        500,
    )
    assert not target.exists()
    assert list(target.parent.iterdir()) == []


def test_should_remove_atomic_temp_file_and_keep_existing_target_when_fsync_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "receipts" / "receipt.json"
    storage_module.write_immutable_file(target, b"original")
    monkeypatch.setattr(storage_module.os, "fsync", _fail_fsync)
    _assert_recovery_error(
        lambda: storage_module.write_atomic_file(target, b"replacement"),
        SYSTEM_RECOVERY_STORAGE_INVALID,
        "写入恢复辅助文件失败",
        500,
    )
    assert target.read_bytes() == b"original"
    assert [item.name for item in target.parent.iterdir()] == ["receipt.json"]


@pytest.mark.parametrize("kind", ["unsafe_mode", "symlink"])
def test_should_reject_private_sidecar_directory_when_unsafe(tmp_path: Path, kind: str) -> None:
    config = make_config(tmp_path / "app")
    recovery = Path(config.system_backup_root) / "recovery"
    recovery.mkdir(parents=True)
    os.chmod(recovery, 0o700)
    plans = recovery / "plans"
    if kind == "unsafe_mode":
        plans.mkdir()
        os.chmod(plans, 0o755)
    else:
        target = tmp_path / "outside"
        target.mkdir()
        plans.symlink_to(target, target_is_directory=True)
    _assert_recovery_error(
        lambda: storage_module.sidecar_directory(config, "plans"),
        SYSTEM_RECOVERY_STORAGE_INVALID,
        "恢复辅助目录不可安全使用",
        500,
    )


def test_should_map_fsync_directory_error_to_storage_invalid(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    directory = tmp_path / "dir"
    directory.mkdir()
    monkeypatch.setattr(storage_module.os, "fsync", _fail_fsync)
    _assert_recovery_error(
        lambda: storage_module.fsync_directory(directory),
        SYSTEM_RECOVERY_STORAGE_INVALID,
        "无法同步恢复目录",
        500,
    )


def test_should_refuse_layout_when_trusted_filesystem_report_is_unsupported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _app_layout_config(tmp_path / "app")
    monkeypatch.setattr(bootstrap_module, "_read_mountinfo", lambda: None)
    _assert_recovery_error(
        lambda: storage_module.build_layout(config),
        SYSTEM_RECOVERY_UNSUPPORTED,
        "恢复路径文件系统不受支持",
        409,
    )


@pytest.mark.parametrize("behavior", ["raise", "none"])
def test_should_accept_layout_when_mountinfo_lookup_fails_after_trust_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, behavior: str
) -> None:
    config = _app_layout_config(tmp_path / "app")
    real_records = bootstrap_module._read_mountinfo()
    assert real_records is not None
    calls = {"n": 0}

    def flaky_mountinfo() -> Any:
        calls["n"] += 1
        if calls["n"] == 1:
            return real_records
        if behavior == "raise":
            raise OSError("synthetic mountinfo failure")
        return None

    monkeypatch.setattr(bootstrap_module, "_read_mountinfo", flaky_mountinfo)
    layout = storage_module.build_layout(config)
    assert [spec.name for spec in layout.namespaces] == [
        "database",
        "logos",
        "organization_logos",
        "history_objects",
    ]
    assert calls["n"] >= 2


def test_should_accept_layout_before_any_namespace_parent_exists(tmp_path: Path) -> None:
    config = make_config(tmp_path / "fresh")
    layout = storage_module.build_layout(config)
    assert layout.db.active == Path(config.db_path)
    for spec in layout.namespaces:
        assert not spec.active.exists()
        assert not spec.parent.exists()


def test_should_refuse_layout_when_missing_parent_chain_contains_symlink(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "app"
    root.mkdir()
    os.chmod(root, 0o700)
    config = make_runtime_config(
        root,
        upload_path=root / "uploads",
        design_history_path=root / "link" / "history",
        backup_path=str(root / "system_backups"),
    )
    devices = storage_module._trusted_report(config)
    _use_trusted_devices(monkeypatch, devices)
    real = root / "history-real"
    real.mkdir()
    os.chmod(real, 0o700)
    (root / "link").symlink_to(real, target_is_directory=True)
    _assert_recovery_error(
        lambda: storage_module.build_layout(config),
        SYSTEM_RECOVERY_STORAGE_INVALID,
        "恢复命名空间不能是链接",
        500,
    )


@pytest.mark.parametrize("target_kind", ["active", "parent"])
def test_should_refuse_layout_when_namespace_lstat_is_unreadable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, target_kind: str
) -> None:
    config = _app_layout_config(tmp_path / "app")
    devices = storage_module._trusted_report(config)
    _use_trusted_devices(monkeypatch, devices)
    upload = Path(config.upload_path)
    target = upload / "logos" if target_kind == "active" else upload
    real_lstat = storage_module.os.lstat

    def failing_lstat(path: Any, *args: Any, **kwargs: Any) -> Any:
        if Path(path) == target:
            raise PermissionError("synthetic lstat failure")
        return real_lstat(path, *args, **kwargs)

    monkeypatch.setattr(storage_module.os, "lstat", failing_lstat)
    _assert_recovery_error(
        lambda: storage_module.build_layout(config),
        SYSTEM_RECOVERY_STORAGE_INVALID,
        "恢复命名空间不可访问",
        500,
    )


@pytest.mark.parametrize(
    ("tamper", "detail"),
    [
        ("parent_symlink", "恢复命名空间不能是链接"),
        ("active_file", "恢复命名空间不是目录"),
        ("database_directory", "恢复数据库路径不合法"),
        ("database_hardlink", "恢复数据库文件链接不合法"),
    ],
)
def test_should_refuse_layout_for_tampered_namespace_paths(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, tamper: str, detail: str
) -> None:
    root = tmp_path / "app"
    config = _app_layout_config(root)
    devices = storage_module._trusted_report(config)
    _use_trusted_devices(monkeypatch, devices)
    upload = Path(config.upload_path)
    db_path = Path(config.db_path)
    if tamper == "parent_symlink":
        history = Path(config.design_history_path)
        moved = root / "design-history-real"
        history.rename(moved)
        history.symlink_to(moved, target_is_directory=True)
    elif tamper == "active_file":
        logos = upload / "logos"
        logos.rmdir()
        logos.write_bytes(b"not a directory")
    elif tamper == "database_directory":
        db_path.mkdir()
    elif tamper == "database_hardlink":
        db_path.write_bytes(b"synthetic-db")
        os.link(db_path, root / "db-copy")
    _assert_recovery_error(
        lambda: storage_module.build_layout(config),
        SYSTEM_RECOVERY_STORAGE_INVALID,
        detail,
        500,
    )


def test_should_refuse_layout_when_directory_namespace_is_overmounted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _app_layout_config(tmp_path / "app")
    devices = storage_module._trusted_report(config)
    _use_trusted_devices(monkeypatch, devices)
    active = Path(config.upload_path) / "logos"
    records = (
        MountRecord("/", "ext4", "0:1"),
        MountRecord(str(active), "ext4", "0:1"),
    )
    monkeypatch.setattr(bootstrap_module, "_read_mountinfo", lambda: records)
    _assert_recovery_error(
        lambda: storage_module.build_layout(config),
        SYSTEM_RECOVERY_STORAGE_INVALID,
        "恢复命名空间挂载点不可安全重命名",
        500,
    )


def test_should_refuse_layout_when_trusted_report_omits_namespace_device(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _app_layout_config(tmp_path / "app")
    devices = storage_module._trusted_report(config)
    devices.pop("logos")
    _use_trusted_devices(monkeypatch, devices)
    _assert_recovery_error(
        lambda: storage_module.build_layout(config),
        SYSTEM_RECOVERY_STORAGE_INVALID,
        "恢复设备信息缺失",
        500,
    )


@pytest.mark.parametrize("kind", ["directory", "hardlink"])
def test_should_reject_non_regular_or_hardlinked_hash_inputs(tmp_path: Path, kind: str) -> None:
    if kind == "directory":
        path = tmp_path / "dir"
        path.mkdir()
    else:
        original = tmp_path / "file"
        original.write_bytes(b"data")
        path = tmp_path / "hard"
        os.link(original, path)
    _assert_recovery_error(
        lambda: storage_module.hash_file_verified(path, expected_bytes=4, expected_sha256="0" * 64),
        SYSTEM_RECOVERY_INTEGRITY_FAILED,
        "恢复文件不是受信任的普通文件",
        422,
    )


def test_should_reject_hash_input_when_fstat_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "file"
    path.write_bytes(b"data")
    real_fstat = storage_module.os.fstat
    calls = {"n": 0}

    def failing_fstat(fd: int) -> Any:
        calls["n"] += 1
        if calls["n"] == 1:
            raise OSError("synthetic fstat failure")
        return real_fstat(fd)

    monkeypatch.setattr(storage_module.os, "fstat", failing_fstat)
    _assert_recovery_error(
        lambda: storage_module.hash_file_verified(
            path,
            expected_bytes=4,
            expected_sha256=hashlib.sha256(b"data").hexdigest(),
        ),
        SYSTEM_RECOVERY_INTEGRITY_FAILED,
        "恢复文件不可读取",
        422,
    )
    assert path.read_bytes() == b"data"


@pytest.mark.parametrize(
    ("operation", "mutate_kind", "detail"),
    [
        ("hash_verified", "grow", "恢复文件校验失败"),
        ("hash_stream", "grow", "恢复文件超出大小上限"),
        ("hash_stream", "shrink", "恢复文件校验失败"),
        ("read_verified", "grow", "恢复文件校验失败"),
    ],
)
def test_should_reject_files_changing_while_streaming(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    operation: str,
    mutate_kind: str,
    detail: str,
) -> None:
    path = tmp_path / "large.bin"
    payload = _large_payload()
    path.write_bytes(payload)
    expected_sha = hashlib.sha256(payload).hexdigest()
    _wrap_read_after_first_chunk(monkeypatch, path, _append_bytes if mutate_kind == "grow" else _truncate_file)
    if operation == "hash_verified":
        action = lambda: storage_module.hash_file_verified(  # noqa: E731
            path, expected_bytes=len(payload), expected_sha256=expected_sha
        )
    elif operation == "hash_stream":
        action = lambda: storage_module.hash_file_stream(path, max_bytes=len(payload))  # noqa: E731
    else:
        action = lambda: storage_module.read_file_verified(  # noqa: E731
            path, expected_bytes=len(payload), expected_sha256=expected_sha
        )
    _assert_recovery_error(action, SYSTEM_RECOVERY_INTEGRITY_FAILED, detail, 422)
    if mutate_kind == "grow":
        assert path.stat().st_size == len(payload) + len(_GROWTH)
    else:
        assert path.stat().st_size == 100


def test_should_reject_same_size_read_content_hash_mismatch(tmp_path: Path) -> None:
    path = tmp_path / "data.bin"
    path.write_bytes(b"aaaa")
    _assert_recovery_error(
        lambda: storage_module.read_file_verified(
            path,
            expected_bytes=4,
            expected_sha256=hashlib.sha256(b"bbbb").hexdigest(),
        ),
        SYSTEM_RECOVERY_INTEGRITY_FAILED,
        "恢复文件校验失败",
        422,
    )


def test_should_remove_partial_copy_when_source_grows_during_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "large.bin"
    destination = tmp_path / "copy.bin"
    payload = _large_payload()
    source.write_bytes(payload)
    _wrap_read_after_first_chunk(monkeypatch, source, _append_bytes)
    _assert_recovery_error(
        lambda: storage_module.copy_file_verified(
            source,
            destination,
            expected_sha256=hashlib.sha256(payload).hexdigest(),
            expected_bytes=len(payload),
        ),
        SYSTEM_RECOVERY_INTEGRITY_FAILED,
        "恢复文件超出大小上限",
        422,
    )
    assert not destination.exists()
    assert source.stat().st_size == len(payload) + len(_GROWTH)


def test_should_map_copy_read_io_error_to_storage_invalid(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = tmp_path / "source.bin"
    destination = tmp_path / "copy.bin"
    source.write_bytes(b"payload")
    monkeypatch.setattr(storage_module.os, "read", _fail_read)
    _assert_recovery_error(
        lambda: storage_module.copy_file_verified(
            source,
            destination,
            expected_sha256=hashlib.sha256(b"payload").hexdigest(),
            expected_bytes=7,
        ),
        SYSTEM_RECOVERY_STORAGE_INVALID,
        "复制恢复文件失败",
        500,
    )
    assert not destination.exists()


@pytest.mark.parametrize(
    ("mode", "detail"),
    [
        ("growth", "恢复文件超出大小上限"),
        ("hash_mismatch", "恢复文件复制校验失败"),
    ],
)
def test_should_keep_partial_copy_when_cleanup_unlink_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str, detail: str
) -> None:
    source = tmp_path / "source.bin"
    destination = tmp_path / "copy.bin"
    payload = _large_payload() if mode == "growth" else b"payload"
    source.write_bytes(payload)
    with monkeypatch.context() as scoped:
        scoped.setattr(storage_module.os, "unlink", _fail_unlink)
        if mode == "growth":
            _wrap_read_after_first_chunk(scoped, source, _append_bytes)
            action = lambda: storage_module.copy_file_verified(  # noqa: E731
                source,
                destination,
                expected_sha256=hashlib.sha256(payload).hexdigest(),
                expected_bytes=len(payload),
            )
        else:
            action = lambda: storage_module.copy_file_verified(  # noqa: E731
                source,
                destination,
                expected_sha256="0" * 64,
                expected_bytes=len(payload),
            )
        _assert_recovery_error(action, SYSTEM_RECOVERY_INTEGRITY_FAILED, detail, 422)
    assert destination.exists()


@pytest.mark.parametrize(
    ("setup_kind", "detail"),
    [
        ("missing_parent", "恢复目标目录不可访问"),
        ("file_parent", "恢复目标目录不合法"),
        ("symlink_parent", "恢复目标目录不合法"),
        ("readonly_parent", "无法创建恢复目标文件"),
    ],
)
def test_should_refuse_copy_destination_parent_or_creation_errors(tmp_path: Path, setup_kind: str, detail: str) -> None:
    source = tmp_path / "source.bin"
    source.write_bytes(b"payload")
    digest = hashlib.sha256(b"payload").hexdigest()
    parent: Path | None = None
    if setup_kind == "missing_parent":
        destination = tmp_path / "missing" / "dest.bin"
    elif setup_kind == "file_parent":
        parent = tmp_path / "parent-file"
        parent.write_bytes(b"x")
        destination = parent / "dest.bin"
    elif setup_kind == "symlink_parent":
        real = tmp_path / "real-parent"
        real.mkdir()
        parent = tmp_path / "link-parent"
        parent.symlink_to(real, target_is_directory=True)
        destination = parent / "dest.bin"
    else:
        parent = tmp_path / "readonly"
        parent.mkdir()
        os.chmod(parent, 0o500)
        destination = parent / "dest.bin"
    try:
        _assert_recovery_error(
            lambda: storage_module.copy_file_verified(source, destination, expected_sha256=digest, expected_bytes=7),
            SYSTEM_RECOVERY_STORAGE_INVALID,
            detail,
            500,
        )
        assert not destination.exists()
    finally:
        if setup_kind == "readonly_parent" and parent is not None:
            os.chmod(parent, 0o700)


def test_should_refuse_rename_when_target_parent_is_unsearchable(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.write_bytes(b"data")
    locked = tmp_path / "locked"
    locked.mkdir()
    os.chmod(locked, 0o000)
    try:
        _assert_recovery_error(
            lambda: storage_module.rename_durable(source, locked / "target"),
            SYSTEM_RECOVERY_STORAGE_INVALID,
            "恢复目标不可访问",
            500,
        )
    finally:
        os.chmod(locked, 0o700)
    assert source.read_bytes() == b"data"
    assert not (locked / "target").exists()


def test_should_raise_os_error_when_rename_source_is_missing(tmp_path: Path) -> None:
    source = tmp_path / "missing"
    target = tmp_path / "target"
    with pytest.raises(FileNotFoundError):
        storage_module.rename_durable(source, target)
    assert not target.exists()


def test_should_rethrow_rename_durable_when_directory_fsync_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "source"
    source.write_bytes(b"data")
    target = tmp_path / "target"
    monkeypatch.setattr(storage_module.os, "fsync", _fail_fsync)
    _assert_recovery_error(
        lambda: storage_module.rename_durable(source, target),
        SYSTEM_RECOVERY_STORAGE_INVALID,
        "无法同步恢复目录",
        500,
    )
    assert not source.exists()
    assert target.read_bytes() == b"data"


def test_should_reject_scan_directory_when_base_is_unsearchable(tmp_path: Path) -> None:
    parent = tmp_path / "locked"
    parent.mkdir()
    tree = parent / "tree"
    tree.mkdir()
    os.chmod(parent, 0o000)
    try:
        _assert_recovery_error(
            lambda: storage_module.scan_tree(tree),
            SYSTEM_RECOVERY_INTEGRITY_FAILED,
            "恢复目录不可访问",
            422,
        )
    finally:
        os.chmod(parent, 0o700)


@pytest.mark.parametrize(
    ("kind", "detail"),
    [
        ("link_dir", "恢复目录包含链接或非目录"),
        ("vanished_dir", "恢复目录不可访问"),
        ("vanished_file", "恢复目录不可访问"),
    ],
)
def test_should_reject_scan_when_child_entry_is_linked_or_vanishes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str, detail: str
) -> None:
    base = tmp_path / "tree"
    base.mkdir()
    (base / "ok.bin").write_bytes(b"data")
    if kind == "link_dir":
        target = tmp_path / "target-dir"
        target.mkdir()
        (base / "link").symlink_to(target, target_is_directory=True)
    else:
        real_walk = storage_module.os.walk

        def fake_walk(top: Any, *args: Any, **kwargs: Any) -> Any:
            for dirpath, dirnames, filenames in real_walk(top, *args, **kwargs):
                if kind == "vanished_dir":
                    dirnames = list(dirnames) + ["vanished-dir"]
                else:
                    filenames = list(filenames) + ["vanished-file"]
                yield dirpath, dirnames, filenames

        monkeypatch.setattr(storage_module.os, "walk", fake_walk)
    _assert_recovery_error(
        lambda: storage_module.scan_tree(base),
        SYSTEM_RECOVERY_INTEGRITY_FAILED,
        detail,
        422,
    )


def test_should_map_scratch_device_stat_error_to_storage_invalid(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = make_config(tmp_path / "app")
    backup_root = Path(config.system_backup_root)
    backup_root.mkdir(parents=True)
    os.chmod(backup_root, 0o700)
    real_stat = storage_module.os.stat
    calls = {"n": 0}

    def failing_stat(path: Any, *args: Any, **kwargs: Any) -> Any:
        calls["n"] += 1
        if Path(path) == backup_root:
            raise OSError("synthetic stat failure")
        return real_stat(path, *args, **kwargs)

    monkeypatch.setattr(storage_module.os, "stat", failing_stat)
    _assert_recovery_error(
        lambda: storage_module.scratch_device(config),
        SYSTEM_RECOVERY_STORAGE_INVALID,
        "无法读取磁盘可用空间",
        500,
    )


# --- system_recovery_verify ------------------------------------------------


def _candidate_fixture(root: Path) -> tuple[Any, set[str]]:
    config = make_config(root / "candidate")
    fixture = seed_business_database(config, project_revisions={1: 5})
    names = {
        "database/main.sqlite3",
        "logos/logo-a.png",
        "organization-logos/org-a.png",
        f"history/objects/{fixture.history_key}/ecrf.docx",
        f"history/objects/{fixture.history_key}/acrf.docx",
        f"history/objects/{fixture.history_key}/logo.bitmap",
    }
    return fixture, names


def _candidate_copy(fixture: Any, tmp_path: Path, label: str = "candidate") -> Path:
    target = tmp_path / f"{label}.sqlite3"
    shutil.copy2(fixture.db_path, target)
    os.chmod(target, 0o600)
    return target


def _verify_source_setup(
    root: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    set_id: str = "d" * 32,
    extra_entries: list[tuple[str, bytes]] | None = None,
) -> tuple[Any, Any, Any, str, Path]:
    config = make_config(root / "app")
    seed_business_database(config, project_revisions={1: 5})
    enable_synthetic_production(monkeypatch)
    snapshot = initialize_installation(config)
    source_config = make_config(root / "source")
    source = seed_business_database(source_config, project_revisions={1: 9})
    directory = write_sealed_full_set(
        config,
        source,
        set_id=set_id,
        installation_id_override=configured_installation_id(config),
        extra_entries=extra_entries,
    )
    return config, snapshot, source, set_id, directory


def _rewrite_sealed_manifest(
    config: Any,
    directory: Path,
    mutate: Callable[[dict[str, Any]], None],
) -> str:
    manifest_path = directory / "manifest.json"
    payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    mutate(payload)
    blob = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    manifest_path.write_bytes(blob)
    os.chmod(manifest_path, 0o600)
    digest = hashlib.sha256(blob).hexdigest()
    connection = direct_control_connect(config)
    try:
        connection.execute(
            "UPDATE set_catalog SET manifest_sha256=? WHERE set_id=?",
            (digest, directory.name),
        )
    finally:
        connection.close()
    return digest


def _insert_dummy_catalog_rows(config: Any, count: int) -> None:
    connection = direct_control_connect(config)
    try:
        for index in range(count):
            connection.execute(
                "INSERT INTO set_catalog(set_id,run_id,origin,captured_at,completed_at,byte_count,"
                "project_count,active_project_count,manifest_sha256,usable,protected_reasons,cleanup_complete)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    f"{index:032x}",
                    f"{index:032x}",
                    "manual",
                    "2099-01-01T00:00:00Z",
                    "2099-01-01T00:01:00Z",
                    1,
                    0,
                    0,
                    "f" * 64,
                    1,
                    "[]",
                    1,
                ),
            )
    finally:
        connection.close()


def _drop_baseline_triggers(path: Path) -> None:
    connection = sqlite3.connect(str(path), isolation_level=None)
    try:
        names = [
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='trigger'"
                " AND tbl_name IN ('design_baseline','design_baseline_artifact')"
            )
        ]
        for name in names:
            connection.execute(f'DROP TRIGGER "{name}"')
    finally:
        connection.close()


def _add_many_tables(path: Path, count: int = 400) -> None:
    connection = sqlite3.connect(str(path), isolation_level=None)
    try:
        connection.execute("PRAGMA foreign_keys = OFF")
        connection.executescript(";".join(f"CREATE TABLE extra_{index}(value INTEGER)" for index in range(count)))
    finally:
        connection.close()


def _patch_candidate_bytes(path: Path, offset: int, value: int) -> None:
    with path.open("r+b") as handle:
        handle.seek(offset)
        handle.write(value.to_bytes(4, "big"))


def _exec_candidate_sql(path: Path, statements: list[tuple[str, tuple[Any, ...]]]) -> None:
    connection = sqlite3.connect(str(path), isolation_level=None)
    try:
        connection.execute("PRAGMA foreign_keys = OFF")
        connection.execute("PRAGMA ignore_check_constraints = ON")
        for statement, params in statements:
            connection.execute(statement, params)
    finally:
        connection.close()


def _corrupt_extra_table_page(path: Path) -> None:
    connection = sqlite3.connect(str(path), isolation_level=None)
    try:
        connection.execute("CREATE TABLE extra_pad(id INTEGER PRIMARY KEY, data TEXT)")
        connection.execute("BEGIN")
        for index in range(2000):
            connection.execute("INSERT INTO extra_pad(data) VALUES(?)", ("x" * 200,))
        connection.execute("COMMIT")
    finally:
        connection.close()
    with path.open("r+b") as handle:
        handle.seek((90 - 1) * 4096)
        handle.write(b"\xff" * 100)


@pytest.mark.parametrize(
    ("content", "detail"),
    [
        (None, "无法确认当前应用版本"),
        ("{not json", "无法确认当前应用版本"),
        ("{}", "无法确认当前应用版本"),
        ('{"version":""}', "当前应用版本不合法"),
        ('{"version":12}', "当前应用版本不合法"),
    ],
)
def test_should_refuse_unusable_current_app_version_manifest(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    content: str | None,
    detail: str,
) -> None:
    app_root = tmp_path / "app"
    package = app_root / "frontend" / "package.json"
    package.parent.mkdir(parents=True)
    if content is not None:
        package.write_text(content, encoding="utf-8")
    fake_file = app_root / "backend" / "src" / "services" / "system_recovery_verify.py"
    fake_file.parent.mkdir(parents=True)
    monkeypatch.setattr(verify_module, "__file__", str(fake_file))

    _assert_recovery_error(
        verify_module.current_app_version,
        SYSTEM_RECOVERY_STORAGE_INVALID,
        detail,
        500,
    )


@pytest.mark.parametrize("kind", ["missing", "directory"])
def test_should_refuse_schema_fingerprint_when_database_cannot_open(
    tmp_path: Path,
    kind: str,
) -> None:
    target = tmp_path / ("missing.sqlite3" if kind == "missing" else "schema_dir")
    if kind == "directory":
        target.mkdir()

    _assert_recovery_error(
        lambda: verify_module.database_schema_fingerprint(target),
        SYSTEM_RECOVERY_INTEGRITY_FAILED,
        "数据库模式不可读取",
        422,
    )


def test_should_refuse_schema_fingerprint_for_corrupt_database_header(tmp_path: Path) -> None:
    fixture, _names = _candidate_fixture(tmp_path)
    path = _candidate_copy(fixture, tmp_path, "schema_bad_header")
    _patch_candidate_bytes(path, 28, 1)

    _assert_recovery_error(
        lambda: verify_module.database_schema_fingerprint(path),
        SYSTEM_RECOVERY_INTEGRITY_FAILED,
        "数据库模式不可读取",
        422,
    )


@pytest.mark.parametrize("mode", ["stop", "deadline"])
def test_should_cancel_schema_fingerprint_when_guard_stops_during_read(
    tmp_path: Path,
    mode: str,
) -> None:
    database = tmp_path / "many.sqlite3"
    connection = sqlite3.connect(str(database))
    try:
        connection.executescript(";".join(f"CREATE TABLE t{index}(value INTEGER)" for index in range(400)))
        connection.commit()
    finally:
        connection.close()
    calls = {"n": 0}
    if mode == "stop":

        def stop() -> bool:
            calls["n"] += 1
            return calls["n"] > 1

        guard = storage_module.WorkGuard(stop=stop)
    else:

        def clock() -> float:
            calls["n"] += 1
            return 0.0 if calls["n"] == 1 else 2.0

        guard = storage_module.WorkGuard(deadline=1.0, clock=clock)

    _assert_recovery_error(
        lambda: verify_module.database_schema_fingerprint(database, guard=guard),
        SYSTEM_RECOVERY_INTEGRITY_FAILED,
        "数据库模式读取被取消或超时",
        409,
    )


@pytest.mark.parametrize(
    ("logical_name", "detail"),
    [
        ("logos/sub/x.png", "项目 Logo 逻辑名不合法"),
        ("organization-logos/sub/x.png", "机构 Logo 逻辑名不合法"),
        ("history/objects/bad/ecrf.docx", "历史原件逻辑名不合法"),
        ("database/other.sqlite3", "恢复来源包含未知命名空间"),
    ],
)
def test_should_refuse_full_set_member_with_malformed_logical_name(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    logical_name: str,
    detail: str,
) -> None:
    config, snapshot, _source, set_id, directory = _verify_source_setup(
        tmp_path,
        monkeypatch,
        extra_entries=[(logical_name, b"synthetic")],
    )
    digest = manifest_sha256(directory)

    _assert_recovery_error(
        lambda: verify_module.preview_recovery_source(
            config,
            target_kind="full_set",
            target_id=set_id,
            expected_manifest_sha256=digest,
            snapshot=snapshot,
        ),
        SYSTEM_RECOVERY_INTEGRITY_FAILED,
        detail,
        422,
    )


def test_should_ignore_records_members_when_resolving_full_set(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config, snapshot, _source, set_id, directory = _verify_source_setup(
        tmp_path,
        monkeypatch,
        extra_entries=[("records/sidecar.json", b"{}")],
    )
    digest = manifest_sha256(directory)

    source = verify_module.resolve_source(
        config,
        target_kind="full_set",
        target_id=set_id,
        expected_manifest_sha256=digest,
        snapshot=snapshot,
    )
    try:
        assert "records/sidecar.json" not in source.files
        assert "database/main.sqlite3" in source.files
    finally:
        source.close()
    preview = verify_module.preview_recovery_source(
        config,
        target_kind="full_set",
        target_id=set_id,
        expected_manifest_sha256=digest,
        snapshot=snapshot,
    )
    assert preview.source_id == set_id


@pytest.mark.parametrize("case", ["database_name", "database_digest"])
def test_should_refuse_full_set_manifest_database_inconsistency(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    case: str,
) -> None:
    extra = [("database/other.sqlite3", b"other")] if case == "database_name" else None
    config, snapshot, _source, set_id, directory = _verify_source_setup(
        tmp_path,
        monkeypatch,
        extra_entries=extra,
    )
    if case == "database_name":

        def mutate(payload: dict[str, Any]) -> None:
            payload["database"]["logical_name"] = "database/other.sqlite3"

        detail = "恢复来源数据库条目重复或不一致"
    else:

        def mutate(payload: dict[str, Any]) -> None:
            payload["database"]["sha256"] = "0" * 64

        detail = "恢复来源数据库条目与清单不一致"
    digest = _rewrite_sealed_manifest(config, directory, mutate)

    _assert_recovery_error(
        lambda: verify_module.preview_recovery_source(
            config,
            target_kind="full_set",
            target_id=set_id,
            expected_manifest_sha256=digest,
            snapshot=snapshot,
        ),
        SYSTEM_RECOVERY_INTEGRITY_FAILED,
        detail,
        422,
    )


def test_should_refuse_full_set_selector_and_absent_installation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config, snapshot, _source, set_id, directory = _verify_source_setup(tmp_path, monkeypatch)
    digest = manifest_sha256(directory)
    fresh = make_config(tmp_path / "fresh")
    snapshot_stub = GenerationSnapshot(
        installation_id="a" * 32,
        control_id="b" * 32,
        counter=0,
        generation="c" * 64,
    )

    _assert_recovery_error(
        lambda: verify_module.resolve_source(
            config,
            target_kind="full_set",
            target_id="bad",
            expected_manifest_sha256=digest,
            snapshot=snapshot,
        ),
        SYSTEM_RECOVERY_NOT_FOUND,
        "恢复来源不存在",
        404,
    )
    _assert_recovery_error(
        lambda: verify_module.resolve_source(
            config,
            target_kind="full_set",
            target_id=set_id,
            expected_manifest_sha256="bad",
            snapshot=snapshot,
        ),
        SYSTEM_RECOVERY_INTEGRITY_FAILED,
        "恢复来源清单摘要不合法",
        422,
    )
    _assert_recovery_error(
        lambda: verify_module.resolve_source(
            fresh,
            target_kind="full_set",
            target_id=set_id,
            expected_manifest_sha256=digest,
            snapshot=snapshot_stub,
        ),
        SYSTEM_RECOVERY_NOT_FOUND,
        "恢复来源不存在",
        404,
    )
    valid = verify_module.resolve_source(
        config,
        target_kind="full_set",
        target_id=set_id,
        expected_manifest_sha256=digest,
        snapshot=snapshot,
    )
    try:
        assert valid.source_id == set_id
    finally:
        valid.close()


def test_should_find_full_set_after_paging_past_newer_catalog_rows(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config, snapshot, _source, set_id, directory = _verify_source_setup(tmp_path, monkeypatch)
    digest = manifest_sha256(directory)
    _insert_dummy_catalog_rows(config, 100)

    source = verify_module.resolve_source(
        config,
        target_kind="full_set",
        target_id=set_id,
        expected_manifest_sha256=digest,
        snapshot=snapshot,
    )
    try:
        assert source.source_id == set_id
    finally:
        source.close()


def test_should_map_broken_control_catalog_to_storage_invalid(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config, snapshot, _source, set_id, directory = _verify_source_setup(tmp_path, monkeypatch)
    digest = manifest_sha256(directory)
    connection = direct_control_connect(config)
    try:
        connection.execute("DROP TABLE set_catalog")
        connection.execute("CREATE TABLE set_catalog(set_id TEXT PRIMARY KEY, run_id TEXT)")
    finally:
        connection.close()

    _assert_recovery_error(
        lambda: verify_module.resolve_source(
            config,
            target_kind="full_set",
            target_id=set_id,
            expected_manifest_sha256=digest,
            snapshot=snapshot,
        ),
        SYSTEM_RECOVERY_STORAGE_INVALID,
        "恢复来源目录不可用",
        500,
    )


@pytest.mark.parametrize("damage", ["table_missing", "columns_wrong", "row_missing"])
def test_should_refuse_candidate_with_damaged_h2_budget_table(
    tmp_path: Path,
    damage: str,
) -> None:
    fixture, names = _candidate_fixture(tmp_path)
    path = _candidate_copy(fixture, tmp_path, damage)
    if damage == "table_missing":
        _exec_candidate_sql(path, [("DROP TABLE design_quick_safety_state", ())])
    elif damage == "columns_wrong":
        _exec_candidate_sql(
            path,
            [
                ("DROP TABLE design_quick_safety_state", ()),
                ("CREATE TABLE design_quick_safety_state(id INTEGER PRIMARY KEY)", ()),
            ],
        )
    else:
        _exec_candidate_sql(
            path,
            [
                ("DROP TABLE design_quick_safety_state", ()),
                (
                    "CREATE TABLE design_quick_safety_state(id INTEGER, accounting_version INTEGER,"
                    " scheduled_limit_bytes INTEGER, protection_limit_bytes INTEGER,"
                    " scheduled_stored_bytes INTEGER, protection_stored_bytes INTEGER,"
                    " scheduled_snapshot_count INTEGER, protection_snapshot_count INTEGER)",
                    (),
                ),
            ],
        )

    _assert_recovery_error(
        lambda: verify_module.verify_candidate_database(path, source_logical_names=names),
        SYSTEM_RECOVERY_INTEGRITY_FAILED,
        "恢复候选 H2 安全预算损坏，拒绝恢复",
        422,
    )
    assert verify_module.verify_candidate_database(fixture.db_path, source_logical_names=names).h2.valid


@pytest.mark.parametrize(
    ("mutation", "detail"),
    [
        ("missing_state", "恢复候选项目设计状态缺失"),
        ("bad_incarnation", "恢复候选项目设计身份不合法"),
        ("bad_revision", "恢复候选项目修订号不合法"),
        ("orphan_state", "恢复候选项目设计状态存在孤立记录"),
    ],
)
def test_should_refuse_candidate_with_invalid_project_design_state(
    tmp_path: Path,
    mutation: str,
    detail: str,
) -> None:
    fixture, names = _candidate_fixture(tmp_path)
    path = _candidate_copy(fixture, tmp_path, mutation)
    statements = {
        "missing_state": [("DELETE FROM project_design_state WHERE project_id=1", ())],
        "bad_incarnation": [("UPDATE project_design_state SET incarnation='BAD' WHERE project_id=1", ())],
        "bad_revision": [("UPDATE project_design_state SET revision=-1 WHERE project_id=1", ())],
        "orphan_state": [
            ("INSERT INTO project_design_state(project_id, incarnation, revision) VALUES(99, ?, 1)", ("ab" * 16,))
        ],
    }[mutation]
    _exec_candidate_sql(path, statements)

    _assert_recovery_error(
        lambda: verify_module.verify_candidate_database(path, source_logical_names=names),
        SYSTEM_RECOVERY_INTEGRITY_FAILED,
        detail,
        422,
    )
    assert 1 in verify_module.verify_candidate_database(fixture.db_path, source_logical_names=names).projects


def test_should_refuse_candidate_when_organization_logo_reference_is_missing(tmp_path: Path) -> None:
    fixture, names = _candidate_fixture(tmp_path)
    path = _candidate_copy(fixture, tmp_path, "org_logo")
    _exec_candidate_sql(path, [("UPDATE organization_preset SET logo_path='missing.png' WHERE id=1", ())])

    _assert_recovery_error(
        lambda: verify_module.verify_candidate_database(path, source_logical_names=names),
        SYSTEM_RECOVERY_INTEGRITY_FAILED,
        "恢复候选引用的机构 Logo 缺失",
        422,
    )
    assert 1 in verify_module.verify_candidate_database(fixture.db_path, source_logical_names=names).projects


@pytest.mark.parametrize(
    ("mutation", "detail"),
    [
        ("invalid_key", "恢复候选历史原件标识不合法"),
        ("invalid_id", "恢复候选历史记录标识不合法"),
        ("incomplete_artifacts", "恢复候选历史原件索引不完整"),
        ("invalid_byte_count", "恢复候选历史原件大小不合法"),
        ("invalid_digest", "恢复候选历史原件摘要不合法"),
        ("missing_artifact", "恢复候选历史原件缺失"),
        ("undeclared_logo", "恢复候选历史记录包含未声明 Logo"),
        ("invalid_logo_hash", "恢复候选历史 Logo 摘要不合法"),
        ("missing_logo", "恢复候选历史 Logo 缺失"),
        ("unreferenced_history", "恢复候选包含未引用的历史原件"),
    ],
)
def test_should_refuse_candidate_with_invalid_baseline_reference(
    tmp_path: Path,
    mutation: str,
    detail: str,
) -> None:
    fixture, original_names = _candidate_fixture(tmp_path)
    names = set(original_names)
    path = _candidate_copy(fixture, tmp_path, mutation)
    if mutation == "missing_artifact":
        names.discard(f"history/objects/{fixture.history_key}/acrf.docx")
    elif mutation == "missing_logo":
        names.discard(f"history/objects/{fixture.history_key}/logo.bitmap")
    elif mutation == "unreferenced_history":
        names.add(f"history/objects/{'9' * 32}/ecrf.docx")
    else:
        _drop_baseline_triggers(path)
        statements = {
            "invalid_key": [("UPDATE design_baseline SET storage_key='BAD' WHERE id=?", (fixture.baseline_id,))],
            "invalid_id": [("UPDATE design_baseline SET id=? WHERE id=?", (b"bad", fixture.baseline_id))],
            "incomplete_artifacts": [
                (
                    "UPDATE design_baseline_artifact SET kind='other' WHERE baseline_id=? AND kind='ecrf'",
                    (fixture.baseline_id,),
                )
            ],
            "invalid_byte_count": [
                (
                    "UPDATE design_baseline_artifact SET byte_count=? WHERE baseline_id=? AND kind='ecrf'",
                    (MAX_SET_BYTES + 1, fixture.baseline_id),
                )
            ],
            "invalid_digest": [
                (
                    "UPDATE design_baseline_artifact SET sha256='bad' WHERE baseline_id=? AND kind='ecrf'",
                    (fixture.baseline_id,),
                )
            ],
            "undeclared_logo": [("UPDATE design_baseline SET asset_hash=NULL WHERE id=?", (fixture.baseline_id,))],
            "invalid_logo_hash": [("UPDATE design_baseline SET asset_hash='bad' WHERE id=?", (fixture.baseline_id,))],
        }[mutation]
        _exec_candidate_sql(path, statements)

    _assert_recovery_error(
        lambda: verify_module.verify_candidate_database(path, source_logical_names=names),
        SYSTEM_RECOVERY_INTEGRITY_FAILED,
        detail,
        422,
    )
    assert 1 in verify_module.verify_candidate_database(fixture.db_path, source_logical_names=original_names).projects


def test_should_accept_candidate_without_baseline_tables(tmp_path: Path) -> None:
    fixture, names = _candidate_fixture(tmp_path)
    path = _candidate_copy(fixture, tmp_path, "no_baseline")
    _exec_candidate_sql(
        path,
        [
            ("DROP TABLE design_baseline_artifact", ()),
            ("DROP TABLE design_baseline", ()),
        ],
    )

    report = verify_module.verify_candidate_database(path, source_logical_names=names)
    assert 1 in report.projects
    assert report.database_bytes > 0


@pytest.mark.parametrize("size", ["empty", "oversized"])
def test_should_refuse_candidate_database_with_invalid_size(tmp_path: Path, size: str) -> None:
    fixture, names = _candidate_fixture(tmp_path)
    path = _candidate_copy(fixture, tmp_path, size)
    if size == "empty":
        path.write_bytes(b"")
    else:
        os.truncate(str(path), MAX_DB_BYTES + 1)
    os.chmod(path, 0o600)

    _assert_recovery_error(
        lambda: verify_module.verify_candidate_database(path, source_logical_names=names),
        SYSTEM_RECOVERY_INTEGRITY_FAILED,
        "恢复候选数据库大小不合法",
        422,
    )
    assert verify_module.verify_candidate_database(fixture.db_path, source_logical_names=names).database_bytes > 0


def test_should_refuse_unreadable_candidate_database_at_connect(tmp_path: Path) -> None:
    fixture, names = _candidate_fixture(tmp_path)
    path = _candidate_copy(fixture, tmp_path, "unreadable")
    os.chmod(path, 0o000)

    _assert_recovery_error(
        lambda: verify_module.verify_candidate_database(path, source_logical_names=names),
        SYSTEM_RECOVERY_INTEGRITY_FAILED,
        "恢复候选数据库不可读取",
        422,
    )
    os.chmod(path, 0o600)
    assert verify_module.verify_candidate_database(fixture.db_path, source_logical_names=names).database_bytes > 0


@pytest.mark.parametrize(
    ("damage", "detail"),
    [
        ("freelist_rows", "恢复候选数据库完整性校验失败"),
        ("extra_table_page", "恢复候选数据库完整性校验失败"),
        ("page_size", "恢复候选数据库校验失败"),
    ],
)
def test_should_refuse_corrupt_candidate_database_integrity(
    tmp_path: Path,
    damage: str,
    detail: str,
) -> None:
    fixture, names = _candidate_fixture(tmp_path)
    path = _candidate_copy(fixture, tmp_path, damage)
    if damage == "freelist_rows":
        _patch_candidate_bytes(path, 36, 1)
    elif damage == "extra_table_page":
        _corrupt_extra_table_page(path)
    else:
        _patch_candidate_bytes(path, 28, 1)

    _assert_recovery_error(
        lambda: verify_module.verify_candidate_database(path, source_logical_names=names),
        SYSTEM_RECOVERY_INTEGRITY_FAILED,
        detail,
        422,
    )
    assert verify_module.verify_candidate_database(fixture.db_path, source_logical_names=names).database_bytes > 0


@pytest.mark.parametrize("damage", ["foreign_key_violation", "foreign_key_mismatch"])
def test_should_refuse_candidate_database_with_broken_foreign_keys(
    tmp_path: Path,
    damage: str,
) -> None:
    fixture, names = _candidate_fixture(tmp_path)
    path = _candidate_copy(fixture, tmp_path, damage)
    if damage == "foreign_key_violation":
        statements = [
            (
                "CREATE TABLE extra_child(id INTEGER PRIMARY KEY, pid INTEGER REFERENCES project(id))",
                (),
            ),
            ("INSERT INTO extra_child(id,pid) VALUES(1,999)", ()),
        ]
    else:
        statements = [
            (
                "CREATE TABLE broken_fk(id INTEGER PRIMARY KEY, pid INTEGER REFERENCES project(missing_column))",
                (),
            )
        ]
    _exec_candidate_sql(path, statements)

    _assert_recovery_error(
        lambda: verify_module.verify_candidate_database(path, source_logical_names=names),
        SYSTEM_RECOVERY_INTEGRITY_FAILED,
        "恢复候选数据库外键校验失败",
        422,
    )
    assert verify_module.verify_candidate_database(fixture.db_path, source_logical_names=names).database_bytes > 0


def test_should_map_missing_project_state_column_to_candidate_validation_error(tmp_path: Path) -> None:
    fixture, names = _candidate_fixture(tmp_path)
    path = _candidate_copy(fixture, tmp_path, "missing_column")
    _exec_candidate_sql(path, [("ALTER TABLE project_design_state DROP COLUMN incarnation", ())])

    _assert_recovery_error(
        lambda: verify_module.verify_candidate_database(path, source_logical_names=names),
        SYSTEM_RECOVERY_INTEGRITY_FAILED,
        "恢复候选数据库校验失败",
        422,
    )
    assert verify_module.verify_candidate_database(fixture.db_path, source_logical_names=names).database_bytes > 0


@pytest.mark.parametrize("mode", ["stop", "deadline"])
def test_should_cancel_candidate_verification_when_guard_stops_during_schema_read(
    tmp_path: Path,
    mode: str,
) -> None:
    fixture, names = _candidate_fixture(tmp_path)
    path = _candidate_copy(fixture, tmp_path, mode)
    _add_many_tables(path)
    calls = {"n": 0}
    kwargs: dict[str, Any] = {"source_logical_names": names}
    if mode == "stop":

        def stop() -> bool:
            calls["n"] += 1
            return calls["n"] > 1

        kwargs["stop"] = stop
    else:

        def clock() -> float:
            calls["n"] += 1
            return 0.0 if calls["n"] == 1 else 2.0

        kwargs["deadline"] = 1.0
        kwargs["clock"] = clock

    _assert_recovery_error(
        lambda: verify_module.verify_candidate_database(path, **kwargs),
        SYSTEM_RECOVERY_INTEGRITY_FAILED,
        "恢复候选校验被取消或超时",
        409,
    )
    assert verify_module.verify_candidate_database(fixture.db_path, source_logical_names=names).database_bytes > 0


def test_should_map_final_hash_read_error_to_candidate_integrity_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture, names = _candidate_fixture(tmp_path)
    real_read = storage_module.os.read

    def failing_read(fd: int, size: int) -> bytes:
        raise OSError("synthetic read failure")

    monkeypatch.setattr(storage_module.os, "read", failing_read)
    _assert_recovery_error(
        lambda: verify_module.verify_candidate_database(fixture.db_path, source_logical_names=names),
        SYSTEM_RECOVERY_INTEGRITY_FAILED,
        "恢复候选数据库不可读取",
        422,
    )
    monkeypatch.setattr(storage_module.os, "read", real_read)
    assert verify_module.verify_candidate_database(fixture.db_path, source_logical_names=names).database_bytes > 0


def test_should_return_preview_when_scratch_cleanup_fails(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config, snapshot, _source, set_id, directory = _verify_source_setup(tmp_path, monkeypatch)
    digest = manifest_sha256(directory)
    calls = {"n": 0}

    def failing_rmtree(path: Any, *args: Any, **kwargs: Any) -> None:
        calls["n"] += 1
        raise OSError("synthetic cleanup failure")

    monkeypatch.setattr(verify_module.shutil, "rmtree", failing_rmtree)

    result = verify_module.preview_recovery_source(
        config,
        target_kind="full_set",
        target_id=set_id,
        expected_manifest_sha256=digest,
        snapshot=snapshot,
    )
    assert result.source_id == set_id
    assert calls["n"] == 1


# === APPEND HERE ===
