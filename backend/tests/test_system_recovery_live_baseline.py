"""B-S2a unused, read-only live-state baseline tests (synthetic tmp_path only)."""

from __future__ import annotations

import dataclasses
import errno
import hashlib
import os
import sqlite3
import time
from pathlib import Path
from typing import Any

import pytest

from src.services import system_maintenance as maintenance
from tests.recovery_control_helpers import make_config, prepare_private_dir, write_sentinel_db

_ROLES = {
    "logos": ("upload", "logos"),
    "organization_logos": ("upload", "organization-logos"),
    "history_objects": ("history", "objects"),
}


def _config(tmp_path: Path, content: bytes = b"synthetic-db-before") -> Any:
    config = make_config(tmp_path)
    write_sentinel_db(config, content)
    return config


def _managed_root(config: Any, role: str) -> Path:
    base_kind, name = _ROLES[role]
    base = Path(config.upload_path) if base_kind == "upload" else Path(config.design_history_path)
    prepare_private_dir(base)
    return prepare_private_dir(base / name)


def _capture(config: Any, **kwargs: Any) -> maintenance._LiveBaseline:
    return maintenance._capture_live_baseline(config, **kwargs)


def _write_private(path: Path, data: bytes = b"x") -> Path:
    path.write_bytes(data)
    os.chmod(path, 0o600)
    return path


class _InfoProxy:
    """Pass-through stat result with only selected attributes overridden."""

    def __init__(self, info: os.stat_result, **overrides: int) -> None:
        self._info = info
        self._overrides = overrides

    def __getattr__(self, name: str) -> Any:
        if name in self._overrides:
            return self._overrides[name]
        return getattr(self._info, name)


class _TrackedScandir:
    def __init__(self, inner: Any, tracker: dict[str, int]) -> None:
        self._inner = inner
        self._tracker = tracker

    def __enter__(self) -> Any:
        self._tracker["entered"] += 1
        return self._inner.__enter__()

    def __exit__(self, *exc: Any) -> Any:
        try:
            return self._inner.__exit__(*exc)
        finally:
            self._tracker["closed"] += 1


