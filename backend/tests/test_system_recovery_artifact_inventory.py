"""A2b-I1 additive bounded artifact inventory: synthetic directory observation tests."""

from __future__ import annotations

import contextlib
import errno
import hashlib
import json
import os
import stat
from collections.abc import Iterator
from dataclasses import asdict
from pathlib import Path

import pytest
from typing_extensions import Self

from src import config as runtime_config
from src.config import AppConfig, DatabaseConfig, StorageConfig
from src.services import system_backup_storage as storage
from src.services import system_recovery_artifact_inventory as inventory
from src.services import system_recovery_generation as generation
from src.services.system_recovery_artifact_inventory import inventory_recovery_artifacts
from src.services.system_recovery_types import (
    RecoveryArtifactEntry,
    RecoveryArtifactInventory,
    RecoveryArtifactScope,
    canonical_bytes,
)
from tests.recovery_control_helpers import make_config, prepare_private_dir, snapshot_tree


def _token(char: str) -> str:
    return char * 32


def _db_artifact(char: str, kind: str, companion: str = "") -> str:
    return f"crf_editor.db.crf-recovery-{kind}-{_token(char)}{companion}"


def _marker_temp(char: str) -> str:
    return f".crf-recovery-installation.json.tmp-{_token(char)}"


def _make_layout(tmp_path: Path) -> tuple[AppConfig, Path, Path, Path]:
    config = make_config(tmp_path)
    data = prepare_private_dir(Path(config.db_path).parent)
    uploads = prepare_private_dir(Path(config.upload_path))
    history = prepare_private_dir(Path(config.design_history_path))
    return config, data, uploads, history


def _write_file(directory: Path, name: str, payload: bytes = b"x") -> Path:
    path = directory / name
    path.write_bytes(payload)
    return path


def _names(result: RecoveryArtifactInventory) -> list[tuple[str, str | None, str, str | None, bool]]:
    return [(entry.role, entry.kind, entry.token, entry.companion, entry.newline_alias) for entry in result.entries]


def _scope_for(result: RecoveryArtifactInventory, *roles: str) -> RecoveryArtifactScope:
    matches = [scope for scope in result.scopes if scope.roles == roles]
    assert len(matches) == 1
    return matches[0]


def _entry_for(result: RecoveryArtifactInventory, role: str, token: str) -> RecoveryArtifactEntry:
    matches = [entry for entry in result.entries if entry.role == role and entry.token == token]
    assert len(matches) == 1
    return matches[0]


def _expected_digest(
    status: str,
    scopes: tuple[RecoveryArtifactScope, ...],
    entries: tuple[RecoveryArtifactEntry, ...],
    unknown: int,
) -> str:
    payload = {
        "version": 1,
        "status": status,
        "scopes": [
            {"roles": list(scope.roles), "status": scope.status, "device": scope.device, "inode": scope.inode}
            for scope in scopes
        ],
        "entries": [
            {
                "role": entry.role,
                "kind": entry.kind,
                "token": entry.token,
                "companion": entry.companion,
                "newline_alias": entry.newline_alias,
                "file_type": entry.file_type,
                "nlink": entry.nlink,
                "device": entry.device,
                "inode": entry.inode,
                "service_owned": entry.service_owned,
            }
            for entry in entries
        ],
        "unknown_reserved_count": unknown,
    }
    return hashlib.sha256(canonical_bytes(payload)).hexdigest()


def _with_field(info: os.stat_result, index: int, value: int) -> os.stat_result:
    values = list(info)
    values[index] = value
    return os.stat_result(values)


@pytest.mark.integration
def test_should_report_canonical_entries_for_all_roles_kinds_and_database_companions(tmp_path: Path) -> None:
    config, data, uploads, history = _make_layout(tmp_path)
    _write_file(data, "crf_editor.db")
    _write_file(data, "unrelated.txt")
    _write_file(data, _db_artifact("1", "stage"))
    _write_file(data, _db_artifact("1", "stage", "-wal"))
    _write_file(data, _db_artifact("1", "stage", "-shm"))
    _write_file(data, _db_artifact("1", "stage", "-journal"))
    (data / _db_artifact("2", "old")).mkdir()
    _write_file(data, _db_artifact("3", "protection"))
    _write_file(uploads, "logos.crf-recovery-stage-" + _token("4"))
    (uploads / ("organization-logos.crf-recovery-old-" + _token("5"))).mkdir()
    _write_file(history, "objects.crf-recovery-protection-" + _token("6"))

    result = inventory_recovery_artifacts(config)

    assert result.status == "complete"
    assert [scope.roles for scope in result.scopes] == [
        ("database", "marker_temp"),
        ("history_objects",),
        ("logos", "organization_logos"),
    ]
    assert all(scope.status == "complete" for scope in result.scopes)
    assert _names(result) == [
        ("database", "old", _token("2"), None, False),
        ("database", "protection", _token("3"), None, False),
        ("database", "stage", _token("1"), None, False),
        ("database", "stage", _token("1"), "-journal", False),
        ("database", "stage", _token("1"), "-shm", False),
        ("database", "stage", _token("1"), "-wal", False),
        ("history_objects", "protection", _token("6"), None, False),
        ("logos", "stage", _token("4"), None, False),
        ("organization_logos", "old", _token("5"), None, False),
    ]
    assert result.unknown_reserved_count == 0
    parents = {
        "database": (data, "crf_editor.db"),
        "logos": (uploads, "logos"),
        "organization_logos": (uploads, "organization-logos"),
        "history_objects": (history, "objects"),
    }
    for entry in result.entries:
        parent, base = parents[entry.role]
        name = f"{base}.crf-recovery-{entry.kind}-{entry.token}{entry.companion or ''}"
        info = os.lstat(parent / name)
        assert (entry.device, entry.inode) == (info.st_dev, info.st_ino)
        assert entry.nlink == info.st_nlink
        assert entry.service_owned is True
        assert entry.file_type == ("directory" if stat.S_ISDIR(info.st_mode) else "regular")
    old_directory = _entry_for(result, "database", _token("2"))
    assert old_directory.file_type == "directory" and old_directory.nlink > 1
    assert result.digest == _expected_digest(
        result.status, result.scopes, result.entries, result.unknown_reserved_count
    )


@pytest.mark.integration
def test_should_exclude_exact_marker_and_recognize_marker_temp_only_on_database_parent(tmp_path: Path) -> None:
    config, data, uploads, _history = _make_layout(tmp_path)
    _write_file(data, generation.MARKER_NAME, b"{}")
    _write_file(data, _marker_temp("a"))
    _write_file(uploads, generation.MARKER_NAME, b"{}")
    _write_file(uploads, _marker_temp("b"))

    result = inventory_recovery_artifacts(config)

    assert result.status == "complete"
    assert _names(result) == [("marker_temp", None, _token("a"), None, False)]
    assert result.unknown_reserved_count == 2
    marker_temp = _entry_for(result, "marker_temp", _token("a"))
    assert marker_temp.kind is None and marker_temp.companion is None and marker_temp.newline_alias is False
    assert marker_temp.file_type == "regular"


