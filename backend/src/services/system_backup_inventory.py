"""C7-C captured ownership inventory.

Enumerates only explicitly owned files from a *captured* SQLite image: project
Logos (including recycled projects), organization-preset Logos, and existing
completed formal objects. Directories are never treated as ownership: orphan
uploads, temp/import/screenshot trees, templates, config and program files are
never scanned or copied.

Every entry is validated for a safe single-file name, a bounded bitmap magic (for
images), a regular single-link source file and exact size+hash at copy time.
"""

from __future__ import annotations

import hashlib
import os
import re
import sqlite3
import stat
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from src.config import AppConfig
from src.services.logo_storage_service import LOGO_BLOCKED_EXTENSIONS, MAX_LOGO_BYTES
from src.services.system_backup_errors import (
    SYSTEM_BACKUP_INTEGRITY_FAILED,
    SYSTEM_BACKUP_INVALID_INPUT,
    SYSTEM_BACKUP_UNSUPPORTED,
    SystemBackupError,
)
from src.services.system_backup_types import BackupLimits
from src.utils import is_safe_file_upload, readonly_uri

PROJECT_LOGO_NAMESPACE = "logos"
ORGANIZATION_LOGO_NAMESPACE = "organization-logos"
HISTORY_PREFIX = "history/objects/"
_HISTORY_KINDS = ("ecrf", "acrf")
_HISTORY_LOGO = "logo.bitmap"
_BITMAP_MIME = ["image/jpeg", "image/png", "image/gif", "image/bmp", "image/webp"]
_HASH = re.compile(r"[0-9a-f]{64}\Z")
_KEY = re.compile(r"[0-9a-f]{32}\Z")
_CHUNK = 1024 * 1024
_NONBLOCK = getattr(os, "O_NONBLOCK", 0)
_BINARY = getattr(os, "O_BINARY", 0)


class BackupStopped(Exception):
    """Cooperative stop observed between bounded steps."""


class CaptureDeadline(Exception):
    """The approved capture deadline was exceeded between bounded steps."""


def _invalid(detail: str = "备份文件归属不合法，未生成备份") -> SystemBackupError:
    return SystemBackupError(SYSTEM_BACKUP_INVALID_INPUT, detail, 422)


def _integrity(detail: str = "备份引用文件缺失或校验失败") -> SystemBackupError:
    return SystemBackupError(SYSTEM_BACKUP_INTEGRITY_FAILED, detail, 422)


@dataclass(frozen=True)
class InventoryFile:
    """One owned canonical member and the captured source path it is copied from."""

    logical_name: str
    source: Path
    byte_count: int
    sha256: str


@dataclass(frozen=True)
class CapturedProject:
    project_id: int
    deleted: bool
    incarnation: str


@dataclass(frozen=True)
class Inventory:
    files: tuple[InventoryFile, ...]
    projects: tuple[CapturedProject, ...]

    @property
    def file_bytes(self) -> int:
        return sum(item.byte_count for item in self.files)


class _Guard:
    """Shared stop/deadline checks between bounded inventory/copy steps."""

    def __init__(
        self,
        *,
        stop: Callable[[], bool] | None,
        deadline: float | None,
        clock: Callable[[], float],
    ) -> None:
        self._stop = stop
        self._deadline = deadline
        self._clock = clock

    def check(self) -> None:
        if self._stop is not None and self._stop():
            raise BackupStopped()
        if self._deadline is not None and self._clock() > self._deadline:
            raise CaptureDeadline()


def _identity(info: os.stat_result) -> tuple[int, ...]:
    return (info.st_dev, info.st_ino, info.st_size, info.st_nlink, info.st_mtime_ns, info.st_ctime_ns)


def _refuse_nonregular(path: Path) -> None:
    """Reject a static FIFO/device/link BEFORE any blocking open (a FIFO open hangs)."""
    try:
        info = os.stat(path, follow_symlinks=False)
    except FileNotFoundError as exc:
        raise _integrity("备份引用文件缺失") from exc
    except OSError as exc:
        raise _integrity() from exc
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise _integrity()


