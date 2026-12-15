"""C7A storage primitives: validated root, safe copy/read, exact unlink, leases, exact bounds."""

from __future__ import annotations

import hashlib
import os
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from src.config import AppConfig, DatabaseConfig, StorageConfig
from src.services import system_backup_storage as storage
from src.services.system_backup_errors import SystemBackupError
from src.services.system_backup_types import BackupLimits


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _config(
    tmp_path: Path, *, backup: str | None = None, upload: str | None = None, db: str | None = None
) -> AppConfig:
    return AppConfig(
        database=DatabaseConfig(path=db or str(tmp_path / "data" / "crf_editor.db")),
        storage=StorageConfig(
            upload_path=upload or str(tmp_path / "uploads"),
            system_backup_path=backup or "",
        ),
    )


# --- root validation -------------------------------------------------------


def test_should_create_private_root_with_layout(tmp_path: Path) -> None:
    root = storage.backup_root(_config(tmp_path))
    assert root == (tmp_path / "data" / "system_backups").resolve()
    assert stat.S_IMODE(root.stat().st_mode) == 0o700
    for name in ("staging", "sets", "downloads"):
        assert (root / name).is_dir()


def test_should_reject_root_overlapping_upload(tmp_path: Path) -> None:
    upload = tmp_path / "uploads"
    cfg = _config(tmp_path, upload=str(upload), backup=str(upload / "backups"))
    with pytest.raises(SystemBackupError) as exc:
        storage.backup_root(cfg)
    assert exc.value.status_code >= 500


def test_should_reject_root_containing_database(tmp_path: Path) -> None:
    db = tmp_path / "data" / "crf_editor.db"
    cfg = _config(tmp_path, db=str(db), backup=str(db.parent))
    with pytest.raises(SystemBackupError):
        storage.backup_root(cfg)


def test_should_reject_symlinked_root_component(tmp_path: Path) -> None:
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    link.symlink_to(real, target_is_directory=True)
    cfg = _config(tmp_path, backup=str(link / "backups"))
    with pytest.raises(SystemBackupError):
        storage.backup_root(cfg)


# --- declared program-source roots (synthetic repository only) ---------------