@pytest.mark.integration
def test_should_flag_single_final_newline_alias_without_collapsing_canonical_identity(tmp_path: Path) -> None:
    config, data, _uploads, _history = _make_layout(tmp_path)
    canonical = _db_artifact("c", "stage", "-wal")
    _write_file(data, canonical)
    _write_file(data, canonical + "\n")
    temp = _marker_temp("d")
    _write_file(data, temp)
    _write_file(data, temp + "\n")

    result = inventory_recovery_artifacts(config)

    assert result.status == "complete"
    assert _names(result) == [
        ("database", "stage", _token("c"), "-wal", False),
        ("database", "stage", _token("c"), "-wal", True),
        ("marker_temp", None, _token("d"), None, False),
        ("marker_temp", None, _token("d"), None, True),
    ]
    assert result.unknown_reserved_count == 0
    identities = {(e.role, e.kind, e.token, e.companion, e.newline_alias) for e in result.entries}
    assert len(identities) == 4
    assert [entry.newline_alias for entry in result.entries] == [False, True, False, True]
    canonical_entries = [entry for entry in result.entries if entry.role == "database"]
    assert [entry.newline_alias for entry in canonical_entries] == [False, True]
    assert all(entry.kind == "stage" and entry.companion == "-wal" for entry in canonical_entries)
    assert all(entry.token == _token("c") for entry in canonical_entries)


@pytest.mark.integration
def test_should_count_unknown_reserved_names_without_creating_entries(tmp_path: Path) -> None:
    config, data, uploads, history = _make_layout(tmp_path)
    _write_file(data, "crf_editor.db.crf-recovery-stage-" + "C" * 32)
    _write_file(data, "crf_editor.db.crf-recovery-stage-" + "1" * 31)
    _write_file(data, "crf_editor.db.crf-recovery-stage-" + _token("1") + "-wal-shm")
    _write_file(data, "crf_editor.db.crf-recovery-other-" + _token("2"))
    _write_file(data, "crf_editor.db.crf-recovery-stage-" + _token("3") + "\n\n")
    _write_file(data, "notes.crf-recovery-mention")
    _write_file(data, "plain.txt")
    _write_file(uploads, "logos.crf-recovery-stage-" + _token("4") + "-wal")
    _write_file(uploads, "objects.crf-recovery-stage-" + _token("5"))
    _write_file(history, generation.MARKER_NAME, b"{}")

    result = inventory_recovery_artifacts(config)

    assert result.status == "complete"
    assert result.entries == ()
    assert result.unknown_reserved_count == 9


@pytest.mark.integration
def test_should_scan_merged_database_upload_and_history_parent_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    merged = prepare_private_dir(tmp_path / "merged")
    config = make_config(tmp_path, db_dir="merged", upload_path=merged, design_history_path=merged)
    _write_file(merged, "crf_editor.db")
    _write_file(merged, _db_artifact("1", "old"))
    _write_file(merged, "logos.crf-recovery-stage-" + _token("2"))
    _write_file(merged, "organization-logos.crf-recovery-protection-" + _token("3"))
    _write_file(merged, "objects.crf-recovery-stage-" + _token("4"))
    _write_file(merged, generation.MARKER_NAME, b"{}")
    _write_file(merged, _marker_temp("5"))
    info = os.lstat(merged)
    real_scandir = os.scandir
    scans: list[int] = []

    def counting_scandir(path: object = ".") -> object:
        if isinstance(path, int):
            scans.append(path)
        return real_scandir(path)

    monkeypatch.setattr(os, "scandir", counting_scandir)

    result = inventory_recovery_artifacts(config)

    assert result.status == "complete"
    assert scans and len(scans) == 1
    assert len(result.scopes) == 1
    scope = result.scopes[0]
    assert scope.roles == ("database", "history_objects", "logos", "marker_temp", "organization_logos")
    assert scope.status == "complete"
    assert (scope.device, scope.inode) == (info.st_dev, info.st_ino)
    assert _names(result) == [
        ("database", "old", _token("1"), None, False),
        ("history_objects", "stage", _token("4"), None, False),
        ("logos", "stage", _token("2"), None, False),
        ("marker_temp", None, _token("5"), None, False),
        ("organization_logos", "protection", _token("3"), None, False),
    ]
    assert result.unknown_reserved_count == 0


@pytest.mark.integration
def test_should_observe_hardlink_symlink_and_fifo_without_filtering(tmp_path: Path) -> None:
    config, data, _uploads, _history = _make_layout(tmp_path)
    regular = _write_file(data, _db_artifact("1", "stage"))
    os.link(regular, data / _db_artifact("2", "stage"))
    target = _write_file(data, "target.bin")
    (data / _db_artifact("3", "old")).symlink_to(target)
    os.mkfifo(data / _db_artifact("4", "protection"))
    directory = data / _db_artifact("5", "stage")
    directory.mkdir()
    (directory / "nested").mkdir()

    result = inventory_recovery_artifacts(config)

    assert result.status == "complete"
    assert _names(result) == [
        ("database", "old", _token("3"), None, False),
        ("database", "protection", _token("4"), None, False),
        ("database", "stage", _token("1"), None, False),
        ("database", "stage", _token("2"), None, False),
        ("database", "stage", _token("5"), None, False),
    ]
    first = _entry_for(result, "database", _token("1"))
    second = _entry_for(result, "database", _token("2"))
    assert first.file_type == "regular" and first.nlink == 2
    assert second.file_type == "regular" and second.nlink == 2
    assert (first.device, first.inode) == (second.device, second.inode)
    assert _entry_for(result, "database", _token("3")).file_type == "symlink"
    assert _entry_for(result, "database", _token("4")).file_type == "other"
    folder = _entry_for(result, "database", _token("5"))
    assert folder.file_type == "directory" and folder.nlink >= 3
    assert result.unknown_reserved_count == 0


@pytest.mark.integration
def test_should_ignore_active_contents_descendants_and_backup_root_entries(tmp_path: Path) -> None:
    config, _data, uploads, history = _make_layout(tmp_path)
    backup_root = prepare_private_dir(Path(config.system_backup_root))
    _write_file(backup_root, _db_artifact("9", "stage"))
    _write_file(backup_root, "manifest.json")
    nested_logos = prepare_private_dir(uploads / "logos")
    _write_file(nested_logos, "logos.crf-recovery-stage-" + _token("8"))
    nested_history = prepare_private_dir(history / "objects")
    _write_file(nested_history, "objects.crf-recovery-stage-" + _token("7"))

    result = inventory_recovery_artifacts(config)

    assert result.status == "complete"
    assert result.entries == ()
    assert result.unknown_reserved_count == 0
    assert [scope.status for scope in result.scopes] == ["complete", "complete", "complete"]


