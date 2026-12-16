"""C7 private storage primitives: validated root, streamed safe copy/read, exact unlink, leases.

These are storage primitives, not an arbitrary filesystem API. Every public entry
point binds a validated root or a validated opaque key. No-follow, no-overwrite and
exact-size/hash verification are enforced; callers own policy/admission/commit.
"""

from __future__ import annotations

import hashlib
import os
import stat
import time
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
import threading

from src.config import AppConfig
from src.services.system_backup_errors import (
    SYSTEM_BACKUP_BUSY,
    SYSTEM_BACKUP_INTEGRITY_FAILED,
    SYSTEM_BACKUP_STORAGE_INVALID,
    SYSTEM_BACKUP_UNSUPPORTED,
    SystemBackupError,
)

MIN_FREE_BYTES = 1 << 30
_CHUNK = 1024 * 1024
_LAYOUT = ("staging", "sets", "downloads")
# Standard-library probe: without directory-fd support a concurrent link swap could
# redirect an unlink outside the archive, so safe removal is refused instead.
_HAS_DIRECTORY_FDS = all(function in os.supports_dir_fd for function in (os.open, os.stat, os.unlink, os.rmdir))
_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_O_DIRECTORY = getattr(os, "O_DIRECTORY", 0)
_BINARY = getattr(os, "O_BINARY", 0)
_NONBLOCK = getattr(os, "O_NONBLOCK", 0)
_CONTROL_NAME = "control.sqlite3"
_CONTROL_COMPANIONS = ("-wal", "-shm", "-journal")
# Directory-fd paths SQLite can open through. This is a capability check only; the
# fd path is not an inode binding (see the control-database section note below).
_FD_PATH_DIRS = ("/proc/self/fd", "/dev/fd")


def _invalid(detail: str = "备份存储不可安全使用，请联系管理员") -> SystemBackupError:
    return SystemBackupError(SYSTEM_BACKUP_STORAGE_INVALID, detail, 500)


def _integrity(detail: str = "备份文件缺失或校验失败") -> SystemBackupError:
    return SystemBackupError(SYSTEM_BACKUP_INTEGRITY_FAILED, detail, 422)


def _busy(detail: str = "备份文件正在读取或处理中，请稍后重试") -> SystemBackupError:
    return SystemBackupError(SYSTEM_BACKUP_BUSY, detail, 409)


def _absolute(path: Path) -> Path:
    return Path(os.path.abspath(path))


def _trusted_owner(info: os.stat_result) -> bool:
    """A path component is trusted when root or the effective service UID owns it."""
    return info.st_uid in (0, os.geteuid())


@contextmanager
def _walk_trusted(path: Path, *, create: bool, final_mode: int | None = None) -> Iterator[int]:
    """Open ``path`` one component at a time (dir fds, no-follow) and validate each.

    Every component must be a directory (never a symlink) owned by root or the service
    UID. Group/world write is refused unless the component is sticky (a shared ancestor
    such as ``/tmp``); the following iteration then validates that the sticky parent's
    immediate child is trusted, link-free and non-writable. A missing component is
    created exclusively as 0700 under the already-verified parent and re-validated
    before continuing. When ``final_mode`` is given the last component must have exactly
    that mode and be owned by the service UID (the backup root/layout rule). This
    refuses static misconfiguration; it does not attest the mount or filesystem.
    """
    path = _absolute(path)
    parts = path.parts
    try:
        descriptor = os.open(parts[0], os.O_RDONLY | _O_DIRECTORY)
    except OSError as exc:
        raise _invalid("备份存储根路径不可访问") from exc
    try:
        parent_shared = False
        for index, component in enumerate(parts[1:], start=1):
            child = _open_trusted_child(descriptor, component, create=create)
            try:
                info = os.fstat(child)
                if not _trusted_owner(info):
                    raise _invalid("备份存储路径不属于服务账户")
                writable = bool(stat.S_IMODE(info.st_mode) & 0o022)
                if writable and (parent_shared or not (info.st_mode & stat.S_ISVTX)):
                    raise _invalid("备份存储上层目录可被其他用户写入")
                parent_shared = writable
                if final_mode is not None and index == len(parts) - 1:
                    if info.st_uid != os.geteuid():
                        raise _invalid("备份存储目录不属于服务账户")
                    if stat.S_IMODE(info.st_mode) != final_mode:
                        raise _invalid("备份存储目录权限不为 0700")
            except BaseException:
                os.close(child)
                raise
            os.close(descriptor)
            descriptor = child
        yield descriptor
    finally:
        os.close(descriptor)


