"""C7-C pure verified package reader.

Reads only the sealed set's own manifest, record sidecars and canonical original
bytes. It never opens the live business database, never executes captured SQL,
never bootstraps/migrates a package and never needs a surviving live project, so a
retained set stays browsable after the live project is purged.

Each reader acquires the shared set read-lease for its whole usable lifetime and
releases it on :meth:`PackageReader.close`. Set removal (D) refuses while any
reader lease is held, so a reader never observes a set being unlinked underneath it.
"""

from __future__ import annotations

import hashlib
import json
import os
import stat
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from src.services import system_backup_manifest as manifest_module
from src.services import system_backup_storage as storage
from src.services.design_history_reader import (
    CapturedDesignRecord,
    CapturedRecordReader,
    compare_history_records,
)
from src.services.design_snapshot_service import MAX_SNAPSHOT_BYTES
from src.services.frozen_render_service import MAX_LAYOUT_BYTES
from src.services.system_backup_errors import (
    SYSTEM_BACKUP_INTEGRITY_FAILED,
    SYSTEM_BACKUP_INVALID_INPUT,
    SYSTEM_BACKUP_NOT_FOUND,
    SYSTEM_BACKUP_PREVIEW_LIMIT,
    SYSTEM_BACKUP_UNSUPPORTED,
    SystemBackupError,
)
from src.services.system_backup_types import MAX_MANIFEST_BYTES

_HISTORY_PREFIX = "history/objects/"
PROJECT_INDEX_NAME = "records/projects.json"
MAX_PROJECT_INDEX_BYTES = MAX_MANIFEST_BYTES
_STREAM_CHUNK = 1024 * 1024
# One normalized record sidecar is a closed snapshot+layout+metadata envelope; this
# bound is enforced on the actual descriptor size BEFORE any JSON allocation.
_MAX_SIDECAR_BYTES = MAX_SNAPSHOT_BYTES + MAX_LAYOUT_BYTES + 64 * 1024
# One project's decoded records in a single convenience listing; above this the caller
# must use explicit paging so a package can never accumulate unbounded snapshots.
MAX_LISTED_RECORDS = 100
_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_O_DIRECTORY = getattr(os, "O_DIRECTORY", 0)
_BINARY = getattr(os, "O_BINARY", 0)


def _invalid(detail: str = "备份包标识不合法") -> SystemBackupError:
    return SystemBackupError(SYSTEM_BACKUP_INVALID_INPUT, detail, 422)


def _integrity(detail: str = "备份包缺失或校验失败") -> SystemBackupError:
    return SystemBackupError(SYSTEM_BACKUP_INTEGRITY_FAILED, detail, 422)


def _not_found(detail: str = "备份内容不存在") -> SystemBackupError:
    return SystemBackupError(SYSTEM_BACKUP_NOT_FOUND, detail, 404)


class _VerifiedStream:
    """Sequential reader that verifies exact size+hash on close; must be fully read."""

    def __init__(self, descriptor: int, *, expected_bytes: int, expected_sha256: str) -> None:
        self._stream = os.fdopen(descriptor, "rb")
        self._expected_bytes = expected_bytes
        self._expected_sha256 = expected_sha256
        self._digest = hashlib.sha256()
        self._total = 0

    def read(self, size: int = -1) -> bytes:
        chunk = self._stream.read(size)
        self._digest.update(chunk)
        self._total += len(chunk)
        if self._total > self._expected_bytes:
            raise _integrity()
        return chunk

    def close(self) -> None:
        try:
            if self._total != self._expected_bytes or self._digest.hexdigest() != self._expected_sha256:
                raise _integrity("备份原件校验失败")
        finally:
            self._stream.close()

    def __enter__(self) -> "_VerifiedStream":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()


class _LeaseTicket:
    """Owns one shared set read-lease; released exactly once on close."""

    __slots__ = ("_context", "active")

    def __init__(self, context: object) -> None:
        self._context = context
        self.active = True

    def require_active(self) -> None:
        if not self.active:
            raise _not_found("备份包读取会话已结束")

    def release(self) -> None:
        if self.active:
            self.active = False
            self._context.__exit__(None, None, None)  # type: ignore[attr-defined]