def _open_source(base: Path, relative: str) -> tuple[int, os.stat_result]:
    """Open an owned source through no-follow components beneath its owned base.

    Each ancestor must be a real directory (never a symlink); the final entry is
    checked for a regular single-link file before a non-blocking open. ``base`` is the
    configured upload/history root, not a caller-chosen path.
    """
    parts = [part for part in relative.split("/") if part]
    if not parts or any(part in (".", "..") for part in parts):
        raise _invalid("备份引用路径不合法")
    absolute_base = Path(os.path.abspath(base))
    try:
        base_info = os.stat(absolute_base, follow_symlinks=False)
    except OSError as exc:
        raise _integrity("备份引用目录缺失") from exc
    if not stat.S_ISDIR(base_info.st_mode):
        raise _integrity("备份引用目录不合法")
    current = os.open(absolute_base, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    try:
        for component in parts[:-1]:
            try:
                child = os.open(
                    component,
                    os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0),
                    dir_fd=current,
                )
            except OSError as exc:
                raise _integrity("备份引用路径包含链接或非目录") from exc
            if not stat.S_ISDIR(os.fstat(child).st_mode):
                os.close(child)
                raise _integrity("备份引用路径包含链接或非目录")
            os.close(current)
            current = child
        final = parts[-1]
        try:
            entry = os.stat(final, dir_fd=current, follow_symlinks=False)
        except OSError as exc:
            raise _integrity("备份引用文件缺失") from exc
        if not stat.S_ISREG(entry.st_mode) or entry.st_nlink != 1:
            raise _integrity()
        try:
            descriptor = os.open(
                final, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | _NONBLOCK | _BINARY, dir_fd=current
            )
        except OSError as exc:
            raise _integrity() from exc
    except SystemBackupError:
        raise
    except OSError as exc:
        raise _integrity() from exc
    finally:
        os.close(current)
    info = os.fstat(descriptor)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        os.close(descriptor)
        raise _integrity()
    return descriptor, info


def _open_regular(path: Path) -> tuple[int, os.stat_result]:
    try:
        descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | _NONBLOCK | _BINARY)
    except FileNotFoundError as exc:
        raise _integrity("备份引用文件缺失") from exc
    except OSError as exc:
        raise _integrity() from exc
    info = os.fstat(descriptor)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        os.close(descriptor)
        raise _integrity()
    return descriptor, info


def _hash_regular(source: tuple[Path, str], *, expected_bytes: int, guard: _Guard) -> str:
    base, relative = source
    descriptor, before = _open_source(base, relative)
    try:
        if before.st_size != expected_bytes:
            raise _integrity()
        digest = hashlib.sha256()
        with os.fdopen(descriptor, "rb", closefd=False) as stream:
            while True:
                guard.check()
                chunk = stream.read(_CHUNK)
                if not chunk:
                    break
                digest.update(chunk)
            after = os.fstat(stream.fileno())
        if _identity(after) != _identity(before):
            raise _integrity()
        return digest.hexdigest()
    finally:
        os.close(descriptor)


def _validate_name(name: object) -> str:
    """A single safe canonical filename in one of the fixed bitmap namespaces."""
    if not isinstance(name, str) or not name or len(name) > 255:
        raise _invalid("备份 Logo 文件名不合法")
    if "\\" in name or name in (".", "..") or name.startswith(".") or name != Path(name).name:
        raise _invalid("备份 Logo 文件名不合法")
    path = Path(name)
    if path.suffix.lower() in LOGO_BLOCKED_EXTENSIONS or not path.suffix:
        raise _invalid("备份 Logo 文件名不合法")
    return name


def _validate_bitmap_name(namespace: str, name: object) -> str:
    checked = _validate_name(name)
    return f"{namespace}/{checked}"