def _open_trusted_child(parent_fd: int, name: str, *, create: bool) -> int:
    flags = os.O_RDONLY | _O_DIRECTORY | _NOFOLLOW
    try:
        return os.open(name, flags, dir_fd=parent_fd)
    except FileNotFoundError:
        if not create:
            raise _invalid("备份存储目录不存在") from None
    except OSError as exc:
        # ELOOP (symlink) / ENOTDIR (regular file) / permission failures all refuse.
        raise _invalid("备份存储路径包含链接或非目录") from exc
    try:
        os.mkdir(name, 0o700, dir_fd=parent_fd)
    except FileExistsError:
        pass
    except OSError as exc:
        raise _invalid("无法建立备份存储目录") from exc
    try:
        return os.open(name, flags, dir_fd=parent_fd)
    except OSError as exc:
        raise _invalid("备份存储路径包含链接或非目录") from exc


def _prepare_trusted_path(path: Path, *, create: bool) -> None:
    with _walk_trusted(path, create=create):
        pass


def _ensure_private_directory(path: Path, *, create: bool) -> Path:
    """Require a full trusted chain ending in a service-owned, exact-0700 directory."""
    with _walk_trusted(path, create=create, final_mode=0o700):
        pass
    return _absolute(path)


def _overlaps(left: Path, right: Path) -> bool:
    return left.is_relative_to(right) or right.is_relative_to(left)


def backup_root(config: AppConfig) -> Path:
    """Create only the private backup root and its fixed layout; never read app data."""
    try:
        root = _absolute(Path(config.system_backup_root))
        db_path = Path(config.db_path)
        repo = Path(__file__).resolve().parents[3]
        excluded = (
            Path(config.upload_path),
            Path(config.design_history_path),
            repo / "frontend",
            repo / "assets",
            repo / "backend" / "uploads",
            # Declared runtime program-source roots: equality, descent and ancestry refuse.
            repo / "backend" / "src",
            repo / "agent_bridge",
        )
        static = os.environ.get("CRF_STATIC_DIR")
        if static:
            excluded = (*excluded, _absolute(Path(static)))
        if db_path.is_relative_to(root) or any(_overlaps(root, path) for path in excluded):
            raise _invalid("备份存储路径与业务数据或程序目录重叠")
        _ensure_private_directory(root, create=True)
        for name in _LAYOUT:
            _ensure_private_directory(root / name, create=True)
        return root
    except SystemBackupError:
        raise
    except (OSError, ValueError) as exc:
        raise _invalid() from exc


def control_path(config: AppConfig) -> Path:
    """Private control DB location; creation is validated by :func:`ensure_private_file`."""
    return _absolute(Path(config.system_backup_root)) / "control.sqlite3"


def _refuse_nonregular_control_entry(path: Path | str, *, parent_fd: int | None = None) -> None:
    """Reject static FIFOs/devices/links before open, which could otherwise block.

    The validated fd is still checked after open; concurrent same-UID substitution
    between this type check and open remains outside the trusted-directory contract.
    """
    try:
        info = os.stat(path, dir_fd=parent_fd, follow_symlinks=False)
    except FileNotFoundError:
        return
    if not stat.S_ISREG(info.st_mode):
        raise _invalid("备份控制文件不合法")


def ensure_private_file(path: Path) -> Path:
    """Create-or-validate one private regular file with no-follow, single-link identity.

    Refuses an existing symlink, hardlink, non-regular entry, foreign owner or a mode
    other than 0600. A newly created file is opened exclusively; the permission is set
    on the verified descriptor, never by path. This is a control-DB entry guard, not an
    arbitrary file API.
    """
    path = _absolute(Path(path))
    try:
        _prepare_trusted_path(path.parent, create=False)
    except OSError as exc:
        raise _invalid() from exc
    flags = os.O_RDONLY | _NOFOLLOW | _BINARY
    try:
        _refuse_nonregular_control_entry(path)
        descriptor = os.open(path, flags)
    except FileNotFoundError:
        create_flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NOFOLLOW | _BINARY
        try:
            created = os.open(path, create_flags, 0o600)
        except FileExistsError:
            raise _invalid("备份控制文件不合法") from None
        except OSError as exc:
            raise _invalid("无法建立备份控制文件") from exc
        os.close(created)
        descriptor = os.open(path, flags)
    except OSError as exc:
        raise _invalid() from exc
    try:
        _validate_control_fd(descriptor, expected_file_identity=None)
    finally:
        os.close(descriptor)
    return path


