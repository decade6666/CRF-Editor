"""C7 canonical, closed ``system-full-v1`` manifest: bounded build/parse/validate + member verify.

The manifest is the package's own index. It never executes captured SQL and never
carries raw design/private payloads inline (those live in bounded sidecars). Bytes
are canonical JSON (sorted keys, UTF-8) so a manifest hash is stable across
processes.
"""

from __future__ import annotations

import hashlib
import json
import os
import stat
from dataclasses import asdict, dataclass
from pathlib import Path

from src.services.system_backup_errors import (
    SYSTEM_BACKUP_INTEGRITY_FAILED,
    SYSTEM_BACKUP_INVALID_INPUT,
    SYSTEM_BACKUP_UNSUPPORTED,
    SystemBackupError,
)

MANIFEST_FORMAT = "system-full-v1"
_ORIGINS = frozenset({"manual", "scheduled"})
_ACTOR_KINDS = frozenset({"system", "manual"})
_MAX_IDENTIFIER_BYTES = 128
# Width budgets for logical member names; the fixed namespaces keep depth shallow.
_MAX_MEMBER_NAME_BYTES = 256
_FIXED_PREFIXES = ("database/", "history/objects/", "logos/", "organization-logos/", "records/")


def _invalid(detail: str = "备份清单不合法") -> SystemBackupError:
    return SystemBackupError(SYSTEM_BACKUP_INVALID_INPUT, detail, 422)


def _unsupported(detail: str = "备份清单格式不受支持") -> SystemBackupError:
    return SystemBackupError(SYSTEM_BACKUP_UNSUPPORTED, detail, 422)


def _integrity(detail: str = "备份清单或成员校验失败") -> SystemBackupError:
    return SystemBackupError(SYSTEM_BACKUP_INTEGRITY_FAILED, detail, 422)


def _is_hex(value: str, length: int) -> bool:
    return isinstance(value, str) and len(value) == length and all(ch in "0123456789abcdef" for ch in value)


def _is_identifier(value: str) -> bool:
    return isinstance(value, str) and 0 < len(value.encode("utf-8")) <= _MAX_IDENTIFIER_BYTES and value == value.strip()


def validate_logical_name(name: str) -> str:
    """Accept only a fixed-namespace, forward-slash, bounded, traversal-free member name."""
    if not isinstance(name, str) or not name:
        raise _invalid()
    if len(name.encode("utf-8")) > _MAX_MEMBER_NAME_BYTES:
        raise _invalid()
    if "\\" in name or name.startswith("/") or name.endswith("/") or "//" in name:
        raise _invalid()
    parts = name.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise _invalid()
    if not any(name.startswith(prefix) for prefix in _FIXED_PREFIXES):
        raise _invalid()
    return name


@dataclass(frozen=True)
class ManifestEntry:
    """One owned canonical member: logical restore name, exact byte count and hash."""

    logical_name: str
    byte_count: int
    sha256: str


@dataclass(frozen=True)
class Provenance:
    """Closed, bounded capture provenance required before C/D consume the manifest.

    ``source_database_sha256`` is the faithful captured image hash BEFORE any staged C2
    additions; ``database_sha256`` on the manifest is the FINAL recovery-image hash.
    ``projects`` captures each project's lifecycle/incarnation, so recycled or unowned
    rows are represented explicitly even when zero or more are newly rendered.
    """

    installation_id: str
    renderer_version: str
    actor_kind: str
    actor_user_id: int | None
    actor_username: str | None
    auth_version: int | None
    schedule_local_date: str | None
    schedule_time: str | None
    schedule_zone: str | None
    schedule_offset_minutes: int | None
    capture_started_at: str
    source_database_sha256: str
    source_database_bytes: int
    projects: tuple["ProjectProvenance", ...]


@dataclass(frozen=True)
class ProjectProvenance:
    """One captured project's lifecycle/incarnation and its new-record binding."""

    project_id: int
    deleted: bool
    incarnation: str
    records_count: int


@dataclass(frozen=True)
class RecordDescriptor:
    """Bounded sidecar reference for one normalized formal record (payload in the sidecar)."""

    record_id: str
    project_id: int
    sidecar_name: str
    sidecar_sha256: str
    sidecar_bytes: int