def _read_bitmap(source: tuple[Path, str], guard: _Guard) -> tuple[int, str]:
    """Validate bounded bitmap bytes (magic+extension) while hashing exactly once."""
    base, relative = source
    descriptor, before = _open_source(base, relative)
    try:
        if not 0 < before.st_size <= MAX_LOGO_BYTES:
            raise _integrity()
        content = bytearray()
        digest = hashlib.sha256()
        with os.fdopen(descriptor, "rb", closefd=False) as stream:
            while True:
                guard.check()
                chunk = stream.read(_CHUNK)
                if not chunk:
                    break
                content.extend(chunk)
                digest.update(chunk)
            after = os.fstat(stream.fileno())
        if _identity(after) != _identity(before) or len(content) != before.st_size:
            raise _integrity()
        valid, _reason, _ext = is_safe_file_upload(Path(relative).name, bytes(content), _BITMAP_MIME)
        if not valid:
            raise _integrity("备份 Logo 不是可用位图")
        return len(content), digest.hexdigest()
    finally:
        os.close(descriptor)


def _connect(database: Path) -> sqlite3.Connection:
    try:
        connection = sqlite3.connect(readonly_uri(database), uri=True)
    except sqlite3.Error as exc:
        raise SystemBackupError(SYSTEM_BACKUP_UNSUPPORTED, "备份数据库不可读取", 422) from exc
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 5000")
    return connection


def _projects(connection: sqlite3.Connection) -> list[CapturedProject]:
    rows = connection.execute(
        "SELECT p.id AS id, p.deleted_at AS deleted_at, s.incarnation AS incarnation "
        "FROM project p LEFT JOIN project_design_state s ON s.project_id = p.id ORDER BY p.id"
    ).fetchall()
    projects: list[CapturedProject] = []
    for row in rows:
        incarnation = row["incarnation"]
        if not isinstance(incarnation, str) or not _KEY.fullmatch(incarnation):
            raise _invalid("项目在线设计状态缺失，无法生成备份")
        projects.append(
            CapturedProject(
                project_id=int(row["id"]),
                deleted=row["deleted_at"] is not None,
                incarnation=incarnation,
            )
        )
    return projects


def _project_logos(connection: sqlite3.Connection) -> list[str]:
    rows = connection.execute(
        "SELECT company_logo_path FROM project WHERE company_logo_path IS NOT NULL ORDER BY id"
    ).fetchall()
    return [_validate_bitmap_name(PROJECT_LOGO_NAMESPACE, row[0]) for row in rows]


def _organization_logos(connection: sqlite3.Connection) -> list[str]:
    rows = connection.execute(
        "SELECT logo_path FROM organization_preset WHERE logo_path IS NOT NULL ORDER BY id"
    ).fetchall()
    return [_validate_bitmap_name(ORGANIZATION_LOGO_NAMESPACE, row[0]) for row in rows]


def _open_owned_directory(base: Path, parts: list[str]) -> int:
    """Open an owned directory chain under ``base`` with no-follow components."""
    absolute_base = Path(os.path.abspath(base))
    try:
        base_info = os.stat(absolute_base, follow_symlinks=False)
        if not stat.S_ISDIR(base_info.st_mode):
            raise _integrity("备份正式记录文件缺失")
        current = os.open(absolute_base, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    except SystemBackupError:
        raise
    except OSError as exc:
        raise _integrity("备份正式记录文件缺失") from exc
    try:
        for component in parts:
            try:
                child = os.open(
                    component,
                    os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0),
                    dir_fd=current,
                )
            except OSError as exc:
                raise _integrity("备份正式记录文件缺失") from exc
            os.close(current)
            current = child
    except BaseException:
        os.close(current)
        raise
    return current