# --- control database access ----------------------------------------------
# The validated private root/ancestor chain and the control-file entry are checked on
# EVERY access, before SQLite is asked to open anything. The final name is still passed
# to SQLite as a path (through a directory descriptor where the platform exposes one),
# so this is NOT an inode binding: a concurrent rename/symlink swap of the entry between
# this check and SQLite's own open, performed by the same service UID (or root), is out
# of the threat model and is not claimed to be prevented. What is refused is any static
# misconfiguration or already-present substitution — links, non-regular entries, foreign
# owners, unsafe modes and a root/control identity different from the one recorded at
# initialization. The store also keeps an open descriptor on the validated control-file
# inode so an unlinked-then-recreated entry cannot reuse that inode number while held.


def _fd_path_directory() -> str | None:
    for candidate in _FD_PATH_DIRS:
        if os.path.isdir(candidate):
            return candidate
    return None


def pinned_control_supported() -> bool:
    """True where a directory-fd path (plus dir-fd stat/open) is available for the access.

    Absence of this primitive fails closed with ``SYSTEM_BACKUP_UNSUPPORTED`` rather than
    falling back to a plain path. The presence of a primitive is a capability check, not
    an attestation of the underlying OS/filesystem threat model.
    """
    return bool(
        all(function in os.supports_dir_fd for function in (os.open, os.stat))
        and _O_DIRECTORY
        and _NOFOLLOW
        and _fd_path_directory() is not None
    )


@dataclass(frozen=True)
class PinnedControl:
    """One validated control-file inode and the directory descriptor path for SQLite."""

    path: str
    fd: int
    root: Path
    root_identity: tuple[int, int]
    file_identity: tuple[int, int]


def _pinned_identity(info: os.stat_result) -> tuple[int, int]:
    return (info.st_dev, info.st_ino)


def _walk_pinned_root(root: Path) -> int:
    """Open ``root`` through a validated trusted chain (no-follow) and return its dir fd.

    The ancestor/root ownership and group/world-writable rules are re-checked on this
    access; the caller additionally verifies the final inode identity/mode.
    """
    with _walk_trusted(root, create=False) as descriptor:
        return os.dup(descriptor)


def _validate_control_fd(fd: int, *, expected_file_identity: tuple[int, int] | None) -> tuple[int, int]:
    """Require a service-owned regular single-link file with exact mode 0600."""
    info = os.fstat(fd)
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise _invalid("备份控制文件不合法")
    if info.st_uid != os.geteuid():
        raise _invalid("备份控制文件不属于服务账户")
    if stat.S_IMODE(info.st_mode) != 0o600:
        raise _invalid("备份控制文件权限不为 0600")
    identity = _pinned_identity(info)
    if expected_file_identity is not None and identity != expected_file_identity:
        raise _invalid("备份控制文件已被替换")
    return identity


def _check_companions(descriptor: int) -> None:
    """Refuse a linked/non-regular/foreign/unsafe -wal/-shm/-journal before SQLite opens one."""
    for suffix in _CONTROL_COMPANIONS:
        try:
            companion = os.stat(_CONTROL_NAME + suffix, dir_fd=descriptor, follow_symlinks=False)
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(companion.st_mode) or not stat.S_ISREG(companion.st_mode) or companion.st_nlink != 1:
            raise _invalid("备份控制伴随文件不合法")
        if companion.st_uid != os.geteuid():
            raise _invalid("备份控制伴随文件不属于服务账户")
        if stat.S_IMODE(companion.st_mode) != 0o600:
            raise _invalid("备份控制伴随文件权限不为 0600")