@dataclass(frozen=True)
class BackupManifest:
    set_id: str
    run_id: str
    origin: str
    captured_at: str
    completed_at: str
    app_version: str
    schema_fingerprint: str
    database_entry: str
    database_sha256: str
    database_bytes: int
    entries: tuple[ManifestEntry, ...]
    records: tuple[RecordDescriptor, ...]
    provenance: Provenance

    def __post_init__(self) -> None:
        _validate_manifest(self)

    def to_bytes(self) -> bytes:
        payload = {
            "format": MANIFEST_FORMAT,
            "set_id": self.set_id,
            "run_id": self.run_id,
            "origin": self.origin,
            "captured_at": self.captured_at,
            "completed_at": self.completed_at,
            "app_version": self.app_version,
            "schema_fingerprint": self.schema_fingerprint,
            "database": {
                "logical_name": self.database_entry,
                "sha256": self.database_sha256,
                "bytes": self.database_bytes,
            },
            "entries": [asdict(entry) for entry in self.entries],
            "records": [asdict(record) for record in self.records],
            "provenance": _provenance_payload(self.provenance),
        }
        return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _provenance_payload(provenance: "Provenance") -> dict:
    return {
        "installation_id": provenance.installation_id,
        "renderer_version": provenance.renderer_version,
        "actor": {
            "kind": provenance.actor_kind,
            "user_id": provenance.actor_user_id,
            "username": provenance.actor_username,
            "auth_version": provenance.auth_version,
        },
        "schedule": {
            "local_date": provenance.schedule_local_date,
            "time": provenance.schedule_time,
            "zone": provenance.schedule_zone,
            "offset_minutes": provenance.schedule_offset_minutes,
        },
        "capture_started_at": provenance.capture_started_at,
        "source_database": {
            "sha256": provenance.source_database_sha256,
            "bytes": provenance.source_database_bytes,
        },
        "projects": [asdict(project) for project in provenance.projects],
    }


def _validate_entry(entry: ManifestEntry) -> None:
    if not isinstance(entry, ManifestEntry):
        raise _invalid()
    validate_logical_name(entry.logical_name)
    if type(entry.byte_count) is not int or entry.byte_count < 0:
        raise _invalid()
    if not isinstance(entry.sha256, str) or len(entry.sha256) != 64:
        raise _invalid()


def _validate_record(record: RecordDescriptor) -> None:
    if not isinstance(record, RecordDescriptor):
        raise _invalid()
    validate_logical_name(record.sidecar_name)
    if not record.sidecar_name.startswith("records/"):
        raise _invalid()
    if type(record.project_id) is not int or record.project_id <= 0:
        raise _invalid()
    if type(record.sidecar_bytes) is not int or record.sidecar_bytes < 0:
        raise _invalid()


def _check_entries(entries: tuple[ManifestEntry, ...], database_entry: str) -> None:
    seen: set[str] = set()
    seen_lower: set[str] = set()
    for entry in entries:
        _validate_entry(entry)
        if entry.logical_name in seen:
            raise _invalid("备份清单包含重复成员")
        lowered = entry.logical_name.lower()
        if lowered in seen_lower:
            raise _invalid("备份清单成员大小写冲突")
        seen.add(entry.logical_name)
        seen_lower.add(lowered)
    if database_entry not in seen:
        raise _invalid("备份清单缺少数据库成员")


def _validate_manifest(manifest: "BackupManifest") -> None:
    if manifest.origin not in _ORIGINS:
        raise _invalid("备份来源不合法")
    validate_logical_name(manifest.database_entry)
    if not manifest.database_entry.startswith("database/"):
        raise _invalid()
    if type(manifest.database_bytes) is not int or manifest.database_bytes < 0:
        raise _invalid()
    _check_entries(tuple(manifest.entries), manifest.database_entry)
    for record in manifest.records:
        _validate_record(record)
    _validate_provenance(manifest.provenance, manifest.origin)


def _validate_provenance(provenance: "Provenance", origin: str) -> None:
    if not isinstance(provenance, Provenance):
        raise _invalid("备份来源信息缺失")
    if not _is_identifier(provenance.installation_id):
        raise _invalid("备份安装标识不合法")
    if not _is_identifier(provenance.renderer_version):
        raise _invalid("备份渲染版本不合法")
    if not _is_identifier(provenance.capture_started_at):
        raise _invalid()
    if not _is_hex(provenance.source_database_sha256, 64):
        raise _invalid("备份源数据库哈希不合法")
    if type(provenance.source_database_bytes) is not int or provenance.source_database_bytes < 0:
        raise _invalid()
    if provenance.actor_kind not in _ACTOR_KINDS:
        raise _invalid("备份操作者类型不合法")
    if provenance.actor_kind == "system":
        if origin != "scheduled":
            raise _invalid("系统备份来源与操作者不一致")
        if provenance.actor_user_id is not None or provenance.actor_username is not None:
            raise _invalid("系统备份不得绑定真实账号")
    else:
        if origin != "manual":
            raise _invalid("手动备份来源与操作者不一致")
        if type(provenance.actor_user_id) is not int or provenance.actor_user_id <= 0:
            raise _invalid("手动备份必须绑定操作者")
        if not _is_identifier(provenance.actor_username):
            raise _invalid()
        if type(provenance.auth_version) is not int or provenance.auth_version < 0:
            raise _invalid()
    scheduled = (
        provenance.schedule_local_date,
        provenance.schedule_time,
        provenance.schedule_zone,
        provenance.schedule_offset_minutes,
    )
    if provenance.actor_kind == "system":
        local_date, time, zone, offset = scheduled
        if not all(value is not None for value in (local_date, time, zone, offset)):
            raise _invalid("计划备份必须记录计划来源")
        if type(offset) is not int or not (-24 * 60 <= offset <= 24 * 60):
            raise _invalid("计划备份时区偏移不合法")
    elif any(value is not None for value in scheduled):
        raise _invalid("手动备份不得声明计划来源")
    _validate_projects(tuple(provenance.projects))