@dataclass(frozen=True)
class OriginalDescriptor:
    """One verified canonical original at a known storage key, pinned by the lease."""

    storage_key: str
    kind: str
    path: Path
    byte_count: int
    sha256: str
    _lease: _LeaseTicket

    def open(self) -> _VerifiedStream:
        self._lease.require_active()
        try:
            info = self.path.lstat()
        except OSError as exc:
            raise _integrity() from exc
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size != self.byte_count:
            raise _integrity()
        try:
            descriptor = os.open(self.path, os.O_RDONLY | _NOFOLLOW | _BINARY)
        except OSError as exc:
            raise _integrity() from exc
        # Identity of the ACTUAL opened descriptor must match the checked entry; this is
        # a per-access consistency check, not a same-UID concurrent-tamper proof.
        opened = os.fstat(descriptor)
        if (opened.st_dev, opened.st_ino, opened.st_size) != (info.st_dev, info.st_ino, info.st_size):
            os.close(descriptor)
            raise _integrity()
        return _VerifiedStream(descriptor, expected_bytes=self.byte_count, expected_sha256=self.sha256)


@dataclass(frozen=True)
class RecordPage:
    """One bounded page of decoded records plus its true total (no silent truncation)."""

    items: tuple[CapturedDesignRecord, ...]
    total: int
    page: int
    limit: int


class ProjectRecordReader:
    """C3 ``CapturedRecordReader`` for one captured project inside a sealed set."""

    def __init__(self, package: "PackageReader", project_id: int) -> None:
        self._package = package
        self._project_id = project_id

    def read(self, record_id: str) -> CapturedDesignRecord:
        return self._package.read_record(self._project_id, record_id)


@dataclass(frozen=True)
class CapturedProjectInfo:
    """Captured display metadata, never read from a surviving live project."""

    project_id: int
    name: str
    deleted: bool
    incarnation: str
    records_count: int