def _open_control_inode(descriptor: int, *, create: bool) -> int:
    """Open the control-file entry inside the pinned dir with no-follow; return its fd."""
    try:
        _refuse_nonregular_control_entry(_CONTROL_NAME, parent_fd=descriptor)
        return os.open(_CONTROL_NAME, os.O_RDONLY | _NOFOLLOW | _BINARY, dir_fd=descriptor)
    except FileNotFoundError:
        if not create:
            raise _invalid("备份控制文件不存在") from None
    except OSError as exc:
        # ELOOP (symlink) and permission failures are all unsafe-entry refusals.
        raise _invalid("备份控制文件不合法") from exc
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NOFOLLOW | _BINARY
    try:
        created = os.open(_CONTROL_NAME, flags, 0o600, dir_fd=descriptor)
    except FileExistsError:
        raise _invalid("备份控制文件不合法") from None
    except OSError as exc:
        raise _invalid("备份控制文件不合法") from exc
    os.close(created)
    return os.open(_CONTROL_NAME, os.O_RDONLY | _NOFOLLOW | _BINARY, dir_fd=descriptor)


@contextmanager
def pinned_control_database(
    root: Path,
    *,
    expected_root_identity: tuple[int, int] | None = None,
    expected_file_identity: tuple[int, int] | None = None,
    create: bool = False,
) -> Iterator[PinnedControl]:
    """Yield the fd-path to a control file whose root/entry were validated on this access.

    The trusted ancestor chain, the service-owned 0700 root, the recorded root identity
    and the control-file/completed-companion entries are all re-checked here, before
    SQLite is asked to open anything, so a static substitution present at access time is
    refused. This does not bind SQLite's eventual open to the validated inode (see the
    section note); the control-file descriptor is held open while the caller uses the
    path. Unsupported platforms fail closed.
    """
    if not pinned_control_supported():
        raise SystemBackupError(SYSTEM_BACKUP_UNSUPPORTED, "当前平台不支持安全的备份控制存储", 422)
    try:
        descriptor = _walk_pinned_root(root)
    except OSError as exc:
        raise _invalid("备份控制根目录不合法") from exc
    file_fd: int | None = None
    try:
        directory_info = os.fstat(descriptor)
        if not stat.S_ISDIR(directory_info.st_mode):
            raise _invalid("备份控制根目录不合法")
        if directory_info.st_uid != os.geteuid():
            raise _invalid("备份控制根目录不属于服务账户")
        if stat.S_IMODE(directory_info.st_mode) != 0o700:
            raise _invalid("备份控制根目录权限不为 0700")
        root_identity = _pinned_identity(directory_info)
        if expected_root_identity is not None and root_identity != expected_root_identity:
            raise _invalid("备份控制根目录已被替换")
        _check_companions(descriptor)
        file_fd = _open_control_inode(descriptor, create=create)
        file_identity = _validate_control_fd(file_fd, expected_file_identity=expected_file_identity)
        yield PinnedControl(
            path=f"{_fd_path_directory()}/{descriptor}/{_CONTROL_NAME}",
            fd=file_fd,
            root=_absolute(root),
            root_identity=root_identity,
            file_identity=file_identity,
        )
    finally:
        if file_fd is not None:
            os.close(file_fd)
        os.close(descriptor)


def stage_directory(config: AppConfig, key: str) -> Path:
    return backup_root(config) / "staging" / _key(key)


def set_directory(config: AppConfig, key: str) -> Path:
    return backup_root(config) / "sets" / _key(key)


def download_directory(config: AppConfig, key: str) -> Path:
    return backup_root(config) / "downloads" / _key(key)


def _key(value: str) -> str:
    if not isinstance(value, str) or len(value) != 32 or any(ch not in "0123456789abcdef" for ch in value):
        raise _invalid("备份标识不合法")
    return value


def _identity(info: os.stat_result) -> tuple[int, ...]:
    return (info.st_dev, info.st_ino, info.st_size, info.st_nlink, info.st_mtime_ns, info.st_ctime_ns)


def _precheck_regular_nofollow(path: Path) -> None:
    try:
        info = os.lstat(path)
    except OSError as exc:
        raise _integrity() from exc
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise _integrity()


def _open_regular_nofollow(path: Path) -> tuple[int, os.stat_result]:
    _precheck_regular_nofollow(path)
    descriptor = os.open(path, os.O_RDONLY | _NOFOLLOW | _BINARY | _NONBLOCK)
    try:
        info = os.fstat(descriptor)
    except OSError as exc:
        os.close(descriptor)
        raise _integrity() from exc
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        os.close(descriptor)
        raise _integrity()
    return descriptor, info