@pytest.mark.integration
def test_should_report_absent_scopes_explicitly_for_missing_parents(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    data = prepare_private_dir(Path(config.db_path).parent)
    _write_file(data, _db_artifact("1", "old"))
    info = os.lstat(data)

    result = inventory_recovery_artifacts(config)

    assert result.status == "complete"
    assert [(scope.roles, scope.status, scope.device, scope.inode) for scope in result.scopes] == [
        (("database", "marker_temp"), "complete", info.st_dev, info.st_ino),
        (("history_objects",), "absent", None, None),
        (("logos", "organization_logos"), "absent", None, None),
    ]
    assert _names(result) == [("database", "old", _token("1"), None, False)]
    assert not Path(config.upload_path).exists()
    assert not Path(config.design_history_path).exists()
    assert result.digest == _expected_digest(
        result.status, result.scopes, result.entries, result.unknown_reserved_count
    )


@pytest.mark.integration
@pytest.mark.parametrize("shape", ["symlink", "file"])
def test_should_report_unsafe_for_symlinked_or_non_directory_parent(tmp_path: Path, shape: str) -> None:
    config = make_config(tmp_path)
    prepare_private_dir(Path(config.db_path).parent)
    upload = Path(config.upload_path)
    if shape == "symlink":
        real = prepare_private_dir(tmp_path / "real-upload")
        upload.symlink_to(real)
    else:
        upload.write_bytes(b"not a directory")

    result = inventory_recovery_artifacts(config)

    assert result.status == "incomplete"
    scope = _scope_for(result, "logos", "organization_logos")
    assert (scope.status, scope.device, scope.inode) == ("unsafe", None, None)
    assert result.entries == ()


@pytest.mark.integration
def test_should_refuse_symlinked_ancestor_without_following_it(tmp_path: Path) -> None:
    real = prepare_private_dir(tmp_path / "real")
    objects = prepare_private_dir(real / "objects")
    _write_file(objects, "objects.crf-recovery-stage-" + _token("1"))
    (tmp_path / "link").symlink_to(real)
    config = make_config(tmp_path, design_history_path=tmp_path / "link" / "objects")
    prepare_private_dir(Path(config.db_path).parent)

    result = inventory_recovery_artifacts(config)

    assert result.status == "incomplete"
    history = _scope_for(result, "history_objects")
    assert (history.status, history.device, history.inode) == ("unsafe", None, None)
    assert result.entries == ()


@pytest.mark.integration
def test_should_report_unsafe_for_writable_parent(tmp_path: Path) -> None:
    config, _data, uploads, _history = _make_layout(tmp_path)
    _write_file(uploads, "logos.crf-recovery-stage-" + _token("1"))
    os.chmod(uploads, 0o777)
    try:
        result = inventory_recovery_artifacts(config)
    finally:
        os.chmod(uploads, 0o700)

    scope = _scope_for(result, "logos", "organization_logos")
    assert (scope.status, scope.device, scope.inode) == ("unsafe", None, None)
    assert result.status == "incomplete"
    assert result.entries == ()


@pytest.mark.integration
def test_should_report_error_when_parent_cannot_be_observed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config, data, uploads, _history = _make_layout(tmp_path)
    _write_file(data, _db_artifact("1", "old"))
    _write_file(uploads, "logos.crf-recovery-stage-" + _token("2"))
    real_lstat = os.lstat
    target = str(uploads)

    def failing_lstat(path: object, *args: object, **kwargs: object) -> os.stat_result:
        if not isinstance(path, int) and os.fsdecode(path) == target:
            raise OSError(errno.EIO, "injected lstat failure")
        return real_lstat(path, *args, **kwargs)

    monkeypatch.setattr(os, "lstat", failing_lstat)

    result = inventory_recovery_artifacts(config)

    assert result.status == "incomplete"
    scope = _scope_for(result, "logos", "organization_logos")
    assert (scope.status, scope.device, scope.inode) == ("error", None, None)
    assert _names(result) == [("database", "old", _token("1"), None, False)]
    assert "injected" not in repr(result) and str(tmp_path) not in repr(result)


@pytest.mark.integration
def test_should_report_error_when_directory_iteration_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config, _data, _uploads, _history = _make_layout(tmp_path)
    real_scandir = os.scandir

    def failing_scandir(path: object = ".") -> object:
        if isinstance(path, int):
            raise OSError(errno.EIO, "injected scandir failure")
        return real_scandir(path)

    monkeypatch.setattr(os, "scandir", failing_scandir)

    result = inventory_recovery_artifacts(config)

    assert result.status == "incomplete"
    assert [scope.status for scope in result.scopes] == ["error", "error", "error"]
    assert all(scope.device is not None and scope.inode is not None for scope in result.scopes)
    assert result.entries == ()
    assert "injected" not in repr(result)


@pytest.mark.integration
def test_should_report_unsafe_when_parent_vanishes_before_trusted_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, _data, uploads, _history = _make_layout(tmp_path)
    _write_file(uploads, "logos.crf-recovery-stage-" + _token("1"))
    real_lstat = os.lstat
    target = str(uploads)
    moved = tmp_path / "uploads-moved"

    def vanishing_lstat(path: object, *args: object, **kwargs: object) -> os.stat_result:
        info = real_lstat(path, *args, **kwargs)
        if not isinstance(path, int) and os.fsdecode(path) == target:
            os.rename(uploads, moved)
        return info

    monkeypatch.setattr(os, "lstat", vanishing_lstat)

    result = inventory_recovery_artifacts(config)

    scope = _scope_for(result, "logos", "organization_logos")
    assert (scope.status, scope.device, scope.inode) == ("unsafe", None, None)
    assert result.status == "incomplete"
    assert result.entries == ()
    assert not uploads.exists()


@pytest.mark.integration
def test_should_report_unsafe_when_initial_lstat_identity_differs_from_opened_parent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, _data, uploads, _history = _make_layout(tmp_path)
    _write_file(uploads, "logos.crf-recovery-stage-" + _token("1"))
    real_info = os.lstat(uploads)
    real_lstat = os.lstat
    target = str(uploads)

    def shifted_lstat(path: object, *args: object, **kwargs: object) -> os.stat_result:
        info = real_lstat(path, *args, **kwargs)
        if not isinstance(path, int) and os.fsdecode(path) == target:
            return _with_field(info, 1, info.st_ino + 1)
        return info

    monkeypatch.setattr(os, "lstat", shifted_lstat)

    result = inventory_recovery_artifacts(config)

    scope = _scope_for(result, "logos", "organization_logos")
    assert scope.status == "unsafe"
    assert (scope.device, scope.inode) == (real_info.st_dev, real_info.st_ino)
    assert result.status == "incomplete"
    assert result.entries == ()


@pytest.mark.integration
def test_should_discard_scope_observations_when_recognized_entry_stat_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, data, uploads, _history = _make_layout(tmp_path)
    _write_file(data, _db_artifact("a", "stage"))
    failing_name = _db_artifact("b", "old")
    _write_file(data, failing_name)
    _write_file(data, "notes.crf-recovery-mention")
    _write_file(uploads, "logos.crf-recovery-stage-" + _token("c"))
    info = os.lstat(data)
    real_stat = os.stat

    def failing_stat(path: object, *args: object, **kwargs: object) -> os.stat_result:
        if path == failing_name and kwargs.get("dir_fd") is not None and kwargs.get("follow_symlinks") is False:
            raise OSError(errno.EIO, "injected entry stat failure")
        return real_stat(path, *args, **kwargs)

    monkeypatch.setattr(os, "stat", failing_stat)

    result = inventory_recovery_artifacts(config)

    assert result.status == "incomplete"
    database = _scope_for(result, "database", "marker_temp")
    assert database.status == "error"
    assert (database.device, database.inode) == (info.st_dev, info.st_ino)
    assert _names(result) == [("logos", "stage", _token("c"), None, False)]
    assert result.unknown_reserved_count == 0
    assert "injected" not in repr(result)


@pytest.mark.integration
def test_should_report_error_when_walk_identity_check_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config, _data, uploads, _history = _make_layout(tmp_path)
    _write_file(uploads, "logos.crf-recovery-stage-" + _token("1"))
    target_info = os.lstat(uploads)
    target_identity = (target_info.st_dev, target_info.st_ino)
    real_fstat = os.fstat
    hits = {"count": 0}

    def failing_fstat(fd: int) -> os.stat_result:
        info = real_fstat(fd)
        if (info.st_dev, info.st_ino) == target_identity:
            hits["count"] += 1
            if hits["count"] == 1:
                raise OSError(errno.EIO, "injected walk fstat failure")
        return info

    monkeypatch.setattr(os, "fstat", failing_fstat)

    result = inventory_recovery_artifacts(config)

    scope = _scope_for(result, "logos", "organization_logos")
    assert (scope.status, scope.device, scope.inode) == ("error", None, None)
    assert result.status == "incomplete"
    assert result.entries == ()


@pytest.mark.integration
@pytest.mark.parametrize(("fail_on", "identity_known"), [(2, False), (3, True)])
def test_should_report_error_when_parent_identity_fstat_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fail_on: int, identity_known: bool
) -> None:
    config, _data, uploads, _history = _make_layout(tmp_path)
    _write_file(uploads, "logos.crf-recovery-stage-" + _token("1"))
    _write_file(uploads, "mystery.crf-recovery-unknown")
    target_info = os.lstat(uploads)
    target_identity = (target_info.st_dev, target_info.st_ino)
    real_fstat = os.fstat
    hits = {"count": 0}

    def failing_fstat(fd: int) -> os.stat_result:
        info = real_fstat(fd)
        if (info.st_dev, info.st_ino) == target_identity:
            hits["count"] += 1
            if hits["count"] == fail_on:
                raise OSError(errno.EIO, "injected identity fstat failure")
        return info

    monkeypatch.setattr(os, "fstat", failing_fstat)

    result = inventory_recovery_artifacts(config)

    scope = _scope_for(result, "logos", "organization_logos")
    expected = target_identity if identity_known else (None, None)
    assert (scope.status, scope.device, scope.inode) == ("error", *expected)
    assert result.entries == ()
    assert result.unknown_reserved_count == 0
    assert "injected" not in repr(result)