class PackageReader:
    """Verified, pinned, set-scoped reader. Not an HTTP/router; D owns authorization."""

    def __init__(
        self,
        *,
        directory: Path,
        manifest: manifest_module.BackupManifest,
        lease: _LeaseTicket,
    ) -> None:
        self.directory = directory
        self.manifest = manifest
        self._lease = lease
        self._closed = False

    def __enter__(self) -> "PackageReader":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            self._lease.release()

    def _require_open(self) -> None:
        if self._closed or not self._lease.active:
            raise _not_found("备份包读取会话已结束")

    def _project(self, project_id: int) -> manifest_module.ProjectProvenance:
        for project in self.manifest.provenance.projects:
            if project.project_id == project_id:
                return project
        raise _not_found()

    def _project_names(self) -> dict[int, str]:
        entry = next((item for item in self.manifest.entries if item.logical_name == PROJECT_INDEX_NAME), None)
        if entry is None:
            raise SystemBackupError(SYSTEM_BACKUP_UNSUPPORTED, "该备份未保存项目名称索引", 422)
        if not 0 < entry.byte_count <= MAX_PROJECT_INDEX_BYTES:
            raise _integrity("备份项目索引超出大小上限")
        blob = storage.read_file_verified(
            self.directory / PROJECT_INDEX_NAME, expected_sha256=entry.sha256, expected_bytes=entry.byte_count
        )
        try:
            data = json.loads(blob)
        except (ValueError, UnicodeDecodeError) as exc:
            raise _integrity("备份项目索引不合法") from exc
        if (
            not isinstance(data, dict)
            or set(data) != {"version", "projects"}
            or type(data["version"]) is not int
            or data["version"] != 1
            or not isinstance(data["projects"], list)
        ):
            raise _integrity("备份项目索引不合法")
        names: dict[int, str] = {}
        for item in data["projects"]:
            if (
                not isinstance(item, dict)
                or set(item) != {"project_id", "name"}
                or type(item["project_id"]) is not int
                or not isinstance(item["name"], str)
                or item["project_id"] in names
            ):
                raise _integrity("备份项目索引不合法")
            names[item["project_id"]] = item["name"]
        if set(names) != {item.project_id for item in self.manifest.provenance.projects}:
            raise _integrity("备份项目索引身份不匹配")
        return names

    def list_projects(self) -> list[CapturedProjectInfo]:
        self._require_open()
        names = self._project_names()
        return [
            CapturedProjectInfo(
                project_id=item.project_id,
                name=names[item.project_id],
                deleted=item.deleted,
                incarnation=item.incarnation,
                records_count=item.records_count,
            )
            for item in sorted(self.manifest.provenance.projects, key=lambda item: item.project_id)
        ]

    def _records_for(self, project_id: int) -> list[manifest_module.RecordDescriptor]:
        self._project(project_id)
        return sorted(
            (item for item in self.manifest.records if item.project_id == project_id),
            key=lambda item: item.record_id,
        )

    def _descriptor(self, project_id: int, record_id: str) -> manifest_module.RecordDescriptor:
        for item in self._records_for(project_id):
            if item.record_id == record_id:
                return item
        raise _not_found()

    def _read_sidecar(self, descriptor: manifest_module.RecordDescriptor) -> bytes:
        """Bounded read: enforce the closed sidecar size cap before any JSON allocation."""
        if type(descriptor.sidecar_bytes) is not int or not 0 <= descriptor.sidecar_bytes <= _MAX_SIDECAR_BYTES:
            raise _integrity("备份记录侧车超出大小上限")
        return storage.read_file_verified(
            self.directory / descriptor.sidecar_name,
            expected_sha256=descriptor.sidecar_sha256,
            expected_bytes=descriptor.sidecar_bytes,
        )

    def _load(self, project_id: int, record_id: str) -> tuple[manifest_module.RecordDescriptor, dict]:
        descriptor = self._descriptor(project_id, record_id)
        payload = self._read_sidecar(descriptor)
        try:
            data = json.loads(payload.decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            raise _integrity() from exc
        if not isinstance(data, dict):
            raise _integrity()
        from src.services.system_backup_pairs import decode_sidecar

        record = decode_sidecar(payload)
        if record.info.id != record_id or record.design.project_id != project_id:
            raise _integrity()
        return descriptor, data

    def list_records(self, project_id: int) -> list[CapturedDesignRecord]:
        """Bounded convenience listing; a project above the cap must use :meth:`record_page`."""
        self._require_open()
        descriptors = self._records_for(project_id)
        if len(descriptors) > MAX_LISTED_RECORDS:
            raise SystemBackupError(SYSTEM_BACKUP_PREVIEW_LIMIT, "备份记录过多，请使用分页读取", 413)
        return [self._decode(item, project_id) for item in descriptors]

    def record_page(self, project_id: int, *, page: int = 1, limit: int = MAX_LISTED_RECORDS) -> "RecordPage":
        """Explicit paging over one project's records; never silently truncates."""
        self._require_open()
        if type(page) is not int or page < 1 or type(limit) is not int or not 1 <= limit <= MAX_LISTED_RECORDS:
            raise _invalid("备份记录分页参数不合法")
        descriptors = self._records_for(project_id)
        start = (page - 1) * limit
        window = descriptors[start : start + limit]
        return RecordPage(
            items=tuple(self._decode(item, project_id) for item in window),
            total=len(descriptors),
            page=page,
            limit=limit,
        )

    def _decode(self, descriptor: manifest_module.RecordDescriptor, project_id: int) -> CapturedDesignRecord:
        payload = self._read_sidecar(descriptor)
        from src.services.system_backup_pairs import decode_sidecar

        record = decode_sidecar(payload)
        if record.info.id != descriptor.record_id or record.design.project_id != project_id:
            raise _integrity()
        return record

    def records_for(self, project_id: int) -> ProjectRecordReader:
        self._require_open()
        self._project(project_id)
        return ProjectRecordReader(self, project_id)

    def read_record(self, project_id: int, record_id: str) -> CapturedDesignRecord:
        self._require_open()
        descriptor = self._descriptor(project_id, record_id)
        return self._decode(descriptor, project_id)

    def original(self, project_id: int, record_id: str, kind: str) -> OriginalDescriptor:
        self._require_open()
        if kind not in {"ecrf", "acrf"}:
            raise _invalid("备份原件种类不合法")
        _descriptor, data = self._load(project_id, record_id)
        storage_key = data.get("storage_key")
        if (
            not isinstance(storage_key, str)
            or len(storage_key) != 32
            or any(ch not in "0123456789abcdef" for ch in storage_key)
        ):
            raise _integrity()
        record = self.read_record(project_id, record_id)
        artifact = next((item for item in record.info.artifacts if item.kind == kind), None)
        if artifact is None:
            raise _not_found()
        return OriginalDescriptor(
            storage_key=storage_key,
            kind=kind,
            path=self.directory / _HISTORY_PREFIX / storage_key / f"{kind}.docx",
            byte_count=artifact.byte_count,
            sha256=artifact.sha256,
            _lease=self._lease,
        )

    def compare(
        self,
        project_id: int,
        before_id: str,
        after_id: str,
        *,
        form_id: int | None = None,
        category: str | None = None,
    ):
        """Reuse the pure C3 comparison over this set's own records."""
        self._require_open()
        return compare_history_records(
            self.records_for(project_id),
            before_id,
            after_id,
            project_id=project_id,
            form_id=form_id,
            category=category,
        )


def _open_member(base: Path, logical_name: str) -> int:
    """Open a declared member through no-follow directory components under ``base``.

    Only the exact ``base`` (an already validated set directory) is trusted as the
    starting point; every remaining component is opened with ``O_NOFOLLOW`` and must
    be a directory until the final regular, single-link file descriptor.
    """
    current = os.open(base, os.O_RDONLY | _O_DIRECTORY)
    try:
        parts = logical_name.split("/")
        for component in parts[:-1]:
            child = os.open(component, os.O_RDONLY | _O_DIRECTORY | _NOFOLLOW, dir_fd=current)
            os.close(current)
            current = child
        info = os.stat(parts[-1], dir_fd=current, follow_symlinks=False)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise _integrity()
        descriptor = os.open(
            parts[-1], os.O_RDONLY | _NOFOLLOW | _BINARY | getattr(os, "O_NONBLOCK", 0), dir_fd=current
        )
    except OSError as exc:
        raise _integrity() from exc
    finally:
        os.close(current)
    info = os.fstat(descriptor)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        os.close(descriptor)
        raise _integrity()
    return descriptor


def _hash_member(
    base: Path,
    entry: manifest_module.ManifestEntry,
    *,
    check: Callable[[], None] | None = None,
) -> None:
    """Bounded fd hashing: fixed <=1MiB reads, exact size+hash, never returns bytes."""
    if check is not None:
        check()
    descriptor = _open_member(base, entry.logical_name)
    try:
        if check is not None:
            check()
        before = os.fstat(descriptor)
        if before.st_size != entry.byte_count:
            raise _integrity()
        digest = hashlib.sha256()
        total = 0
        while True:
            if check is not None:
                check()
            chunk = os.read(descriptor, _STREAM_CHUNK)
            if not chunk:
                break
            total += len(chunk)
            if total > entry.byte_count:
                raise _integrity()
            digest.update(chunk)
        after = os.fstat(descriptor)
    finally:
        os.close(descriptor)
    if total != entry.byte_count or digest.hexdigest() != entry.sha256:
        raise _integrity()
    if (before.st_size, before.st_mtime_ns, before.st_ino) != (
        after.st_size,
        after.st_mtime_ns,
        after.st_ino,
    ):
        raise _integrity()
    if check is not None:
        check()


def _verify_sealed_members(
    directory: Path,
    manifest: manifest_module.BackupManifest,
    *,
    check: Callable[[], None] | None = None,
) -> None:
    """Verify every declared member exactly; also accept the set's own ``manifest.json``.

    ``system_backup_manifest.verify_members`` treats any undeclared file as corruption,
    but the sealed set stores its manifest at the set root. Excluding only that one fixed
    name keeps the same strictness for every other member while allowing the manifest.
    The recovery database is hashed through a bounded descriptor, never read whole.
    """
    expected = {entry.logical_name: entry for entry in manifest.entries}
    declared_dirs: set[str] = set()
    for name in expected:
        if check is not None:
            check()
        parts = name.split("/")
        for index in range(len(parts) - 1):
            if check is not None:
                check()
            declared_dirs.add("/".join(parts[: index + 1]))
    base = Path(os.path.abspath(directory))
    actual: set[str] = set()
    undeclared_seen = False
    walker = os.walk(base)
    try:
        for dirpath, dirnames, filenames in walker:
            if check is not None:
                check()
            current = Path(dirpath)
            kept: list[str] = []
            for name in dirnames:
                if check is not None:
                    check()
                relative = str((current / name).relative_to(base)).replace(os.sep, "/")
                if relative in expected or relative in declared_dirs:
                    actual.add(relative)
                    kept.append(name)
                else:
                    undeclared_seen = True
            dirnames[:] = kept
            for name in filenames:
                if check is not None:
                    check()
                relative = str((current / name).relative_to(base)).replace(os.sep, "/")
                if relative == "manifest.json":
                    continue
                if relative in expected or relative in declared_dirs:
                    actual.add(relative)
                else:
                    undeclared_seen = True
    finally:
        walker.close()
    for name, entry in expected.items():
        if check is not None:
            check()
        if name not in actual:
            raise _integrity("备份成员缺失")
        if check is not None:
            check()
            _hash_member(base, entry, check=check)
        else:
            _hash_member(base, entry)
    if check is not None:
        check()
    if undeclared_seen:
        raise _integrity("备份包含未声明的成员")
    if check is not None:
        check()


def verify_sealed_members(directory: Path, manifest: manifest_module.BackupManifest) -> None:
    """Public alias: verify a sealed set tree exactly (used by publication reconciliation)."""
    _verify_sealed_members(directory, manifest)


def open_package(
    directory: Path,
    *,
    expected_manifest_sha256: str,
    max_manifest_bytes: int | None = None,
    check: Callable[[], None] | None = None,
) -> PackageReader:
    """Verify the sealed set's manifest+members and pin it under the shared read lease.

    The matching shared read lease is acquired BEFORE any manifest/member verification
    and held for the usable reader lifetime; every validation/cancel/error path releases
    it, so a concurrent set removal can never win between verification and the pin.
    An optional ``check`` callback is invoked cooperatively around manifest reads and
    member hashing; blocking syscalls between callbacks remain uninterruptible.
    """
    if check is not None:
        check()
    directory = Path(os.path.abspath(directory))
    if not isinstance(expected_manifest_sha256, str) or len(expected_manifest_sha256) != 64:
        raise _invalid()
    try:
        info = directory.lstat()
    except OSError as exc:
        raise _integrity() from exc
    if not stat.S_ISDIR(info.st_mode) or directory.is_symlink():
        raise _integrity()
    manifest_path = directory / "manifest.json"
    try:
        size = manifest_path.lstat().st_size
    except OSError as exc:
        raise _integrity() from exc
    cap = MAX_MANIFEST_BYTES if max_manifest_bytes is None else min(max_manifest_bytes, MAX_MANIFEST_BYTES)
    if type(cap) is not int or cap <= 0 or size > cap:
        raise _integrity("备份清单超出大小上限")
    lease_context = storage.set_read_lease(directory.parent, directory.name)
    lease_context.__enter__()
    lease = _LeaseTicket(lease_context)
    try:
        if check is not None:
            check()
        blob = storage.read_file_verified(manifest_path, expected_sha256=expected_manifest_sha256, expected_bytes=size)
        if check is not None:
            check()
        manifest = manifest_module.parse_manifest(blob, max_bytes=cap)
        if check is not None:
            check()
        if manifest.set_id != directory.name:
            raise _integrity()
        if check is not None:
            _verify_sealed_members(directory, manifest, check=check)
        else:
            _verify_sealed_members(directory, manifest)
        if check is not None:
            check()
    except BaseException:
        lease.release()
        raise
    return PackageReader(directory=directory, manifest=manifest, lease=lease)


__all__ = [
    "CapturedDesignRecord",
    "CapturedRecordReader",
    "OriginalDescriptor",
    "PackageReader",
    "ProjectRecordReader",
    "RecordPage",
    "open_package",
    "verify_sealed_members",
]