def read_file_bounded(path: Path, *, max_bytes: int) -> bytes:
    """Read one regular file with a pre-open type check and a hard byte cap."""
    if type(max_bytes) is not int or max_bytes < 0:
        raise _integrity()
    try:
        descriptor, before = _open_regular_nofollow(Path(path))
    except SystemBackupError:
        raise
    except OSError as exc:
        raise _integrity() from exc
    try:
        if before.st_size > max_bytes:
            raise _integrity("备份文件超出大小上限")
        with os.fdopen(descriptor, "rb", closefd=False) as stream:
            content = stream.read(max_bytes + 1)
            after = os.fstat(stream.fileno())
    finally:
        os.close(descriptor)
    if len(content) > max_bytes or len(content) != before.st_size or _identity(after) != _identity(before):
        raise _integrity()
    return content


def read_file_verified(path: Path, *, expected_sha256: str, expected_bytes: int) -> bytes:
    """Read one regular file, re-checking identity before/after and exact size+hash."""
    if type(expected_bytes) is not int or expected_bytes < 0:
        raise _integrity()
    try:
        descriptor, before = _open_regular_nofollow(Path(path))
    except FileNotFoundError as exc:
        raise _integrity() from exc
    except SystemBackupError:
        raise
    except OSError as exc:
        raise _integrity() from exc
    try:
        if before.st_size != expected_bytes:
            raise _integrity()
        with os.fdopen(descriptor, "rb", closefd=False) as stream:
            content = stream.read(expected_bytes + 1)
            after = os.fstat(stream.fileno())
    finally:
        os.close(descriptor)
    if (
        len(content) != expected_bytes
        or _identity(after) != _identity(before)
        or hashlib.sha256(content).hexdigest() != expected_sha256
    ):
        raise _integrity()
    return content


def copy_file_verified(
    source: Path,
    destination: Path,
    *,
    expected_sha256: str,
    expected_bytes: int,
    max_bytes: int | None = None,
    deadline: float | None = None,
    clock: Callable[[], float] | None = None,
) -> str:
    """Stream ``source`` to a freshly created ``destination``; verify size+hash; never overwrite.

    The destination regular file is created exclusively (``O_EXCL``) under its
    existing parent. On any failure the partial file is removed, so a caller never
    observes a truncated member.
    """
    if type(expected_bytes) is not int or expected_bytes < 0:
        raise _integrity()
    if max_bytes is not None and expected_bytes > max_bytes:
        raise _integrity()
    now = clock or time.monotonic
    try:
        descriptor, before = _open_regular_nofollow(Path(source))
    except FileNotFoundError as exc:
        raise _integrity() from exc
    except SystemBackupError:
        raise
    except OSError as exc:
        raise _integrity() from exc
    if before.st_size != expected_bytes:
        os.close(descriptor)
        raise _integrity()
    parent = Path(destination).parent
    flag = os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NOFOLLOW | _BINARY
    try:
        out_fd = os.open(parent / Path(destination).name, flag, 0o600)
    except FileExistsError as exc:
        os.close(descriptor)
        raise _invalid("备份目标已存在，拒绝覆盖") from exc
    except OSError as exc:
        os.close(descriptor)
        raise _invalid() from exc
    digest = hashlib.sha256()
    total = 0
    try:
        with os.fdopen(descriptor, "rb", closefd=False) as src, os.fdopen(out_fd, "wb", closefd=False) as dst:
            while True:
                if deadline is not None and now() > deadline:
                    raise _invalid("备份复制已超时")
                chunk = src.read(_CHUNK)
                if not chunk:
                    break
                total += len(chunk)
                if max_bytes is not None and total > max_bytes:
                    raise _integrity()
                digest.update(chunk)
                dst.write(chunk)
            dst.flush()
            os.fsync(dst.fileno())
            after = os.fstat(src.fileno())
        if total != expected_bytes or _identity(after) != _identity(before):
            raise _integrity()
        if digest.hexdigest() != expected_sha256:
            raise _integrity()
        return digest.hexdigest()
    except BaseException:
        for fd in (descriptor, out_fd):
            try:
                os.close(fd)
            except OSError:
                pass
        _safe_unlink(Path(destination))
        raise
    finally:
        for fd in (descriptor, out_fd):
            try:
                os.close(fd)
            except OSError:
                pass