@pytest.mark.integration
@pytest.mark.parametrize(("replace", "expected_status"), [(True, "unsafe"), (False, "error")])
def test_should_detect_parent_replacement_after_scan(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, replace: bool, expected_status: str
) -> None:
    config, _data, uploads, _history = _make_layout(tmp_path)
    _write_file(uploads, "logos.crf-recovery-stage-" + _token("1"))
    _write_file(uploads, "mystery.crf-recovery-unknown")
    target_info = os.lstat(uploads)
    target_identity = (target_info.st_dev, target_info.st_ino)
    real_scandir = os.scandir
    moved = tmp_path / "uploads-moved"
    swapped = {"done": False}
    real_target = os.path.realpath(uploads)

    def swapping_scandir(path: object = ".") -> object:
        iterator = real_scandir(path)
        if (
            isinstance(path, int)
            and not swapped["done"]
            and os.path.realpath(os.readlink(f"/proc/self/fd/{path}")) == real_target
        ):
            swapped["done"] = True
            os.rename(uploads, moved)
            if replace:
                uploads.mkdir(mode=0o700)
        return iterator

    monkeypatch.setattr(os, "scandir", swapping_scandir)

    result = inventory_recovery_artifacts(config)

    scope = _scope_for(result, "logos", "organization_logos")
    assert scope.status == expected_status
    assert (scope.device, scope.inode) == target_identity
    assert result.status == "incomplete"
    assert result.entries == ()
    assert result.unknown_reserved_count == 0


@pytest.mark.integration
def test_should_mark_both_scopes_aliased_when_distinct_lexical_parents_share_identity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, data, uploads, history = _make_layout(tmp_path)
    _write_file(data, _db_artifact("1", "stage"))
    _write_file(data, "mystery.crf-recovery-unknown")
    _write_file(uploads, "logos.crf-recovery-stage-" + _token("2"))
    _write_file(history, "objects.crf-recovery-stage-" + _token("3"))
    primary = uploads
    secondary = data
    primary_info = os.lstat(primary)
    secondary_identity = (os.lstat(secondary).st_dev, os.lstat(secondary).st_ino)
    real_lstat = os.lstat
    real_fstat = os.fstat

    def aliasing_lstat(path: object, *args: object, **kwargs: object) -> os.stat_result:
        if not isinstance(path, int) and os.fsdecode(path) == str(secondary):
            return real_lstat(primary, *args, **kwargs)
        return real_lstat(path, *args, **kwargs)

    def aliasing_fstat(fd: int) -> os.stat_result:
        info = real_fstat(fd)
        if (info.st_dev, info.st_ino) == secondary_identity:
            return primary_info
        return info

    monkeypatch.setattr(os, "lstat", aliasing_lstat)
    monkeypatch.setattr(os, "fstat", aliasing_fstat)

    result = inventory_recovery_artifacts(config)

    assert result.status == "incomplete"
    for roles in (("database", "marker_temp"), ("logos", "organization_logos")):
        scope = _scope_for(result, *roles)
        assert scope.status == "aliased"
        assert (scope.device, scope.inode) == (primary_info.st_dev, primary_info.st_ino)
    assert _scope_for(result, "history_objects").status == "complete"
    assert _names(result) == [("history_objects", "stage", _token("3"), None, False)]
    assert result.unknown_reserved_count == 0