def _history_entries(connection: sqlite3.Connection, history_root: Path) -> list[tuple[str, str, int | None, str]]:
    rows = connection.execute(
        "SELECT id, storage_key, asset_hash FROM design_baseline WHERE status='complete' ORDER BY id"
    ).fetchall()
    entries: list[tuple[str, str, int | None, str]] = []
    for row in rows:
        key = row["storage_key"]
        baseline_id = row["id"]
        asset_hash = row["asset_hash"]
        if not isinstance(key, str) or not _KEY.fullmatch(key) or not isinstance(baseline_id, str):
            raise _invalid("备份正式记录标识不合法")
        artifacts = {
            item["kind"]: item
            for item in connection.execute(
                "SELECT kind, byte_count, sha256 FROM design_baseline_artifact WHERE baseline_id=?", (baseline_id,)
            ).fetchall()
        }
        if set(artifacts) != set(_HISTORY_KINDS) or len(artifacts) != 2:
            raise _invalid("备份正式记录原件不完整")
        directory_parts = ["objects", key]
        directory_fd = _open_owned_directory(history_root, directory_parts)
        try:
            allowed_files = {f"{kind}.docx" for kind in _HISTORY_KINDS} | {_HISTORY_LOGO}
            present = set(os.listdir(directory_fd))
            if present - allowed_files:
                raise _invalid("备份正式记录目录包含未知文件")
            logo_present = _HISTORY_LOGO in present
            for name in present:
                info = os.stat(name, dir_fd=directory_fd, follow_symlinks=False)
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                    raise _invalid("备份正式记录目录包含链接或非文件")
        finally:
            os.close(directory_fd)
        prefix = "/".join(directory_parts)
        for kind in _HISTORY_KINDS:
            artifact = artifacts[kind]
            count = artifact["byte_count"]
            digest = artifact["sha256"]
            if type(count) is not int or not 0 < count or not isinstance(digest, str) or not _HASH.fullmatch(digest):
                raise _invalid("备份正式记录原件索引不合法")
            entries.append((f"{HISTORY_PREFIX}{key}/{kind}.docx", f"{prefix}/{kind}.docx", count, digest))
        if asset_hash is None:
            if logo_present:
                raise _invalid("备份正式记录包含未声明的 Logo")
        else:
            if not isinstance(asset_hash, str) or not _HASH.fullmatch(asset_hash) or not logo_present:
                raise _integrity("备份正式记录 Logo 缺失或索引不合法")
            entries.append((f"{HISTORY_PREFIX}{key}/{_HISTORY_LOGO}", f"{prefix}/{_HISTORY_LOGO}", None, asset_hash))
    return entries


def capture_inventory(
    database: Path,
    config: AppConfig,
    *,
    limits: BackupLimits | None = None,
    stop: Callable[[], bool] | None = None,
    deadline: float | None = None,
    clock: Callable[[], float] | None = None,
) -> Inventory:
    """Enumerate owned members from a captured image; never reads the live DB or scans directories."""
    limits = limits or BackupLimits()
    guard = _Guard(stop=stop, deadline=deadline, clock=clock or time.monotonic)
    database = Path(database)
    try:
        connection = _connect(database)
    except sqlite3.Error as exc:
        raise _invalid("备份数据库不可读取") from exc
    try:
        projects = _projects(connection)
        if sum(1 for project in projects if not project.deleted) > limits.max_active_projects:
            raise _invalid("备份活动项目数量超出上限")
        names: list[tuple[str, tuple[Path, str], int | None, str | None]] = []
        upload = Path(config.upload_path)
        for logical in _project_logos(connection):
            names.append((logical, (upload, logical), None, None))
        for logical in _organization_logos(connection):
            names.append((logical, (upload, logical), None, None))
        history_root = Path(config.design_history_path)
        for logical, relative, count, digest in _history_entries(connection, history_root):
            names.append((logical, (history_root, relative), count, digest))
    finally:
        connection.close()

    seen: set[str] = set()
    seen_lower: set[str] = set()
    files: list[InventoryFile] = []
    for logical, source, expected_count, expected_digest in names:
        guard.check()
        if logical in seen:
            continue
        lowered = logical.lower()
        if lowered in seen_lower:
            raise _invalid("备份文件大小写冲突")
        seen.add(logical)
        seen_lower.add(lowered)
        if expected_count is None:
            byte_count, digest = _read_bitmap(source, guard)
            if expected_digest is not None and digest != expected_digest:
                raise _integrity("备份正式记录 Logo 校验失败")
        else:
            guard.check()
            digest = _hash_regular(source, expected_bytes=expected_count, guard=guard)
            byte_count = expected_count
            if digest != expected_digest:
                raise _integrity("备份正式记录原件校验失败")
        files.append(
            InventoryFile(
                logical_name=logical,
                source=Path(os.path.abspath(source[0])) / source[1],
                byte_count=byte_count,
                sha256=digest,
            )
        )
        if len(files) > limits.max_files:
            raise _invalid("备份文件数量超出上限")

    files.sort(key=lambda item: item.logical_name)
    return Inventory(files=tuple(files), projects=tuple(projects))
