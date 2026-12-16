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


# --- validated roots, control entries and fault boundaries ----------------


def test_storage_keys_are_validated_without_creating_paths(tmp_path: Path) -> None:
    config = _config(tmp_path)
    assert storage.control_path(config) == (tmp_path / "data" / "system_backups" / "control.sqlite3").resolve()
    assert not (tmp_path / "data").exists()
    for bad in ("A" * 32, "0" * 31, "0" * 33, "g" * 32, ""):
        with pytest.raises(SystemBackupError) as exc:
            storage.set_directory(config, bad)
        assert exc.value.code == "SYSTEM_BACKUP_STORAGE_INVALID"


def test_root_overlapping_static_dir_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    static = tmp_path / "static-root"
    monkeypatch.setenv("CRF_STATIC_DIR", str(static))
    with pytest.raises(SystemBackupError) as exc:
        storage.backup_root(_config(tmp_path, backup=str(static / "private" / "backups")))
    assert exc.value.code == "SYSTEM_BACKUP_STORAGE_INVALID"
    assert not static.exists()


def test_unexpected_filesystem_errors_are_wrapped_as_invalid(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*args: object, **kwargs: object) -> None:
        raise OSError("synthetic filesystem failure")

    monkeypatch.setattr(storage, "_ensure_private_directory", broken)
    with pytest.raises(SystemBackupError) as exc:
        storage.backup_root(_config(tmp_path))
    assert exc.value.code == "SYSTEM_BACKUP_STORAGE_INVALID"


def test_inaccessible_anchor_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    real_open = storage.os.open

    def deny_anchor(path: object, flags: int, *args: object, **kwargs: object) -> int:
        if path == storage.os.sep:
            raise PermissionError("synthetic anchor denial")
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(storage.os, "open", deny_anchor)
    with pytest.raises(SystemBackupError) as exc:
        storage.backup_root(_config(tmp_path))
    assert exc.value.code == "SYSTEM_BACKUP_STORAGE_INVALID"