@pytest.mark.integration
def test_should_accept_exactly_parent_scan_limit_names(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    merged = prepare_private_dir(tmp_path / "merged")
    config = make_config(tmp_path, db_dir="merged", upload_path=merged, design_history_path=merged)
    _write_file(merged, _db_artifact("1", "stage"))
    _write_file(merged, "irrelevant.txt")
    monkeypatch.setattr(inventory, "PARENT_SCAN_LIMIT", 2)

    result = inventory_recovery_artifacts(config)

    assert result.status == "complete"
    assert _names(result) == [("database", "stage", _token("1"), None, False)]
    assert result.unknown_reserved_count == 0


@pytest.mark.integration
def test_should_overflow_at_limit_plus_one_and_discard_recognized_prefix(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    merged = prepare_private_dir(tmp_path / "merged")
    config = make_config(tmp_path, db_dir="merged", upload_path=merged, design_history_path=merged)
    for char in "abc":
        _write_file(merged, _db_artifact(char, "stage"))
    _write_file(merged, "mystery-one.crf-recovery-unknown")
    _write_file(merged, "mystery-two.crf-recovery-unknown")
    info = os.lstat(merged)
    monkeypatch.setattr(inventory, "PARENT_SCAN_LIMIT", 3)
    real_scandir = os.scandir
    consumed: list[str] = []

    class CountingIterator:
        def __init__(self, inner: object) -> None:
            self._inner = inner

        def __iter__(self) -> CountingIterator:
            return self

        def __next__(self) -> object:
            item = next(self._inner)
            consumed.append(item.name)
            return item

        def __enter__(self) -> Self:
            self._inner.__enter__()
            return self

        def __exit__(self, *exc: object) -> object:
            return self._inner.__exit__(*exc)

        def close(self) -> None:
            self._inner.close()

    def counting_scandir(path: object = ".") -> object:
        iterator = real_scandir(path)
        if isinstance(path, int):
            return CountingIterator(iterator)
        return iterator

    monkeypatch.setattr(os, "scandir", counting_scandir)

    result = inventory_recovery_artifacts(config)

    assert len(consumed) == 4
    assert result.status == "incomplete"
    scope = result.scopes[0]
    assert scope.status == "overflow"
    assert (scope.device, scope.inode) == (info.st_dev, info.st_ino)
    assert result.entries == ()
    assert result.unknown_reserved_count == 0


def _track_walks(monkeypatch: pytest.MonkeyPatch) -> tuple[list[int], list[int]]:
    opened: list[int] = []
    closed: list[int] = []
    real_walk = storage._walk_trusted

    @contextlib.contextmanager
    def tracking_walk(path: Path, *, create: bool, final_mode: int | None = None) -> Iterator[int]:
        assert create is False
        assert final_mode is None
        with real_walk(path, create=create, final_mode=final_mode) as descriptor:
            opened.append(descriptor)
            try:
                yield descriptor
            finally:
                closed.append(descriptor)

    monkeypatch.setattr(storage, "_walk_trusted", tracking_walk)
    return opened, closed


def _assert_descriptors_closed(opened: list[int], closed: list[int]) -> None:
    assert opened and closed == opened
    for descriptor in set(opened):
        with pytest.raises(OSError):
            os.fstat(descriptor)


@pytest.mark.integration
def test_should_close_trusted_descriptor_after_complete_scan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config, data, _uploads, _history = _make_layout(tmp_path)
    _write_file(data, _db_artifact("1", "stage"))
    opened, closed = _track_walks(monkeypatch)

    result = inventory_recovery_artifacts(config)

    assert result.status == "complete"
    assert len(opened) == 3
    _assert_descriptors_closed(opened, closed)


@pytest.mark.integration
def test_should_close_trusted_descriptor_after_scope_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config, _data, uploads, _history = _make_layout(tmp_path)
    _write_file(uploads, "logos.crf-recovery-stage-" + _token("1"))
    opened, closed = _track_walks(monkeypatch)
    real_scandir = os.scandir

    def failing_scandir(path: object = ".") -> object:
        if isinstance(path, int):
            raise OSError(errno.EIO, "injected scandir failure")
        return real_scandir(path)

    monkeypatch.setattr(os, "scandir", failing_scandir)

    result = inventory_recovery_artifacts(config)

    assert [scope.status for scope in result.scopes] == ["error", "error", "error"]
    _assert_descriptors_closed(opened, closed)


@pytest.mark.integration
def test_should_close_trusted_descriptor_after_overflow(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    merged = prepare_private_dir(tmp_path / "merged")
    config = make_config(tmp_path, db_dir="merged", upload_path=merged, design_history_path=merged)
    for index in range(4):
        _write_file(merged, f"entry-{index}")
    opened, closed = _track_walks(monkeypatch)
    monkeypatch.setattr(inventory, "PARENT_SCAN_LIMIT", 2)

    result = inventory_recovery_artifacts(config)

    assert result.scopes[0].status == "overflow"
    assert result.entries == ()
    _assert_descriptors_closed(opened, closed)


@pytest.mark.unit
@pytest.mark.parametrize("capability", ["O_DIRECTORY", "O_NOFOLLOW", "scandir_fd", "stat_dir_fd", "stat_nofollow"])
def test_should_report_unsupported_without_observing_when_capability_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capability: str
) -> None:
    config, _data, _uploads, _history = _make_layout(tmp_path)
    monkeypatch.setitem(inventory._CAPABILITIES, capability, False)
    calls: list[str] = []
    real_lstat = os.lstat
    real_scandir = os.scandir

    def recording_lstat(path: object, *args: object, **kwargs: object) -> os.stat_result:
        calls.append("lstat")
        return real_lstat(path, *args, **kwargs)

    def recording_scandir(path: object = ".") -> object:
        calls.append("scandir")
        return real_scandir(path)

    monkeypatch.setattr(os, "lstat", recording_lstat)
    monkeypatch.setattr(os, "scandir", recording_scandir)

    result = inventory_recovery_artifacts(config)

    assert result.status == "unsupported"
    assert (result.scopes, result.entries, result.unknown_reserved_count) == ((), (), 0)
    assert calls == []
    assert result.digest == _expected_digest("unsupported", (), (), 0)


@pytest.mark.unit
def test_should_report_path_overlap_without_touching_filesystem(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = make_config(tmp_path, db_dir="uploads/logos/nested", upload_path=tmp_path / "uploads")
    calls: list[str] = []
    real_lstat = os.lstat
    real_scandir = os.scandir

    def recording_lstat(path: object, *args: object, **kwargs: object) -> os.stat_result:
        calls.append("lstat")
        return real_lstat(path, *args, **kwargs)

    def recording_scandir(path: object = ".") -> object:
        calls.append("scandir")
        return real_scandir(path)

    monkeypatch.setattr(os, "lstat", recording_lstat)
    monkeypatch.setattr(os, "scandir", recording_scandir)

    result = inventory_recovery_artifacts(config)

    assert result.status == "path_overlap"
    assert (result.scopes, result.entries, result.unknown_reserved_count) == ((), (), 0)
    assert calls == []
    assert snapshot_tree(tmp_path) == {}
    assert result.digest == _expected_digest("path_overlap", (), (), 0)
    assert result.digest != _expected_digest("unsupported", (), (), 0)


@pytest.mark.integration
def test_should_produce_stable_digest_over_observed_identity_only(tmp_path: Path) -> None:
    config, data, uploads, _history = _make_layout(tmp_path)
    artifact = _write_file(data, _db_artifact("1", "stage"))
    _write_file(uploads, "logos.crf-recovery-old-" + _token("2"))

    first = inventory_recovery_artifacts(config)
    second = inventory_recovery_artifacts(config)

    assert first == second
    assert len(first.entries) == 2
    assert first.digest == _expected_digest(first.status, first.scopes, first.entries, first.unknown_reserved_count)
    artifact.write_bytes(b"different content and larger size")
    rewritten = inventory_recovery_artifacts(config)
    assert rewritten.digest == first.digest


@pytest.mark.integration
def test_should_change_digest_when_entry_identity_type_coverage_or_parent_changes(tmp_path: Path) -> None:
    config, data, uploads, _history = _make_layout(tmp_path)
    artifact = _write_file(data, _db_artifact("1", "stage"))
    first = inventory_recovery_artifacts(config)

    artifact.unlink()
    artifact.symlink_to(data / "target")
    replaced = inventory_recovery_artifacts(config)
    assert _entry_for(replaced, "database", _token("1")).file_type == "symlink"
    assert replaced.digest != first.digest

    _write_file(uploads, "mystery.crf-recovery-unknown")
    uncovered = inventory_recovery_artifacts(config)
    assert uncovered.unknown_reserved_count == 1
    assert uncovered.digest != replaced.digest

    upload_info = os.lstat(uploads)
    moved = tmp_path / "uploads-old"
    uploads.rename(moved)
    prepare_private_dir(uploads)
    moved_info = os.lstat(uploads)
    assert (moved_info.st_dev, moved_info.st_ino) != (upload_info.st_dev, upload_info.st_ino)
    reinode = inventory_recovery_artifacts(config)
    assert _scope_for(reinode, "logos", "organization_logos").status == "complete"
    assert reinode.unknown_reserved_count == 0
    assert reinode.digest != uncovered.digest

    uploads.rmdir()
    absent = inventory_recovery_artifacts(config)
    assert _scope_for(absent, "logos", "organization_logos").status == "absent"
    assert absent.digest != reinode.digest
    assert absent.digest == _expected_digest(
        absent.status, absent.scopes, absent.entries, absent.unknown_reserved_count
    )


@pytest.mark.integration
def test_should_mark_entries_not_owned_when_effective_uid_differs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, data, _uploads, _history = _make_layout(tmp_path)
    _write_file(data, _db_artifact("1", "stage"))
    real_stat = os.stat
    foreign_uid = os.geteuid() + 1

    def foreign_stat(path: object, *args: object, **kwargs: object) -> os.stat_result:
        info = real_stat(path, *args, **kwargs)
        if kwargs.get("dir_fd") is not None and kwargs.get("follow_symlinks") is False:
            return _with_field(info, 4, foreign_uid)
        return info

    monkeypatch.setattr(os, "stat", foreign_stat)

    result = inventory_recovery_artifacts(config)

    assert result.status == "complete"
    assert _entry_for(result, "database", _token("1")).service_owned is False
    assert str(foreign_uid) not in repr(result)


@pytest.mark.integration
def test_should_parse_base_with_regex_metacharacters_using_fixed_prefix(tmp_path: Path) -> None:
    data = prepare_private_dir(tmp_path / "data")
    config = AppConfig(
        database=DatabaseConfig(path=str(data / "crf+v1.x(db).db")),
        storage=StorageConfig(upload_path=str(tmp_path / "uploads"), design_history_path=str(tmp_path / "history")),
    )
    _write_file(data, "crf+v1.x(db).db.crf-recovery-protection-" + _token("f") + "-journal")

    result = inventory_recovery_artifacts(config)

    assert result.status == "complete"
    assert _names(result) == [("database", "protection", _token("f"), "-journal", False)]


@pytest.mark.integration
def test_should_not_write_or_leak_paths_names_identities_or_exceptions(tmp_path: Path) -> None:
    private_root = prepare_private_dir(tmp_path / "private-root-XYZ")
    db_parent = prepare_private_dir(private_root / "database-parent-ABC")
    uploads = prepare_private_dir(private_root / "upload-parent-DEF")
    history = prepare_private_dir(private_root / "history-parent-GHI")
    config = AppConfig(
        database=DatabaseConfig(path=str(db_parent / "private-base-QRS.db")),
        storage=StorageConfig(upload_path=str(uploads), design_history_path=str(history)),
    )
    _write_file(db_parent, "private-base-QRS.db.crf-recovery-stage-" + _token("1"))
    _write_file(db_parent, "private-base-QRS.db.crf-recovery-stage-" + _token("1") + "\n")
    _write_file(db_parent, "unknown.crf-recovery-junk")
    _write_file(uploads, "logos.crf-recovery-old-" + _token("2"))
    _write_file(history, "objects.crf-recovery-protection-" + _token("3"))
    _write_file(history, "other-file.txt")
    guarded = (db_parent, uploads, history, private_root)
    before = {path: snapshot_tree(path) for path in guarded}
    listing_before = sorted(item.name for item in tmp_path.iterdir())

    result = inventory_recovery_artifacts(config)

    assert result.status == "complete"
    assert {path: snapshot_tree(path) for path in guarded} == before
    assert sorted(item.name for item in tmp_path.iterdir()) == listing_before
    assert not Path(config.system_backup_root).exists()
    payload = asdict(result)
    assert set(payload) == {"status", "scopes", "entries", "unknown_reserved_count", "digest"}
    assert all(set(scope) == {"roles", "status", "device", "inode"} for scope in payload["scopes"])
    entry_keys = {
        "role",
        "kind",
        "token",
        "companion",
        "newline_alias",
        "file_type",
        "nlink",
        "device",
        "inode",
        "service_owned",
    }
    assert all(set(entry) == entry_keys for entry in payload["entries"])
    rendered = repr(result) + json.dumps(payload, sort_keys=True, default=str)
    forbidden = [
        str(tmp_path),
        "private-root-XYZ",
        "database-parent-ABC",
        "upload-parent-DEF",
        "history-parent-GHI",
        "private-base",
        "organization-logos",
        "crf-recovery-",
        "injected",
        "Errno",
    ]
    for token in forbidden:
        assert token not in rendered


@pytest.mark.integration
def test_should_resolve_relative_config_paths_against_config_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = prepare_private_dir(tmp_path / "data")
    uploads = prepare_private_dir(tmp_path / "uploads")
    history = prepare_private_dir(tmp_path / "history")
    _write_file(data, _db_artifact("1", "stage"))
    _write_file(uploads, "logos.crf-recovery-old-" + _token("2"))
    _write_file(history, "objects.crf-recovery-protection-" + _token("3"))
    config = AppConfig(
        database=DatabaseConfig(path="data/crf_editor.db"),
        storage=StorageConfig(upload_path="uploads", design_history_path="history"),
    )
    monkeypatch.setattr(inventory, "_CONFIG_DIR", tmp_path)
    monkeypatch.setattr(runtime_config, "_CONFIG_DIR", tmp_path)

    result = inventory_recovery_artifacts(config)

    assert result.status == "complete"
    assert _names(result) == [
        ("database", "stage", _token("1"), None, False),
        ("history_objects", "protection", _token("3"), None, False),
        ("logos", "old", _token("2"), None, False),
    ]
    assert result.unknown_reserved_count == 0


@pytest.mark.integration
def test_should_report_unsafe_when_parent_becomes_symlink_after_scan(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, _data, uploads, _history = _make_layout(tmp_path)
    _write_file(uploads, "logos.crf-recovery-stage-" + _token("1"))
    info = os.lstat(uploads)
    identity = (info.st_dev, info.st_ino)
    real_scandir = os.scandir
    moved = tmp_path / "uploads-moved"
    swapped = {"done": False}
    real_target = os.path.realpath(uploads)

    def swapping_scandir(path: object = ".") -> object:
        iterator = real_scandir(path)
        if (
            isinstance(path, int)
            and not swapped["done"]
            and os.path.realpath(os.readlink(f"/proc/self/fd/{path}")) == real_target
        ):
            swapped["done"] = True
            os.rename(uploads, moved)
            uploads.symlink_to(moved)
        return iterator

    monkeypatch.setattr(os, "scandir", swapping_scandir)

    result = inventory_recovery_artifacts(config)

    scope = _scope_for(result, "logos", "organization_logos")
    assert (scope.status, scope.device, scope.inode) == ("unsafe", *identity)
    assert result.status == "incomplete"
    assert result.entries == ()
    assert result.unknown_reserved_count == 0


@pytest.mark.integration
def test_should_report_unsafe_when_opened_parent_identity_changes_after_scan(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, _data, uploads, _history = _make_layout(tmp_path)
    _write_file(uploads, "logos.crf-recovery-stage-" + _token("1"))
    info = os.lstat(uploads)
    identity = (info.st_dev, info.st_ino)
    real_fstat = os.fstat
    hits = {"count": 0}

    def shifted_fstat(fd: int) -> os.stat_result:
        result_info = real_fstat(fd)
        if (result_info.st_dev, result_info.st_ino) == identity:
            hits["count"] += 1
            if hits["count"] == 3:
                return _with_field(result_info, 1, result_info.st_ino + 1)
        return result_info

    monkeypatch.setattr(os, "fstat", shifted_fstat)

    result = inventory_recovery_artifacts(config)

    scope = _scope_for(result, "logos", "organization_logos")
    assert (scope.status, scope.device, scope.inode) == ("unsafe", *identity)
    assert result.status == "incomplete"
    assert result.entries == ()
    assert result.unknown_reserved_count == 0


def _assert_safe_incomplete(
    result: RecoveryArtifactInventory,
    *,
    reason: str,
    roles: tuple[tuple[str, ...], ...],
) -> None:
    assert result.status == "incomplete"
    assert tuple(scope.roles for scope in result.scopes) == roles
    assert all((scope.status, scope.device, scope.inode) == (reason, None, None) for scope in result.scopes)
    assert result.entries == ()
    assert result.unknown_reserved_count == 0
    assert result.digest == _expected_digest("incomplete", result.scopes, (), 0)


def _assert_no_path_leakage(result: RecoveryArtifactInventory, *forbidden: str) -> None:
    rendered = repr(result) + json.dumps(asdict(result), sort_keys=True, default=str)
    for value in forbidden:
        assert value not in rendered


@pytest.mark.integration
def test_should_not_report_complete_when_database_file_symlink_changes_runtime_namespace(tmp_path: Path) -> None:
    configured = prepare_private_dir(tmp_path / "configured")
    actual = prepare_private_dir(tmp_path / "actual")
    actual_db = _write_file(actual, "actual.sqlite3", b"synthetic database placeholder")
    raw_db = configured / "configured.sqlite3"
    raw_db.symlink_to(actual_db)
    _write_file(actual, "actual.sqlite3.crf-recovery-protection-" + _token("a"))
    _write_file(actual, _marker_temp("b"))
    config = AppConfig(
        database=DatabaseConfig(path=str(raw_db)),
        storage=StorageConfig(upload_path=str(tmp_path / "uploads"), design_history_path="", system_backup_path=""),
    )
    assert Path(config.db_path) == actual_db
    guarded = (configured, actual, tmp_path)
    before = {path: snapshot_tree(path) for path in guarded}

    result = inventory_recovery_artifacts(config)

    _assert_safe_incomplete(
        result,
        reason="unsafe",
        roles=(("database", "marker_temp"), ("history_objects",), ("logos", "organization_logos")),
    )
    assert {path: snapshot_tree(path) for path in guarded} == before
    assert not (configured / "design_history").exists()
    assert not (configured / "system_backups").exists()
    assert not (actual / "system_backups").exists()
    _assert_no_path_leakage(result, str(tmp_path), "configured.sqlite3", "actual.sqlite3")


@pytest.mark.integration
def test_should_not_report_complete_when_symlink_before_parent_traversal_changes_runtime_namespace(
    tmp_path: Path,
) -> None:
    actual = prepare_private_dir(tmp_path / "actual")
    nested = prepare_private_dir(actual / "nested")
    (tmp_path / "shortcut").symlink_to(nested, target_is_directory=True)
    raw_db = tmp_path / "shortcut" / ".." / "main.sqlite3"
    actual_db = _write_file(actual, "main.sqlite3", b"synthetic database placeholder")
    _write_file(actual, "main.sqlite3.crf-recovery-protection-" + _token("c"))
    config = AppConfig(
        database=DatabaseConfig(path=str(raw_db)),
        storage=StorageConfig(upload_path=str(tmp_path / "uploads"), design_history_path="", system_backup_path=""),
    )
    assert Path(config.db_path) == actual_db
    guarded = (actual, nested, tmp_path)
    before = {path: snapshot_tree(path) for path in guarded}

    result = inventory_recovery_artifacts(config)

    _assert_safe_incomplete(
        result,
        reason="unsafe",
        roles=(("database", "marker_temp"), ("history_objects",), ("logos", "organization_logos")),
    )
    assert {path: snapshot_tree(path) for path in guarded} == before
    assert not (tmp_path / "design_history").exists()
    assert not (tmp_path / "system_backups").exists()
    _assert_no_path_leakage(result, str(tmp_path), "shortcut", "main.sqlite3")


@pytest.mark.integration
def test_should_not_report_complete_when_upload_symlink_before_parent_traversal_changes_runtime_root(
    tmp_path: Path,
) -> None:
    data = prepare_private_dir(tmp_path / "data")
    lexical_uploads = prepare_private_dir(tmp_path / "uploads")
    actual = prepare_private_dir(tmp_path / "actual")
    nested = prepare_private_dir(actual / "nested")
    (tmp_path / "shortcut").symlink_to(nested, target_is_directory=True)
    raw_uploads = tmp_path / "shortcut" / ".." / "uploads"
    _write_file(data, _db_artifact("1", "stage"))
    _write_file(lexical_uploads, "logos.crf-recovery-old-" + _token("2"))
    config = AppConfig(
        database=DatabaseConfig(path=str(data / "crf_editor.db")),
        storage=StorageConfig(
            upload_path=str(raw_uploads),
            design_history_path=str(tmp_path / "history"),
            system_backup_path=str(tmp_path / "backups"),
        ),
    )
    assert Path(config.upload_path) == actual / "uploads"
    assert Path(config.upload_path) != lexical_uploads
    guarded = (data, lexical_uploads, actual, nested, tmp_path)
    before = {path: snapshot_tree(path) for path in guarded}

    result = inventory_recovery_artifacts(config)

    _assert_safe_incomplete(
        result,
        reason="unsafe",
        roles=(("database", "marker_temp"), ("history_objects",), ("logos", "organization_logos")),
    )
    assert {path: snapshot_tree(path) for path in guarded} == before
    assert not (actual / "uploads").exists()
    assert not (tmp_path / "history").exists()
    assert not (tmp_path / "backups").exists()
    _assert_no_path_leakage(result, str(tmp_path), "crf_editor.db", "logos.crf-recovery")


@pytest.mark.integration
def test_should_emit_safe_incomplete_inventory_without_writes_or_path_disclosure_on_runtime_mismatch(
    tmp_path: Path,
) -> None:
    private_root = prepare_private_dir(tmp_path / "private-root-XYZ")
    data = prepare_private_dir(private_root / "database-parent-ABC")
    history = prepare_private_dir(private_root / "history-parent-GHI")
    lexical_uploads = prepare_private_dir(tmp_path / "upload-parent-DEF")
    target = prepare_private_dir(tmp_path / "resolved-target-QRS")
    nested = prepare_private_dir(target / "nested")
    (tmp_path / "shortcut").symlink_to(nested, target_is_directory=True)
    raw_uploads = tmp_path / "shortcut" / ".." / "upload-parent-DEF"
    _write_file(data, "private-base-TUV.db.crf-recovery-stage-" + _token("1"))
    _write_file(data, "unknown.crf-recovery-junk")
    _write_file(lexical_uploads, "logos.crf-recovery-old-" + _token("2"))
    _write_file(history, "objects.crf-recovery-protection-" + _token("3"))
    config = AppConfig(
        database=DatabaseConfig(path=str(data / "private-base-TUV.db")),
        storage=StorageConfig(
            upload_path=str(raw_uploads),
            design_history_path=str(history),
            system_backup_path=str(tmp_path / "backups-WXY"),
        ),
    )
    assert Path(config.upload_path) == target / "upload-parent-DEF"
    guarded = (data, lexical_uploads, history, private_root, target, nested, tmp_path)
    before = {path: snapshot_tree(path) for path in guarded}
    listing_before = sorted(item.name for item in tmp_path.iterdir())

    result = inventory_recovery_artifacts(config)

    _assert_safe_incomplete(
        result,
        reason="unsafe",
        roles=(("database", "marker_temp"), ("history_objects",), ("logos", "organization_logos")),
    )
    assert {path: snapshot_tree(path) for path in guarded} == before
    assert sorted(item.name for item in tmp_path.iterdir()) == listing_before
    assert not Path(config.system_backup_root).exists()
    assert not (target / "upload-parent-DEF").exists()
    payload = asdict(result)
    assert set(payload) == {"status", "scopes", "entries", "unknown_reserved_count", "digest"}
    assert all(set(scope) == {"roles", "status", "device", "inode"} for scope in payload["scopes"])
    assert payload["entries"] == ()
    assert payload["unknown_reserved_count"] == 0
    _assert_no_path_leakage(
        result,
        str(tmp_path),
        "private-root-XYZ",
        "database-parent-ABC",
        "upload-parent-DEF",
        "history-parent-GHI",
        "resolved-target-QRS",
        "private-base-TUV.db",
        "logos.crf-recovery",
        "objects.crf-recovery",
        "unknown.crf-recovery",
    )


@pytest.mark.integration
def test_should_accept_ordinary_parent_traversal_when_runtime_and_lexical_roots_agree(tmp_path: Path) -> None:
    data = prepare_private_dir(tmp_path / "data")
    uploads = prepare_private_dir(tmp_path / "uploads")
    history = prepare_private_dir(tmp_path / "history")
    _write_file(data, _db_artifact("1", "stage"))
    _write_file(uploads, "logos.crf-recovery-old-" + _token("2"))
    _write_file(history, "objects.crf-recovery-protection-" + _token("3"))
    config = AppConfig(
        database=DatabaseConfig(path=str(tmp_path / "data" / ".." / "data" / "crf_editor.db")),
        storage=StorageConfig(
            upload_path=str(tmp_path / "uploads" / ".." / "uploads"),
            design_history_path=str(tmp_path / "history" / ".." / "history"),
            system_backup_path=str(tmp_path / "backups" / ".." / "backups"),
        ),
    )
    assert Path(config.db_path) == data / "crf_editor.db"
    assert Path(config.upload_path) == uploads

    result = inventory_recovery_artifacts(config)

    assert result.status == "complete"
    assert _names(result) == [
        ("database", "stage", _token("1"), None, False),
        ("history_objects", "protection", _token("3"), None, False),
        ("logos", "old", _token("2"), None, False),
    ]
    assert result.unknown_reserved_count == 0
    assert result.digest == _expected_digest(
        result.status, result.scopes, result.entries, result.unknown_reserved_count
    )
    assert not (tmp_path / "backups").exists()


@pytest.mark.integration
def test_should_accept_relative_config_paths_when_runtime_and_lexical_base_agree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = prepare_private_dir(tmp_path / "data")
    uploads = prepare_private_dir(tmp_path / "uploads")
    history = prepare_private_dir(tmp_path / "history")
    _write_file(data, _db_artifact("1", "stage"))
    _write_file(uploads, "logos.crf-recovery-old-" + _token("2"))
    _write_file(history, "objects.crf-recovery-protection-" + _token("3"))
    config = AppConfig(
        database=DatabaseConfig(path="data/crf_editor.db"),
        storage=StorageConfig(upload_path="uploads", design_history_path="history", system_backup_path="backups"),
    )
    monkeypatch.setattr(inventory, "_CONFIG_DIR", tmp_path)
    monkeypatch.setattr(runtime_config, "_CONFIG_DIR", tmp_path)

    result = inventory_recovery_artifacts(config)

    assert result.status == "complete"
    assert _names(result) == [
        ("database", "stage", _token("1"), None, False),
        ("history_objects", "protection", _token("3"), None, False),
        ("logos", "old", _token("2"), None, False),
    ]
    assert result.unknown_reserved_count == 0
    assert not (tmp_path / "backups").exists()


@pytest.mark.integration
def test_should_accept_empty_history_and_backup_defaults_beside_resolved_database(tmp_path: Path) -> None:
    data = prepare_private_dir(tmp_path / "data")
    uploads = prepare_private_dir(tmp_path / "uploads")
    history_default = prepare_private_dir(data / "design_history")
    _write_file(data, _db_artifact("1", "stage"))
    _write_file(uploads, "logos.crf-recovery-old-" + _token("2"))
    _write_file(history_default, "objects.crf-recovery-protection-" + _token("3"))
    config = AppConfig(
        database=DatabaseConfig(path=str(data / "crf_editor.db")),
        storage=StorageConfig(upload_path=str(uploads), design_history_path="", system_backup_path=""),
    )
    assert Path(config.design_history_path) == history_default
    assert Path(config.system_backup_root) == data / "system_backups"

    result = inventory_recovery_artifacts(config)

    assert result.status == "complete"
    assert _names(result) == [
        ("database", "stage", _token("1"), None, False),
        ("history_objects", "protection", _token("3"), None, False),
        ("logos", "old", _token("2"), None, False),
    ]
    assert result.unknown_reserved_count == 0
    assert not (data / "system_backups").exists()


@pytest.mark.integration
@pytest.mark.parametrize(
    ("property_name", "error_type"),
    [
        (property_name, error_type)
        for property_name in ("db_path", "upload_path", "design_history_path", "system_backup_root")
        for error_type in (OSError, RuntimeError, ValueError)
    ],
)
def test_should_report_safe_error_when_runtime_root_derivation_raises(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, property_name: str, error_type: type[Exception]
) -> None:
    config, data, uploads, history = _make_layout(tmp_path)
    _write_file(data, _db_artifact("1", "stage"))
    _write_file(uploads, "logos.crf-recovery-old-" + _token("2"))
    _write_file(history, "objects.crf-recovery-protection-" + _token("3"))
    guarded = (data, uploads, history, tmp_path)
    before = {path: snapshot_tree(path) for path in guarded}

    def raising_property(_self: AppConfig) -> str:
        raise error_type("synthetic runtime root failure")

    monkeypatch.setattr(AppConfig, property_name, property(raising_property))

    result = inventory_recovery_artifacts(config)

    _assert_safe_incomplete(
        result,
        reason="error",
        roles=(("database", "marker_temp"), ("history_objects",), ("logos", "organization_logos")),
    )
    assert {path: snapshot_tree(path) for path in guarded} == before
    _assert_no_path_leakage(result, str(tmp_path), "synthetic runtime root failure")


@pytest.mark.integration
def test_should_propagate_unexpected_runtime_root_derivation_exception(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, _data, uploads, _history = _make_layout(tmp_path)
    _write_file(uploads, "logos.crf-recovery-old-" + _token("2"))

    def unexpected_property(_self: AppConfig) -> str:
        raise TypeError("unexpected runtime root failure")

    monkeypatch.setattr(AppConfig, "system_backup_root", property(unexpected_property))

    with pytest.raises(TypeError, match="unexpected runtime root failure"):
        inventory_recovery_artifacts(config)


@pytest.mark.integration
@pytest.mark.parametrize(
    ("scenario", "expected_status"),
    [
        ("unsafe", "incomplete"),
        ("error", "incomplete"),
        ("overflow", "incomplete"),
        ("path_overlap", "path_overlap"),
        ("unsupported", "unsupported"),
    ],
)
def test_should_skip_runtime_root_comparison_when_inventory_is_not_complete(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scenario: str, expected_status: str
) -> None:
    config, data, uploads, history = _make_layout(tmp_path)
    _write_file(data, _db_artifact("1", "stage"))
    _write_file(uploads, "logos.crf-recovery-old-" + _token("2"))
    if scenario == "unsafe":
        history.rmdir()
        target = prepare_private_dir(tmp_path / "moved-history")
        history.symlink_to(target, target_is_directory=True)
    else:
        _write_file(history, "objects.crf-recovery-protection-" + _token("3"))
    if scenario == "error":
        real_scandir = os.scandir

        def failing_scandir(path: object = ".") -> object:
            if isinstance(path, int):
                raise OSError(errno.EIO, "synthetic scan failure")
            return real_scandir(path)

        monkeypatch.setattr(os, "scandir", failing_scandir)
    elif scenario == "overflow":
        _write_file(uploads, "extra.txt")
        _write_file(uploads, "extra2.txt")
        monkeypatch.setattr(inventory, "PARENT_SCAN_LIMIT", 2)
    elif scenario == "path_overlap":
        config = make_config(tmp_path, db_dir="uploads/logos/nested", upload_path=tmp_path / "uploads")
    elif scenario == "unsupported":
        monkeypatch.setattr(inventory, "_CAPABILITIES", {key: False for key in inventory._CAPABILITIES})
    accessed: list[str] = []

    def record_access(name: str) -> property:
        def getter(_self: AppConfig) -> str:
            accessed.append(name)
            raise AssertionError(f"runtime property {name} accessed for incomplete inventory")

        return property(getter)

    for name in ("db_path", "upload_path", "design_history_path", "system_backup_root"):
        monkeypatch.setattr(AppConfig, name, record_access(name))

    result = inventory_recovery_artifacts(config)

    assert accessed == []
    assert result.status == expected_status
    if scenario == "unsafe":
        scope = _scope_for(result, "history_objects")
        assert (scope.status, scope.device, scope.inode) == ("unsafe", None, None)
        assert _names(result) == [
            ("database", "stage", _token("1"), None, False),
            ("logos", "old", _token("2"), None, False),
        ]
    elif scenario == "error":
        assert result.scopes
        for scope in result.scopes:
            assert scope.status == "error"
            assert scope.device is not None and scope.inode is not None
        assert result.entries == ()
    elif scenario == "overflow":
        scope = _scope_for(result, "logos", "organization_logos")
        assert scope.status == "overflow"
        assert _names(result) == [
            ("database", "stage", _token("1"), None, False),
            ("history_objects", "protection", _token("3"), None, False),
        ]