@pytest.mark.unit
def test_should_return_frozen_three_string_digest_baseline_without_side_effects(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.services.system_recovery_storage import path_identity

    config = _config(tmp_path)
    before_bytes = Path(config.db_path).read_bytes()

    def no_sqlite(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("baseline must never open SQLite")

    monkeypatch.setattr(sqlite3, "connect", no_sqlite)
    first = _capture(config)
    second = _capture(config)

    assert first == second
    assert dataclasses.is_dataclass(first)
    assert [field.name for field in dataclasses.fields(first)] == [
        "db_identity",
        "db_sha256",
        "managed_stat_sha256",
    ]
    assert all(isinstance(getattr(first, field.name), str) for field in dataclasses.fields(first))
    assert first.db_identity == path_identity(Path(config.db_path))
    assert first.db_sha256 == hashlib.sha256(before_bytes).hexdigest()
    assert len(first.db_identity) == 64
    assert len(first.managed_stat_sha256) == 64
    with pytest.raises(dataclasses.FrozenInstanceError):
        first.db_sha256 = "x"  # type: ignore[misc]
    assert Path(config.db_path).read_bytes() == before_bytes
    assert not Path(config.upload_path).exists()
    assert not Path(config.design_history_path).exists()
    assert not Path(config.system_backup_root).exists()


@pytest.mark.unit
def test_should_accept_zero_byte_and_small_sqlite_main(tmp_path: Path) -> None:
    from src.services.system_recovery_storage import path_identity

    zero_config = _config(tmp_path / "zero", content=b"")
    zero = _capture(zero_config)
    assert zero.db_identity == path_identity(Path(zero_config.db_path))
    assert zero.db_sha256 == hashlib.sha256(b"").hexdigest()

    sqlite_config = make_config(tmp_path / "sqlite")
    prepare_private_dir(Path(sqlite_config.db_path).parent)
    connection = sqlite3.connect(str(sqlite_config.db_path))
    connection.execute("CREATE TABLE sample (value INTEGER)")
    connection.commit()
    connection.close()
    os.chmod(sqlite_config.db_path, 0o600)
    result = _capture(sqlite_config)
    assert result.db_sha256 == hashlib.sha256(Path(sqlite_config.db_path).read_bytes()).hexdigest()


@pytest.mark.unit
def test_should_hash_same_size_db_edit_even_when_mtime_is_restored(tmp_path: Path) -> None:
    config = _config(tmp_path)
    path = Path(config.db_path)
    original = path.stat()
    before = _capture(config)
    raw = bytearray(path.read_bytes())
    raw[0] ^= 1
    path.write_bytes(raw)
    os.utime(path, ns=(original.st_atime_ns, original.st_mtime_ns))
    after = _capture(config)
    assert after.db_sha256 != before.db_sha256


@pytest.mark.unit
def test_should_bind_same_content_database_replacement_by_identity(tmp_path: Path) -> None:
    config = _config(tmp_path)
    path = Path(config.db_path)
    before = _capture(config)
    replacement = path.with_name("replacement.db")
    _write_private(replacement, path.read_bytes())
    os.replace(replacement, path)
    after = _capture(config)
    assert after.db_sha256 == before.db_sha256
    assert after.db_identity != before.db_identity


@pytest.mark.unit
@pytest.mark.parametrize(
    "mutation",
    ["add_file", "delete_file", "rename", "mtime", "mode", "nested_dir", "inode_swap"],
)
def test_should_change_managed_digest_for_managed_mutations(tmp_path: Path, mutation: str) -> None:
    config = _config(tmp_path)
    root = _managed_root(config, "logos")
    asset = _write_private(root / "asset.bin", b"asset")
    before = _capture(config)
    if mutation == "add_file":
        _write_private(root / "extra.bin", b"extra")
    elif mutation == "delete_file":
        asset.unlink()
    elif mutation == "rename":
        asset.rename(root / "renamed.bin")
    elif mutation == "mtime":
        info = asset.stat()
        os.utime(asset, ns=(info.st_atime_ns, info.st_mtime_ns + 1_000_000))
    elif mutation == "mode":
        os.chmod(asset, 0o400)
    elif mutation == "nested_dir":
        prepare_private_dir(root / "nested" / "empty")
    else:
        replacement = root / "replacement.bin"
        _write_private(replacement, asset.read_bytes())
        os.replace(replacement, asset)
    after = _capture(config)
    assert after.managed_stat_sha256 != before.managed_stat_sha256
    assert after.db_identity == before.db_identity
    assert after.db_sha256 == before.db_sha256


@pytest.mark.unit
def test_should_distinguish_missing_empty_and_nested_managed_roots(tmp_path: Path) -> None:
    config = _config(tmp_path)
    absent = _capture(config)
    root = _managed_root(config, "logos")
    empty = _capture(config)
    prepare_private_dir(root / "empty-child")
    nested = _capture(config)
    assert len({absent.managed_stat_sha256, empty.managed_stat_sha256, nested.managed_stat_sha256}) == 3


@pytest.mark.unit
def test_should_accept_non_exact_0700_managed_root_without_group_world_write(tmp_path: Path) -> None:
    config = _config(tmp_path)
    root = _managed_root(config, "logos")
    os.chmod(root, 0o755)
    _write_private(root / "asset.bin", b"asset")
    result = _capture(config)
    assert len(result.managed_stat_sha256) == 64


@pytest.mark.unit
def test_should_ignore_unrelated_protected_sibling_and_never_open_managed_contents(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config(tmp_path)
    root = _managed_root(config, "logos")
    asset = _write_private(root / "asset.bin", b"managed")
    before = _capture(config)
    (root.parent / ("logos.crf-recovery-protection-" + "a" * 32)).mkdir(mode=0o700)

    opened = os.open

    def restricted_open(path: Any, flags: int, *args: Any, **kwargs: Any) -> int:
        assert Path(os.fsdecode(path)).name != asset.name, "managed content must not be opened"
        assert flags & (os.O_CREAT | os.O_TRUNC | os.O_APPEND | os.O_WRONLY | os.O_RDWR) == 0
        return opened(path, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", restricted_open)
    assert _capture(config) == before


@pytest.mark.unit
def test_should_not_depend_on_reported_atime(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = _config(tmp_path)
    _managed_root(config, "logos")
    before = _capture(config)
    real_stat = os.stat
    real_fstat = os.fstat

    def stat_spy(path: Any, *args: Any, **kwargs: Any) -> Any:
        info = real_stat(path, *args, **kwargs)
        return _InfoProxy(info, st_atime_ns=info.st_atime_ns + 1_000_000_000, st_atime=info.st_atime + 1)

    def fstat_spy(fd: int) -> Any:
        info = real_fstat(fd)
        return _InfoProxy(info, st_atime_ns=info.st_atime_ns + 1_000_000_000, st_atime=info.st_atime + 1)

    monkeypatch.setattr(os, "stat", stat_spy)
    monkeypatch.setattr(os, "fstat", fstat_spy)
    assert _capture(config) == before


@pytest.mark.unit
@pytest.mark.parametrize("shape", ["none", "zero_wal", "zero_wal_zero_shm", "zero_wal_max_shm"])
def test_should_accept_only_trusted_database_cache_shapes_and_normalize_between_samples(
    tmp_path: Path, shape: str
) -> None:
    config = _config(tmp_path)
    path = Path(config.db_path)
    before = _capture(config)
    if shape == "zero_wal":
        _write_private(Path(str(path) + "-wal"), b"")
    elif shape == "zero_wal_zero_shm":
        _write_private(Path(str(path) + "-wal"), b"")
        _write_private(Path(str(path) + "-shm"), b"")
    elif shape == "zero_wal_max_shm":
        _write_private(Path(str(path) + "-wal"), b"")
        _write_private(Path(str(path) + "-shm"), b"\0" * 32768)
    assert _capture(config) == before


@pytest.mark.unit
@pytest.mark.parametrize(
    "shape",
    [
        "journal",
        "nonempty_wal",
        "orphan_shm",
        "oversize_shm",
        "writable_shm",
        "hardlink_wal",
        "symlink_wal",
        "fifo_wal",
    ],
)
def test_should_refuse_unsafe_database_families(tmp_path: Path, shape: str) -> None:
    config = _config(tmp_path)
    base = str(config.db_path)
    if shape == "journal":
        _write_private(Path(base + "-journal"), b"")
    elif shape == "nonempty_wal":
        _write_private(Path(base + "-wal"), b"payload")
    elif shape == "orphan_shm":
        _write_private(Path(base + "-shm"), b"")
    elif shape == "oversize_shm":
        _write_private(Path(base + "-wal"), b"")
        _write_private(Path(base + "-shm"), b"\0" * 32769)
    elif shape == "writable_shm":
        _write_private(Path(base + "-wal"), b"")
        _write_private(Path(base + "-shm"), b"\0")
        os.chmod(Path(base + "-shm"), 0o666)
    elif shape == "hardlink_wal":
        _write_private(Path(base + "-wal"), b"")
        os.link(Path(base + "-wal"), Path(base + "-wal-link"))
    elif shape == "symlink_wal":
        target = Path(base + ".target")
        _write_private(target, b"")
        Path(base + "-wal").symlink_to(target)
    else:
        os.mkfifo(Path(base + "-wal"), 0o600)
    with pytest.raises(maintenance.MaintenanceStateError, match="live state baseline is unprovable"):
        _capture(config)


@pytest.mark.unit
@pytest.mark.parametrize("shape", ["fifo_main", "symlink_main", "foreign_dev", "foreign_uid"])
def test_should_refuse_unsafe_main_database_entries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, shape: str
) -> None:
    config = _config(tmp_path)
    path = Path(config.db_path)
    if shape == "fifo_main":
        path.unlink()
        os.mkfifo(path, 0o600)
    elif shape == "symlink_main":
        target = path.with_name("target.db")
        _write_private(target, path.read_bytes())
        path.unlink()
        path.symlink_to(target)
    elif shape == "foreign_dev":
        real_stat = os.stat
        real_fstat = os.fstat
        main_ino = path.stat().st_ino
        foreign = path.stat().st_dev + 7

        def stat_spy(name: Any, *args: Any, **kwargs: Any) -> Any:
            info = real_stat(name, *args, **kwargs)
            if os.fsdecode(name) == path.name:
                return _InfoProxy(info, st_dev=foreign)
            return info

        def fstat_spy(fd: int) -> Any:
            info = real_fstat(fd)
            if info.st_ino == main_ino:
                return _InfoProxy(info, st_dev=foreign)
            return info

        monkeypatch.setattr(os, "stat", stat_spy)
        monkeypatch.setattr(os, "fstat", fstat_spy)
    else:
        real_stat = os.stat

        def stat_spy(name: Any, *args: Any, **kwargs: Any) -> Any:
            info = real_stat(name, *args, **kwargs)
            if os.fsdecode(name) == path.name:
                return _InfoProxy(info, st_uid=os.geteuid() + 1)
            return info

        monkeypatch.setattr(os, "stat", stat_spy)
    with pytest.raises(maintenance.MaintenanceStateError, match="live state baseline is unprovable"):
        _capture(config)


@pytest.mark.unit
def test_should_accept_genuine_absent_managed_root_and_ancestor_without_creating(tmp_path: Path) -> None:
    config = _config(tmp_path)
    missing_parent = tmp_path / "missing" / "uploads"
    config.storage.upload_path = str(missing_parent)
    result = _capture(config)
    assert len(result.managed_stat_sha256) == 64
    assert not (tmp_path / "missing").exists()
    assert not Path(config.design_history_path).exists()


@pytest.mark.unit
@pytest.mark.parametrize(
    "scenario",
    [
        "root_symlink",
        "ancestor_symlink",
        "managed_symlink",
        "managed_hardlink",
        "managed_fifo",
        "foreign_device_descendant",
        "foreign_uid_entry",
        "read_error",
        "writable_root",
        "unsafe_writable_ancestor",
    ],
)
def test_should_refuse_unsafe_managed_roots_and_entries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scenario: str
) -> None:
    config = _config(tmp_path)
    if scenario == "root_symlink":
        target = prepare_private_dir(tmp_path / "real-logos")
        prepare_private_dir(Path(config.upload_path))
        (Path(config.upload_path) / "logos").symlink_to(target, target_is_directory=True)
    elif scenario == "ancestor_symlink":
        target = prepare_private_dir(tmp_path / "real-uploads")
        Path(config.upload_path).symlink_to(target, target_is_directory=True)
    elif scenario == "managed_symlink":
        root = _managed_root(config, "logos")
        (root / "link").symlink_to(Path(config.db_path))
    elif scenario == "managed_hardlink":
        root = _managed_root(config, "logos")
        _write_private(root / "asset.bin")
        os.link(root / "asset.bin", root / "linked.bin")
    elif scenario == "managed_fifo":
        root = _managed_root(config, "logos")
        os.mkfifo(root / "fifo", 0o600)
    elif scenario == "foreign_device_descendant":
        root = _managed_root(config, "logos")
        asset = _write_private(root / "asset.bin")
        real_stat = os.stat
        root_dev = root.stat().st_dev

        def stat_spy(name: Any, *args: Any, **kwargs: Any) -> Any:
            info = real_stat(name, *args, **kwargs)
            if os.fsdecode(name) == asset.name and kwargs.get("dir_fd") is not None:
                return _InfoProxy(info, st_dev=root_dev + 7)
            return info

        monkeypatch.setattr(os, "stat", stat_spy)
    elif scenario == "foreign_uid_entry":
        root = _managed_root(config, "logos")
        asset = _write_private(root / "asset.bin")
        real_stat = os.stat

        def stat_spy(name: Any, *args: Any, **kwargs: Any) -> Any:
            info = real_stat(name, *args, **kwargs)
            if os.fsdecode(name) == asset.name and kwargs.get("dir_fd") is not None:
                return _InfoProxy(info, st_uid=os.geteuid() + 1)
            return info

        monkeypatch.setattr(os, "stat", stat_spy)
    elif scenario == "read_error":
        _managed_root(config, "logos")
        real_scandir = os.scandir

        def scandir_spy(path: Any = ".") -> Any:
            if isinstance(path, int):
                raise OSError(errno.EIO, "synthetic scan failure")
            return real_scandir(path)

        monkeypatch.setattr(os, "scandir", scandir_spy)
    elif scenario == "writable_root":
        root = _managed_root(config, "logos")
        os.chmod(root, 0o775)
    else:
        shared = tmp_path / "shared"
        shared.mkdir()
        os.chmod(shared, 0o777)
        config.storage.upload_path = str(shared / "uploads")
    with pytest.raises(maintenance.MaintenanceStateError, match="live state baseline is unprovable"):
        _capture(config)


@pytest.mark.unit
@pytest.mark.parametrize(
    "scenario",
    ["unsafe_parent_mode", "runtime_root_mismatch", "capability_missing", "overlap_nested", "overlap_backup"],
)
def test_should_refuse_unsafe_paths_and_missing_capabilities(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scenario: str
) -> None:
    config = _config(tmp_path)
    if scenario == "unsafe_parent_mode":
        os.chmod(Path(config.db_path).parent, 0o775)
    elif scenario == "runtime_root_mismatch":
        real_uploads = prepare_private_dir(tmp_path / "real-uploads")
        (tmp_path / "linked-uploads").symlink_to(real_uploads, target_is_directory=True)
        config.storage.upload_path = str(tmp_path / "linked-uploads")
    elif scenario == "capability_missing":
        monkeypatch.setattr(
            maintenance, "_baseline_CAPABILITIES", {key: False for key in maintenance._baseline_CAPABILITIES}
        )
    elif scenario == "overlap_nested":
        root = _managed_root(config, "logos")
        config.storage.design_history_path = str(root / "history-inside")
    else:
        config.storage.system_backup_path = str(Path(config.upload_path))
    with pytest.raises(maintenance.MaintenanceStateError, match="live state baseline is unprovable"):
        _capture(config)


@pytest.mark.unit
def test_should_refuse_database_and_combined_byte_caps(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = _config(tmp_path, content=b"0123456789")
    monkeypatch.setattr(maintenance, "_baseline_MAX_DB_BYTES", 9)
    with pytest.raises(maintenance.MaintenanceStateError, match="live state baseline is unprovable"):
        _capture(config)
    monkeypatch.setattr(maintenance, "_baseline_MAX_DB_BYTES", 1024)
    root = _managed_root(config, "logos")
    _write_private(root / "asset.bin", b"x")
    monkeypatch.setattr(maintenance, "_baseline_MAX_SET_BYTES", 10)
    with pytest.raises(maintenance.MaintenanceStateError, match="live state baseline is unprovable"):
        _capture(config)


@pytest.mark.unit
def test_should_enforce_aggregate_file_and_directory_budgets_across_roots(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config(tmp_path)
    logos = _managed_root(config, "logos")
    _write_private(logos / "one.bin")
    monkeypatch.setattr(maintenance, "_baseline_MAX_FILES", 1)
    assert _capture(config).managed_stat_sha256
    organization = _managed_root(config, "organization_logos")
    _write_private(organization / "two.bin")
    with pytest.raises(maintenance.MaintenanceStateError, match="live state baseline is unprovable"):
        _capture(config)
    (organization / "two.bin").unlink()
    organization.rmdir()
    prepare_private_dir(Path(config.upload_path) / "organization-logos")
    with pytest.raises(maintenance.MaintenanceStateError, match="live state baseline is unprovable"):
        _capture(config)


@pytest.mark.unit
def test_should_enforce_entry_depth_and_path_budgets_during_enumeration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config(tmp_path)
    root = _managed_root(config, "logos")
    for index in range(6):
        _write_private(root / f"file-{index}.bin")
    monkeypatch.setattr(maintenance, "_baseline_MAX_FILES", 1)
    with pytest.raises(maintenance.MaintenanceStateError, match="live state baseline is unprovable"):
        _capture(config)
    for index in range(6):
        (root / f"file-{index}.bin").unlink()
    monkeypatch.setattr(maintenance, "_baseline_MAX_FILES", 100000)
    monkeypatch.setattr(maintenance, "_baseline_MAX_PATH_BYTES", 10)
    _write_private(root / "abcdefghijk")
    with pytest.raises(maintenance.MaintenanceStateError, match="live state baseline is unprovable"):
        _capture(config)
    (root / "abcdefghijk").unlink()
    monkeypatch.setattr(maintenance, "_baseline_MAX_PATH_BYTES", 4096)
    current = root
    for index in range(64):
        current = prepare_private_dir(current / f"d{index}")
    assert _capture(config).managed_stat_sha256
    prepare_private_dir(current / "overflow")
    with pytest.raises(maintenance.MaintenanceStateError, match="live state baseline is unprovable"):
        _capture(config)


@pytest.mark.unit
def test_should_refuse_expired_deadline_before_path_work_and_mid_sample(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config(tmp_path, content=b"x" * (2 * 1024 * 1024 + 17))
    reads = {"n": 0}
    real_read = os.read

    def read_spy(fd: int, count: int) -> bytes:
        reads["n"] += 1
        return real_read(fd, count)

    monkeypatch.setattr(os, "read", read_spy)
    with pytest.raises(maintenance.MaintenanceStateError, match="live state baseline is unprovable"):
        _capture(config, deadline=time.monotonic() - 1)
    assert reads["n"] == 0
    monkeypatch.undo()

    real_monotonic = time.monotonic
    now = [real_monotonic()]

    def clock() -> float:
        return now[0]

    monkeypatch.setattr(time, "monotonic", clock)
    real_open = os.open
    opened_main = {"n": 0}

    def open_spy(path: Any, flags: int, *args: Any, **kwargs: Any) -> int:
        fd = real_open(path, flags, *args, **kwargs)
        if os.fsdecode(path) == Path(config.db_path).name and kwargs.get("dir_fd") is not None:
            opened_main["n"] += 1
            now[0] += 1000
        return fd

    monkeypatch.setattr(os, "open", open_spy)
    with pytest.raises(maintenance.MaintenanceStateError, match="live state baseline is unprovable"):
        _capture(config)
    assert opened_main["n"] == 1
    monkeypatch.undo()

    monkeypatch.setattr(time, "monotonic", clock)
    now[0] = real_monotonic()
    reads["n"] = 0

    def chunk_spy(fd: int, count: int) -> bytes:
        data = real_read(fd, count)
        reads["n"] += 1
        now[0] += 1000
        return data

    monkeypatch.setattr(os, "read", chunk_spy)
    with pytest.raises(maintenance.MaintenanceStateError, match="live state baseline is unprovable"):
        _capture(config)
    assert reads["n"] == 1


@pytest.mark.unit
def test_should_close_all_opened_descriptors_and_iterators_on_success_and_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_open = os.open
    real_close = os.close
    real_fstat = os.fstat
    real_scandir = os.scandir
    original_target_close = maintenance._baseline_ChainHandle.close_target

    def run_and_check(scenario: str) -> None:
        config = _config(tmp_path / scenario)
        root = _managed_root(config, "logos")
        if scenario == "bad_link":
            (root / "bad-link").symlink_to(Path(config.db_path))
        elif scenario in {"scan_error", "close_error"}:
            _write_private(root / "asset.bin", b"x")
        target_parent = Path(config.db_path).parent.stat()
        live_fds: dict[int, int] = {}
        close_attempts: dict[int, int] = {}
        violations: list[str] = []
        live_iterators: dict[int, int] = {}
        iterator_state = {"entered": 0, "closed": 0, "created": 0, "yielded": []}
        iterator_exits: list[Any] = []
        acquisitions = {"next": 0}
        milestone = {
            "injected": 0,
            "target_calls": 0,
            "target_acq": None,
            "target_release_seen": False,
            "target_acq_live_after_release": None,
        }
        caught: list[BaseException] = []
        results: list[Any] = []

        class _LiveScandir:
            def __init__(self, inner: Any, token: int, *, fail_after_first: bool) -> None:
                self._inner = inner
                self._entered_inner: Any = None
                self._token = token
                self._fail_after_first = fail_after_first
                self._yielded_once = False

            def __enter__(self) -> "_LiveScandir":
                self._entered_inner = self._inner.__enter__()
                iterator_state["entered"] += 1
                return self

            def __exit__(self, *exc: Any) -> Any:
                try:
                    return self._inner.__exit__(*exc)
                finally:
                    iterator_state["closed"] += 1
                    live_iterators.pop(self._token, None)
                    iterator_exits.append(exc[1] if exc[0] is not None else None)

            def __iter__(self) -> "_LiveScandir":
                return self

            def __next__(self) -> Any:
                if self._fail_after_first and self._yielded_once:
                    raise OSError(errno.EIO, "synthetic mid-enumeration read error")
                item = next(self._entered_inner)
                self._yielded_once = True
                iterator_state["yielded"].append(item.name)
                return item

        def open_spy(path: Any, flags: int, *args: Any, **kwargs: Any) -> int:
            fd = real_open(path, flags, *args, **kwargs)
            acquisitions["next"] += 1
            if fd in live_fds:
                violations.append(f"live descriptor reused: {fd}")
            live_fds[fd] = acquisitions["next"]
            return fd

        def close_spy(fd: int) -> None:
            if fd not in live_fds:
                violations.append(f"close of non-live descriptor: {fd}")
                return
            acquisition = live_fds.pop(fd)
            close_attempts[acquisition] = close_attempts.get(acquisition, 0) + 1
            real_close(fd)

        def scandir_spy(path: Any = ".") -> Any:
            inner = real_scandir(path)
            if isinstance(path, int):
                iterator_state["created"] += 1
                token = iterator_state["created"]
                live_iterators[token] = path
                return _LiveScandir(inner, token, fail_after_first=(scenario == "scan_error"))
            return inner

        def close_target_spy(handle: Any) -> None:
            target_fd = handle.target_fd
            is_target = False
            if target_fd is not None:
                info = real_fstat(target_fd)
                is_target = (info.st_dev, info.st_ino) == (target_parent.st_dev, target_parent.st_ino)
            if is_target:
                milestone["target_calls"] += 1
                if scenario == "close_error" and milestone["injected"] == 0:
                    milestone["target_acq"] = live_fds.get(target_fd)
                    original_target_close(handle)
                    milestone["injected"] += 1
                    milestone["target_release_seen"] = target_fd not in live_fds
                    milestone["target_acq_live_after_release"] = milestone["target_acq"] in live_fds.values()
                    raise OSError(errno.EIO, "synthetic final target close failure after release")
            original_target_close(handle)

        snapshot: dict[str, Any] = {}
        try:
            with monkeypatch.context() as context:
                context.setattr(os, "open", open_spy)
                context.setattr(os, "close", close_spy)
                context.setattr(os, "scandir", scandir_spy)
                if scenario == "close_error":
                    context.setattr(maintenance._baseline_ChainHandle, "close_target", close_target_spy)
                try:
                    results.append(_capture(config))
                except BaseException as exc:  # recorded; asserted outside capture
                    caught.append(exc)
        finally:
            snapshot["live_fds"] = dict(live_fds)
            snapshot["violations"] = list(violations)
            snapshot["live_iterators"] = dict(live_iterators)
            snapshot["close_attempts"] = dict(close_attempts)
            snapshot["acquisitions"] = acquisitions["next"]
            snapshot["entered"] = iterator_state["entered"]
            snapshot["closed"] = iterator_state["closed"]
            snapshot["created"] = iterator_state["created"]
            snapshot["yielded"] = list(iterator_state["yielded"])
            snapshot["iterator_exits"] = list(iterator_exits)
            snapshot["caught"] = list(caught)
            snapshot["results"] = list(results)
            snapshot["milestone"] = dict(milestone)
            for fd in list(live_fds):
                real_close(fd)
                live_fds.pop(fd)
        assert snapshot["violations"] == []
        assert snapshot["live_fds"] == {}
        assert snapshot["live_iterators"] == {}
        assert snapshot["close_attempts"], "expected acquired descriptors"
        assert len(snapshot["close_attempts"]) == snapshot["acquisitions"]
        assert all(count == 1 for count in snapshot["close_attempts"].values())
        assert snapshot["entered"] >= 1
        assert snapshot["entered"] == snapshot["closed"] == snapshot["created"]
        if scenario == "success":
            assert snapshot["caught"] == []
            assert len(snapshot["results"]) == 1
            assert len(snapshot["results"][0].managed_stat_sha256) == 64
        else:
            assert len(snapshot["caught"]) == 1
            assert isinstance(snapshot["caught"][0], maintenance.MaintenanceStateError)
            assert "live state baseline is unprovable" in str(snapshot["caught"][0])
            assert snapshot["results"] == []
        if scenario == "bad_link":
            assert snapshot["yielded"] == ["bad-link"]
            assert snapshot["iterator_exits"] == [None]
        elif scenario == "scan_error":
            assert snapshot["yielded"] == ["asset.bin"]
            assert len(snapshot["iterator_exits"]) == 1
            assert getattr(snapshot["iterator_exits"][0], "errno", None) == errno.EIO
        elif scenario == "close_error":
            assert snapshot["milestone"]["injected"] == 1
            assert snapshot["milestone"]["target_calls"] == 1
            assert snapshot["milestone"]["target_release_seen"] is True
            assert snapshot["milestone"]["target_acq_live_after_release"] is False
            target_acq = snapshot["milestone"]["target_acq"]
            assert target_acq is not None
            assert snapshot["close_attempts"][target_acq] == 1
            assert getattr(snapshot["caught"][0].__cause__, "errno", None) == errno.EIO
        else:
            assert snapshot["milestone"]["injected"] == 0

    run_and_check("success")
    run_and_check("bad_link")
    run_and_check("scan_error")
    run_and_check("close_error")


@pytest.mark.unit
def test_should_refuse_unstable_database_family_and_config_during_sample(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config(tmp_path, content=b"0123456789")
    db_path = Path(config.db_path)
    real_read = os.read

    def append_spy(fd: int, count: int) -> bytes:
        data = real_read(fd, count)
        with db_path.open("ab") as stream:
            stream.write(b"x")
        return data

    with monkeypatch.context() as context:
        context.setattr(os, "read", append_spy)
        with pytest.raises(maintenance.MaintenanceStateError, match="live state baseline is unprovable"):
            _capture(config)
    db_path.write_bytes(b"0123456789")
    os.chmod(db_path, 0o600)

    def wal_spy(fd: int, count: int) -> bytes:
        data = real_read(fd, count)
        Path(str(db_path) + "-wal").touch()
        os.chmod(str(db_path) + "-wal", 0o600)
        return data

    with monkeypatch.context() as context:
        context.setattr(os, "read", wal_spy)
        with pytest.raises(maintenance.MaintenanceStateError, match="live state baseline is unprovable"):
            _capture(config)
    Path(str(db_path) + "-wal").unlink()

    def config_spy(fd: int, count: int) -> bytes:
        data = real_read(fd, count)
        config.storage.upload_path = str(tmp_path / "changed-uploads")
        return data

    with monkeypatch.context() as context:
        context.setattr(os, "read", config_spy)
        with pytest.raises(maintenance.MaintenanceStateError, match="live state baseline is unprovable"):
            _capture(config)


@pytest.mark.unit
def test_should_refuse_unstable_managed_directory_metadata_during_sample(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config(tmp_path)
    root = _managed_root(config, "logos")
    _write_private(root / "asset.bin")
    real_stat = os.stat
    mutated = {"done": False}

    def stat_spy(name: Any, *args: Any, **kwargs: Any) -> Any:
        info = real_stat(name, *args, **kwargs)
        if not mutated["done"] and os.fsdecode(name) == "asset.bin" and kwargs.get("dir_fd") is not None:
            mutated["done"] = True
            os.utime(root, ns=(root.stat().st_atime_ns, root.stat().st_mtime_ns + 1_000_000))
        return info

    monkeypatch.setattr(os, "stat", stat_spy)
    with pytest.raises(maintenance.MaintenanceStateError, match="live state baseline is unprovable"):
        _capture(config)


@pytest.mark.unit
def test_should_keep_private_baseline_uncalled_and_without_public_export() -> None:
    assert hasattr(maintenance, "_capture_live_baseline")
    assert hasattr(maintenance, "_LiveBaseline")
    assert not hasattr(maintenance, "capture_live_baseline")
    if hasattr(maintenance, "__all__"):
        assert "_capture_live_baseline" not in maintenance.__all__
        assert "_LiveBaseline" not in maintenance.__all__
    source_root = Path(__file__).resolve().parents[1] / "src"
    for path in source_root.rglob("*.py"):
        if path.name == "system_maintenance.py":
            continue
        text = path.read_text(encoding="utf-8")
        assert "_capture_live_baseline" not in text
        assert "_LiveBaseline" not in text


@pytest.mark.unit
def test_should_enforce_file_count_budget_before_directory_budget(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config(tmp_path)
    root = _managed_root(config, "logos")
    for index in range(3):
        _write_private(root / f"file-{index}.bin")
    monkeypatch.setattr(maintenance, "_baseline_MAX_FILES", 2)
    with pytest.raises(maintenance.MaintenanceStateError, match="live state baseline is unprovable"):
        _capture(config)


@pytest.mark.unit
def test_should_refuse_foreign_uid_ancestor(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = _config(tmp_path)
    target_ino = tmp_path.stat().st_ino
    real_stat = os.stat
    real_fstat = os.fstat

    def stat_spy(name: Any, *args: Any, **kwargs: Any) -> Any:
        info = real_stat(name, *args, **kwargs)
        if kwargs.get("dir_fd") is not None and info.st_ino == target_ino:
            return _InfoProxy(info, st_uid=os.geteuid() + 1)
        return info

    def fstat_spy(fd: int) -> Any:
        info = real_fstat(fd)
        if info.st_ino == target_ino:
            return _InfoProxy(info, st_uid=os.geteuid() + 1)
        return info

    monkeypatch.setattr(os, "stat", stat_spy)
    monkeypatch.setattr(os, "fstat", fstat_spy)
    with pytest.raises(maintenance.MaintenanceStateError, match="live state baseline is unprovable"):
        _capture(config)


@pytest.mark.unit
def test_should_refuse_root_level_database_path(tmp_path: Path) -> None:
    config = _config(tmp_path)
    config.database.path = "/"
    with pytest.raises(maintenance.MaintenanceStateError, match="live state baseline is unprovable"):
        _capture(config)


@pytest.mark.unit
def test_should_refuse_missing_edge_under_shared_writable_ancestor(tmp_path: Path) -> None:
    config = _config(tmp_path)
    shared = tmp_path / "shared"
    shared.mkdir()
    os.chmod(shared, 0o1777)
    config.storage.upload_path = str(shared / "missing-uploads")
    with pytest.raises(maintenance.MaintenanceStateError, match="live state baseline is unprovable"):
        _capture(config)


@pytest.mark.unit
@pytest.mark.parametrize(
    "scenario", ["anchor_open_error", "component_stat_error", "component_open_error", "component_identity_mismatch"]
)
def test_should_refuse_chain_open_errors(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scenario: str) -> None:
    config = _config(tmp_path)
    real_open = os.open
    real_stat = os.stat

    if scenario == "anchor_open_error":

        def open_spy(path: Any, flags: int, *args: Any, **kwargs: Any) -> int:
            if os.fsdecode(path) == "/":
                raise OSError(errno.EACCES, "synthetic anchor failure")
            return real_open(path, flags, *args, **kwargs)

        monkeypatch.setattr(os, "open", open_spy)
    elif scenario == "component_stat_error":

        def stat_spy(name: Any, *args: Any, **kwargs: Any) -> Any:
            if os.fsdecode(name) == "data" and kwargs.get("dir_fd") is not None:
                raise OSError(errno.EACCES, "synthetic component stat failure")
            return real_stat(name, *args, **kwargs)

        monkeypatch.setattr(os, "stat", stat_spy)
    elif scenario == "component_open_error":

        def open_spy(path: Any, flags: int, *args: Any, **kwargs: Any) -> int:
            if os.fsdecode(path) == "data" and kwargs.get("dir_fd") is not None:
                raise OSError(errno.EACCES, "synthetic component open failure")
            return real_open(path, flags, *args, **kwargs)

        monkeypatch.setattr(os, "open", open_spy)
    else:

        def stat_spy(name: Any, *args: Any, **kwargs: Any) -> Any:
            info = real_stat(name, *args, **kwargs)
            if os.fsdecode(name) == "data" and kwargs.get("dir_fd") is not None:
                return _InfoProxy(info, st_ino=info.st_ino + 1)
            return info

        monkeypatch.setattr(os, "stat", stat_spy)
    with pytest.raises(maintenance.MaintenanceStateError, match="live state baseline is unprovable"):
        _capture(config)


@pytest.mark.unit
@pytest.mark.parametrize(
    "scenario",
    [
        "entry_stat_error",
        "child_open_error",
        "child_fstat_before_mismatch",
        "child_fstat_after_mismatch",
        "dir_after_stat_error",
        "dir_after_stat_mismatch",
    ],
)
def test_should_refuse_managed_scan_errors(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scenario: str) -> None:
    config = _config(tmp_path)
    root = _managed_root(config, "logos")
    _write_private(root / "asset.bin")
    nested = prepare_private_dir(root / "nested")
    _write_private(nested / "inner.bin")
    real_stat = os.stat
    real_open = os.open
    real_fstat = os.fstat
    nested_fds: set[int] = set()
    fstat_counts: dict[int, int] = {}
    nested_stat_calls = {"n": 0}

    if scenario == "entry_stat_error":

        def stat_spy(name: Any, *args: Any, **kwargs: Any) -> Any:
            if os.fsdecode(name) == "asset.bin" and kwargs.get("dir_fd") is not None:
                raise OSError(errno.EACCES, "synthetic entry stat failure")
            return real_stat(name, *args, **kwargs)

        monkeypatch.setattr(os, "stat", stat_spy)
    elif scenario == "child_open_error":

        def open_spy(path: Any, flags: int, *args: Any, **kwargs: Any) -> int:
            if os.fsdecode(path) == "nested" and kwargs.get("dir_fd") is not None:
                raise OSError(errno.EACCES, "synthetic child open failure")
            return real_open(path, flags, *args, **kwargs)

        monkeypatch.setattr(os, "open", open_spy)
    elif scenario in {"child_fstat_before_mismatch", "child_fstat_after_mismatch"}:

        def open_spy(path: Any, flags: int, *args: Any, **kwargs: Any) -> int:
            fd = real_open(path, flags, *args, **kwargs)
            if os.fsdecode(path) == "nested" and kwargs.get("dir_fd") is not None:
                nested_fds.add(fd)
            return fd

        def fstat_spy(fd: int) -> Any:
            info = real_fstat(fd)
            if fd in nested_fds:
                count = fstat_counts.get(fd, 0)
                fstat_counts[fd] = count + 1
                if scenario == "child_fstat_before_mismatch" and count == 0:
                    return _InfoProxy(info, st_ino=info.st_ino + 1)
                if scenario == "child_fstat_after_mismatch" and count == 1:
                    return _InfoProxy(info, st_ino=info.st_ino + 1)
            return info

        monkeypatch.setattr(os, "open", open_spy)
        monkeypatch.setattr(os, "fstat", fstat_spy)
    else:

        def stat_spy(name: Any, *args: Any, **kwargs: Any) -> Any:
            if os.fsdecode(name) == "nested" and kwargs.get("dir_fd") is not None:
                nested_stat_calls["n"] += 1
                if nested_stat_calls["n"] == 2:
                    if scenario == "dir_after_stat_error":
                        raise OSError(errno.EACCES, "synthetic after-stat failure")
                    info = real_stat(name, *args, **kwargs)
                    return _InfoProxy(info, st_ino=info.st_ino + 1)
            return real_stat(name, *args, **kwargs)

        monkeypatch.setattr(os, "stat", stat_spy)
    with pytest.raises(maintenance.MaintenanceStateError, match="live state baseline is unprovable"):
        _capture(config)


@pytest.mark.unit
@pytest.mark.parametrize(
    "scenario",
    [
        "root_fstat_before_mismatch",
        "named_root_stat_error",
        "named_root_mismatch",
        "named_after_stat_error",
        "named_after_mismatch",
        "revalidate_chain_mismatch",
        "revalidate_root_meta_mismatch",
    ],
)
def test_should_refuse_managed_root_identity_drift(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scenario: str
) -> None:
    config = _config(tmp_path)
    _managed_root(config, "logos")
    real_stat = os.stat
    real_open = os.open
    real_fstat = os.fstat
    logos_stat_calls = {"n": 0}
    logos_fds: set[int] = set()
    fstat_counts: dict[int, int] = {}
    db_parent_opens = {"n": 0}
    armed = {"value": False}

    def is_logos_stat(name: Any, kwargs: dict[str, Any]) -> bool:
        return os.fsdecode(name) == "logos" and kwargs.get("dir_fd") is not None

    if scenario in {
        "root_fstat_before_mismatch",
        "named_root_stat_error",
        "named_root_mismatch",
        "named_after_stat_error",
        "named_after_mismatch",
    }:

        def open_spy(path: Any, flags: int, *args: Any, **kwargs: Any) -> int:
            fd = real_open(path, flags, *args, **kwargs)
            if is_logos_stat(path, kwargs):
                logos_fds.add(fd)
            return fd

        def stat_spy(name: Any, *args: Any, **kwargs: Any) -> Any:
            if is_logos_stat(name, kwargs):
                logos_stat_calls["n"] += 1
                call = logos_stat_calls["n"]
                if scenario == "named_root_stat_error" and call == 2:
                    raise OSError(errno.EACCES, "synthetic root stat failure")
                if scenario == "named_root_mismatch" and call == 2:
                    info = real_stat(name, *args, **kwargs)
                    return _InfoProxy(info, st_ino=info.st_ino + 1)
                if scenario == "named_after_stat_error" and call == 3:
                    raise OSError(errno.EACCES, "synthetic named-after stat failure")
                if scenario == "named_after_mismatch" and call == 3:
                    info = real_stat(name, *args, **kwargs)
                    return _InfoProxy(info, st_ino=info.st_ino + 1)
            return real_stat(name, *args, **kwargs)

        def fstat_spy(fd: int) -> Any:
            info = real_fstat(fd)
            if scenario == "root_fstat_before_mismatch" and fd in logos_fds:
                count = fstat_counts.get(fd, 0)
                fstat_counts[fd] = count + 1
                if count == 1:
                    return _InfoProxy(info, st_ino=info.st_ino + 1)
            return info

        monkeypatch.setattr(os, "open", open_spy)
        monkeypatch.setattr(os, "stat", stat_spy)
        monkeypatch.setattr(os, "fstat", fstat_spy)
    else:

        def open_spy(path: Any, flags: int, *args: Any, **kwargs: Any) -> int:
            if os.fsdecode(path) == "data" and kwargs.get("dir_fd") is not None:
                db_parent_opens["n"] += 1
                if db_parent_opens["n"] == 4:
                    armed["value"] = True
            fd = real_open(path, flags, *args, **kwargs)
            if armed["value"] and is_logos_stat(path, kwargs):
                logos_fds.add(fd)
            return fd

        def stat_spy(name: Any, *args: Any, **kwargs: Any) -> Any:
            info = real_stat(name, *args, **kwargs)
            if armed["value"] and is_logos_stat(name, kwargs):
                if scenario == "revalidate_chain_mismatch":
                    return _InfoProxy(info, st_ino=info.st_ino + 1)
                return _InfoProxy(info, st_mtime_ns=info.st_mtime_ns + 1_000_000)
            return info

        def fstat_spy(fd: int) -> Any:
            info = real_fstat(fd)
            if armed["value"] and fd in logos_fds:
                if scenario == "revalidate_chain_mismatch":
                    return _InfoProxy(info, st_ino=info.st_ino + 1)
                return _InfoProxy(info, st_mtime_ns=info.st_mtime_ns + 1_000_000)
            return info

        monkeypatch.setattr(os, "open", open_spy)
        monkeypatch.setattr(os, "stat", stat_spy)
        monkeypatch.setattr(os, "fstat", fstat_spy)
    with pytest.raises(maintenance.MaintenanceStateError, match="live state baseline is unprovable"):
        _capture(config)


@pytest.mark.unit
@pytest.mark.parametrize("scenario", ["missing_recheck_error", "missing_reappears"])
def test_should_refuse_missing_root_recheck_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scenario: str
) -> None:
    config = _config(tmp_path)
    prepare_private_dir(Path(config.upload_path))
    real_stat = os.stat
    calls = {"n": 0}

    def stat_spy(name: Any, *args: Any, **kwargs: Any) -> Any:
        if os.fsdecode(name) == "logos" and kwargs.get("dir_fd") is not None:
            calls["n"] += 1
            if calls["n"] == 1:
                raise FileNotFoundError(errno.ENOENT, "synthetic absent root")
            if scenario == "missing_recheck_error":
                raise OSError(errno.EACCES, "synthetic recheck failure")
            return real_stat(tmp_path)
        return real_stat(name, *args, **kwargs)

    monkeypatch.setattr(os, "stat", stat_spy)
    with pytest.raises(maintenance.MaintenanceStateError, match="live state baseline is unprovable"):
        _capture(config)


@pytest.mark.unit
@pytest.mark.parametrize(
    "scenario",
    [
        "sidecar_stat_error",
        "main_stat_error",
        "journal_stat_error",
        "hash_preflight_stat_error",
        "hash_preflight_mismatch",
        "hash_open_error",
        "hash_opened_fstat_mismatch",
        "hash_short_read",
        "hash_after_fstat_mismatch",
        "hash_named_after_stat_error",
        "hash_named_after_mismatch",
    ],
)
def test_should_refuse_database_family_and_hash_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scenario: str
) -> None:
    config = _config(tmp_path, content=b"0123456789")
    db_path = Path(config.db_path)
    main_name = db_path.name
    real_stat = os.stat
    real_open = os.open
    real_fstat = os.fstat
    real_read = os.read
    main_stat_calls = {"n": 0}
    main_fds: set[int] = set()
    main_fstat_calls: dict[int, int] = {}

    if scenario == "sidecar_stat_error":

        def stat_spy(name: Any, *args: Any, **kwargs: Any) -> Any:
            if os.fsdecode(name).endswith("-wal") and kwargs.get("dir_fd") is not None:
                raise OSError(errno.EACCES, "synthetic sidecar stat failure")
            return real_stat(name, *args, **kwargs)

        monkeypatch.setattr(os, "stat", stat_spy)
    elif scenario == "journal_stat_error":

        def stat_spy(name: Any, *args: Any, **kwargs: Any) -> Any:
            if os.fsdecode(name).endswith("-journal") and kwargs.get("dir_fd") is not None:
                raise OSError(errno.EACCES, "synthetic journal stat failure")
            return real_stat(name, *args, **kwargs)

        monkeypatch.setattr(os, "stat", stat_spy)
    elif scenario in {
        "main_stat_error",
        "hash_preflight_stat_error",
        "hash_preflight_mismatch",
        "hash_named_after_stat_error",
        "hash_named_after_mismatch",
    }:

        def stat_spy(name: Any, *args: Any, **kwargs: Any) -> Any:
            if os.fsdecode(name) == main_name and kwargs.get("dir_fd") is not None:
                main_stat_calls["n"] += 1
                call = main_stat_calls["n"]
                if scenario == "main_stat_error" and call == 1:
                    raise OSError(errno.EACCES, "synthetic main stat failure")
                if scenario == "hash_preflight_stat_error" and call == 2:
                    raise OSError(errno.EACCES, "synthetic preflight stat failure")
                if scenario == "hash_preflight_mismatch" and call == 2:
                    info = real_stat(name, *args, **kwargs)
                    return _InfoProxy(info, st_ino=info.st_ino + 1)
                if scenario == "hash_named_after_stat_error" and call == 3:
                    raise OSError(errno.EACCES, "synthetic named-after stat failure")
                if scenario == "hash_named_after_mismatch" and call == 3:
                    info = real_stat(name, *args, **kwargs)
                    return _InfoProxy(info, st_ino=info.st_ino + 1)
            return real_stat(name, *args, **kwargs)

        monkeypatch.setattr(os, "stat", stat_spy)
    elif scenario == "hash_open_error":

        def open_spy(path: Any, flags: int, *args: Any, **kwargs: Any) -> int:
            if os.fsdecode(path) == main_name and kwargs.get("dir_fd") is not None:
                raise OSError(errno.EACCES, "synthetic hash open failure")
            return real_open(path, flags, *args, **kwargs)

        monkeypatch.setattr(os, "open", open_spy)
    else:

        def open_spy(path: Any, flags: int, *args: Any, **kwargs: Any) -> int:
            fd = real_open(path, flags, *args, **kwargs)
            if os.fsdecode(path) == main_name and kwargs.get("dir_fd") is not None:
                main_fds.add(fd)
            return fd

        def fstat_spy(fd: int) -> Any:
            info = real_fstat(fd)
            if fd in main_fds:
                count = main_fstat_calls.get(fd, 0)
                main_fstat_calls[fd] = count + 1
                if scenario == "hash_opened_fstat_mismatch" and count == 0:
                    return _InfoProxy(info, st_ino=info.st_ino + 1)
                if scenario == "hash_short_read" and count == 0:
                    os.truncate(db_path, 1)
            return info

        def read_spy(fd: int, count: int) -> bytes:
            data = real_read(fd, count)
            if fd in main_fds and scenario == "hash_after_fstat_mismatch":
                info = real_stat(db_path)
                os.utime(db_path, ns=(info.st_atime_ns, info.st_mtime_ns + 1_000_000_000))
            return data

        monkeypatch.setattr(os, "open", open_spy)
        monkeypatch.setattr(os, "fstat", fstat_spy)
        if scenario == "hash_after_fstat_mismatch":
            monkeypatch.setattr(os, "read", read_spy)
    with pytest.raises(maintenance.MaintenanceStateError, match="live state baseline is unprovable"):
        _capture(config)


@pytest.mark.unit
@pytest.mark.parametrize(
    "scenario",
    [
        "paths_overlap",
        "db_parent_missing",
        "pass_digest_mismatch",
        "db_parent_meta_drift",
        "runtime_mismatch_after_sample",
        "recheck_target_mismatch",
        "recheck_meta_mismatch",
    ],
)
def test_should_refuse_overlap_and_sample_changes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scenario: str
) -> None:
    config = _config(tmp_path, content=b"0123456789")
    db_path = Path(config.db_path)
    db_parent = db_path.parent
    main_name = db_path.name
    real_stat = os.stat
    real_open = os.open
    real_close = os.close
    real_read = os.read
    main_fds: set[int] = set()
    db_parent_fds: list[int] = []
    main_stat_calls = {"n": 0}

    if scenario == "paths_overlap":
        config.database.path = str(Path(config.upload_path) / "logos" / "crf_editor.db")
    elif scenario == "db_parent_missing":
        db_path.unlink()
        db_parent.rmdir()
    else:

        def open_spy(path: Any, flags: int, *args: Any, **kwargs: Any) -> int:
            fd = real_open(path, flags, *args, **kwargs)
            if os.fsdecode(path) == main_name and kwargs.get("dir_fd") is not None:
                main_fds.add(fd)
            if os.fsdecode(path) == "data" and kwargs.get("dir_fd") is not None:
                db_parent_fds.append(fd)
            return fd

        if scenario == "pass_digest_mismatch":
            root = _managed_root(config, "logos")

            def read_spy(fd: int, count: int) -> bytes:
                data = real_read(fd, count)
                if fd in main_fds and not (root / "appeared.bin").exists():
                    _write_private(root / "appeared.bin")
                return data

            monkeypatch.setattr(os, "read", read_spy)
        elif scenario == "db_parent_meta_drift":

            def read_spy(fd: int, count: int) -> bytes:
                data = real_read(fd, count)
                if fd in main_fds:
                    info = real_stat(db_parent)
                    os.utime(db_parent, ns=(info.st_atime_ns, info.st_mtime_ns + 1_000_000_000))
                return data

            monkeypatch.setattr(os, "read", read_spy)
        elif scenario == "runtime_mismatch_after_sample":

            def stat_spy(name: Any, *args: Any, **kwargs: Any) -> Any:
                if os.fsdecode(name) == main_name and kwargs.get("dir_fd") is not None:
                    main_stat_calls["n"] += 1
                    if main_stat_calls["n"] == 4:
                        target = prepare_private_dir(tmp_path / "real-uploads")
                        upload = Path(config.upload_path)
                        if not upload.exists() and not upload.is_symlink():
                            upload.symlink_to(target, target_is_directory=True)
                return real_stat(name, *args, **kwargs)

            monkeypatch.setattr(os, "stat", stat_spy)
        else:
            closed_once = {"done": False}

            def close_spy(fd: int) -> None:
                real_close(fd)
                if not closed_once["done"] and db_parent_fds and fd == db_parent_fds[0]:
                    closed_once["done"] = True
                    if scenario == "recheck_target_mismatch":
                        moved = tmp_path / "data-moved"
                        os.rename(db_parent, moved)
                    else:
                        info = real_stat(db_parent)
                        os.utime(db_parent, ns=(info.st_atime_ns, info.st_mtime_ns + 1_000_000_000))

            monkeypatch.setattr(os, "close", close_spy)
        monkeypatch.setattr(os, "open", open_spy)
    with pytest.raises(maintenance.MaintenanceStateError, match="live state baseline is unprovable"):
        _capture(config)


@pytest.mark.unit
@pytest.mark.parametrize("alias", ["nested_history", "system_backup_parent"])
def test_should_refuse_double_slash_layout_aliases_before_traversal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, alias: str
) -> None:
    config = _config(tmp_path)
    upload = Path(config.upload_path)
    logos = prepare_private_dir(prepare_private_dir(upload) / "logos")
    prepare_private_dir(logos / "objects")
    if alias == "nested_history":
        config.storage.design_history_path = "/" + str(logos)
        assert config.design_history_path.startswith("//")
    else:
        config.storage.system_backup_path = "/" + str(upload)
        assert config.system_backup_root.startswith("//")
    traversals: list[str] = []
    original = maintenance._baseline_open_chain

    def chain_spy(path: Any, **kwargs: Any) -> Any:
        traversals.append(str(path))
        return original(path, **kwargs)

    with monkeypatch.context() as context:
        context.setattr(maintenance, "_baseline_open_chain", chain_spy)
        with pytest.raises(maintenance.MaintenanceStateError, match="live state baseline is unprovable"):
            _capture(config)
    assert traversals == []

    control = _config(tmp_path / "control")
    control_traversals: list[str] = []

    def control_spy(path: Any, **kwargs: Any) -> Any:
        control_traversals.append(str(path))
        return original(path, **kwargs)

    with monkeypatch.context() as context:
        context.setattr(maintenance, "_baseline_open_chain", control_spy)
        result = _capture(control)
    assert len(result.managed_stat_sha256) == 64
    assert control_traversals
    assert all(not value.startswith("//") for value in control_traversals)


@pytest.mark.unit
@pytest.mark.parametrize("field", ["db_path", "upload_path", "design_history_path", "system_backup_root"])
def test_should_refuse_every_double_slash_lexical_root_anchor_at_layout_validation(tmp_path: Path, field: str) -> None:
    class _Layout:
        pass

    base = {
        "db_path": str(tmp_path / "data" / "crf_editor.db"),
        "upload_path": str(tmp_path / "uploads"),
        "design_history_path": str(tmp_path / "design_history"),
        "system_backup_root": str(tmp_path / "system_backups"),
    }
    normal = _Layout()
    for key, value in base.items():
        setattr(normal, key, value)
    maintenance._baseline_validate_layout(normal, maintenance._baseline_managed_roots(normal))
    aliased = _Layout()
    for key, value in base.items():
        setattr(aliased, key, "/" + value if key == field else value)
    assert getattr(aliased, field).startswith("//")
    with pytest.raises(maintenance._baseline_Refusal):
        maintenance._baseline_validate_layout(aliased, maintenance._baseline_managed_roots(aliased))


@pytest.mark.unit
@pytest.mark.parametrize("length", [0, 16])
def test_should_bound_database_reads_to_initial_extent_and_refuse_growth_by_metadata(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, length: int
) -> None:
    real_read = os.read
    real_fstat = os.fstat
    real_open = os.open
    real_close = os.close

    def run_case(subdir: str, *, grow: bool) -> dict[str, Any]:
        config = _config(tmp_path / subdir, content=b"\0" * length)
        db_path = Path(config.db_path)
        info = db_path.stat()
        main_id = (info.st_dev, info.st_ino)
        remaining = {"left": length}
        requested: list[int] = []
        out_of_budget: list[int] = []
        growth = {"triggered": False, "observed_postcheck": False, "fstat_calls": 0}
        caught: list[BaseException] = []
        results: list[Any] = []

        def read_spy(fd: int, count: int) -> bytes:
            opened = real_fstat(fd)
            if (opened.st_dev, opened.st_ino) == main_id:
                requested.append(count)
                if count <= 0 or count > remaining["left"]:
                    out_of_budget.append(count)
                chunk = real_read(fd, count)
                if count <= remaining["left"]:
                    remaining["left"] -= len(chunk)
                return chunk
            return real_read(fd, count)

        def fstat_spy(fd: int) -> Any:
            opened = real_fstat(fd)
            if (opened.st_dev, opened.st_ino) == main_id:
                growth["fstat_calls"] += 1
                if growth["fstat_calls"] == 2 and not growth["triggered"]:
                    growth["triggered"] = True
                    append_fd = real_open(str(db_path), os.O_WRONLY | os.O_APPEND)
                    try:
                        os.write(append_fd, b"g")
                    finally:
                        real_close(append_fd)
                    opened = real_fstat(fd)
                    if opened.st_size == length + 1:
                        growth["observed_postcheck"] = True
            return opened

        snapshot: dict[str, Any] = {}
        try:
            with monkeypatch.context() as context:
                context.setattr(os, "read", read_spy)
                if grow:
                    context.setattr(os, "fstat", fstat_spy)
                try:
                    results.append(_capture(config))
                except BaseException as exc:  # recorded; asserted outside capture
                    caught.append(exc)
        finally:
            snapshot["remaining"] = remaining["left"]
            snapshot["requested"] = list(requested)
            snapshot["out_of_budget"] = list(out_of_budget)
            snapshot["growth"] = dict(growth)
            snapshot["caught"] = list(caught)
            snapshot["results"] = list(results)
        return snapshot

    static = run_case("static", grow=False)
    assert len(static["requested"]) == (1 if length else 0)
    assert static["remaining"] == 0
    assert sum(static["requested"]) == length
    assert static["out_of_budget"] == []
    assert static["caught"] == []
    assert len(static["results"]) == 1
    assert static["results"][0].db_sha256 == hashlib.sha256(b"\0" * length).hexdigest()
    assert static["growth"]["triggered"] is False

    grown = run_case("grown", grow=True)
    assert grown["growth"]["triggered"] is True
    assert grown["growth"]["observed_postcheck"] is True
    assert grown["out_of_budget"] == []
    assert sum(grown["requested"]) <= length
    assert grown["remaining"] == 0
    assert len(grown["caught"]) == 1
    assert isinstance(grown["caught"][0], maintenance.MaintenanceStateError)
    assert "live state baseline is unprovable" in str(grown["caught"][0])
    assert grown["results"] == []


@pytest.mark.unit
def test_should_enforce_combined_file_cap_across_two_roots_with_exact_directories(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config(tmp_path)
    first = _managed_root(config, "logos")
    second = _managed_root(config, "organization_logos")
    _write_private(first / "a.bin", b"x")
    _write_private(second / "c.bin", b"x")
    monkeypatch.setattr(maintenance, "_baseline_MAX_FILES", 2)
    assert len(_capture(config).managed_stat_sha256) == 64
    _write_private(first / "b.bin", b"x")
    with pytest.raises(maintenance.MaintenanceStateError, match="live state baseline is unprovable"):
        _capture(config)
    (first / "b.bin").unlink()
    assert len(_capture(config).managed_stat_sha256) == 64


@pytest.mark.unit
def test_should_expire_cooperative_deadline_during_real_managed_enumeration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config(tmp_path)
    root = _managed_root(config, "logos")
    _write_private(root / "asset.bin", b"x")
    real_scan = os.scandir
    real_monotonic = time.monotonic
    now = [real_monotonic()]
    visited: list[str] = []
    iterator_state = {"entered": 0, "closed": 0}
    exit_errors: list[Any] = []
    caught: list[BaseException] = []
    results: list[Any] = []

    class _ExpiringScandir:
        def __init__(self, inner: Any) -> None:
            self._inner = inner
            self._entered_inner: Any = None

        def __enter__(self) -> "_ExpiringScandir":
            self._entered_inner = self._inner.__enter__()
            iterator_state["entered"] += 1
            return self

        def __exit__(self, *exc: Any) -> Any:
            try:
                return self._inner.__exit__(*exc)
            finally:
                iterator_state["closed"] += 1
                exit_errors.append(exc[1] if exc[0] is not None else None)

        def __iter__(self) -> "_ExpiringScandir":
            return self

        def __next__(self) -> Any:
            item = next(self._entered_inner)
            visited.append(item.name)
            now[0] += 1000.0
            return item

    def scan_spy(path: Any = ".") -> Any:
        inner = real_scan(path)
        if isinstance(path, int):
            return _ExpiringScandir(inner)
        return inner

    try:
        with monkeypatch.context() as context:
            context.setattr(time, "monotonic", lambda: now[0])
            context.setattr(os, "scandir", scan_spy)
            try:
                results.append(_capture(config))
            except BaseException as exc:  # recorded; asserted outside capture
                caught.append(exc)
    finally:
        snapshot = {
            "visited": list(visited),
            "entered": iterator_state["entered"],
            "closed": iterator_state["closed"],
            "exit_errors": list(exit_errors),
            "caught": list(caught),
            "results": list(results),
        }
    assert snapshot["visited"] == ["asset.bin"]
    assert snapshot["entered"] == snapshot["closed"] == 1
    assert len(snapshot["exit_errors"]) == 1
    assert snapshot["exit_errors"][0] is not None
    assert snapshot["results"] == []
    assert len(snapshot["caught"]) == 1
    assert isinstance(snapshot["caught"][0], maintenance.MaintenanceStateError)
    assert "live state baseline is unprovable" in str(snapshot["caught"][0])