def _validate_projects(projects: tuple["ProjectProvenance", ...]) -> None:
    seen: set[int] = set()
    for project in projects:
        if not isinstance(project, ProjectProvenance):
            raise _invalid()
        if type(project.project_id) is not int or project.project_id <= 0:
            raise _invalid("备份项目标识不合法")
        if project.project_id in seen:
            raise _invalid("备份项目生命周期重复")
        seen.add(project.project_id)
        if type(project.deleted) is not bool:
            raise _invalid()
        if not _is_hex(project.incarnation, 32):
            raise _invalid("备份项目版本标识不合法")
        if type(project.records_count) is not int or project.records_count < 0:
            raise _invalid()


def build_manifest(
    *,
    set_id: str,
    run_id: str,
    origin: str,
    captured_at: str,
    completed_at: str,
    app_version: str,
    schema_fingerprint: str,
    database_entry: str,
    database_sha256: str,
    database_bytes: int,
    entries: tuple[ManifestEntry, ...],
    records: tuple[RecordDescriptor, ...],
    provenance: "Provenance",
) -> BackupManifest:
    """Validate every field and identity rule, then return an immutable manifest."""
    manifest = BackupManifest(
        set_id=set_id,
        run_id=run_id,
        origin=origin,
        captured_at=captured_at,
        completed_at=completed_at,
        app_version=app_version,
        schema_fingerprint=schema_fingerprint,
        database_entry=database_entry,
        database_sha256=database_sha256,
        database_bytes=database_bytes,
        entries=tuple(entries),
        records=tuple(records),
        provenance=provenance,
    )
    manifest.to_bytes()  # exercise canonical encoding to surface non-serializable fields early
    return manifest


def _expect(mapping: dict, key: str) -> object:
    if key not in mapping:
        raise _invalid()
    return mapping[key]