def _safe_unlink(path: Path) -> None:
    try:
        os.unlink(path)
    except OSError:
        pass


@contextmanager
def _directory_handle(path: Path | str, *, parent_fd: int | None = None) -> Iterator[int]:
    flags = os.O_RDONLY | os.O_DIRECTORY | _NOFOLLOW
    if parent_fd is not None:
        descriptor = os.open(path, flags, dir_fd=parent_fd)
    else:
        absolute = _absolute(Path(path))
        descriptor = os.open(absolute.anchor, flags)
        try:
            for component in absolute.parts[1:]:
                child = os.open(component, flags, dir_fd=descriptor)
                os.close(descriptor)
                descriptor = child
        except BaseException:
            os.close(descriptor)
            raise
    try:
        yield descriptor
    finally:
        os.close(descriptor)


def remove_known_tree(parent: Path, key: str, *, known: Iterable[str]) -> None:
    """Unlink an exact known tree, refusing unknown members, links or shared hardlinks.

    Every entry is inspected before any unlink; on any mismatch nothing is removed.
    """
    allowed = frozenset(known)
    _key(key)
    if not _HAS_DIRECTORY_FDS:
        raise _invalid("当前平台不支持安全的备份删除")
    try:
        with _directory_handle(parent) as parent_fd, _directory_handle(key, parent_fd=parent_fd) as directory_fd:
            directory_info = os.fstat(directory_fd)
            entries = {
                name: os.stat(name, dir_fd=directory_fd, follow_symlinks=False) for name in os.listdir(directory_fd)
            }
            if any(
                name not in allowed or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                for name, info in entries.items()
            ):
                raise _invalid("备份目录包含未知文件或共享链接，未删除任何内容")
            for name, before in entries.items():
                if _identity(os.stat(name, dir_fd=directory_fd, follow_symlinks=False)) != _identity(before):
                    raise _invalid()
                os.unlink(name, dir_fd=directory_fd)
            current = os.stat(key, dir_fd=parent_fd, follow_symlinks=False)
            if not stat.S_ISDIR(current.st_mode) or (current.st_dev, current.st_ino) != (
                directory_info.st_dev,
                directory_info.st_ino,
            ):
                raise _invalid()
            os.rmdir(key, dir_fd=parent_fd)
    except SystemBackupError:
        raise
    except (OSError, ValueError) as exc:
        raise _invalid() from exc


# --- leases ---------------------------------------------------------------
# In-process reader/removal leases shared with B's capture protection. They bind a
# validated logical (root, key) identity, never a raw process-only backup store.


class _LeaseState:
    __slots__ = ("readers", "remover", "depth")

    def __init__(self) -> None:
        self.readers = 0
        self.remover: int | None = None
        self.depth = 0


_LEASE_LOCK = threading.RLock()
_LEASES: dict[tuple[Path, str], _LeaseState] = {}


@contextmanager
def set_read_lease(root: Path, key: str) -> Iterator[None]:
    """Hold across an authorization/metadata lookup and the exact retained-byte read."""
    identity = (_absolute(root), _key(key))
    with _LEASE_LOCK:
        state = _LEASES.setdefault(identity, _LeaseState())
        if state.remover is not None:
            raise _busy()
        state.readers += 1
    try:
        yield
    finally:
        with _LEASE_LOCK:
            state.readers -= 1
            if not state.readers and state.remover is None:
                _LEASES.pop(identity, None)


@contextmanager
def set_removal_lease(root: Path, key: str, *, timeout: float) -> Iterator[None]:
    """Wait boundedly for readers to drain, then hold exclusively for the unlink.

    Strictly non-reentrant: a nested removal of the same identity refuses with BUSY.
    """
    identity = (_absolute(root), _key(key))
    deadline = time.monotonic() + max(timeout, 0.0)
    owner = threading.get_ident()
    while True:
        with _LEASE_LOCK:
            state = _LEASES.setdefault(identity, _LeaseState())
            if state.readers == 0 and state.remover is None:
                state.remover = owner
                state.depth = 1
                break
        if time.monotonic() >= deadline:
            raise _busy()
        time.sleep(0.01)
    try:
        yield
    finally:
        with _LEASE_LOCK:
            state.depth = 0
            state.remover = None
            if not state.readers:
                _LEASES.pop(identity, None)