def _synthetic_program(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point the module location at a wholly synthetic repository; never the real tree."""
    repo = tmp_path / "synthetic-program"
    monkeypatch.setattr(storage, "__file__", str(repo / "backend" / "src" / "services" / "system_backup_storage.py"))
    return repo


@pytest.mark.parametrize(
    "relative",
    [
        ("backend", "src"),
        ("backend", "src", "private-backups"),
        ("backend", "src", "services", "nested", "backups"),
        ("agent_bridge",),
        ("agent_bridge", "private-backups"),
    ],
    ids=["src-equal", "src-descendant", "src-deep-descendant", "bridge-equal", "bridge-descendant"],
)
def test_should_refuse_root_equal_to_or_inside_declared_program_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, relative: tuple[str, ...]
) -> None:
    repo = _synthetic_program(tmp_path, monkeypatch)
    target = repo.joinpath(*relative)
    with pytest.raises(SystemBackupError) as exc:
        storage.backup_root(_config(tmp_path, backup=str(target)))
    assert exc.value.code == "SYSTEM_BACKUP_STORAGE_INVALID" and exc.value.status_code == 500
    # Refused before any layout/control side effect: nothing is created under the repository.
    assert not repo.exists()


@pytest.mark.parametrize("relative", [("backend",), ()], ids=["backend-ancestor", "repo-ancestor"])
def test_should_refuse_root_that_contains_declared_program_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, relative: tuple[str, ...]
) -> None:
    repo = _synthetic_program(tmp_path, monkeypatch)
    with pytest.raises(SystemBackupError) as exc:
        storage.backup_root(_config(tmp_path, backup=str(repo.joinpath(*relative))))
    assert exc.value.code == "SYSTEM_BACKUP_STORAGE_INVALID"
    assert not repo.exists()


@pytest.mark.parametrize(
    "relative",
    [("backend", "src-backups"), ("agent_bridge_data",), ("backend", "data", "system_backups")],
    ids=["src-name-prefix-sibling", "bridge-name-prefix-sibling", "repo-data-directory"],
)
def test_should_keep_accepting_private_roots_outside_program_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, relative: tuple[str, ...]
) -> None:
    # Path containment, not string prefixes; this is not a global repository/tmp ban.
    repo = _synthetic_program(tmp_path, monkeypatch)
    target = repo.joinpath(*relative)
    root = storage.backup_root(_config(tmp_path, backup=str(target)))
    assert root == target
    assert stat.S_IMODE(root.stat().st_mode) == 0o700
    assert {path.name for path in root.iterdir()} == {"staging", "sets", "downloads"}
    assert not (repo / "backend" / "src").exists() and not (repo / "agent_bridge").exists()


def test_should_still_refuse_symlink_into_accepted_location_under_synthetic_program(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Overlap comparison never replaces static validation: a link component still refuses.
    repo = _synthetic_program(tmp_path, monkeypatch)
    real = tmp_path / "real-data"
    real.mkdir()
    repo.mkdir()
    (repo / "linked").symlink_to(real, target_is_directory=True)
    with pytest.raises(SystemBackupError):
        storage.backup_root(_config(tmp_path, backup=str(repo / "linked" / "backups")))
    assert list(real.iterdir()) == []


# --- verified copy ---------------------------------------------------------


def test_copy_verified_round_trips_exact_bytes(tmp_path: Path) -> None:
    source = tmp_path / "src.bin"
    data = b"payload" * 100
    source.write_bytes(data)
    dest = tmp_path / "est" / "out.bin"
    dest.parent.mkdir()
    digest = storage.copy_file_verified(source, dest, expected_sha256=_sha(data), expected_bytes=len(data))
    assert digest == _sha(data)
    assert dest.read_bytes() == data


def test_copy_rejects_size_mismatch(tmp_path: Path) -> None:
    source = tmp_path / "src.bin"
    source.write_bytes(b"abc")
    dest = tmp_path / "out.bin"
    with pytest.raises(SystemBackupError):
        storage.copy_file_verified(source, dest, expected_sha256=_sha(b"abc"), expected_bytes=4)
    assert not dest.exists()


def test_copy_rejects_hash_mismatch(tmp_path: Path) -> None:
    source = tmp_path / "src.bin"
    source.write_bytes(b"abc")
    dest = tmp_path / "out.bin"
    with pytest.raises(SystemBackupError):
        storage.copy_file_verified(source, dest, expected_sha256="0" * 64, expected_bytes=3)
    assert not dest.exists()


def test_copy_never_overwrites_existing(tmp_path: Path) -> None:
    source = tmp_path / "src.bin"
    source.write_bytes(b"new")
    dest = tmp_path / "out.bin"
    dest.write_bytes(b"keep")
    with pytest.raises(SystemBackupError):
        storage.copy_file_verified(source, dest, expected_sha256=_sha(b"new"), expected_bytes=3)
    assert dest.read_bytes() == b"keep"


def test_copy_rejects_symlink_source(tmp_path: Path) -> None:
    target = tmp_path / "target.bin"
    target.write_bytes(b"data")
    link = tmp_path / "link.bin"
    link.symlink_to(target)
    dest = tmp_path / "out.bin"
    with pytest.raises(SystemBackupError):
        storage.copy_file_verified(link, dest, expected_sha256=_sha(b"data"), expected_bytes=4)


def test_copy_exact_byte_bound_passes_and_plus_one_fails(tmp_path: Path) -> None:
    data = b"1234567890"
    source = tmp_path / "src.bin"
    source.write_bytes(data)
    ok = tmp_path / "ok.bin"
    storage.copy_file_verified(source, ok, expected_sha256=_sha(data), expected_bytes=len(data), max_bytes=10)
    assert ok.read_bytes() == data
    too_big = tmp_path / "big.bin"
    with pytest.raises(SystemBackupError):
        storage.copy_file_verified(source, too_big, expected_sha256=_sha(data), expected_bytes=len(data), max_bytes=9)


def test_copy_respects_deadline(tmp_path: Path) -> None:
    source = tmp_path / "src.bin"
    source.write_bytes(b"x" * 10)
    dest = tmp_path / "out.bin"
    with pytest.raises(SystemBackupError):
        storage.copy_file_verified(
            source,
            dest,
            expected_sha256=_sha(b"x" * 10),
            expected_bytes=10,
            deadline=time.monotonic() - 1,
            clock=time.monotonic,
        )
    assert not dest.exists()


# --- verified read ---------------------------------------------------------


def test_read_verified_returns_bytes(tmp_path: Path) -> None:
    path = tmp_path / "obj.bin"
    data = b"object"
    path.write_bytes(data)
    assert storage.read_file_verified(path, expected_sha256=_sha(data), expected_bytes=len(data)) == data


def test_read_verified_missing_or_mismatch_fails(tmp_path: Path) -> None:
    with pytest.raises(SystemBackupError):
        storage.read_file_verified(tmp_path / "missing", expected_sha256=_sha(b""), expected_bytes=0)
    path = tmp_path / "obj.bin"
    path.write_bytes(b"object")
    with pytest.raises(SystemBackupError):
        storage.read_file_verified(path, expected_sha256="0" * 64, expected_bytes=6)


# --- exact known tree removal ---------------------------------------------


def test_remove_known_tree_removes_known_preserves_unknown(tmp_path: Path) -> None:
    parent = tmp_path / "sets"
    key = "0" * 32
    directory = parent / key
    directory.mkdir(parents=True)
    (directory / "ecrf.docx").write_bytes(b"a")
    (directory / "acrf.docx").write_bytes(b"b")
    storage.remove_known_tree(parent, key, known={"ecrf.docx", "acrf.docx"})
    assert not directory.exists()


def test_remove_known_tree_preserves_unknown_file(tmp_path: Path) -> None:
    parent = tmp_path / "sets"
    key = "1" * 32
    directory = parent / key
    directory.mkdir(parents=True)
    (directory / "ecrf.docx").write_bytes(b"a")
    (directory / "surprise.bin").write_bytes(b"unknown")
    with pytest.raises(SystemBackupError):
        storage.remove_known_tree(parent, key, known={"ecrf.docx"})
    assert (directory / "surprise.bin").exists()
    assert (directory / "ecrf.docx").exists()


def test_remove_known_tree_rejects_shared_hardlink(tmp_path: Path) -> None:
    parent = tmp_path / "sets"
    key = "2" * 32
    directory = parent / key
    directory.mkdir(parents=True)
    outside = tmp_path / "shared.bin"
    outside.write_bytes(b"shared")
    os.link(outside, directory / "ecrf.docx")
    with pytest.raises(SystemBackupError):
        storage.remove_known_tree(parent, key, known={"ecrf.docx"})
    assert outside.exists()


# --- leases ---------------------------------------------------------------


def test_read_lease_blocks_removal_until_released(tmp_path: Path) -> None:
    root = storage.backup_root(_config(tmp_path))
    key = "3" * 32
    held = threading.Event()

    def hold() -> None:
        with storage.set_read_lease(root, key):
            held.set()
            time.sleep(0.4)

    thread = threading.Thread(target=hold)
    thread.start()
    held.wait(2)
    with pytest.raises(SystemBackupError):
        with storage.set_removal_lease(root, key, timeout=0.05):
            pass
    thread.join()


def test_removal_lease_is_bounded_and_exclusive(tmp_path: Path) -> None:
    root = storage.backup_root(_config(tmp_path))
    key = "4" * 32
    with storage.set_removal_lease(root, key, timeout=0.05):
        with pytest.raises(SystemBackupError):
            with storage.set_removal_lease(root, key, timeout=0.05):
                pass


def test_limits_defaults_match_approved_envelope() -> None:
    limits = BackupLimits()
    assert limits.max_db_bytes == 8 * 1024**3
    assert limits.max_set_bytes == 16 * 1024**3
    assert limits.capture_deadline_seconds == 600.0
    assert limits.run_deadline_seconds == 21600.0
    assert limits.removal_wait_seconds == 2.0
    assert limits.max_files == 100000
    assert limits.max_active_projects == 10000
    assert limits.max_manifest_bytes == 16 * 1024**2


# --- trusted directory: owner/mode/ancestor/sticky bootstrap --------------
# Threat boundary: the owning service UID and root are trusted against concurrent
# namespace/content tampering; static misconfiguration is refused. These tests use
# synthetic temp trees and mocked UID boundaries only, never real chown.


def test_should_create_missing_root_bootstrap_private(tmp_path: Path) -> None:
    """A missing intermediate chain is created 0700 under a verified parent."""
    cfg = _config(tmp_path, backup=str(tmp_path / "a" / "b" / "backups"))
    root = storage.backup_root(cfg)
    assert stat.S_IMODE(root.stat().st_mode) == 0o700
    assert stat.S_IMODE((tmp_path / "a").stat().st_mode) == 0o700


def test_should_refuse_existing_root_not_private_mode(tmp_path: Path) -> None:
    root = tmp_path / "data" / "system_backups"
    root.mkdir(parents=True)
    os.chmod(root, 0o755)
    with pytest.raises(SystemBackupError):
        storage.backup_root(_config(tmp_path))
    assert not (root / "control.sqlite3").exists()
    assert stat.S_IMODE(root.stat().st_mode) == 0o755  # not silently fixed


def test_should_accept_sticky_shared_ancestor_with_trusted_child(tmp_path: Path) -> None:
    shared = tmp_path / "shared"
    shared.mkdir()
    os.chmod(shared, 0o1777)
    root = shared / "private"
    root.mkdir(mode=0o700)
    cfg = _config(tmp_path, backup=str(root))
    assert storage.backup_root(cfg) == root.resolve()


def test_should_refuse_nonsticky_group_writable_ancestor(tmp_path: Path) -> None:
    shared = tmp_path / "shared"
    shared.mkdir()
    os.chmod(shared, 0o777)
    (shared / "private").mkdir(mode=0o700)
    cfg = _config(tmp_path, backup=str(shared / "private"))
    with pytest.raises(SystemBackupError):
        storage.backup_root(cfg)


def test_should_refuse_sticky_ancestor_untrusted_immediate_child(tmp_path: Path) -> None:
    shared = tmp_path / "shared"
    shared.mkdir()
    os.chmod(shared, 0o1777)
    child = shared / "private"
    child.mkdir()
    os.chmod(child, 0o777)  # untrusted, group/world writable child of a sticky parent
    cfg = _config(tmp_path, backup=str(child))
    with pytest.raises(SystemBackupError):
        storage.backup_root(cfg)


def test_should_refuse_symlinked_ancestor(tmp_path: Path) -> None:
    real = tmp_path / "real"
    real.mkdir()
    (real / "backups").mkdir(mode=0o700)
    link = tmp_path / "link"
    link.symlink_to(real, target_is_directory=True)
    cfg = _config(tmp_path, backup=str(link / "backups"))
    with pytest.raises(SystemBackupError):
        storage.backup_root(cfg)


def test_should_refuse_mocked_foreign_owner_for_root(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Synthetic UID boundary: a root appears owned by another user, no real chown."""
    real_euid = os.geteuid()
    monkeypatch.setattr(storage.os, "geteuid", lambda: real_euid + 424242)
    with pytest.raises(SystemBackupError):
        storage.backup_root(_config(tmp_path))
    assert not (tmp_path / "data" / "system_backups").exists()


@pytest.mark.unit
def test_should_refuse_writable_sticky_immediate_child(tmp_path: Path) -> None:
    shared = tmp_path / "shared"
    shared.mkdir(mode=0o700)
    shared.chmod(0o1777)
    child = shared / "also_shared"
    child.mkdir(mode=0o700)
    child.chmod(0o1777)
    root = child / "private"
    root.mkdir(mode=0o700)

    with pytest.raises(SystemBackupError):
        with storage.pinned_control_database(root, create=True):
            pytest.fail("writable sticky child must be refused before control creation")

    assert list(root.iterdir()) == []


@pytest.mark.unit
@pytest.mark.parametrize("entry_point", ["pinned", "private_file"])
def test_should_refuse_fifo_control_entry_without_blocking(tmp_path: Path, entry_point: str) -> None:
    root = tmp_path / "private"
    root.mkdir(mode=0o700)
    path = root / "control.sqlite3"
    os.mkfifo(path, 0o600)
    source_root = str(Path(storage.__file__).resolve().parents[2])
    script = """
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from src.services import system_backup_storage as storage
from src.services.system_backup_errors import SystemBackupError
root = Path(sys.argv[2])
try:
    if sys.argv[3] == "pinned":
        with storage.pinned_control_database(root, create=False):
            pass
    else:
        storage.ensure_private_file(root / "control.sqlite3")
except SystemBackupError:
    sys.exit(0)
sys.exit(1)
"""

    result = subprocess.run(
        [sys.executable, "-I", "-c", script, source_root, str(root), entry_point],
        capture_output=True,
        text=True,
        timeout=5,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert stat.S_ISFIFO(path.lstat().st_mode)
    assert sorted(item.name for item in root.iterdir()) == ["control.sqlite3"]