def parse_manifest(blob: bytes, *, max_bytes: int | None = None) -> BackupManifest:
    """Parse and re-validate canonical bytes; reject unknown keys, wrong format, oversize."""
    if not isinstance(blob, (bytes, bytearray)):
        raise _invalid()
    if max_bytes is not None and len(blob) > max_bytes:
        raise _invalid("备份清单超出大小上限")
    try:
        payload = json.loads(bytes(blob).decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise _invalid() from exc
    if not isinstance(payload, dict):
        raise _invalid()
    if payload.get("format") != MANIFEST_FORMAT:
        raise _unsupported()
    allowed = {
        "format",
        "set_id",
        "run_id",
        "origin",
        "captured_at",
        "completed_at",
        "app_version",
        "schema_fingerprint",
        "database",
        "entries",
        "records",
        "provenance",
    }
    if set(payload) - allowed:
        raise _invalid("备份清单包含未知字段")
    database = _expect(payload, "database")
    if not isinstance(database, dict) or set(database) != {"logical_name", "sha256", "bytes"}:
        raise _invalid()
    try:
        entries = tuple(
            ManifestEntry(
                logical_name=_expect(item, "logical_name"),
                byte_count=_expect(item, "byte_count"),
                sha256=_expect(item, "sha256"),
            )
            for item in _expect(payload, "entries")
        )
        records = tuple(
            RecordDescriptor(
                record_id=_expect(item, "record_id"),
                project_id=_expect(item, "project_id"),
                sidecar_name=_expect(item, "sidecar_name"),
                sidecar_sha256=_expect(item, "sidecar_sha256"),
                sidecar_bytes=_expect(item, "sidecar_bytes"),
            )
            for item in _expect(payload, "records")
        )
        provenance = _parse_provenance(_expect(payload, "provenance"))
    except (KeyError, TypeError) as exc:
        raise _invalid() from exc
    return build_manifest(
        set_id=_expect(payload, "set_id"),
        run_id=_expect(payload, "run_id"),
        origin=_expect(payload, "origin"),
        captured_at=_expect(payload, "captured_at"),
        completed_at=_expect(payload, "completed_at"),
        app_version=_expect(payload, "app_version"),
        schema_fingerprint=_expect(payload, "schema_fingerprint"),
        database_entry=database["logical_name"],
        database_sha256=database["sha256"],
        database_bytes=database["bytes"],
        entries=entries,
        records=records,
        provenance=provenance,
    )


def _exact(mapping: object, keys: set[str]) -> dict:
    if not isinstance(mapping, dict) or set(mapping) != keys:
        raise _invalid("备份来源信息字段不完整")
    return mapping


def _parse_provenance(payload: object) -> "Provenance":
    data = _exact(
        payload,
        {
            "installation_id",
            "renderer_version",
            "actor",
            "schedule",
            "capture_started_at",
            "source_database",
            "projects",
        },
    )
    actor = _exact(data["actor"], {"kind", "user_id", "username", "auth_version"})
    schedule = _exact(data["schedule"], {"local_date", "time", "zone", "offset_minutes"})
    source = _exact(data["source_database"], {"sha256", "bytes"})
    projects_payload = data["projects"]
    if not isinstance(projects_payload, list):
        raise _invalid()
    projects = tuple(
        ProjectProvenance(
            project_id=_expect(item, "project_id"),
            deleted=_expect(item, "deleted"),
            incarnation=_expect(item, "incarnation"),
            records_count=_expect(item, "records_count"),
        )
        for item in projects_payload
    )
    return Provenance(
        installation_id=data["installation_id"],
        renderer_version=data["renderer_version"],
        actor_kind=actor["kind"],
        actor_user_id=actor["user_id"],
        actor_username=actor["username"],
        auth_version=actor["auth_version"],
        schedule_local_date=schedule["local_date"],
        schedule_time=schedule["time"],
        schedule_zone=schedule["zone"],
        schedule_offset_minutes=schedule["offset_minutes"],
        capture_started_at=data["capture_started_at"],
        source_database_sha256=source["sha256"],
        source_database_bytes=source["bytes"],
        projects=projects,
    )


def _open_regular_nofollow(path: Path) -> tuple[int, os.stat_result]:
    descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0))
    info = os.fstat(descriptor)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        os.close(descriptor)
        raise _integrity()
    return descriptor, info


def _hash_file(path: Path, expected_bytes: int) -> str:
    try:
        descriptor, info = _open_regular_nofollow(path)
    except FileNotFoundError as exc:
        raise _integrity() from exc
    except SystemBackupError:
        raise
    except OSError as exc:
        raise _integrity() from exc
    try:
        if info.st_size != expected_bytes:
            raise _integrity()
        digest = hashlib.sha256()
        with os.fdopen(descriptor, "rb", closefd=False) as stream:
            total = 0
            while True:
                chunk = stream.read(1024 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                digest.update(chunk)
            after = os.fstat(stream.fileno())
        if total != expected_bytes or after.st_size != expected_bytes:
            raise _integrity()
        return digest.hexdigest()
    finally:
        os.close(descriptor)


def verify_members(root: Path, manifest: BackupManifest) -> None:
    """Verify every declared member exists as a unique regular file with exact bytes+hash.

    Rejects a missing/unexpected member, symlink, shared hardlink or hash/size drift.
    Extra members in the tree that are not declared are also a failure.
    """
    expected = {entry.logical_name: entry for entry in manifest.entries}
    actual: set[str] = set()
    base = Path(os.path.abspath(root))
    for dirpath, dirnames, filenames in os.walk(base):
        current = Path(dirpath)
        for name in dirnames:
            # A declared member is a file; a directory here (other than the implicit
            # ancestors of declared files) is unexpected.
            actual.add(str((current / name).relative_to(base)))
        for name in filenames:
            actual.add(str((current / name).relative_to(base)).replace(os.sep, "/"))
    for name in expected:
        if name not in actual:
            raise _integrity("备份成员缺失")
        entry = expected[name]
        digest = _hash_file(base / name, entry.byte_count)
        if digest != entry.sha256:
            raise _integrity()
    declared_dirs: set[str] = set()
    for name in expected:
        declared_dirs |= _parent_prefixes(name)
    for name in actual:
        if name in expected or name in declared_dirs:
            continue
        raise _integrity("备份包含未声明的成员")


def _parent_prefixes(name: str) -> set[str]:
    parts = name.split("/")
    return {"/".join(parts[: index + 1]) for index in range(len(parts) - 1)}