def test_mkdir_denial_and_race_are_handled(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    real_mkdir = storage.os.mkdir

    def deny(name: object, mode: int = 0o700, *, dir_fd: int | None = None) -> None:
        if name == "denied-root":
            raise PermissionError("synthetic mkdir denial")
        real_mkdir(name, mode, dir_fd=dir_fd)

    monkeypatch.setattr(storage.os, "mkdir", deny)
    with pytest.raises(SystemBackupError) as exc:
        storage.backup_root(_config(tmp_path, backup=str(tmp_path / "denied-root" / "backups")))
    assert exc.value.code == "SYSTEM_BACKUP_STORAGE_INVALID"
    monkeypatch.setattr(storage.os, "mkdir", real_mkdir)

    raced = tmp_path / "raced-root"

    def race(name: object, mode: int = 0o700, *, dir_fd: int | None = None) -> None:
        real_mkdir(name, mode, dir_fd=dir_fd)
        raise FileExistsError(name)

    monkeypatch.setattr(storage.os, "mkdir", race)
    assert storage.backup_root(_config(tmp_path, backup=str(raced / "backups"))) == (raced / "backups").resolve()


def test_post_create_child_open_failure_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    real_open = storage.os.open
    target = tmp_path / "open-race"

    def deny_open(name: object, flags: int, *args: object, dir_fd: int | None = None, **kwargs: object) -> int:
        if name == "open-race" and dir_fd is not None and (flags & os.O_CREAT) == 0:
            raise PermissionError("synthetic post-create open denial")
        return real_open(name, flags, *args, dir_fd=dir_fd, **kwargs)

    monkeypatch.setattr(storage.os, "open", deny_open)
    with pytest.raises(SystemBackupError) as exc:
        storage.backup_root(_config(tmp_path, backup=str(target / "backups")))
    assert exc.value.code == "SYSTEM_BACKUP_STORAGE_INVALID"


def test_final_directory_must_be_owned_by_service_uid(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    real_euid = storage.os.geteuid()
    monkeypatch.setattr(storage, "_trusted_owner", lambda info: True)
    monkeypatch.setattr(storage.os, "geteuid", lambda: real_euid + 1)
    with pytest.raises(SystemBackupError) as exc:
        storage.backup_root(_config(tmp_path, backup=str(tmp_path / "private-root" / "backups")))
    assert exc.value.code == "SYSTEM_BACKUP_STORAGE_INVALID"


def test_private_file_entry_validates_and_wraps_create_faults(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = storage.backup_root(_config(tmp_path))
    path = root / "state.data"
    assert storage.ensure_private_file(path) == path.resolve()
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert storage.ensure_private_file(path) == path.resolve()
    os.chmod(path, 0o644)
    with pytest.raises(SystemBackupError):
        storage.ensure_private_file(path)
    os.chmod(path, 0o600)

    outside = tmp_path / "outside.data"
    outside.write_bytes(b"x")
    os.link(outside, root / "hard.data")
    with pytest.raises(SystemBackupError):
        storage.ensure_private_file(root / "hard.data")
    (root / "link.data").symlink_to(outside)
    with pytest.raises(SystemBackupError):
        storage.ensure_private_file(root / "link.data")

    real_open = storage.os.open
    missing = root / "denied-create.data"

    def deny_create(name, flags, *args, dir_fd=None, **kwargs):
        if os.fspath(name) == str(missing) and (flags & os.O_CREAT):
            raise PermissionError("synthetic create denial")
        return real_open(name, flags, *args, dir_fd=dir_fd, **kwargs)

    monkeypatch.setattr(storage.os, "open", deny_create)
    with pytest.raises(SystemBackupError) as exc:
        storage.ensure_private_file(missing)
    assert exc.value.code == "SYSTEM_BACKUP_STORAGE_INVALID"
    monkeypatch.setattr(storage.os, "open", real_open)

    raced = root / "raced-create.data"

    def race_create(name, flags, *args, dir_fd=None, **kwargs):
        if os.fspath(name) == str(raced) and (flags & os.O_CREAT):
            raise FileExistsError("synthetic race")
        return real_open(name, flags, *args, dir_fd=dir_fd, **kwargs)

    monkeypatch.setattr(storage.os, "open", race_create)
    with pytest.raises(SystemBackupError) as exc:
        storage.ensure_private_file(raced)
    assert exc.value.code == "SYSTEM_BACKUP_STORAGE_INVALID"
    monkeypatch.setattr(storage.os, "open", real_open)

    def deny_read(name, flags, *args, dir_fd=None, **kwargs):
        if os.fspath(name) == str(path) and not (flags & os.O_CREAT):
            raise PermissionError("synthetic read denial")
        return real_open(name, flags, *args, dir_fd=dir_fd, **kwargs)

    monkeypatch.setattr(storage.os, "open", deny_read)
    with pytest.raises(SystemBackupError) as exc:
        storage.ensure_private_file(path)
    assert exc.value.code == "SYSTEM_BACKUP_STORAGE_INVALID"
    monkeypatch.setattr(storage.os, "open", real_open)


def test_pinned_control_rechecks_identity_mode_and_platform(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = storage.backup_root(_config(tmp_path))
    with storage.pinned_control_database(root, create=True) as pinned:
        identity = pinned.root_identity
        file_identity = pinned.file_identity
    assert storage.pinned_control_supported() is True
    with storage.pinned_control_database(
        root, create=True, expected_root_identity=identity, expected_file_identity=file_identity
    ):
        pass
    with pytest.raises(SystemBackupError):
        with storage.pinned_control_database(root, create=True, expected_root_identity=(identity[0], identity[1] + 1)):
            pytest.fail("replaced root identity admitted")
    os.chmod(root, 0o755)
    try:
        with pytest.raises(SystemBackupError):
            with storage.pinned_control_database(root, create=False):
                pytest.fail("non-0700 root admitted")
    finally:
        os.chmod(root, 0o700)
    monkeypatch.setattr(storage, "_FD_PATH_DIRS", ())
    with pytest.raises(SystemBackupError) as exc:
        with storage.pinned_control_database(root, create=False):
            pytest.fail("unsupported platform admitted")
    assert exc.value.code == "SYSTEM_BACKUP_UNSUPPORTED"


def test_should_refuse_unsafe_companion_entries(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = storage.backup_root(_config(tmp_path))
    with storage.pinned_control_database(root, create=True):
        pass
    victim = tmp_path / "victim.bin"
    victim.write_bytes(b"untouched")
    for suffix in ("-wal", "-shm", "-journal"):
        stale = root / ("control.sqlite3" + suffix)
        if stale.exists() or stale.is_symlink():
            stale.unlink()
    os.link(victim, root / "control.sqlite3-wal")
    try:
        with pytest.raises(SystemBackupError):
            with storage.pinned_control_database(root, create=False):
                pytest.fail("hardlinked companion admitted")
    finally:
        (root / "control.sqlite3-wal").unlink()
    assert victim.read_bytes() == b"untouched"
    (root / "control.sqlite3-shm").symlink_to(victim)
    try:
        with pytest.raises(SystemBackupError):
            with storage.pinned_control_database(root, create=False):
                pytest.fail("symlinked companion admitted")
    finally:
        (root / "control.sqlite3-shm").unlink()
    assert victim.read_bytes() == b"untouched"

    real_euid = os.geteuid()
    monkeypatch.setattr(storage.os, "geteuid", lambda: real_euid + 1)
    (root / "control.sqlite3-shm").write_bytes(b"")
    os.chmod(root / "control.sqlite3-shm", 0o600)
    try:
        with pytest.raises(SystemBackupError):
            with storage.pinned_control_database(root, create=False):
                pytest.fail("foreign-owned companion admitted")
    finally:
        (root / "control.sqlite3-shm").unlink()
        monkeypatch.undo()

    (root / "control.sqlite3-shm").write_bytes(b"")
    os.chmod(root / "control.sqlite3-shm", 0o644)
    try:
        with pytest.raises(SystemBackupError):
            with storage.pinned_control_database(root, create=False):
                pytest.fail("permissive companion admitted")
    finally:
        (root / "control.sqlite3-shm").unlink()


def test_should_refuse_missing_or_unsafe_pinned_control_inode(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = storage.backup_root(_config(tmp_path))
    with pytest.raises(SystemBackupError) as exc:
        with storage.pinned_control_database(root, create=False):
            pytest.fail("missing control file admitted")
    assert exc.value.code == "SYSTEM_BACKUP_STORAGE_INVALID"

    with storage.pinned_control_database(root, create=True):
        pass
    real_fstat = storage.os.fstat

    def fstat_link(fd: int):
        result = real_fstat(fd)
        if stat.S_ISREG(result.st_mode):
            return os.stat_result(
                (
                    result.st_mode | stat.S_IFLNK,
                    result.st_ino,
                    result.st_dev,
                    result.st_nlink,
                    result.st_uid,
                    result.st_gid,
                    result.st_size,
                    result.st_atime,
                    result.st_mtime,
                    result.st_ctime,
                )
            )
        return result

    monkeypatch.setattr(storage.os, "fstat", fstat_link)
    with pytest.raises(SystemBackupError):
        with storage.pinned_control_database(root, create=False):
            pytest.fail("lnk inode admitted")
    monkeypatch.setattr(storage.os, "fstat", real_fstat)

    link = root / "control.sqlite3.other"
    control_file = root / "control.sqlite3"
    control_file.rename(link)
    try:
        with pytest.raises(SystemBackupError):
            with storage.pinned_control_database(root, create=False):
                pytest.fail("missing control inode admitted")
    finally:
        link.rename(control_file)


# --- storage boundary and fault edges --------------------------------------


def test_open_regular_file_refuses_symlink_and_wrong_size(tmp_path: Path) -> None:
    target = tmp_path / "data.bin"
    target.write_bytes(b"abc")
    link = tmp_path / "link.bin"
    link.symlink_to(target)
    with pytest.raises(SystemBackupError):
        storage._open_regular_nofollow(link)
    fd, info = storage._open_regular_nofollow(target)
    try:
        assert info.st_size == 3
    finally:
        os.close(fd)


@pytest.mark.unit
def test_should_reject_fifo_without_blocking_and_nonregular_entries_before_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fifo = tmp_path / "manifest.fifo"
    os.mkfifo(fifo, 0o600)
    destination = tmp_path / "out.bin"
    source_root = str(Path(storage.__file__).resolve().parents[2])
    script = """
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from src.services import system_backup_storage as storage
from src.services.system_backup_errors import SystemBackupError
fifo = Path(sys.argv[2])
destination = Path(sys.argv[3])
calls = (
    lambda: storage.read_file_verified(fifo, expected_sha256="0" * 64, expected_bytes=0),
    lambda: storage.copy_file_verified(fifo, destination, expected_sha256="0" * 64, expected_bytes=0),
)
for call in calls:
    try:
        call()
    except SystemBackupError:
        continue
    sys.exit(1)
sys.exit(0)
"""
    result = subprocess.run(
        [sys.executable, "-I", "-c", script, source_root, str(fifo), str(destination)],
        capture_output=True,
        text=True,
        timeout=5,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert stat.S_ISFIFO(fifo.lstat().st_mode)
    assert not destination.exists()

    target = tmp_path / "manifest.json"
    data = b'{"version":1}'
    target.write_bytes(data)
    symlink = tmp_path / "manifest-link.json"
    symlink.symlink_to(target)
    hardlink = tmp_path / "manifest-hard.json"
    os.link(target, hardlink)
    directory = tmp_path / "manifest-dir"
    directory.mkdir()

    def fail_open(*_args, **_kwargs):
        raise AssertionError("non-regular entry reached open")

    monkeypatch.setattr(storage.os, "open", fail_open)
    for path in (symlink, hardlink, directory):
        with pytest.raises(SystemBackupError) as error:
            storage.read_file_verified(path, expected_sha256=_sha(data), expected_bytes=len(data))
        assert error.value.code == "SYSTEM_BACKUP_INTEGRITY_FAILED"


def test_read_file_verified_checks_bounds_missing_nonregular_and_wrong_size(
    tmp_path: Path,
) -> None:
    import hashlib

    from src.services import system_backup_storage as storage

    target = tmp_path / "good.bin"
    data = b"content"
    target.write_bytes(data)
    sha = hashlib.sha256(data).hexdigest()
    assert storage.read_file_verified(target, expected_sha256=sha, expected_bytes=7) == data
    with pytest.raises(SystemBackupError):
        storage.read_file_verified(target, expected_sha256=sha, expected_bytes=-1)
    with pytest.raises(SystemBackupError):
        storage.read_file_verified(tmp_path / "absent", expected_sha256=sha, expected_bytes=7)
    with pytest.raises(SystemBackupError):
        storage.read_file_verified(target, expected_sha256=sha, expected_bytes=6)
    with pytest.raises(SystemBackupError):
        storage.read_file_verified(target, expected_sha256="0" * 64, expected_bytes=7)


def test_copy_file_verified_refuses_bad_args_existing_target_and_deadline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import hashlib

    from src.services import system_backup_storage as storage

    data = b"payload"
    source = tmp_path / "source.bin"
    source.write_bytes(data)
    sha = hashlib.sha256(data).hexdigest()
    destination = tmp_path / "out.bin"

    with pytest.raises(SystemBackupError):
        storage.copy_file_verified(source, destination, expected_sha256=sha, expected_bytes=-1)
    with pytest.raises(SystemBackupError):
        storage.copy_file_verified(source, destination, expected_sha256=sha, expected_bytes=7, max_bytes=1)
    with pytest.raises(SystemBackupError):
        storage.copy_file_verified(source, destination, expected_sha256=sha, expected_bytes=6)
    with pytest.raises(SystemBackupError):
        storage.copy_file_verified(tmp_path / "absent", destination, expected_sha256=sha, expected_bytes=7)

    existing = tmp_path / "exists.bin"
    existing.write_bytes(b"old")
    with pytest.raises(SystemBackupError):
        storage.copy_file_verified(source, existing, expected_sha256=sha, expected_bytes=7)

    class NoParent:
        pass

    with pytest.raises(SystemBackupError):
        storage.copy_file_verified(source, tmp_path / "missing" / "out.bin", expected_sha256=sha, expected_bytes=7)

    now = [100.0]
    with pytest.raises(SystemBackupError):
        storage.copy_file_verified(
            source,
            destination,
            expected_sha256=sha,
            expected_bytes=7,
            deadline=50.0,
            clock=lambda: now[0],
        )
    assert not destination.exists()

    # max_bytes exceeded is refused before opening the destination.
    with pytest.raises(SystemBackupError):
        storage.copy_file_verified(source, destination, expected_sha256=sha, expected_bytes=7, max_bytes=6)
    # Wrong hash leaves no partial destination.
    with pytest.raises(SystemBackupError):
        storage.copy_file_verified(source, destination, expected_sha256="0" * 64, expected_bytes=7)
    assert not destination.exists()
    assert storage.copy_file_verified(source, destination, expected_sha256=sha, expected_bytes=7) == sha
    assert destination.read_bytes() == data


def test_safe_unlink_ignores_missing_and_directory_handle_closes_on_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.services import system_backup_storage as storage

    storage._safe_unlink(tmp_path / "missing")
    directory = tmp_path / "dir"
    directory.mkdir()
    storage._safe_unlink(directory)
    assert directory.exists()

    with storage._directory_handle(directory) as fd:
        assert fd > 0
    with pytest.raises(OSError):
        with storage._directory_handle(tmp_path / "not-there"):
            pass

    real_open = storage.os.open

    def failing_component(component, flags, dir_fd=None):
        if dir_fd is not None and component == "boom":
            raise OSError("synthetic")
        return real_open(component, flags, dir_fd=dir_fd)

    monkeypatch.setattr(storage.os, "open", failing_component)
    (directory / "boom").mkdir()
    with pytest.raises(OSError):
        with storage._directory_handle(directory / "boom"):
            pass
    monkeypatch.setattr(storage.os, "open", real_open)


def test_remove_known_tree_refuses_missing_unsupported_and_drift(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.services import system_backup_storage as storage

    parent = tmp_path / "parent"
    parent.mkdir()
    tree = parent / ("a" * 32)
    tree.mkdir()
    (tree / "known.bin").write_bytes(b"ok")

    monkeypatch.setattr(storage, "_HAS_DIRECTORY_FDS", False)
    with pytest.raises(SystemBackupError):
        storage.remove_known_tree(parent, "a" * 32, known=["known.bin"])
    monkeypatch.setattr(storage, "_HAS_DIRECTORY_FDS", True)

    with pytest.raises(SystemBackupError):
        storage.remove_known_tree(parent, "a" * 32, known=["other.bin"])
    assert tree.exists()

    # A file changing identity after inspection is refused before unlink.
    real_stat = storage.os.stat
    calls = {"n": 0}

    def drifting_stat(name, *, dir_fd=None, follow_symlinks=True):
        info = real_stat(name, dir_fd=dir_fd, follow_symlinks=follow_symlinks)
        if name == "known.bin":
            calls["n"] += 1
            if calls["n"] > 1:
                return type(
                    "S",
                    (),
                    {
                        "st_dev": info.st_dev,
                        "st_ino": info.st_ino,
                        "st_size": info.st_size,
                        "st_nlink": info.st_nlink,
                        "st_mtime_ns": info.st_mtime_ns + 1,
                        "st_ctime_ns": info.st_ctime_ns,
                        "st_mode": info.st_mode,
                    },
                )()
        return info

    monkeypatch.setattr(storage.os, "stat", drifting_stat)
    with pytest.raises(SystemBackupError):
        storage.remove_known_tree(parent, "a" * 32, known=["known.bin"])
    monkeypatch.setattr(storage.os, "stat", real_stat)
    assert tree.exists()
    # Error from underlying directory handle is wrapped into invalid.
    with pytest.raises(SystemBackupError):
        storage.remove_known_tree(parent, "b" * 32, known=["known.bin"])


def test_remove_known_tree_refuses_root_replaced_by_file_before_rmdir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import os

    from src.services import system_backup_storage as storage

    parent = tmp_path / "parent"
    parent.mkdir()
    tree = parent / ("c" * 32)
    tree.mkdir()
    (tree / "known.bin").write_bytes(b"ok")
    real_unlink = storage.os.unlink

    def unlink_then_swap(name, *, dir_fd=None):
        real_unlink(name, dir_fd=dir_fd)
        if name == "known.bin":
            # Replace the directory itself with a file before the rmdir identity check.
            os.rmdir(tree)
            tree.write_bytes(b"replaced")

    monkeypatch.setattr(storage.os, "unlink", unlink_then_swap)
    with pytest.raises(SystemBackupError):
        storage.remove_known_tree(parent, "c" * 32, known=["known.bin"])
    monkeypatch.setattr(storage.os, "unlink", real_unlink)
    assert tree.is_file()


def test_directory_handle_parent_fd_opens_target(tmp_path: Path) -> None:
    from src.services import system_backup_storage as storage

    parent = tmp_path / "parent"
    child = parent / "child"
    child.mkdir(parents=True)
    import os

    parent_fd = os.open(parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        with storage._directory_handle("child", parent_fd=parent_fd) as fd:
            assert os.fstat(fd).st_ino == child.stat().st_ino
    finally:
        os.close(parent_fd)


def test_key_validation_and_layout_overlap_with_static_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from src.config import AppConfig, DatabaseConfig, StorageConfig
    from src.services import system_backup_storage as storage

    with pytest.raises(SystemBackupError):
        storage._key("x" * 31)
    with pytest.raises(SystemBackupError):
        storage._key("A" * 32)
    with pytest.raises(SystemBackupError):
        storage._key(123)  # type: ignore[arg-type]

    static = tmp_path / "static"
    static.mkdir()
    config = AppConfig(
        database=DatabaseConfig(path=str(tmp_path / "data" / "crf.db")),
        storage=StorageConfig(upload_path=str(tmp_path / "uploads"), system_backup_path=str(static / "backups")),
    )
    monkeypatch.setenv("CRF_STATIC_DIR", str(static))
    with pytest.raises(SystemBackupError) as overlap:
        storage.backup_root(config)
    assert overlap.value.code == "SYSTEM_BACKUP_STORAGE_INVALID"
    monkeypatch.delenv("CRF_STATIC_DIR")
    assert storage.backup_root(config) == static / "backups"
